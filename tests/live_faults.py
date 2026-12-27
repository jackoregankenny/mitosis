"""Fault barriers in a test-only build. Run from the checkout after tests/live.py."""
import hashlib, json, os, pty, re, shutil, signal, stat, subprocess, sys, tempfile, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0,"clients")
from mitosis import Mitosis
OUT=ROOT/"out"
BIN=OUT/"fault-cli"
SITE=OUT/"fault-src"
POINTS={
 "scan":"let look = look_at(o, folder, dir)?",
 "confirm":"if (moving || o.host",
 "pack":"mitosis.pack.tar(folder, look.files",
 "make":"let id = if resident",
 "transfer":"if with != \"\" { let _ = mitosis.reach.call",
 "unpack":'let _ = helper(handle, ["place"])',
 "start":"let result = mitosis.reach.run(physical(r.id)",
 "run":"// Codex assigns its own ID",
 "fetch":'let v = std.json.Value.parse(helper(r.id, cmd)',
 "check":'for warning in mitosis.reach.each(v, "omitted"',
 "branch":"branch(r.clone(),",
 "import":'let part = "$to.part"',
 "cleanup":"let link = dial(r.host, dir)?",
}
def instrument():
    SITE.mkdir(exist_ok=True)
    shutil.copytree("src",SITE/"src",dirs_exist_ok=True)
    shutil.copy("package.blood",SITE)
    p=SITE/"src/live.blood"; s=p.read_text()
    for stage,anchor in POINTS.items():
        assert s.count(anchor)==1,(stage,anchor,s.count(anchor))
        s=s.replace(anchor,'barrier("'+stage+'")?\n        '+anchor)
    p.write_text(s+'''
priv fn barrier(stage: str) needs { std.sys.Fs, mitosis.host.Host } fails { mitosis.console.Failure } {
    if (std.sys.Fs.read_text("inject") catch { _e => "" }) != stage { return }
    mitosis.outside.save("arrived", [])?
    for _i in 0..10000u64 {
        if std.sys.Fs.exists("release") ?? false {
            if std.sys.Fs.exists("refuse") ?? false { fail bad("injected $stage") }
            return
        }
        rest(2)
    }
    fail bad("test controller disappeared")
}
''')
    subprocess.run([ROOT/"tools/blood","build","mitosis.main","--release","-o",BIN],cwd=SITE,check=True)
    subprocess.run(["codesign","-s","-","--entitlements","tools/entitlements.plist","-f",BIN],check=True)
if __name__=="__main__" and "build" in sys.argv:
    instrument()
    sys.exit(0)

FAULTS=["fail","INT","TERM","server","machine"]
STAGES=list(POINTS)
FLOWS={"move":STAGES[:8],"return":STAGES[8:],"handoff":[s for s in STAGES if s not in ("confirm","import")]}
CACHE={}
def hashes(root,exclude=()):
    result={}
    for path in root.rglob("*"):
        rel=str(path.relative_to(root))
        if any(rel==x or rel.startswith(x+"/") for x in exclude):continue
        st=path.lstat()
        if stat.S_ISLNK(st.st_mode): value=os.readlink(path)
        elif stat.S_ISREG(st.st_mode):
            key=(path,st.st_ino,st.st_ctime_ns,st.st_size)
            if key not in CACHE:
                h=hashlib.sha256()
                with path.open("rb") as f:
                    for part in iter(lambda:f.read(4<<20),b""):h.update(part)
                CACHE[key]=h.digest()
            value=CACHE[key]
        else:value=None
        result[rel]=(st.st_mode,value)
    return result

def main():
    state=Path("out/fault-state")
    if not state.exists():
        state.mkdir(mode=0o700)
        subprocess.run(["cp","-Rc","out/live/snapshots",state],check=True)
    api=Mitosis(str(state/"api.sock"))
    def start():
        s=subprocess.Popen(["out/mitosis","serve",state,"out/vmlinuz","out/initrd.gz","--disk","out/disk"],stderr=subprocess.PIPE,stdin=subprocess.DEVNULL)
        line=s.stderr.readline()
        assert b"serving" in line,line
        return s
    def stop():
        server.terminate();server.wait(10)
    server=start()
    def clear():
        for name in ("inject","arrived","release","refuse"):(state/name).unlink(missing_ok=True)
    clear()
    assert not api.machines()
    if (state/"live").exists():shutil.rmtree(state/"live")
    try:
        if "fixture" in [s["id"] for s in api.snapshots()]:api.delete_snapshot("fixture")
        if "fixture" not in [s["id"] for s in api.snapshots()]:
            m=api.create("agent")
            m.write("/usr/local/bin/claude",br'''#!/usr/bin/python3
import sys,os,re,json
task=sys.stdin.read()
if "hold-at-run" in task:
    import time
    open("/tmp/at-run","w").write(str(os.getpid()))
    for _ in range(1000):
        if os.path.exists("/tmp/release"):break
        time.sleep(.01)
    if os.path.exists("/tmp/refuse"):sys.exit(9)
open("made","w").write("result")
if "--session-id" in sys.argv:
    sid=sys.argv[sys.argv.index("--session-id")+1]
    d=os.environ["HOME"]+"/.claude/projects/"+re.sub("[^A-Za-z0-9]","-",os.getcwd())
    os.makedirs(d,exist_ok=True)
    open(d+"/"+sid+".jsonl","w").write(json.dumps({"type":"assistant","sessionId":sid,"message":{"content":[]}})+"\n")
print("done")
''',0o755)
            m.snapshot("fixture");m.delete()
        other=api.create()
        other.write("/tmp/unchanged",b"unrelated")
        def sentinel():
            return hashlib.sha256(other.read("/tmp/unchanged")).digest()
        expected=sentinel()
        for flow,stages in FLOWS.items():
            for stage in stages:
                for fault in FAULTS:
                    name=f"{flow}/{stage}/{fault}"
                    if len(sys.argv)>1 and not any(x in name for x in sys.argv[1:]): continue
                    if fault=="machine" and stage in STAGES[:4]:
                        print(name,"N/A no guest",flush=True);continue
                    clear()
                    with tempfile.TemporaryDirectory() as td:
                        home=Path(td).resolve();project=home/"proj";project.mkdir()
                        env=dict(HOME=str(home),PATH="/usr/bin:/bin",MITOSIS_DIR=str(state.resolve()),ANTHROPIC_API_KEY="fake")
                        def git(*args):
                            subprocess.run(["git","-c","user.name=A","-c","user.email=fixture-invalid",*args],env=env,cwd=project,check=True)
                        git("init","-q","-b","main")
                        (project/"note").write_text("before")
                        git("add",".");git("commit","-qm","start")
                        (project/"extra").write_text("untracked")
                        (project/"link").symlink_to("note")
                        sid="11111111-2222-4333-8444-555555555555"
                        sessions=home/".claude/projects"/re.sub("[^A-Za-z0-9]","-",str(project))
                        sessions.mkdir(parents=True)
                        (sessions/(sid+".jsonl")).write_text(json.dumps({"type":"assistant","sessionId":sid,"message":{}})+"\n")
                        move=["move",str(project),"--from","fixture","--session",sid,"--yes","--task","go"]
                        hand=["handoff",str(project),"go","--from","fixture"]
                        def invoke(args,inject=False):
                            nonlocal server
                            rd,wr=pty.openpty()
                            os.write(rd,b"yes\n")
                            if inject and stage=="run":
                                args=["hold-at-run" if a=="go" else a for a in args]
                            elif inject:(state/"inject").write_text(stage)
                            proc=subprocess.Popen([BIN,*args],stdin=wr,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,start_new_session=True)
                            try:
                                if inject:
                                    until=time.monotonic()+15
                                    while not (state/"arrived").exists():
                                        if stage=="run":
                                            active=[v for v in api.machines() if v.id!=other.id]
                                            if active and active[0].sh("test -f /tmp/at-run").exit_code==0:break
                                        if proc.poll()!=None or time.monotonic()>until:raise RuntimeError((name,proc.communicate(timeout=1)[0][-600:]))
                                        time.sleep(.005)
                                    if fault=="fail":(state/"refuse").touch()
                                    if fault in ("INT","TERM"):os.killpg(proc.pid,getattr(signal,"SIG"+fault))
                                    if fault=="server":stop()
                                    if fault=="machine":
                                        victims=[v for v in api.machines() if v.id!=other.id]
                                        assert len(victims)==1,name
                                        victims[0].delete()
                                    if stage=="run" and fault not in ("machine","TERM","INT"):
                                        if fault=="server":server=start()
                                        if fault=="fail":active[0].write("/tmp/refuse",b"x")
                                        active[0].write("/tmp/release",b"x")
                                    (state/"release").touch()
                                out=proc.communicate(timeout=20)[0]
                                return proc.returncode,out
                            finally:
                                if proc.poll()==None:os.killpg(proc.pid,9);proc.wait()
                                os.close(rd);os.close(wr)
                                if server.poll()!=None:server=start()
                                clear()
                        def begin():
                            code,out=invoke(move)
                            assert code==0,out[-500:]
                            return re.search(rb"machine (\w+) has",out)[1].decode()
                        def finish(id):
                            return ["move","--back",id,"--end"]+(["--branch","result"] if stage=="branch" else [])
                        invoke(move+["--look"])
                        args=finish(begin()) if flow=="return" else hand+(["--branch","result"] if stage=="branch" else []) if flow=="handoff" else move
                        original=hashes(home)
                        stable=hashes(state,("machines","live","api.sock"))
                        code,out=invoke(args,True)
                        assert code!=0 or fault in ("machine","server"),(name,out[-400:])
                        now=hashes(home)
                        assert all(now.get(k)==v for k,v in original.items()),(name,"changed originals")
                        for k in now.keys()-original.keys():
                            assert re.fullmatch(r".claude/projects/[^/]+/[0-9a-f-]{36}.jsonl",k) or (stage=="branch" and re.fullmatch(r"proj/\.git/(?:objects/[0-9a-f]{2}(?:/[0-9a-f]{38})?|(?:logs/)?refs/heads/result)",k)), (name,k)
                        assert hashes(state,("machines","live","api.sock"))==stable,(name,"server state")
                        assert sentinel()==expected
                        live=state/"live"
                        allowed={"none.git"}
                        for record in live.glob("*.json"):
                            job=json.loads(record.read_text())
                            allowed.update([record.name,job["key"]])
                            assert all(p.name in ("baseline",job["id"]+".published") for p in (live/job["key"]).iterdir()),name
                        for path in live.iterdir():
                            assert path.name in allowed or re.fullmatch("[a-f0-9]{12}(-[0-9]+)?.patch",path.name),(name,path)
                        victims=[v for v in api.machines() if v.id!=other.id]
                        for v in victims:
                            assert (live/(v.id+".json")).exists(),(name,"orphan",v.id)
                            retry=finish(v.id) if flow=="return" else ["move","--back",v.id,"--end"]
                            rc,msg=invoke(retry);assert rc==0,(name,msg[-400:])
                        if not victims or flow!="return":
                            if flow=="handoff":
                                rc,msg=invoke(hand)
                            else:
                                rc,msg=invoke(["move","--back",begin(),"--end"])
                            assert rc==0,(name,msg[-400:])
                        assert {v.id for v in api.machines()}=={other.id}
                        after=hashes(home)
                        assert all(after.get(k)==v for k,v in original.items()),(name,"retry changed originals")
                        assert hashes(state,("machines","live","api.sock"))==stable
                        assert sentinel()==expected
                        print(name,"PASS",code,flush=True)
                        shutil.rmtree(live)
    finally:
        if server.poll()!=None:server=start()
        for m in api.machines():m.delete()
        stop()
        clear()
if __name__=="__main__":main()
