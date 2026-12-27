import os, time, signal
from pathlib import Path as P
import __main__ as g


def group_alive(pid):
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


def run(name):
    count = {"boots": 200, "cycles": 100, "load": 30}[name]
    summary = dict(requested=count, attempted=0, failures=0, leaks=0, first_error=None)
    started = time.monotonic()
    for n in range(count):
        if time.monotonic() - started > g.remaining - 1:
            break
        signal.alarm(max(1, min(35, int(g.remaining - (time.monotonic() - started)))))
        summary["attempted"] += 1
        try:
            if name == "boots":
                g.fresh()
                g.api("boot-source", dict(g.boot, initrd_path="../ram"))
                g.api("actions", g.start)
                g.read(b"INITRD_GATE")
                if g.p.wait(5) != 0:
                    raise ValueError("shutdown")
            elif name == "cycles":
                if not n or g.p is None:
                    g.begin()
                    g.guest("x=before")
                g.guest("x=cycle%d" % n)
                for f in ("Full", "Full.mem"):
                    P(f).unlink(missing_ok=True)
                g.save("Full")
                previous = g.p.pid
                g.fresh()
                if group_alive(previous):
                    summary["leaks"] += 1
                g.load("Full", 204)
                if g.guest('echo "$x"') != ["cycle%d" % n, 0]:
                    raise ValueError("memory")
            else:
                if not n or g.p is None:
                    g.begin(net=True)
                    g.guest(
                        "ip addr add 192.0.2.2/30 dev eth0; ip link set eth0 up; (while :; do dd if=/dev/zero of=/stress bs=4096 count=8 2>/dev/null; sync; echo x >>/ticks; sleep 0.05; done) & (while :; do ping -c1 -W1 192.0.2.1 >/dev/null && echo x >>/pings; sleep 0.08; done) &"
                    )
                    g.guest(
                        "while ! test -s /ticks || ! test -s /pings; do sleep 0.1; done"
                    )
                g.guest("a=$(wc -l </ticks); b=$(wc -l </pings)")
                before = len(list(P("/proc/%d/fd" % g.p.pid).iterdir()))
                g.pause()
                g.resume()
                if g.guest(
                    'sleep 0.4; test $(wc -l </ticks) -gt "$a" && test $(wc -l </pings) -gt "$b"'
                )[1]:
                    raise ValueError("load stalled")
                after = len(list(P("/proc/%d/fd" % g.p.pid).iterdir()))
                if after > before + 2:
                    summary["leaks"] += 1
        except Exception as e:
            summary["failures"] += 1
            if not summary["first_error"]:
                summary["first_error"] = f"iteration {n+1}: {e}"[:250]
            g.stop()
        finally:
            signal.alarm(0)
            if g.p and (name == "boots" or n + 1 == count):
                pid = g.p.pid
                if name == "boots" and group_alive(pid):
                    summary["leaks"] += 1
                g.stop()
                if group_alive(pid):
                    summary["leaks"] += 1
            g.trace.clear()
        if n % 10 == 0 or summary["failures"]:
            print(name, n + 1, summary["failures"], flush=True)
    g.remaining -= time.monotonic() - started
    g.trace.append(summary)
