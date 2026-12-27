"""Compare a balloon-first layout and the init boundary against the release."""
import os,shutil,tempfile,subprocess
from vm_client import Vm
Vm.started=[]
Vm.work=tempfile.mkdtemp(dir='/tmp')
def put(v,path,**kw):
 r=v.ask('PUT','/'+path,kw)
 assert r==(204,None),(path,r)
try:
 subprocess.run(['ip','tuntap','add','mporder','mode','tap'],check=True)
 for j,binary in enumerate(['gate/official/firecracker','out/linux-x86_64/firecracker']):
  Vm.binary=os.path.abspath(binary)
  v=Vm(str(j))
  put(v,'machine-config',mem_size_mib=256,vcpu_count=1)
  put(v,'boot-source',kernel_image_path=os.path.abspath('gate/kernel'),boot_args='console=ttyS0 reboot=k panic=1 init=/bin/sh sample="inside -- here" --   -i  ')
  put(v,'entropy')
  put(v,'vsock',guest_cid=7,uds_path='test'+str(j)+'.sock')
  put(v,'network-interfaces/eth0',iface_id='eth0',host_dev_name='mporder')
  put(v,'drives/data',drive_id='data',path_on_host=os.path.abspath('out/topology.disk'),is_read_only=True,is_root_device=False)
  put(v,'drives/root',drive_id='root',path_on_host=os.path.abspath('out/disk'),is_read_only=True,is_root_device=True)
  put(v,'balloon',amount_mib=0,deflate_on_oom=True,stats_polling_interval_s=0)
  put(v,'actions',action_type='InstanceStart')
  assert v.wait(b'# ',limit=14),v.text[-850:]
  v.run('mount -t proc proc /proc;mount -t sysfs sys /sys',4)
  line=v.run('cat /proc/cmdline',5).strip().splitlines()[0]
  print(binary,line)
  print(v.run('for i in /sys/bus/virtio/devices/*; do readlink -f $i;cat $i/device;done',5))
  assert line.count('virtio_mmio.device=')==6
  if not j:ref=line
  else:assert line==ref
  v.p.kill();v.p.wait()
finally:
 for p in Vm.started:
  if p.poll() is None:p.kill();p.wait()
 shutil.rmtree(Vm.work)
