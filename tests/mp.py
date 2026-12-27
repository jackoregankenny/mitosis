"""Run in an isolated Linux network namespace with a private root image."""
import socket,os,sys,subprocess as sp,tempfile,shutil,hashlib
from pathlib import Path
from vm_client import Vm
count=int(sys.argv[1])
kernel=os.path.abspath(sys.argv[2])
Vm.work=tempfile.mkdtemp(dir='/tmp')
d=Path(Vm.work)
Vm.started=[]
def ip(*args):sp.run(['ip',*args],check=True)
def put(v,path,method='PUT',**kw):
 r=v.ask(method,'/'+path,kw)
 assert r==(204,None),(path,r)
def check(v,i):
 reply=v.run("cat /sys/devices/system/cpu/online; cat /sys/bus/virtio/devices/*/device; head -c 16 /dev/hwrng | wc -c; test -r /bin/busybox && echo disk-ok; ping -c1 -W2 192.168.77.1 >/dev/null && echo net-ok",22)
 print(i,repr(reply))
 assert ('0-3' if count==4 else '0') in reply.splitlines()
 assert all(x in reply.splitlines() for x in ('0x0001','0x0002','0x0004','0x0013','16','disk-ok','net-ok'))
 path=d/(tag+(str(i) if i else '')+'.vsock')
 with socket.socket(socket.AF_UNIX) as sock:
  sock.settimeout(4)
  sock.connect(str(path))
  sock.sendall(b'CONNECT 52\n')
  with sock.makefile('rb') as reply:
   assert reply.readline().startswith(b'OK ')
   sock.sendall(b'round-trip\n')
   assert reply.readline()==b'round-trip\n'
 print('vsock echo',i)
def stop(v):
 v.p.kill();v.p.wait()
args='console=ttyS0 reboot=k panic=1 init=/bin/sh -- -i'
try:
 for i in range(9):
  tap='mp'+str(i)
  ip('tuntap','add',tap,'mode','tap')
  ip('link','set',tap,'address','02:aa:00:00:00:01')
  ip('link','set',tap,'up')
  ip('addr','add','192.168.77.1/24','dev',tap)
 for tag,path in [('official','gate/official/firecracker'),('ours','out/linux-x86_64/firecracker')]:
  Vm.binary=os.path.abspath(path)
  ip('route','replace','192.168.77.2/32','dev','mp0','src','192.168.77.1')
  v=Vm(tag)
  put(v,'machine-config',mem_size_mib=256,vcpu_count=count)
  put(v,'boot-source',kernel_image_path=kernel,boot_args=args)
  put(v,'drives/r',drive_id='r',path_on_host=os.path.abspath('out/disk'),is_read_only=True,is_root_device=True)
  put(v,'network-interfaces/eth0',iface_id='eth0',host_dev_name='mp0',guest_mac='02:00:00:00:00:01')
  put(v,'vsock',guest_cid=7,uds_path=tag+'.vsock')
  put(v,'entropy')
  put(v,'actions',action_type='InstanceStart')
  print(tag,count,kernel)
  assert v.wait(b'# ',limit=14),v.text[-1400:]
  print(v.run('mount -t proc proc /proc; mount -t sysfs sys /sys; ip link set eth0 up; ip addr add 192.168.77.2/24 dev eth0',5))
  line=v.run('cat /proc/cmdline',5).strip().splitlines()[0]
  print(line)
  if tag=='official':refline=line
  else:assert line==refline,(line,refline)
  v.run('socat VSOCK-LISTEN:52,fork,reuseaddr EXEC:cat & sleep .2',4)
  check(v,0)
  put(v,'vm','PATCH',state='Paused')
  put(v,'snapshot/create',snapshot_path=tag+'.state',mem_file_path=tag+'.ram',snapshot_type='Full')
  with (d/(tag+'.ram')).open('rb') as f:
   f.seek(0x9fc00);mp=f.read(284+20*count)
  print('MP',len(mp),hashlib.sha256(mp).hexdigest(),mp.hex())
  assert mp[:4]==b'_MP_' and mp[16:20]==b'PCMP' and sum(mp[:16])%256==sum(mp[16:])%256==0
  if tag=='official':ref=mp
  else:assert ref==mp
  stop(v)
  copies=[]
  for i in range(1,9):
   v=Vm(tag+str(i));copies.append(v)
   put(v,'snapshot/load',snapshot_path=tag+'.state',mem_file_path=tag+'.ram',resume_vm=True,network_overrides=[dict(iface_id='eth0',host_dev_name='mp'+str(i))],vsock_override=dict(uds_path=tag+str(i)+'.vsock'))
  for i,v in enumerate(copies,1):
   ip('route','replace','192.168.77.2/32','dev','mp'+str(i),'src','192.168.77.1')
   check(v,i)
  for v in copies:stop(v)
  print(tag,'all eight passed')
except BaseException:
 print(v.text[-1200:])
 for log in d.glob('*.err'):
  if log.stat().st_size:print(log.name,log.read_text()[-450:])
 raise
finally:
 for p in Vm.started:
  if p.poll() is None:p.kill();p.wait()
 shutil.rmtree(d)
