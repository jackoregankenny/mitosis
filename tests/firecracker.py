#!/usr/bin/env python3
from fc_client import *
import fc_client

try:
    version = subprocess.check_output([MITOSIS,"firecracker","--version"],text=True).splitlines()
    check("version and attribution", version == ["Firecracker v1.19.0","Mitosis compatible with Firecracker v1.19.0"], version)
    check("invalid log level", subprocess.run([MITOSIS,"firecracker","--level","nonsense"], capture_output=True).returncode == 152)
    clone(DISK, f"{work}/root.ext4")
    with open(f"{work}/data.img", "wb") as f: f.write(b"written by the host\n".ljust(1 << 20, b"\0"))

    for sig in (signal.SIGTERM, signal.SIGQUIT):
        probe = Vm(f"signal{int(sig)}")
        probe.ask("GET", "/")
        probe.p.send_signal(sig)
        check(f"direct {sig.name} stops the API process", probe.leaves() == -sig)
    print("-- before the start")
    os.environ.pop("MITOSIS_ALLOW_INTERNAL_NETWORK", None)
    denied = Vm("denied")
    denied.refuses("no implicit internet for TAP", "TAP", "PUT", "/network-interfaces/x", {"iface_id":"x", "host_dev_name":"tap0"})
    denied.p.terminate(); denied.p.wait()
    a = Vm("a", "--id", "test-1", "--allow-internal-network")
    a.refuses("balloon body before phase", "missing field `amount_mib`", "PATCH", "/balloon", {})
    a.refuses("bodyless start reaches phase", BEFORE, "PATCH", "/balloon/hinting/start")
    a.refuses("bad limiter before phase", "missing field", "PATCH", "/drives/x", {"drive_id":"x", "rate_limiter":{"ops":{"size":2}}})
    a.refuses("invalid hint flag", "boolean", "PATCH", "/balloon/hinting/start", {"acknowledge_on_stop":3})
    if sys.platform == "darwin": os.environ["MITOSIS_ALLOW_INTERNAL_NETWORK"] = "1"
    else: a.refuses("Linux never substitutes TAP", "Linux TAP", "PUT", "/network-interfaces/x", {"iface_id":"x", "host_dev_name":"tap0"})
    check("GET / tells the state", a.ask("GET", "/") == (200, {"id": "test-1", "state": "Not started", "vmm_version": "1.19.0", "app_name": "Firecracker"}))
    check("GET /version", a.ask("GET", "/version") == (200, {"firecracker_version": "1.19.0"}))
    got = a.ask("GET", "/machine-config"); check("GET /machine-config has Firecracker's defaults", got[1]["vcpu_count"] == 1 and got[1]["mem_size_mib"] == 128, got)
    a.good("static template", "PATCH", "/machine-config", {"cpu_template":"V1N1"})
    check("static template reported", a.ask("GET","/machine-config")[1]["cpu_template"] == "V1N1")
    a.good("clear template", "PATCH", "/machine-config", {"cpu_template":"None"})
    a.good("custom template", "PUT", "/cpu-config", {})
    check("custom template omitted as in Firecracker", a.ask("GET","/vm/config")[1]["cpu-config"] is None)
    a.good("33 CPUs accepted at configuration time", "PUT", "/machine-config", {"vcpu_count": 33, "mem_size_mib": 128})
    for what, text, *request in [
        ("an unknown path", "Invalid request method and/or path: PUT nothing.", "PUT", "/nothing", {}),
        ("an unknown field", "unknown field `cpus`", "PUT", "/machine-config", {"vcpu_count": 1, "mem_size_mib": 128, "cpus": 1}),
        ("a missing field", "missing field `mem_size_mib`", "PUT", "/machine-config", {"vcpu_count": 1}),
        ("a wrong type", "An error occurred when deserializing", "PUT", "/machine-config", {"vcpu_count": "1", "mem_size_mib": 128}),
        ("an empty body", "Empty PUT request.", "PUT", "/machine-config"),
        ("an empty PATCH", "Empty PATCH request.", "PATCH", "/machine-config", {}),
        ("a body on GET", "GET request cannot have a body.", "GET", "/version", {}),
        ("no vCPU", "The number of vCPUs must be greater than 0", "PUT", "/machine-config", {"vcpu_count": 0, "mem_size_mib": 128}),
        ("no memory", "The memory size (MiB) is either 0", "PUT", "/machine-config", {"vcpu_count": 1, "mem_size_mib": 0}),
        ("SMT", "Enabling simultaneous multithreading is not supported on aarch64.", "PATCH", "/machine-config", {"smt": True}),
        ("odd huge page size", "not a multiple", "PATCH", "/machine-config", {"huge_pages": "2M", "mem_size_mib": 129}),
        ("unknown CPU field", "unknown field", "PUT", "/cpu-config", {"x": 1}),
        ("a kernel that is not there", "Boot source error: The kernel file cannot be opened: No such file or directory (os error 2)", "PUT", "/boot-source", {"kernel_image_path": "/no"}),
        ("a drive that is not there", "Drive config error: Unable to create the virtio block device: Virtio backend error: Error manipulating the backing file: No such file or directory (os error 2) /no", *drive("x", "/no")),
        ("a drive under two names", "The id from the path does not match the id from the body!", "PUT", "/drives/y", {"drive_id": "x", "path_on_host": "/no", "is_root_device": False}),
        ("a bad drive name", "API Resource IDs can only contain alphanumeric characters and underscores.", *drive("a-b", "/no")),
        ("an incomplete bucket", "missing field `size`", *drive("x", "data.img", rate_limiter={"bandwidth": {"refill_time": 1}})),
        ("an asynchronous drive", OUTSIDE + ": ", *drive("x", "data.img", io_engine="Async")),
        ("a vhost-user drive", OUTSIDE + ": ", *drive("x", "data.img", socket="s")),
        ("an empty host name", "Invalid host device name", "PUT", "/network-interfaces/eth0", {"iface_id": "eth0", "host_dev_name": ""}),
        ("a malformed MAC", "Invalid MAC", "PUT", "/network-interfaces/eth0", {"iface_id": "eth0", "host_dev_name": "mitosis", "guest_mac": "06:00:AC:10:00:ZZ"}),
        ("a CID below 3", "at least 3", "PUT", "/vsock", {"guest_cid": 2, "uds_path": "x.sock"}),
        ("a start without a kernel", "Start microvm error: Cannot start microvm without kernel configuration.", "PUT", "/actions", {"action_type": "InstanceStart"}),
        ("an unknown action", "unknown variant `Dance`", "PUT", "/actions", {"action_type": "Dance"}),
        ("Pause too early", BEFORE, "PATCH", "/vm", {"state": "Paused"}),
        ("FlushMetrics too early", BEFORE, "PUT", "/actions", {"action_type": "FlushMetrics"}),
        ("a snapshot too early", BEFORE, "PUT", "/snapshot/create", {"snapshot_path": "s", "mem_file_path": "m"}),
        ("loading after configuring", "Load snapshot error: Loading a microVM snapshot not allowed after configuring boot-specific resources.", "PUT", "/snapshot/load", {"snapshot_path": "s", "mem_backend": {"backend_path": "m", "backend_type": "File"}}),
        ("DELETE", BEFORE, "DELETE", "/drives/x"),
        *[(p, OUTSIDE + ": ", m, p, b) for m, p, b in [
            ("PUT", "/pmem/x", {"x": 1}), ("PUT", "/hotplug/memory", {"x": 1})]],
    ]: a.refuses(f"refused: {what}", text, *request)
    a.refuses("no balloon", "No balloon device found", "GET", "/balloon")
    a.good("empty CPU template", "PUT", "/cpu-config", {})
    a.refuses("bad CPU field", "unknown field", "PUT", "/cpu-config", {"x":1})
    a.refuses("bad entropy", "unknown field", "PUT", "/entropy", {"x": 1})
    a.refuses("bad metadata config", "unknown field", "PUT", "/mmds/config", {"x": 1})
    a.refuses("refused: a body that is not JSON", "An error occurred when deserializing", "PUT", "/machine-config", None, b"{no")
    s = connect(a.sock); s.sendall(b"GET /version HTTP/1.1\r\n\r\nGET / HTTP/1.1\r\n\r\n"); f = s.makefile("rb")
    check("two requests at once get two answers", b"1.19.0" in read_answer(f)[2] and b"test-1" in read_answer(f)[2])
    threading.Thread(target=s.sendall, args=(b"GET /version HTTP/1.1\r\n\r\n" * 9000,), daemon=True).start()
    check("9000 at once get 9000", all(b"1.19.0" in read_answer(f)[2] for _ in range(9000)))
    s.sendall(b"PUT /logger HTTP/1.1\r\nContent-Length: 60000\r\n\r\n"); got = read_answer(f)
    check("a body over the limit is refused", got[0] == 400 and b"Request payload with size 60000 is larger than the limit of 51200 allowed by server." in got[2], got)
    s = connect(a.sock); s.sendall(b"POST / HTTP/1.1\r\n\r\n"); f = s.makefile("rb"); got = read_answer(f); check("an unknown method is refused", got[0] == 400, got)

    print("-- configuring and booting")
    balloon = dict(amount_mib=0, deflate_on_oom=True, stats_polling_interval_s=1, free_page_reporting=True, free_page_hinting=True)
    a.refuses("missing balloon", "No balloon", "GET", "/balloon")
    a.refuses("too large", "too large", "PUT", "/balloon", dict(balloon, amount_mib=129))
    a.refuses("required flag", "deflate_on_oom", "PUT", "/balloon", {"amount_mib": 0})
    for field in balloon:
        a.refuses("reject null " + field, "null", "PUT", "/balloon", dict(balloon, **{field: None}))
    a.good("install balloon", "PUT", "/balloon", balloon)
    check("balloon config", a.ask("GET", "/balloon") == (200, balloon))
    a.refuses("statistics before boot", BEFORE, "GET", "/balloon/statistics")
    a.good("PUT /logger", "PUT", "/logger", {"log_path": "a.log", "level": "Debug", "show_level": True, "show_log_origin": True})
    a.good("PUT /metrics", "PUT", "/metrics", {"metrics_path": "a.metrics"})
    a.good("PUT /machine-config", "PUT", "/machine-config", {"vcpu_count": 1, "mem_size_mib": 192})
    a.good("PATCH /machine-config", "PATCH", "/machine-config", {"mem_size_mib": 256})
    a.good("PUT /boot-source", "PUT", "/boot-source", {"kernel_image_path": KERNEL, "boot_args": ARGS + " hello=there"})
    a.good("a second drive, configured first and read-only", *drive("data", "data.img", is_read_only=True))
    a.good("the root drive", *drive("rootfs", "root.ext4", True, is_read_only=False, partuuid=None, cache_type="Unsafe", io_engine="Sync", rate_limiter=None))
    a.refuses("refused: a second root drive", "Drive config error: A root block device already exists!", *drive("other", "data.img", True))
    a.good("Mac host alias and MAC", "PUT", "/network-interfaces/eth0", {"iface_id": "eth0", "host_dev_name": "tap0" if sys.platform == "darwin" else "mitosis", "guest_mac": "06:00:AC:10:00:02"})
    a.refuses("uninitialized metadata", "not initialized", "PATCH", "/mmds", {"x": 1})
    a.good("set metadata", "PUT", "/mmds", {"a": {"b": 1, "c": 2}})
    a.good("merge metadata", "PATCH", "/mmds", {"a": {"b": None, "d": 3}})
    check("nested merge and deletion", a.ask("GET", "/mmds") == (200, {"a": {"c": 2, "d": 3}}))
    for path in ("", "a\0b"):
        a.refuses("invalid socket path", "uds_path", "PUT", "/vsock", {"guest_cid": 3, "uds_path": path})
    a.good("temporary socket", "PUT", "/vsock", {"guest_cid": 3, "uds_path": "old.sock"})
    a.good("replace socket", "PUT", "/vsock", {"guest_cid": 3, "uds_path": "other.sock"})
    check("old socket removed", not os.path.lexists(work + "/old.sock"))
    os.unlink(work + "/other.sock")
    open(work + "/other.sock", "w").close()
    a.good("PUT /vsock", "PUT", "/vsock", {"guest_cid": 3, "uds_path": "a.vsock"})
    got = a.ask("GET", "/vm/config")[1]
    check("replacement survives", os.path.isfile(work + "/other.sock"))
    check("GET /vm/config shows it all, the root drive first", [d["drive_id"] for d in got["drives"]] == ["rootfs", "data"] and got["machine-config"]["mem_size_mib"] == 256 and got["vsock"] == {"guest_cid": 3, "uds_path": "a.vsock"} and got["boot-source"]["boot_args"].endswith("hello=there"), got)
    a.good("InstanceStart", "PUT", "/actions", {"action_type": "InstanceStart"})
    a.refuses("cannot replace live balloon", AFTER, "PUT", "/balloon", balloon)
    a.good("change interval", "PATCH", "/balloon/statistics", {"stats_polling_interval_s": 2})
    a.refuses("cannot disable statistics", "cannot", "PATCH", "/balloon/statistics", {"stats_polling_interval_s": 0})
    check("GET / says Running", a.ask("GET", "/")[1]["state"] == "Running")
    check("the shell on the ext4 root answers on stdin and stdout", a.wait(b"~ # "), a.text)
    a.run("mount -t proc proc /proc; mount -t sysfs sysfs /sys; mount -t tmpfs tmpfs /tmp")
    got = a.run("cat /proc/cmdline")
    # x86 assigns the first MMIO slot to the balloon before adding the root drive.
    balloon_arg = " virtio_mmio.device=4K@0xc0001000:5" if sys.platform == "linux" and os.uname().machine == "x86_64" else ""
    check("the guest has the boot_args, and root= and rw", f"{ARGS} hello=there pci=off{balloon_arg} root=/dev/vda rw" in got, got)
    got = a.run("mount | grep ' / '"); check("the root is ext4 and writable", "ext4 (rw" in got, got)
    got = a.run("head -n 1 /dev/vdb; echo x > /dev/vdb; cat /sys/block/vdb/ro"); check("the second drive can be read, and not written", "written by the host" in got and got.strip().endswith("1"), got)
    got = a.run("grep MemTotal /proc/meminfo; nproc"); check("memory and vCPU are as configured", 200_000 < int(got.split()[1]) < 262_144 and got.split()[-1] == "1", got)
    got = a.run("echo kept > /root/mark; sync; echo wrote"); check("the guest writes to its drive", "wrote" in got, got)
    for what, request in {
        "machine-config": ("PATCH", "/machine-config", {"mem_size_mib": 512}), "boot-source": ("PUT", "/boot-source", {"kernel_image_path": KERNEL}), "vsock": ("PUT", "/vsock", {"guest_cid": 3, "uds_path": "b"}),
        "logger": ("PUT", "/logger", {"level": "Info"}), "metrics": ("PUT", "/metrics", {"metrics_path": "m"}), "InstanceStart": ("PUT", "/actions", {"action_type": "InstanceStart"}),
        "snapshot/load": ("PUT", "/snapshot/load", {"snapshot_path": "s", "mem_file_path": "m"})}.items(): a.refuses(f"refused after the start: {what}", AFTER, *request)
    with open(f"{work}/larger.img", "wb") as file:
        file.truncate(2 << 20)
    a.refuses("missing replacement", "backing file", "PATCH", "/drives/data", {"drive_id": "data", "path_on_host": "missing.img"})
    a.good("replace live disk", "PATCH", "/drives/data", {"drive_id": "data", "path_on_host": "larger.img"})
    got = a.run("for i in 1 2 3 4 5; do [ $(cat /sys/block/vdb/size) = 4096 ] && break; sleep 1; done; cat /sys/block/vdb/size")
    check("capacity interrupt", got.strip().endswith("4096"), got)
    a.good("ARM power button", "PUT", "/actions", {"action_type": "SendCtrlAltDel"})
    for request in [drive("late", "data.img")]:
        a.refuses(f"refused after the start: {request[0]} {request[1]}", OUTSIDE + ": ", *request)
    a.good("FlushMetrics", "PUT", "/actions", {"action_type": "FlushMetrics"})
    got = json.loads(open(f"{work}/a.metrics").readlines()[-1]); check("the metrics count requests and failures", got["put_api_requests"]["drive_fails"] > 3 and got["put_api_requests"]["actions_count"] >= 3, got)
    import re
    lines = open(f"{work}/a.log").readlines()
    source = open("src/firecracker.blood").readlines() if os.path.exists("src/firecracker.blood") else None
    origins = [re.search(r":src/firecracker[.]blood:(\d+)\] ", line) for line in lines]
    check("log attribution and source locations", "Mitosis compatible with Firecracker" in lines[0] and all(x and (not source or "vm.say(" in source[int(x[1])-1]) for x in origins), lines[:2])
    check("the log tells of requests", "The API server received a Put request on" in open(f"{work}/a.log").read() and ":DEBUG" not in open(f"{work}/a.log").read())

    print("-- vsock")
    a.run("ip addr add 10.0.2.15/24 dev eth0; ip link set eth0 up; ip route add default via 10.0.2.2; echo nameserver 10.0.2.3 > /etc/resolv.conf")
    got = a.run("command -v socat || apk add -q --no-progress socat; command -v socat", 120); check("the guest has socat" + ("" if got.count("socat") > 1 else ", through the network"), "/usr/bin/socat" in got, got)
    a.run("socat VSOCK-LISTEN:52,fork,reuseaddr,backlog=128 EXEC:cat & sleep 0.3")
    s, f, line = enter(f"{work}/a.vsock", 52); check("CONNECT 52 is answered with OK and a port", line.startswith(b"OK ") and int(line.split()[1]) >= 1 << 30, line)
    s.sendall(b"hello\n"); check("the guest echoes", f.readline() == b"hello\n")
    check("CONNECT to a port without a listener closes the connection", enter(f"{work}/a.vsock", 99)[2] == b"")
    big = os.urandom(8_000_000); began = time.time(); got = echo(f"{work}/a.vsock", 52, big)
    check(f"8 MB there and back arrive intact ({16 / (time.time() - began):.0f} MB/s)", got == big, len(got))
    many, threads = [None] * 40, []
    def one(i): many[i] = echo(f"{work}/a.vsock", 52, bytes([i]) * 100_000) == bytes([i]) * 100_000
    for i in range(40): threads.append(threading.Thread(target=one, args=(i,))); threads[-1].start()
    for t in threads: t.join(60)
    check("40 connections at once, each with its own data", all(many), many)
    held = [enter(f"{work}/a.vsock", 52) for _ in range(200)]
    check("200 connections stay open, and there is room for more", all(h[2].startswith(b"OK ") for h in held) and echo(f"{work}/a.vsock", 52, b"more") == b"more", [h[2] for h in held if not h[2].startswith(b"OK ")][:3])
    for i, (s, f, _) in enumerate(held): s.sendall(b"%d\n" % i)
    check("each still with its own data", all(f.readline() == b"%d\n" % i for i, (s, f, _) in enumerate(held)))
    for s, f, _ in held: f.close(); s.close()
    l = socket.socket(socket.AF_UNIX); l.bind(f"{work}/a.vsock_55"); l.listen(); l.settimeout(20)
    a.run("(head -c 200000 /dev/zero | socat -u - VSOCK-CONNECT:2:55) & true"); c, _ = l.accept(); c.settimeout(20); got = 0
    for _ in range(14):
        time.sleep(1); left = 14_000
        while left and (part := c.recv(left)): left -= len(part); got += len(part)
    while part := c.recv(65536): got += len(part)
    c.close(); l.close(); check("a slow host gets all that a guest sent before it left", got == 200_000, got)
    s, f, line = enter(f"{work}/a.vsock", 52)
    l = socket.socket(socket.AF_UNIX); l.bind(f"{work}/a.vsock_53"); l.listen(); l.settimeout(20)
    a.run("(head -c 3000000 /dev/urandom > /tmp/big; sha256sum < /tmp/big > /tmp/sum; socat -t 5 - VSOCK-CONNECT:2:53 < /tmp/big > /tmp/back) & true")
    c, _ = l.accept(); c.settimeout(20); got = b""
    while len(got) < 3_000_000 and (part := c.recv(65536)): got += part
    c.sendall(b"thanks\n"); c.close(); time.sleep(0.5)
    out = a.run("cat /tmp/sum /tmp/back"); check("the guest reaches a.vsock_53 on the host, both ways", hashlib.sha256(got).hexdigest() in out and "thanks" in out, (len(got), out))
    got = a.run("socat - VSOCK-CONNECT:2:54 < /dev/null; echo code $?"); check("a port that nobody serves on the host is refused", "code 1" in got, got)

    print("-- pause, snapshot, load")
    a.refuses("refused: a snapshot while it runs", "Create snapshot error: Cannot save the microVM state: Operation not allowed: snapshot requires a paused microVM", "PUT", "/snapshot/create", {"snapshot_path": "s", "mem_file_path": "m"})
    a.run("mine=remembered; (i=0; while :; do i=$((i+1)); echo $i > /tmp/n; echo tick; sleep 0.05; done) & sleep 0.3")
    # The program behind the first connection never lets go of it. The copy must not give its own first connection the same port.
    a.run("kill -STOP $(pgrep -P $(pgrep -o socat))")
    s, f, _ = enter(f"{work}/a.vsock", 52)
    a.good("PATCH /vm Paused", "PATCH", "/vm", {"state": "Paused"}); a.good("and again", "PATCH", "/vm", {"state": "Paused"})
    check("GET / says Paused", a.ask("GET", "/")[1]["state"] == "Paused")
    time.sleep(0.2); n = len(a.text); time.sleep(0.5); check("a paused guest prints nothing", len(a.text) == n)
    a.good("a Diff snapshot", "PUT", "/snapshot/create", {"snapshot_type": "Diff", "snapshot_path": "s", "mem_file_path": "m"})
    a.refuses("same snapshot destination", "must differ", "PUT", "/snapshot/create", {"snapshot_path": "s", "mem_file_path": "./s"})
    a.refuses("state targets memory draft", "conflicts", "PUT", "/snapshot/create", {"snapshot_path": f"m.{a.p.pid}", "mem_file_path": "m"})
    with open(work + "/s", "wb") as file: file.write(b"old")
    os.link(work + "/s", work + "/alias")
    a.refuses("hard-linked destinations", "must differ", "PUT", "/snapshot/create", {"snapshot_path": "s", "mem_file_path": "alias"})
    a.refuses("missing memory folder", "Create snapshot error", "PUT", "/snapshot/create", {"snapshot_path": "s", "mem_file_path": "absent/m"})
    check("state unchanged", open(work + "/s", "rb").read() == b"old")
    os.mkdir(work + "/dir")
    with open(work + "/m", "wb") as file: file.write(b"old")
    a.refuses("state rename fails", "Create snapshot error", "PUT", "/snapshot/create", {"snapshot_path": "dir", "mem_file_path": "m"})
    check("memory restored", open(work + "/m", "rb").read() == b"old")
    began = time.time(); a.good("PUT /snapshot/create", "PUT", "/snapshot/create", {"snapshot_type": "Full", "snapshot_path": "s", "mem_file_path": "m"}); took = time.time() - began
    check(f"the memory file is as large as the memory ({took * 1000:.0f} ms)", os.path.getsize(f"{work}/m") == 256 << 20)
    clone(f"{work}/root.ext4", f"{work}/copy.ext4")
    a.good("PATCH /vm Resumed", "PATCH", "/vm", {"state": "Resumed"})
    a.good("measure snapshot and transitions", "PUT", "/actions", {"action_type":"FlushMetrics"})
    latency = json.loads(open(f"{work}/a.metrics").readlines()[-1])["latencies_us"]
    check("API intervals enclose VMM work", latency["full_create_snapshot"] > latency["vmm_full_create_snapshot"] > 0 and latency["pause_vm"] >= latency["vmm_pause_vm"] and latency["resume_vm"] >= latency["vmm_resume_vm"], latency)
    check("the original goes on", a.wait(b"tick", len(a.text)))
    s.sendall(b"still here\n"); check("its vsock connections too", f.readline() == b"still here\n")

    # Two disk balances, two NIC balances, RNG count and GPIO.
    open(f"{work}/truncated", "wb").write(open(f"{work}/s", "rb").read()[:-(4*48+9)])
    cut = Vm("truncated")
    cut.refuses("current format requires the device tail", "damaged", "PUT", "/snapshot/load", {"snapshot_path":"truncated","mem_file_path":"m","vsock_override":{"uds_path":"cut.vsock"}})
    if sys.platform == "darwin":
        del os.environ["MITOSIS_ALLOW_INTERNAL_NETWORK"]
        denied = Vm("no-restore")
        denied.refuses("snapshot cannot grant internet", "TAP", "PUT", "/snapshot/load", {"snapshot_path":"s","mem_file_path":"m","vsock_override":{"uds_path":"deny.vsock"}})
        os.environ["MITOSIS_ALLOW_INTERNAL_NETWORK"] = "1"
    b = Vm("b")
    if sys.platform == "darwin": b.refuses("refused: a userfault backend", OUTSIDE + ": ", "PUT", "/snapshot/load", {"snapshot_path": "s", "mem_backend": {"backend_path": "m", "backend_type": "Uffd"}})
    b.refuses("refused: no memory at all", "missing field: either `mem_backend` or `mem_file_path` is required", "PUT", "/snapshot/load", {"snapshot_path": "s"})
    began = time.time()
    b.good("PUT /snapshot/load, with a drive and vsock of its own", "PUT", "/snapshot/load", {"snapshot_path": "s", "mem_backend": {"backend_path": "m", "backend_type": "File"},
        "drive_overrides": [{"drive_id": "rootfs", "path_on_host": "copy.ext4"}], "vsock_override": {"uds_path": "b.vsock"}})
    print(f"      loading took {(time.time() - began) * 1000:.1f} ms")
    check("balloon restored", b.ask("GET", "/balloon")[1] == dict(balloon, stats_polling_interval_s=2))
    check("hinting restored", b.ask("GET", "/balloon/hinting/status")[1]["host_cmd"] == 0)
    check("it is Paused", b.ask("GET", "/")[1]["state"] == "Paused"); time.sleep(0.3); check("and silent", b.text == b"", b.text)
    got = b.ask("GET", "/vm/config")[1]; check("GET /vm/config shows the overrides", got["drives"][0]["path_on_host"] == "copy.ext4" and got["vsock"]["uds_path"] == "b.vsock" and got["machine-config"]["mem_size_mib"] == 256, got)
    b.good("PATCH /vm Resumed", "PATCH", "/vm", {"state": "Resumed"})
    check("it goes on where it was", b.wait(b"tick"))
    got = b.run("kill %% 2>/dev/null; echo $mine; cat /root/mark"); check("with its memory and drive", "remembered" in got and "kept" in got, got)
    got = echo(f"{work}/b.vsock", 52, b"x" * 300_000); check("the listener from before serves the new vsock", got == b"x" * 300_000, got[:50])
    b.run("echo b > /root/mark; sync"); got = a.run("cat /root/mark"); check("the two drives are apart", "kept" in got, got)
    b.good("PATCH /vm Paused", "PATCH", "/vm", {"state": "Paused"}); b.good("a snapshot of the copy, over the files it came from", "PUT", "/snapshot/create", {"snapshot_path": "s", "mem_file_path": "m"})
    c = Vm("c"); status, got = c.ask("PUT", "/snapshot/load", {"snapshot_path": "s", "mem_file_path": "m", "resume_vm": True, "vsock_override": {"uds_path": "c.vsock"}})
    check("which loads and resumes in one request, with a warning that mem_file_path is old", status == 204 and c.heads.get("deprecation") == "true", (status, got))
    got = c.run("cat /root/mark; echo $mine"); check("and is the copy", "b\n" in got and "remembered" in got, got)
    # Linux does not mount an ext4 with an unfinished journal from a read-only drive, and this one is used as such below.
    got = c.run("mount -o remount,ro / && echo clean"); check("the guest can make its root read-only", "clean" in got, got)
    c.p.stdin.write(b"reboot -f\n"); c.p.stdin.flush(); check("a reboot in the guest ends the process with 0", c.leaves() == 0)
    d = Vm("d"); d.refuses("refused: a snapshot that is not there", "Load snapshot error: Failed to restore from snapshot: Failed to get snapshot state from file: Failed to open snapshot file: No such file or directory (os error 2)", "PUT", "/snapshot/load", {"snapshot_path": "no", "mem_file_path": "m"})
    check("after which the process ends, like Firecracker", d.leaves() == 1)
    open(f"{work}/bad","wb").write(b"broken")
    short = Vm("short")
    got = short.ask("PUT","/snapshot/load",{"snapshot_path":"bad","mem_file_path":"m"})
    check("six-byte snapshot matches Firecracker",got == (400, {"fault_message":"Load snapshot error: Failed to restore from snapshot: Failed to get snapshot state from file: Failed to load snapshot state from file: IO Error: File too short to contain CRC"}),got)
    check("short snapshot stops the process",short.leaves() == 1)
    data = open(f"{work}/s", "rb").read(); open(f"{work}/cut", "wb").write(data[:len(data) // 2])
    d = Vm("d2"); d.refuses("refused: half a snapshot", "Failed to load snapshot state from file", "PUT", "/snapshot/load", {"snapshot_path": "cut", "mem_file_path": "m"})
    got = subprocess.run([MITOSIS, "firecracker", "--api-sock", a.sock], capture_output=True, text=True, stdin=subprocess.DEVNULL); check("a second process does not take the socket", got.returncode == 1 and "Check that it is not already used." in got.stderr, got)

    for finished in (a, b):
        if finished.p.poll() is None: finished.p.kill()
        finished.p.wait()
    import ctypes
    if sys.platform == "darwin": lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    def footprint():
        if sys.platform.startswith("linux"): return int(open(f"/proc/{t.p.pid}/status").read().split("RssAnon:")[1].split()[0]) >> 10
        usage = (ctypes.c_uint64 * 16)()
        assert lib.proc_pid_rusage(t.p.pid, 0, usage) == 0
        return usage[9] >> 20
    t = Vm("balloon")
    t.good("room for the balloon", "PATCH", "/machine-config", {"mem_size_mib": 192})
    t.good("Alpine balloon", "PUT", "/balloon", balloon)
    t.good("Alpine kernel", "PUT", "/boot-source", {"kernel_image_path": os.path.abspath("out/vmlinuz"), "initrd_path": os.path.abspath("out/initrd.gz"), "boot_args": "console=ttyS0 panic=-1"})
    t.good("start Alpine", "PUT", "/actions", {"action_type": "InstanceStart"})
    check("Alpine ready", t.wait(b"mitosis# ", limit=15), t.text)
    t.run("dd if=/dev/zero of=/dev/shm/blob bs=1M count=80; rm /dev/shm/blob", limit=10)
    before = footprint()
    t.good("inflate", "PATCH", "/balloon", {"amount_mib": 64})
    end = time.time() + 10
    while time.time() < end:
        stats = t.ask("GET", "/balloon/statistics")[1]
        if stats.get("total_memory") and stats["actual_mib"] >= 60 and footprint() < before - 8: break
        time.sleep(.1)
    after = footprint()
    check(f"memory returned to host {before} -> {after} MiB", after < before - 8 and stats["actual_mib"] >= 60 and stats.get("total_memory"), stats)
    t.good("start hinting", "PATCH", "/balloon/hinting/start", {"acknowledge_on_stop": False})
    check("hinting command", t.ask("GET", "/balloon/hinting/status")[1]["host_cmd"] == 2)
    t.refuses("null acknowledgement", "null", "PATCH", "/balloon/hinting/start", {"acknowledge_on_stop": None})
    t.good("pause with active hints", "PATCH", "/vm", {"state":"Paused"})
    t.good("snapshot active hints", "PUT", "/snapshot/create", {"snapshot_path":"hint.state","mem_file_path":"hint.mem"})
    restored = Vm("hinted")
    restored.good("restore active hints", "PUT", "/snapshot/load", {"snapshot_path":"hint.state","mem_backend":{"backend_type":"File","backend_path":"hint.mem"}})
    check("active hint id restored", restored.ask("GET","/balloon/hinting/status")[1]["host_cmd"]==2)
    restored.p.terminate(); restored.p.wait(5)
    t.good("resume hints","PATCH","/vm",{"state":"Resumed"})
    t.good("stop hinting", "PATCH", "/balloon/hinting/stop")
    t.good("deflate", "PATCH", "/balloon", {"amount_mib": 0})
    t.p.terminate(); t.p.wait(5)
    print("-- an initrd, and the serial port in a file")
    g = Vm("g"); g.good("PUT /boot-source with an initrd", "PUT", "/boot-source", {"kernel_image_path": os.path.abspath("out/vmlinuz"), "initrd_path": os.path.abspath("out/initrd.gz"), "boot_args": "console=ttyS0 panic=-1"})
    g.refuses("incomplete serial limiter", "refill_time", "PUT", "/serial", {"rate_limiter":{"size":1}})
    g.good("PUT /serial", "PUT", "/serial", {"serial_out_path": "g.serial"}); g.good("InstanceStart", "PUT", "/actions", {"action_type": "InstanceStart"})
    end = time.time() + 20
    while "mitosis# " not in (got := open(f"{work}/g.serial", errors="replace").read()) and time.time() < end: time.sleep(0.05)
    check("it boots without a drive, and its console is in the file only", "mitosis# " in got and g.text == b"", got)

    print("-- a configuration file")
    conf = {"balloon": balloon, "boot-source": {"kernel_image_path": KERNEL, "boot_args": ARGS + " -- -i"}, "machine-config": {"vcpu_count": 1, "mem_size_mib": 256}, "network-interfaces": [],
        "drives": [{"drive_id": "rootfs", "path_on_host": "copy.ext4", "is_root_device": True, "is_read_only": True}], "vsock": None}
    json.dump({}, open(f"{work}/empty-cpu", "w"))
    conf["cpu-config"] = "empty-cpu"
    json.dump(conf, open(f"{work}/conf.json", "w"))
    e = Vm("e", "--no-api", "--config-file", "conf.json", api=False); check("--no-api boots from the file", e.wait(b"# "), e.text)
    e.run("mount -t proc proc /proc"); got = e.run("cat /proc/cmdline"); check("the root is read-only, and arguments for init stay last", "root=/dev/vda ro" in got.partition(" -- ")[0] and (sys.platform != "darwin" or "earlycon=uart,mmio,0x40002000" in got) and got.strip().endswith(" -- -i"), got)
    e.p.stdin.write(b"reboot -f\n"); e.p.stdin.flush(); check("and it ends with 0", e.leaves() == 0)
    e = Vm("e2", "--config-file", "conf.json"); check("without --no-api the socket answers as well", e.ask("GET", "/")[1]["state"] == "Running")
    if not os.getenv("SINGLE_CPU_ONLY"):
        conf["machine-config"]["vcpu_count"] = 2; json.dump(conf, open(f"{work}/two.json", "w"))
        e = Vm("e3", "--no-api", "--config-file", "two.json", api=False); check("two CPUs from a file", e.wait(b"# ") and "2" in e.run("mount -t proc proc /proc; nproc"))
    got = subprocess.run([MITOSIS, "firecracker", "--enable-pci"], capture_output=True, text=True); check("an option that Mitosis lacks ends it with 153", got.returncode == 153, got)
finally:
    for p in started:
        if p.poll() is None: p.kill()
        p.wait()
    shutil.rmtree(work)
bad = fc_client.bad
print(f"{bad} failed" if bad else "all good"); sys.exit(bad > 0)
