"""Receive Firecracker's UFFD and eagerly populate each registered range."""

import ctypes, fcntl, json, mmap, os, socket, struct, sys, signal

signal.alarm(12)
with socket.socket(fileno=int(sys.argv[1])) as server, server.accept()[0] as conn:
    data, fds, _, _ = socket.recv_fds(conn, 16384, 3)
    with open("Full.mem", "rb") as src, mmap.mmap(
        src.fileno(), 0, access=mmap.ACCESS_COPY
    ) as mem:
        start = ctypes.addressof(ctypes.c_char.from_buffer(mem))
        for region in json.loads(data):
            size = region["size"]
            msg = bytearray(
                struct.pack(
                    "QQQQq",
                    region["base_host_virt_addr"],
                    start + region["offset"],
                    size,
                    0,
                    0,
                )
            )
            fcntl.ioctl(fds[0], 0xC028AA03, msg)
            if struct.unpack("QQQQq", msg)[-1] != size:
                raise RuntimeError("incomplete UFFD copy")
    for fd in fds:
        os.close(fd)
