#!/usr/bin/env python3
"""Freezes a machine that has a disk, a network and a running server, forks it 50 times, and uses all the copies.
Needs out/disk from guest/disk.sh. Uses host ports 21000 to 21050, and no internet."""
import concurrent.futures as cf, hashlib, http.client, os, shutil, signal, subprocess, sys, tempfile, time
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
N, BASE, bad = int(os.environ.get("COPIES", "50")), 21000, 0
def check(what, ok):
    global bad
    print("ok   " if ok else "FAIL ", what); bad |= not ok
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(1 << 22): h.update(part)
    return h.hexdigest()
def ask(n, method="GET", body=None, query="?name"):
    c = http.client.HTTPConnection("127.0.0.1", BASE + n, timeout=60)
    c.request(method, "/cgi-bin/x" + query, body); return c.getresponse().read()
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
work = tempfile.mkdtemp(dir="out"); snap = work + "/snap"; run = None
try:
    subprocess.run(["cp", "-c" if sys.platform == "darwin" else "--reflink=auto", "out/disk", work + "/disk"], check=True)
    # GET gives the machine's name, or with ?big a file and its checksum. POST gives the checksum of what was sent.
    script = r'#!/bin/sh\necho Content-Type: x/y\necho\n[ $REQUEST_METHOD = POST ] && exec sha256sum\n[ $QUERY_STRING = big ] && exec cat /sum /big\ncat /who'
    subprocess.run(["./out/mitosis", "freeze", "out/vmlinuz", "out/initrd.gz", snap, "--disk", work + "/disk", "--net",
        "--setup", "apk info -e busybox-extras || apk add -q --no-progress busybox-extras",
        "--setup", f"mkdir -p /w/cgi-bin; printf '{script}' > /w/cgi-bin/x; chmod +x /w/cgi-bin/x; echo first > /who; head -c 20000000 /dev/urandom > /big; sha256sum < /big > /sum",
        "--setup", "busybox-extras httpd -p 80 -h /w; sleep 0.2; wget -qO- http://127.0.0.1/cgi-bin/x"], check=True, stdin=subprocess.DEVNULL, capture_output=True)
    before = digest(snap + "/disk"), digest(snap + "/memory")
    run = subprocess.Popen(["./out/mitosis", "fork", snap, str(N), "echo copy-{} > /who; sync; cat /who", "--port", f"{BASE}:80", "--keep"],
        stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    for line in run.stderr:
        if " answered" in line: check(line.strip(), line.startswith(f"{N} of {N}"))
        if "Ctrl-C" in line: break
    with cf.ThreadPoolExecutor(25) as ex:
        check("each port reaches its own copy", list(ex.map(ask, range(1, N + 1))) == [f"copy-{n}\n".encode() for n in range(1, N + 1)])
        def send(n):
            body = os.urandom(3_000_000 + n * 7919); return ask(n, "POST", body).split()[0].decode() == hashlib.sha256(body).hexdigest()
        check("3 MB sent to each copy arrives intact", all(ex.map(send, range(1, N + 1))))
        def fetch(n):
            told, big = ask(n, query="?big").split(b"\n", 1); return len(big) == 20_000_000 and told.split()[0].decode() == hashlib.sha256(big).hexdigest()
        check("20 MB from each copy arrives intact", all(ex.map(fetch, range(1, N + 1))))
        target = min(7, N)
        check("one copy takes 500 connections", all(r == f"copy-{target}\n".encode() for r in ex.map(lambda _: ask(target), range(500))))
    check("the snapshot is unchanged", before == (digest(snap + "/disk"), digest(snap + "/memory")))
    run.kill(); run.wait(); time.sleep(1)
    check("nothing outlives the command, even if it is killed", subprocess.run(["pgrep", "-f", snap], capture_output=True).returncode == 1)
    check("no disks are left behind", sorted(os.listdir(snap)) == ["disk", "memory", "state"])
finally:
    if run and run.poll() is None: run.send_signal(signal.SIGKILL)
    shutil.rmtree(work)
sys.exit(bad)
