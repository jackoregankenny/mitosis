"""Reject matching transcripts when the reference failed to demonstrate the effect."""

import json, sys
from pathlib import Path
import probes


def observed(c, t):
    last = t[-1]
    responses = [
        a
        for a in t
        if isinstance(a, list) and len(a) == 5 and a[0] in ("PUT", "PATCH", "GET")
    ]
    serial = [
        a for a in t if isinstance(a, list) and len(a) == 2 and isinstance(a[0], str)
    ]
    if c in ("launch-api", "launch-offline"):
        return t[-4:] == [["hello", 0], 0, True, True]
    if c in ("sdk", "firectl"):
        return t == ["ready", 0]
    if c == "args":
        return "gate.marker=42" in last[0]
    if c == "initrd":
        return last == 0
    if c in ("config-invalid", "config-missing"):
        return last[0] != 0 and last[1]
    if c == "config-all":
        return last[3]["network-interfaces"] and last[3]["drives"] and last[3]["vsock"]
    if c == "readonly":
        return t[-2][1] != 0 and last == "data\n"
    if c == "flush":
        return last == "flush\n" and t[-2][1] == 0
    if c == "rate":
        return last is True and t[-2][1] == 0
    if c == "net":
        return "gate\n" in t and last[1] == 0
    if c in ("two-nics", "three-nics", "ping", "clock", "override-net"):
        return all(s[1] == 0 for s in serial) and bool(serial)
    if c == "route":
        return last[1] != 0 and "unreachable" in last[0].lower()
    if c in ("token-required", "token-expired"):
        return last[0].endswith("401")
    if c == "scoped":
        return ["gate200", 0] in t and last[0] == "000"
    if c in ("paused", "resumed", "pause", "resume"):
        return any(
            a[1] == ""
            and a[3]["state"] == ("Paused" if c in ("paused", "pause") else "Running")
            for a in responses
        )
    if c == "snapshot":
        return t.count(["memory\ndisk", 0]) == 3
    if c == "uffd":
        return last == 0 and t[-2] == ["memory", 0]
    if c == "template":
        return last[1] == 0 and bool(last[0]) if serial else responses[-1][2] == 400
    if c in ("inflate", "deflate", "stats"):
        return [
            a[3]["actual_mib"] for a in responses if a[1] == "balloon/statistics"
        ] == {"inflate": [32], "deflate": [32, 0], "stats": [0]}[c]
    if c in ("hinting", "reporting"):
        return t[-2] is True and last[3]["free_page_" + c]
    if c == "entropy":
        return "virtio" in last[0] and last[0].endswith("32")
    if c in probes.areas["vsock"].split():
        return t[-2:] == ["guest\n", "host"]
    if c == "serial-limit":
        return t[-3] is True and last is True
    if c in ("metrics", "metrics-fifo"):
        return "uart" in last and "api_server" in last
    if c == "flush-metrics":
        return last is True
    if c in ("log", "log-fifo"):
        return last == [True] * 3
    if c.startswith("warning-"):
        return any(a[4].get("Deprecation") == "true" for a in responses)
    if c == "burst":
        return [a[3]["vcpu_count"] for a in responses if a[0] == "GET"] == [1, 2] * 6
    if c == "concurrent":
        return len(responses) == 33
    if c in probes.areas["jailer"].split():
        return t[-5:] == [True] * 5 and (
            c == "jailer"
            or t[-6]
            == {
                "netns": True,
                "daemon": True,
                "cg-limit": "536870912",
                "rlimit": ["512", "512"],
            }[c]
        )
    if c in ("boots", "cycles", "load"):
        return (
            last["attempted"] == last["requested"]
            and not last["failures"]
            and not last["leaks"]
        )
    if c in (
        "early-start",
        "early-pause",
        "zero",
        "missing",
        "repeat-start",
        "damaged",
    ):
        return last[2] == 400 and bool(last[3]["fault_message"])
    if c == "duplicate":
        return [r[2] for r in responses] == [204, 204]
    if c == "limit":
        return last[2] == 204
    if c == "kill":
        return last == -9
    if c in ("term", "interrupt", "leftover"):
        return t[-2] == {"term": -15, "interrupt": -2, "leftover": 0}[c]
    if c == "stale":
        return last == 1
    if c == "restart":
        return last[2] == 200
    expected = {
        "root": "root",
        "second": "data",
        "replace": "swap",
        "mac": "06:00:00:00:00:02",
        "V1": "gate200",
        "token-valid": "gate200",
        "update": "gate200\nupdated200",
        "memory": "memory",
        "disk-state": "disk",
        "override-drive": "swap",
        "resnapshot": "twice",
        "diff": "delta\ndisk",
        "chain": "delta2",
        "cpu1": "0",
        "cpu2": "0-1",
        "cpu4": "0-3",
        "cpu-config": "0",
        "hugepages": "booted",
        "input": "serial-42",
        "parent": "survivor",
    }
    return last == [expected[c], 0]


def check(doc):
    errors = []
    for row in doc["rows"]:
        c = row["case"]
        if row["result"] == "not run":
            errors.append(c + " not run")
            continue
        if doc["controls"].get(c) != "different":
            errors.append(c + " missed mutation")
        try:
            if not observed(c, row["theirs"]):
                errors.append(c + " missing reference effect")
        except (TypeError, KeyError, IndexError) as e:
            errors.append(c + " invalid evidence " + str(e))
    return errors


if __name__ == "__main__":
    report = json.loads(Path(sys.argv[1]).read_text())
    errors = check(report)
    print("Reference audit:", errors or "passed")
    sys.exit(bool(errors))
