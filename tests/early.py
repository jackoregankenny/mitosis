#!/usr/bin/env python3
"""Use the API while four CPUs boot with the early console enabled: pause and resume, or GET without a break."""
import json, socket, sys, os, shutil, subprocess, tempfile, time
from pathlib import Path
from vm_client import Vm, connect, read_answer

os.chdir(Path(__file__).resolve().parents[1])
Vm.binary = os.path.abspath("out/mitosis")
Vm.started = []
Vm.work = tempfile.mkdtemp(prefix="smp", dir="/tmp")
base = Path(Vm.work)

def request(vm, method, path, body):
    status, reply = vm.ask(method, path, body)
    assert status == 204, (status, reply)

def pipeline(vm):
    """Requests that need the processors stopped, between others that do not, in one write."""
    s = connect(vm.sock)
    wanted = []
    data = b""
    for method, path, body in (("GET", "/", ""), ("GET", "/version", ""), ("PATCH", "/vm", '{"state":"Paused"}'), ("GET", "/", ""),
                               ("PATCH", "/vm", '{"state":"Resumed"}'), ("GET", "/balloon/statistics", ""), ("GET", "/", "")):
        data += f"{method} {path} HTTP/1.1\r\nContent-Length: {len(body)}\r\n\r\n{body}".encode()
    s.sendall(data)
    s.shutdown(socket.SHUT_WR)
    with s.makefile("rb") as f: got = [read_answer(f) for _ in range(7)]
    assert [g[0] for g in got] == [200, 200, 204, 200, 204, 400, 200], got
    assert [json.loads(got[i][2])["state"] for i in (0, 3, 6)] == ["Running", "Paused", "Running"], got
    s.close()

try:
    for i in range(4):
        vm = Vm(str(i))
        request(vm, "PUT", "/machine-config", dict(vcpu_count=4, mem_size_mib=256))
        request(vm, "PUT", "/boot-source", dict(kernel_image_path=os.path.abspath("out/vmlinuz"),
                initrd_path=os.path.abspath("out/initrd.gz"), boot_args="console=ttyS0 panic=-1"))
        request(vm, "PUT", "/actions", dict(action_type="InstanceStart"))
        end = time.monotonic() + 40
        polls = 0
        gets = i % 2 == 1
        while b"mitosis# " not in vm.text:
            assert time.monotonic() < end, vm.text[-300:]
            assert vm.ask("GET", "/")[0] == 200
            polls += 1
            if gets: continue
            for state in ("Paused", "Resumed"): request(vm, "PATCH", "/vm", dict(state=state))
            # Let the guest run in between.
            time.sleep(.01)
        assert polls and b"Linux version" in vm.text
        print("boot", i, polls, "GETs without a break" if gets else "pauses", flush=True)
        for _ in range(20): pipeline(vm)
        assert "alive" in vm.run("echo alive")
        vm.p.kill()
        vm.p.wait()
finally:
    for p in Vm.started:
        if p.poll() is None: p.kill()
        p.wait()
    for log in base.glob("*.err"):
        if log.stat().st_size: print(log.read_text()[-500:])
    shutil.rmtree(base)
