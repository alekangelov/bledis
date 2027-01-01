# Bledis plan

Bledis is a Redis-compatible database written in Blood, with disk persistence and a
management UI in the same binary. This file records the design. `PROGRESS.md` records the state.

## Existing projects

Checked on 2027-01-01 through GitHub search, `awesome-blood` and web search. Facts come from each
project's README; none of them has been run or measured here.

| Project | Saves to disk | Management UI |
|---|---|---|
| `qnoox/bloodkv` | Yes, with power-loss simulation and kill tests | Yes, in the browser, same binary |
| `mcroydon/bloodkey` | RDB and AOF | Terminal only |
| `SnaetWarre/Pulse` | RDB and AOF | None mentioned |
| `armancharan/bcache` | RDB, AOF and a checksummed log | None mentioned |
| `JeshuaCastro/redblood` | AOF | None mentioned |
| `Bloodstride-Labs/bloodkv` | Snapshots | None mentioned |
| `nbbaier/platelet` | AOF | None mentioned |
| `rodrigooler/rdboxdb` | No | None mentioned |
| `DhanushNehru/bodydouble` | No, a stand-in for tests | Yes, for its caught mail |

`qnoox/bloodkv` is the closest. It lists more than 420 commands, a dashboard, time travel, SQL and
clustering, so Bledis cannot claim to be first or to be the most complete. What it aims for instead:

- One focused job: a small database whose storage behavior is documented and easy to check.
- Corruption is never skipped silently. Damage before the last log record stops startup and names
  the file and byte offset.
- A UI built for operating the server: keyboard first, smooth at 1 million keys, with the
  persistence state as a main screen.
- Published benchmarks that include the losses, with exact commands.

These are goals until tests and measurements support them.

## Modules

| Module | Job | May depend on |
|---|---|---|
| `bledis.net` | Listener, event loop, connections, backpressure | std only |
| `bledis.resp` | RESP parsing and replies, input limits | std only |
| `bledis.store` | Keys, values, expiry, scan cursors | std only |
| `bledis.cmd` | Command table, argument checks, execution | `resp`, `store` |
| `bledis.persist` | Log, snapshots, compaction, recovery | `store` |
| `bledis.ui` | HTTP server, token, API, embedded assets | `cmd`, `store`, `persist` |
| `bledis.main` | Flags, startup, shutdown | all |

Parsing, storage and recovery stay free of sockets so they can be tested and fuzzed directly.

## Main decisions

1. **One thread owns the data.** Commands run one at a time in one `std.sys.Poll` loop, so commands
   are atomic without locks. Slow disk work goes to other threads.
2. **Replies wait for the disk in `always` mode.** Each loop turn runs all ready commands, appends
   their records, syncs once, then releases the replies. Clients share that sync.
3. **Own file formats.** Each has a magic number and version, and a checksum per record. They will
   be specified in `docs/FORMATS.md` before they are implemented.
4. **Snapshot consistency is open.** Candidates are `fork` with copy-on-write memory, and walking
   the table in slices while keeping the old value of any key changed before the walk reaches it.
   The second avoids forking a process with threads and avoids a pause that grows with memory.
   Milestone 2 starts with an experiment that decides this.
5. **UI assets are generated into a Blood source file** by a build script, because no file
   embedding feature was found in Blood 0.0.30. To be confirmed in Milestone 3.
6. **Hash keys come from clients,** so the key table must resist collision attacks. Blood's `Map`
   is unseeded; `std.SecureMap` is seeded. Milestone 1 measures it before choosing.

## Milestone 1 order

1. Echo server: event loop, backpressure, clean shutdown.
2. RESP2 parser with limits, plus a fuzz test.
3. Store with expiry and a scan cursor that survives table growth.
4. Commands in groups, each compared with real Redis as it lands.
5. INFO, CONFIG, COMMAND, CLIENT and SLOWLOG basics.
6. `redis-cli`, `redis-benchmark`, two client libraries, then `COMPATIBILITY.md`.

## Testing

- Blood unit tests next to the code.
- Python tests that start the real binary, using only the standard library.
- A comparison test that sends the same commands to Bledis and to Redis 8.12.2 and compares raw
  reply bytes.

Redis is used only as a built program to compare against. Its source code is not read.
