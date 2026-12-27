# Mitosis

A microVM monitor written in [Blood](https://github.com/anomalyco/blood) that forks running Linux guests.

Apple silicon Macs · ARM64 Linux (tested only in a VM on a Mac) · x86-64 Linux in progress (tested on a rented AMD server).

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
A VM created from `base` defaults to a 512 MiB ceiling. Setting `memory_mb` to 4096 raises that ceiling to 4 GiB without reserving it.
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

[Side-by-side checks](tests/gate/README.md) against Firecracker v1.19.0 matched **91/93 on ARM64 Linux** and **90/93 on x86-64 Linux** (Intel/AMD support in progress).

Both differ on `log` and `log-fifo` because source locations end in `.blood` instead of `.rs`. On x86-64, `args` also differs because Mitosis enumerates virtio-mmio via ACPI and omits Firecracker’s `virtio_mmio.device=` root disk argument.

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

- ARM64 Linux has only been tested in a virtual machine on a Mac. Forks are slow there. 25 copies took 13.5 s, 50 took 35 s, and 100 did not finish within a minute.
- The shared memory pool has not had a full test run on ARM64 Linux with this version.
- Many busy guests with more virtual CPUs than the host has can take over 5 seconds to answer.
- On ARM64 Linux a 4 GiB guest can freeze under heavy memory pressure.
- Hundreds of simultaneous proxy streams on ARM64 Linux can return HTTP 502.
- On x86-64 a guest hands back less memory after each round of filling and freeing it. Saved memory matched byte for byte in all three rounds.
- x86-64 guest kernels require ACPI. See [Linux requirements](docs/linux.md).
- Excluded by design: PCI/VFIO, pmem, virtio-mem, vhost-user, enclaves and snapshot interchange with Firecracker.

## Security

Treat guests, images, API clients and snapshots as trusted. CLI forks and Firecracker snapshots do not check for logins. Copies inherit secrets in RAM, including environment variables and userspace PRNG state.

The optional [Linux jailer](docs/jailer.md) changes the process root and drops privileges. Firecracker mode on Linux enables seccomp by default. Ordinary `serve` does not apply those controls.

[MIT licence](LICENSE) · [Third-party material](THIRD_PARTY.md)
