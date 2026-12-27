#!/usr/bin/env python3
"""Exercise the SMP control and snapshot paths with the local initrd."""
import sys, os, shutil, subprocess, tempfile, time
from pathlib import Path
from vm_client import Vm

os.chdir(Path(__file__).resolve().parents[1])
Vm.binary = os.path.abspath(os.getenv("MONITOR","out/mitosis"))
Vm.started = []
Vm.work = tempfile.mkdtemp(prefix="smp", dir="/tmp")
base = Path(Vm.work)

def request(vm, method, path, body):
    status, reply = vm.ask(method, path, body)
    assert status == 204, (status, reply)

def boot(count):
    vm = Vm(str(count))
    request(vm, "PUT", "/machine-config", dict(vcpu_count=count, mem_size_mib=256))
    request(vm, "PUT", "/boot-source", dict(kernel_image_path=os.path.abspath("out/vmlinux"),
            initrd_path=os.path.abspath("out/initrd.gz"), boot_args="console=ttyS0 quiet panic=-1"))
    (base / "data").write_bytes(Path("out/pin").read_bytes().ljust(2097152, b"\0"))
    request(vm, "PUT", "/drives/data", dict(drive_id="data", path_on_host="data", is_root_device=False))
    request(vm, "PUT", "/actions", dict(action_type="InstanceStart"))
    assert vm.wait(b"mitosis# ",limit=15), vm.text[-500:]
    check(vm, "nproc", str(count))
    return vm

def check(vm, command, expected):
    before=time.monotonic()
    got = vm.run(command, 5)
    print("seconds",vm.p.pid,round(time.monotonic()-before,3),flush=True)
    assert expected in got.splitlines(), (command, got[:300], vm.text[-350:])
    print(command, expected, flush=True)

def stop(vm, command):
    vm.p.stdin.write((command+"\n").encode())
    vm.p.stdin.flush()
    assert vm.leaves(5) == 0, vm.text[-400:]

try:
    for count in (() if "SMP_COUNT" in os.environ else (2, 4)):
        vm = boot(count)
        stop(vm, "exit")
    count = int(os.getenv("SMP_COUNT", "8"))
    vm = boot(count)
    check(vm,"echo 0 >/sys/devices/system/cpu/cpu1/online; nproc",str(count-1))
    check(vm,"echo 1 >/sys/devices/system/cpu/cpu1/online; nproc",str(count))
    check(vm,"for i in 1 2; do sh -c 'while :; do :; done' & done; echo busy","busy")
    check(vm,"cat /dev/vda >/pin; chmod +x /pin; /pin && echo pinned","pinned")
    check(vm,"token=remember; echo stored | dd of=/dev/vda 2>/dev/null; sync; echo saved","saved")
    def ticks():
        return sum(int(line.split()[1]) for line in vm.run("grep '^cpu[0-9] ' /proc/stat", 4).splitlines() if line.startswith("cpu"))
    start = ticks()
    before = time.monotonic()
    time.sleep(.5)
    delta = ticks() - start
    assert delta > 110 * (time.monotonic()-before), delta
    check(vm,"(for i in $(seq 1 12); do echo 0 >/sys/devices/system/cpu/cpu1/online && echo 1 >/sys/devices/system/cpu/cpu1/online || exit 1; done; touch /tmp/done) & echo racing","racing")
    for i in range(20):
        assert vm.ask("GET","/machine-config")[1]["vcpu_count"] == count
        request(vm,"PATCH","/vm",dict(state="Paused"))
        request(vm,"PATCH","/vm",dict(state="Resumed"))
    check(vm,"for i in $(seq 1 40); do test -e /tmp/done && break; sleep .1; done; test -e /tmp/done && echo done","done")
    check(vm,"echo $token","remember")
    check(vm,"echo 0 >/sys/devices/system/cpu/cpu1/online; cat /sys/devices/system/cpu/online","0" if count == 2 else f"0,2-{count-1}")
    # Freeze in a foreground read, outside the shell's cursor-position probe.
    since = len(vm.text)
    vm.p.stdin.write(b"echo check''point; read ack; echo resumed-$ack\n")
    vm.p.stdin.flush()
    assert vm.wait(b"checkpoint",since,5), vm.text[-300:]
    request(vm,"PATCH","/vm",dict(state="Paused"))
    request(vm,"PUT","/snapshot/create",dict(snapshot_path="state",mem_file_path="ram"))
    copies=[]
    for i in range(int(os.getenv("SMP_COPIES", "8"))):
        name=f"copy{i}"
        shutil.copyfile(base/"data",base/name)
        other=Vm(name)
        copies.append(other)
        request(other,"PUT","/snapshot/load",dict(snapshot_path="state",mem_file_path="ram",resume_vm=True,
                drive_overrides=[dict(drive_id="data",path_on_host=name)]))
        other.p.stdin.write(b"clone\n")
        other.p.stdin.flush()
        assert other.wait(b"resumed-clone",limit=5), other.text[-300:]
        check(other,"cat /sys/devices/system/cpu/online","0" if count == 2 else f"0,2-{count-1}")
        check(other,"echo 1 >/sys/devices/system/cpu/cpu1/online; cat /sys/devices/system/cpu/online",f"0-{count-1}")
        check(other,"echo $token; head -c7 /dev/vda","stored")
        check(other,"echo $token","remember")
        check(other,f"token={name}; echo {name} >/dev/vda; sync; echo $token",name)
    from concurrent.futures import ThreadPoolExecutor
    import json
    started=time.monotonic()
    def probe(pair):
        i,v=pair
        mark=f"answer{i}".encode()
        before=len(v.text)
        v.p.stdin.write(f"head -c6 /dev/vda; echo answer''{i}; cat /proc/uptime\n".encode())
        v.p.stdin.flush()
        ok=v.wait(mark,before,32)
        reply=v.text[before:]
        took=time.monotonic()-started
        print("reply",i,round(took,3),ok,repr(reply[:160]),flush=True)
        return ok and f"copy{i}".encode() in reply
    with ThreadPoolExecutor(8) as pool:
        futures=[pool.submit(probe,item) for item in enumerate(copies)]
        for n in range(32):
            if all(f.done() for f in futures):break
            for i,v in enumerate(copies):
                tasks={}
                for t in Path(f"/proc/{v.p.pid}/task").glob("*"):
                    try:tasks[t.name]=[(t/"comm").read_text().strip(),(t/"wchan").read_text().strip(),(t/"schedstat").read_text().strip(),(t/"syscall").read_text().split()[:3]]
                    except OSError:pass
                print("sample",n,i,json.dumps(tasks),flush=True)
            time.sleep(1)
        good=sum(f.result() for f in futures)
        print("responses",good,flush=True)
        assert good==8
    print("SMP commands passed")
except BaseException:
    if sys.platform == "linux":
        print("Guest console", vm.text[-8000:], flush=True)
        os.system("ps -eLo pid,tid,stat,psr,pcpu,wchan:22,comm | grep -E 'mitosis|firecracker|vcpu|vmm'")
        for p in Vm.started:
            if p.poll() is None:
                for t in Path(f"/proc/{p.pid}/task").glob("*"):
                    print(t,"schedstat",(t/"schedstat").read_text().strip())
        for p in Vm.started:
            if p.poll() is None:
                for t in Path(f"/proc/{p.pid}/task").glob("*"):
                    for name in ("syscall", "stack"):
                        try: print(t, name, (t/name).read_text())
                        except OSError: pass
        pass
    raise
finally:
    for p in Vm.started:
        if p.poll() is None: p.kill()
        p.wait()
    for log in base.glob("*.err"):
        if log.stat().st_size: print(log.read_text()[-500:])
    shutil.rmtree(base)
