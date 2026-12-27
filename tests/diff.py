"""Full, sparse Diff, merge, restore, then update the same base in place."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile
from vm_client import Vm

os.chdir(Path(__file__).resolve().parents[1])
Vm.binary = os.path.abspath("out/mitosis")
Vm.started = []
Vm.work = tempfile.mkdtemp(prefix="diff",dir="/tmp")
d = Path(Vm.work)

def put(v, path, **body):
    result = v.ask("PATCH" if path == "vm" else "PUT", "/"+path, body)
    assert result == (204,None), (path,result)

def save(v, kind, name):
    put(v,"vm",state="Paused")
    put(v,"snapshot/create",snapshot_type=kind,snapshot_path="state",mem_file_path=name)

def load(name, tracked=True):
    v = Vm(name)
    put(v,"snapshot/load",snapshot_path="state",mem_file_path="ram",track_dirty_pages=tracked,resume_vm=True)
    assert v.ask("GET","/machine-config")[1]["track_dirty_pages"] == tracked
    return v

try:
    v = Vm("boot")
    put(v,"machine-config",vcpu_count=2,mem_size_mib=128,track_dirty_pages=True)
    put(v,"boot-source",kernel_image_path=os.path.abspath("out/vmlinuz"),initrd_path=os.path.abspath("out/initrd.gz"),boot_args="console=ttyS0 quiet")
    put(v,"actions",action_type="InstanceStart")
    assert v.wait(b"mitosis# ",limit=10)
    v.run("token=old; dd if=/dev/urandom of=/tmp/page bs=4096 count=1")
    save(v,"Full","ram")
    put(v,"vm",state="Resumed")
    v.run("token=new; dd if=/dev/zero of=/tmp/page bs=4096 count=1 conv=notrunc")
    put(v,"vm",state="Paused")
    (d/"blocked").mkdir()
    status,_ = v.ask("PUT","/snapshot/create",dict(snapshot_type="Diff",snapshot_path="blocked",mem_file_path="failed"))
    assert status == 400
    save(v,"Diff","delta")
    shutil.copyfile(d/"ram",d/"original")
    save(v,"Diff","ram")
    save(v,"Full","actual")
    import filecmp
    assert filecmp.cmp(d/"ram",d/"actual",shallow=False), "stale Diff destination"
    os.replace(d/"original",d/"ram")
    st = (d/"delta").stat()
    assert 0 < st.st_blocks*512 < st.st_size == 128<<20, st
    print("Diff allocated",st.st_blocks*512,flush=True)
    before = (d/"ram").stat().st_ino
    (d/"bad").write_bytes(b"short")
    rejected = subprocess.run([sys.executable,"tools/merge-diff.py",d/"ram",d/"delta",d/"bad"],capture_output=True)
    assert rejected.returncode and (d/"ram").stat().st_ino == before
    subprocess.run([sys.executable,"tools/merge-diff.py",d/"ram",d/"delta"],check=True)
    assert (d/"ram").stat().st_ino != before
    assert filecmp.cmp(d/"ram",d/"actual",shallow=False), "merged memory differs"
    b = load("merged")
    got = b.run("echo $token; md5sum /tmp/page",8)
    assert "new" in got and "620f0b67a91f7f74151bc5be745b7110" in got,got
    b.run("token=last")
    save(b,"Diff","ram")
    c = load("inplace",False)
    assert "last" in c.run("echo $token",8)
    save(c,"Diff","untracked")
    save(c,"Full","full")
    assert filecmp.cmp(d/"untracked",d/"full",shallow=False)
    print("Diff passed")
finally:
    for p in Vm.started:
        if p.poll() is None: p.kill()
        p.wait()
    for f in d.glob("*.err"):
        if f.stat().st_size: print(f.read_text()[-500:])
    shutil.rmtree(d)
