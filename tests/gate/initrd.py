"""Small uncompressed newc initramfs for independent boot testing."""

from pathlib import Path
import stat

out = bytearray()


def add(name, mode, data=b"", major=0, minor=0):
    fields = [
        len(out) + 1,
        mode,
        0,
        0,
        1,
        0,
        len(data),
        0,
        0,
        major,
        minor,
        len(name) + 1,
        0,
    ]
    out.extend(("070701" + "".join("%08x" % v for v in fields) + name + "\0").encode())
    out.extend(bytes(-len(out) % 4))
    out.extend(data)
    out.extend(bytes(-len(out) % 4))


for d in ["bin", "dev", "proc", "sys", "tmp"]:
    add(d, stat.S_IFDIR | 0o755)
add("dev/console", stat.S_IFCHR | 0o600, major=5, minor=1)
add("bin/busybox", stat.S_IFREG | 0o755, Path("tree/bin/busybox").read_bytes())
add("bin/sh", stat.S_IFLNK | 0o777, b"busybox")
add(
    "init",
    stat.S_IFREG | 0o755,
    b"#!/bin/sh\necho INITRD_GATE\n/bin/busybox reboot -f\n",
)
add("TRAILER!!!", 0)
Path("ram").write_bytes(out)
