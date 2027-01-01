# Progress

Read this first in a new session, then `docs/PLAN.md` for the design.

## State

- Current milestone: 1, core server.
- Done: toolchain, project scaffold, survey of existing projects, plan, TCP echo server.
- Commands for Milestone 1 are listed in `docs/M1-COMMANDS.md`.
- In progress, in parallel: RESP2 parser on branch `resp`, key store on branch `store`. Each has a
  git worktree in the session's scratch folder. If that folder is gone, run `git worktree prune`
  and continue from the branch. Review, then merge both into `main`.
- Next: the command layer, which needs per-connection state in `bledis.net.Handler`.
- Known gap: the event loop does not cap a client's input buffer. The protocol layer must do it.

## Setup on this machine

No root access was used. Everything is under `~/.local`, and `. tools/env.sh` puts it on `PATH`.

| Tool | Version | Location |
|---|---|---|
| Blood | 0.0.30, pinned in `package.blood` | `~/.local/blood` |
| Clang | 23.1.7, unpacked from Arch packages | `~/.local/clang-23` |
| Redis, for comparison only | 8.12.2, core without modules | `~/.local/redis-8.12.2` |

The system had no Clang, and Blood needs version 16 or newer.

The disk is 98% full, with about 11 GB free. Check space before the crash tests and benchmarks.

## Commands

```sh
. tools/env.sh
blood check && blood lint && blood test
blood build -o build/bledis
python3 tests/echo_test.py build/bledis
```

## Rules to keep

- Remote `origin` is `git@github.com:alekangelov/bledis.git`. Never push without asking.
- Commit locally after each working step.
- Never weaken a test, and never invent a benchmark number.
- Do not read or copy Redis source code.
- Stop after Milestone 4 and show the result.

## Blood notes

- Releases come almost daily and break compatibility. Stay on the pin; upgrade on purpose.
- `Map` is not safe for keys chosen by clients. Use `std.SecureMap` or a seeded table.
- `PollEvent.hangup` is also set when a client only closes its sending side. It does not mean the
  connection is dead, although Blood's `kqueue_server` example treats it that way.
- `self` is not a valid name; trait methods name their receiver, as in `mut h: Self`.
- Blood reports a signal through a pollable descriptor, so shutdown runs inside the event loop.
