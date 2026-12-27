#!/usr/bin/env python3
"""Records machines that grow and shrink inside one memory budget, for drawing. Needs out/disk from guest/disk.sh.
    python3 tests/pool_record.py turns       out/pool-run.jsonl: six machines share 1 GB. Four have read files, and keep them
                                             in memory as Linux does. Two take turns at needing 500 MB.
    python3 tests/pool_record.py handover    out/pool-run2.jsonl: five share 2 GB. Each has read a file. One after the other
                                             needs 900 MB more, and frees it just as the next one asks.
A second argument names another file. Each line is {"t_ms": ..., "pool": what GET /v1/pool said}, as they came. Nothing is left out or changed."""
import ctypes, json, os, shutil, socket, subprocess, sys, tempfile, threading, time
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(ROOT); sys.path.insert(0, "clients"); sys.dont_write_bytecode = True
from mitosis import Mitosis
MB, HAND = 1 << 20, sys.argv[1:2] == ["handover"]
if sys.argv[1:2] not in (["turns"], ["handover"]): sys.exit(__doc__)
OUT, COUNT, RATE, LIMIT = ("out/pool-run2.jsonl", 5, 20, 2048) if HAND else ("out/pool-run.jsonl", 6, 10, 1024)
if sys.argv[2:]: OUT = sys.argv[2]
libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
def footprint(pid):
    b = (ctypes.c_uint64 * 16)(); return b[9] if libproc.proc_pid_rusage(pid, 0, b) == 0 else 0
def pid(m):
    s = socket.socket(socket.AF_UNIX); s.connect(f"{work}/s/machines/{m.id}/agent"); p = s.getsockopt(0, 2); s.close(); return p
work = tempfile.mkdtemp(dir="out"); lines, on, peak = [], True, 0
server = subprocess.Popen(["./out/mitosis", "serve", work + "/s", "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk", "--memory", f"{LIMIT}M"], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
machines = []
try:
    said = server.stderr.readline()
    if "serving" not in said: sys.exit(said)
    api = Mitosis(work + "/s/api.sock"); machines = [api.create(memory_mb=LIMIT) for _ in range(COUNT)]; pids = [pid(m) for m in machines]
    hungry, others = (machines[:3], machines) if HAND else (machines[:2], machines[2:])
    for m in hungry: m.sh("mount -o remount,size=90% /dev/shm")
    for i, m in enumerate(others): m.sh(f"head -c {120 if HAND else 110 + 20 * i}000000 /dev/urandom > /root/data; sync; echo 3 > /proc/sys/vm/drop_caches")
    time.sleep(2.5); end = time.time() + 10
    while time.time() < end and any(x["wanted_balloon_bytes"] for x in api.call("GET", "pool")["machines"]): time.sleep(0.2)
    if HAND:
        for m in others: m.sh("cat /root/data > /dev/null")
    begin = time.time()
    def record():
        n = 0
        while on:
            t = time.time(); lines.append({"t_ms": round((t - begin) * 1000), "pool": api.call("GET", "pool")})
            n += 1; time.sleep(max(0, begin + n / RATE - time.time()))
    def weigh():
        global peak
        while on: peak = max(peak, sum(map(footprint, pids))); time.sleep(0.005)
    threads = [threading.Thread(target=record), threading.Thread(target=weigh)]
    for t in threads: t.start()
    if HAND:
        for m in [*hungry, hungry[0]]: m.sh("for i in 1 2 3 4 5 6 7 8 9; do head -c 100000000 /dev/zero > /dev/shm/$i; done; sleep 0.3; rm /dev/shm/*")
        time.sleep(0.6)
    else:
        time.sleep(0.4)
        for m in others: m.sh("cat /root/data > /dev/null")
        time.sleep(0.4)
        for m in hungry:
            m.sh("for i in 1 2 3 4 5; do head -c 100000000 /dev/zero | tr '\\0' x > /dev/shm/$i; done"); time.sleep(0.3); m.sh("rm /dev/shm/*"); time.sleep(0.6)
        others[0].sh("cat /root/data > /dev/null"); time.sleep(1)
    on = False
    for t in threads: t.join()
    with open(OUT, "w") as f:
        for x in lines: f.write(json.dumps(x) + "\n")
    ids = [m.id for m in machines]
    for x in lines[::4]:
        have = {m["id"]: m["memory_bytes"] // MB for m in x["pool"]["machines"]}
        print(f"{x['t_ms']:6} ms ", *(f"{have.get(i, 0):4}" for i in ids), f"  together {x['pool']['used_bytes'] // MB:4} MB  {x['pool']['state']}")
    most = max(x["pool"]["used_bytes"] for x in lines)
    print(f"{len(lines)} samples in {OUT}. Limit {LIMIT} MB, at most {most // MB} MB in the samples, {peak // MB} MB by macOS's own count every 5 ms")
    if max(most, peak) > LIMIT * MB: sys.exit("over the limit")
finally:
    on = False
    for m in machines:
        try: m.delete()
        except Exception: pass
    server.kill(); server.wait(); time.sleep(0.5); shutil.rmtree(work, ignore_errors=True)
