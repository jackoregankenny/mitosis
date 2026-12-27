# Linux hosts

On ARM64 Linux, guests of any size can freeze when the host runs short of memory. Seen in a virtual machine on a Mac; not tested on a real ARM server. Leave plenty of memory free, and don't rely on the memory pool there yet.

[Native build](start.md#linux) · [KVM tests](../tests/gate/README.md)

Pool fault injection, the API, balloon and metrics flush tests passed on nested ARM64 Linux. All 400 proxy streams completed. The pool tests that put the host under memory pressure failed in v0.1.0 and v0.1.1.

## Nested ARM64 measurements

| | |
|---|---|
| Mac | M4 Pro, macOS 26.6, Virtualization.framework with nested virtualization |
| Host | Debian 13, Linux 6.12.94, 4 CPUs, 4 GB, 4 KB pages, GICv3 |
| Disk | XFS with shared blocks, in a sparse file on ext4 |
| Guests | Alpine 3.25's kernel (7.3), and Firecracker's 6.1.188 |


These historical measurements used nested virtualization. See [CPU configuration](cpus.md) and [disk and memory semantics](design.md).

## x86-64 Linux (in progress)

This build takes a relocatable 64-bit bzImage with boot protocol 2.12 or later or a supported ELF kernel. It uses ttyS0 and kvm-clock. The Firecracker API also [boots kernels without ACPI](x86-mp.md). Enable MP table parsing and virtio-mmio command-line devices in those kernels. The native launcher uses ACPI for device discovery. ACPI provides power-off and generation changes. RAM above 3 GiB starts at 4 GiB in the guest. Guests of up to 6 GiB are tested with their memory filled, 8 and 16 GiB only by booting. Keep snapshots on the same host with the same CPU features. Snapshots require KVM_CAP_XSAVE2 (4096 to 65536 bytes). The monitor saves the VM-reported area and refuses a different size or supported CPUID table, including older snapshots without this header. Physical AVX-512 and AMX hosts remain untested.
