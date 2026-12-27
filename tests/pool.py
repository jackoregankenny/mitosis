#!/usr/bin/env python3
"""Memory that comes back, machines of any size, and a memory budget for all of them. Needs out/disk from guest/disk.sh.
What machines use is measured here from outside, by asking macOS about each process every few milliseconds.
Takes up to 3 GB of memory for about a minute. No internet."""
import concurrent.futures as cf, ctypes, hashlib, os, signal, socket, struct, subprocess, sys, tempfile, threading, time, shutil, traceback
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(ROOT); sys.path.insert(0, "clients"); sys.dont_write_bytecode = True
from mitosis import Mitosis, Error
MB, bad = 1 << 20, 0
def check(what, ok):
    global bad
    print("ok   " if ok else "FAIL ", what, flush=True); bad |= not ok; signal.alarm(60)
def stuck(*_):
    """No step takes longer than a minute. Says what the pool looks like, and ends the machines, so that nothing waits for them."""
    try: print("      pool:", pool(), flush=True)
    except Exception: pass
    subprocess.run(["pkill", "-9", "-f", state]); raise TimeoutError("a step took longer than 60 s")
signal.signal(signal.SIGALRM, stuck); signal.alarm(60)
def refused(status, f, *a, **k):
    try: f(*a, **k)
    except Error as e: return e.status == status and str(e)
    return False
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(1 << 22): h.update(part)
    return h.hexdigest()
def until(what, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if got := what(): return got
        time.sleep(0.05)
    return False
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
linux = sys.platform.startswith("linux")
if not linux: libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
def peer(path):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(path)
        return struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0] if linux else s.getsockopt(0, 2)
def warden(): return peer(state + "/pool.sock")
def replaced(old):
    try: return warden() != old
    except OSError: return False
def footprint(pid):
    if linux:
        try: return int(open(f"/proc/{pid}/status").read().split("RssAnon:")[1].split()[0]) * 1024
        except (OSError, IndexError): return 0
    b = (ctypes.c_uint64 * 16)(); return b[9] if libproc.proc_pid_rusage(pid, 0, b) == 0 else 0
work = tempfile.mkdtemp(dir="out"); state = work + "/s"; pids = {}
def pid(m):
    """The process behind a machine: whoever listens on its socket file."""
    if m.id not in pids:
        pids[m.id] = peer(f"{state}/machines/{m.id}/agent")
    return pids[m.id]
def used(m): return footprint(pid(m))
def busy_for(m):
    """Seconds of processor time that a machine has had."""
    if linux: return sum(map(int,open(f"/proc/{pid(m)}/stat").read().split()[13:15])) / os.sysconf("SC_CLK_TCK")
    b = (ctypes.c_uint64 * 16)(); libproc.proc_pid_rusage(pid(m), 0, b); return (b[2] + b[3]) / 24e6
def returned(m): return struct.unpack("16Q", open(f"{state}/machines/{m.id}/gauge", "rb").read(128))[3]
class Watch:
    """The largest sum of footprints since it began, as macOS states them."""
    def __enter__(self): self.peak, self.on = 0, True; self.t = threading.Thread(target=self.run); self.t.start(); return self
    def run(self):
        while self.on: self.peak = max(self.peak, sum(map(footprint, list(pids.values())))); time.sleep(0.003)
    def __exit__(self, *_): self.on = False; self.t.join()
server = None
def serve(*more):
    global server
    server = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk", *more], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    line = server.stderr.readline()
    if "serving" not in line: sys.exit(line)
def stop(): server.send_signal(signal.SIGKILL); server.wait()
def clear():
    for x in api.machines(): x.delete()
    pids.clear()
api = Mitosis(state + "/api.sock")
def pool(): return api.call("GET", "pool")
def member(m): return next(x for x in pool()["machines"] if x["id"] == m.id)
try:
    serve()
    plain = api.create()
    check("base without a pool keeps its size", plain.info["memory_max_bytes"] == 512 * MB)
    plain.delete()
    # Memory comes back.
    m = api.create(); start = used(m)
    m.sh("mount -o remount,size=90% /dev/shm; head -c 350000000 /dev/urandom > /dev/shm/a"); full = used(m); m.sh("rm /dev/shm/a")
    until(lambda: used(m) < start + 50 * MB); after = used(m)
    check(f"what a guest frees comes back by itself: {start // MB} MB, {full // MB} in use, {after // MB} after", full > start + 330 * MB and after < start + 50 * MB)
    check("without --memory there is no pool", refused(404, pool))
    m.delete()
    capped = api.create(balloon_mib=16)
    check("a requested balloon grows", until(lambda: capped.look()["balloon_bytes"] == 16 * MB))
    stop(); serve(); time.sleep(.4)
    check("ordinary restart preserves user target", capped.look()["balloon_bytes"] == 16 * MB)
    stop(); serve("--memory", "256M"); stop(); serve()
    check("leaving a pool restores the target", until(lambda: capped.look()["balloon_bytes"] == 16 * MB))
    child = capped.fork()[0]
    check("a fork inherits the target", until(lambda: child.look()["balloon_bytes"] == 16 * MB))
    child.delete(); capped.delete()
    check("a target cannot exceed RAM", refused(400, api.create, balloon_mib=513))
    fresh = api.create(memory_mb=256)
    check("private base cannot be deleted", refused(404, api.delete_snapshot, "base-256"))
    fresh.sh("touch /root/poison"); fresh.snapshot("base-256"); fresh.delete()
    clean = api.create(memory_mb=256)
    check("public snapshot cannot poison a fresh boot", clean.sh("test ! -e /root/poison && echo clean").stdout.strip() == "clean")
    clean.delete(); api.delete_snapshot("base-256")
    stop()
    contenders = [subprocess.Popen(["./out/mitosis","serve",state],stderr=subprocess.PIPE,text=True) for _ in range(2)]
    answers = [p.stderr.readline() for p in contenders]
    winners = [p for p,line in zip(contenders,answers) if "serving" in line]
    check("one server wins the lock", len(winners)==1)
    for p in contenders:
        if p not in winners: p.wait(3)
    server = winners[0]
    large = api.create(balloon_mib=0)
    large.sh("mount -o remount,size=90% /dev/shm; dd if=/dev/zero of=/dev/shm/saved bs=1M count=290")
    stop(); serve("--memory", "256M")
    check("over-budget guest hibernates without growth", until(lambda: large.look()["state"]=="off", 20))
    names = [s["id"] for s in api.call("GET","snapshots")["snapshots"] if s["id"].startswith("recovery-")]
    large.delete(); stop(); serve()
    if names:
        recovered = api.create(names[0])
        check("recovery snapshot keeps guest data", recovered.sh("wc -c </dev/shm/saved").stdout.strip()==str(290*MB))
        recovered.delete(); api.delete_snapshot(names[0])
    else: check("recovery snapshot exists",False)
    # Snapshots of memory that was given back and used again, over three generations.
    m, same, sums = api.create(), [], []
    for turn in range(3):
        m.sh(f"""mount -o remount,size=90% /dev/shm; echo 0 > /proc/sys/kernel/randomize_va_space
            """)
        for cycle in range(1,7):
            m.sh(f"""i={cycle}
              for k in 1 2 3 4 5 6 7 8; do head -c $((k * 5000000 + i * 4097)) /dev/urandom > /dev/shm/f$k & done; wait
              mkdir -p /dev/shm/small; for k in $(seq 300); do head -c $((k * 97)) /dev/urandom > /dev/shm/small/$k; done
              rm /dev/shm/f[1357]; rm /dev/shm/small/*[02468]; sleep 2.2
            """)
            print(f"      generation {turn+1}, churn {cycle}/6", flush=True)
            signal.alarm(60)
        m.sh(f"""head -c 30000000 /dev/urandom > /dev/shm/keep{turn}; find /dev/shm -type f | sort | xargs sha256sum > /root/sums; sync""")
        gave = returned(m); m.pause(); a = m.snapshot(f"g{turn}"); m.snapshot(f"g{turn}-full", full=True); before = used(m)
        same.append(digest(f"{state}/snapshots/g{turn}/memory") == digest(f"{state}/snapshots/g{turn}-full/memory"))
        m.delete(); api.delete_snapshot(f"g{turn}-full"); m = api.create(f"g{turn}")
        sums.append(m.sh("sha256sum -c /root/sums >/dev/null && wc -l < /root/sums").stdout.strip())
        print(f"      generation {turn + 1}: {gave // MB} MB given back, {a['changed_bytes'] // MB} MB saved, {before // MB} MB in use", flush=True); signal.alarm(60)
    check("an incremental snapshot equals a full one after heavy churn", same == [True] * 3 and gave > 100 * MB)
    check(f"copies made from them have every file intact: {sums}", all(sums))
    clear()
    # Sizes.
    big = api.create(memory_mb=4096); few = used(big)
    check(f"a machine of 4096 MB costs {few // MB} MB until it uses more", few < 40 * MB and big.info["memory_max_bytes"] == 4096 * MB)
    big.sh("mount -o remount,size=90% /dev/shm")
    def pieces(machine, write):
        sums = []
        for i in range(6):
            # A part takes about a second, but has taken more than half a minute in a small Lima VM.
            signal.alarm(240)
            path = f"/dev/shm/part{i}"
            command = f"head -c 200000000 /dev/urandom > {path} && " if write else ""
            result = machine.sh(command + f"sha256sum {path}")
            assert result.exit_code == 0 and len(result.stdout.split()[0]) == 64
            sums.append(result.stdout)
            print(f"      large guest {'wrote' if write else 'verified'} part {i+1}/6", flush=True)
            signal.alarm(60)
        return sums
    original = pieces(big, True)
    most = used(big)
    s = big.snapshot("big"); seen = big.look()["memory_bytes"]
    copy = api.create("big")
    check(f"it can use {most // MB} MB, and a copy of its snapshot works", most > 1100 * MB and pieces(copy, False) == original)
    check(f"a snapshot does not change what it seems to use: {seen // MB} MB", abs(seen - most) < 100 * MB)
    why = refused(400, api.create, "big", memory_mb=512); check(f"another size is refused: {why}", why)
    check("and so are sizes that make no sense", refused(400, api.create, memory_mb=1) and refused(400, api.create, memory_mb=1 << 40))
    clear(); stop()
    # The pool. Two machines fill up with caches and go idle, then a third needs most of the memory.
    serve("--memory", "2G")
    arm_linux = linux and os.uname().machine in ("aarch64", "arm64")
    if not arm_linux:
        check("startup prepares the default size before a create", until(lambda: os.path.exists(state + "/sizes/base-1792/state")))
    default, explicit = api.create(), api.create(memory_mb=256)
    check("base gets the pool share unless given a size", default.info["memory_max_bytes"] == (512 if arm_linux else 1792) * MB and explicit.info["memory_max_bytes"] == 256 * MB)
    explicit.snapshot("small")
    restored = api.create("small")
    check("a pooled restore keeps the snapshot size", restored.info["memory_max_bytes"] == 256 * MB)
    restored.delete(); api.delete_snapshot("small")
    default.delete(); explicit.delete(); stop()
    LIMIT = 1024 * MB; serve("--memory", "1G")
    capped = api.create(balloon_mib=16)
    check("small pools keep the 512 MiB ceiling", capped.info["memory_max_bytes"] == 512 * MB)
    check("with room the pool leaves a capped machine alone", until(lambda: any(x["id"] == capped.id and x["wanted_balloon_bytes"] == 0 for x in pool()["machines"])))
    capped.delete()
    old = warden()
    os.kill(old, signal.SIGKILL)
    check("warden respawns while idle", until(lambda: replaced(old), 5))
    idle = [api.create(), api.create()]; busy = api.create(memory_mb=1024); [pid(x) for x in idle + [busy]]
    with Watch() as w:
        for x in idle: x.sh("head -c 300000000 /dev/urandom > /root/cache; sync")
        until(lambda: pool()["used_bytes"] > 0, 1); time.sleep(3)
        before = [used(x) for x in idle]
        t = time.time(); busy.sh("mount -o remount,size=95% /dev/shm; for i in 1 2 3 4 5 6 7; do head -c 100000000 /dev/urandom > /dev/shm/$i; done"); t = time.time() - t
        after, big = [used(x) for x in idle], used(busy)
    check(f"one grows to {big // MB} MB in {t:.1f} s while others shrink from {[b // MB for b in before]} to {[a // MB for a in after]} MB", big > 650 * MB and sum(after) < sum(before) - 150 * MB)
    check(f"together they never have more than {LIMIT // MB} MB: {w.peak // MB} MB at most", w.peak <= LIMIT)
    check("the idle ones still have their files", all(x.sh("wc -c < /root/cache").stdout == "300000000\n" for x in idle))
    p = pool(); print("      balloons:", [x["balloon_bytes"] // MB for x in p["machines"]], "MB, pool:", p["state"])
    # Nobody can spare anything now.
    t = time.time(); why = refused(503, api.many, 20); check(f"machines that do not fit are refused after {time.time() - t:.1f} s: {why}", why and time.time() - t < 3)
    with cf.ThreadPoolExecutor(1) as ex:
        later = ex.submit(api.many, 7, wait_s=20); time.sleep(1.5); waits = not later.done() and pool()["waiting"] == 1
        busy.delete(); got = later.result()
    check("or wait until there is room", waits and len(got) == 7)
    for x in got: x.delete()
    pids.clear(); [pid(x) for x in idle]
    until(lambda: all(x["wanted_balloon_bytes"] == x["balloon_bytes"] == 0 for x in pool()["machines"]))
    check("what was asked for is given back", all(x["balloon_bytes"] == 0 for x in pool()["machines"]) and all(int(x.sh("awk '/MemFree/{print $2}' /proc/meminfo").stdout) > 200_000 for x in idle[:1]))
    clear()
    # Copies of a machine that share what it had, and then all want more than there is.
    first = api.create(memory_mb=1024); first.sh("mount -o remount,size=95% /dev/shm; head -c 150000000 /dev/urandom > /dev/shm/shared"); time.sleep(0.5)
    copies, small = first.fork(5), api.create(); [pid(x) for x in copies + [first, small]]; each = max(used(x) for x in copies)
    check(f"five copies share 150 MB: {each // MB} MB each", each < 40 * MB)
    with Watch() as w, cf.ThreadPoolExecutor(6) as ex:
        jobs = [ex.submit(x.sh, "for i in 1 2 3 4; do head -c 75000000 /dev/zero | tr '\\0' x > /dev/shm/$i; done; cat /dev/shm/[1-4] | wc -c") for x in copies]
        held = until(lambda: [x for x in pool()["machines"] if x["held"]], 20); time.sleep(3); p = pool(); done = sum(j.done() for j in jobs)
        check(f"when all want too much, {sum(x['held'] for x in p['machines'])} are held, {done} finished: {p['used_bytes'] // MB} MB in use", held and p["state"] == "full" and p["used_bytes"] <= LIMIT)
        first_look = [(x, busy_for(x)) for x in copies if member(x)["held"]]; time.sleep(1); most = max(busy_for(x) - t for x, t in first_look if member(x)["held"])
        check(f"those that are held use no processor: {most * 1000:.0f} ms in a second", most < 0.05)
        still = next(x for x in copies if member(x)["held"]); why = refused(409, still.run, "true")
        check(f"a held machine says so: {why}", why and "held" in why and still.look()["held"] and still.info["state"] == "running")
        check("one that needs little goes on", small.sh("head -c 10000000 /dev/urandom > /dev/shm/x; echo here").stdout == "here\n")
        for x in (first, small): x.delete(); pids.pop(x.id)
        # Whoever is done makes room for the others.
        end = time.time() + 40
        while time.time() < end and any(x.id in pids for x in copies):
            for j, x in zip(jobs, copies):
                if j.done() and x.id in pids: x.delete(); pids.pop(x.id)
            time.sleep(0.05)
        ends = [j.result() for j in jobs] if all(j.done() for j in jobs) else []
    check(f"held machines lose nothing: {len(ends)} of 5 finish once there is room", len(ends) == 5 and all(r.stdout.strip() == "300000000" for r in ends))
    check(f"all the while they had {w.peak // MB} MB at most", w.peak <= LIMIT)
    clear()
    # Guests that do not do as they are asked.
    rogue = api.create(memory_mb=2048); good = api.create(); [pid(x) for x in (rogue, good)]
    rogue.sh("echo virtio3 > /sys/bus/virtio/drivers/virtio_balloon/unbind; for d in /sys/bus/virtio/drivers/virtio_balloon/virtio*; do echo ${d##*/} > /sys/bus/virtio/drivers/virtio_balloon/unbind; done; mount -o remount,size=95% /dev/shm")
    with Watch() as w, cf.ThreadPoolExecutor(1) as ex:
        j = ex.submit(rogue.sh, "for i in 1 2 3 4; do head -c 400000000 /dev/zero | tr '\\0' x > /dev/shm/$i & done; wait")
        started = time.monotonic()
        held = until(lambda: member(rogue)["held"], 45)
        print(f"      first hold after {time.monotonic()-started:.1f}s, {member(rogue)}", flush=True)
        time.sleep(2)
        r = good.sh("head -c 20000000 /dev/urandom > /dev/shm/x; wc -c < /dev/shm/x").stdout
        check(f"a guest without a balloon that takes all it can is held at {member(rogue)['memory_bytes'] // MB} MB", held and member(rogue)["held"])
        check(f"the others still get what they were promised, and {w.peak // MB} MB is the most that was in use", r == "20000000\n" and w.peak <= LIMIT)
        old = warden(); os.kill(old, signal.SIGKILL)
        check("warden takes over held and running guests", until(lambda: replaced(old),5) and until(lambda: member(rogue)["held"]))
        check("no unlimited admission", refused(503,api.many,20))
        # Killing the server does not lift the limit, and neither does a new one.
        stop(); time.sleep(0.5); a = used(rogue); time.sleep(1); check("the pool outlives the server", used(rogue) <= a + MB and os.path.exists(state + "/pool.sock"))
        old = warden()
        invalid = subprocess.run(["./out/mitosis","serve",state,"--memory","1M"],capture_output=True,timeout=5)
        check("invalid handover leaves warden alive", invalid.returncode and warden()==old)
        serve("--memory", "1G"); time.sleep(1); check("a new server takes over", member(rogue)["held"] and used(rogue) <= a + 40 * MB)
        rogue.delete(); pids.pop(rogue.id)
        try: j.result(5)
        except Exception: pass
    clear()
    growers = api.many(8)
    for x in growers: pid(x)
    with Watch() as w, cf.ThreadPoolExecutor(8) as ex:
        jobs = [ex.submit(x.sh,"dd if=/dev/zero of=/dev/shm/burst bs=1M count=180 && wc -c < /dev/shm/burst") for x in growers]
        try:
            paused = until(lambda: any(m["held"] for m in pool()["machines"]),10)
            time.sleep(.5)
            settled = until(lambda: pool()["used_bytes"] <= LIMIT, 12)
            # Finish the same requests, including any that could not all fit together.
            peak = w.peak
            check(f"eight growers peak {peak} bytes, overshoot {max(0,peak-LIMIT)} bytes",
                  paused and settled and 0 < peak <= LIMIT + 64 * MB)
            stop(); serve("--memory", "2G")
            results = [job.result(20) for job in jobs]
            check("eight complete writes", all(r.exit_code == 0 and r.stdout.strip() == str(180 * MB) for r in results))
        finally: clear()
    check("a pool that cannot work is refused", "at least" in subprocess.run(["./out/mitosis", "serve", work + "/t", "out/vmlinuz", "out/initrd.gz", "--memory", "10M"], capture_output=True, text=True).stderr)
    clear(); stop()
    check("nothing is left behind", until(lambda: subprocess.run(["pgrep", "-f", state], capture_output=True).returncode == 1, 5))
except Exception:
    bad = 1; traceback.print_exc()
    try: print(pool())
    except Exception: pass
finally:
    subprocess.run(["pkill", "-9", "-f", state]); time.sleep(0.3); shutil.rmtree(work, ignore_errors=True)
sys.exit(bad)
