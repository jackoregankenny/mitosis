import __main__ as g

areas = {"reliability": "boots cycles load"}
extra = []


def nic(i):
    g.api(
        "network-interfaces/eth%d" % i,
        dict(
            iface_id="eth%d" % i,
            host_dev_name=g.tap if not i else g.tap + str(i),
            guest_mac="02:4d:49:54:4f:%02x" % (21 + i),
        ),
    )


import os, signal, json, socket, time, subprocess as sp, re, sys
from pathlib import Path as P

areas = {
    "launch": "launch-api launch-offline args initrd config-all config-invalid config-missing",
    "storage": "root second readonly flush replace rate",
    "network": "mac net ping route two-nics three-nics",
    "metadata": "V1 token-required token-valid token-expired scoped update",
    "snapshot": "pause resume snapshot memory clock disk-state paused resumed override-net override-drive resnapshot diff chain uffd",
    "cpu": "cpu1 cpu2 cpu4 template cpu-config",
    "devices": "inflate stats deflate reporting hinting entropy hugepages",
    "vsock": "outbound inbound outbound-restored inbound-restored",
    "console": "input serial-limit metrics flush-metrics metrics-fifo log log-fifo",
    "api": "warning-put warning-patch warning-mmds warning-load burst concurrent",
    "jailer": "jailer cg-limit rlimit netns daemon",
    "errors": "early-start early-pause limit zero missing duplicate repeat-start damaged",
    "lifecycle": "kill term interrupt parent leftover stale restart",
    "clients": "sdk firectl",
    "reliability": "boots cycles load",
}
extra = set(" ".join(areas.values()).split()) - set(
    "launch-api launch-offline rate mac net V1 snapshot diff cpu1 cpu2 cpu4 jailer damaged kill sdk firectl boots cycles load".split()
)


def api(*args, **kw):
    return g.api(*args, **kw)


def guest(*args):
    return g.guest(*args)


def note(x):
    g.trace.append(x)


def start():
    api("actions", g.start)
    g.read(b"READY_GATE")
    note("ready")


def wire(i):
    guest(f"ip addr add 192.0.2.{4*i+2}/30 dev eth{i}; ip link set eth{i} up")


def ping(i):
    guest(f"ping -I eth{i} -c1 -W2 192.0.2.{4*i+1} >/dev/null")


def sock(path):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(4)
    s.bind(path)
    s.listen()
    return s


def vs(c):
    if c.startswith("inbound"):
        g.p.stdin.write(b"vs listen\n")
        g.p.stdin.flush()
        g.read(b"LISTEN")
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(4)
            s.connect("vsock")
            s.sendall(b"CONNECT 5500\n")
            f = s.makefile("rb")
            note(f.readline().startswith(b"OK "))
            note(f.readline().decode())
            s.sendall(b"host\n")
        note(g.read(rb"(host)\r?\nEND_GATE:0")[0].decode())
    else:
        with sock("vsock_5501") as listener:
            g.p.stdin.write(b"vs send\n")
            g.p.stdin.flush()
            with listener.accept()[0] as s:
                s.settimeout(4)
                note(s.makefile("rb").readline().decode())
                s.sendall(b"host\n")
            note(g.read(rb"(host)\r?\nEND_GATE:0")[0].decode())


def restore(c):
    guest("x=memory; echo disk >/proof; date +%s >/stamp; sync")
    g.save("Full")
    if c == "chain":
        for i in range(3):
            g.resume()
            guest(f"x=delta{i}")
            g.save("d" + str(i), "Diff")
        g.stop()
        for i in range(3):
            g.overlay("d" + str(i) + ".mem")
    g.fresh()
    opts = dict(
        snapshot_path="d2" if c == "chain" else "Full",
        resume_vm=c != "paused",
        mem_backend=dict(backend_type="File", backend_path="Full.mem"),
    )
    if c == "override-drive":
        opts["drive_overrides"] = [dict(drive_id="data", path_on_host="swap")]
    if c == "override-net":
        opts["network_overrides"] = [dict(iface_id="eth0", host_dev_name=g.tap + "1")]
    if c == "warning-load":
        del opts["mem_backend"]
        opts["mem_file_path"] = "Full.mem"
    if c == "uffd":
        with sock("pager") as server:
            opts.update(
                resume_vm=False,
                mem_backend=dict(backend_type="Uffd", backend_path="pager"),
            )
            with sp.Popen(
                [sys.executable, g.kit / "pager.py", str(server.fileno())],
                pass_fds=(server.fileno(),),
            ) as child:
                try:
                    api("snapshot/load", opts)
                    g.resume()
                    guest('echo "$x"')
                    note(child.wait(6))
                finally:
                    if child.poll() is None:
                        child.kill()
        return
    api("snapshot/load", opts)
    if c in ("paused", "resumed"):
        api("", None, "GET", 200)
    if c == "paused":
        g.resume()
    if c == "resnapshot":
        guest("x=twice")
        g.save("again")
        g.fresh()
        api(
            "snapshot/load",
            dict(
                opts,
                snapshot_path="again",
                mem_backend=dict(backend_type="File", backend_path="again.mem"),
            ),
        )
    if c == "override-drive":
        guest("head -1 /dev/vdb")
    elif c == "override-net":
        guest(
            "ip addr add 192.0.2.6/30 dev eth0; ip link set eth0 up; ping -c1 -W2 192.0.2.5 >/dev/null"
        )
    elif c == "clock":
        guest('d=$(($(date +%s)-$(cat /stamp))); test "$d" -ge 0 && test "$d" -lt 60')
    elif c == "disk-state":
        guest("cat /proof")
    else:
        guest('echo "$x"')


def config(c):
    cfg = {
        "boot-source": g.boot,
        "machine-config": g.machine(1),
        "drives": [g.drive("root")],
    }
    if c == "config-all":
        P("log").touch()
        P("metrics").touch()
        cfg.update(
            {
                "logger": dict(log_path="log", level="Info"),
                "metrics": dict(metrics_path="metrics"),
                "balloon": dict(amount_mib=0, deflate_on_oom=False),
                "vsock": dict(guest_cid=3, uds_path="vsock"),
                "entropy": {},
                "network-interfaces": [dict(iface_id="eth0", host_dev_name=g.tap)],
                "mmds-config": dict(version="V2", network_interfaces=["eth0"]),
                "cpu-config": {},
            }
        )
    if c == "config-missing":
        del cfg["boot-source"]
    P("cfg").write_text("{" if c == "config-invalid" else json.dumps(cfg))
    g.launch(g.binary, "--api-sock", "api", "--config-file", "cfg")
    if c == "config-all":
        g.read(b"READY_GATE")
        api("vm/config", None, "GET", 200)
    else:
        output = g.p.communicate(timeout=5)[0]
        note([g.p.returncode, b"error" in output.lower()])


def observe(c):
    metrics = "metrics" in c or c == "serial-limit"
    path = "metrics" if metrics else "log"
    fd = None
    if c.endswith("fifo"):
        os.mkfifo(path)
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    else:
        P(path).touch()
    try:
        if metrics:
            api("metrics", dict(metrics_path=path))
        else:
            api(
                "logger",
                dict(
                    log_path=path, level="Info", show_level=True, show_log_origin=True
                ),
            )
        if c == "serial-limit":
            P("serial").touch()
            api(
                "serial",
                dict(
                    serial_out_path="serial",
                    rate_limiter=dict(size=1024, one_time_burst=4096, refill_time=1000),
                ),
            )
            api("actions", g.start)
            for _ in range(120):
                if b"READY_GATE" in P("serial").read_bytes():
                    break
                time.sleep(0.05)
            else:
                raise ValueError("serial startup missing")
            time.sleep(2)
            note(4096 <= P("serial").stat().st_size < 12000)
        else:
            start()
        if metrics:
            api("actions", dict(action_type="FlushMetrics"))
            if c == "flush-metrics":
                api("actions", dict(action_type="FlushMetrics"))
        time.sleep(0.15)
        data = (os.read(fd, 1048576) if fd != None else P(path).read_bytes()).decode()
        if metrics:
            lines = data.splitlines()
            obj = json.loads(lines[-1])
            if c == "serial-limit":
                note(obj["uart"]["rate_limiter_dropped_bytes"] > 0)
            elif c == "flush-metrics":
                note(len(lines) >= 2)
            else:
                note(
                    {
                        k: sorted(v) if isinstance(v, dict) else type(v).__name__
                        for k, v in obj.items()
                    }
                )
        else:
            note([bool(data), "INFO" in data, ".rs:" in data])
    finally:
        if fd != None:
            os.close(fd)


def run(c):
    if c.startswith("config-"):
        return config(c)
    if c in ("cg-limit", "rlimit", "netns", "daemon"):
        return g.jail()
    if c == "parent":
        g.launch(
            sys.executable,
            "-c",
            "import subprocess,sys,time; p=subprocess.Popen(sys.argv[1:]);print(p.pid,flush=True);time.sleep(30)",
            g.binary,
            "--api-sock",
            "api",
        )
        pid = int(g.read(rb"(\d+)\n")[0])
        api("machine-config", g.machine(1))
        api("boot-source", g.boot)
        api("drives/root", g.drive("root"))
        start()
        g.p.kill()
        g.p.wait(3)
        time.sleep(0.1)
        note(P("/proc/%d" % pid).exists())
        if P("api").is_socket():
            api("machine-config", None, "GET", 200)
            guest("echo survivor")
        return
    g.fresh()
    err = {
        "early-start": ("actions", g.start, "PUT"),
        "early-pause": ("vm", dict(state="Paused"), "PATCH"),
        "limit": ("machine-config", g.machine(33), "PUT"),
        "zero": ("machine-config", g.machine(0), "PUT"),
        "missing": ("boot-source", dict(kernel_image_path="absent"), "PUT"),
        "duplicate": ("drives/data", g.drive("data"), "PUT"),
    }
    if c in err:
        for _ in range(2 if c == "duplicate" else 1):
            api(*err[c], ok=None)
        return
    if c == "initrd":
        api("boot-source", dict(g.boot, initrd_path="../ram"))
        api("actions", g.start)
        g.read(b"INITRD_GATE")
        note(g.p.wait(5))
        return
    if c in ("warning-put", "warning-patch", "template"):
        api(
            "machine-config",
            dict(g.machine(1), cpu_template="V1N1" if g.arch == "aarch64" else "T2"),
            "PATCH" if c == "warning-patch" else "PUT",
            None,
        )
        api("machine-config", None, "GET", 200)
        if c == "template":
            api("boot-source", g.boot)
            api("drives/root", g.drive("root"))
            api("actions", g.start, ok=None)
            if g.trace[-1][2] == 204:
                g.read(b"READY_GATE")
                guest("grep -m1 -E 'Features|flags' /proc/cpuinfo")
        return
    if c in ("burst", "concurrent"):
        if c == "burst":
            for i in range(12):
                api("machine-config", g.machine(1 + i % 2))
                api("machine-config", None, "GET", 200)
        else:
            import concurrent.futures

            api("machine-config", g.machine(1))
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                list(
                    pool.map(
                        lambda i: api("machine-config", None, "GET", 200), range(32)
                    )
                )
        return
    m = g.machine(1)
    if c == "hugepages":
        if (
            int(
                re.search(r"HugePages_Free:\s+(\d+)", P("/proc/meminfo").read_text())[1]
            )
            < 128
        ):
            raise g.Skip("fewer than 128 free 2 MiB huge pages")
        m["huge_pages"] = "2M"
    api("machine-config", m)
    if c == "cpu-config":
        api("cpu-config", {})
    api(
        "boot-source",
        dict(
            g.boot,
            boot_args=g.boot["boot_args"]
            + (
                " gate.marker=42"
                if c == "args"
                else " serialflood" if c == "serial-limit" else ""
            ),
        ),
    )
    api("drives/root", g.drive("root"))
    if c in ("second", "readonly", "flush", "replace", "override-drive"):
        api("drives/data", g.drive("data", c == "readonly"))
    if c in (
        "ping",
        "route",
        "two-nics",
        "three-nics",
        "override-net",
        "scoped",
        "update",
        "token-required",
        "token-valid",
        "token-expired",
        "warning-mmds",
    ):
        nic(0)
        if c in ("two-nics", "three-nics", "scoped"):
            nic(1)
        if c == "three-nics":
            nic(2)
    if c in (
        "token-required",
        "token-valid",
        "token-expired",
        "scoped",
        "update",
        "warning-mmds",
    ):
        api(
            "mmds/config",
            dict(
                version="V2" if c.startswith("token") else "V1",
                network_interfaces=["eth0"],
            ),
        )
        if c == "warning-mmds":
            return
        api("mmds", {"key": "gate"})
    if c in ("inflate", "stats", "deflate", "reporting", "hinting"):
        cfg = dict(amount_mib=0, deflate_on_oom=False, stats_polling_interval_s=1)
        if c in ("hinting", "reporting"):
            cfg["free_page_" + c] = True
        api("balloon", cfg)
    if c == "entropy":
        api("entropy", {})
    if c in areas["vsock"].split():
        api("vsock", dict(guest_cid=3, uds_path="vsock"))
    if c in areas["console"].split() and c != "input":
        return observe(c)
    start()
    if c in (
        "args",
        "input",
        "root",
        "second",
        "readonly",
        "flush",
        "entropy",
        "cpu-config",
        "hugepages",
    ):
        guest(
            {
                "args": "cat /proc/cmdline",
                "input": "echo serial-42",
                "root": "echo root >/proof; sync; cat /proof",
                "second": "head -1 /dev/vdb",
                "readonly": "echo forbidden >/dev/vdb",
                "flush": "echo flush >/dev/vdb; sync",
                "entropy": "cat /sys/class/misc/hw_random/rng_current; head -c 32 /dev/hwrng | wc -c",
                "cpu-config": "cat /sys/devices/system/cpu/online",
                "hugepages": "echo booted",
            }[c]
        )
        if c in ("readonly", "flush"):
            note(P("data").open("rb").readline().decode())
    elif c == "replace":
        api("drives/data", dict(drive_id="data", path_on_host="swap"), "PATCH")
        guest("head -1 /dev/vdb")
    elif c in ("ping", "route", "two-nics", "three-nics"):
        for i in range({"two-nics": 2, "three-nics": 3}.get(c, 1)):
            wire(i)
        if c == "route":
            guest("ip route get 198.51.100.1")
        else:
            for i in range({"two-nics": 2, "three-nics": 3}.get(c, 1)):
                ping(i)
    elif c.startswith("token") or c in ("scoped", "update"):
        wire(0)
        guest("ip route add 169.254.169.254/32 dev eth0")
        get = "curl -s -m2 -w '%{http_code}' http://169.254.169.254/key"
        if c in ("token-valid", "token-expired"):
            guest(
                "t=$(curl -s -m2 -X PUT -H 'X-metadata-token-ttl-seconds: 2' http://169.254.169.254/latest/api/token); test -n \"$t\""
            )
            get += ' -H "X-metadata-token: $t"'
            if c == "token-expired":
                time.sleep(3)
        guest(get)
        if c == "scoped":
            wire(1)
            guest("ip route replace 169.254.169.254/32 dev eth1")
            guest(get)
        if c == "update":
            guest(
                "(while :; do "
                + get
                + " >>/reads; echo >>/reads; sleep 0.1; done) & reader=$!"
            )
            guest("while ! grep -q gate200 /reads; do sleep 0.1; done")
            api("mmds", dict(key="updated"), "PATCH")
            guest(
                "while ! grep -q updated200 /reads; do sleep 0.1; done; kill $reader; uniq /reads"
            )
    elif c in ("pause", "resume"):
        g.pause()
        if c == "resume":
            g.resume()
            guest("echo resumed")
        api("", None, "GET", 200)
    elif c in areas["snapshot"].split() or c == "warning-load":
        restore(c)
    elif c in areas["vsock"].split():
        if c.endswith("restored"):
            g.save("Full")
            g.fresh()
            P("vsock").unlink(missing_ok=True)
            g.load("Full", 204)
        vs(c)
    elif c in ("inflate", "deflate", "stats"):
        for n in ([32, 0] if c == "deflate" else [32] if c == "inflate" else [0]):
            api("balloon", dict(amount_mib=n), "PATCH")
            time.sleep(2)
            api("balloon/statistics", None, "GET", 200)
    elif c in ("hinting", "reporting"):
        guest(
            "mount -t tmpfs -o size=80m tmpfs /tmp && dd if=/dev/zero of=/tmp/pages bs=1M count=60 2>/dev/null"
        )

        def rss():
            return int(P(f"/proc/{g.p.pid}/statm").read_text().split()[1])

        peak = rss()
        guest("rm /tmp/pages; sync")
        if c == "hinting":
            api("balloon/hinting/start", None, "PATCH")
        for _ in range(60):
            if (peak - rss()) * os.sysconf("SC_PAGE_SIZE") > 8 * 1024 * 1024:
                break
            time.sleep(0.1)
        note((peak - rss()) * os.sysconf("SC_PAGE_SIZE") > 8 * 1024 * 1024)
        api("balloon", None, "GET", 200)
    elif c == "repeat-start":
        api("actions", g.start, ok=None)
    elif c in ("term", "interrupt", "leftover", "stale", "restart"):
        if c in ("term", "interrupt"):
            g.p.send_signal(signal.SIGTERM if c == "term" else signal.SIGINT)
        else:
            g.p.stdin.write(b"reboot -f\n")
            g.p.stdin.flush()
        note(g.p.wait(5))
        note(P("api").is_socket())
        if c == "stale":
            g.launch(g.binary, "--id", "gate", "--api-sock", "api", preserve=True)
            try:
                note(g.p.wait(1))
            except sp.TimeoutExpired:
                api("machine-config", None, "GET", 200)
        if c == "restart":
            g.fresh()
            api("machine-config", None, "GET", 200)
