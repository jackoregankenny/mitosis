#!/usr/bin/env python3
"""Saved machines: what they remember, recipes, the commands, and that no value of an environment shows. Needs out/disk from
guest/disk.sh. No internet, unless recipes of this repository are named: tests/saved.py python blender godot builds those and
measures them. Naming python alone also runs the general checks. The part with E2B's package runs only once tests/sandbox.py has installed it."""
import concurrent.futures as cf, json, os, shutil, signal, stat, subprocess, sys, tempfile, time, traceback
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(ROOT); sys.path.insert(0, "clients"); sys.dont_write_bytecode = True
from mitosis import Mitosis, Error
bad = 0
def check(what, ok):
    global bad
    print("ok   " if ok else "FAIL ", what, flush=True); bad |= not ok
def refused(status, f, *a, **k):
    try: f(*a, **k)
    except Error as e: return e.status == status
    return False
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
work = tempfile.mkdtemp(dir="out"); state = work + "/s"; PORT = int(os.environ.get("PORT", 24950))
said = open(work + "/server.log", "w+")
def serve():
    seen = os.path.getsize(said.name)
    p = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk", "--e2b", str(PORT)], stdin=subprocess.DEVNULL, stdout=said, stderr=said)
    for _ in range(600):
        if os.path.exists(state + "/api.sock") and "serving" in open(said.name).read()[seen:]: return p
        if p.poll() is not None: break
        time.sleep(0.05)
    sys.exit(open(said.name).read())
def typed(*args, **env):
    r = subprocess.run(["./out/mitosis", *args], capture_output=True, text=True, env={**os.environ, "MITOSIS_DIR": state, **env}, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr
def recipe(name, inside={}, **what):
    folder = f"{work}/{name}"; os.makedirs(folder, exist_ok=True)
    for n, text in {**inside, "recipe.json": json.dumps(what)}.items(): open(f"{folder}/{n}", "w").write(text)
    return folder
def fails(folder, words, **more):
    """Whether a build fails, says why, and leaves nothing behind."""
    before = {m.id for m in api.machines()}, [s["id"] for s in api.snapshots()]
    try: api.build(folder, **more)
    except (Error, ValueError) as e: return words in str(e) and before == ({m.id for m in api.machines()}, [s["id"] for s in api.snapshots()])
    return False
SECRET = "s3cret-value-9d1"
server = serve(); api = Mitosis(state + "/api.sock")
try:
    names = sys.argv[1:]
    if not names or names == ["python"]:
        # What a machine remembers.
        m = api.create(env={"A": "1", "B": "two words", "KEY": SECRET}, cwd="/tmp")
        show = "echo $A,$B,$C,$PWD"
        check("a machine keeps its environment and folder", m.sh(show).stdout == "1,two words,,/tmp\n")
        check("a command goes before both", m.sh(show, env=["A=9", "C=3"], cwd="/etc").stdout == "9,two words,3,/etc\n")
        check("PATH and HOME can be set, for shells too", m.sh("echo $PATH $HOME; env | grep -c ^PATH=", env=["PATH=/x:/bin:/usr/bin", "HOME=/h"]).stdout == "/x:/bin:/usr/bin /h\n1\n")
        s = m.snapshot("one", env={"C": "3"}, ports=[80], ttl_s=500)
        check("a snapshot lists names, not values", s["env"] == ["A", "B", "C", "KEY"] and s["cwd"] == "/tmp" and s["ports"] == [80] and s["ttl_s"] == 500 and s["disk_bytes"] > 0 < s["memory_bytes"])
        c = api.create("one")
        check("its copies have all of it", c.sh(show).stdout == "1,two words,3,/tmp\n" and c.port(80) and 490 < c.info["expires"] - c.info["created"] <= 500 and not c.info["internet"])
        d = api.create("one", env=["B=b"], cwd="/", ports=[], ttl_s=0)
        check("a new copy can differ", d.sh(show).stdout == "1,b,3,/\n" and d.info["ports"] == [] and d.info["expires"] == 0)
        check("and so do its forks", [f.sh(show, env=["C="]).stdout for f in d.fork(2)] == ["1,b,,/\n"] * 2)
        check("a snapshot of a copy adds to it", (d.snapshot("two", cwd="/usr", internet=True), api.create("two"))[1].sh(show).stdout == "1,b,3,/usr\n" and api.create("two").info["internet"])
        server.send_signal(signal.SIGKILL); server.wait(); server = serve()
        check("all of it outlives the server", d.sh(show).stdout == "1,b,3,/\n" and api.create("one").sh(show).stdout == "1,two words,3,/tmp\n")
        for env in ["A"], ["=1"], ["A=\0"], [""]: check(f"env {env} is refused", refused(400, api.create, env=env) and refused(400, d.snapshot, "bad", env=env))
        check("so are a folder without / and too much", refused(400, api.create, cwd="tmp") and refused(413, api.create, env=["A=" + "x" * 300000]))
        # Commands.
        code, out, err = typed("new", "one", "--env", "A=5", "--env", "KEY2", KEY2="from my shell"); id = out.strip()
        check("new prints the ID, and where its ports are apart from it", code == 0 and len(id) == 12 and "->80" in err and id not in out[13:])
        check("exec runs a line in a shell, or words as they are", typed("exec", id, "echo $A $KEY2; echo no >&2; exit 7") == (7, "5 from my shell\n", "no\n") and typed("exec", id, "echo", "--in", "$A") == (0, "--in $A\n", ""))
        code, out, _ = typed("save", id, "three", "--env", "A=6")
        check("save", code == 0 and typed("exec", typed("new", "three")[1].strip(), "echo $A $KEY2") == (0, "6 from my shell\n", ""))
        check("saved lists sizes", all(w in typed("saved")[1] for w in ("one ", "three ", " disk", " memory")))
        check("machines lists them", id in typed("machines")[1])
        api.create("one").delete()
        check("get prints a file", typed("exec", id, "printf 'a\\nb' > /tmp/f")[0] == 0 and typed("get", id, "/tmp/f")[1] == "a\nb" == typed("get", id, "f")[1])
        check("end and forget", typed("end", id)[0] == 0 and id not in typed("machines")[1] and typed("forget", "three")[0] == 0 and "three" not in typed("saved")[1])
        check("mistakes are explained", all(typed(*a)[0] == 1 and w in typed(*a)[2] for a, w in [(("new", "none"), "there is no snapshot none"), (("forget", "base"), "stays"), (("new", "one", "--env", "NONE_"), "not set"), (("exec", "../x", "ls"), "no machine"), (("saved", "--in", work), "no server")]))
        check("half a command prints the help", typed("exec")[0] == 2)
        for x in api.machines(): x.delete()
        check("base stays", refused(409, api.delete_snapshot, "base"))
        if os.path.exists(state + "/snapshots/BASE"):
            check("base stays under another spelling", refused(409, api.delete_snapshot, "BASE") and fails(recipe("BASE"), "cannot be the name", replace=True))
        # Recipes.
        good = dict(files=[{"from": "hi.sh", "to": "/opt/a/hi.sh", "mode": "755"}], steps=["echo $WHO > /etc/who", "cd /etc && test -s who"], env=["WHO=me", "KEY=" + SECRET], cwd="/work/here", ports=[81],
            warm="echo $PWD > /dev/shm/warm; sleep 5000 > /dev/null 2>&1 &", check="test $PWD = /work/here && /opt/a/hi.sh | grep -q 'hi me' && pgrep -f 'sleep 5000'")
        folder = recipe("tiny", {"hi.sh": "#!/bin/sh\necho hi $(cat /etc/who)\n"}, about="a test", **good)
        lines = []; t = time.time(); s = api.build(folder, say=lines.append)
        check("a recipe is built: %d ms" % ((time.time() - t) * 1000), s["id"] == "tiny" and s["env"] == ["KEY", "WHO"] and s["ports"] == [81] and not s["internet"] and any("done" in l for l in lines) and api.machines() == [])
        c = api.create("tiny", env={"WHO": "you"})
        check("its copies are ready, programs and all", c.sh("/opt/a/hi.sh; cat /dev/shm/warm; echo $WHO; pgrep -fc 'sleep 5000'").stdout.split("\n")[:3] == ["hi me", "/work/here", "you"] and c.sh("pgrep -f 'sleep 5000'").exit_code == 0)
        c.delete()
        forced = recipe("forced", replace=True)
        check("only the caller can replace", fails(forced, "has no 'replace'") and "has no 'replace'" in typed("build", forced)[2] and refused(400, api.call, "POST", "build", {"name":"tiny", "replace":True}))
        child = recipe("child", **{"from":"tiny"}, check="test -s /etc/who")
        check("the parent needs permission", fails(child, "--from tiny") and "--from tiny" in typed("build", child)[2] and fails(child, "--from tiny", from_="one"))
        check("both clients can allow it", api.build(child, from_="tiny")["ports"] == [81] and typed("build", child, "--from", "tiny", "--again")[0] == 0)
        linked = work + "/linked"
        os.mkdir(linked)
        os.symlink("../tiny/recipe.json", linked + "/recipe.json")
        check("the manifest cannot be a link", fails(linked, "outside") and "outside" in typed("build", linked)[2])
        inner = recipe("inner", {"data":"ok"}, files=[{"from":"link", "to":"/data"}])
        os.symlink("data", inner + "/link")
        check("even an internal link is refused", fails(inner, "outside") and "outside" in typed("build", inner)[2])
        leak = recipe("leak", env=["KEY="+SECRET], steps=["echo marker-$KEY; false"])
        code, out, err = typed("build", leak)
        check("failure output masks literal values", code == 1 and "marker-***" in out and SECRET not in out+err and "marker-" not in open(said.name).read())
        check("a second one needs to be asked for", fails(folder, "already") and api.build(folder, replace=True)["created"] >= s["created"])
        check("a step that fails leaves nothing", fails(recipe("f1", steps=["true", "echo why; exit 3"]), "code 3"))
        check("nor does a check", fails(recipe("f2", steps=["true"], check="echo no; false"), "check"))
        check("a slip is found at once", fails(recipe("f3", step=["true"]), "has no 'step'") and fails(recipe("f4", env=["X"]), "NAME=VALUE") and fails(recipe("base"), "cannot be the name"))
        check("so is too little memory", fails(recipe("f5", memory_mb=100000), "needs 100000 MB of memory, and machines made from base have"))
        os.symlink("/etc/hosts", f"{recipe('f6', files=[{'from': 'link', 'to': '/x'}])}/link")
        check("files come from the recipe's folder only", all(fails(f, "outside") for f in (f"{work}/f6", recipe("f7", files=[{"from": "../tiny/hi.sh", "to": "/x"}]))) and "outside" in typed("build", f"{work}/f6")[2])
        code, out, err = typed("build", folder, "--again")
        check("the command builds it too", code == 0 and "tiny is saved" in out and "warm up" in out)
        code, out, err = typed("build", recipe("f8", steps=["echo the reason; false"]))
        check("and shows why one failed", code == 1 and "the reason" in out and "Nothing was saved" in err)
        p = subprocess.Popen(["./out/mitosis", "build", recipe("f9", steps=["sleep 60"]), "--in", state], stdout=subprocess.DEVNULL)
        for _ in range(100):
            if api.machines(): break
            time.sleep(0.05)
        there = len(api.machines()); p.send_signal(signal.SIGINT); p.wait()
        for _ in range(100):
            if not api.machines(): break
            time.sleep(0.05)
        check("Ctrl-C ends the machine of a build", there == 1 and api.machines() == [])
        stalled = recipe("stalled", check="sleep 50")
        response = api.open("POST", "build", {"name":"stalled", "check":"sleep 50"})
        for line in response:
            if "check in a copy" in json.loads(line).get("doing",""): break
        check("one writer per name", refused(409, api.open, "POST", "build?replace=true", {"name":"stalled"}))
        worker, = [int(x[6:]) for x in os.listdir(state+"/making") if x.startswith("build-")]
        assert str(server.pid) == subprocess.check_output(["ps","-o","ppid=","-p",str(worker)],text=True).strip()
        os.kill(worker, signal.SIGKILL)
        response.close()
        for _ in range(100):
            if not os.listdir(state+"/machines") and not os.listdir(state+"/making"): break
            time.sleep(.05)
        check("a dead worker leaves no machine or unfinished snapshot", not os.listdir(state+"/machines") and not os.listdir(state+"/making"))
        # E2B's package.
        if os.path.exists("out/.e2b/bin/python"):
            code = """import os
from e2b import Sandbox
s = Sandbox.create("tiny", envs={"B": "b"}); show = lambda b, **k: b.commands.run("echo $WHO $B $PWD", **k).stdout.strip()
print(show(s), show(s, envs={"WHO": "x"}, cwd="/tmp"), show(s.fork(count=1)[0]) if hasattr(s, "fork") else "", sep="|")
print(show(Sandbox.create("tiny", envs={"WHO": "z"})))
print(show(Sandbox.create(s.create_snapshot().snapshot_id)))
for x in Sandbox.list().next_items(): Sandbox.kill(x.sandbox_id)"""
            url = f"http://127.0.0.1:{PORT}"
            r = subprocess.run(["out/.e2b/bin/python", "-c", code], capture_output=True, text=True, env={**os.environ, "E2B_API_URL": url, "E2B_SANDBOX_URL": url, "E2B_API_KEY": open(state + "/token").read()})
            check("a saved name is an E2B template, environment and folder included", r.stdout.split("\n")[:3] == ["me b /work/here|x b /tmp|me b /work/here", "z /work/here", "me b /work/here"] or print(r.stdout, r.stderr[-2000:]))
        else: print("skip  E2B's package is not installed")
        # Secrets.
        c = api.create("tiny"); c.sh("true")
        listed = json.dumps([api.call("GET", w) for w in ("machines", "snapshots", "snapshots/tiny", f"machines/{c.id}", "health")]) + c.console() + open(said.name).read() + typed("saved")[1] + typed("machines")[1]
        check("no value is listed or logged", SECRET not in listed and "KEY" in listed)
        check("nor in the arguments of a process", SECRET not in subprocess.run(["ps", "-axww", "-o", "args"], capture_output=True, text=True).stdout)
        holders = [os.path.join(d, f) for d, _, fs in os.walk(state) for f in fs if f in ("setup.json", "meta.json", "e2b.json") and SECRET in open(os.path.join(d, f)).read()]
        check("only setup.json holds it, for this user alone", holders and all(h.endswith("setup.json") and stat.S_IMODE(os.stat(h).st_mode) == 0o600 and stat.S_IMODE(os.stat(os.path.dirname(h)).st_mode) == 0o700 for h in holders))
        check("nothing unfinished is left", os.listdir(state + "/making") == [])
    # Recipes of this repository, with the internet.
    ask = {"python": "python3 -c 'import numpy; print(numpy.arange(5).sum())'", "blender": "blender --version | head -1", "godot": "godot --headless --version"}
    more = {"blender": "blender -b --factory-startup -P scene.py -- out.png > /dev/null && ls -l out.png", "godot": "godot --headless --script main.gd | tail -1"}
    for name in names:
        t = time.time(); s = api.build("recipes/" + name, say=lambda l: print("     ", json.dumps(l)))
        print(f"      built in {time.time() - t:.1f} s: {s['disk_bytes'] / 1e6:.0f} MB of disk, {s['memory_bytes'] / 1e6:.0f} MB of memory, {s['changed_bytes'] / 1e6:.0f} MB of it changed")
        for what in filter(None, (ask.get(name), more.get(name))):
            took = []
            for _ in range(5):
                t = time.time(); c = api.create(name); r = c.sh(what); took.append((time.time() - t) * 1000); c.delete()
            check(f"{name}: a new copy says {r.stdout.strip()!r}: median {sorted(took)[2]:.0f} ms, {', '.join('%.0f' % x for x in took)}", r.exit_code == 0 and r.stdout)
            t = time.time(); copies = api.many(8, name)
            with cf.ThreadPoolExecutor(8) as ex: all_ = list(ex.map(lambda c: c.sh(what).exit_code, copies))
            check(f"{name}: 8 at once: {(time.time() - t) * 1000:.0f} ms", all_ == [0] * 8)
            print("      memory of each, MB:", [round(c.look()["memory_bytes"] / 1e6) for c in copies])
            if name == "blender" and "png" in what: open("out/blender.png", "wb").write(copies[0].read("/work/out.png"))
            for c in copies: c.delete()
except Exception: traceback.print_exc(); bad = 1
finally:
    try:
        if server.poll() is not None: server = serve()
        for m in api.machines(): m.delete()
    except Exception: traceback.print_exc(); bad = 1
    server.kill(); server.wait(); shutil.rmtree(work)
sys.exit(bad)
