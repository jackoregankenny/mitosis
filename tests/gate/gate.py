import argparse, hashlib, http.client, json, os, platform, re, select, shutil, signal, socket, subprocess as sp, tempfile, time
from pathlib import Path as P

kit = P(__file__).resolve().parent
arch = platform.machine()
hashes = {
    "aarch64": "ac5ea76a9751955a0c181c0fb4574426ff948c10d332eca6fc8a2e01539aa574",
    "x86_64": "2f356bb4eeb6b2a2d7985825f68d88025a15d61b3018143c641c692de9da7c7a",
}
excluded = [
    "PCI/VFIO",
    "pmem",
    "virtio-mem",
    "vhost-user",
    "Nitro enclaves",
    "cross-monitor snapshot exchange",
]
args = argparse.ArgumentParser()
for key in ("theirs", "ours"):
    args.add_argument("--" + key, type=lambda s: P(s).resolve(), required=True)
args.add_argument("--only", nargs="+")
a = args.parse_args()
import soak, probes, audit
from collections import Counter

started = time.monotonic()
budgets = [590.0, 590.0]

if hashlib.sha256(a.theirs.read_bytes()).hexdigest() != hashes[arch]:
    raise SystemExit("Reference checksum mismatch")


def cmd(*argv):
    return sp.run(argv, timeout=12, check=True, stdout=sp.PIPE).stdout


def stop():
    global p
    if p:
        try:
            os.killpg(p.pid, 9)
        except ProcessLookupError:
            pass
        p.wait(3)
        p = None


def launch(*argv, preserve=False):
    global p, buf
    stop()
    if not preserve:
        P("api").unlink(missing_ok=True)
    buf = b""
    p = sp.Popen(
        argv, stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.STDOUT, start_new_session=True
    )


def read(pattern, seconds=12):
    global buf
    end = time.monotonic() + seconds
    while True:
        m = re.search(pattern, buf, re.S)
        if m:
            buf = buf[m.end() :]
            return m.groups()
        if not select.select([p.stdout], [], [], max(0, end - time.monotonic()))[0]:
            raise TimeoutError(buf[-300:])
        part = os.read(p.stdout.fileno(), 65536)
        if not part:
            raise RuntimeError(("exit", p.wait(2), buf[-400:]))
        buf += part


def guest(line, record=True):
    p.stdin.write(line.encode() + b"\n")
    p.stdin.flush()
    data, status = read(rb"BEGIN_GATE\r?\n(.*?)END_GATE:(\d+)\r?\n")
    result = [data.decode(errors="replace").strip().replace("\r", ""), int(status)]
    if record:
        trace.append(result)
    return result


def api(path, body=None, method="PUT", ok=204):
    for _ in range(150):
        if P("api").exists() or p.poll() != None:
            break
        time.sleep(0.01)
    with socket.socket(socket.AF_UNIX) as s:
        # A Full snapshot can synchronously write 256 MiB under host writeback.
        s.settimeout(20 if path.startswith("snapshot/") or case == "cycles" else 4)
        s.connect("api")
        b = json.dumps(body).encode() if body != None else b""
        s.sendall(
            f"{method} /{path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\n\r\n".encode()
            + b
        )
        r = http.client.HTTPResponse(s)
        try:
            r.begin()
            raw = r.read()
        except TimeoutError as e:
            raise TimeoutError(f"{method} /{path} response deadline") from e
        value = json.loads(raw) if raw else None
        if path == "balloon/statistics" and r.status == 200:
            value = {
                k: (
                    v
                    if k in ("target_mib", "actual_mib", "actual_pages", "target_pages")
                    else type(v).__name__
                )
                for k, v in value.items()
            }
        if path == "vm/config" and isinstance(value, dict):
            for nic in value.get("network-interfaces", []):
                nic["host_dev_name"] = nic["host_dev_name"].replace(tap, "TAP")
        trace.append(
            [
                method,
                path,
                r.status,
                value,
                {
                    k: v
                    for k, v in r.getheaders()
                    if k.lower() in ("deprecation", "warning", "sunset")
                },
            ]
        )
        if ok and r.status != ok:
            raise ValueError(path)
        return value


def drive(name, ro=False):
    return dict(
        drive_id=name, path_on_host=name, is_root_device=name == "root", is_read_only=ro
    )


boot = dict(
    kernel_image_path="kernel",
    boot_args="console=ttyS0 quiet reboot=k panic=1 init=/init",
)
start = {"action_type": "InstanceStart"}


def machine(n):
    return dict(
        vcpu_count=n, mem_size_mib=256, track_dirty_pages=case in ("diff", "chain")
    )


def fresh():
    launch(binary, "--api-sock", "api", "--id", "gate")


def pause():
    api("vm", dict(state="Paused"), "PATCH")


def resume():
    api("vm", dict(state="Resumed"), "PATCH")


def save(name, kind="Full"):
    pause()
    api(
        "snapshot/create",
        dict(snapshot_type=kind, snapshot_path=name, mem_file_path=name + ".mem"),
    )


def begin(net=False):
    fresh()
    api("machine-config", machine(1))
    api("boot-source", boot)
    api("drives/root", drive("root"))
    if net:
        probes.nic(0)
    api("actions", start)
    read(b"READY_GATE")


def run(case):
    global listener
    shutil.copyfile("../base", "root")
    for name in ("data", "swap", "ro"):
        with open(name, "wb") as f:
            f.write((name + "\n").encode())
            f.truncate(16777216)
    if case in ("boots", "cycles", "load"):
        return soak.run(case)
    if case in probes.extra:
        return probes.run(case)
    if case.startswith("launch"):
        P("cfg").write_text(
            json.dumps(
                {
                    "boot-source": boot,
                    "machine-config": machine(1),
                    "drives": [drive("root")],
                }
            )
        )
        for f in ("log", "metrics"):
            P(f).touch()
        launch(
            binary,
            *(["--no-api"] if case.endswith("offline") else ["--api-sock", "api"]),
            "--id",
            "gate",
            "--config-file",
            "cfg",
            "--log-path",
            "log",
            "--metrics-path",
            "metrics",
        )
        read(b"READY_GATE")
        trace.append("ready")
        if case.endswith("api"):
            api("actions", {"action_type": "FlushMetrics"})
        guest("echo hello")
        p.stdin.write(b"reboot -f\n")
        p.stdin.flush()
        trace.extend(
            [p.wait(6), P("log").stat().st_size > 0, P("metrics").stat().st_size > 0]
        )
        return
    if case in ("sdk", "firectl"):
        client = kit / case
        if not client.exists():
            raise Skip("missing " + case)
        launch(
            client,
            *(
                [binary]
                if case == "sdk"
                else [
                    "--firecracker-binary=" + str(binary),
                    "--kernel=kernel",
                    "--disable-smt",
                    "--socket-path=ctl.sock",
                    "--root-drive=root:rw",
                    "--kernel-opts=" + boot["boot_args"] + " autostop",
                    "--ncpus=1",
                    "--memory=256",
                ]
            ),
        )
        read(b"READY_GATE", 18)
        trace.extend(["ready", p.wait(7)])
        return
    if case == "jailer":
        return jail()
    fresh()
    if case == "damaged":
        P("bad").write_bytes(b"broken")
        load("bad", None)
        return
    api("machine-config", machine(int(case[-1]) if case.startswith("cpu") else 1))
    api("boot-source", boot)
    api("drives/root", drive("root"))
    if case == "rate":
        d = drive("data")
        d["rate_limiter"] = {"bandwidth": {"size": 1048576, "refill_time": 1000}}
        api("drives/data", d)

    if case in ("mac", "net", "V1"):
        if not tap:
            raise Skip("TAP setup failed")
        api(
            "network-interfaces/eth0",
            dict(
                iface_id="eth0",
                host_dev_name=tap,
                guest_mac="06:00:00:00:00:02" if case == "mac" else "02:4d:49:54:4f:15",
            ),
        )
        if case == "V1":
            api("mmds/config", dict(version=case, network_interfaces=["eth0"]))
            api("mmds", {"key": "gate"})
    api("actions", start)
    read(b"READY_GATE")
    trace.append("ready")
    if case.startswith("cpu"):
        guest("cat /sys/devices/system/cpu/online")
    if case == "kill":
        p.kill()
        trace.append(p.wait(3))
    if case in ("mac", "net", "V1"):
        guest(
            "ip addr add 192.0.2.2/30 dev eth0; ip link set eth0 up; cat /sys/class/net/eth0/address; ip route add 169.254.169.254/32 dev eth0"
        )
        if case == "mac":
            return
        if case == "net":
            guest(
                "ping -c1 -W2 192.0.2.1 >/dev/null && echo pong; ip route get 198.51.100.1"
            )
            guest("echo gate | nc -w 2 192.0.2.1 18433 & child=$!")
            with listener.accept()[0] as c:
                c.settimeout(2)
                trace.append(c.makefile("rb").readline(8).decode())
            guest("wait $child")
        else:
            url = "http://169.254.169.254"
            get = "curl -sS -m2 -w '%{http_code}' " + url + "/key"
            guest(get)
    if case == "rate":
        t = time.monotonic()
        guest("dd if=/dev/vdb of=/dev/null bs=65536 count=64 2>/dev/null")
        trace.append(2 < time.monotonic() - t < 9)
    if case in ("snapshot", "diff"):
        guest("x=memory; echo disk >/proof; sync; date +%s >/stamp; sync")
        for kind in (("Full", "Diff") if case in ("diff", "chain") else ("Full",)):
            if kind == "Diff":
                guest("x=delta")
            api("vm", {"state": "Paused"}, "PATCH")
            api(
                "snapshot/create",
                dict(
                    snapshot_type=kind, snapshot_path=kind, mem_file_path=kind + ".mem"
                ),
            )
            api("vm", {"state": "Resumed"}, "PATCH")
            guest('echo "$x"')
        if case in ("diff", "chain"):
            stop()
            overlay("Diff.mem")
        for _ in range(1 if case in ("diff", "chain") else 3):
            fresh()
            load(kind, 204)
            guest(
                'echo "$x"; cat /proof; d=$(($(date +%s)-$(cat /stamp))); test "$d" -ge 0 && test "$d" -lt 60'
            )


def overlay(path):
    # Apply only allocated extents. A hole inherits the Full image.
    import errno

    with open(path, "rb") as delta, open("Full.mem", "r+b") as base:
        offset = 0
        while offset < os.fstat(delta.fileno()).st_size:
            try:
                start_at = os.lseek(delta.fileno(), offset, os.SEEK_DATA)
            except OSError as err:
                if err.errno == errno.ENXIO:
                    break
                raise
            offset = os.lseek(delta.fileno(), start_at, os.SEEK_HOLE)
            delta.seek(start_at)
            base.seek(start_at)
            remaining = offset - start_at
            while remaining:
                chunk = delta.read(min(remaining, 1048576))
                if not chunk:
                    raise EOFError("short delta")
                base.write(chunk)
                remaining -= len(chunk)


def load(name, ok):
    api(
        "snapshot/load",
        dict(
            snapshot_path=name,
            mem_backend=dict(
                backend_type="File",
                backend_path="Full.mem" if name in ("Full", "Diff") else "data",
            ),
            resume_vm=True,
        ),
        ok=ok,
    )


class Skip(Exception):
    pass


def jail():
    j = binary.with_name("jailer")
    if not j.exists():
        raise Skip("missing sibling jailer")
    cg.mkdir()
    flags = []
    if case == "cg-limit":
        flags += ["--cgroup", "memory.max=536870912"]
    if case == "rlimit":
        flags += ["--resource-limit", "no-file=512"]
    if case == "daemon":
        flags += ["--daemonize"]
    if case == "netns":
        global namespace
        name = "gate" + str(os.getpid())
        cmd("ip", "netns", "add", name)
        namespace = name
        flags += ["--netns", "/run/netns/" + name]
    P("j").mkdir()
    launch(
        j,
        "--id",
        "gate",
        "--exec-file",
        binary,
        "--uid",
        "65534",
        "--gid",
        str(P("/dev/kvm").stat().st_gid),
        "--chroot-base-dir",
        P.cwd() / "j",
        "--new-pid-ns",
        "--cgroup-version",
        "2",
        "--parent-cgroup",
        cg.name,
        *flags,
        "--",
        "--api-sock",
        "/api",
    )
    for _ in range(100):
        if list(P("j").rglob("api")):
            break
        time.sleep(0.02)
    else:
        raise RuntimeError(
            p.stdout.read(300) if p.poll() != None else "missing jailed socket"
        )
    time.sleep(0.1)
    root = next(P("j").rglob("api")).parent.resolve()
    for name in ("kernel", "root"):
        shutil.copyfile(name, root / name)
        os.chown(root / name, 65534, 65534)
    P("api").symlink_to(root / "api")
    api("machine-config", machine(1))
    api("boot-source", boot)
    api("drives/root", drive("root"))
    api("actions", start)
    if case == "daemon":
        time.sleep(0.5)
        api("", None, "GET", 200)
    else:
        read(b"READY_GATE")
    target = cg / "gate" if case == "cg-limit" else cg
    procs = [P("/proc") / pid for pid in (target / "cgroup.procs").read_text().split()]
    proc = max(procs, key=lambda pr: len(list((pr / "task").iterdir())))
    if case == "cg-limit":
        trace.append((target / "memory.max").read_text().strip())
    if case == "netns":
        trace.append(os.path.samefile(proc / "ns/net", "/run/netns/" + namespace))
    if case == "rlimit":
        trace.append(
            next(
                x.split()[3:5]
                for x in (proc / "limits").read_text().splitlines()
                if x.startswith("Max open files")
            )
        )
    if case == "daemon":
        trace.append(os.readlink(proc / "fd/0") == "/dev/null")
    trace.extend(
        [
            os.path.samefile(proc / "root", root),
            (proc / "status").stat().st_uid == 65534,
            *(
                os.readlink(proc / "ns" / n) != os.readlink("/proc/self/ns/" + n)
                for n in ("mnt", "pid")
            ),
            all("Seccomp:\t2" in f.read_text() for f in proc.glob("task/*/status")),
        ]
    )


def cleanup():
    global namespace
    stop()
    if namespace:
        cmd("ip", "netns", "del", namespace)
        namespace = None
    if cg.exists():
        (cg / "cgroup.kill").write_text("1")
        for i in range(50):
            try:
                if (cg / "gate").exists():
                    (cg / "gate").rmdir()
                cg.rmdir()
                break
            except OSError:
                time.sleep(0.02)
        else:
            raise RuntimeError("cgroup cleanup")


def abort(*_):
    raise SystemExit("deadline or signal")


signal.signal(signal.SIGTERM, abort)


def deadline(*_):
    raise TimeoutError("case deadline")


signal.signal(signal.SIGALRM, deadline)
areas = probes.areas
cases = [c for group in areas.values() for c in group.split()]
if a.only:
    if set(a.only) - set(cases):
        raise SystemExit("unknown case")
    cases = a.only
rows = []


def report():
    totals = {
        area: dict(Counter(r["result"] for r in rows if r["area"] == area))
        for area in areas
    }

    (kit / "report.json").write_text(
        json.dumps(
            dict(
                arch=arch,
                by_area=totals,
                soak_seconds=[round(590 - b, 2) for b in budgets],
                excluded=excluded,
                controls=control(),
                totals=dict(Counter(r["result"] for r in rows)),
                elapsed_s=round(time.monotonic() - started, 2),
                rows=rows,
            ),
            indent=2,
        )
    )
    (kit / "report.txt").write_text(
        "Totals "
        + str(dict(Counter(r["result"] for r in rows)))
        + "\n"
        + "\n".join(k + " " + str(v) for k, v in totals.items())
        + "\nExcluded by decision: "
        + ", ".join(excluded)
        + "\n"
        + "\n".join(
            r["case"]
            + "  "
            + r["result"]
            + "  "
            + r["reason"]
            + (
                "\n  official " + str(r["theirs"]) + "\n  candidate " + str(r["ours"])
                if r["result"] != "same" or r["area"] == "reliability"
                else ""
            )
            for r in rows
        )
        + "\n"
    )


def compare(x, y):
    return (
        "same"
        if json.dumps(x, sort_keys=True) == json.dumps(y, sort_keys=True)
        else "different"
    )


def control():
    import copy

    results = {}
    for r in rows:
        original = r["theirs"]
        if not original or r["result"] == "not run":
            continue
        changed = copy.deepcopy(original)
        if isinstance(changed[-1], list) and len(changed[-1]) >= 4:
            changed[-1][2] = 599
        elif isinstance(changed[-1], dict) and "failures" in changed[-1]:
            changed[-1]["failures"] += 1
        else:
            changed[-1] = ["deliberately changed", changed[-1]]
        results[r["case"]] = compare(original, changed)
    return results


namespace = p = tap = listener = None
taps = []
with tempfile.TemporaryDirectory(dir="/var/tmp") as tmp:
    os.chdir(tmp)
    cg = P("/sys/fs/cgroup") / P(tmp).name
    try:
        cmd("bash", kit / "disk.sh", kit)
        try:
            name = "gt" + str(os.getpid())
            cmd("ip", "tuntap", "add", "dev", name, "mode", "tap")
            tap = name
            taps.append(tap)
            cmd("ip", "addr", "add", "192.0.2.1/30", "dev", tap)
            cmd("ip", "link", "set", tap, "up")
            listener = socket.socket()
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.settimeout(3)
            listener.bind(("192.0.2.1", 18433))
            listener.listen()
            for i in [1, 2]:
                device = tap + str(i)
                cmd("ip", "tuntap", "add", "dev", device, "mode", "tap")
                taps.append(device)
                cmd("ip", "addr", "add", f"192.0.2.{4*i+1}/30", "dev", device)
                cmd("ip", "link", "set", device, "up")
        except Exception as e:
            print(e)
        for case in cases:
            if time.monotonic() - started > 1430:
                rows.append(
                    dict(
                        area=next(k for k, v in areas.items() if case in v.split()),
                        case=case,
                        result="not run",
                        reason="global time budget exhausted",
                        theirs=[],
                        ours=[],
                    )
                )
                report()
                continue
            pair = []
            reason = ""
            for side, binary in enumerate((a.theirs, a.ours)):
                remaining = min(budgets[side], 1450 - (time.monotonic() - started))
                trace = []
                P("test").mkdir()
                os.chdir("test")
                P("kernel").symlink_to(kit / "kernel")
                signal.alarm(48)
                try:
                    run(case)
                except Exception as e:
                    trace.append(str(e))
                    if not pair or isinstance(e, Skip):
                        reason = str(e) or type(e).__name__
                finally:
                    signal.alarm(0)
                    cleanup()
                    os.chdir(tmp)
                    shutil.rmtree("test")
                budgets[side] = remaining
                pair.append(trace)
            if not reason:
                try:
                    if not audit.observed(case, pair[0]):
                        reason = "missing reference effect"
                except (KeyError, IndexError, TypeError) as e:
                    reason = "invalid reference evidence: " + str(e)
            result = "not run" if reason else compare(*pair)
            if case in ("boots", "cycles", "load") and result == "same":
                if any(
                    x[0]["attempted"] != x[0]["requested"]
                    or x[0]["failures"]
                    or x[0]["leaks"]
                    for x in pair
                ):
                    result = "not run"
                    reason = "reliability target missed"
            rows.append(
                dict(
                    area=next(k for k, v in areas.items() if case in v.split()),
                    case=case,
                    result=result,
                    reason=reason,
                    theirs=pair[0],
                    ours=pair[1],
                )
            )
            print(case, result, reason[:150], flush=True)
            report()
    finally:
        cleanup()
        if listener:
            listener.close()
        for device in taps:
            cmd("ip", "link", "del", device)
        os.chdir(kit)
raise SystemExit(
    int(
        len(control()) != len(cases)
        or set(control().values()) != {"different"}
        or any(r["result"] != "same" for r in rows)
    )
)
