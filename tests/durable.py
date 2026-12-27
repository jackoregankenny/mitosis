#!/usr/bin/env python3
"""Snapshots that wait for the drive (`durable`). Linux smoke test and macOS fault tests with Xcode’s clang. Needs out/disk from guest/disk.sh.
First a drive that does not take one file or another: a small library stands between Mitosis and the system call that waits,
and lets it fail. Then a real one: a sparse disk image inside a small one, which is filled up."""
import fnmatch, os, shutil, signal, subprocess, sys, tempfile, time, traceback
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, "clients"); sys.dont_write_bytecode = True
from mitosis import Mitosis, Error
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
LIBRARY = r"""
#include <errno.h>
#include <fcntl.h>
#include <fnmatch.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/param.h>
#include <unistd.h>
static int stand_in(int fd, int what, ...) {
    va_list list; va_start(list, what); void *more = va_arg(list, void *); va_end(list);
    if (what != F_FULLFSYNC) return fcntl(fd, what, more);
    char path[MAXPATHLEN + 1] = "", pattern[1024] = ""; fcntl(fd, F_GETPATH, path);
    int f = open(getenv("DURABLE_FAIL"), O_RDONLY); if (f >= 0) { read(f, pattern, sizeof pattern - 1); close(f); }
    f = open(getenv("DURABLE_LOG"), O_WRONLY | O_APPEND | O_CREAT, 0600); strcat(path, "\n"); write(f, path, strlen(path)); close(f); path[strlen(path) - 1] = 0;
    if (pattern[0] && fnmatch(pattern, path, 0) == 0) { errno = ENOSPC; return -1; }
    return fcntl(fd, what, more);
}
__attribute__((used, section("__DATA,__interpose"))) static struct { void *to, *from; } swap = { stand_in, fcntl };
"""
bad = 0
def check(what, ok, got=""):
    global bad
    print("ok   " if ok else "FAIL ", what, "" if ok else got, flush=True); bad |= not ok
def serve(state, *more, **options):
    p = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", *more], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, **options)
    servers.append((p, state)); line = p.stderr.readline()
    if "serving" not in line: sys.exit(line)
    return Mitosis(state + "/api.sock")
def freeze(*a, **options): return subprocess.run(["./out/mitosis", "freeze", "out/vmlinuz", "out/initrd.gz", *a], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120, **options)
def attempt(m, name, **options):
    try: return m.snapshot(name, **options)
    except Error as e: return e
def failed(got, text=""): return isinstance(got, Error) and got.status == 500 and text in str(got)
def names(api): return sorted(s["id"] for s in api.snapshots())
def image(path, size, at):
    def hdiutil(*a): return subprocess.run(["hdiutil", *a], check=True, capture_output=True, text=True, timeout=60).stdout
    os.mkdir(at); hdiutil("create", "-size", size, "-type", "SPARSE", "-fs", "APFS", "-volname", "mitosis-test", path)
    mounted.append((at, hdiutil("attach", "-nobrowse", "-owners", "on", "-mountpoint", at, path + ".sparseimage").split()[0]))
def late(*_): raise TimeoutError("the test took too long")
signal.signal(signal.SIGALRM, late); signal.alarm(400)
work = tempfile.mkdtemp(dir="out"); outer, inner, mounted, servers = work + "/a", work + "/b", [], []
try:
    if sys.platform == "linux":
        state = work + "/s"
        api = serve(state, "--disk", "out/disk")
        m = api.create()
        m.sh("echo one > /root/v; echo one > /dev/shm/v; sync")
        m.snapshot("sure", durable=True)
        for c in [api.create("sure"), *m.fork(1, durable=True)]:
            check("durable memory and disk", c.sh("cat /root/v /dev/shm/v").stdout == "one\none\n")
            c.delete()
        m.delete()
        check("no unfinished snapshot remains", not os.listdir(state + "/making"))
        sys.exit(bad)
    with open(work + "/x.c", "w") as f: f.write(LIBRARY)
    subprocess.run(["clang", "-Wno-everything", "-dynamiclib", "-o", work + "/x.dylib", work + "/x.c"], check=True)
    here = os.path.realpath(work); env = {**os.environ, "DYLD_INSERT_LIBRARIES": here + "/x.dylib", "DURABLE_FAIL": here + "/fail", "DURABLE_LOG": here + "/log"}
    def fail(pattern):
        with open(here + "/fail", "w") as f: f.write(pattern)
        open(here + "/log", "w").close()
    def asked(): return open(here + "/log").read().split("\n")[:-1]
    fail(""); state = work + "/s"; api = serve(state, "--disk", "out/disk", env=env); m = api.create()
    m.sh("echo one > /root/v; echo one > /dev/shm/v; sync")
    fail("*"); quick = attempt(m, "quick"); check("a quick snapshot does not ask the drive", not failed(quick) and asked() == [], (quick, asked()))
    try: m.fork(1, durable=True)
    except Error as e: check("a durable fork fails when the drive refuses it", e.status == 500 and not os.listdir(state + "/making"), e)
    else: check("a durable fork must wait for the drive", False)
    fail(""); sure = attempt(m, "sure", durable=True); check("a durable one is made", not failed(sure), sure)
    PLACES = {f"*/machines/{m.id}/disk": "the machine's disk", "*/snapshots/base/memory": "the memory it came from", "*/making/*/disk": "the copy of the disk", "*/making/*/memory": "the memory",
        "*/making/*/state": "the state", "*/making/*/setup.json": "its settings", "*/making/*/meta.json": "its description", "*/making/????????????": "its folder", "*/s/snapshots": "the folder of all snapshots", "*/s": "the state folder"}
    got = asked(); check("and the drive was asked about each part of it", all(any(fnmatch.fnmatch(p, x) for p in got) for x in PLACES), got)
    if not failed(quick): print("      %d ms without waiting, %d ms with" % (quick["took_us"] // 1000, sure["took_us"] // 1000))
    c = api.create("sure"); check("it holds memory and disk", c.sh("cat /root/v /dev/shm/v").stdout == "one\none\n"); c.delete()
    before = names(api)
    for pattern, what in PLACES.items():
        fail(pattern); got = attempt(m, "lost", durable=True)
        check(f"a drive that does not take {what} fails it, and nothing is left", failed(got, "the drive did not take") and names(api) == before and os.listdir(state + "/making") == [], (got, names(api)))
    fail("*/making/*/memory"); check("so with full and with verify", failed(attempt(m, "lost", durable=True, full=True)) and failed(attempt(m, "lost", durable=True, verify=True)) and names(api) == before)
    fail(""); check("the machine carries on, and the name is free", m.run("echo", "on").stdout == "on\n" and not failed(attempt(m, "lost", durable=True)))
    # The command line.
    subprocess.run(["cp", "-c", "out/disk", work + "/disk"], check=True); f = here + "/f"
    for i, (pattern, what) in enumerate({"*/f?/memory": "the memory", "*/f?/disk": "the disk", "*/f?/state": "the state", "*/f?": "the folder", here: "the folder's name"}.items()):
        fail(pattern); r = freeze(f + str(i), "--disk", work + "/disk", "--durable", env=env)
        check(f"freeze --durable fails if the drive does not take {what}", r.returncode == 1 and r.stderr.startswith("mitosis: ") and not os.path.exists(f"{f}{i}/state"), (r.returncode, r.stderr))
    fail(""); r = freeze(f, "--disk", work + "/disk", "--durable", env=env); check("and works if it takes all", r.returncode == 0, r.stderr)
    r = subprocess.run(["./out/mitosis", "fork", f, "2", "echo on"], capture_output=True, text=True); check("copies run from that", "2 of 2 answered" in r.stderr, r.stderr)
    r = subprocess.run(["./out/mitosis", "fork", f, "--durable"], capture_output=True, text=True, stdin=subprocess.DEVNULL); check("other commands refuse the option", r.returncode == 1 and "--durable is for freeze" in r.stderr, r.stderr)

    # The inner drive is told that it has 8 GB. Below it there are 900 MB. macOS notices, so this may fail before the wait.
    image(work + "/small", "900m", outer); image(outer + "/large", "8g", inner); api = serve(inner + "/s"); m = api.create()
    check("a durable snapshot on a disk image", not failed(attempt(m, "sure", durable=True)))
    m.sh("head -c 120000000 /dev/urandom > /dev/shm/r"); piece = 1 << 24
    with open(outer + "/filler", "wb", buffering=0) as f:
        while piece >= 4096:
            try: f.write(os.urandom(piece)); os.fsync(f.fileno())
            except OSError: piece //= 2
    got = attempt(m, "lost", durable=True); check(f"none on a drive that is full underneath: {got}", failed(got) and names(api) == ["base", "sure"], (got, names(api)))
    check("no unfinished snapshot remains", not os.listdir(inner + "/s/making"), os.listdir(inner + "/s/making"))
    check("the machine carries on", m.run("echo", "on").stdout == "on\n")
except Exception:
    bad = 1; traceback.print_exc()
finally:
    signal.alarm(0)
    for p, state in servers: subprocess.run(["pkill", "-9", "-f", f"serve {state} "]); p.kill(); p.wait()
    time.sleep(0.3)
    for at, device in reversed(mounted):
        if subprocess.run(["hdiutil", "detach", "-force", device], capture_output=True).returncode: bad = 1; print("FAIL  cannot detach", at, device)
    if not any(os.path.ismount(at) for at, _ in mounted): shutil.rmtree(work, ignore_errors=True)
sys.exit(bad)
