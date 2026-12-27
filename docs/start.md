# Running Mitosis

## Mac

Use Apple silicon. Install Command Line Tools with `xcode-select --install` if needed. The wrapper downloads Blood and Alpine into the checkout. To build by hand run `./tools/bootstrap.sh && ./guest/build.sh && ./tools/build.sh`.

For live copies and the server, install Python 3 and ld.lld. Rust via rustup also supplies ld.lld. With Homebrew use `brew install lld`. The Git example uses Expect, netcat, the Alpine mirrors and a sparse 4 GB disk. Change the packages in `./guest/disk.sh git` to build your own.

If macOS refuses to create a VM, close other VMs and lower the copy count. The copy client batches five children per request. The copy demo removes its guests when done. A normal server leaves guests running when it exits.

## Linux

[Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23) ships Linux compilers for x86-64 and ARM64. The wrapper selects one and builds on the server. The x86-64 build uses a different guest image.

Use a host with read/write access to /dev/kvm and a filesystem with reflinks for copies. On Debian or Ubuntu install the tools and run from the checkout.

```sh
sudo apt install clang lld libarchive-tools libdigest-sha-perl curl python3 build-essential
./mitosis run 'uname -s'
```

Look for `Linux`. The x86 build uses `tools/build-x86.sh` and `guest/build-x86.sh`. ARM uses `tools/build-linux.sh` and `guest/build.sh`. See [KVM notes](linux.md).

## Shortcuts

The wrapper keeps its builds and snapshots in out/. Rebuild after source changes. The raw monitor is out/mitosis on Mac or out/linux-ARCH/mitosis on Linux. Use it directly for the full CLI. The `save` demo refuses to replace a previous save. Repeat `./mitosis back` whenever you like.

For MCP, leave `./mitosis serve` running. Give your client the absolute path to the wrapper with argument `mcp`. The `tools` shortcut lists available calls without creating a guest.

## Tests


After the Mac quick start run

```sh
./tools/blood test
COPIES=2 ./tests/fork.sh
```

Blood handles the monitor and guest agent. Linux links a C signal handler. Shell builds and boots the guest. Python handles the client and code interpreter. Tests and tools also use C, Expect, JavaScript, Go and Rust.

If the host grants KVM access by group, check `id -Gn` and `ls -l /dev/kvm`. After the administrator grants membership, start a new login session. To run just the example with the device group on Debian, use

```sh
sudo runuser -u "$(id -un)" -g kvm -- ./mitosis run 'uname -s'
```
