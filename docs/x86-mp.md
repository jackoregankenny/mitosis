# x86 boot without ACPI

The Firecracker API advertises devices through ACPI and the kernel command line. The plain Mitosis launcher keeps ACPI device discovery alone to avoid duplicate probe messages. Both write an MP table on fresh x86 boots. Restoring a snapshot preserves its firmware and device addresses.

RAM ends at 3 GiB below the MMIO gap and continues at 4 GiB. The MP floating pointer starts at 0x9fc00 in reserved space. The table follows at 0x9fc10. At 32 CPUs they occupy 924 bytes together. The layout follows [Intel MP 1.4, chapter 4](https://datasheets.chipdb.org/Intel/x86/Intel%20Architecture/24201606.PDF) and [Firecracker v1.19.0](https://github.com/firecracker-microvm/firecracker/blob/v1.19.0/src/vmm/src/arch/x86_64/mptable.rs), including its entry count.

The [device order](https://github.com/firecracker-microvm/firecracker/blob/v1.19.0/src/vmm/src/builder.rs) is balloon, drives with root first, NICs, vsock and entropy. Each takes a 4 KiB page starting at 0xc0001000 and a pin starting at 5. Mitosis reserves pin 23 for the ACPI generation event. The API accepts up to 18 such devices. The first unquoted space-delimited double dash separates init arguments. The full command line including its terminating zero must fit in 2048 bytes.

## Reproduce

Use the prepared x86 test kit with the patched binaries, its Alpine root disk with socat, the official Firecracker v1.19.0 binary in gate/official and the normal CI kernel in gate/kernel. Run as root on a disposable Linux KVM host. Download the [CI kernel without ACPI](https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/20261223-b7cee793f541-0/x86_64/vmlinux-5.10.271-no-acpi) to out/noacpi.

```sh
echo 'c16e66f1faa4f248c99073298b8e80eecedaf2d6269729a74fb503f2f5c0f37a  out/noacpi' | sha256sum -c - || exit 1
for kernel in out/noacpi gate/kernel; do
    for cpus in 1 4; do
        unshare -n python3 tests/mp.py "$cpus" "$kernel" || exit 1
    done
done
python3 tests/limits_mp.py
unshare -n python3 tests/mp_order.py
```

Each case compares the command line and MP bytes in the two Full snapshots. Each monitor restores eight simultaneous guests with individual TAPs and Unix sockets. Every guest must report the expected CPUs and virtio IDs, read entropy, read the root disk, ping the host and echo data through vsock.
