## Sandboxes for AI agents: E2B's API

**Before you copy a machine** — Firecracker snapshots and the CLI commands `mitosis freeze` and `mitosis fork` do not check for logins. Every snapshot and fork copies API keys passed into the guest as environment variables. Start from a clean machine before sharing a copy.

Code written for [E2B](https://github.com/e2b-dev/E2B) can run against Mitosis on your own computer. `mitosis serve --e2b`
answers E2B's unmodified Python and JavaScript packages for the calls in the table below. Everything else fails with an
error that says so.

```sh
./out/mitosis serve ~/machines out/vmlinuz out/initrd.gz --disk out/disk --e2b 3000

export E2B_API_URL=http://127.0.0.1:3000
export E2B_SANDBOX_URL=http://127.0.0.1:3000
export E2B_API_KEY=$(cat ~/machines/token)
```

```python
from e2b import Sandbox

box = Sandbox.create(timeout=300, envs={"MODE": "test"})
box.files.write("hello.js", "console.log('hello', process.env.MODE)")
print(box.commands.run("node hello.js").stdout)      # hello test
copies = box.fork(count=5, timeout=60)               # files, memory and running programs included
```

Leave `E2B_DEBUG` unset: with it the packages skip creating and ending sandboxes. E2B marks the two URL settings as
deprecated, so a later version may need another way in. A state folder from before this feature has a guest without the
new agent: run `guest/build.sh` and begin a new folder.

[examples/agent.py](examples/agent.py) is an agent that tries several fixes at once: it forks one warm sandbox per
attempt, tests each, keeps the best copy and goes on from there. It asks no model and needs no account.

### What works

Checked with `e2b` 2.68.1 for Python by `tests/sandbox.py`. "JS too" means that `tests/sandbox.mjs` did the same with
`e2b` 2.68.0 for JavaScript.

| Call | |
|---|---|
| `Sandbox.create` | `template`, `timeout`, `envs`, `metadata`, `allow_internet_access`. JS too |
| `connect`, `pause`, `kill`, `set_timeout`, `get_info`, `is_running` | JS too |
| `Sandbox.list` | by metadata and state, in pages. JS too |
| `fork` | up to the package's own limit of 20 copies. All are made, or none. JS too |
| `create_snapshot`, `list_snapshots`, `delete_snapshot` | a snapshot's name is a template for `create`. JS too |
| `commands.run` | `cwd`, `envs`, `user`, `timeout`, `stdin`, `shell`, callbacks, exit codes, `background`. JS too |
| `commands.list`, `connect`, `kill`, `send_stdin`, `stream_input`, `close_stdin` | programs outlive the connection that started them. JS too, except `stream_input` |
| `files.write`, `write_files`, `read`, `list`, `exists`, `get_info`, `make_dir`, `rename`, `remove` | JS too |
| `get_host(port)` | `PORT-ID.localhost:3000`, plain HTTP. Browsers and curl resolve such names to this computer. JS too |
| `git` | `git.init` was tried; the rest only runs `git` commands |
| `run_code` of `e2b-code-interpreter` | Python only, after the steps below. JS too |

The E2B packages use quick snapshots. A direct POST to `/sandboxes/ID/snapshots` can include `"durable": true` alongside `name` to wait for the drive. E2B forks use a quick temporary snapshot.

### What agents expect

Agents often expect bash and Python. This makes a disk with bash, python3, pip, git, node, npm, curl and sudo without a
password. The guest sees 177 MB used; the file takes 308 MB on the Mac.

```sh
DISK=out/agent-disk ./guest/disk.sh agent
./out/mitosis serve ~/agents out/vmlinuz out/initrd.gz --disk out/agent-disk --e2b 3000
```

For `run_code`, make its template once, with the three settings above and E2B's package installed:

```sh
python examples/code_interpreter.py
```

It keeps variables, streams output and has separate contexts. It is a small Python server, not Jupyter: no charts, no
other languages and no data packages until you install them.

Each sandbox has up to eight Python contexts including the default, with one active run and four waiting requests per context.
Excess requests get HTTP 429. The SDK closes the execution connection on timeout. Closing it interrupts the run.
If the worker does not stop within half a second, the interpreter replaces it and its variables are lost.

### What is refused

| Call | Error |
|---|---|
| `lifecycle` (pause on timeout, resume on traffic), `network`, `iam`, `mcp`, `volume_mounts` | 400 |
| CPUs and memory other than 1 and 512 MB | 400 |
| `pause`, `connect` or `create_snapshot` without memory | 400 |
| Templates that are not snapshots of this server | 404 |
| Building templates, volumes, secrets, `get_metrics`, `update_network` | 501 |
| `pty`, `files.watch_dir` | unimplemented |
| `files.write` with `gzip`, or with `metadata` | 501, or refused by the package |
| `upload_url`, `download_url` | they are made without asking the server, and 400 when used: with `E2B_SANDBOX_URL` they do not name the sandbox |
| `run_code` in another language than Python | 400 |

### What differs from E2B

- The guest is Alpine with what `guest/disk.sh` was told to install, not Debian. There is no Python and no `sudo` unless
  you add them, for example with `guest/disk.sh agent`; use `user="root"`. Without bash, commands that ask for `/bin/bash` get BusyBox's `sh`, so bash's own
  syntax fails.
- `kill` and a command's `timeout` end everything in the command's process group, not only the shell.
- A command is over when its shell is, even if something it left behind still holds its output.
- A paused sandbox stays in this computer's memory. It does not survive a restart.
- `timeout` can be up to a year. 0 counts as 1 second.
- `get_host` asks for no key: whoever can connect to 127.0.0.1 and knows the sandbox's random ID can use the port.
- Users inside a sandbox are not protected from each other: any program in it can ask the agent, which is root.

### Whom a request reaches, and with which keys

The packages keep connections open and use them again, for the server and for sandboxes alike. A program in a sandbox must
not learn the API key that way, nor answer for the server, so every request finds its own way:

- Each connection carries one request and one answer, and then closes. Anything after them is dropped.
- `Host` must be `localhost`, `127.0.0.1` or `PORT-ID.localhost`, with any port. Other names get a 400, so that a web page
  whose name leads to this computer cannot use the server. A container that says `host.docker.internal` needs to set
  `Host` itself. A name and routing headers that disagree get a 400 too.
- The proxy removes any request header containing the API key or a current sandbox token. A request for a port that the packages' own headers route loses `X-API-Key` and
  `X-Access-Token`. One sent to `PORT-ID.localhost` keeps them, because the program there may have keys of its own, unless
  they are this server's. Only headers are filtered, so what you put in a URL, a body or an environment variable reaches the program in the sandbox.
- What a sandbox answers is read and written out afresh. What is not proper HTTP becomes a 502. Interim answers and
  trailers are dropped. In either direction, the proxy removes fields named by `Connection` and supplies its own framing.
- WebSockets and other upgrades work at `PORT-ID.localhost`, when both sides send `Connection: Upgrade` and the program selects an offered protocol. From then on the
  bytes pass through unseen.

Requests and answers must use HTTP/1.0 or HTTP/1.1. Answer status codes range from 100 to 599.
A request's head must arrive within 10 seconds. While the request is incomplete or waiting to be written to the guest,
five minutes without movement in either direction ends the connection. This upload limit does not apply after a protocol switch.
Except for interpreter execution on port 49999, on either route a client that finishes its request and closes only its writing side still gets
its answer, as long as something moves at least once a minute. If bytes are waiting for the client, five minutes without a successful write ends the connection. A guest may otherwise take as long as it needs to start answering an open client. Up to 1024 requests are handled at once, streams and open ports included, or half
of the processes that the system allows you, if that is less. Those beyond get a 503.

This is an experiment for local use. It has had no security review, serves only 127.0.0.1, and is not meant for
production.
