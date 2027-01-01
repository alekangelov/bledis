#!/usr/bin/env python3
"""Differential test of the RESP parser: the same bytes go to real Redis and to
tools/resp_tool.sh, and the reply bytes and whether the connection closes must match.

Only PING, ECHO and unknown commands are sent, which the tool answers as Redis does.
Needs redis-server on PATH (. tools/env.sh).
"""
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "build", "resp_tool", "bin")
QUIET = 0.3  # seconds without a byte after which Redis has said all it will

PING = b"*1\r\n$4\r\nPING\r\n"


def echo(arg):
    return b"*2\r\n$4\r\nECHO\r\n$%d\r\n%s\r\n" % (len(arg), arg)


# (name, bytes sent)
CASES = [
    ("multibulk ping", PING),
    ("inline ping", b"PING\r\n"),
    ("inline ping, bare LF", b"PING\n"),
    ("pipeline", PING + b"PING\r\n" + echo(b"x") + PING),
    ("binary argument", echo(b"\x00\r\n\xff *$")),
    ("empty argument", echo(b"")),
    ("empty command name", b"*1\r\n$0\r\n\r\n"),
    ("quoted empty word", b'""\r\nPING\r\n'),
    ("quoted empty command with argument", b'"" x\r\n'),
    ("*0", b"*0\r\nPING\r\n"),
    ("*-1", b"*-1\r\nPING\r\n"),
    ("*-100", b"*-100\r\nPING\r\n"),
    ("*int64 min", b"*-9223372036854775808\r\nPING\r\n"),
    ("empty inline lines", b"\r\n\n   \r\nPING\r\n"),
    ("*01", b"*01\r\n"),
    ("*+1", b"*+1\r\n"),
    ("*-0", b"*-0\r\n"),
    ("*0000", b"*0000\r\n"),
    ("space before count", b"* 1\r\n"),
    ("space after count", b"*1 \r\n"),
    ("no count", b"*\r\n"),
    ("letter count", b"*x\r\n"),
    ("count above int64", b"*9223372036854775808\r\n"),
    ("count below int64", b"*-9223372036854775809\r\n"),
    ("count above int32", b"*2147483648\r\n"),
    ("count at our limit", b"*1048576\r\n"),
    ("LF only after count", b"*1\n$4\r\nPING\r\n"),
    ("CR CR after count", b"*1\r\r$4\r\nPING\r\n"),
    ("CR x after count", b"*1\rx$4\r\nPING\r\n"),
    ("CR x after length", b"*1\r\n$4\rxPING\r\n"),
    ("LF LF after data", b"*1\r\n$4\r\nPING\n\n"),
    ("junk after data", b"*1\r\n$4\r\nPINGxx" + PING),
    ("short length", b"*1\r\n$4\r\nPINGPONG\r\n"),
    ("type +", b"*1\r\n+4\r\n"),
    ("type CR", b"*1\r\n\r\n"),
    ("type LF", b"*1\r\n\n\r\n"),
    ("type NUL", b"*1\r\n\x00\r\n"),
    ("type 0xff", b"*1\r\n\xff\r\n"),
    ("type space", b"*1\r\n \r\n"),
    ("type after a good command", PING + b"*1\r\nPING\r\n"),
    ("$-1", b"*1\r\n$-1\r\n"),
    ("$-0", b"*1\r\n$-0\r\n"),
    ("$01", b"*1\r\n$01\r\n"),
    ("$+4", b"*1\r\n$+4\r\n"),
    ("$ 4", b"*1\r\n$ 4\r\n"),
    ("$x", b"*1\r\n$x\r\n"),
    ("$ empty", b"*1\r\n$\r\n"),
    ("NUL in length", b"*1\r\n$4\x00\r\nPING\r\n"),
    ("length above 512 MiB", b"*1\r\n$536870913\r\n"),
    ("length of 512 MiB", b"*1\r\n$536870912\r\n"),
    ("error after pipeline", PING + b"*x\r\n" + PING),
    ("unfinished count", b"*1\r"),
    ("unfinished data", b"*1\r\n$4\r\nPI"),
    ("unfinished inline", b"PING"),
    ("hex and escapes", b'ECHO "a\\x41\\n\\r\\t\\b\\a\\q\\\\z"\r\n'),
    ("upper hex", b'ECHO "\\xFf\\xaB"\r\n'),
    ("single quotes", b"ECHO 'a\\'b\\nc'\r\n"),
    ("short hex", b'ECHO "\\x4"\r\n'),
    ("bad hex", b'ECHO "\\xzz"\r\n'),
    ("quote opens mid word", b'ECHO a"b c"\r\n'),
    ("single quote opens mid word", b"ECHO a'b c'\r\n"),
    ("quote in command name", b'EC"HO" a\r\n'),
    ("backslash outside quotes", b"ECHO a\\ b\r\n"),
    ("missing double quote", b'ECHO "abc\r\n'),
    ("missing single quote", b"ECHO 'abc\r\n"),
    ("text after double quote", b'ECHO "a"b\r\n'),
    ("text after single quote", b"ECHO 'a'b\r\n"),
    ("two quoted parts", b'ECHO a"b"c\r\n'),
    ("lone quote", b'ECHO "\r\n'),
    ("trailing backslash", b'ECHO "a\\\r\n'),
    ("tab separates", b"ECHO\ta\r\n"),
    ("CR separates", b"ECHO\ra\r\n"),
    ("VT does not separate", b"ECHO\x0ba\r\n"),
    ("FF does not separate", b"ECHO\x0ca\r\n"),
    ("VT before a word", b"\x0bPING\r\n"),
    ("VT alone as word", b"ECHO \x0b\r\n"),
    ("VT after quote", b'ECHO "a"\x0bb\r\n'),
    ("CR after quote", b'ECHO "a"\rb\r\n'),
    ("double CR", b"ECHO a\r\r\n"),
    ("surrounding spaces", b"  PING  \r\n"),
    ("NUL in inline", b"ECHO a\x00b\r\nPING\r\n"),
    ("NUL in quotes", b'ECHO "a\x00b"\r\n'),
    ("NUL after quote", b'ECHO "a"\x00\r\n'),
    ("NUL in count", b"*1\x00\r\nPING\r\n"),
    ("CR LF in unknown name", b'"FO\\r\\nO" a\r\n'),
    ("LF in unknown argument", b"*2\r\n$3\r\nFOO\r\n$3\r\na\nb\r\n"),
    ("inline at 64 KiB", b"ECHO " + b"a" * 65531 + b"\r\n"),
    ("inline over 64 KiB, unterminated", b"a" * 65537),
    ("inline 64 KiB, unterminated", b"a" * 65536),
    ("NUL in long inline", b"\x00" + b"a" * 70000),
    ("count line over 64 KiB", b"*" + b"1" * 65536),
    ("count line at 64 KiB", b"*" + b"1" * 65535),
    ("length line over 64 KiB", b"*1\r\n$" + b"1" * 65536),
    ("length line at 64 KiB", b"*1\r\n$" + b"1" * 65535),
    ("long line without $", b"*1\r\n" + b"x" * 70000),
]

# Where Bledis is meant to differ: (name, bytes, Redis's answer, ours), each answer (reply, closed).
TOO_BIG_INLINE = b"-ERR Protocol error: too big inline request\r\n"
TOO_BIG_COUNT = b"-ERR Protocol error: too big mbulk count string\r\n"
BAD_COUNT = b"-ERR Protocol error: invalid multibulk length\r\n"
DIFFERENCES = [
    # We cap a request at 1,048,576 arguments; Redis takes up to 2^31-1.
    ("argument limit", b"*1048577\r\n", (b"", False), (BAD_COUNT, True)),
    # Redis only applies the line limit while the line end has not arrived, so its answer depends
    # on how the bytes were split. Ours does not.
    ("terminated long inline", b"ECHO " + b"a" * 65532 + b"\r\n",
     (b"$65532\r\n" + b"a" * 65532 + b"\r\n", False), (TOO_BIG_INLINE, True)),
    ("terminated long count line", b"*" + b"1" * 70000 + b"\r\n",
     (BAD_COUNT, True), (TOO_BIG_COUNT, True)),
]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ask_redis(port, request):
    reply, closed = b"", False
    with socket.create_connection(("127.0.0.1", port)) as s:
        s.settimeout(QUIET)
        try:
            s.sendall(request)
            while True:
                data = s.recv(65536)
                if not data:
                    closed = True
                    break
                reply += data
        except socket.timeout:
            pass
        except ConnectionError:
            closed = True
    return reply, closed


def ask_bledis(request, chunk=None):
    args = [TOOL, "parse"] + ([str(chunk)] if chunk else [])
    done = subprocess.run(args, input=request, capture_output=True, timeout=60)
    if done.returncode not in (0, 3):
        raise RuntimeError("tool exited %d: %r" % (done.returncode, done.stderr[-2000:]))
    return done.stdout, done.returncode == 3


def short(answer):
    reply, closed = answer
    shown = repr(reply) if len(reply) <= 120 else repr(reply[:120]) + "... (%d bytes)" % len(reply)
    return shown + (" closed" if closed else " open")


def main():
    subprocess.run([os.path.join(ROOT, "tools", "resp_tool.sh")], check=True)
    port = free_port()
    failures = 0
    with tempfile.TemporaryDirectory() as scratch:
        server = subprocess.Popen(
            ["redis-server", "--port", str(port), "--bind", "127.0.0.1", "--save", "",
             "--appendonly", "no", "--dir", scratch],
            stdout=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    socket.create_connection(("127.0.0.1", port)).close()
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("redis-server did not start")
            expected = [(n, r, None, None) for n, r in CASES] + DIFFERENCES
            for name, request, redis_differs, ours_differs in expected:
                redis = ask_redis(port, request)
                # Small requests are also fed byte by byte and in sevens.
                chunks = [None, 1, 7] if len(request) < 1000 else [None, 4096]
                for chunk in chunks:
                    ours = ask_bledis(request, chunk)
                    if redis_differs is None:
                        ok = ours == redis
                    else:
                        ok = redis == redis_differs and ours == ours_differs
                    if not ok:
                        failures += 1
                        print("FAIL %s (chunk %s)\n  redis  %s\n  bledis %s"
                              % (name, chunk, short(redis), short(ours)))
                        break
        finally:
            server.terminate()
            server.wait()
    print("%d cases, %d documented differences, %d failures"
          % (len(CASES), len(DIFFERENCES), failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
