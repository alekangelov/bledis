#!/usr/bin/env python3
"""End-to-end tests of the echo server. Run: python3 tests/echo_test.py build/bledis"""

import os
import resource
import select
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import unittest

BINARY = None
TIMEOUT = 5.0
MIB = 1024 * 1024


class Server:
    """A server process started by this test, and the only kind it ever signals."""

    def __init__(self, *args, preexec_fn=None):
        self.proc = subprocess.Popen(
            [BINARY, "--port", "0", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=preexec_fn,
        )
        try:
            ready, _, _ = select.select([self.proc.stdout], [], [], TIMEOUT)
            if not ready:
                raise AssertionError("no ready line")
            self.line = self.proc.stdout.readline().decode().strip()
            if not self.line.startswith("bledis: listening on "):
                raise AssertionError(f"bad ready line: {self.line!r}")
            self.port = int(self.line.rsplit(":", 1)[1])
        except BaseException:
            self.close()
            raise

    def connect(self):
        return socket.create_connection(("127.0.0.1", self.port), timeout=TIMEOUT)

    def rss(self):
        with open(f"/proc/{self.proc.pid}/status") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
        raise AssertionError("no VmRSS")

    def cpu_seconds(self):
        with open(f"/proc/{self.proc.pid}/stat") as stat:
            fields = stat.read().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(TIMEOUT)
        self.proc.stdout.close()
        self.proc.stderr.close()


def recv_exactly(sock, count):
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(min(65536, count - len(data)))
        if not chunk:
            raise AssertionError(f"closed after {len(data)} of {count} bytes")
        data += chunk
    return bytes(data)


def recv_to_end(sock):
    data = bytearray()
    while True:
        chunk = sock.recv(65536)
        if not chunk:
            return bytes(data)
        data += chunk


def send_in_background(sock, payload, then_shutdown=False):
    errors = []

    def run():
        try:
            sock.sendall(payload)
            if then_shutdown:
                sock.shutdown(socket.SHUT_WR)
        except OSError as error:
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, errors


def flood(sock, total, idle_limit=0.5):
    """Sends without ever reading until `total` is gone or the server stops taking more."""
    sock.setblocking(False)
    block = memoryview(bytes(65536))
    sent = 0
    deadline = time.monotonic() + TIMEOUT
    while sent < total and time.monotonic() < deadline:
        _, writable, _ = select.select([], [sock], [], idle_limit)
        if not writable:
            break
        sent += sock.send(block[: total - sent])
    return sent


class EchoTest(unittest.TestCase):
    def start(self, *args, **kwargs):
        server = Server(*args, **kwargs)
        self.addCleanup(server.close)
        return server

    def connect(self, server):
        sock = server.connect()
        self.addCleanup(sock.close)
        return sock

    def assert_echoes(self, server, payload=b"ping"):
        sock = self.connect(server)
        sock.sendall(payload)
        self.assertEqual(recv_exactly(sock, len(payload)), payload)

    def test_all_byte_values(self):
        server = self.start()
        self.assert_echoes(server, bytes(range(256)) * 4)

    def test_eight_mebibytes(self):
        server = self.start()
        sock = self.connect(server)
        payload = os.urandom(8 * MIB)
        thread, errors = send_in_background(sock, payload)
        echoed = recv_exactly(sock, len(payload))
        thread.join(TIMEOUT)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(echoed == payload, "echo differs")

    def test_five_hundred_clients(self):
        server = self.start()
        clients = [self.connect(server) for _ in range(500)]
        payloads = [f"client {i};".encode() * 20 for i in range(500)]
        for sock, payload in zip(clients, payloads):
            sock.sendall(payload)
        for sock, payload in zip(reversed(clients), reversed(payloads)):
            self.assertEqual(recv_exactly(sock, len(payload)), payload)

    def test_half_close(self):
        server = self.start()
        sock = self.connect(server)
        payload = os.urandom(4 * MIB)
        thread, errors = send_in_background(sock, payload, then_shutdown=True)
        # Let the server hit its output cap and see the end of stream late.
        time.sleep(0.2)
        self.assertTrue(recv_to_end(sock) == payload, "echo differs")
        thread.join(TIMEOUT)
        self.assertEqual(errors, [])

    def test_abrupt_disconnects(self):
        server = self.start()
        reset = struct.pack("ii", 1, 0)
        for i in range(100):
            sock = server.connect()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, reset)
            if i % 2:
                sock.sendall(b"x" * 65536)
            sock.close()
        # One reset while the server is holding output for the client.
        sock = server.connect()
        flood(sock, 16 * MIB, idle_limit=0.2)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, reset)
        sock.close()
        self.assert_echoes(server)
        self.assertIsNone(server.proc.poll())

    def test_client_that_never_reads(self):
        server = self.start()
        self.assert_echoes(server)
        before = server.rss()
        deaf = self.connect(server)
        flood(deaf, 64 * MIB, idle_limit=1.0)
        self.assertLessEqual(server.rss() - before, 16 * MIB)
        started = time.monotonic()
        self.assert_echoes(server, os.urandom(65536))
        self.assertLess(time.monotonic() - started, 1.0)
        # Paused on backpressure, the server must be waiting and not spinning.
        cpu = server.cpu_seconds()
        time.sleep(0.5)
        self.assertLess(server.cpu_seconds() - cpu, 0.1)

    def test_output_resumes_after_backpressure(self):
        server = self.start()
        sock = self.connect(server)
        sent = flood(sock, 32 * MIB, idle_limit=0.2)
        sock.setblocking(True)
        sock.settimeout(TIMEOUT)
        self.assertEqual(len(recv_exactly(sock, sent)), sent)
        sock.sendall(b"after")
        self.assertEqual(recv_exactly(sock, 5), b"after")

    def check_signal(self, number):
        server = self.start()
        idle = [self.connect(server) for _ in range(20)]
        deaf = self.connect(server)
        flood(deaf, 16 * MIB, idle_limit=0.2)
        server.proc.send_signal(number)
        self.assertEqual(server.proc.wait(2.0), 0)
        for sock in idle:
            self.assertEqual(sock.recv(1), b"")

    def test_sigterm(self):
        self.check_signal(signal.SIGTERM)

    def test_sigint(self):
        self.check_signal(signal.SIGINT)

    def run_to_exit(self, *args):
        return subprocess.run([BINARY, *args], capture_output=True, timeout=TIMEOUT)

    def test_bad_flags(self):
        for args in (
            ["--nope"],
            ["--port"],
            ["--port", "x"],
            ["--port", "65536"],
            ["--bind", "localhost"],
        ):
            result = self.run_to_exit(*args)
            self.assertEqual(result.returncode, 2, args)
            self.assertIn(b"bledis: ", result.stderr, args)
            self.assertEqual(result.stdout, b"", args)

    def test_port_in_use(self):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            result = self.run_to_exit("--port", str(taken.getsockname()[1]))
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"bledis: ", result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_loopback_only_by_default(self):
        server = self.start()
        listening = []
        for table in ("/proc/net/tcp", "/proc/net/tcp6"):
            with open(table) as rows:
                for row in list(rows)[1:]:
                    address, state = row.split()[1], row.split()[3]
                    host, port = address.split(":")
                    if state == "0A" and int(port, 16) == server.port:
                        listening.append(host)
        self.assertEqual(listening, ["0100007F"])

    def test_out_of_descriptors_does_not_spin(self):
        def limit():
            resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))

        server = self.start(preexec_fn=limit)
        clients = [self.connect(server) for _ in range(60)]
        time.sleep(0.2)
        cpu = server.cpu_seconds()
        time.sleep(1.0)
        self.assertLess(server.cpu_seconds() - cpu, 0.2)
        # Existing clients still work, and the queued ones are served once room appears.
        clients[0].sendall(b"first")
        self.assertEqual(recv_exactly(clients[0], 5), b"first")
        for sock in clients[:-1]:
            sock.close()
        clients[-1].sendall(b"last")
        self.assertEqual(recv_exactly(clients[-1], 4), b"last")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: echo_test.py BINARY [unittest options]")
    BINARY = os.path.abspath(sys.argv.pop(1))
    unittest.main()
