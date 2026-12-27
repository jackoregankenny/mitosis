#!/usr/bin/env python3
"""Boot a guest with two NICs, MMDS, virtio-rng and a replaceable disk."""
from fc_client import *
import fc_client

def metadata(vm, method, path, headers=""):
    request = f"{method} {path} HTTP/1.1\\r\\nHost: 169.254.169.254\\r\\n{headers}\\r\\n"
    return vm.run(f"printf '{request}' | nc -w 3 169.254.169.254 80", 10)

def configure(vm, version):
    vm.good("metrics", "PUT", "/metrics", {"metrics_path": version+".metrics", "emit_id":True, "properties":{"suite":"devices"}})
    vm.good("kernel", "PUT", "/boot-source", {"kernel_image_path": KERNEL, "boot_args": ARGS + " -- -i"})
    vm.good("root", *drive("root", "root.ext4", True, is_read_only=False))
    vm.good("data", *drive("data", "data.img", is_read_only=True))
    for i in range(8):
        vm.good(f"eth{i}", "PUT", f"/network-interfaces/eth{i}", {"iface_id": f"eth{i}", "host_dev_name": "mitosis", "guest_mac": f"02:00:00:00:00:0{i}"})
    vm.good("entropy", "PUT", "/entropy", {})
    vm.refuses("nonlocal MMDS", "not link local", "PUT", "/mmds/config", {"network_interfaces":["eth0"], "ipv4_address":"8.8.8.8"})
    vm.good("MMDS config", "PUT", "/mmds/config", {"network_interfaces":["eth0","eth1"], "version": version})
    vm.good("metadata", "PUT", "/mmds", {"name":"Mitosis", "nested":{"key":"value"}})
    check("size limit", vm.ask("PATCH", "/mmds", {"x":"x"*45000})[0] == 413)
    vm.good("start", "PUT", "/actions", {"action_type":"InstanceStart"})
    if not vm.wait(b"~ # "): raise RuntimeError(vm.text[-500:])
    vm.run("mount -t proc proc /proc; mount -t sysfs sysfs /sys; ip addr add 192.168.77.91/24 dev eth0; ip link set eth0 up; ip route add 169.254.169.254 dev eth0")
    got = vm.run("cat /sys/class/net/eth*/address; head -c 32 /dev/hwrng | wc -c")
    check("MACs and entropy", all(x in got for x in ("02:00:00:00:00:00", "02:00:00:00:00:01", "02:00:00:00:00:07", "32")), got)

try:
    clone(DISK, f"{work}/root.ext4")
    for name, mib in (("data.img", 1), ("new.img", 8)):
        with open(f"{work}/{name}", "wb") as file: file.truncate(mib << 20)
    for version in ("V1", "V2"):
        a = Vm(version, "--mmds-size-limit", "40000")
        configure(a, version)
        headers = ""
        if version == "V2":
            check("token required", "No MMDS token provided." in metadata(a, "GET", "/name"))
            check("invalid ttl", "400" in metadata(a, "PUT", "/latest/api/token", "X-metadata-token-ttl-seconds: 0\\r\\n"))
            reply = metadata(a, "PUT", "http://169.254.169.254/latest/api/token", "X-metadata-token-ttl-seconds: 60\\r\\n")
            token = reply.split("\n\n")[-1].strip().split()[0]
            check("session token", "200 OK" in reply and len(token) >= 32, reply)
            headers = f"X-metadata-token: {token}\\r\\n"
            got = a.run("i=0; while [ $i -lt 257 ]; do printf 'PUT /latest/api/token HTTP/1.1\\r\\nX-metadata-token-ttl-seconds: 60\\r\\n\\r\\n' | nc -w 2 169.254.169.254 80 | grep -c '200 OK'; i=$((i+1)); done | grep -c '^1$'", 30)
            check("first token survives 257 later issues", "257" in got and "Mitosis" in metadata(a, "GET", "/name", headers), got)
            check("invalid token distinguished", "MMDS token not valid." in metadata(a, "GET", "/name", "X-metadata-token: bogus\\r\\n"))
            a.run("ip link set eth1 up; ip addr add 192.168.78.91/24 dev eth1; ip route replace 169.254.169.254 dev eth1")
            check("shared authority", "Mitosis" in metadata(a, "GET", "/name", headers))
            a.run("ip route replace 169.254.169.254 dev eth0")
        check("absolute URI", "Mitosis" in metadata(a, "GET", "http://169.254.169.254/name", headers))
        got = metadata(a, "GET", "/name", headers)
        check("plain metadata", "Mitosis" in got, got)
        got = metadata(a, "GET", "/nested", headers + "Accept: application/json\\r\\n")
        check("JSON metadata", '{"key":"value"}' in got, got)
        if version == "V1":
            a.run("ip addr add 10.0.2.16/24 dev eth0")
            got = a.run("(printf 'GET /name HTTP/1.1\\r\\n'; sleep 1; printf 'Host: m\\r\\n\\r\\n') | nc -w 4 169.254.169.254 80 >/tmp/first & p=$!; sleep 0.3; ping -c1 -W1 -I 10.0.2.16 10.0.2.2 && echo second-ok; wait $p; cat /tmp/first")
            check("second source IP preserves open TCP", "Mitosis" in got and "second-ok" in got, got)
            check("V1 allows invalid token", "Mitosis" in metadata(a, "GET", "/name", "X-metadata-token: bogus\\r\\n"))
            a.good("V1 metrics", "PUT", "/actions", {"action_type":"FlushMetrics"})
            counters = json.loads(open(f"{work}/V1.metrics").readlines()[-1])["mmds"]
            check("V1 token counters", counters["rx_invalid_token"] == 1 and counters["rx_no_token"] >= 2, counters)
            a.run("sync")
            a.p.kill()
            a.p.wait()
            continue
        a.refuses("bad limiter", "missing field", "PATCH", "/drives/data", {"drive_id":"data", "rate_limiter":{"ops":{"size":1}}})
        a.good("replace and limit", "PATCH", "/drives/data", {"drive_id":"data", "path_on_host":"new.img", "rate_limiter":{"bandwidth":{"size":104858, "refill_time":100}}})
        a.good("network limiter", "PATCH", "/network-interfaces/eth0", {"iface_id":"eth0", "rx_rate_limiter":{"ops":{"size":100, "refill_time":1000}}})
        got = a.run("sleep 1; cat /sys/block/vdb/size")
        check("capacity", "16384" in got, got)
        start = time.monotonic()
        got = a.run("dd if=/dev/vdb of=/dev/null bs=65536 count=64", 12)
        elapsed = time.monotonic() - start
        print(f"disk {4/elapsed:.3f} MiB/s in {elapsed:.3f}s")
        check("1 MiB/s over four seconds", "64+0 records" in got and .85 <= 4/elapsed <= 1.15, (elapsed, got))
        a.good("payload", "PATCH", "/mmds", {"bulk":"b"*32768})
        a.refuses("missing interface", "Device not found", "PATCH", "/network-interfaces/none", {"iface_id":"none", "rx_rate_limiter":{}})
        a.good("limit guest receive bandwidth", "PATCH", "/network-interfaces/eth0", {"iface_id":"eth0", "rx_rate_limiter":{"bandwidth":{"size":1024,"refill_time":125}}})
        start = time.monotonic()
        got = a.run(f"printf 'GET /bulk HTTP/1.1\\r\\nHost: 169.254.169.254\\r\\n{headers}\\r\\n' | nc -w 8 169.254.169.254 80 | wc -c", 14)
        elapsed = time.monotonic() - start
        print(f"network {32/elapsed:.3f} KiB/s in {elapsed:.3f}s")
        # A long command may wrap across several lines of console echo.
        count = got.strip().splitlines()[-1].strip() if got.strip() else ""
        check("8 KiB/s over four seconds", count.isdigit() and 32768 <= int(count) <= 33000 and .85 <= 4/elapsed <= 1.15, (elapsed, count))
        a.good("metrics flush", "PUT", "/actions", {"action_type":"FlushMetrics"})
        metrics = json.loads(open(f"{work}/V2.metrics").readlines()[-1])
        check("metrics identity", metrics["id"] == "anonymous-instance" and metrics["properties"] == {"suite":"devices"})
        check("MMIO and disk counters", metrics["vcpu"]["exit_mmio_write"] > 0 and metrics["block_data"]["read_bytes"] >= 4 << 20 and metrics["block"]["update_count"] == 1, metrics["block_data"])
        check("network and MMDS counters", metrics["net_eth0"]["rx_bytes_count"] > 32768 and metrics["mmds"]["rx_no_token"] > 0 and metrics["mmds"]["tx_bytes"] >= 32768, metrics["mmds"])
        a.good("pause", "PATCH", "/vm", {"state":"Paused"})
        a.good("save", "PUT", "/snapshot/create", {"snapshot_path":"snap", "mem_file_path":"mem"})
        b = Vm("restored")
        b.good("restore", "PUT", "/snapshot/load", {"snapshot_path":"snap", "mem_file_path":"mem", "resume_vm":True})
        cfg = b.ask("GET", "/vm/config")[1]
        check("restored devices", cfg["mmds-config"]["version"] == "V2" and cfg["drives"][1]["path_on_host"] == "new.img" and cfg["network-interfaces"][0]["rx_rate_limiter"]["ops"]["size"] == 100 and cfg["entropy"] is not None, cfg)
        check("old token invalid", "401" in metadata(b, "GET", "/name", headers))
finally:
    for p in started:
        if p.poll() is None: p.kill()
        p.wait()
    shutil.rmtree(work)
sys.exit(fc_client.bad > 0)
