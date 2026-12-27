#!/usr/bin/env python3
"""Uses every part of the control API, and tries to break it. Needs out/disk from guest/disk.sh. No internet."""
import concurrent.futures as cf, hashlib, http.client, os, signal, socket, stat, subprocess, sys, tempfile, threading, time, shutil, traceback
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
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(1 << 22): h.update(part)
    return h.hexdigest()
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
# Below another hypervisor more than a dozen machines at once get very slow. There, set COPIES=8.
COPIES = int(os.environ.get("COPIES", 20))
work = tempfile.mkdtemp(dir="out"); state = work + "/s"; PORT = int(os.environ.get("PORT", 21900))
def serve():
    p = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk", "--listen", str(PORT)],
        stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    line = p.stderr.readline()
    if "serving" not in line: sys.exit(line)
    return p
server = serve(); api = Mitosis(state + "/api.sock")
try:
    m = api.create()
    control = f"{state}/machines/{m.id}/control"
    os.rename(control, control + ".saved")
    try:
        with socket.socket(socket.AF_UNIX) as stalled:
            stalled.bind(control); stalled.listen()
            t = time.monotonic()
            check("a stalled keeper is listed", m.look()["state"] == "unresponsive" and time.monotonic() - t < 6)
            check("and is not called off", refused(500, m.run, "true") and refused(500, m.snapshot, "none"))
        os.unlink(control)
        # Stands for a keeper that has much memory to write.
        with socket.socket(socket.AF_UNIX) as slow:
            slow.bind(control); slow.listen()
            def keep():
                while True:
                    c, _ = slow.accept()
                    with c:
                        late = c.recv(256).split()[1] == b"snapshot"
                        if late: time.sleep(4)
                        c.sendall(b'{"ok": true, "text": "running", "changed_bytes": 5}')
                        if late: return
            keeper = threading.Thread(target=keep, daemon=True); keeper.start()
            check("a snapshot may take longer than other orders", m.snapshot("slow")["changed_bytes"] == 5)
            keeper.join(); api.delete_snapshot("slow")
    finally:
        os.rename(control + ".saved", control)
    # Hung machines. The lock names the process; a stopped one answers nothing and does not go away by itself.
    def process(x):
        """The process that holds the lock of a machine, found without Mitosis."""
        path = f"{state}/machines/{x.id}/lock"
        if sys.platform == "linux":
            import fcntl, struct
            # Linux arm64 and x86-64 use the same struct flock.
            lock = struct.Struct("@hhqqi4x")
            with open(path, "rb") as f:
                query = lock.pack(fcntl.F_WRLCK, os.SEEK_SET, 0, 0, 0)
                kind, _, _, _, pid = lock.unpack(fcntl.fcntl(f, fcntl.F_GETLK, query))
            if kind != fcntl.F_WRLCK: raise RuntimeError(f"no write lock on {path}")
        else:
            out = subprocess.run(["lsof", "-t", path], capture_output=True, text=True).stdout.split()
            pid = int(out[0]) if len(out) == 1 else 0
        if pid <= 1: raise RuntimeError(f"cannot identify keeper for {path}")
        return pid
    def lives(pid): return "Z" not in subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip() != ""
    lost = api.create(); pid = process(lost); os.unlink(f"{state}/machines/{lost.id}/control")
    check("a machine without its socket is not called off", pid and lost.look()["state"] == "unresponsive")
    lost.delete(); check("and can be deleted, process and all", not lives(pid) and refused(404, lost.look))
    hung = api.create(); pid = process(hung); os.kill(pid, signal.SIGSTOP)
    t = time.monotonic(); check("a pause that cannot be done says so", refused(500, hung.pause) and time.monotonic() - t < 5)
    os.kill(pid, signal.SIGCONT); time.sleep(0.5)
    check("and is not done later", hung.look()["state"] == "running" and hung.run("echo", "on").stdout == "on\n")
    hung.pause(); os.kill(pid, signal.SIGSTOP)
    check("nor is a resume", refused(500, hung.resume)); os.kill(pid, signal.SIGCONT); time.sleep(0.5); check("which leaves it paused", hung.look()["state"] == "paused")
    hung.resume(); os.kill(pid, signal.SIGSTOP)
    # More than macOS lets wait for one socket, after which it refuses connections as if there were no process.
    with cf.ThreadPoolExecutor(50) as ex: states = list(ex.map(lambda _: hung.look()["state"], range(300)))
    with socket.socket(socket.AF_UNIX) as c:
        c.setblocking(False)  # Probe a full AF_UNIX backlog without waiting.
        try: c.connect(f"{state}/machines/{hung.id}/control"); full = False
        except OSError: full = True
    check("a hung machine is never called off, however often one asks", set(states) == {"unresponsive"} and (full or sys.platform != "darwin") and refused(500, hung.run, "true") and lives(pid))
    t = time.monotonic(); hung.delete()
    check("deleting it ends its process first", not lives(pid) and time.monotonic() - t < 5 and not os.path.exists(f"{state}/machines/{hung.id}") and refused(404, hung.look))
    dead = api.create(); pid = process(dead); os.kill(pid, signal.SIGKILL); time.sleep(0.3)
    check("a machine whose process was killed is off", dead.look()["state"] == "off" and refused(409, dead.run, "true")); dead.delete()
    for body, status in [(b"1\r\nx\r\n" * 10000 + b"0\r\n\r\n", 204), (b"3\r\nx", 400)]:
        with socket.socket(socket.AF_UNIX) as upload:
            upload.connect(state + "/api.sock")
            upload.sendall(f"PUT /v1/machines/{m.id}/files?path=/tmp/tiny HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n".encode() + body)
            if status == 400: upload.shutdown(socket.SHUT_WR)
            check("chunked upload " + str(status), int(upload.recv(4096).split()[1]) == status)
    with socket.socket(socket.AF_UNIX) as slow:
        slow.settimeout(13); slow.connect(state + "/api.sock"); slow.sendall(b"GET "); time.sleep(5); slow.sendall(b"/")
        check("total head deadline", b"408 Request Timeout" in slow.recv(4096))
    # Each of 100 machines may well have a few streams open.
    held = []
    try:
        for i in range(300): held.append(m.stream("sh", "-c", "echo on; exec sleep 600")); next(held[-1])
        check("300 streams leave room for more", m.run("echo", "on").stdout == "on\n")
    finally:
        for stream in held: stream.close()
        del held
    time.sleep(1); check("and end with their clients", m.sh("pgrep -f 'sleep 600'$").exit_code == 1)
    # Programs.
    r = m.run("sh", "-c", "cat; echo $A $PWD; echo no >&2; exit 7", stdin="héllo ", env=["A=x y"], cwd="/tmp")
    check("a program gets its input, environment and folder", (r.stdout, r.stderr, r.exit_code) == ("héllo x y /tmp\n", "no\n", 7))
    check("arguments arrive as they are", m.run("printf", "%s|", "a b", "", "$HOME", "'\"\\\n").stdout == "a b||$HOME|'\"\\\n|")
    t = time.time(); r = m.run("sh", "-c", "sleep 30 & sleep 30", timeout_ms=300)
    check("a timeout ends a program", r.timed_out and r.signal == 9 and time.time() - t < 2 and m.sh("pgrep sleep").exit_code == 1)
    t = time.time(); r = m.sh("sleep 5 & echo on")
    check("what a program leaves running does not hold up the answer", r.stdout == "on\n" and time.time() - t < 2 and m.sh("pgrep sleep").exit_code == 0)
    check("a missing program is reported", m.run("nonsense").exit_code == 127 and refused(400, m.run))
    big = "x" * 3_000_000
    check("3 MB go in and out", m.run("cat", stdin=big).stdout == big)
    r = m.sh("head -c 20000000 /dev/zero | tr '\\0' a")
    check("endless output is cut, and said to be", r.truncated and len(r.stdout) == 16 << 20)
    check("a program may ignore its input", m.run("true", stdin=big).exit_code == 0)
    # More than the buffers on the way hold, and just within what a request may.
    check("or leave it for 12 seconds", m.sh("sleep 12; wc -c", stdin="x" * 4_190_000).stdout == "4190000\n")
    check("and be silent for as long", m.sh("sleep 12; echo late").stdout == "late\n")
    seen, times = [], []
    for part in m.stream("sh", "-c", "for i in 1 2 3; do printf 'é%s' $i; sleep 0.2; done; exit 4"): seen.append(part); times.append(time.time())
    check("output streams as it is made", "".join(p.get("stdout", "") for p in seen) == "é1é2é3" and seen[-1]["exit_code"] == 4 and times[-1] - times[0] > 0.4)
    c = api.open("POST", f"machines/{m.id}/exec", {"cmd": ["sh", "-c", "echo a; exec sleep 77"], "stream": True}); c.readline(); c.close(); del c; time.sleep(0.3)
    check("a client that leaves takes its program along", m.sh("pgrep -f 'sleep 77'$").exit_code == 1)
    # Files.
    data = os.urandom(20_000_001); m.write("/root/new/dir/f", data, 0o750)
    check("a 20 MB file arrives intact both ways", m.sh("sha256sum < /root/new/dir/f").stdout[:64] == hashlib.sha256(data).hexdigest() and m.read("/root/new/dir/f") == data)
    check("its mode is kept", m.sh("stat -c %a /root/new/dir/f").stdout == "750\n")
    m.write("/root/empty", b""); check("an empty file is a file", m.read("/root/empty") == b"")
    check("missing files and folders are errors", refused(400, m.read, "/none") and refused(400, m.write, "/proc/x/y", b"1") and refused(400, m.read, "/root"))
    # Snapshots.
    m.sh("echo one > /root/v; sync; (while true; do sleep 1; done) & head -c 60000000 /dev/urandom > /dev/shm/r")
    m.pause(); s1, s2, s3 = m.snapshot("s1"), m.snapshot("s1-full", full=True), m.snapshot("s1-verify", verify=True)
    check("only changes are written, and nothing is missed: %d MB in %d ms" % (s1["changed_bytes"] >> 20, s1["took_us"] // 1000),
        0 < s1["changed_bytes"] < 400 << 20 and digest(state + "/snapshots/s1/memory") == digest(state + "/snapshots/s1-full/memory"))
    check("comparing every page finds the same: %d ms" % (s3["took_us"] // 1000), digest(state + "/snapshots/s1-verify/memory") == digest(state + "/snapshots/s1/memory"))
    check("a paused machine says so", m.look()["state"] == "paused" and refused(409, m.run, "true"))
    sure = m.snapshot("sure", durable=True); check("one can wait for the drive: %d ms" % (sure["took_us"] // 1000), digest(state + "/snapshots/sure/memory") == digest(state + "/snapshots/s1/memory"))
    api.delete_snapshot("sure")
    m.resume(); m.sh("echo two > /root/v")
    old = api.create("s1"); check("a snapshot is a moment in time", old.sh("cat /root/v").stdout == "one\n" and m.sh("cat /root/v").stdout == "two\n")
    check("a name is used once", refused(409, m.snapshot, "s1") and refused(400, m.snapshot, "../x") and refused(404, api.create, "../machines"))
    old.sh("echo three > /root/v; head -c 9000000 /dev/urandom | tee /dev/shm/r2 | sha256sum > /root/sum"); old.snapshot("s2")
    for s in "s1", "s1-full", "s1-verify": api.delete_snapshot(s)
    old.sh("echo four > /root/v"); old.snapshot("s3"); old.delete(); api.delete_snapshot("s2"); new = api.create("s3")
    check("a chain of snapshots outlives its beginning", new.sh("cat /root/v; sha256sum < /dev/shm/r2 | cmp - /root/sum && echo same").stdout == "four\nsame\n")
    check("the guest's file system is whole", "error" not in new.sh("dmesg | grep -i ext4").stdout.lower())
    # Forks.
    m.sh("echo -n parent > /root/who"); copies = m.fork(COPIES, ports=[{"guest": 80}])
    check("copies know what the parent knew", all(c.sh("cat /root/who").stdout == "parent" for c in copies))
    check("copies draw different random numbers", len({c.sh("head -c 16 /dev/urandom | od -An -tx1").stdout for c in copies}) == COPIES)
    for i, c in enumerate(copies): c.write("/root/w/cgi-bin/x", b"#!/bin/sh\necho Content-Type: x/y\necho\ncat /root/who\n", 0o755); c.sh(f"echo -n copy-{i} > /root/who")
    def web(i, c):
        c.sh("(while true; do printf 'HTTP/1.0 200 OK\\r\\n\\r\\n' | cat - /root/who | nc -l -p 80; done) >/dev/null 2>&1 &")
        for _ in range(100):
            time.sleep(0.05)
            try:
                h = http.client.HTTPConnection("127.0.0.1", c.port(80), timeout=10); h.request("GET", "/")
                if got := h.getresponse().read(): return got == b"copy-%d" % i
            except (ConnectionError, http.client.HTTPException): pass
    with cf.ThreadPoolExecutor(COPIES) as ex:
        check("each copy has a port of its own", all(ex.map(web, range(COPIES), copies)))
        check("200 programs at once", all(ex.map(lambda i: copies[i % COPIES].run("echo", str(i)).stdout == f"{i}\n", range(200))))
    check("without internet nothing is reachable", copies[0].sh("nc -w 2 1.1.1.1 443 </dev/null").exit_code != 0)
    # Time.
    m.pause(); time.sleep(2); m.resume()
    def clock_error(machine):
        # date prints whole seconds. Compare to the host interval containing the sample.
        before = time.time()
        stamp = int(machine.sh("date +%s").stdout)
        after = time.time()
        return max(before - stamp, stamp - after, 0)
    drift = clock_error(m), clock_error(new)
    check(f"the clock is right after a pause ({drift[0]:.3f}s, {drift[1]:.3f}s)", max(drift) < 1.2)
    brief = api.create(ttl_s=1); time.sleep(2.2)
    check("a machine lives as long as it was given", refused(404, brief.look))
    # Trouble.
    gone = api.create(); gone.sh("(sleep 0.2; poweroff -f) &"); time.sleep(1)
    check("a machine that turned itself off says so", gone.look()["state"] == "off" and refused(409, gone.run, "true") and "is off" in gone.console()); gone.delete()
    check("deleted means gone", refused(404, gone.look) and refused(404, gone.run, "true"))
    for raw in b"", b"GET", b"\r\n\r\n", b"GET / HTTP/1.1\r\n\r\n", b"POST /v1/machines HTTP/1.1\r\nContent-Length: 9\r\n\r\n{", b"X" * 40000, b"POST /v1/machines HTTP/1.1\r\nContent-Length: 1\r\n\r\n{", os.urandom(5000) + b"\r\n\r\n":
        s = socket.socket(socket.AF_UNIX); s.connect(state + "/api.sock")
        try: s.sendall(raw); s.shutdown(socket.SHUT_WR); s.recv(1000)
        except OSError: pass
        s.close()
    check("bad requests are refused", refused(400, api.call, "POST", "machines", {"count": 0}) and refused(400, api.call, "POST", "machines", {"count": "x"}) and
        refused(400, api.create, ports=[{"guest": 777}]) and refused(404, api.call, "GET", "machines/..%2fsnapshots%2fbase") and refused(404, api.call, "GET", "nothing"))
    before = len(api.machines()); taken = copies[0].port(80)
    check("a taken port fails cleanly", refused(500, api.create, ports=[{"guest": 80, "host": taken}]) and len(api.machines()) == before and os.listdir(state + "/making") == [])
    # Two snapshots take turns under one name while machines are made from it. Each machine must be all of one of them.
    turns = [api.create(), api.create()]
    for i, t in enumerate(turns): t.sh(f"echo {i} > /root/turn; echo {i} > /dev/shm/turn; sync")
    turns[0].snapshot("turn")
    def swap():
        for i in range(60):
            try: api.delete_snapshot("turn")
            except Error: pass
            turns[i % 2].snapshot("turn")
    def pick(_):
        got = []
        while not s.done():
            try: x = api.create("turn")
            except Error: time.sleep(0.001); continue
            got.append(x.sh("cat /root/turn /dev/shm/turn").stdout); x.delete()
        return got
    with cf.ThreadPoolExecutor(5) as ex:
        s = ex.submit(swap); got = sum(ex.map(pick, range(4)), []); s.result()
    check(f"a snapshot replaced meanwhile is never mixed ({len(got)} made)", got and set(got) <= {"0\n0\n", "1\n1\n"} and (len(got) < 20 or len(set(got)) == 2))
    for t in turns: t.delete()
    # Access.
    mine = open(state + "/token").read()
    check("TCP needs the token", refused(401, Mitosis(port=PORT).machines) and refused(401, Mitosis(port=PORT, token="x" * 64).machines) and len(Mitosis(port=PORT, token=mine).machines()) == before)
    check("only this user can read the state", all(stat.S_IMODE(os.stat(state + p).st_mode) & 0o77 == 0 for p in ("", "/token", "/api.sock", f"/machines/{m.id}", f"/machines/{m.id}/control")))
    # The server is not what keeps machines alive.
    server.send_signal(signal.SIGKILL); server.wait(); server = serve()
    check("machines outlive the server", m.sh("cat /root/v").stdout == "two\n" and len(api.machines()) == before)
    for x in api.machines(): x.delete()
    time.sleep(0.3)
    left = [p for p in subprocess.run(["pgrep", "-f", state], capture_output=True, text=True).stdout.split() if int(p) != server.pid]
    check("nothing is left behind", left == [] and os.listdir(state + "/machines") == os.listdir(state + "/making") == [])
except Exception:
    bad = 1; traceback.print_exc(); time.sleep(float(os.environ.get("HOLD", 0)))
    for x in os.listdir(state + "/machines"): print("---", x, open(f"{state}/machines/{x}/console", errors="replace").read()[-int(os.environ.get("TAIL", 400)):])
finally:
    subprocess.run(["pkill", "-9", "-f", state]); time.sleep(0.3); shutil.rmtree(work, ignore_errors=True)
sys.exit(bad)
