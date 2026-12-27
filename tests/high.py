"""On Linux after building the x86 kit. Keep all intermediates private to this process."""
from pathlib import Path
import tempfile,sys,os,time,re,subprocess as sp,shutil
from vm_client import Vm
Vm.started=[]
Vm.binary=os.path.abspath('out/mitosis')
Vm.work=tempfile.mkdtemp(dir=os.getenv('TEST_FS','out'))
d=Path(Vm.work).resolve()
def req(v,path,**args):
 r=v.ask('PATCH' if path=='vm' else 'PUT','/'+path,args)
 assert r==(204,None),(path,r)
def close(v):
 v.p.kill();v.p.wait()
def cmd(v,s,mark):
 pos=len(v.text);v.p.stdin.write((s+'\n').encode());v.p.stdin.flush()
 assert v.wait(mark.encode(),pos,150),v.text[-300:]
def snap(v,name,kind='Full'):
 req(v,'vm',state='Paused')
 print('saving',name,flush=True)
 req(v,'snapshot/create',snapshot_type=kind,snapshot_path=name+'.state',mem_file_path=name)
 print(name,(d/name).stat().st_blocks*512,flush=True)
def load(name,mem,tracked=False):
 v=Vm('restored'+name)
 req(v,'snapshot/load',snapshot_path=name+'.state',mem_file_path=mem,track_dirty_pages=tracked,resume_vm=True)
 return v
def boot(m):
 v=Vm('boot')
 req(v,'machine-config',mem_size_mib=m,vcpu_count=1,huge_pages=os.getenv('PAGES','None'))
 req(v,'boot-source',kernel_image_path=os.path.abspath('out/vmlinuz'),initrd_path=os.path.abspath('out/pattern.gz'),boot_args='console=ttyS0 quiet panic=-1')
 (d/'disk').write_bytes(bytes(1<<20))
 req(v,'drives/data',drive_id='data',path_on_host='disk',is_root_device=False)
 req(v,'actions',action_type='InstanceStart')
 assert v.wait(b'mitosis# ',limit=22),v.text[-350:]
 a=v.run("head -1 /proc/meminfo;cat /proc/cmdline;dmesg|grep -E 'BIOS-e820|virtio_mmio|resource busy'|head -14",5)
 print(m,a,flush=True)
 assert int(re.search(r'MemTotal:\s+(\d+)',a)[1])>m*900
 return v
try:
 m=int(sys.argv[1]);mode=sys.argv[2] if len(sys.argv)>2 else 'full'
 if mode=='old':Vm.binary=os.path.abspath('bin/old')
 v=boot(m)
 if mode=='sparse':
  print('sparse boot PASS');sys.exit(0)
 if mode in ('old','lazy'):
  assert 'saved' in v.run('echo saved >/dev/vda;sync;cat /dev/vda|head -c5',5)
  snap(v,'base');close(v)
  Vm.binary=os.path.abspath('out/mitosis')
  if mode=='old':v=load('base','base')
  else:
   v=Vm('lazy')
   with tempfile.TemporaryFile() as out:
    sock=str(d/'pager')
    pager=sp.Popen([sys.executable,'tests/pager.py',sock,str(d/'base')],stdout=out)
    Vm.started.append(pager)
    for _ in range(300):
     if os.fstat(out.fileno()).st_size:break
     time.sleep(.01)
    req(v,'snapshot/load',snapshot_path='base.state',mem_backend=dict(backend_type='Uffd',backend_path=sock),resume_vm=True)
  assert 'saved' in v.run('head -c5 /dev/vda',8)
  print(mode,'PASS');sys.exit(0)
 cmd(v,'/pattern','dma=')
 time.sleep(.1)
 line=re.search(rb'PATTERN bytes=(\d+) low=(\d+) high=(\d+) dma=(\d+)',v.text)
 assert line,v.text[-260:]
 print(line[0],flush=True)
 assert (int(line[3])>0)==(m>3072)
 snap(v,'base');close(v)
 print('loading tracked',flush=True)
 v=load('base','base',True)
 cmd(v,'verify','VERIFIED phase0')
 print('full verified',flush=True)
 snap(v,'delta','Diff')
 snap(v,'actual')
 close(v)
 import runpy
 sp.run(['cp','--reflink=auto',d/'base',d/'merged'],check=True)
 runpy.run_path('tools/merge-diff.py')['merge'](d/'merged',d/'delta')
 os.replace(d/'merged',d/'base')
 sp.run(['cmp',d/'base',d/'actual'],check=True)
 print('Diff merge identical',flush=True)
 v=load('delta','base')
 cmd(v,'verify','VERIFIED phase1')
 print('PASS',m)
finally:
 for p in Vm.started:
  if p.poll() is None:p.kill();p.wait()
 for f in d.glob('*.err'):
  if f.stat().st_size:print(f.name,f.read_text()[-250:])
 shutil.rmtree(d)
