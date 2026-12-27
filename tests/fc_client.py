#!/usr/bin/env python3
"""Drives `mitosis firecracker` over its socket with plain HTTP, as a client of Firecracker would.
  tests/firecracker.py KERNEL
KERNEL is an uncompressed ARM64 kernel with ext4 and virtio built in, such as the vmlinux-6.1 that Firecracker publishes for its tests.
Needs out/disk from guest/disk.sh, or another one named in $DISK. If that has no socat, the guest installs it from the internet, on a copy."""
import hashlib, json, os, shutil, signal, socket, subprocess, sys, tempfile, threading, time
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if len(sys.argv) == 1: sys.argv.append("out/vmlinux-6.1.188")
if len(sys.argv) != 2: sys.exit(__doc__)
DISK = os.environ.get("DISK", "out/disk")
KERNEL, bad, started = os.path.abspath(sys.argv[1]), 0, []
if not os.path.exists(DISK): sys.exit("run guest/disk.sh first")
MITOSIS = os.path.abspath("out/mitosis")
work = tempfile.mkdtemp(dir="/tmp", prefix="fc")

def check(what, ok, seen=""):
    global bad
    print("ok   " if ok else "FAIL ", what, "" if ok else repr(seen)[-600:], flush=True); bad += not ok

def connect(path, wait=5):
    end = time.time() + wait
    while True:
        s = socket.socket(socket.AF_UNIX)
        try: s.connect(path); s.settimeout(30); return s
        except OSError:
            s.close()
            if time.time() > end: raise
            time.sleep(0.02)

def read_answer(f):
    line = f.readline()
    if not line: return None, {}, b""
    status, heads = int(line.split()[1]), {}
    while (l := f.readline()) not in (b"\r\n", b""):
        k, v = l.decode().split(":", 1); heads[k.lower()] = v.strip()
    return status, heads, f.read(int(heads.get("content-length", 0)))

class Vm:
    """One process, its serial console and one lasting connection to its API."""
    def __init__(self, name, *args, api=True):
        self.sock, self.text, self.count, self.http = f"{work}/{name}.sock", b"", 0, None
        args = (["--api-sock", self.sock] if api else []) + list(args)
        self.p = subprocess.Popen([MITOSIS, "firecracker", *args], cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(f"{work}/{name}.err", "wb"))
        started.append(self.p)
        threading.Thread(target=self.read, daemon=True).start()
    def read(self):
        while part := os.read(self.p.stdout.fileno(), 65536): self.text += part
    def ask(self, method, path, body=None, raw=None):
        if self.http is None: self.http = connect(self.sock).makefile("rwb")
        data = raw if raw is not None else b"" if body is None else json.dumps(body).encode()
        self.http.write(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nAccept: application/json\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
        self.http.flush()
        status, self.heads, got = read_answer(self.http)
        return status, json.loads(got) if got else None
    def good(self, what, *request):
        got = self.ask(*request); check(what, got == (204, None), got)
    def refuses(self, what, text, *request):
        status, got = self.ask(*request); check(what, status == 400 and list(got) == ["fault_message"] and text in got["fault_message"], (status, got))
    def wait(self, text, since=0, limit=60):
        end = time.time() + limit
        while text not in self.text[since:]:
            if time.time() > end or self.p.poll() is not None: return False
            time.sleep(0.01)
        return True
    def run(self, command, limit=60):
        """Runs a command in the guest's shell. Returns what it printed."""
        self.count += 1; since = len(self.text); mark = f"end-{os.getpid()}-{self.count}"
        self.p.stdin.write(f"{command}; echo {mark[:3]}''{mark[3:]}\n".encode()); self.p.stdin.flush()
        self.wait(mark.encode(), since, limit)
        return self.text[since:].split(mark.encode())[0].decode(errors="replace").split("\n", 1)[-1].replace("\r", "")
    def leaves(self, limit=20):
        try: return self.p.wait(limit)
        except subprocess.TimeoutExpired: return "still there"

def enter(uds, port):
    s = connect(uds); s.sendall(b"CONNECT %d\n" % port); f = s.makefile("rb"); return s, f, f.readline()

def echo(uds, port, data):
    s, f, line = enter(uds, port)
    if not line.startswith(b"OK "): return line
    threading.Thread(target=s.sendall, args=(data,), daemon=True).start()
    got = f.read(len(data)); s.close(); return got

def clone(a, b): subprocess.run(["cp", "-c", a, b] if sys.platform == "darwin" else ["cp", "--sparse=always", a, b], check=True)

ARGS = "console=ttyS0 quiet reboot=k panic=1 init=/bin/sh"
OUTSIDE = "The requested operation is not supported"
AFTER, BEFORE = OUTSIDE + " after starting the microVM.", OUTSIDE + " before starting the microVM."
def drive(name, path, root=False, **more): return "PUT", f"/drives/{name}", {"drive_id": name, "path_on_host": path, "is_root_device": root, **more}
