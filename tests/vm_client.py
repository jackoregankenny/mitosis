import json, os, socket, subprocess, threading, time

def connect(path, wait=5):
    end = time.time() + wait
    while True:
        s = socket.socket(socket.AF_UNIX)
        try: s.connect(path); s.settimeout(180 if os.getenv("BIG_TEST") else 30); return s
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
        work, started, MITOSIS = self.work, self.started, self.binary
        self.sock, self.text, self.count, self.http = f"{work}/{name}.sock", b"", 0, None
        args = (["--api-sock", self.sock] if api else []) + list(args)
        self.p = subprocess.Popen([MITOSIS, *([] if MITOSIS.endswith("firecracker") or MITOSIS==os.getenv("FC") else ["firecracker"]), *args], cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(f"{work}/{name}.err", "wb"))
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
        got = self.ask(*request); self.check(what, got == (204, None), got)
    def refuses(self, what, text, *request):
        status, got = self.ask(*request); self.check(what, status == 400 and list(got) == ["fault_message"] and text in got["fault_message"], (status, got))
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
