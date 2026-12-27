"""Keeper and warden failures, in an isolated state directory."""
import concurrent.futures as cf
import os,sys,signal,subprocess as sp,socket,tempfile,time,struct,json,fcntl,shutil,contextlib
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1]);sys.path.insert(0,"clients");sys.dont_write_bytecode=True
from mitosis import Mitosis,Error
exe="out/mitosis"
root=Path(tempfile.mkdtemp(dir="out")); state=root/"s"; api=Mitosis(str(state/"api.sock"))
mac=sys.platform=="darwin"
env=os.environ.copy()
if mac:
 (root/"inject.c").write_text("""
#include <sys/stat.h>
#include <unistd.h>
#include <errno.h>
#include <string.h>
extern int proc_pid_rusage(int,int,void*);
static int usage(int pid,int version,void *data) {
 if (!access("no-usage",0)) {errno=EIO;return -1;}
 return proc_pid_rusage(pid,version,data);
}
static int folder(const char *path,mode_t mode) {
 if (!strncmp(path,"making/recovery-",16) && !access("full",0)) {errno=ENOSPC;return -1;}
 return mkdir(path,mode);
}
__attribute__((used,section("__DATA,__interpose"))) static struct {void *to,*from;} hooks[]={{usage,proc_pid_rusage},{folder,mkdir}};
""")
 sp.run(["clang","-dynamiclib",root/"inject.c","-o",root/"inject.dylib"],check=True)
 env["DYLD_INSERT_LIBRARIES"]=str(root.resolve()/"inject.dylib")
@contextlib.contextmanager
def fault(name,path):
 marker=state/name
 marker.touch()
 try:
  if not mac:
   if name=="full":sp.run(["mount","-t","tmpfs","-o","nr_inodes=1","tmpfs",path],check=True)
   else:sp.run(["mount","--bind",marker,path],check=True)
  yield
 finally:
  if not mac:sp.run(["umount",path],check=True)
  marker.unlink()
bad=[]; servers=[]; stopped=set()
def check(name,ok):
 print("ok" if ok else "FAIL",name,flush=True)
 if not ok: bad.append(name)
def serve(limit=None):
 global server
 args=[exe,"serve",str(state),"out/vmlinuz","out/initrd.gz","--disk","out/disk"]
 if limit: args+=["--memory",limit]
 server=sp.Popen(args,stderr=sp.PIPE,env=env);servers.append(server)
 line=server.stderr.readline();assert b"serving" in line,line
def stop():
 server.kill();server.wait()
def peer(path):
 with socket.socket(socket.AF_UNIX) as s:
  s.connect(str(path))
  return s.getsockopt(0,2) if sys.platform=="darwin" else struct.unpack("3i",s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[0]
def warden():return peer(state/"pool.sock")
def pool():return api.call("GET","pool")
def until(f,t=4):
 end=time.monotonic()+t
 while time.monotonic()<end:
  try:
   if f():return True
  except (OSError,Error,KeyError,IndexError):pass
  time.sleep(.08)
 return False
def fails(fn,*args):
 try:fn(*args)
 except Error as e:return e.status
 return 0
def pause(pid):
 assert pid>1;os.kill(pid,signal.SIGSTOP);stopped.add(pid)
def resume(pid):
 try:os.kill(pid,signal.SIGCONT)
 except ProcessLookupError:pass
 stopped.discard(pid)
def order(m,cmd):
 with socket.socket(socket.AF_UNIX) as s:
  s.connect(str(state/"machines"/m.id/"control"));s.sendall(f"999999999999999999 {cmd}\n".encode());return s.recv(1024)
def seat(bytes,ms=1000,count=1):
 """Ask the warden itself for room. The seat lasts as long as the socket."""
 s=socket.socket(socket.AF_UNIX);s.settimeout(ms/1000+3);s.connect(str(state/"pool.sock"))
 s.sendall(f"room {count} {bytes} {ms}\n".encode())
 return s
def granted(s):return json.loads(s.recv(1024))["ok"]
def refused(limit):
 """Start a server that must not come up, and return what it says."""
 global server
 server=sp.Popen([exe,"serve",str(state),"--memory",limit],stderr=sp.PIPE,env=env);servers.append(server)
 return server
def recoveries():return [x["id"] for x in api.snapshots() if x["id"].startswith("recovery-")]
def races():
 global exe
 exe=os.getenv("HOOKED","out/hooked")
 serve()
 m=api.create(balloon_mib=0)
 assert m.sh("echo intact >/root/marker; mount -o remount,size=90% /dev/shm; dd if=/dev/zero of=/dev/shm/b bs=1M count=290").exit_code==0
 block=state/"block-save";block.touch()
 stop();serve("256M")
 assert until(lambda:(state/"waiting-save").exists(),15)
 stop()
 with cf.ThreadPoolExecutor(1) as ex:
  start=ex.submit(serve)
  assert until(lambda:peer(state/"api.sock")>1)
  check("verified recovery survives cleanup",any((state/"making").glob("recovery-*/disk")))
  block.unlink();start.result(12)
 if until(recoveries,3):
  name=recoveries()[0]
  restored=api.create(name)
  check("published recovery restores guest data",restored.sh("cat /root/marker; wc -c </dev/shm/b").stdout.split()==["intact",str(290<<20)])
  api.delete_snapshot(name)
 else:check("published recovery restores guest data",False)
 for x in api.machines():x.delete()
 stop();serve("1G");prior=warden()
 block=state/"block-batch";block.touch()
 with cf.ThreadPoolExecutor(1) as ex:
  batch=ex.submit(api.many,9)
  assert until(lambda:(state/"waiting-batch").exists() and len(list((state/"machines").iterdir()))==1)
  stop()
  refused("256M")
  assert until(lambda:peer(state/"api.sock")>1)
  block.unlink()
  assert len(batch.result(15))==9
  line=server.stderr.readline()
  check("small budget refused after registration",b"too small" in line and warden()==prior)
  with socket.socket(socket.AF_UNIX) as s:
   s.connect(str(state/"pool.sock"));s.sendall(b"status\n");text=b""
   while part:=s.recv(65536):text+=part
  with seat(32<<20) as s:check("old pool still lets machines in",json.loads(text)["limit_bytes"]==1<<30 and len(json.loads(text)["machines"])==9 and granted(s))
  if server.poll() is None:stop()
 serve("1G")
 for x in api.machines():x.delete()
 stop()
 if "HOOKED" in os.environ:return
 # A new server takes over between the verification of a recovery and its last look at the warden.
 serve();m=api.create(balloon_mib=0)
 assert m.sh("mount -o remount,size=90% /dev/shm; dd if=/dev/zero of=/dev/shm/b bs=1M count=290").exit_code==0
 block=state/"block-turn";block.touch()
 stop();serve("256M")
 assert until(lambda:(state/"waiting-turn").exists(),15)
 stop();serve();block.unlink()
 check("retired recovery order ends no machine",until(lambda:m.sh("wc -c </dev/shm/b").stdout.strip()==str(290<<20)) and not recoveries())
 m.delete();stop()
 exe="out/mitosis"
try:
 races()
 if os.getenv("RACES_ONLY"):sys.exit(bool(bad))
 serve("256M");m=api.create()
 check("base protected",fails(api.delete_snapshot,"BaSe")==409)
 check("base save protected",fails(m.snapshot,"bASe")==409)
 check("base still readable",any(x["id"]=="base" for x in api.snapshots()))
 directory=state/"machines";d=directory/m.id
 assert until(lambda:pool()["used_bytes"]>0)
 before=pool()["used_bytes"]
 pid=peer(d/"control")
 with fault("no-usage",f"/proc/{pid}/status"):
  time.sleep(.5)
  check("live measurement keeps charge",pool()["used_bytes"]>=before*.8)
  check("measurement failure closes admission",fails(api.create)==503)
 assert until(lambda:pool()["state"]!="full")
 for extra in api.machines():
  if extra.id!=m.id:extra.delete()
 time.sleep(.4);before=pool()["used_bytes"]
 with cf.ThreadPoolExecutor(1) as ex:
  directory.rename(state/"hidden")
  try:
   time.sleep(.4);check("failed scan keeps charges",pool()["used_bytes"]>=before*.8)
   check("failed scan closes admission",fails(api.create)==503)
   job=ex.submit(api.create,wait_s=5)
   time.sleep(1.3)
   check("waiting request remains queued",not job.done() and pool()["waiting"]==1)
  finally:(state/"hidden").rename(directory)
  job.result(5).delete()
 time.sleep(.4)
 # Force an unknown owner on the replacement's first scan.
 for name in ("lock","control"):(d/name).rename(d/(name+".saved"))
 try:
  pid=warden();os.kill(pid,9);assert until(lambda:warden()!=pid)
  check("unknown initial owner closes admission",fails(api.create)==503)
 finally:
  for name in ("lock","control"):(d/(name+".saved")).rename(d/name)
 assert until(lambda:pool()["state"]!="full" and pool()["used_bytes"]>0)
 cap=api.create(balloon_mib=16)
 keeper=peer(state/"machines"/cap.id/"control")
 # Block inside the snapshot disk open until after the wake expires.
 disk=directory/cap.id/"disk";saved=disk.with_name("real")
 disk.rename(saved);os.mkfifo(disk)
 with socket.socket(socket.AF_UNIX) as busy:
  busy.connect(str(disk.parent/"control"))
  busy.sendall(b"999999999999999999 snapshot making/busy\n")
  time.sleep(.3);stop();serve();time.sleep(.7)
  fd=os.open(disk,os.O_WRONLY|os.O_NONBLOCK);os.close(fd)
  disk.unlink();saved.rename(disk)
  busy.settimeout(4);assert busy.recv(1024)
 check("missed standalone wake restores target",until(lambda:cap.look()["balloon_bytes"]==16<<20))
 cap.delete();stop();serve("256M")
 prior=warden();generation=(state/"pool.sock").stat().st_ino;pause(prior);stop();serve("512M");resume(prior)
 check("retired warden exits",until(lambda:sp.run(["ps","-p",str(prior)],capture_output=True).returncode!=0))
 check("stale hold refused",not json.loads(order(m,f"pool {generation} hold"))["ok"])
 check("replacement budget",pool()["limit_bytes"]==512<<20)
 lock=open(state/"launch.lock","a+");fcntl.flock(lock,fcntl.LOCK_SH)
 with socket.socket(socket.AF_UNIX) as s:
  s.connect(str(state/"pool.sock"));s.sendall(b"room 6 201326592 1000\n");assert json.loads(s.recv(1024))["ok"]
  pid=warden();os.kill(pid,9);assert until(lambda:warden()!=pid)
  check("lost seat blocks a second grant",fails(api.create)==503)
  prior=warden();stop();refused("512M")
  check("pending grant keeps the old budget",b"still being started" in server.stderr.readline() and server.wait(5)!=0 and warden()==prior)
 lock.close();serve("512M")
 assert until(lambda:pool()["state"]!="full")
 for x in api.machines():x.delete()
 time.sleep(.4);pid=warden()
 with seat(1<<40,500) as first,seat(1<<20,500) as second:
  assert until(lambda:pool()["waiting"]==2,.4)
  pause(pid);time.sleep(.8);resume(pid)
  check("expired requests get nothing",not granted(first) and not granted(second))
 pause(pid);begun=time.monotonic();status=fails(api.create);took=time.monotonic()-begun;resume(pid)
 check("a hung warden is given up on",status==503 and took<4)
 with seat(330<<20) as s:
  assert granted(s)
  begun=time.monotonic();status=fails(lambda:api.create(memory_mb=300,wait_s=3))
  check("a new size waits as long as asked",status==503 and 2.9<time.monotonic()-begun<5)
 stop();serve()
 m=api.create(balloon_mib=0);d=directory/m.id
 m.sh("mount -o remount,size=90% /dev/shm; dd if=/dev/zero of=/dev/shm/b bs=1M count=290")
 (d/"disk").rename(d/"missing")
 stop();serve("256M")
 time.sleep(6.5)
 check("missing disk keeps guest alive",m.look()["state"]!="off")
 check("recovery failure visible",any(x.get("recovery_failed") for x in pool()["machines"]))
 check("no broken snapshot published",not any(x["id"].startswith("recovery-") for x in api.snapshots()))
 (d/"missing").rename(d/"disk")
 stop();serve("256M")
 with fault("full",state/"making"):
  time.sleep(6.5)
  check("full storage keeps guest alive",m.look()["state"]!="off")
  check("full storage logged", (d/"console").read_bytes().count(b"recovery failed")>=2)
  check("full storage visible",pool()["machines"][0]["recovery_failed"])
  time.sleep(5.5)
  check("recovery backs off",(d/"console").read_bytes().count(b"recovery failed")==2)
 m.delete()
finally:
 for marker in state.glob("block-*"):marker.unlink()
 for pid in stopped.copy():resume(pid)
 for p in servers:
  if p.poll() is None:p.kill()
  p.wait()
 sp.run(["pkill","-9","-f","^out/(hooked|mitosis) serve "+str(state)+" "]);time.sleep(.2)
 shutil.rmtree(root,ignore_errors=True)
sys.exit(bool(bad))
