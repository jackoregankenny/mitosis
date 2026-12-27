# Linux hosts

On ARM64 Linux, testing was limited to a VM on a Mac. This version has not had a full pool test run there. The 100-way fork did not finish within a minute.

[Native build](start.md#linux) · [KVM tests](../tests/gate/README.md)

## Nested ARM64 measurements

| | |
|---|---|
| Mac | M4 Pro, macOS 26.6, Virtualization.framework with nested virtualization |
| Host | Debian 13, Linux 6.12.94, 4 CPUs, 4 GB, 4 KB pages, GICv3 |
| Disk | XFS with shared blocks, in a sparse file on ext4 |
| Guests | Alpine 3.25's kernel (7.3), and Firecracker's 6.1.188 |


These historical measurements used nested virtualization. See [CPU configuration](cpus.md) and [disk and memory semantics](design.md).

## x86-64 Linux (in progress)

This build takes a relocatable 64-bit bzImage with boot protocol 2.12 or later or a supported ELF kernel. It uses ttyS0 and kvm-clock. ACPI describes the processors and virtio-mmio devices and provides power-off and generation changes. Enable ACPI and virtio-mmio in the guest kernel. RAM above 3 GiB starts at 4 GiB in the guest. Guests of up to 6 GiB are tested with their memory filled, 8 and 16 GiB only by booting. Keep snapshots on the same host with the same CPU features. Snapshots require KVM_CAP_XSAVE2 (4096 to 65536 bytes). The monitor saves the VM-reported area and refuses a different size or supported CPUID table, including older snapshots without this header. Physical AVX-512 and AMX hosts remain untested.
