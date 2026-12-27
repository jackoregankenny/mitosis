# Large x86 Linux guests and four-vCPU restores

Build the ordinary x86 kit. Compile tests/high-pattern.c as a static x86-64 Linux guest program with musl. Add it as /pattern (mode 0755) to a copy of the kit initrd, out/pattern.gz. This probe uses a scratch disk created by the test. The kernel must expose PFNs to guest root in /proc/self/pagemap. No host pagemap data is used for this check.

Run from the kit directory as root on a disposable Linux KVM host. Use a reflink-capable filesystem for out/. Limit test memory below host RAM and leave space for the host. Full cases touch most guest memory and write two RAM images. Run only one at a time.

```sh
for m in 2048 3072 3584 4096 6144; do BIG_TEST=1 python3 tests/high.py "$m" || exit 1; done
for m in 8192 16384; do python3 tests/high.py "$m" sparse || exit 1; done
python3 tests/high.py 4096 lazy
# With the old x86 monitor at bin/old
python3 tests/high.py 3072 old
# With enough 2 MiB pages reserved
PAGES=2M python3 tests/high.py 3584 sparse
SMP_COUNT=4 MONITOR=gate/official/firecracker python3 tests/paired_smp.py
SMP_COUNT=4 python3 tests/paired_smp.py
python3 tests/rootcheck.py
```

The SMP comparison needs out/vmlinux (ELF), out/initrd.gz and out/pin. The root check also uses the Firecracker CI kernel at gate/kernel and the kit's out/root.gz and out/disk. The memory test fills anonymous userspace pages up to MemAvailable less a 160 MiB safety reserve. It verifies all pattern words after a Full restore, changes a low and a high page, compares a merged Diff with the Full taken during the same pause, and verifies all words after restoring the merged image. The scratch disk round-trip uses O_DIRECT on a verified high PFN when available.

For the concurrent response check use tests/all_smp.py with the same two MONITOR settings and SMP_COUNT=4. It probes all eight before any shutdown, so a guest that halts without powering off cannot prevent measurement of later copies. Run tests/cpus.py separately for shutdown. On a constrained host set TEST_FS to a directory on a native filesystem for the 6 GiB test to avoid double caching through a loop device.
