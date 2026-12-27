# Inside a fork

On ARM64 Linux, guests of any size can freeze when the host runs short of memory. Seen in a virtual machine on a Mac; not tested on a real ARM server. Leave plenty of memory free, and don't rely on the memory pool there yet.

[serve](../src/serve.blood) multiplexes the native and E2B APIs. MCP translates stdio calls to native requests. [Firecracker mode](../src/firecracker.blood) instead handles one VM directly in the API process. Its disk paths refer to host files.

## Why a process?

The [keeper](../src/keeper.blood) **is** the VM process in server mode. It owns the VM, a control socket and a lock in the machine directory. Restarting the HTTP server leaves the guest running. A replacement server can find the keeper by directory. A hung VM can be killed independently. That process boundary alone gives no protection against a monitor running with your UID.

## Fork

The keeper freezes the guest long enough to capture state and clone its disk. The source resumes. Each child creates a fresh hardware VM and restores CPU and device state over a private file mapping. Reads can share clean pages. Writes allocate private pages. The [disk](../src/disk.blood) has a separate file per child, with unchanged blocks shared by APFS clones or Linux reflinks.

An established host TCP connection can’t belong to several children. The built-in [network](../src/net.blood) resets inherited connections. A fresh identity page lets a supporting Linux guest reseed its kernel RNG. In-memory userspace generators, keys and tokens are still exact copies. Fork before generating secrets.

### What the fork timer measures

The [client](../examples/copy.py) creates one parent through the native API and writes a revision file after boot. Each POST to the fork endpoint captures that live parent again. Five children share that capture. The next batch takes a new capture even if the revision is unchanged.

With `./mitosis copy 100`, the client sums wall time around 20 synchronous fork requests. It excludes parent startup, guest commands and deletion. Peak residency is one parent plus five children. The result cannot predict latency or memory pressure for 100 concurrent children.

Each response supplies a machine ID. In each guest the client reads a fresh kernel UUID and the revision. Duplicate IDs, duplicate UUIDs and mismatched contents fail the run. Distinct UUIDs alone do not establish that the guest reseeded. [The fork test](../tests/fork.sh) separately checks the kernel reseed message, isolation of writes to the same path and the backing file checksum.

## Snapshot format

[Native state](../src/snapshot.blood) starts with a magic value and version. Version 8 records CPU, interrupt, clock, UART and device state. The loader recognizes versions 4 through 8 and checks the CPU backend. The memory file is byte-for-byte guest RAM. The server adds metadata and an optional disk. On Mac a new save can clone the previous RAM file and replace dirty pages.

The wrapper’s save command writes to the guest’s RAM-backed root and uses `--durable`. The control API normally returns before storage sync. Ask for `durable` to wait. Firecracker mode wraps native state with its own header and device configuration. Neither VMM reads the other’s snapshots. Host backends also differ.

## Device model

The [vCPU](../src/machine.blood) belongs to its creating thread. On ARM, multiple vCPUs use [dedicated workers](cpus.md). KVM or Hypervisor.framework runs guest instructions. MMIO exits reach the device model in the same process. [Virtio](../src/virtio.blood) translates guest physical addresses into bounded RAM ranges, walks descriptor chains and posts completions. Block, network and vsock share this machinery.

## Firecracker differences

In v0.1.1 on ARM64 Linux, 91 of 93 [paired checks](../tests/gate/README.md) matched Firecracker v1.19.0. Two log records named Blood source files where Firecracker named Rust files. The gate compares HTTP status, response fields, warnings and guest-visible effects. It does not test binary snapshot interchange. See the [API scope](firecracker.md).

## Blood 0.0.23

[Machine assembly](../src/machine.blood) takes CPU and host services as explicit requirements. The same device loop calls through those services on both backends. The code declares host operations as [extern services](../src/host.blood). The package enumerates [foreign symbols](../package.blood). Code that accesses raw mappings explicitly requests `std.Unsafe`. Descriptor validation still belongs to the monitor.

The pre-alpha compiler also constrains the ABI boundary. The [SIGSYS reproducer](../tests/probes/sigsys.blood.txt) hit two compiler diagnostics. The callback’s ambient service failed with `service_wiring`. Declaring the requirement on a named handler hit `second_class_closure`. The Linux build therefore links [a small C handler](../tools/sigsys.c) that writes the syscall number and exits. [Build notes](jailer.md) explain how to reproduce both failures.

## Limits

Treat snapshots as trusted, host-specific inputs. The guest clock can lag after restore. A sparse backing store that runs out of space can lose writes. The built-in stack lacks IPv6. See [Linux failure cases](linux.md), [API differences](firecracker.md) and [jailer coverage](jailer.md).

## Memory pool

The warden measures each process from the host, excluding pages shared with the snapshot. Free-page reports let the host reclaim unused pages. Under pressure it requests more through the balloon, starting with idle guests. A guest can ignore a balloon request. The keeper can then suspend execution to protect the reserve. The budget limits aggregate use, independent of configured guest RAM.

### Reclaim and restore

The warden samples each process every 2–250 ms, shortening the interval as headroom shrinks. It keeps the previous charge if a measurement fails while the keeper lock remains held. Guest telemetry influences reclaim order. It does not set the charge. The controller reserves space for growth during the sampling interval and can hold a vCPU even if its guest ignores the balloon.

On macOS, advising pages away left the guest mapping charged. Replacing only the userspace mapping was worse. The guest continued to access the old physical page. The working sequence removes the range with `hv_vm_unmap`, replaces the host mapping, then installs it with `hv_vm_map`. The keeper does this outside guest execution and skips live virtqueue rings. The Linux path uses MADV_DONTNEED for anonymous pages and anonymous replacement for snapshot-backed pages.

Reclaim changes snapshot semantics. Discarding a private dirty page can expose stale, nonzero data from the parent file. The replacement mapping must instead read as zero. Incremental save therefore tracks detached ranges and persists zeros as well as subsequent writes. Otherwise the next restore can resurrect data the guest already returned.

## Agent move

Experimental. MCP lets an external agent create VMs. A move instead stages a project workspace and launches the CLI in a guest. Local mode reuses a signed-in home across projects under one guest user. Those projects can see one another’s credentials.
