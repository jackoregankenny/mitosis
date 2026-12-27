# Local arm64 benchmarks

Run from the checkout root with Python 3.10+ and a writable out/ directory. Use an idle dedicated host on fixed power. Record bare metal or nested virtualization explicitly. A one-minute load average above half the logical CPU count rejects the run. This coarse preflight happens after image hashing and cannot detect every disturbance. Inspect power, background work, swapping and thermal conditions separately. --force marks the JSON, table and SVG even below threshold. Reserve forced runs for diagnostics.

## Inputs

On macOS build with ./tools/build.sh, ./tools/build-linux.sh (includes the guest agent), then ./guest/build.sh. Prepare out/disk following the repository's guest/disk.sh instructions with ext4 drivers included in the initrd. Rebuild the guest after agent changes. For Linux copy the arm64 binary from out/linux-arm64/mitosis, kernel and disk to the target, preserving executable permissions. Check /dev/kvm access. Use a clean, unmounted ext4 image with Alpine /bin/sh and a Firecracker-compatible uncompressed arm64 Linux kernel with built-in ext4, serial and virtio block drivers. The example uses the CI kernel filename from the local setup. Keep the disk immutable across VMM tests.

Official [Firecracker v1.19.0 release](https://github.com/firecracker-microvm/firecracker/releases/tag/v1.19.0), Linux aarch64. The SHA-256 below is the archive digest from GitHub release metadata. Run on Linux.

```sh
set -e
cd out
f=firecracker-v1.19.0-aarch64.tgz
curl -fL -o "$f" "https://github.com/firecracker-microvm/firecracker/releases/download/v1.19.0/$f"
echo "73ff6d342a3a318c8c233325dbcbc422ee40713ea174d53c190bf76cd2f6d19d  $f" | sha256sum -c -
tar -xzf "$f"
cd ..
python3 bench/vmm.py --host bare --mitosis out/linux-arm64/mitosis \
  --firecracker out/release-v1.19.0-aarch64/firecracker-v1.19.0-aarch64 \
  --kernel out/vmlinux-6.1.188 --disk out/disk --samples 30 -o linux.json
```

On Mac omit both binary flags. For a smoke test append --counts 1 2 --samples 1 --force and choose a fresh output name. Default counts are 1, 10 and 50. Allow headroom for 50 simultaneous processes, memory mappings, open files and VM quotas. The Mac limit is 128 across users. Run one suite at a time.

## Timing boundaries

Each VMM trial uses a new process and snapshot. With two binaries the order is Mitosis, Firecracker, Mitosis, Firecracker. Each uses 1 vCPU and 256 MiB. No networking or guest agent is configured. The drive is read-only with rootflags=noload to avoid journal writes. This skips recovery, so a dirty disk can give inconsistent data.

* API ready starts before process launch and ends after the first successful GET / including polling (0.5 ms retry delay). Configuration is excluded.
* Boot starts before InstanceStart and waits for READY from a shell acting as PID 1. It then execs a shell waiting on serial input. This measures minimal userspace, excluding service startup.
* Idle RSS is ps RSS in MiB for that booted VMM after 500 ms. It includes shared resident pages and excludes some kernel resources. It is neither incremental fleet memory nor guest RAM allocation.
* Pause and Full snapshot time the respective API calls separately on that machine. No extra fsync or durability guarantee. The source exits before restores.
* Restore xN starts with N fresh API-ready processes. A thread pool dispatches snapshot/load with resume_vm to each using the same snapshot within that binary. Time includes dispatch, API, console input and a fresh random response from every shell. Split quoting prevents terminal echo from satisfying the check. All stay alive until the last reply. No process startup, disk copies or cleanup in this interval. x1 is single restore. Counts run in order, so later loads may benefit from earlier ones. Snapshot formats are private to each VMM.

## Sandbox paths

```sh
python3 bench/sandbox.py --host bare --samples 30 -o native.json
python3 -m venv out/.e2b
out/.e2b/bin/python -m pip install e2b==2.68.1
out/.e2b/bin/python bench/sandbox.py --host bare --sdk --samples 30 -o clients.json
```

The default uses the repository's standard-library client. The optional official SDK requires its own dependencies. Both target a private local Mitosis serve process, never hosted E2B. --sdk alternates native Unix socket and SDK loopback HTTP (choose an unused --port, default 23951). Server startup and base preparation are excluded. Create ends when the client returns a machine. First command and subsequent exec each run true and wait for exit. Fork measures the warm parent's batch API call only. Child commands verify success outside timing before deletion. Snapshot includes the running-machine API call, excluding deletion. Upload and download each transfer --mib MiB (default 4) of random bytes to /tmp/bench, including client overhead, excluding generation and byte comparison. These paths differ in protocol, user setup and command handling. They measure local client experience, not remote service performance.

## Reporting

```sh
python3 bench/chart.py linux.json 'restore x10' restore.svg
python3 bench/chart.py clients.json upload upload.svg
```

Use the exact metric from the table. Each standalone 1920×1080 frame uses a zero baseline and a common scale within that frame. Keep the unit, sample count and host context visible. Bars show medians. Dots can overlap. Higher throughput is better, lower latency is better.

JSON contains all successful trials including the first, input hashes, platform and preflight information. A failed trial aborts the run without writing a results file. The table uses nearest-rank p95 (the maximum for fewer than 20 samples). Hashing reads the images before measurement. No cache eviction, outlier removal or warm-up discard. Record the source revision separately when --version is unavailable. Mitosis reports a compatibility version on GET /, not a build ID. Compare VMMs only within a matched run on the same host, OS, virtualization layer and inputs. Keep Mac and Linux, nested and bare metal, different power modes, snapshot policies and client workloads separate.
