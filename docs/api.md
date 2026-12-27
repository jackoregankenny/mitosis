# Control API

Run the [server](README.md) and talk to `machines/api.sock`. The client adds `/v1` to these paths.

| Request | Body | |
|---|---|---|
| `POST /v1/machines` | `from` (`"base"`), `count`, `ports`, `internet` (false), `ttl_s` | Starts machines from a snapshot. If one fails, the others are ended again. |
| `GET /v1/machines`, `GET /v1/machines/ID` | | State, ports, memory |
| `DELETE /v1/machines/ID` | | |
| `POST …/ID/exec` | `cmd`, `env`, `cwd`, `stdin`, `timeout_ms`, `stream` | Runs a program. With `stream`, one line of JSON for each piece of output. |
| `GET`, `PUT …/ID/files?path=&mode=` | the file | Reads or writes a file of any size |
| `POST …/ID/pause`, `POST …/ID/resume` | | |
| `POST …/ID/snapshot` | `name`, `verify`, `durable` (false) | Saves memory and disk. The machine carries on. |
| `POST …/ID/fork` | as for a new machine, plus `durable` (false) | Copies a running machine. The temporary snapshot can wait for the drive |
| `GET …/ID/console` | | The opening megabyte that it printed |
| `GET /v1/snapshots`, `GET`, `DELETE /v1/snapshots/NAME` | | |
| `GET /v1/health` | | |

**Snapshots** hold only what changed. The new memory file is an APFS clone of the one that the machine came from, and only the pages that the guest has written to since are saved over it. macOS already knows which those are. If it has compressed any of the machine's memory, or if you ask for `verify`, every page is compared with the original instead, which takes longer. Any snapshot can be deleted at any time: whatever was made from it keeps the blocks it needs.

**A snapshot that was reported as saved can still be lost** if the power fails soon after, or if the drive turns out to be full underneath, as it can be under a sparse disk image. That is because Mitosis does not wait for the drive. With `"durable": true` it does, and the request fails if the drive does not take everything. The machine stands still meanwhile. `mitosis freeze --durable` does the same.

**Machines outlive the server.** Each is a process of its own, and all state is in the folder. Kill the server, start it again, and it finds them. They do not outlive a restart of the Mac, but snapshots do.

**States.** A machine is `running`, `paused`, `off`, or `unresponsive` if its process is there but does not answer within three seconds. The process holds a lock on `machines/ID/lock` for as long as it lives, so one that hangs is never taken for one that ended. `DELETE` kills the process, and removes the folder once the lock is free. If that takes more than ten seconds it fails and leaves the folder. An order that got no answer, such as `pause`, is not carried out later: it is void after two and a half seconds. The exception is a process that hung in the middle of an order. While a long snapshot is being written, a machine can look unresponsive. A server handles up to 1024 requests at once, open streams included, or half of the processes that the system allows you.

**Access.** The socket is open to your user only. `--listen PORT` adds 127.0.0.1, where each request needs the token in `DIR/token`. Machines reach the internet only if created with `"internet": true`. There is no TLS and there are no separate users.
