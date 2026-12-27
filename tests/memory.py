"""Run from the checkout on Linux after building both versions."""
import statistics
import os, shutil, sys, tempfile, subprocess, time
from vm_client import Vm

Vm.work = work = tempfile.mkdtemp(prefix="memory-")
Vm.started = started = []
Vm.binary = os.path.abspath("out/mitosis")
def check(vm, label, ok, got):
    assert ok, (label, got)
Vm.check = check

def load(vm, **options):
    return vm.ask("PUT", "/snapshot/load", dict(snapshot_path="s", **options))
def stop(vm):
    vm.p.kill()
    vm.p.wait(3)
try:
    candidate = Vm.binary
    def snapshot(label):
        vm = Vm(label)
        vm.good("boot source", "PUT", "/boot-source", dict(kernel_image_path=os.path.abspath("out/vmlinuz"), initrd_path=os.path.abspath("out/initrd.gz"), boot_args="console=ttyS0 panic=-1"))
        vm.good("start", "PUT", "/actions", dict(action_type="InstanceStart"))
        assert vm.wait(b"mitosis# ",limit=10), vm.text[-400:]
        vm.run("x=remembered")
        vm.good("pause", "PATCH", "/vm", dict(state="Paused"))
        vm.good("save", "PUT", "/snapshot/create", dict(snapshot_path="s",mem_file_path="m"))
        stop(vm)
    snapshot("boot")
    for i, pages in enumerate(["None", "None", "2M"]):
        vm = Vm(f"lazy{i}")
        sock = f"{work}/pager{i}"
        with tempfile.TemporaryFile() as counter:
            pager = subprocess.Popen([sys.executable, "tests/pager.py", sock, work+"/m"], stdout=counter)
            started.append(pager)
            for _ in range(200):
                if os.fstat(counter.fileno()).st_size: break
                time.sleep(.01)
            result = load(vm, mem_backend=dict(backend_type="Uffd",backend_path=sock), huge_pages=pages)
            assert result == (204,None), result
            before = int(os.pread(counter.fileno(),5,0))
            vm.good("resume", "PATCH", "/vm", dict(state="Resumed"))
            got = vm.run("echo $x",limit=6)
            after = int(os.pread(counter.fileno(),5,0))
            print(pages, before, after, got[:100])
            assert "remembered" in got and before < after < os.stat(work+"/m").st_size // (4096 if pages=="None" else 2097152)
            stop(vm)
            pager.kill()
            pager.wait()
    # Kill the pager before the first fault. The VMM keeps its fd, like
    # Firecracker. Bound the wait and kill the VM from the outside.
    vm = Vm("lost")
    sock = work + "/dead"
    with tempfile.TemporaryFile() as counter:
        pager = subprocess.Popen([sys.executable, "tests/pager.py", sock, work+"/m"], stdout=counter)
        started.append(pager)
        for _ in range(200):
            if os.fstat(counter.fileno()).st_size: break
            time.sleep(.01)
        assert load(vm, mem_backend=dict(backend_type="Uffd",backend_path=sock))[0] == 204
        pager.kill()
        pager.wait()
        vm.good("resume", "PATCH", "/vm", dict(state="Resumed"))
        print("handler lost", repr(vm.run("echo $x",limit=1)), vm.p.poll())
        stop(vm)
    if os.environ.get("CHECK_DEATH"): sys.exit()
    # Both versions must be able to read the timing fixture. Use the
    # older writer here, after exercising lazy restore on the new format.
    Vm.binary = os.path.abspath(sys.argv[1])
    for name in ("s", "m"): os.unlink(os.path.join(work, name))
    snapshot("baseline")
    timings = [[],[]]
    for i in range(40):
        Vm.binary = [os.path.abspath(sys.argv[1]),candidate][i%2]
        vm = Vm(f"file{i}")
        assert vm.ask("GET","/")[0] == 200
        t = time.monotonic_ns()
        result = load(vm, mem_backend=dict(backend_type="File",backend_path="m"))
        timings[i%2].append((time.monotonic_ns()-t)/1e6)
        assert result == (204,None), result
        stop(vm)
    print(timings, list(map(statistics.median,timings)))
finally:
    for p in started:
        if p.poll() is None: p.kill()
        p.wait()
    shutil.rmtree(work)
