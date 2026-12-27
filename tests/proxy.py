#!/usr/bin/env python3
"""Attacks the proxy between E2B's clients and a sandbox, from both sides: a guest that says whatever suits it and writes
down all it hears, and clients that speak HTTP badly. Needs out/disk from guest/disk.sh. No internet."""
import base64, hashlib, http.client, json, os, signal, socket, struct, subprocess, sys, tempfile, threading, time, shutil, traceback
ROOT = os.environ.get("ROOT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(ROOT); sys.path.insert(0, "clients"); sys.dont_write_bytecode = True
from mitosis import Mitosis
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
bad = 0
def check(what, ok, got=""):
    global bad
    print("ok   " if ok else "FAIL ", what, "" if ok else repr(got)[:300], flush=True); bad |= not ok
work = tempfile.mkdtemp(dir="out"); state = work + "/s"; PORT = int(os.environ.get("PORT", 20950))
server = subprocess.Popen(["./out/mitosis", "serve", state, "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk", "--e2b", str(PORT)],
    stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
line = server.stderr.readline()
if "serving" not in line: sys.exit(line)
# The guest does what the path of a request tells it: "w" writes, "d" waits, "n" waits for that many bytes, "e" ends.
GUEST = r"""
const fs = require('fs')
require('net').createServer({allowHalfOpen: true}, c => {
  let got = Buffer.alloc(0), begun = false
  c.on('error', () => {})
  c.on('data', async d => {
    fs.appendFileSync('/tmp/seen', d); got = Buffer.concat([got, d])
    const at = got.indexOf('\r\n\r\n')
    if (begun || at < 0) return
    begun = true
    for (const [what, arg] of JSON.parse(Buffer.from(got.toString('latin1').split(' ')[1].slice(3), 'base64url'))) {
      if (what == 'w') c.write(Buffer.from(arg, 'latin1'))
      if (what == 'W') c.write(Buffer.alloc(arg, 'z'))
      if (what == 'd') await new Promise(r => setTimeout(r, arg))
      if (what == 'n') while (got.length - at - 4 < arg) await new Promise(r => setTimeout(r, 5))
      if (what == 'x') c.on('data', d => c.write(d))
      if (what == 'e') c.end()
    }
  })
}).listen(8080)
"""
try:
    api = Mitosis(state + "/api.sock"); key = open(state + "/token").read().strip()
    def e2b(method, path, body=None, headers={}):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20); c.request(method, path, json.dumps(body) if body is not None else None, {"X-API-Key": key, **headers})
        r = c.getresponse(); text = r.read(); return r.status, json.loads(text) if text else None
    box = e2b("POST", "/sandboxes", {"timeout": 600})[1]; id, inner = box["sandboxID"], box["envdAccessToken"]
    other = e2b("POST", "/sandboxes", {"timeout": 600})[1]
    m = next(x for x in api.machines() if x.id == id)
    m.write("/root/guest.js", GUEST.encode()); m.sh("node /root/guest.js >/root/log 2>&1 &")
    while "1F90" not in m.sh("cat /proc/net/tcp /proc/net/tcp6").stdout: time.sleep(0.05)
    def seen():
        """What the guest has heard since the last call."""
        time.sleep(0.15); return m.sh("cat /tmp/seen; : > /tmp/seen").stdout
    def plan(*steps): return "/p/" + base64.urlsafe_b64encode(json.dumps(steps).encode()).decode().rstrip("=")
    def reply(body="ok", more="", status="200 OK"): return ["w", f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n{more}\r\n{body}"]
    ROUTES = {"by header": f"Host: 127.0.0.1:{PORT}\r\nE2b-Sandbox-Id: {id}\r\nE2b-Sandbox-Port: 8080\r\n", "by name": f"Host: 8080-{id}.localhost:{PORT}\r\n"}
    def ask(steps, route="by header", more="", method="GET", body=b""):
        return f"{method} {plan(*steps)} HTTP/1.1\r\n{ROUTES[route]}{more}\r\n".encode() + body
    WAIT = float(os.environ.get("WAIT", 20))
    def talk(*says, wait=WAIT, half=False):
        """Sends each of `says`, bytes or seconds to wait, and returns all that comes until the server closes, and how long that took."""
        with socket.create_connection(("127.0.0.1", PORT), timeout=wait) as s:
            t = time.time(); out = b""
            try:
                for x in says: time.sleep(x) if isinstance(x, float) else s.sendall(x)
                if half: s.shutdown(socket.SHUT_WR)
            except OSError: pass
            try:
                while d := s.recv(65536): out += d
            except socket.timeout: return out, None
            except OSError as e: return out + b" RESET", time.time() - t
            return out, time.time() - t
    def status(b): return int(b[9:12]) if b.startswith(b"HTTP/1.1 ") and b[9:12].isdigit() else 0
    with open(state + "/proxy-write-ms", "w") as limit: limit.write("2500")
    seen()
    for version in [b"HTTP/1.xyz", b"HTTP/1.2", b"HTTP/1.10", b"HTTP/1.0"]:
        a, t = talk(ask([reply()]).replace(b"HTTP/1.1", version))
        check(f"request version {version}", status(a) == (200 if version == b"HTTP/1.0" else 400), a)
    for line in ["HTTP/1.x 200", "HTTP/1.2 200", "HTTP/1.1 999", "HTTP/1.1 600", "HTTP/1.0 599"]:
        a, t = talk(ask([["w", line + " test\r\nContent-Length: 0\r\n\r\n"]]))
        check(f"response {line}", status(a) == (599 if line.endswith("599") else 502), a)
    partial = ask([["n", 4], reply()], more="Content-Length: 4\r\n", method="POST", body=b"a")
    a, t = talk(partial, wait=5)
    check("silent partial upload expires", t is not None and 2 <= t < 5 and not a, (a, t))
    a, t = talk(partial, 1.1, b"b", 1.1, b"c", 1.1, b"d")
    check("a progressing upload stays open", a.endswith(b"ok"), a)
    seen()
    for route in ROUTES:
        token = other["envdAccessToken"]
        a, t = talk(ask([reply(more="X-A: hide\r\nConnection: X-a, Content-Length\r\nConnection: x-B\r\nX-B: hide\r\nX-C: keep\r\n")], route,
            f"Authorization: Bearer {inner}\r\nX-Key: ({token})\r\nX-A: hide\r\nConnection: X-a\r\nConnection: x-B\r\nX-B: hide\r\nX-C: keep\r\n"))
        h = seen()
        check(f"{route}: embedded sandbox keys stay here", inner not in h and token not in h and "keep" in h)
        check(f"{route}: connection options in both directions", "hide" not in h and b"hide" not in a and b"keep" in a and b"Content-Length: 2" in a and a.endswith(b"ok"), a)
        a, t = talk(ask([["d", 400], reply()], route), half=True)
        check(f"{route}: complete half-close", a.endswith(b"ok"), a)
        a, t = talk(ask([["d", 3000], reply()], route, "Content-Length: 2\r\n", "POST", b"x"), half=True, wait=2)
        check(f"{route}: incomplete half-close", t is not None and not a, (a, t))
    offer = "Connection: keep-alive, uPgRaDe\r\nUpgrade: websocket\r\n"
    accept = "Connection: UpGrade\r\nUpgrade: WebSocket\r\n"
    for request, response, expected in [
        (offer, accept, 101), ("Upgrade: websocket\r\n", accept, 502),
        (offer, "Connection: Upgrade\r\n", 502), (offer, "Upgrade: websocket\r\n", 502),
        (offer, accept.replace("WebSocket", "other"), 502)]:
        a, t = talk(ask([["w", "HTTP/1.1 101 Switching Protocols\r\n" + response + "\r\njoined"], ["e", 0]], "by name", request), wait=2)
        check(f"upgrade {request!r} {response!r}", status(a) == expected and (b"joined" in a) == (expected == 101), a)
    with socket.socket() as stalled:
        stalled.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        stalled.settimeout(8); stalled.connect(("127.0.0.1", PORT))
        size = 8_000_000
        stalled.sendall(ask([["w", f"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\n\r\n"], ["W", size], ["e", 0]]))
        first = stalled.recv(4096)
        time.sleep(4)
        total = len(first)
        try:
            while d := stalled.recv(65536): total += len(d)
        except ConnectionResetError: pass
        check("a stalled reader loses the rest", status(first) == 200 and total < size, total)
    with socket.socket() as reader:
        reader.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        reader.settimeout(8); reader.connect(("127.0.0.1", PORT))
        reader.sendall(ask([["w", f"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\n\r\n"], ["W", size], ["e", 0]]))
        stream = reader.makefile("rb")
        with stream:
            for _ in range(4):
                time.sleep(0.9)
                assert len(stream.read(1_000_000)) == 1_000_000
            check("each successful write buys more time", len(stream.read()) >= size - 4_000_000)
    seen()
    second = f"GET /sandboxes/SECOND HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nX-API-Key: {key}\r\n\r\n".encode()

    for route in ROUTES:
        # Requests that follow the first.
        a, t = talk(ask([reply()], route)); check(f"{route}: one request, answered and closed", a.startswith(b"HTTP/1.1 200") and a.endswith(b"\r\n\r\nok") and b"connection: close" in a.lower() and t is not None and t < 3, (a, t))
        check(f"{route}: the guest hears the request once", seen().count(" HTTP/1.1") == 1)
        a, t = talk(ask([["d", 300], reply()], route) + second); h = seen()
        check(f"{route}: a second request in the same packet stays here", "SECOND" not in h and key not in h and a.endswith(b"ok"), (a, h))
        a, t = talk(ask([["d", 600], reply()], route), 0.2, second); h = seen()
        check(f"{route}: a second request before the answer stays here", "SECOND" not in h and key not in h and a.endswith(b"ok"), (a, h))
        a, t = talk(ask([reply(more="Connection: keep-alive\r\n"), ["d", 1500], reply("late")], route), 0.5, second); h = seen()
        check(f"{route}: a second request after the answer stays here", "SECOND" not in h and key not in h and b"late" not in a, (a, h))
        for name, body in {"counted": b"Content-Length: 3\r\n\r\nabc", "in chunks": b"Transfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\n\r\n"}.items():
            a, t = talk(ask([["n", 3], reply()], route, method="POST")[:-2] + body + second); h = seen()
            check(f"{route}: nor does one that follows a body {name}", "SECOND" not in h and key not in h and "abc" in h and a.endswith(b"ok"), (a, h))
        # Lengths that can be read two ways.
        for what in "Content-Length: 3\r\nTransfer-Encoding: chunked", "Content-Length: 3\r\nContent-Length: 4", "Content-Length: 3\r\nContent-Length: 3", "Content-Length: +3", "Content-Length: 3, 3", "Content-Length: 0x3", "Content-Length: -1", \
            "Content-Length: 99999999999999999999999", "Content-Length:", "Content-Length : 3", "Transfer-Encoding: chunked\r\nTransfer-Encoding: chunked", "Transfer-Encoding: gzip, chunked", "Transfer-Encoding: xchunked", "Transfer-Encoding : chunked", " Content-Length: 3", \
            "X: a\nContent-Length: 3", "X: a\rContent-Length: 3", "X: a\0", "no colon", ": nameless", "a b: c", f"Host: 127.0.0.1:{PORT}":
            a, t = talk(ask([reply()], route, what + "\r\n", "POST", b"abc" + second)); h = seen()
            check(f"{route}: refused: {what!r}", status(a) in (400, 501) and h == "", (a, h))
        for what in b"g\r\n", b"+3\r\nabc\r\n", b"-1\r\n", b"3\r\nabcd\r\n0\r\n\r\n", b"11111111111111111\r\n", b"\r\n", b"3 \nabc\r\n":
            a, t = talk(ask([["d", 200], ["n", 100], reply()], route, "Transfer-Encoding: chunked\r\n", "POST", what), wait=5, half=True); h = seen()
            check(f"{route}: a chunk that begins {what!r} ends it", b"200 OK" not in a and t is not None and "0\r\n\r\n" not in h, (a, t, h))
        # Keys, however they are written.
        for what in f"X-API-Key: {key}", f"x-api-KEY: {key}\r\nX-Api-Key: {key}", f"X-API-Key:{key}\r\nConnection: x-api-key", f"X-Access-Token: {inner}", f"Authorization: Bearer {key}", f"X-Else: {key}":
            a, t = talk(ask([reply()], route, what + "\r\n")); h = seen()
            check(f"{route}: a key stays here: {what.replace(key, 'KEY').replace(inner, 'KEY')!r}", a.endswith(b"ok") and key not in h and inner not in h and h != "", (a, h))
        for what in f"X-API-Key:\r\n {key}", f"A: b\r\n X-API-Key: {key}", f"X-API-Key : {key}", f"A: b\nX-API-Key: {key}", f"A: b\rX-API-Key: {key}":
            a, t = talk(ask([reply()], route, what + "\r\n")); h = seen()
            check(f"{route}: a key in a malformed head goes nowhere: {what.replace(key, 'KEY')!r}", status(a) == 400 and h == "", (a, h))
        # What a guest may do to the answer.
        forged = "HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nforged"
        for name, steps in {
            "after its answer": [["w", "HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok" + forged]],
            "after an answer in chunks": [["w", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n" + forged]],
            "after an interim answer": [["w", "HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nConnection: keep-alive\r\nContent-Length: 2\r\n\r\nok" + forged]],
            "after an early hint": [["w", "HTTP/1.1 103 Early Hints\r\nLink: x\r\n\r\n"], ["d", 100], ["w", "HTTP/1.1 200 OK\r\nConnection: keep-alive\r\nContent-Length: 2\r\n\r\nok" + forged]],
            "after bare line feeds": [["w", "HTTP/1.1 200 OK\nConnection: keep-alive\nContent-Length: 2\n\nok" + forged]],
            "after no content": [["w", "HTTP/1.1 204 No Content\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n" + forged]],
            "after nothing changed": [["w", "HTTP/1.1 304 Not Modified\r\nConnection: keep-alive\r\n\r\n" + forged]],
        }.items():
            a, t = talk(ask(steps, route)); h = a.lower()
            check(f"{route}: a forged answer {name} goes nowhere", b"forged" not in h and h.count(b"connection:") == h.count(b"http/1.1") == 1 and b"connection: close" in h and b"keep-alive" not in h and b"\n" not in h.replace(b"\r\n", b"") and t is not None and t < 3, (a, t))
        for name, text in {"two lengths": "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nContent-Length: 50\r\n\r\nok" + forged, "no HTTP": "SSH-2.0-x\r\n\r\n", "a switch that nobody asked for": "HTTP/1.1 101 Switching Protocols\r\nUpgrade: x\r\nConnection: Upgrade\r\n\r\n" + forged,
            "a signed length": "HTTP/1.1 200 OK\r\nContent-Length: +2\r\n\r\nok" + forged, "a return in a header": "HTTP/1.1 200 OK\r\nA: b\rConnection: keep-alive\r\nContent-Length: 2\r\n\r\nok", "an odd status": "HTTP/1.1 2x0 OK\r\n\r\n"}.items():
            a, t = talk(ask([["w", text]], route)); check(f"{route}: an answer with {name} is a 502", status(a) == 502 and b"forged" not in a and t is not None, (a, t))
        a, t = talk(ask([["w", "HTTP/1.1 200 OK\r\nX: "], ["W", 100000]], route), wait=5); check(f"{route}: an endless head is a 502", status(a) == 502, (a, t))
        a, t = talk(ask([["e", 0]], route), wait=5); check(f"{route}: no answer is a 502", status(a) == 502, (a, t))
        # One client connection, used again as libraries do: whatever the guest left in it must not answer for the server.
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        lines = dict(x.split(": ") for x in ROUTES[route].strip().split("\r\n"))
        for steps in [[["w", "HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nConnection: keep-alive\r\nContent-Length: 2\r\n\r\nok"], ["d", 200], ["w", forged], ["w", forged]],
                      [["w", "HTTP/1.1 200 OK\nConnection: keep-alive\nContent-Length: 2\n\nok"], ["d", 200], ["w", forged + "\r\n\r\n"]]]:
            try:
                c.request("GET", plan(*steps), headers={**lines, "X-API-Key": key}); first = c.getresponse().read(); time.sleep(0.5)
                c.request("GET", "/sandboxes", headers={"X-API-Key": key}); got = c.getresponse().read()
            except (OSError, http.client.HTTPException) as e: got = repr(e).encode()
            check(f"{route}: a pooled connection is not poisoned", first == b"ok" and id.encode() in got, (first, got)); c.close()
        check(f"{route}: and the guest learns no key by it", key not in (h := seen()) and "/sandboxes" not in h, h)
        # What honest programs do must still work.
        big = os.urandom(300_000)
        a, t = talk(ask([["n", len(big)], reply()], route, f"Content-Length: {len(big)}\r\nExpect: 100-continue\r\n", "POST"), 0.3, big)
        check(f"{route}: a client may wait for permission to go on", a.startswith(b"HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200") and a.endswith(b"ok"), (a, t)); seen()
        # Early answer
        a, t = talk(ask([reply("too large", status="413 Too Large")], route, "Content-Length: 30000000\r\n", "POST", b"q" * 6_000_000), wait=15)
        check(f"{route}: an answer that comes before the body does arrives", status(a) == 413 and a.endswith(b"too large"), (a[-200:], t))
        # The guest is slow to write down what it got of that.
        while len(seen()) > 0: pass
        a, t = talk(ask([["w", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n"], ["n", 8], ["w", "1\r\nb\r\n0\r\n\r\n"]], route, "Transfer-Encoding: chunked\r\n", "POST", b"1\r\nx\r\n"), 0.5, b"1\r\ny\r\n0\r\n\r\n")
        h = seen(); check(f"{route}: both sides may talk at once", a.endswith(b"b\r\n0\r\n\r\n") and "1\r\nx\r\n1\r\ny\r\n0\r\n\r\n" in h, (a, h[:60], h[-150:]))
        a, t = talk(ask([["d", 12000], reply("late")], route)); check(f"{route}: a guest may take 12 seconds to answer", a.endswith(b"late"), (a, t))
        if route == "by name":
            a, t = talk(ask([["d", 12000], reply("late")], route), half=True); check(f"{route}: a client that is done sending gets a late answer", a.endswith(b"late"), (a, t))
            a, t = talk(ask([["w", "HTTP/1.1 200 OK\r\n\r\n"]] + [["d", 1100], ["w", "."]] * 12 + [["e", 0]], route), half=True); check(f"{route}: and a slow one", a.count(b".") >= 13, (a, t))
        a, t = talk(f"HEAD {plan(['w', 'HTTP/1.1 200 OK' + chr(13) + chr(10) + 'Content-Length: 500' + chr(13) + chr(10) * 1 + chr(13) + chr(10)])} HTTP/1.1\r\n{ROUTES[route]}\r\n".encode())
        check(f"{route}: HEAD has a length and no body", b"Content-Length: 500" in a and a.endswith(b"\r\n\r\n") and t is not None and t < 3, (a, t))
        a, t = talk(ask([["w", "HTTP/1.0 200 OK\n\nplain"], ["e", 0]], route)); check(f"{route}: a simple server's answer without a length", status(a) == 200 and a.endswith(b"plain"), a)
        seen()
        # A client that leaves gives its place back.
        s = socket.create_connection(("127.0.0.1", PORT)); s.sendall(ask([["d", 600000]], route)); time.sleep(0.2); s.close(); seen()

    # An application's own keys are its own business when it is addressed by name.
    a, t = talk(ask([reply()], "by name", "X-API-Key: app-key-1\r\nX-Access-Token: app-token\r\n")); h = seen(); check("an application in the sandbox can have keys of its own", "app-key-1" in h and "app-token" in h, h)
    # WebSockets and the like.
    up = "Connection: keep-alive, Upgrade\r\nUpgrade: websocket\r\n"; switch = ["w", "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\nhi"]
    a, t = talk(ask([switch, ["x", 0]], "by name", up + f"X-API-Key: {key}\r\n"), 0.5, b"one", 0.3, b"two", 0.3, half=False, wait=2); h = seen()
    check("a connection can switch to another protocol", a.endswith(b"\r\n\r\nhionetwo") and b"upgrade: websocket" in a.lower() and "Upgrade: websocket" in h and key not in h, (a, h))
    a, t = talk(ask([["d", 300], reply("no")], "by name", up) + second); h = seen(); check("but nothing follows until the guest has agreed", a.endswith(b"no") and "SECOND" not in h and t is not None, (a, h))
    a, t = talk(ask([switch], "by header", up), wait=5); h = seen(); check("the SDK's connections never switch", status(a) == 502 and "pgrade" not in h, (a, h))
    data = os.urandom(8_000_000)
    s = socket.create_connection(("127.0.0.1", PORT), timeout=20); s.sendall(ask([switch, ["x", 0]], "by name", up)); f = s.makefile("rb")
    while f.readline() != b"\r\n": pass
    f.read(2); w = threading.Thread(target=s.sendall, args=(data,)); w.start(); time.sleep(1.5); check("8 MB go both ways at once, to a slow reader", f.read(len(data)) == data); w.join(); s.close(); m.sh(": > /tmp/seen")
    # Whom a request is for.
    def host(h, more="", path="/sandboxes"): return status(talk(f"GET {path} HTTP/1.1\r\nHost: {h}\r\nX-API-Key: {key}\r\n{more}\r\n".encode(), wait=5)[0])
    for h in f"127.0.0.1:{PORT}", f"localhost:{PORT}", "localhost", f"LOCALHOST:{PORT}", f"localhost.:{PORT}", "127.0.0.1:4000": check(f"Host {h} is this server", host(h) == 200, host(h))
    for h in "", "example.com", f"127.0.0.1.example.com:{PORT}", f"8080-{id}.example.com:{PORT}", f"x.8080-{id}.localhost:{PORT}", f"8080-{id}.localhost.example.com", f"8080-{id}:{PORT}", "localhost:x", "localhost:80:80", f"x@localhost:{PORT}": check(f"Host {h!r} is refused", host(h) == 400, host(h))
    ok = plan(reply())
    for h in f"8080-{id}.localhost", f"8080-{id}.LOCALHOST:{PORT}", f"8080-{id}.localhost.:{PORT}", f"8080-{id}.localhost:4000", f"08080-{id}.localhost": check(f"Host {h.replace(id, 'ID')} is the sandbox", host(h, path=ok) == 200, host(h, path=ok))
    for h in f"0-{id}.localhost", f"65536-{id}.localhost", f"777-{id}.localhost", f"-{id}.localhost", f"+8080-{id}.localhost", f"8080 -{id}.localhost", f"8080-..%2f{id}.localhost", f"777-{id}.localhost", f"66313-{id}.localhost": check(f"Host {h.replace(id, 'ID')} is refused", host(h, path=ok) in (400, 502), host(h, path=ok))
    check("no Host at all is refused", status(talk(b"GET /sandboxes HTTP/1.1\r\n\r\n")[0]) == 400)
    check("a whole address in the request line is refused", status(talk(f"GET http://8080-{id}.localhost:{PORT}/ HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\n\r\n".encode())[0]) == 400)
    seen()
    for what in f"E2b-Sandbox-Id: {other['sandboxID']}\r\nE2b-Sandbox-Port: 8080\r\n", f"E2b-Sandbox-Id: {id}\r\nE2b-Sandbox-Port: 8081\r\n", f"E2b-Sandbox-Id: {id}\r\nE2b-Sandbox-Id: {id}\r\n", f"E2b-Sandbox-Id: {id}\r\nE2b-Sandbox-Port: x\r\n", f"E2b-Sandbox-Port: 8080\r\nE2b-Sandbox-Port: 8081\r\nE2b-Sandbox-Id: {id}\r\n":
        a = talk(f"GET {ok} HTTP/1.1\r\n{ROUTES['by name']}{what}\r\n".encode(), wait=5)[0]; check(f"two answers to where are refused: {what.replace(id, 'ID')!r}", status(a) == 400 and seen() == "", a)
    # The inside of a sandbox, under its name.
    run = b"POST /filesystem.Filesystem/ListDir HTTP/1.1\r\nContent-Type: application/json\r\nContent-Length: 13\r\n\r\n{\"path\":\"/\"} "
    for path in "/health", "/health/../files?path=/etc/passwd", "/files?path=/etc/passwd", "//files?path=/etc/passwd", "/health%2f../files?path=/etc/passwd":
        a, t = talk(f"GET {path} HTTP/1.1\r\nHost: 49983-{id}.localhost:{PORT}\r\nConnection: Upgrade\r\nUpgrade: x\r\n\r\n".encode() + run, 0.3, run, wait=5)
        check(f"the agent does nothing without its key: {path}", a.count(b"HTTP/1.1") == 1 and b"root:" not in a and b"entries" not in a, a)
    check("and the server's own calls are not there", host(f"8080-{id}.localhost", path=ok) == 200 and status(talk(f"GET /sandboxes HTTP/1.1\r\nHost: 49983-{id}.localhost\r\nX-API-Key: {key}\r\n\r\n".encode())[0]) == 401)
    check("a paused sandbox does not answer", e2b("POST", f"/sandboxes/{id}/pause", {})[0] == 204 and status(talk(ask([reply()]))[0]) == 502 and e2b("POST", f"/sandboxes/{id}/connect", {"timeout": 600})[0] == 201 and status(talk(ask([reply()]))[0]) == 200)
    # A sandbox that is too busy to open the connection at once. Its agent stands still for 12 seconds.
    agent = m.sh("ps -o pid,ppid,comm | awk '$2 == 1 && /agent/ {print $1}'").stdout.strip()
    m.sh(f"setsid sh -c 'sleep 0.3; kill -STOP {agent}; sleep 12; kill -CONT {agent}' >/dev/null 2>&1 </dev/null &"); time.sleep(1)
    a, t = talk(ask([reply("late")]), wait=30); check("a sandbox may take 12 seconds to open a connection", agent.isdigit() and a.endswith(b"late") and t is not None and t > 8, (agent, a, t))
    a, t = talk(f"GET / HTTP/1.1\r\nHost: 8099-{id}.localhost\r\n\r\n".encode()); check("and a port that nobody listens on is said to be closed at once", status(a) == 502 and b"port is not open: 8099" in a and t is not None and t < 5, (a, t))
    # Many at once: streams that stay open must not lock anyone out.
    # One machine takes about 400 connections, so there are four.
    many = int(os.environ.get("MANY", 400)); held = []; boxes = [id] + [x["sandbox"]["sandboxID"] for x in e2b("POST", f"/sandboxes/{id}/fork", {"count": 3, "timeout": 600})[1]]
    for i in range(many): s = socket.create_connection(("127.0.0.1", PORT), timeout=20); s.sendall(ask([["w", "HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n"], ["d", 600000]]).replace(id.encode(), boxes[i % 4].encode())); held.append(s)
    good = 0
    for s in held:
        try: good += b"200 OK" in s.recv(4096)
        except OSError: pass
    kids = subprocess.run(["pgrep", "-P", str(server.pid)], capture_output=True, text=True).stdout.split()
    rss = subprocess.run(["ps", "-o", "rss=", "-p", ",".join(kids)], capture_output=True, text=True).stdout.split() if kids else [0]
    print(f"      {good} of {many} streams open, {len(kids)} processes, {sum(map(int, rss)) // 1024 // max(1, len(kids))} MB resident each, shared pages included")
    check(f"{many} streams at once, and the server still answers", good == many and e2b("GET", "/sandboxes")[0] == 200)
    for s in held: s.close()
    server.kill(); server.wait()
except Exception: traceback.print_exc(); bad = 1
finally:
    server.kill(); server.wait()
    for p in subprocess.run(["pgrep", "-f", state], capture_output=True, text=True).stdout.split():
        try: os.kill(int(p), signal.SIGKILL)
        except ProcessLookupError: pass
    shutil.rmtree(work, ignore_errors=True)
print("FAILED" if bad else "all good"); sys.exit(bad)
