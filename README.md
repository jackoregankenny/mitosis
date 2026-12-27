# Mitosis

A microVM monitor written in [Blood](https://github.com/anomalyco/blood) that forks running Linux guests.

Apple silicon Macs · ARM64 Linux in progress (tested only in a VM on a Mac) · x86-64 Linux in progress (tested on a rented AMD server).

[![One live VM forks into 100. Watch the full film.](art/fork.gif)](https://github.com/jackoregankenny/mitosis/releases/download/v0.1.0/mitosis.mp4)

**Unaudited. Do not run untrusted code.**

## Build and run

Use an Apple silicon Mac with Xcode Command Line Tools or a [Linux host with KVM](docs/start.md#linux). From the checkout, the wrapper installs the pre-alpha Blood 0.0.23 toolchain locally, fetches Alpine and builds the monitor.

```sh
./mitosis run 'uname -s'
```

The guest prints `Linux`. To install just the compiler, run `./tools/bootstrap.sh`.

## Fork and snapshots

On an M4 Pro, **47.7 ms** elapsed from stopping the original VM to all 100 copies being ready to run (median of three). That excludes shell responses. On the rented AMD host below, one fork request produced 100 distinct guest replies in **3.5 s**.

```sh
./out/mitosis freeze out/vmlinuz out/initrd.gz out/checkpoint
./out/mitosis fork out/checkpoint 1 'echo resumed'
```

The raw commands above use Mac build paths. [Saved images](SAVED.md) · [Live fork client](examples/copy.py) · [Snapshot format](docs/design.md#snapshot-format).

## Memory pool

Set one RAM budget. VMs grow and shrink inside it.
With `--memory` on macOS and x86-64 Linux, a VM created from `base` without `memory_mb` can use up to seven eighths of the pool, capped at 32 GiB. Pools of 1 GiB or less keep the 512 MiB default, capped at the pool total. ARM64 Linux keeps the 512 MiB default.
Set `memory_mb` to choose a ceiling without reserving that much RAM.
The [warden](POOL.md) measures private footprint, requests balloon reclaim and can suspend a growing guest.

On macOS with ld.lld installed, start a server.

```sh
./tools/build-linux.sh && ./guest/build.sh
./out/mitosis serve out/s out/vmlinuz out/initrd.gz --memory 2G
```

Query the budget from another shell.

```sh
curl -fsS --unix-socket out/s/api.sock http://m/v1/pool
```

## Firecracker API

On ARM64 Linux, **91 of 93** [side-by-side checks](tests/gate/README.md) matched Firecracker v1.19.0. The differences were `log` and `log-fifo`. Mitosis reports source locations in `.blood` files instead of `.rs` files.

On x86-64 with default networking, two runs matched **90 and 89 of 93**. Besides `log` and `log-fifo`, each run lost one check because the reference Firecracker refused a connection, and one run lost a check to a race in the probe. Each of these matched in the other run.

On ARM64 Linux, pool fault injection, API, balloon and metrics flush tests passed. All 400 proxy streams completed. [Pool limits](#limits) still apply.

On nested AMD EPYC, x86-64 passed boot, eight four-vCPU copies, full and incremental snapshots of a 4 GiB guest, balloon, API and a 100-way fork.

[API reference](docs/firecracker.md) · [Client compatibility](docs/compatibility.md) · [Native API](docs/api.md)

## E2B and agents

The [E2B adapter](SANDBOX.md) serves sandbox lifecycle, command and file APIs on loopback. [MCP](docs/mcp.md) uses stdio. **Experimental:** [agent relocation](docs/live.md) runs the agent inside the guest. Tested with a stand-in model, never with a real login.

## Performance

Median milliseconds over 30 alternating runs per monitor on one rented AMD EPYC 9255 server with 4 vCPUs, 8 GB RAM and nested KVM. Ubuntu 24.04, Linux 7.0.0-44-generic, host THP set to `madvise`. Same Alpine 7.3.11 kernel, initrd, read-only disk and command line, one vCPU and 256 MiB per guest.

| Boot configuration | Operation | Mitosis | Firecracker 1.19.0 |
|---|---|---:|---:|
| Default | Boot | 245 | 824 |
| Default | Full snapshot | 157 | 375 |
| Default | Restore ×1 | 52 | 51 |
| Default | Restore ×8 | 112 | 100 |
| Transparent huge pages | Boot | 271 | 243 |
| Transparent huge pages | Full snapshot | 149 | 335 |
| Transparent huge pages | Restore ×1 | 61 | 55 |
| Transparent huge pages | Restore ×8 | 117 | 110 |

Boot runs from `InstanceStart` to the guest’s `READY` line. Both monitors sync snapshot files. Restore runs from API readiness to a distinct shell reply from every guest. Firecracker won both restore sizes and boot with transparent huge pages requested on both sides.

Nested virtualization adds substantial overhead for both monitors. Firecracker [reports boot times under 125 ms](https://firecracker-microvm.github.io/) on bare metal. We didn’t run a matched bare-metal comparison.

**1,000 idle VMs** restored from one snapshot (96 MiB, one vCPU each) took 23.17 s of active launch time. Including sampling and rechecks, the last guest answered at 162.22 s. Host `MemAvailable` fell by 2,507 MiB, about 2.5 GiB. [Benchmark tools](bench/README.md).

## Design

[One keeper per VM](docs/design.md) owns the vCPU threads, device state and control socket. A server restart leaves those processes running. Fork clones the disk and maps snapshot RAM copy-on-write.

I’m still skeptical of Blood. It was fun.

## Limits

- On nested ARM64 Linux, forks were slow. 25 copies took 13.5 s, 50 took 35 s, and 100 did not finish within a minute.
- On ARM64 Linux, guests of any size can freeze when the host runs short of memory. Seen in a virtual machine on a Mac; not tested on a real ARM server. Leave plenty of memory free, and don't rely on the memory pool there yet.
- Many busy guests with more virtual CPUs than the host has can take over 5 seconds to answer.
- On x86-64 a guest hands back less memory after each round of filling and freeing it. The latest three rounds returned 429, 121 and 85 MiB. Saved memory matched byte for byte in all three rounds.
- Excluded by design: PCI/VFIO, pmem, virtio-mem, vhost-user, enclaves and snapshot interchange with Firecracker.

## Security

Treat guests, images, API clients and snapshots as trusted. CLI forks and Firecracker snapshots do not check for logins. Copies inherit secrets in RAM, including environment variables and userspace PRNG state.

The optional [Linux jailer](docs/jailer.md) changes the process root and drops privileges. Firecracker mode on Linux enables seccomp by default. Ordinary `serve` does not apply those controls.

[MIT licence](LICENSE) · [Third-party material](THIRD_PARTY.md)
