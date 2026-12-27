from vm_client import Vm
from pathlib import Path
import tempfile,os,shutil
Vm.binary=os.path.abspath(os.getenv('MONITOR','out/mitosis'))
Vm.started=[]
Vm.work=tempfile.mkdtemp(dir='out')
def put(v,path,**args):
 r=v.ask('PUT','/'+path,args);assert r==(204,None),r
try:
 for k in ('gate/kernel','out/vmlinux'):
  v=Vm(k.split('/')[-1])
  put(v,'machine-config',mem_size_mib=256,vcpu_count=1)
  extra={} if k.startswith('gate') else dict(initrd_path=os.path.abspath('out/root.gz'))
  put(v,'boot-source',kernel_image_path=os.path.abspath(k),boot_args='console=ttyS0 reboot=k panic=1 init=/bin/sh -- -i',**extra)
  put(v,'drives/root',drive_id='root',path_on_host=os.path.abspath('out/disk'),is_read_only=True,is_root_device=True)
  put(v,'actions',action_type='InstanceStart')
  print(k,v.wait(b'# ',limit=15))
  print(v.run("mount -t proc proc /proc;mount -t sysfs sys /sys;cat /proc/cmdline; ls /sys/block; cat /proc/iomem|grep -E 'c0001000|cc000000'",5))
  for l in v.text.decode(errors='replace').splitlines():
   if any(i in l for i in ['virtio_mmio','virtio-mmio','LNRO','resource busy','probe failed','c0001000','cc000000']):print(l[:190])
  v.p.kill();v.p.wait()
finally:
 for p in Vm.started:
  if p.poll() is None:p.kill();p.wait()
 shutil.rmtree(Vm.work)
