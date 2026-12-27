#!/usr/bin/env python3
"""Drives `mitosis firecracker` with other people's clients for Firecracker, unchanged and at pinned versions.
  tests/clients.py KERNEL [go] [firectl] [rust] [node]
KERNEL is that of tests/firecracker.py. Needs out/disk from guest/disk.sh, the internet, and Go, Rust or Node for the clients asked for.
Everything that is fetched and built goes to out/.clients, about 1 GB. docs/compatibility.md has the results."""
import json, os, select, shutil, signal, subprocess, sys, tempfile, time
os.environ["MITOSIS_ALLOW_INTERNAL_NETWORK"] = "1"
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if len(sys.argv) < 2: sys.exit(__doc__)
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
KERNEL, wanted, HERE, bad = os.path.abspath(sys.argv[1]), sys.argv[2:] or ["go", "firectl", "rust", "node"], os.path.abspath("tests/clients"), []
C, BIN = os.path.abspath("out/.clients"), os.path.abspath("tools/firecracker")
work = tempfile.mkdtemp(dir="/tmp", prefix="fc")
os.makedirs(C + "/bin", exist_ok=True)
def sh(*command, **more): subprocess.run(command, check=True, **more)
def clone(name): sh("/bin/cp", "-c", f"{work}/disk", f"{work}/{name}.ext4"); return f"{work}/{name}.ext4"

class Terminal:
    """A process, and the console of its guest."""
    def __init__(self, command, name):
        self.path = f"{work}/{name}.out"
        self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=open(self.path, "wb"), stderr=subprocess.STDOUT, cwd=work, env=ENV)
    def text(self): return open(self.path, errors="replace").read().replace("\r", "")
    def wait(self, words, limit=60):
        end = time.time() + limit
        while words not in self.text():
            if time.time() > end or self.p.poll() is not None: return words in self.text()
            time.sleep(0.02)
        return True
    def type(self, line): self.p.stdin.write(line.encode() + b"\n"); self.p.stdin.flush()
    def end(self):
        if self.p.poll() is None: self.p.kill()
        self.p.wait()

ENV = {**os.environ, "MITOSIS_ALLOW_INTERNAL_NETWORK":"1", "PATH": os.path.dirname(BIN) + ":" + os.environ["PATH"]}
SERVE = r"""#!/bin/sh
mount -t proc proc /proc; mount -t sysfs sysfs /sys; mount -t tmpfs tmpfs /tmp
socat VSOCK-LISTEN:52,fork,reuseaddr EXEC:cat &
socat VSOCK-LISTEN:53,fork,reuseaddr EXEC:/bin/sh &
echo ready; exec sh -i"""
def prepare_disk():
    """A copy of out/disk with socat, and a first program that serves the two ports."""
    sh("/bin/cp", "-c", "out/disk", f"{work}/disk")
    json.dump({"boot-source": {"kernel_image_path": KERNEL, "boot_args": "console=ttyS0 quiet reboot=k panic=1 init=/bin/sh"}, "machine-config": {"vcpu_count": 1, "mem_size_mib": 256},
        "drives": [{"drive_id": "r", "path_on_host": f"{work}/disk", "is_root_device": True, "is_read_only": False}],
        "network-interfaces": [{"iface_id": "eth0", "host_dev_name": "mitosis"}]}, open(work + "/conf.json", "w"))
    t = Terminal([BIN, "--no-api", "--config-file", work + "/conf.json"], "prepare")
    t.wait("# "); t.type("mount -t proc proc /proc; ip addr add 10.0.2.15/24 dev eth0; ip link set eth0 up; ip route add default via 10.0.2.2; echo nameserver 10.0.2.3 > /etc/resolv.conf")
    t.type("cat > /root/serve <<'X'\n" + SERVE + "\nX")
    t.type("chmod +x /root/serve; apk add -q --no-progress socat && mount -o remount,ro / && echo pre''pared; reboot -f")
    ok = t.wait("prepared"); t.p.wait(20); t.end()
    if not ok: sys.exit("the disk could not be prepared:\n" + t.text()[-2000:])

def test(name, f):
    print(f"-- {name}", flush=True)
    try: ok = f()
    except Exception as e: print("FAIL ", repr(e)); ok = False
    if not ok: bad.append(name)
def stop_all():
    """Ends whatever is left, and only processes of this test's own folder."""
    for p in subprocess.run(["pgrep", "-f", work + "/"], capture_output=True, text=True).stdout.split():
        try: os.kill(int(p), 9)
        except ProcessLookupError: pass
def run(*command):
    """Runs a client program. Each of its steps prints a line; one that takes over a minute is a failure."""
    p = subprocess.Popen(command, env=ENV, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    while select.select([p.stdout], [], [], 60)[0]:
        b = os.read(p.stdout.fileno(), 65536)
        if not b: return p.wait(10) == 0
        sys.stdout.write(b.decode(errors="replace")); sys.stdout.flush()
    print("FAIL  nothing happened for 60 seconds; stopped"); p.kill(); p.wait(); stop_all(); return False

def go():
    sh(HERE + "/setup-go.sh")
    env = {**os.environ, "GOPATH": C + "/go", "GOMODCACHE": C + "/go/mod", "GOCACHE": C + "/go/cache", "GOFLAGS": "-modcacherw", "GOTOOLCHAIN": "local"}
    sh("go", "build", f"-modfile={C}/firecracker-go-sdk.mod", "-o", C + "/bin/gosdk", HERE + "/gosdk.go", cwd=C + "/src/firecracker-go-sdk", env=env)
    return run(C + "/bin/gosdk", KERNEL, clone("go"), work)

def firectl():
    sh(HERE + "/setup-go.sh")
    good = True
    def check(what, ok, seen=""):
        nonlocal good
        print("ok   " if ok else "FAIL ", what, "" if ok else seen[-1500:], flush=True); good &= bool(ok)
    def start(name, *more): return Terminal([C + "/bin/firectl", f"--kernel={KERNEL}", f"--socket-path={work}/{name}.sock", f"--root-drive={clone(name)}", *more], name)
    with open(work + "/second", "wb") as f: f.write(b"second drive\n".ljust(1 << 20, b"\0"))
    a = start("firectl", "-t", "-c", "2", "-m", "256", "--kernel-opts=console=ttyS0 noapic reboot=k panic=1 pci=off nomodules rw init=/root/serve", f"--vsock-device={work}/ctl.vsock:3",
        f"--add-drive={work}/second:ro", f"--firecracker-log={work}/ctl.log", "--tap-device=tap0/06:00:AC:10:00:02")
    check("it boots, with a second drive, a vsock, a log and Mitosis' network; its console is on the terminal", a.wait("ready"), a.text())
    a.type("echo CPUs=$(nproc); mount | grep ' / '; head -c 12 /dev/vdb; echo; ls /sys/class/net; echo fin''ished"); a.wait("finished")
    check("the guest has both CPUs, drives and the network card", "CPUs=2" in a.text() and "ext4 (rw" in a.text() and "second drive" in a.text() and "eth0" in a.text(), a.text())
    import socket
    s = socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(work + "/ctl.vsock"); s.sendall(b"CONNECT 52\n"); f = s.makefile("rb"); line = f.readline(); s.sendall(b"hello\n")
    check("its vsock works", line.startswith(b"OK ") and f.readline() == b"hello\n", repr(line)); s.close()
    check("the log is written", "The API server received" in open(work + "/ctl.log").read())
    a.type("reboot -f"); a.p.wait(20); check("a reboot in the guest ends it", a.p.returncode == 0 and "Start machine was happy" in a.text(), a.text()); a.end()
    b = start("firectl2", "-t", "--kernel-opts=console=ttyS0 reboot=k panic=1 init=/root/serve"); b.wait("ready"); b.p.terminate()
    check("SIGTERM requests a power key without an API error", not b.wait("Unable to send CtrlAltDel", 2) and b.p.poll() is None, b.text())
    b.p.send_signal(signal.SIGQUIT); b.p.wait(20)
    check("SIGQUIT ends it and the machine", not subprocess.run(["pgrep", "-f", work + "/firectl2.sock"], capture_output=True).stdout, b.text()); b.end()
    for what, words, more in [("its defaults, which ask for SMT", "multithreading is not supported on aarch64", []),
            ("a CPU template", "CPU template", ["-t", "--cpu-template=T2"]), ("the jailer", "jailer", ["-t", "--jailer=/none/jailer", "--exec-file=" + BIN, "--id=j", "--chroot-base-dir=" + work])]:
        c = start("firectl3", *more); c.wait("\0", 5) if c.p.poll() is None else None; c.end(); check("refused: " + what, words in c.text() and c.p.returncode not in (0, -9), c.text())
        print("        ", next((l for l in c.text().split("\n") if words in l), "")[:400])
    return good

def rust():
    T = C + "/rust/src"; os.makedirs(T, exist_ok=True)
    shutil.copy(HERE + "/fcsdk.toml", T + "/Cargo.toml"); shutil.copy(HERE + "/fcsdk.rs", T)
    sh("cargo", "build", "-q", cwd=T, env={**os.environ, "CARGO_HOME": C + "/rust/home", "CARGO_TARGET_DIR": C + "/rust/target"})
    return run(C + "/rust/target/debug/fcsdk", BIN, KERNEL, clone("rust"), work)

def node():
    N = C + "/node"; os.makedirs(N, exist_ok=True)
    if not os.path.exists(N + "/node_modules/node-firecracker"):
        sh("npm", "install", "--silent", "--ignore-scripts", "--no-audit", "--no-fund", "--prefix", N, "--cache", N + "/cache", "node-firecracker@1.5.0", cwd=N)
    return run("node", HERE + "/nodefc.mjs", N + "/node_modules/node-firecracker/dist/index.es.js", BIN, KERNEL, clone("node"), work)

try:
    prepare_disk()
    for name in wanted: test(name, {"go": go, "firectl": firectl, "rust": rust, "node": node}[name])
finally:
    stop_all()
    if os.environ.get("KEEP"): print("kept", work)
    else: shutil.rmtree(work)
print("failed: " + ", ".join(bad) if bad else "all good"); sys.exit(bool(bad))
