# Mitosis with Firecracker's API

**Before you copy a machine** — Firecracker snapshots and the CLI commands `mitosis freeze` and `mitosis fork` do not check for logins. Every snapshot and fork copies API keys passed into the guest as environment variables. Start from a clean machine before sharing a copy.

The standalone `firecracker` binary is Mitosis, compatible with Firecracker v1.19.0 for the features described here. Its version banner and log identify Mitosis. `mitosis --version` keeps the Mitosis name.

The ARM command line includes `earlycon=uart,mmio,0x40002000` before the init separator. Configure serial output with `PUT /serial` using an optional `rate_limiter` containing `size`, `refill_time` in milliseconds and optional `one_time_burst`. Excess bytes are discarded and counted in `uart.rate_limiter_dropped_bytes`. The config file accepts an inline CPU template or a path to one. See [CPU templates](cpus.md) for KVM features and host restrictions.

`mitosis firecracker` runs one machine and speaks the HTTP API of [Firecracker](https://github.com/firecracker-microvm/firecracker) v1.19 on a Unix socket. Clients and `curl` scripts written for Firecracker work unchanged for the part below. Whatever Mitosis cannot do is answered with status 400 and a `fault_message` that says why.

```sh
mitosis firecracker --api-sock /tmp/fc.sock --id my-vm &
api() { curl -sS --unix-socket /tmp/fc.sock -X "$1" "http://localhost$2" -d "$3"; }

api PUT /boot-source '{"kernel_image_path": "vmlinux", "boot_args": "console=ttyS0 reboot=k panic=1"}'
api PUT /drives/rootfs '{"drive_id": "rootfs", "path_on_host": "rootfs.ext4", "is_root_device": true, "is_read_only": false}'
api PUT /actions '{"action_type": "InstanceStart"}'
```

Clients that start Firecracker themselves can start `tools/firecracker`, which passes its arguments on to `mitosis firecracker`.

Or without a socket: `mitosis firecracker --no-api --config-file vm.json`. The guest's serial port is on stdin and stdout.

The kernel is an uncompressed ARM64 image with ext4 and virtio-mmio built in, as for Firecracker on ARM. The one that Firecracker uses for its own tests works.

## What there is

| Request | |
|---|---|
| `GET /`, `GET /version`, `GET /vm/config` | `app_name` is `Firecracker`. The version is that of the API, 1.19.0. |
| `GET`, `PUT`, `PATCH /machine-config` | 1–32 vCPUs with optional dirty page tracking and CPU templates. Linux supports 2 MiB pages, and x86 also takes `Transparent`. SMT requires x86 and either one vCPU or an even count. |
| `PUT /boot-source` | `boot_args` reach the guest, followed by `pci=off` and, for a root drive, `root=` and `ro` or `rw`, as with Firecracker. |
| `PUT /drives/ID` | Up to 8, before the start. The root drive is always `/dev/vda`. `is_read_only` and `partuuid` work. |
| `PUT /network-interfaces/ID` | Up to eight, with optional guest MACs. See network policy below. |
| `PUT /vsock` | Same convention on the host: `CONNECT PORT\n` and `OK PORT\n` on `uds_path`, and `uds_path_PORT` for connections that the guest starts. |
| `PUT /actions` | `InstanceStart`, `FlushMetrics`, `SendCtrlAltDel` (ARM power key) |
| `PUT`, `GET`, `PATCH /balloon` | [Target, statistics, hinting and reporting](#balloon) |
| `PATCH /vm` | `Paused`, `Resumed` |
| `PUT /snapshot/create` | `Full` or `Diff` |
| `PUT /snapshot/load` | A memory file or Linux Uffd backend, by `mem_backend` or `mem_file_path`, with `resume_vm`, `drive_overrides`, `vsock_override` and `network_overrides` |
| `PUT /logger`, `PUT /metrics`, `PUT /serial` | See metrics coverage below. |
| `PUT /entropy` | Virtio RNG with optional rate limiter |
| `GET`, `PUT`, `PATCH /mmds` and `PUT /mmds/config` | V1 and V2. Session tokens work on all enabled interfaces and expire on restore. |
| `PATCH /drives/ID`, `PATCH /network-interfaces/ID` | Live disk replacement and bandwidth and operation limits |

Unsupported requests return 400, including hot unplug, asynchronous disk I/O, vhost-user drives, PCI and persistent memory.

Run `mitosis firecracker --help` for the option list. `--no-seccomp` disables the Linux filter. The jailer’s timing arguments are accepted. Unknown options exit with status 153.

## What is different

**Network.** Explicitly select `"host_dev_name": "mitosis"` for the internal TCP and UDP network. It permits public internet access. On macOS a TAP name is rejected unless the operator passes `--allow-internal-network` or exports `MITOSIS_ALLOW_INTERNAL_NETWORK=1` before launching an SDK. Either setting allows all TAP names in that process to use the internal network, including names restored from snapshots. No TAP isolation or host firewall configuration is inherited. Linux opens an existing named TAP or rejects the request. The macOS opt-in never substitutes a Linux TAP. The guest can use a configured MAC and multiple IPv4 addresses. A working example uses 10.0.2.15/24, gateway 10.0.2.2 and DNS 10.0.2.3.


**Snapshots** wait for both files and their containing directories by default. Set `sync_snapshot_files` to false for a quick save. Snapshots have a format of their own. Neither program loads the other's, and a snapshot made on a Mac does not load on Linux. In a loaded machine all vsock connections are closed and listeners stay, as with Firecracker. The socket file of the original has to be deleted first if the new machine uses the same `uds_path`. The original keeps its vsock connections, where Firecracker closes those too. Snapshot files are replaced rather than overwritten where a machine may still use them, so saving over the memory file that a machine was loaded from is safe.

**Drives.** Flushes always reach the host's `fsync`, which Firecracker does for `"cache_type": "Writeback"` only.

**Isolation.** The [Linux jailer](jailer.md) is a separate binary. Linux Firecracker processes install a seccomp filter by default. It does not apply to the control server, its proxies, MCP or guest processes.

**Errors** have Firecracker's words where Firecracker has the same error. Those about JSON name the field, and not the line and column.

## Test

```sh
curl -fsSL -o vmlinux https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/20261223-b7cee793f541-0/aarch64/vmlinux-6.1.188
./tests/firecracker.py vmlinux      # needs out/disk from guest/disk.sh
./tests/clients.py vmlinux          # other people's clients: needs Go, Rust, Node and the internet
```

## Differential memory snapshots

Set `track_dirty_pages` to true in the machine configuration or the load
request. Pause and take a Full snapshot. Resume, pause again and request
`snapshot_type` of `Diff` with a fresh memory file. Keep the latest state
file and each memory delta. To reconstruct the latest RAM, run

```sh
cp base.ram merged.ram
python3 tools/merge-diff.py merged.ram first.delta second.delta
```

Load the latest state with `merged.ram`. The merge overwrites the copy.
Preserve holes when moving delta files. A zero-filled data page must clear
the corresponding base page. A hole leaves that page alone. If the Diff
destination already contains the last complete RAM image, Mitosis updates
a clone and publishes the result as a complete image.

Both hosts compare paused RAM to a private reference in 4 KiB units.
This includes device writes. Pages rewritten to their original content
need no output. Tracking can cost up to one more guest RAM image and scans
memory on each snapshot. A failed publication keeps the old reference.
Without tracking, Diff writes a complete RAM image, including pages that were evicted.
For an existing destination with tracking, Mitosis compares the live RAM against
a private clone of that file. This also handles a base older than the last delta.
The merge utility applies all deltas to a temporary copy next to the target,
then replaces the target only after every delta succeeds.

Like Firecracker 1.19, the configuration endpoint accepts 33 CPUs.
Mitosis enforces its 32-CPU ceiling when starting the machine. A state
file shorter than eight bytes gets the Firecracker CRC-length diagnostic.
Longer invalid files use the Mitosis format diagnostic. Mitosis does not
deserialize Firecracker state files or validate their CRC.

## Metrics coverage

API latency measures successful dispatch including parsing. VMM latency measures the inner save, restore or state transition. Values are in whole microseconds, so short operations can measure zero. Counters reset on successful flush. Block counts use the decoded successful opcode.

Some schema fields have no instrumentation. Treat zero as unavailable for signal and panic counts, UART flush and missed accesses, RTC and GPIO error paths, logger rate limiting, device activation failures, vsock error and kill queues, MMDS unusual frames and transmit errors, and excluded devices. Startup times need launcher timestamps. TAP write latency applies only to actual TAP writes.

## Linux guest memory

For 2 MiB pages, reserve enough pages on the host and use an even number of MiB.
A full snapshot remembers this setting. To load it with File, set huge_pages to
None. To keep the large pages, use Uffd. Neither feature works on macOS.

For Uffd, start a Unix stream listener and put its path in mem_backend.backend_path.
Set backend_type to Uffd. The process needs permission to use userfaultfd.
The listener gets one JSON mapping and a descriptor. Both page sizes are bytes.
See tests/pager.py for a small example. Keep the handler alive. If it exits,
the guest can wait forever for a page, just as it can with Firecracker.

A lazy restore with dirty tracking starts with no reference image. Its first successful save writes a full baseline, even for Diff. Later saves compare against the last successful save. Fresh x86 Linux boots also request transparent huge pages for the kernel region when available. A restore asks for them with `huge_pages` set to `Transparent`, or when the saved machine was set to it. Linux decides whether to use them.

## Balloon

Before starting the VM, use `PUT /balloon` or set the configuration file's `balloon` key to the same object.

```json
{"amount_mib":0,"deflate_on_oom":true,"stats_polling_interval_s":1,"free_page_hinting":true,"free_page_reporting":true}
```

The first two fields are required. The interval defaults to zero and the two free page features default to false. The target must fit in guest RAM. `GET /balloon` and `GET /vm/config` show the configuration. Once the guest activates the device, `PATCH /balloon` with `{"amount_mib":64}` asks it to return 64 MiB. A target of zero lets it take everything back.

Use `GET /balloon/statistics` for target and actual sizes in pages and MiB, plus the counters the guest supplied. Use `PATCH /balloon/statistics` with `{"stats_polling_interval_s":5}` to change the interval. Enabling or disabling statistics requires configuring a fresh VM.

With hinting enabled, `PATCH /balloon/hinting/start` accepts an optional `{"acknowledge_on_stop":false}`. The default is true. Read `GET /balloon/hinting/status` for the host and guest command IDs and use `PATCH /balloon/hinting/stop` to finish. Reporting works independently whenever the guest has free pages. The guest must support each feature. Full snapshots preserve the configuration, queue state, inflation bitmap, statistics and hinting commands.

The standalone Firecracker API controls one VM. See [the pool](../POOL.md#user-targets) for the corresponding setting on a shared server.

### Snapshot device order

Format 8 stores secondary processors before the boot processor, then the
serial state, device flags and network count, disks, network cards, vsock,
the optional version 1 balloon, entropy, rate limits and GPIO. New ARM
guests use 0x0c400000 and SPI 22 for the balloon. Older balloon guests
keep 0x0c300000 and SPI 13. The machine retains its original RAM address.
For huge pages and userfaultfd restores the guest can still change its
balloon target. The host skips subrange reclamation to preserve the
mapping and avoid refilling pages from an older image.
