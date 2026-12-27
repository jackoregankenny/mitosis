"""Run each case in a fresh Linux network namespace with the x86 kit.

unshare -n python3 tests/tap_wake.py out/linux-x86_64/firecracker boot
unshare -n python3 tests/tap_wake.py out/linux-x86_64/firecracker early
unshare -n python3 tests/tap_wake.py out/linux-x86_64/firecracker full

The process read count includes pipe acknowledgements. A fast host may
finish even a spinning boot in eight seconds, so check both time and reads.
"""
from vm_client import Vm
import socket,threading
import time,os,tempfile,shutil,subprocess,sys
from pathlib import Path
Vm.started=[]
Vm.work=tempfile.mkdtemp(dir='/tmp')
Vm.binary=os.path.abspath(sys.argv[1])
subprocess.run(['ip','tuntap','add','pr0','mode','tap'],check=True)
if sys.argv[2]!='full':subprocess.run(['ip','link','set','pr0','up'],check=True)
try:
 v=Vm('boot')
 def put(path,**kw):
  r=v.ask('PUT','/'+path,kw);assert r[0]==204,r
 put('machine-config',mem_size_mib=256,vcpu_count=1)
 put('boot-source',kernel_image_path=os.path.abspath('gate/kernel'),boot_args='console=ttyS0 reboot=k panic=1 init=/bin/sh -- -i')
 put('drives/r',drive_id='r',path_on_host=os.path.abspath('out/disk'),is_read_only=True,is_root_device=True)
 put('network-interfaces/eth0',iface_id='eth0',host_dev_name='pr0',guest_mac='02:00:00:00:00:01')
 mode=sys.argv[2]
 assert mode in ('boot','early','full')
 flood=mode=='boot'
 sock=socket.socket(socket.AF_PACKET,socket.SOCK_RAW)
 sock.bind(('pr0',0))
 # Experimental Ethernet type, confined to this private TAP.
 frame=bytes.fromhex('02000000000102000000000288b5')+bytes(50)
 stop=threading.Event()
 def flood_boot():
  while not stop.is_set():
   try:sock.send(frame)
   except OSError:pass
   stop.wait(.005)
 if flood:
  thread=threading.Thread(target=flood_boot,daemon=True)
  thread.start()
 if mode=='early':
  # The API opened the TAP. No guest CPU has started yet.
  for i in range(32):sock.send(frame)
 def reads():
  return int(Path('/proc/%d/io'%v.p.pid).read_text().split('syscr:')[1].split()[0])
 initial=reads()
 t=time.monotonic()
 put('actions',action_type='InstanceStart')
 ok=v.wait(b'# ',limit=8 if flood else 40)
 stop.set()
 if flood:thread.join()
 boot_reads=reads()-initial
 print('boot',ok,time.monotonic()-t,'reads',boot_reads,flush=True)
 assert ok
 if mode=="full":subprocess.run(['ip','link','set','pr0','up'],check=True)
 v.run('mount -t proc proc /proc; mount -t sysfs sys /sys; ip link set eth0 up; sleep .4',6)
 def rx():
  return int(v.run('cat /sys/class/net/eth0/statistics/rx_packets',5).strip().splitlines()[-1])
 before=rx()
 if mode!='full':
  print('early frames received',before)
  assert before>=(32 if mode=="early" else 1) and boot_reads<5000
 else:
  v.run('ip link set eth0 down',5)
  # The RX queue has at most 256 descriptors. No sends after this burst.
  for i in range(512):
   sock.send(frame)
   if i%32==31:time.sleep(.005)
  time.sleep(.2)
  r=reads()
  time.sleep(.5)
  delta=reads()-r
  print('reads during backpressure',delta,flush=True)
  v.run('ip link set eth0 up; sleep .5',8)
  after=rx()
  print('rx delta',after-before)
  assert after-before>=512 and delta<100
 print('PASS')
finally:
 for p in Vm.started:
  if p.poll() is None:p.kill();p.wait()
 shutil.rmtree(Vm.work)
