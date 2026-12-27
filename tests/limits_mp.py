from vm_client import Vm
import os,tempfile,shutil
Vm.work=tempfile.mkdtemp(dir='/tmp')
Vm.started=[]
try:
 for binary in ['gate/official/firecracker','out/linux-x86_64/firecracker']:
  Vm.binary=os.path.abspath(binary)
  print(binary)
  answers=[]
  for n in (2048,2047,2040,2039,2025,2000,1988,1987,1986,1985,1984):
   v=Vm('case'+str(len(Vm.started)))
   r=v.ask('PUT','/boot-source',dict(kernel_image_path=os.path.abspath('gate/kernel'),boot_args='x'*n))
   if r[0]==204:
    assert v.ask('PUT','/drives/r',dict(drive_id='r',path_on_host=os.path.abspath('out/disk'),is_read_only=True,is_root_device=True))[0]==204
    r=v.ask('PUT','/actions',dict(action_type='InstanceStart'))
   print(n,r);answers.append(r)
   v.p.kill();v.p.wait()
  if binary.startswith('gate/'):expected=answers
  else:assert answers==expected
finally:
 for p in Vm.started:
  if p.poll() is None:p.kill();p.wait()
 shutil.rmtree(Vm.work)
