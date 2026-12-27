#!/usr/bin/env python3
"""Looks for guests that stop answering, or whose memory is not what it was. For Linux hosts, as root.
  tests/hang.py [MINUTES]
Each round pauses, snapshots, resumes and forks a busy machine, and asks every copy for its memory, its disk and its network.
A round that takes longer than LIMIT seconds (default 60) counts as a hang. Then the machines stay up until what can be known
about them is in the folder $LOGS (default out/hang). COPIES (default 4) copies are made each round. SEED repeats a run."""
import concurrent.futures as cf, glob, json, os, random, re, shutil, subprocess, sys, tempfile, time, traceback
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, "clients"); sys.dont_write_bytecode = True
from mitosis import Mitosis
MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 5
COPIES, LIMIT, LOGS = int(os.environ.get("COPIES", 4)), float(os.environ.get("LIMIT", 60)), os.environ.get("LOGS", "out/hang")
SEED = int(os.environ.get("SEED", time.time())); dice = random.Random(SEED)
os.makedirs(LOGS, exist_ok=True)
work = tempfile.mkdtemp(dir="out"); state = work + "/s"
def counters():
    out = {}
    for f in glob.glob("/sys/kernel/debug/kvm/*"):
        if os.path.isfile(f) and not f.endswith("hist"):
            try: out[os.path.basename(f)] = int(open(f).read())
            except (OSError, ValueError): pass
    cpu = [int(x) for x in open("/proc/stat").readline().split()[1:]]
    out["busy"], out["idle"] = sum(cpu) - cpu[3] - cpu[4], cpu[3] + cpu[4]
    return out
def tell(**what):
    line = json.dumps(what); print(line, flush=True); log.write(line + "\n"); log.flush()
def keepers(): return [int(p) for p in subprocess.run(["pgrep", "-f", state], capture_output=True, text=True).stdout.split() if int(p) != server.pid]
TRACE = "/sys/kernel/tracing"
def where(to, seconds=2):
    """The addresses at which each guest was entered. One that hangs has the same few for ever, and no guest faults."""
    def put(name, text):
        with open(f"{TRACE}/{name}", "w") as f: f.write(text)
    events = [e for e in ("kvm_entry", "kvm_exit", "kvm_guest_fault", "kvm_timer_update_irq") if os.path.exists(f"{TRACE}/events/kvm/{e}")]
    put("trace", ""); put("buffer_size_kb", "8192")
    for e in events: put(f"events/kvm/{e}/enable", "1")
    time.sleep(seconds)
    for e in events: put(f"events/kvm/{e}/enable", "0")
    seen = {}
    with open(f"{TRACE}/trace") as f, open(to, "w") as out:
        for l in f:
            out.write(l)
            if (g := re.match(r"\s*(\S+)-(\d+)\s.*kvm_entry: PC: (\S+)", l)): at = seen.setdefault(g[2], {}); at[g[3]] = at.get(g[3], 0) + 1
    put("trace", "")
    for p, at in seen.items(): print(f"thread {p}: {sum(at.values())} entries at {len(at)} addresses, most at", sorted(at.items(), key=lambda x: -x[1])[:3], flush=True)
def evidence(why):
    """Everything about the machines that a later reader could want, before they are gone."""
    to = f"{LOGS}/hang-{int(time.time())}"; os.makedirs(to); print("evidence in", to, flush=True)
    open(to + "/why", "w").write(f"seed {SEED}\n{why}")
    for name in os.listdir(state + "/machines"): shutil.copy(f"{state}/machines/{name}/console", f"{to}/{name}.console")
    for part in range(2):
        for p in keepers():
            with open(f"{to}/{p}.{part}", "w") as f:
                for x in "wchan", "status", "stat", "syscall", "stack", "maps", "schedstat":
                    for t in glob.glob(f"/proc/{p}/task/*/{x}"):
                        try: f.write(f"--- {t}\n{open(t).read()}\n")
                        except OSError as e: f.write(f"--- {t} {e}\n")
        json.dump(counters(), open(f"{to}/counters.{part}", "w")); time.sleep(3)
    open(to + "/dmesg", "w").write(subprocess.run(["dmesg"], capture_output=True, text=True).stdout)
    try: where(to + "/trace")
    except OSError as e: print("no trace:", e, flush=True)
    # A guest's memory shows where its kernel stands: pages differ from the snapshot only where it wrote.
    if os.environ.get("KEEP_MEMORY"):
        for p in keepers():
            for line in open(f"/proc/{p}/maps"):
                a, b = (int(x, 16) for x in line.split()[0].split("-"))
                if line.rstrip().endswith("(deleted)") and "memory" in line and " rw-p " in line:
                    with open(f"/proc/{p}/mem", "rb", buffering=0) as m, open(f"{to}/{p}.memory", "wb") as f:
                        m.seek(a)
                        while a < b: got = m.read(min(1 << 20, b - a)); f.write(got); a += len(got)
    # Does it wake up when the host moves its memory, and so has to map all of it anew? Then the mapping was at fault.
    for f in "drop_caches", "compact_memory": open("/proc/sys/vm/" + f, "w").write("1")
    time.sleep(5)
    asked = cf.ThreadPoolExecutor(32)  # The other pool may be full of calls that never end.
    for m in asked.submit(api.machines).result(30):
        try: said = asked.submit(m.sh, "echo on", timeout_ms=10000).result(15).stdout
        except BaseException as e: said = repr(e)[:200]
        print("after its memory was moved,", m.id, "says", repr(said), flush=True)
server = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk"], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
if "serving" not in (line := server.stderr.readline()): sys.exit(line)
api = Mitosis(state + "/api.sock"); log = open(f"{LOGS}/rounds", "a"); bad = 0; pool = cf.ThreadPoolExecutor(COPIES + 4)
def soon(what, f, *a, **k): return pool.submit(f, *a, **k).result(LIMIT)
ASK = """cd /dev/shm && sha256sum -c sum >/dev/null && echo memory
sha256sum -c /root/sum >/dev/null && echo disk
wget -q -O - http://127.0.0.1:8080/ && ps -o args | grep -c '^sh -c node.*[w]hile true'
dmesg | grep -E 'BUG|Oops|Unable to handle|Internal error|rcu.*stall|segfault|unhandled|general protection' | head -3"""
GOOD = "memory\ndisk\nweb1\n"
try:
    tell(seed=SEED, copies=COPIES, uptime=float(open("/proc/uptime").read().split()[0]), kernel=os.uname().release)
    m = api.create()
    m.write("/tmp/web.js", b"require('http').createServer((q, r) => r.end('web')).listen(8080)")
    m.sh("head -c 40000000 /dev/urandom > /dev/shm/r; cd /dev/shm; sha256sum r > sum; head -c 8000000 /dev/urandom > /root/f; sha256sum /root/f > /root/sum; sync")
    m.sh("setsid sh -c 'node /tmp/web.js & while true; do echo x >> /tmp/n; sleep 0.05; done' >/dev/null 2>&1 </dev/null &")
    m.sh("until wget -q -O - http://127.0.0.1:8080/; do sleep 0.2; done", timeout_ms=60000)
    end, n, made = time.time() + 60 * MINUTES, 0, 0
    while time.time() < end:
        n += 1; before, t = counters(), time.time(); took = {}
        def lap(what):
            global t
            took[what] = round((time.time() - t) * 1000); t = time.time()
        if dice.random() < 0.5: soon("pause", m.pause); time.sleep(dice.random() / 2); soon("resume", m.resume); lap("pause")
        copies = soon("fork", m.fork, COPIES); made += COPIES; lap("fork")
        got = list(pool.map(lambda c: c.sh(ASK, timeout_ms=int(LIMIT * 1000)), copies, timeout=LIMIT)); lap("ask")
        # What was sent must arrive, while the machine that it was forked from works too.
        data = dice.randbytes(3_000_000); soon("write", m.write, "/tmp/d", data); back = soon("read", m.read, "/tmp/d"); lap("files"); after = counters()  # Before the copies go, because the kernel only counts for machines that exist.
        wrong = [g for g in got if g.stdout != GOOD]
        if wrong or back != data: raise Exception(f"wrong answers in round {n}: {wrong} {back == data}")
        for c in copies: soon("delete", c.delete)
        lap("delete")
        tell(round=n, made=made, **took, **{k: after[k] - before[k] for k in ("exits", "mmio_exit_user", "wfi_exit_stat", "signal_exits", "busy", "idle") if k in after})
except BaseException as e:
    bad = 1; traceback.print_exc()
    try: evidence(traceback.format_exc())
    except Exception: traceback.print_exc()
finally:
    subprocess.run(["pkill", "-9", "-f", state]); time.sleep(0.3); shutil.rmtree(work, ignore_errors=True)
print("FAILED" if bad else f"all good: {n} rounds, {made} copies"); os._exit(bad)
