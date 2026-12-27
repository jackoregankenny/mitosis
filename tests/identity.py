#!/usr/bin/env python3
"""Every copy must learn that it is one: Linux then reseeds its random numbers. Otherwise copies hand out the same ones."""
import collections
source=open(__file__.rsplit('/',1)[0]+'/cpus.py').read().split('\ntry:')[0]
exec(source)
Vm.binary=os.path.abspath(os.getenv("BIN","out/mitosis"))
COPIES=int(os.getenv("COPIES","3")); failed=False
try:
    for count in map(int,os.getenv("COUNTS","1 2 4").split()):
        vm=boot(count)
        request(vm,"PATCH","/vm",dict(state="Paused"))
        request(vm,"PUT","/snapshot/create",dict(snapshot_path="state",mem_file_path="ram"))
        told=0; seen=collections.Counter()
        for i in range(COPIES):
            other=Vm(f"id{count}-{i}")
            request(other,"PUT","/snapshot/load",dict(snapshot_path="state",mem_file_path="ram",resume_vm=True))
            seen[other.run("head -c16 /dev/urandom | od -An -tx1",5).strip().split("\n")[-1]]+=1
            told+="due to virtual machine fork" in other.run("dmesg",5)
            other.p.kill(); other.p.wait()
        vm.p.kill(); vm.p.wait()
        failed|=told!=COPIES or len(seen)!=COPIES
        print(f"{count} CPUs: {told} of {COPIES} copies were told, {len(seen)} different random numbers {list(seen)}",flush=True)
finally:
    for p in Vm.started:
        if p.poll() is None: p.kill()
        p.wait()
    shutil.rmtree(base)
sys.exit(failed)
