"""Actual ENOSPC on a disposable disk image and a throwaway guest."""
from pathlib import Path
import tempfile, subprocess, os, sys, shutil, hashlib, time, errno, stat
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0,"clients")
from mitosis import Mitosis,Error
def checked(*cmd):
    subprocess.run(cmd,check=True,timeout=45)
def digest(root):
    return {str(p.relative_to(root)):(stat.S_IMODE(p.lstat().st_mode),hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None) for p in root.rglob("*")}
def image_test(tmp):
    disk=tmp/"full.dmg"; mount=tmp/"volume"; mount.mkdir()
    checked("hdiutil","create","-size","64m","-fs","HFS+","-volname","MitosisTest",str(disk))
    checked("hdiutil","attach","-nobrowse","-noautoopen","-mountpoint",str(mount),str(disk))
    try:
        project=mount/"home"/"project";state=mount/"server"
        project.mkdir(parents=True);state.mkdir()
        (project/"blob").write_bytes(os.urandom(8<<20))
        env=dict(HOME=str(project.parent),PATH="/usr/bin:/bin",MITOSIS_DIR=str(state))
        def attempt(*args):
            return subprocess.run(["out/mitosis","handoff",str(project),"test","--agent","cat",*args],capture_output=True,env=env,timeout=30)
        assert not attempt("--look").returncode
        before=digest(project.parent),digest(state)
        filler=mount/"filler"
        with filler.open("wb",buffering=0) as f:
            block=b"x"*(1<<20)
            try:
                while True:f.write(block)
            except OSError as e:assert e.errno==errno.ENOSPC
            f.truncate(max(0,f.tell()-(2<<20)))
        r=attempt();print("storage",r.stderr[-160:],flush=True)
        assert r.returncode and b"pack" in r.stderr
        assert before==(digest(project.parent),digest(state))
        filler.unlink()
        # Forward to the disposable test server only after the ENOSPC check.
        scratch=tmp/"fixture";scratch.mkdir()
        checked("cp","-Rc","out/live/snapshots",str(scratch))
        server=subprocess.Popen(["out/mitosis","serve",str(scratch),"out/vmlinuz","out/initrd.gz","--disk","out/disk"],stderr=subprocess.PIPE)
        try:
            assert b"serving" in server.stderr.readline()
            (state/"api.sock").symlink_to(scratch/"api.sock")
            r=attempt(); assert not r.returncode and b"test" in r.stdout,r
        finally:
            (state/"api.sock").unlink(missing_ok=True)
            server.terminate();server.wait(10)
        assert before==(digest(project.parent),digest(state))
        print("PASS image full, hashes, retry through packing")
    finally:
        checked("hdiutil","detach",str(mount))
        disk.unlink()
def guest_test(tmp):
    state=tmp/"server"
    def start():
        s=subprocess.Popen(["out/mitosis","serve",str(state),"out/vmlinuz","out/initrd.gz","--disk","out/disk"],stderr=subprocess.PIPE)
        assert b"serving" in s.stderr.readline()
        return s
    server=start()
    api=Mitosis(str(state/"api.sock"))
    try:
        m=api.create();other=api.create()
        other.write("/tmp/marker",b"unchanged")
        api.call("PUT",m._at("/login?private"),b"fake")
        m.write("/tmp/identity",b"synthetic-session")
        server.terminate();server.wait(10);server=start()
        assert m.look()["login"] and m.read("/tmp/identity")==b"synthetic-session"
        assert m.read("/dev/shm/mitosis-login")==b"fake"
        print("PASS private guest and login survived server restart",flush=True)
        r=m.sh("df -k /; dd if=/dev/zero of=/fill bs=1M; df -k /",timeout_ms=45000)
        print(r.stdout,r.stderr[-160:],flush=True)
        assert "No space left" in r.stderr
        try:m.write("/probe",b"x"*(8<<20))
        except Error:pass
        else:raise AssertionError("full guest accepted write")
        m.sh("rm -f /fill /probe");m.write("/probe",b"retry")
        assert m.read("/probe")==b"retry" and other.read("/tmp/marker")==b"unchanged"
        print("PASS guest ENOSPC and retry")
    finally:
        for x in api.machines(): x.delete()
        server.terminate();server.wait(10)
if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir="out") as t:
        tmp=Path(t).resolve()
        if "guest" not in sys.argv:image_test(tmp)
        if "image" not in sys.argv:guest_test(Path(t))
