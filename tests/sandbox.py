#!/usr/bin/env python3
"""Uses `mitosis serve --e2b` through E2B's own Python package, unchanged. Needs out/disk from guest/disk.sh, or
another one named in $DISK, and `uv` to install the package into out/.e2b. No E2B account, and no internet once it is installed.
With a disk from `guest/disk.sh agent` it also tries bash, python3, git and run_code."""
import os, signal, subprocess, sys, tempfile, time, shutil, traceback
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(ROOT); sys.dont_write_bytecode = True
# A folder that begins with a dot, because Blood refuses packages with symbolic links in them and skips these.
VENV, PACKAGES, DISK = "out/.e2b", ["e2b==2.68.1", "e2b-code-interpreter==2.11.16"], os.environ.get("DISK", "out/disk")
if os.path.realpath(sys.prefix) != os.path.realpath(VENV):
    if not os.path.exists(VENV + "/bin/python"): subprocess.run(["uv", "venv", "-q", "--python", "3.12", VENV], check=True)
    if subprocess.run([VENV + "/bin/python", "-c", "import e2b_code_interpreter"], capture_output=True).returncode:
        subprocess.run(["uv", "pip", "install", "-q", "--python", VENV + "/bin/python", *PACKAGES], check=True)
    os.execv(VENV + "/bin/python", [VENV + "/bin/python", os.path.join("tests", "sandbox.py")] + sys.argv[1:])
import asyncio, hashlib, http.client
if not os.path.exists(DISK): sys.exit("run guest/disk.sh first")
COPIES = int(os.environ.get("COPIES", 8))  # At least 3.
bad = 0
def late(*_): raise TimeoutError("a step took over 60 seconds")
signal.signal(signal.SIGALRM, late)
def check(what, ok, seen=""):
    global bad; signal.alarm(60)
    print("ok   " if ok else "FAIL ", what, "" if ok else seen, flush=True); bad |= not ok
def raised(kind, f, *a, **k):
    try: f(*a, **k)
    except kind as e: return e
    return False
def soon(f, limit=60):
    """Whether `f` comes true in time. A guest on a busy or nested host may take long over what is usually instant."""
    end = time.time() + limit
    while not (ok := f()) and time.time() < end: time.sleep(0.05)
    return ok
work = tempfile.mkdtemp(dir="out"); state = work + "/s"; PORT = int(os.environ.get("PORT", 23950))
server = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", "--disk", DISK, "--e2b", str(PORT)],
    stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
line = server.stderr.readline()
if "serving" not in line: sys.exit(line)
# All that code written for E2B has to be told.
os.environ.update(E2B_API_URL=f"http://127.0.0.1:{PORT}", E2B_SANDBOX_URL=f"http://127.0.0.1:{PORT}", E2B_API_KEY=open(state + "/token").read())
for name in "E2B_DEBUG", "E2B_DOMAIN", "E2B_ACCESS_TOKEN": os.environ.pop(name, None)
from e2b import Sandbox, AsyncSandbox, SandboxQuery, SandboxState, CommandExitException, NotFoundException, AuthenticationException, SandboxException, TimeoutException, InvalidArgumentException, FileType
import e2b
try:
    # Sandboxes.
    t = time.time(); s = Sandbox.create(timeout=120, envs={"A": "x y"}, metadata={"who": "a b&c", "n": "1"}); took = time.time() - t
    check("a sandbox is created: %d ms" % (took * 1000), s.is_running())
    i = s.get_info()
    check("it knows its metadata, template and end", i.metadata == {"who": "a b&c", "n": "1"} and i.template_id == "base" and i.state == SandboxState.RUNNING and 100 < i.end_at.timestamp() - time.time() < 121)
    other = Sandbox.create(metadata={"who": "other"})
    found = lambda **q: {x.sandbox_id for x in Sandbox.list(query=SandboxQuery(**q)).next_items()}
    check("sandboxes are listed by metadata", found() == {s.sandbox_id, other.sandbox_id} and found(metadata={"who": "a b&c"}) == {s.sandbox_id} and found(metadata={"who": "none"}) == set())
    pages = Sandbox.list(limit=1); got = []
    while pages.has_next: got += [x.sandbox_id for x in pages.next_items()]
    check("and page by page", len(got) == 2 and set(got) == {s.sandbox_id, other.sandbox_id})
    s.set_timeout(300); check("set_timeout moves the end", 290 < s.get_info().end_at.timestamp() - time.time() < 301)
    # Commands.
    r = s.commands.run("echo $A $B $PWD; whoami; echo no >&2", envs={"B": "z"}, cwd="/tmp")
    check("a command gets its environment, folder and user", (r.stdout, r.stderr, r.exit_code) == ("x y z /tmp\nuser\n", "no\n", 0))
    r = s.commands.run("tr '\\0' '\\n' < /proc/$$/environ | grep -E '^(HOME|PATH|TERM)=' | sort", envs={"PATH": "/mine:/usr/bin:/bin"})
    check("each name is in the environment once", r.stdout == "HOME=/home/user\nPATH=/mine:/usr/bin:/bin\nTERM=dumb\n", r)
    check("/dev/fd and /dev/stdin are there", s.commands.run("echo a | cat /dev/fd/0; echo b | cat /dev/stdin").stdout == "a\nb\n")
    check("it begins at home, and can be root", s.commands.run("pwd").stdout == "/home/user\n" and s.commands.run("id -u", user="root").stdout == "0\n")
    try: s.commands.run("echo out; exit 7"); check("an exit code is an exception", False)
    except CommandExitException as e: check("an exit code is an exception", e.exit_code == 7 and e.stdout == "out\n")
    seen, times = [], []
    s.commands.run("for i in 1 2 3; do printf é$i; sleep 0.2; done; echo e >&2", on_stdout=lambda x: (seen.append(x), times.append(time.time())), on_stderr=seen.append)
    check("output streams as it is made", "".join(seen) == "é1é2é3e\n" and times[-1] - times[0] > 0.3)
    check("a command may be silent for 12 seconds", s.commands.run("sleep 12; echo late").stdout == "late\n")
    check("5 MB of output arrive", len(s.commands.run("head -c 5000000 /dev/zero | tr '\\0' a").stdout) == 5_000_000)
    check("a missing folder is an error", raised(InvalidArgumentException, s.commands.run, "true", cwd="/none"))
    t = time.time()
    check("a timeout ends a command", raised(TimeoutException, s.commands.run, "sleep 41", timeout=1) and time.time() - t < 5 and time.sleep(0.5) is None and "sleep 41" not in s.commands.run("ps -o args").stdout.replace("ps -o", ""))
    # In the background.
    b = s.commands.run("echo on; sleep 43", background=True)
    check("a background command is listed", [p.pid for p in s.commands.list()] == [b.pid] and s.commands.list()[0].args[-1] == "echo on; sleep 43")
    check("kill ends it, once", b.kill() and soon(lambda: s.commands.list() == []) and not s.commands.kill(b.pid) and raised(CommandExitException, b.wait))
    check("and what it started", "sleep 43" not in s.commands.run("ps -o args", user="root").stdout)
    b = s.commands.run("read x; echo got $x; cat", background=True, stdin=True)
    s.commands.send_stdin(b.pid, "héllo\n"); s.commands.send_stdin(b.pid, "more"); s.commands.close_stdin(b.pid)
    check("input reaches a command", b.wait().stdout == "got héllo\nmore")
    b = s.commands.run("cat", background=True, stdin=True); s.commands.stream_input(b.pid, (f"{k}\n" for k in range(500))); s.commands.close_stdin(b.pid)
    check("input can be a stream", b.wait().stdout == "".join(f"{k}\n" for k in range(500)))
    check("input that nobody asked for is refused", raised(SandboxException, s.commands.send_stdin, s.commands.run("sleep 3", background=True).pid, "x"))
    b = s.commands.run("sleep 1; echo late; exit 3", background=True); b.disconnect()
    again = s.commands.connect(b.pid)
    check("a command outlives its connection", (e := raised(CommandExitException, again.wait)) and (e.stdout, e.exit_code) == ("late\n", 3))
    check("its end is remembered a while", raised(CommandExitException, s.commands.connect(b.pid).wait) and raised(NotFoundException, s.commands.connect, 99999))
    # Files.
    data = os.urandom(20_000_001)
    w = s.files.write("dir/new/f", data); check("a 20 MB file arrives intact both ways", w.path == "/home/user/dir/new/f" and s.files.read(w.path, format="bytes") == data and
        s.commands.run("sha256sum < dir/new/f").stdout[:64] == hashlib.sha256(data).hexdigest())
    s.files.write("dir/new/f", "short é"); check("writing replaces", s.files.read("dir/new/f") == "short é" and s.commands.run("stat -c '%U %a' dir/new/f").stdout == "user 644\n")
    # Things that look like the end of a form, across the pieces that it arrives in.
    odd = b"\r\n--\r\n--x" * 50_000 + b"\r\n"
    ws = s.files.write_files([{"path": "/tmp/a b+c%", "data": odd}, {"path": "/tmp/ü", "data": b""}])
    check("several files at once", [x.path for x in ws] == ["/tmp/a b+c%", "/tmp/ü"] and s.files.read("/tmp/a b+c%", format="bytes") == odd and s.files.read("/tmp/ü") == "")
    check("folders are made once", s.files.make_dir("d1/d2") and not s.files.make_dir("d1/d2"))
    s.commands.run("ln -s d2 d1/link; ln -s none d1/dead; echo hi > d1/d2/x; chmod 750 d1/d2/x")
    ls = {e.path: e for e in s.files.list("d1", depth=2)}; x = ls["/home/user/d1/d2/x"]
    # The client itself leaves out links that lead nowhere.
    check("folders are listed", set(ls) == {"/home/user/d1/" + p for p in ("d2", "link", "d2/x")} and [e.name for e in s.files.list("d1")] == ["d2", "link"])
    check("with what there is to know", (x.type, x.size, x.permissions, x.owner, x.group) == (FileType.FILE, 3, "-rwxr-x---", "user", "user") and x.mode == 0o750 and
        abs(x.modified_time.timestamp() - time.time()) < 10 and ls["/home/user/d1/link"].symlink_target == "/home/user/d1/d2" and ls["/home/user/d1/link"].symlink_target_type == FileType.DIR)
    check("exists tells", s.files.exists("d1/d2/x") and not s.files.exists("d1/none"))
    check("files are renamed", s.files.rename("d1/d2/x", "d3/y").path == "/home/user/d3/y" and s.files.read("d3/y") == "hi\n" and not s.files.exists("d1/d2/x"))
    s.files.remove("d1"); check("and removed", not s.files.exists("d1") and raised(NotFoundException, s.files.list, "d1") and raised(NotFoundException, s.files.read, "d1/x"))
    check("a folder is not a file", raised(InvalidArgumentException, s.files.read, "/tmp") and raised(InvalidArgumentException, s.files.list, "/etc/passwd"))
    check("a full disk is reported, and commands still run", raised(e2b.NotEnoughSpaceException, s.files.write, "/dev/shm/x", b"x" * 400_000_000) and s.commands.run("rm /dev/shm/x; echo on").stdout == "on\n")
    # Ports.
    s.files.write("/tmp/web.js", "require('http').createServer((q, r) => { let n = 0; q.on('data', d => n += d.length); q.on('end', () => r.end(q.url + ' ' + n)) }).listen(8080)")
    s.commands.run("node /tmp/web.js", background=True, timeout=0)
    host = s.get_host(8080)
    def fetch(host, body=None):
        # As browsers do: every name below localhost is this computer.
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10); c.request("POST" if body else "GET", "/a?b", body, {"Host": host}); return c.getresponse()
    check("get_host reaches a port: " + host, soon(lambda: fetch(host).status == 200) and fetch(host).read() == b"/a?b 0" and fetch(host, b"x" * 3_000_000).read() == b"/a?b 3000000")
    s.files.write("/tmp/late.js", "require('http').createServer((q, r) => setTimeout(() => r.end('late'), 12000)).listen(8082)")
    s.commands.run("node /tmp/late.js", background=True, timeout=0); soon(lambda: "1F92" in s.commands.run("cat /proc/net/tcp /proc/net/tcp6").stdout)
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30); c.request("GET", "/", headers={"Host": s.get_host(8082)})
    check("a port may be silent for 12 seconds", c.getresponse().read() == b"late")
    check("a closed port says so", fetch(s.get_host(8081)).status == 502 and fetch("8080-000000000000.localhost").status == 502)
    check("host validation", fetch(f"8080-{s.sandbox_id}.example:{PORT}").status == 400 and fetch(f"rebound.example:{PORT}").status == 400)
    s.files.write("/tmp/record.js", r"""
const fs = require('fs')
require('net').createServer({allowHalfOpen:true}, c => {
  c.on('error', () => {})
  let sent = false
  c.on('data', d => {
    fs.appendFileSync('/tmp/seen', d)
    if (!sent) c.write('HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nok')
    sent = true
  })
}).listen(8083, () => fs.writeFileSync('/tmp/seen', ''))
""")
    s.commands.run("node /tmp/record.js", background=True, timeout=0)
    s.commands.run("until test -f /tmp/seen; do sleep .05; done", timeout=5)
    route = {"E2B-Sandbox-Port": "8083", "E2B-Sandbox-Id": s.sandbox_id}
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    c.request("GET", "/", headers={**route, "Host": f"8083-other.localhost:{PORT}"})
    check("conflicting routes", c.getresponse().status == 400)
    pooled = s._envd_api.get("/first", headers={**route, "X-API-Key": "private", "X-Access-Token": "secret"}, timeout=5)
    check("SDK pool closes guest response", pooled.text == "ok" and pooled.headers["connection"] == "close" and s.get_info().sandbox_id == s.sandbox_id)
    import socket
    with socket.create_connection(("127.0.0.1", PORT), timeout=5) as conn:
        conn.sendall((f"POST /second HTTP/1.1\r\nHost: localhost:{PORT}\r\nE2B-Sandbox-Id: {s.sandbox_id}\r\nE2B-Sandbox-Port: 8083\r\n"
                      "X-API-KEY: a\r\nx-api-key: b\r\nx-access-token: c\r\nTransfer-Encoding: chunked\r\n\r\n1\r\nx\r\n0\r\n\r\nGET /forbidden HTTP/1.1\r\n\r\n").encode())
        check("one chunked request", b"200 OK" in conn.recv(4096))
    seen = s.files.read("/tmp/seen").lower()
    check("guest receives neither credentials nor another request", "x-api-key" not in seen and "x-access-token" not in seen and seen.count("http/1.1") == 2 and "/forbidden" not in seen)
    with socket.create_connection(("127.0.0.1", PORT), timeout=14) as conn:
        conn.sendall(f"GET /idle HTTP/1.1\r\nHost: {s.get_host(8083)}\r\n\r\n".encode()); answer = b""
        while d := conn.recv(4096): answer += d
        check("a name takes one request at a time as well", answer.endswith(b"\r\n\r\nok") and b"connection: close" in answer.lower())
    # Pause.
    s.files.write("n", "1"); s.commands.run("while true; do echo $(($(cat n) + 1)) > n; sleep 0.1; done", background=True, timeout=0)
    check("pause pauses, once", s.pause() and not s.pause() and s.get_info().state == SandboxState.PAUSED and not s.is_running() and found(state=[SandboxState.PAUSED]) == {s.sandbox_id})
    check("a paused sandbox says so", raised(e2b.SandboxNotRunningException, s.commands.run, "true"))
    time.sleep(1.5); s = Sandbox.connect(s.sandbox_id, timeout=200); n = int(s.files.read("n") or 0); time.sleep(0.5)
    check("connect resumes, and programs carry on", s.is_running() and int(s.files.read("n") or 0) > n and 190 < s.get_info().end_at.timestamp() - time.time() < 201)
    check("the clock is right", abs(float(s.commands.run("date +%s").stdout) - time.time()) < 1.5)
    s.connect(timeout=10); check("connect never shortens a life", s.get_info().end_at.timestamp() - time.time() > 180)
    # Forks and snapshots.
    s.files.write("who", "parent")
    t = time.time(); forks = s.fork(count=COPIES, timeout=60); took = time.time() - t
    check("fork makes %d: %d ms" % (COPIES, took * 1000), len(forks) == COPIES and len({f.sandbox_id for f in forks}) == COPIES and all(f.files.read("who") == "parent" for f in forks))
    for k, f in enumerate(forks): f.files.write("who", str(k))
    check("each is on its own", [f.files.read("who") for f in forks] == [str(k) for k in range(COPIES)] and s.files.read("who") == "parent")
    check("programs run on in them", forks[0].get_info().metadata == s.get_info().metadata and len(forks[0].commands.list()) == len(s.commands.list()) >= 2 and fetch(forks[0].get_host(8080)).read() == b"/a?b 0")
    check("they know who they are", forks[1].commands.run("echo $E2B_SANDBOX_ID $A").stdout == forks[1].sandbox_id + " x y\n")
    # kill sends the signal and does not wait for the end.
    pids = lambda b: {p.pid for p in b.commands.list()}
    before, one = pids(forks[2]), s.commands.list()[0].pid
    killed = forks[2].commands.kill(one)
    check("a program can be ended in one of them", killed and soon(lambda: pids(forks[2]) == before - {one}) and one in pids(s), (killed, one, before, pids(forks[2]), pids(s)))
    for f in forks: f.kill()
    check("base cannot be replaced", raised(SandboxException, s.create_snapshot, name="base"))
    snap = s.create_snapshot(name="warm"); old = Sandbox.create(snap.snapshot_id, timeout=60)
    check("a snapshot is a template", old.files.read("who") == "parent" and [x.snapshot_id for x in Sandbox.list_snapshots().next_items()] == ["warm"])
    check("and can be deleted", Sandbox.delete_snapshot("warm") and not Sandbox.delete_snapshot("warm") and "404" in str(raised(SandboxException, Sandbox.create, "warm"))); old.kill()
    # The other client.
    async def many():
        a = await AsyncSandbox.create(timeout=60)
        rs = await asyncio.gather(*(a.commands.run(f"sleep 0.2; echo {k}") for k in range(20))); await a.kill()
        return [r.stdout for r in rs]
    check("the asynchronous client, 20 commands at once", asyncio.run(many()) == [f"{k}\n" for k in range(20)])
    # What agents expect to find.
    if s.commands.run("command -v bash && command -v python3 && command -v git && command -v sudo || true").stdout.count("\n") < 4:
        print("skip  bash, python3, git, sudo and run_code: the disk is not from `guest/disk.sh agent`")
    else:
        check("bash's own syntax", s.commands.run("a=(1 2 3); [[ ${#a[@]} == 3 ]] && cat <(echo ${a[-1]})").stdout == "3\n")
        check("sudo, git, pip and python3", s.commands.run("sudo id -u; git init -q r && git -C r status --short; pip --version >/dev/null && python3 -c 'print(6 * 7)'").stdout == "0\n42\n")
        import e2b_code_interpreter as code
        check("without its template, the code interpreter says what is missing", "template 'code-interpreter-v1' not found" in str(raised(SandboxException, code.Sandbox.create)))
        made = subprocess.run([sys.executable, "examples/code_interpreter.py"], capture_output=True, text=True); check("examples/code_interpreter.py makes it", made.returncode == 0, made)
        c = code.Sandbox.create(timeout=60)
        check("run_code: E2B's examples", c.run_code("print('hello world')").logs.stdout == ["hello world\n"] and c.run_code("x = 1; x += 1; x").text == "2" and c.run_code("x + 40").text == "42")
        e = c.run_code("1/0").error; check("run_code reports errors", e.name == "ZeroDivisionError" and "line 1" in e.traceback)
        other_context = c.create_code_context(cwd="/tmp"); check("contexts are apart", c.run_code("'x' in globals()", context=other_context).text == "False")
        import concurrent.futures, json
        def workers():
            return int(c.commands.run("pgrep -f '^python3 .*/run_code.py worker$|^/.*python3 .*/run_code.py worker$' | wc -l").stdout)
        def run(value, ctx=None, timeout=2):
            try: return c.run_code(value, context=ctx, timeout=timeout).text
            except TimeoutException: return None
        check("zero disables the SDK deadline", c.run_code("import time; time.sleep(.2); 42", timeout=0).text == "42")
        check("worker messages carry the run id", c.commands.run("""python3 - <<'PY'
import subprocess, json
p = subprocess.run(['python3', '/usr/local/lib/run_code.py', 'worker'], input=json.dumps(dict(run='abc', code='print("end_of_execution"); 42', env={}))+'\\n', text=True, capture_output=True)
frames = [json.loads(x) for x in p.stdout.splitlines()]
print(bool(frames) and all(f.get('run') == 'abc' for f in frames) and frames[-1]['type'] == 'end_of_execution')
PY""").stdout.strip() == "True")
        check("printed end markers are data", run("print('end_of_execution'); 42") == "42")
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            list(pool.map(c.restart_code_context, [other_context] * 4))
            check("parallel restarts leave one worker per context", workers() == 2, workers())
            active = pool.submit(run, "import time; time.sleep(10)", other_context)
            time.sleep(.25)
            waiting = pool.submit(run, "open('/tmp/stale', 'w').close()", other_context)
            time.sleep(.25)
            c.remove_code_context(other_context)
            concurrent.futures.wait([active, waiting], timeout=3)
            check("deleted contexts cannot be restarted by queued runs", c.commands.run("test ! -e /tmp/stale && echo gone || true").stdout == "gone\n" and workers() == 1)
        abort = http.client.HTTPConnection("127.0.0.1", PORT, timeout=3)
        abort.request("POST", "/execute", json.dumps({"code": "print('active')\nwhile True: pass"}),
                      {"E2b-Sandbox-Id": c.sandbox_id, "E2b-Sandbox-Port": "49999"})
        response = abort.getresponse()
        assert b"active" in response.readline()
        response.close(); abort.close()
        # On nested KVM the first recovery can take over two seconds.
        check("disconnect interrupts a silent loop", run("6*7", timeout=4 if sys.platform == "linux" else 2) == "42")
        for text in ["while True: pass", "import signal; signal.signal(signal.SIGINT, signal.SIG_IGN)\nwhile True: pass"]:
            check("the SDK times out", bool(raised(TimeoutException, c.run_code, text, timeout=.6)))
            check("a timed out worker releases the context", run("6*7") == "42")
        with concurrent.futures.ThreadPoolExecutor(10) as pool:
            jobs = [pool.submit(c.run_code, "import time; time.sleep(2)", timeout=1) for _ in range(10)]
            concurrent.futures.wait(jobs)
            check("the interpreter bounds its queue", any("busy" in str(j.exception()).lower() for j in jobs))
        contexts = [c.create_code_context() for _ in range(7)]
        check("the interpreter bounds contexts", "limit" in str(raised(SandboxException, c.create_code_context)).lower())
        for ctx in contexts: c.remove_code_context(ctx)
        Sandbox.kill(c.sandbox_id); Sandbox.delete_snapshot("code-interpreter-v1")
    # What is not there says so.
    check("unsupported things are refused", all(raised(SandboxException, f) for f in (
        lambda: Sandbox.create(lifecycle={"on_timeout": "pause"}), lambda: Sandbox.create(network={"deny_out": ["1.1.1.1"]}), lambda: s.get_metrics(), lambda: s.pause(keep_memory=False),
        lambda: s.pty.create(e2b.PtySize(rows=2, cols=2)), lambda: s.files.watch_dir("/tmp"), lambda: s.files.write("m", "x", metadata={"a": "b"}), lambda: s.files.write("m", "x", gzip=True),
        lambda: Sandbox.create("no-such-template"))) and len(found()) == 2)
    def inside(key):
        c = http.client.HTTPConnection("127.0.0.1", PORT); c.request("GET", "/files?path=/etc/passwd", headers={"E2b-Sandbox-Id": s.sandbox_id, "X-Access-Token": key}); return c.getresponse().status
    check("the wrong key opens nothing", raised(AuthenticationException, Sandbox.create, api_key="e2b_" + "0" * 40) and inside("x") == inside("") == inside(os.environ["E2B_API_KEY"]) == 401)
    # The end.
    check("kill ends a sandbox, once", s.kill() and not s.kill() and not s.is_running() and raised(NotFoundException, s.get_info))
    other.set_timeout(1); time.sleep(2.3); check("a timeout ends a sandbox", found() == set() and raised(e2b.SandboxNotRunningException, other.commands.run, "true"))
    time.sleep(0.3)
    left = [p for p in subprocess.run(["pgrep", "-f", state], capture_output=True, text=True).stdout.split() if int(p) != server.pid]
    check("nothing is left behind", left == [] and os.listdir(state + "/machines") == os.listdir(state + "/making") == [])
except Exception: traceback.print_exc(); bad = 1
finally:
    signal.alarm(0); server.kill(); server.wait()
    # Whatever a failure left: only processes of this test's own folder.
    for p in subprocess.run(["pgrep", "-f", state], capture_output=True, text=True).stdout.split(): os.kill(int(p), signal.SIGKILL)
    shutil.rmtree(work, ignore_errors=True)
print("FAILED" if bad else "all good"); sys.exit(bad)
