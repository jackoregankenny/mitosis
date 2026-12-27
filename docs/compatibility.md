# What works with Mitosis unchanged

Other people's clients for Firecracker and E2B, run against Mitosis on 26 December 2026. Every "works" and "refused" below comes from a run on one Mac (Apple M4 Pro, macOS 26), by `tests/clients.py`, `tests/sandbox.py` and `tests/sandbox.mjs`. No line of a client's own source was changed.

The adapters implement subsets of both APIs.

## In one sentence

Firecracker:

> On an Apple silicon Mac, Firecracker's own Go SDK can boot, pause, snapshot and restore a Mitosis machine, with one CPU and Mitosis' own network instead of TAP.

E2B:

> E2B's Python and JavaScript packages can create, fork, pause and snapshot sandboxes on your own Mac, after you change three settings.

The archived Go SDK uses the macOS stubs below.

## Firecracker clients

| Client | Result | What you change |
|---|---|---|
| [firecracker-go-sdk](https://github.com/firecracker-microvm/firecracker-go-sdk), last commit `ef254567` (archived November 2026) | works with changes | network policy, stub files to compile on macOS |
| [firectl](https://github.com/firecracker-microvm/firectl), last commit `bca0fabf`, with Go SDK 1.0.0 (archived November 2026) | works with changes | `-t` (its default asks for SMT), network name, stub files to compile on macOS. `SIGTERM` does not stop the machine, `SIGQUIT` does |
| [fc-sdk](https://github.com/arcboxlabs/firecracker-client) 0.2.3 for Rust | works | nothing for boot, vsock and snapshots. Its network was not tried |
| [node-firecracker](https://github.com/SourceRegistry/node-firecracker) 1.5.0 for Node | works with a change | network name |

What was tried:

| | Go SDK | firectl | fc-sdk | node-firecracker |
|---|---|---|---|---|
| Starts the program itself | yes | yes | yes | it never does |
| Boot, with an ext4 root drive | yes | yes | yes | yes |
| Console | yes | yes | not tried | output only |
| Vsock | yes | yes | yes | yes |
| Network `mitosis` | yes | yes | not tried | yes |
| Log | yes | yes | option accepted | request accepted |
| Pause and resume | yes | it has none | yes | yes |
| Create and load a snapshot | yes | it has none | yes | yes |

The changes:

- **Program.** `tools/firecracker` passes its arguments on to `mitosis firecracker`. Put it in `PATH`, or give a client its path.
- **Network.** Ask for `"host_dev_name": "mitosis"` instead of a TAP device. The guest is 10.0.2.15/24. See [firecracker.md](firecracker.md).
- **CPUs.** On ARM choose 1–32 CPUs and set `smt` to false.
- **Stub files.** The Go SDK and firectl do not compile on macOS by themselves, because three packages they use are for Linux: `containernetworking/plugins`, `vishvananda/netlink` and `golang.org/x/sys/unix`. `tests/clients/setup-go.sh` adds a small file to a copy of each.
- **Old vsock file.** Before you load a snapshot, delete the socket file that the first machine left. Firecracker's source shows that it needs this too.

These earlier client runs predate SMP, rate limits, MMDS and differential snapshots. See [current API coverage](firecracker.md) for what works now.

| Asked for | By |
|---|---|
| A TAP device, two CPUs, SMT | Go SDK, firectl (TAP also by node-firecracker) |
| Balloon, metadata service, changing a drive while the machine runs | Go SDK, fc-sdk, node-firecracker |
| Rate limits, dirty page tracking | Go SDK |
| Diff snapshots, PCI | fc-sdk |
| `SendCtrlAltDel` | firectl, fc-sdk, node-firecracker |
| CPU templates | firectl |

The jailer, CNI and network namespaces do not work, and fail in the client before it reaches Mitosis: macOS has no network namespaces. The [Linux jailer](jailer.md) runs on Linux only.

The Go SDK ignores its own `vsock.WithRetryTimeout`: without a context that ends, a dial to a port nobody listens on tries for ever.

## E2B packages

| Client | Result | What you change |
|---|---|---|
| `e2b` 2.68.1 for Python | works for a part of its calls | three settings |
| `e2b` 2.68.0 for JavaScript | works for a part of its calls | three settings |
| `e2b-code-interpreter` 2.11.16 for Python, `run_code` | Python code only | three settings, the agent disk, and one script to make the template |
| `@e2b/code-interpreter` 2.9.1 for JavaScript, `runCode` | Python code only | the same |

The settings are `E2B_API_URL`, `E2B_SANDBOX_URL` and `E2B_API_KEY`. [SANDBOX.md](../SANDBOX.md) lists the calls.

`run_code` is not Jupyter here. A small Python server in the sandbox ([guest/run_code.py](../guest/run_code.py)) keeps variables, streams output, reports errors and has separate contexts. There are no charts, no other languages and no preinstalled data packages.

`guest/disk.sh agent` makes a disk with bash, python3, pip, git, node, npm, curl and sudo. The guest sees 177 MB used, and the file takes 308 MB on the Mac.

## Larger gaps

- Firecracker on macOS: TAP and CNI networks, the jailer, memory served by another process and PCI.
- E2B: terminals (`pty`), `watch_dir`, pause on timeout, network rules, MCP, building templates, volumes, metrics, upload and download links, other CPU and memory sizes, Debian and `apt`, and a full Jupyter.

## Not checked

- Linux hosts. All runs were on a Mac.
- The same clients against Firecracker itself. What is said about it comes from its source and documentation, version 1.19.0.
- Other versions of these clients.

## Run it again

```sh
./guest/disk.sh nodejs npm git
DISK=out/agent-disk ./guest/disk.sh agent
./tests/clients.py vmlinux                      # needs Go, Rust, Node and the internet; about 1 GB in out/.clients
DISK=out/agent-disk ./tests/sandbox.py
DISK=out/agent-disk ./tests/sandbox.mjs
```
