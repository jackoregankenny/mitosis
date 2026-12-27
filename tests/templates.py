"""CPU template selection, application and snapshot restore."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile
from vm_client import Vm

os.chdir(Path(__file__).resolve().parents[1])
Vm.binary = os.path.abspath(os.getenv("CPU_BINARY","out/mitosis"))
Vm.started = []
Vm.work = tempfile.mkdtemp(prefix="diff",dir="/tmp")
d = Path(Vm.work)

def put(v, path, **body):
    result = v.ask("PATCH" if path == "vm" else "PUT", "/"+path, body)
    assert result == (204,None), (path,result)

source = dict(kernel_image_path=os.path.abspath("out/vmlinuz"),initrd_path=os.path.abspath("out/initrd.gz"),boot_args="console=ttyS0 quiet")
try:
    v = Vm("static")
    put(v,"machine-config",vcpu_count=1,mem_size_mib=128,cpu_template="V1N1")
    assert v.ask("GET","/machine-config")[1]["cpu_template"] == "V1N1"
    put(v,"boot-source",**source)
    result = v.ask("PUT","/actions",{"action_type":"InstanceStart"})
    if sys.platform == "darwin":
        assert result[0] == 400 and "Hypervisor.framework" in str(result),result
    else:
        assert result == (204,None),result
        assert v.wait(b"mitosis# ",limit=10)
    v.p.kill()
    v.p.wait()
    import json
    custom = {"reg_modifiers":[]}
    (d/"profile").write_text(json.dumps(custom))
    (d/"config").write_text(json.dumps({"boot-source":source,"cpu-config":"profile","drives":[]}))
    v = Vm("custom","--config-file","config")
    assert v.wait(b"mitosis# ",limit=10)
    assert v.ask("GET","/vm/config")[1]["cpu-config"] is None
    put(v,"vm",state="Paused")
    put(v,"snapshot/create",snapshot_type="Full",snapshot_path="state",mem_file_path="ram")
    assert b"reg_modifiers" in (d/"state").read_bytes()
    v.p.kill()
    v.p.wait()
    v = Vm("restored")
    put(v,"snapshot/load",snapshot_path="state",mem_file_path="ram",resume_vm=True)
    put(v,"vm",state="Paused")
    put(v,"snapshot/create",snapshot_type="Full",snapshot_path="again",mem_file_path="ram2")
    assert b"reg_modifiers" in (d/"again").read_bytes()
    assert v.ask("GET","/vm/config")[1]["cpu-config"] is None
    print("CPU templates passed")
finally:
    for p in Vm.started:
        if p.poll() is None: p.kill()
        p.wait()
    for f in d.glob("*.err"):
        if f.stat().st_size: print(f.read_text()[-500:])
    shutil.rmtree(d)
