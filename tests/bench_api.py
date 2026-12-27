#!/usr/bin/env python3
"""Times the control API: 20 runs of each, median and slowest, seen from a client."""
import os, statistics, subprocess, sys, tempfile, time, shutil
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, "clients"); sys.dont_write_bytecode = True
from mitosis import Mitosis
work = tempfile.mkdtemp(dir="out"); state = work + "/s"
server = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk"], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
def bench(what, act, clean=None, runs=20):
    took = []
    for i in range(runs + 1):
        t = time.perf_counter(); got = act(); took.append((time.perf_counter() - t) * 1000)
        if clean: clean(got)
    took = took[1:]  # The first one fills the file cache.
    print(f"{what:58} {statistics.median(took):7.1f} ms   slowest {max(took):7.1f}", flush=True)
def end(ms):
    for m in ms: m.delete()
try:
    server.stderr.readline(); api = Mitosis(state + "/api.sock"); m = api.create(); m.run("node", "-v")
    bench("create a machine", lambda: api.many(1), end)
    bench("create a machine and run a program in it", lambda: (lambda x: (x.run("true"), [x])[1])(api.create()), end)
    bench("create 10 machines", lambda: api.many(10), end)
    bench("create 100 machines", lambda: api.many(100), end)
    bench("run a program", lambda: m.run("true"))
    bench("snapshot a running machine", lambda: m.snapshot()["id"], api.delete_snapshot)
    bench("fork a running machine", lambda: m.fork(1), end)
    bench("fork a running machine into 100", lambda: m.fork(100), end)
    bench("pause and resume", lambda: (m.pause(), m.resume()))
finally:
    subprocess.run(["pkill", "-9", "-f", state]); time.sleep(0.3); shutil.rmtree(work, ignore_errors=True)
