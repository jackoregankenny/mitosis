# Firecracker v1.19.0 differential gate

This kit runs 93 independent comparisons on the same host. A clean run is evidence for these specific contracts. It cannot certify every Firecracker workload. The ARM64 reference calibration used Debian 13 in Lima with nested KVM. No x86-64 or Ubuntu execution has been verified.

## Fresh x86-64 Ubuntu 22.04 or 24.04

Use a disposable native KVM machine with at least four CPUs, 4 GiB RAM, 8 GiB free disk, a device-enabled /var/tmp, cgroup v2 with memory control, /dev/kvm and /dev/net/tun. Allow outbound HTTPS for provisioning. Reserve 192.0.2.0/28 for the gate and keep port 18433 free. Run one copy at a time. The test executes both VMMs as root. Use trusted binaries.

Verify the supplied archive digest before extracting. In the extracted directory run the following unattended preparation command once.

```sh
sudo ./prepare.sh
```

Preparation verifies the kit manifest, uses signed Ubuntu package repositories, installs dependencies and fetches the architecture-specific Firecracker archive, kernel and temporary Go toolchain. SHA256 digests are pinned in prepare.sh. The two clients use pinned Go module versions and checksums, with the public Go checksum database for dependencies. The temporary compiler and caches are removed. A new prepared.sha256 records the local fixtures. The archive itself contains no VMM executables or project source.

Use the same commands on ARM64. For the huge page row, provision 128 free 2 MiB huge pages before starting. The runner leaves the host pool unchanged. An unavailable pool produces a not run row and prevents a clean result.

```sh
sudo ./run.sh --theirs ./official/firecracker --ours ./official/firecracker
sudo ./run.sh --theirs ./official/firecracker --ours /absolute/candidate/firecracker
```

Keep each jailer beside its firecracker binary. Save report.json and report.txt between invocations. For a diagnostic subset append e.g. `--only scoped chain uffd`. A subset cannot establish full calibration. The runner checks the reference binary digest even if provisioning was performed separately. The pinned published archive digests come from the v1.19.0 release [ARM64](https://github.com/firecracker-microvm/firecracker/releases/download/v1.19.0/firecracker-v1.19.0-aarch64.tgz.sha256.txt) and [x86-64](https://github.com/firecracker-microvm/firecracker/releases/download/v1.19.0/firecracker-v1.19.0-x86_64.tgz.sha256.txt) checksum files.

## Reading the result

The report contains separate same, different and not run counts by area. Each trace records observations in order. API tuples contain method, path, status, decoded body and warning headers. Serial tuples contain delimited output and exit status. Code in gate.py and probes.py defines the requests. Both sides start with the same kernel, disk bytes, working path and request sequence. A failed prerequisite ends only that behaviour. No later guest effect is inferred from an API refusal. Read allow.txt for the comparison rules.

Every row has a negative control. It mutates an observed status, failure count or final observation and runs the same comparator. audit.py independently checks that the reference reached the expected effect. A missing effect, incomplete reliability run or skipped test prevents a pass. To recheck a saved transcript run `python3 -B audit.py report.json`. To verify two full self-comparisons run `python3 -B verify.py first.json second.json`. Runtime metadata is excluded from that cross-run comparison.

The 25-minute wrapper includes a 590-second reliability budget per binary. Snapshot and cycle API reads allow 20 seconds to accommodate synchronous writeback, other API reads 4 seconds, most serial replies 12 seconds, functional sides 48 seconds, and reliability iterations 35 seconds. Heartbeats show progress. The harness stops its process groups, kills its temporary cgroup subtree, removes its network namespace, TAPs and guest files, and writes reports after each pair. A machine crash or uncatchable kill can interrupt cleanup.

## Scope and provenance

The probes were derived from the v1.19.0 parity matrix and [upstream functional tests](https://github.com/firecracker-microvm/firecracker/tree/v1.19.0/tests/integration_tests/functional), especially test_drive_virtio, test_net, test_mmds, test_snapshot_basic, test_uffd, test_vsock, test_serial_io, test_balloon, test_metrics, test_logging, test_rng, test_huge_pages, test_cpu_all, test_api_server and test_signals. The upstream implementation and integration suite are not bundled.

- The network tests use three independent TAP subnets. The MMDS scope test reads through the enabled interface and then attempts access through the other. The update test records transitions during background guest reads.
- Full restoration uses a new process each time. Sparse Diff extents are overlaid on Full memory in order. UFFD uses the real passed descriptor and eager UFFDIO_COPY, without a long-running lazy pager. The clock assertion is a coarse continuity check.
- The combined config uses all in-scope deserializable sections. The upstream serial config field is skipped during config deserialization, so serial settings use the API. CPU coverage is a native static template and a boot with an empty custom template. It does not validate all register masks.
- Reliability runs 200 initrd boots with guest reboot, 100 consecutive snapshot/restore cycles with changing memory, and 30 pause/resume rounds with verified disk and ping progress. Leak counters check surviving process groups and per-round VMM descriptor growth over two descriptors. Leftover socket semantics have separate rows. This is not a heap or kernel leak detector.
- Timing, guest route isolation, selected jail settings, observed seccomp filter mode, client boot and shutdown are bounded tests. They do not prove complete resource enforcement, hostile isolation, host forwarding policy, crash durability or comprehensive SDK compatibility.
- Excluded by decision are PCI/VFIO, pmem, virtio-mem, vhost-user, Nitro enclaves and exchanging snapshot files between monitors.
