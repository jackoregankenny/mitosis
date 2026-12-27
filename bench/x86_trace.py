from vmm import *
from pathlib import Path
import collections,re,sys,gzip
out=Path('results')/sys.argv[1]
out.mkdir(exist_ok=True)
t=Path('/sys/kernel/tracing/instances/mitosis-profile')
t.mkdir(exist_ok=True)
def write(k,v): (t/k).write_text(str(v))
write('tracing_on',0)
write('buffer_size_kb',32768)
for e in ['exit','userspace_exit','pio','mmio','cpuid','inj_virq','msr']:
    write('events/kvm/kvm_'+e+'/enable',1)
def start():
    write('trace','');write('tracing_on',1)
def end(name):
    write('tracing_on',0)
    data=(t/'trace').read_text()
    with gzip.open(out/(name+'.gz'),'wt') as f:f.write(data)
    for key,regex in [('exit','kvm_exit: .*?reason (\\S+)'),('user','kvm_userspace_exit: reason (\\S+)'),('port','kvm_pio: (pio_\\w+ at 0x\\w+)'),('irq','kvm_inj_virq: (.*)'),('mmio','kvm_mmio: (.*?)(?: val|$)')]:
        print(name,key,collections.Counter(re.findall(regex,data,re.M)).most_common(10))
def stats(vm):
    p=Path('/proc')/str(vm.p.pid)
    v=(p/'stat').read_text().split()
    d=dict(minflt=int(v[9]),majflt=int(v[11]),ticks=int(v[13])+int(v[14]),threads=int(v[19]),rss=int(v[23])*4)
    for task in (p/'task').glob('*'):
        for l in (task/'status').read_text().splitlines():
            if 'ctxt_switches:' in l:d[l.split(':')[0]]=d.get(l.split(':')[0],0)+int(l.split()[-1])
    for key in ['exits','halt_exits','halt_wakeup','halt_poll_fail_ns','halt_poll_success_ns','irq_injections','io_exits','mmio_exits','signal_exits','pf_fixed','pf_taken']:
        f=Path('/sys/kernel/debug/kvm')/key
        if f.exists(): d[key]=int(f.read_text())
    return d
def delta(a,b):return {k:b[k]-v for k,v in a.items()}
def receive(v,mark):
    deadline=time.monotonic()+15
    buf=b''
    with selectors.DefaultSelector() as sel:
        sel.register(v.p.stdout,selectors.EVENT_READ)
        while time.monotonic()<deadline and sel.select(max(0,deadline-time.monotonic())):
            chunk=os.read(v.p.stdout.fileno(),65536)
            if not chunk:break
            buf+=chunk
            if mark+b'\n' in buf.replace(b'\r',b''):return buf
    raise RuntimeError(buf[-600:])
def echo(vm):
    vm.p.stdin.write(b"echo AL''IVE\n");vm.p.stdin.flush();return receive(vm,b'ALIVE')
def run(label,binary,fc):
    cmd=[binary] if fc else [binary,'firecracker']
    with tempfile.TemporaryDirectory(dir='out') as folder:
        folder=os.path.abspath(folder)
        with ExitStack() as st:
            v=VM(st,cmd,folder,'boot')
            v.api('/machine-config',vcpu_count=1,mem_size_mib=256)
            v.api('/boot-source',kernel_image_path=os.path.abspath('out/vmlinux' if fc else os.environ.get('MITOSIS_KERNEL','out/vmlinux')),initrd_path=os.path.abspath('out/root.gz'),boot_args='console=ttyS0 quiet rootflags=noload reboot=k panic=1 init=/bin/sh -- -c "echo READY; exec /bin/sh"')
            v.api('/drives/root',drive_id='root',path_on_host=os.path.abspath('out/disk'),is_root_device=True,is_read_only=True)
            a=stats(v);start();ts=time.monotonic()
            v.api('/actions',action_type='InstanceStart')
            b=time.monotonic();buf=receive(v,b'READY');c=time.monotonic();after=stats(v)
            print(label,'boot',b-ts,c-ts,len(buf),delta(a,after),after)
            end(label+'-boot')
            time.sleep(1);start();a=stats(v);time.sleep(5);print(label,'idle5',delta(a,stats(v)));end(label+'-idle')
            v.p.stdin.write(b"mount -t proc proc /proc; mount -t sysfs sys /sys; cat /proc/cmdline /sys/devices/system/clocksource/clocksource0/current_clocksource /proc/interrupts; dmesg; echo DO''NE\n");v.p.stdin.flush()
            (out/(label+'.serial')).write_bytes(buf+receive(v,b'DONE'))
            v.api('/vm','PATCH',state='Paused')
            v.api('/snapshot/create',snapshot_type='Full',snapshot_path=folder+'/state',mem_file_path=folder+'/ram')
        with ExitStack() as st:
            v=VM(st,cmd,folder,'restore');a=stats(v);start();ts=time.monotonic()
            v.api('/snapshot/load',snapshot_path=folder+'/state',resume_vm=True,mem_backend=dict(backend_type='File',backend_path=folder+'/ram'))
            b=time.monotonic();echo(v);c=time.monotonic();print(label,'restore',b-ts,c-ts,delta(a,stats(v)));end(label+'-restore')
try:
    run('ours',sys.argv[2],False)
    if len(sys.argv)>3:run('fc',sys.argv[3],True)
finally:
    write('tracing_on',0);t.rmdir()
