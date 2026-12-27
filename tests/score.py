#!/usr/bin/env python3
"""Unix socket schema smoke test. Use only a trusted binary in an isolated test host."""
import argparse,contextlib,http.client,json,os,pathlib,re,socket,subprocess,tempfile,time
S=json.loads(pathlib.Path(__file__).parent.joinpath('schema','swagger.json').read_text())
D=S['definitions']
def resolve(z):
 return D[z['$ref'].split('/')[-1]] if '$ref' in z else z

def check(z,x):
 z=resolve(z)
 if x is None and z.get('x-nullable'):return
 t=z.get('type')
 if t and type(x) not in {'object':[dict],'array':[list],'string':[str],'integer':[int],'number':[int,float],'boolean':[bool]}[t]:raise ValueError('expected '+t)
 if 'enum' in z and x not in z['enum']:raise ValueError('enum')
 if isinstance(x,dict):
  for k in z.get('required',[]):
   if k not in x:raise ValueError('missing '+k)
  for k,v in x.items():
   if k in z.get('properties',{}):check(z['properties'][k],v)
 if isinstance(x,list):
  for v in x:check(z.get('items',{}),v)

def cases(root):
 file=lambda x:str(root/x)
 fixtures=dict(InstanceActionInfo=dict(action_type='FlushMetrics'),Balloon=dict(amount_mib=1,deflate_on_oom=True),BalloonUpdate=dict(amount_mib=2),BalloonStatsUpdate=dict(stats_polling_interval_s=1),BootSource=dict(kernel_image_path=file('kernel')),Drive=dict(drive_id='x',path_on_host=file('disk'),is_root_device=False,is_read_only=False),PartialDrive=dict(drive_id='x',path_on_host=file('disk')),DevicePassthrough=dict(id='x',sbdf='0000:01:00.0'),Pmem=dict(id='x',path_on_host=file('disk')),PartialPmem=dict(id='x',rate_limiter={}),Logger=dict(log_path=file('log')),MachineConfiguration=dict(vcpu_count=1,mem_size_mib=128),Metrics=dict(metrics_path=file('metrics')),MmdsContentsObject=dict(a='b'),MmdsConfig=dict(network_interfaces=['x']),SerialDevice=dict(serial_out_path=file('serial')),MemoryHotplugConfig=dict(total_size_mib=1024,slot_size_mib=128,block_size_mib=2),MemoryHotplugSizeUpdate=dict(requested_size_mib=128),NetworkInterface=dict(iface_id='x',host_dev_name='tap0'),PartialNetworkInterface=dict(iface_id='x',rx_rate_limiter={}),SnapshotCreateParams=dict(mem_file_path=file('mem'),snapshot_path=file('state')),SnapshotLoadParams=dict(mem_backend=dict(backend_type='File',backend_path=file('mem')),snapshot_path=file('state')),Vm=dict(state='Paused'),Vsock=dict(guest_cid=3,uds_path=file('vs')))
 for p,methods in S['paths'].items():
  for m,o in methods.items():
   schema=next((a['schema'] for a in o.get('parameters',[]) if a['in']=='body'),None)
   body=None
   if schema:
    x=fixtures.get(schema['$ref'].split('/')[-1],{})
    check(schema,x)
    body=json.dumps(x).encode()
   for bad in (True,False):
    yield m.upper(),re.sub(r'{[^}]+}','x',p),b'{' if bad else body,bad,o

@contextlib.contextmanager
def launch(args,root):
 path=str(root/'api')
 if (root/"api").is_socket():(root/"api").unlink()
 process=subprocess.Popen([os.path.abspath(args.binary)]+(['firecracker'] if args.mitosis else [])+['--api-sock',path],cwd=root,env={**os.environ,'MITOSIS_ALLOW_INTERNAL_NETWORK':'1'},stdin=subprocess.DEVNULL)
 try:
  for _ in range(250):
   if process.poll()!=None:raise RuntimeError('exit '+str(process.returncode))
   if os.path.exists(path):break
   time.sleep(.02)
  yield path
 finally:
  if process.poll()==None:process.terminate()
  try:process.wait(2)
  except subprocess.TimeoutExpired:process.kill();process.wait()

BEFORE = "The requested operation is not supported before starting the microVM."
PHASE = {('PUT','/actions'), ('PUT','/snapshot/create'), ('PATCH','/vm'),
         ('PATCH','/drives/x'), ('PATCH','/network-interfaces/x'),
         ('DELETE','/drives/x'), ('DELETE','/network-interfaces/x'),
         ('DELETE','/device-passthrough/x'), ('DELETE','/pmem/x'),
         ('PATCH','/pmem/x'), ('PATCH','/hotplug/memory'), ('GET','/hotplug/memory'),
         ('PATCH','/balloon'), ('GET','/balloon/statistics'), ('PATCH','/balloon/statistics'),
         ('PATCH','/balloon/hinting/start'), ('GET','/balloon/hinting/status'),
         ('PATCH','/balloon/hinting/stop')}
ERRORS = {k: BEFORE for k in PHASE}
ERRORS.update({
 ('PUT','/device-passthrough/x'): "Incompatible device configuration: Passthrough devices attached, but PCI disabled",
 ('GET','/balloon'): "Balloon config error: No balloon device found.",
 ('GET','/enclave'): "Enclave config error: No enclave has been configured",
 ('PATCH','/mmds'): "MMDS error: The MMDS data store is not initialized.",
 ('PUT','/mmds/config'): "MMMDS config error: The list of network interface IDs provided contains at least one ID that does not correspond to any existing network interface.",
 ('PUT','/snapshot/load'): "Load snapshot error: Failed to restore from snapshot: Failed to get snapshot state from file: Failed to open snapshot file: No such file or directory (os error 2)",
})
def probe(path,m,p,body,bad,o):
 c=http.client.HTTPConnection('localhost')
 try:
  c.sock=socket.socket(socket.AF_UNIX)
  c.sock.settimeout(4)
  c.sock.connect(path)
  c.request(m,p,body,{'Content-Type':'application/json','Connection':'close'})
  r=c.getresponse()
  data=r.read()
  if not bad and (m,p) in ERRORS:
   if r.status != 400 or json.loads(data) != {"fault_message":ERRORS[m,p]}:
    raise ValueError(f'wrong error {r.status} {data[:220]!r}')
   return
  if not bad and p == '/mmds' and m == 'GET':
   if r.status != 200 or json.loads(data) is not None: raise ValueError('expected initial JSON null')
   return
  codes=o['responses']
  want='400' if bad else next(k for k in codes if k.startswith('2'))
  if str(r.status)!=want:raise ValueError(f'expected {want}, received {r.status} {data[:110]!r}')
  spec=codes.get(want,codes.get('default',{})).get('schema')
  if spec:
   x=json.loads(data)
   if not bad and p == '/vm/config':
    for k in ('initrd_path','boot_args'):
     if x['boot-source'].pop(k) is not None: raise ValueError(f'expected unset {k}')
    for k in ('balloon','cpu-config','logger','metrics','memory-hotplug','mmds-config','vsock','entropy'):
     if x.pop(k) is not None: raise ValueError(f'expected unset {k}')
   check(spec,x)
   if bad and not (isinstance(x,dict) and isinstance(x.get('fault_message'),str) and x['fault_message']):raise ValueError('missing fault_message')
  elif data:raise ValueError('unexpected body')
 finally:c.close()

def main():
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('binary')
 parser.add_argument('--mitosis',action='store_true')
 args=parser.parse_args()
 failures=0
 with tempfile.TemporaryDirectory(dir='/tmp') as tmp:
  root=pathlib.Path(tmp)
  for f in ['disk','kernel','metrics','log','serial']:(root/f).write_bytes(bytes(4096))
  tests=list(cases(root))
  for m,p,body,bad,o in tests:
   try:
    with launch(args,root) as path:probe(path,m,p,body,bad,o)
    result='PASS'
   except Exception as e:result=str(e);failures+=1
   print(m,p,'malformed' if bad else 'schema-valid',result)
 print(len(tests)-failures,'/',len(tests))
 return int(bool(failures))
if __name__=='__main__':raise SystemExit(main())
