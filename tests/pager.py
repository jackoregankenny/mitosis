"""Linux only. Run with the candidate and original mitosis binaries."""
import ctypes, fcntl, json, mmap, os, select, socket, struct, sys

def serve(path, memory):
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(path)
        server.listen()
        print("00000", flush=True)
        conn, rights, _, _ = socket.recv_fds(server.accept()[0], 1024, 1)
        fd, = rights
        regions = json.loads(conn)
        entry = regions[0]
        if len(regions)>1:
            print("pager sizes and offsets", [(x["size"],x["offset"]) for x in regions],file=sys.stderr)
            assert len(regions)==2 and regions[1]["offset"]==entry["size"]==3<<30
        page = entry["page_size"]
        assert page == entry["page_size_kib"] and entry["offset"] == 0
        with open(memory, "rb") as src:
            buf = mmap.mmap(src.fileno(), 0, access=mmap.ACCESS_COPY)
        assert len(buf) == sum(x["size"] for x in regions)
        addr = ctypes.addressof(ctypes.c_char.from_buffer(buf))
        removed = set()
        count = 0
        while True:
            select.select([fd], [], [])
            try:
                msg = os.read(fd, 32)
            except BlockingIOError:
                continue
            if msg[0] == 0x15:
                start, end = struct.unpack_from("QQ", msg, 8)
                removed.update(range(start, end, page))
                continue
            assert msg[0] == 0x12
            dest = struct.unpack_from("Q", msg, 16)[0] & -page
            region = next(x for x in regions if 0 <= dest - x["base_host_virt_addr"] < x["size"])
            off = region["offset"] + dest - region["base_host_virt_addr"]
            assert 0 <= off <= len(buf) - page
            if dest in removed:
                buf[off:off+page] = bytes(page)
            data = bytearray(struct.pack("QQQQq", dest, addr + off, page, 0, 0))
            try:
                fcntl.ioctl(fd, 0xc028aa03, data)
            except FileExistsError:
                # Another fault already populated this page. Count only successful copies.
                continue
            assert struct.unpack_from("q", data, 32)[0] == page
            count += 1
            os.pwrite(1, f"{count:05}".encode(), 0)

if __name__ == "__main__":
    serve(*sys.argv[1:])
