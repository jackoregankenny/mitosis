"""One real reporting guest, including an API pause during inflation."""
import json, os, socket, subprocess, tempfile, time
os.chdir(os.path.dirname(os.path.abspath(__file__)) + "/..")
with tempfile.TemporaryDirectory(dir="out") as directory:
    path = directory + "/api"
    p = subprocess.Popen(["out/mitosis","firecracker","--api-sock",path], stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    def request(method,route,value=None):
        data = json.dumps(value).encode() if value is not None else b""
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(4); s.connect(path)
            s.sendall(f"{method} {route} HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(data)}\r\n\r\n".encode()+data)
            f=s.makefile('rb'); status=f.readline(); n=0
            while (line:=f.readline()) not in (b"",b"\r\n"):
                if line.lower().startswith(b"content-length:"): n=int(line.split(b":")[1])
            body=f.read(n)
            assert status.split()[1] in (b"200",b"204"),(status,body)
            return json.loads(body) if body else None
    try:
        for i in range(200):
            if os.path.exists(path): break
            time.sleep(.02)
        request("PATCH","/machine-config",dict(mem_size_mib=512,vcpu_count=int(os.getenv("BALLOON_CPUS", "1"))))
        request("PUT","/balloon",dict(amount_mib=0,deflate_on_oom=True,stats_polling_interval_s=1,free_page_reporting=True))
        request("PUT","/boot-source",dict(kernel_image_path="out/vmlinuz",initrd_path="out/initrd.gz",boot_args="console=ttyS0 panic=-1"))
        request("PUT","/actions",dict(action_type="InstanceStart"))
        for i in range(150):
            if request("GET","/balloon/statistics").get("total_memory"): break
            time.sleep(.1)
        else: raise RuntimeError("no guest statistics")
        print("guest reporting",flush=True)
        request("PATCH","/balloon",dict(amount_mib=320))
        start=time.monotonic()
        request("PATCH","/vm",dict(state="Paused"))
        assert time.monotonic()-start < 2
        print("paused in",time.monotonic()-start,flush=True)
        request("PATCH","/vm",dict(state="Resumed"))
        for i in range(150):
            stats=request("GET","/balloon/statistics")
            if stats["actual_mib"]==320: break
            time.sleep(.1)
        assert stats["actual_mib"]==320,stats
        print("ok reporting and inflation",stats,flush=True)
    finally:
        p.kill(); p.wait()
