"""Measure resident idle KVM guests using Mitosis' Firecracker-compatible API."""
from vmm import VM
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
import os,json,time,secrets,selectors,resource,sys,tempfile
from pathlib import Path
now=time.monotonic_ns
def avail():
    return int(next(l.split()[1] for l in open('/proc/meminfo') if l.startswith('MemAvailable:')))
def cpu():
    v=list(map(int,open('/proc/stat').readline().split()[1:9]))
    return sum(v),v[3]+v[4]
def idle():
    def counters():
        return {k:int((Path('/sys/kernel/debug/kvm')/k).read_text()) for k in ['exits','halt_wakeup','halt_exits','irq_injections','io_exits','signal_exits','halt_poll_fail_ns','halt_poll_success_ns']}
    x=counters(); u=now()
    a,b=cpu(); time.sleep(5); c,d=cpu()
    duration=(now()-u)/1e9
    y=counters()
    per_s={k:(y[k]-v)/duration/max(1,len(vms)) for k,v in x.items()}
    return dict(per_guest_per_s=per_s,cpu_busy_percent=100*(1-(d-b)/(c-a)),load1=os.getloadavg()[0])
def wait(vm,mark,limit=55):
    until=time.monotonic()+limit
    buf=b''
    with selectors.DefaultSelector() as sel:
        sel.register(vm.p.stdout,selectors.EVENT_READ)
        while time.monotonic()<until and sel.select(max(0,until-time.monotonic())):
            chunk=os.read(vm.p.stdout.fileno(),16384)
            if not chunk:break
            buf=(buf+chunk)[-4096:]
            if mark in buf.replace(b'\r',b''):return now()
    raise RuntimeError(('no answer',vm.p.poll(),buf[-220:]))
def ask(vm):
    token=secrets.token_hex(8).encode()
    sent=now()
    vm.p.stdin.write(b"echo PROBE''"+token+b"\n"); vm.p.stdin.flush()
    reply=wait(vm,b'PROBE'+token+b'\n')
    return sent,reply
def boot(m):
    with ExitStack() as st:
        vm=VM(st,cmd,folder,'base'+str(m))
        vm.api('/machine-config',vcpu_count=1,mem_size_mib=m)
        vm.api('/boot-source',kernel_image_path=os.path.abspath('out/vmlinux'),initrd_path=os.path.abspath('out/initrd.gz'),boot_args='console=ttyS0 quiet reboot=k panic=-1 rdinit=/bin/sh')
        vm.api('/actions',action_type='InstanceStart')
        wait(vm,b'# ',7)
        ask(vm)
        vm.api('/vm','PATCH',state='Paused')
        vm.api('/snapshot/create',snapshot_type='Full',snapshot_path=folder+'/state',mem_file_path=folder+'/ram')
def restore(i):
    st=ExitStack()
    try:
        start=now()
        vm=VM(st,cmd,folder,str(i))
        load=now()
        vm.api('/snapshot/load',snapshot_path=folder+'/state',resume_vm=True,mem_backend=dict(backend_type='File',backend_path=folder+'/ram'))
        sent,reply=ask(vm)
        return st,vm,dict(id=i,start_ns=start-t0,load_ns=load-t0,command_ns=sent-t0,answer_ns=reply-t0)
    except BaseException:
        st.close()
        raise
def save():
    (result/'density.tmp').write_text(json.dumps(data,separators=(',',':')))
    os.replace(result/'density.tmp',result/'density.json')
def run():
    # Ascending integer MiB. The monitor rejects sizes below its image layout.
    for m in range(int(os.environ.get('MIN_MIB',1)),int(os.environ.get('MAX_MIB',160))+1):
        try: boot(m)
        except Exception as e:
            print('size',m,str(e)[:320],flush=True)
            continue
        data['memory_mib']=m
        print('booted',m,flush=True)
        break
    else: raise RuntimeError('no bootable size')
    data['baseline']=idle()
    data['before_kib']=avail()
    print('baseline',data['baseline'],data['before_kib'],flush=True)
    save()
    for goal in range(100,int(os.environ.get('MAX_GUESTS',1000))+1,100):
        start=now(); before=avail(); reason=''
        while len(vms)<goal:
            free=avail()
            if free < 1152*1024:
                reason='MemAvailable below 1152 MiB safety threshold'
                break
            n=min(8,goal-len(vms))
            futures=[pool.submit(restore,len(vms)+i+1) for i in range(n)]
            for f in futures:
                try: st,vm,row=f.result()
                except Exception as e:
                    reason=str(e);continue
                stack.enter_context(st);vms.append(vm);data['guests'].append(row)
            save()
            if reason: break
            if len(vms)%4==0:print('ready',len(vms),avail(),flush=True)
        end=now()
        stat=idle()
        after=avail()
        print('idle sample',len(vms),round(stat['cpu_busy_percent'],2),flush=True)
        time.sleep(5)
        stat['settled']=idle()
        stat['settled_kib']=avail()
        indices=list(range(len(vms)))
        if len(vms)>300: indices=secrets.SystemRandom().sample(indices,50)
        checks=list(pool.map(ask,[vms[i] for i in indices]))
        stat['probe_ids']=[data['guests'][i]['id'] for i in indices]
        stat['probe_replies_ns']=[r-t0 for _,r in checks]
        assert all(v.p.poll() is None for v in vms)
        stat.update(count=len(vms),goal=goal,start_ns=start-t0,elapsed_s=(end-start)/1e9,before_kib=before,after_kib=after,used_kib=data['before_kib']-after,verified=len(checks),verified_ns=now()-t0,stop=reason)
        print({k:v for k,v in stat.items() if not k.startswith('probe_')},flush=True)
        data['steps'].append(stat); save()
        if reason:break
cmd=sys.argv[1:] or ['out/mitosis','firecracker']
target=os.environ.get('SERIES','ours')
result=Path('results')/target
result.mkdir(exist_ok=True)
t0=now()
data=dict(command=cmd,epoch_ns=time.time_ns(),clock='relative monotonic ns',nofile=resource.getrlimit(resource.RLIMIT_NOFILE),guests=[],steps=[])
vms=[]
with tempfile.TemporaryDirectory(dir='out') as folder,ExitStack() as stack,ThreadPoolExecutor(8) as pool:
    folder=os.path.abspath(folder)
    try: run()
    except Exception as e:
        data['error']=str(e);save();raise
    finally:
        for v in vms:
            if v.p.poll() is None: v.p.kill()
print('after cleanup',avail(),flush=True)
