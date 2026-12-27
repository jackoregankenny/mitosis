"""Runs Python for `run_code` of E2B's code interpreter packages, inside a sandbox, on the port where they expect it.

It needs Python's standard library only. It is not Jupyter: a context is a Python process that keeps its variables, the last
expression is the result, and output comes line by line. There are no other languages, no %magic but %pip, and no charts.
examples/code_interpreter.py puts it into a template."""
import json, os, select, signal, socket, subprocess, sys, threading, time, uuid

def worker():
    """One context. Reads a line of JSON for each piece of code, and answers with lines of the clients' format."""
    import array, ast, asyncio, base64, codecs, fcntl, inspect, re, termios, traceback
    asks, out = os.fdopen(os.dup(0), "r"), os.fdopen(os.dup(1), "wb", 0)
    lock = threading.Lock()
    def tell(kind, run=None, **what):
        frame = json.dumps({"run": run or ask["run"], "type": kind, **what}).encode() + b"\n"
        with lock:
            while frame: frame = frame[out.write(frame):]
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    # Give each run its own pipes. Output cannot write a control frame.
    def collect(name, fd, run, done):
        r, w = os.pipe()
        os.dup2(w, fd); os.close(w)
        def read():
            text = codecs.getincrementaldecoder("utf-8")("replace")
            try:
                remaining = None
                while remaining != 0:
                    if done.is_set() and remaining is None:
                        # A background child can keep writing. Drain only what is already here.
                        size = array.array("i", [0])
                        fcntl.ioctl(r, termios.FIONREAD, size)
                        remaining = size[0]
                        if not remaining: break
                    if not select.select([r], [], [], .02)[0]: continue
                    part = os.read(r, min(65536, remaining or 65536))
                    if not part: break
                    if remaining is not None: remaining -= len(part)
                    if said := text.decode(part): tell(name, run, text=said, timestamp=time.time_ns())
                if tail := text.decode(b"", final=True): tell(name, run, text=tail, timestamp=time.time_ns())
            finally: os.close(r)
        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        return thread
    sys.stdout.reconfigure(line_buffering=True); sys.stderr.reconfigure(line_buffering=True)
    def shell(command): return subprocess.run(command, shell=True).returncode
    scope = {"__name__": "__main__", "__builtins__": __builtins__, "__shell": shell}
    names = {"html": "_repr_html_", "markdown": "_repr_markdown_", "svg": "_repr_svg_", "png": "_repr_png_", "jpeg": "_repr_jpeg_", "latex": "_repr_latex_", "json": "_repr_json_"}
    def show(value, main=False):
        forms = {"text": repr(value)}
        for form, method in names.items():
            f = None if isinstance(value, type) else getattr(value, method, None)
            try: got = f() if callable(f) else None
            except Exception: got = None
            if isinstance(got, bytes): got = base64.b64encode(got).decode()
            if got is not None: forms[form] = got
        sys.stdout.flush(); tell("result", is_main_result=main, **forms)
    scope["display"] = lambda *values: [show(v) for v in values] and None
    def parse(code):
        try: return ast.parse(code)
        except SyntaxError:
            # Notebooks have lines for the shell. Try to read them as such only if this is not Python.
            def line(m): return f"{m[1]}__shell({(sys.executable + ' -m pip ' + m[3] if m[2] == '%pip' else m[3])!r})"
            changed = re.sub(r"(?m)^([ \t]*)(!|%pip)[ \t]*(.*)$", line, code)
            if changed == code: raise
            return ast.parse(changed)
    loop, count = asyncio.new_event_loop(), 0
    def run(tree, mode):
        r = eval(compile(tree, "<code>", mode, ast.PyCF_ALLOW_TOP_LEVEL_AWAIT), scope)
        return loop.run_until_complete(r) if inspect.iscoroutine(r) and mode == "exec" else r
    for ask in asks:
        ask, count = json.loads(ask), count + 1
        done = threading.Event()
        readers = [collect(name, fd, ask["run"], done) for name, fd in (("stdout", 1), ("stderr", 2))]
        before = {k: os.environ.get(k) for k in ask["env"]}
        os.environ.update(ask["env"])
        try:
            tree = parse(ask["code"])
            last = tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
            run(tree, "exec")
            if last:
                # Assigned, so that it may use `await`.
                name = ast.Name("__last", ast.Store()); ast.copy_location(name, last)
                run(ast.Module([ast.copy_location(ast.Assign([name], last.value), last)], []), "exec")
                value = scope.pop("__last")
                if value is not None: scope["_"] = value; show(value, True)
        except BaseException as e:
            # The first frame is in this file.
            frames = e.__traceback__
            while frames and frames.tb_frame.f_code.co_filename == __file__: frames = frames.tb_next
            tell("error", name=type(e).__name__, value=str(e), traceback="".join(traceback.format_exception(type(e), e, frames)))
        for k, v in before.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        sys.stdout.flush(); sys.stderr.flush()
        done.set()
        for reader in readers: reader.join()
        tell("number_of_executions", execution_count=count)
        tell("end_of_execution")

if sys.argv[1:] == ["worker"]: worker(); sys.exit()

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Context:
    def __init__(self, cwd):
        self.id, self.cwd, self.lock = str(uuid.uuid4()), cwd, threading.Lock()
        self.deleted = threading.Event()
        self.slots = threading.BoundedSemaphore(5)
        self.start()
    def start(self):
        self.p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=self.cwd, start_new_session=True)
    def end(self):
        try: os.killpg(self.p.pid, 9)
        except ProcessLookupError: pass
        self.p.wait()
        self.p.stdin.close(); self.p.stdout.close()
    def shown(self): return {"id": self.id, "language": "python", "cwd": self.cwd}

HOME, everything = os.path.expanduser("~"), {}
default = Context(HOME)
registry = threading.Lock()
MAX_CONTEXTS = 8

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def answer(self, status, what):
        data = json.dumps(what).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def body(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            data = b""
            while n := int(self.rfile.readline().split(b";")[0], 16): data += self.rfile.read(n); self.rfile.readline()
            self.rfile.readline()
        else: data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        return json.loads(data or b"{}")
    def do_GET(self):
        if self.path == "/contexts":
            with registry: items = [c.shown() for c in [default, *everything.values()]]
            self.answer(200, items)
        else: self.answer(200 if self.path == "/health" else 404, "")
    def do_DELETE(self):
        with registry:
            c = everything.get(self.path.split("/")[-1])
            if c and not c.deleted.is_set(): c.deleted.set()
            else: c = None
        if not c: return self.answer(404, "Context not found")
        with c.lock: c.end()
        with registry: del everything[c.id]
        self.answer(200, "")
    def do_POST(self):
        ask, path = self.body(), self.path.split("/")
        language = (ask.get("language") or "python").lower()
        if language != "python": return self.answer(400, f"Mitosis runs Python only here, not {language}")
        if path[1:] == ["contexts"]:
            cwd = ask.get("cwd") or HOME
            if not os.path.isdir(cwd): return self.answer(400, f"there is no folder {cwd}")
            with registry:
                c = Context(cwd) if len(everything) + 1 < MAX_CONTEXTS else None
                if c: everything[c.id] = c
            if not c: return self.answer(429, "Python context limit reached")
            return self.answer(200, c.shown())
        restart = path[1] == "contexts" and path[3:] == ["restart"]
        if not restart and path[1:] != ["execute"]: return self.answer(404, "")
        key = path[2] if restart else ask.get("context_id")
        with registry: c = default if key in (None, default.id) else everything.get(key)
        if not c or c.deleted.is_set(): return self.answer(404, "Context not found")
        if not c.slots.acquire(False): return self.answer(429, "Python context busy, queue full")
        try:
            while not c.lock.acquire(timeout=.05):
                if self.gone(): return
                if c.deleted.is_set(): return self.answer(404, "Context not found")
            try:
                if c.deleted.is_set(): return self.answer(404, "Context not found")
                if self.gone(): return
                if restart or c.p.poll() is not None:
                    c.end(); c.start()
                if restart: return self.answer(200, "")
                self.execute(c, ask)
            finally: c.lock.release()
        finally: c.slots.release()

    def gone(self):
        try: return bool(select.select([self.connection], [], [], 0)[0]) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError: return True

    def execute(self, c, ask):
        self.close_connection = True
        self.connection.settimeout(2)
        self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
        def send(frame):
            line = json.dumps(frame).encode() + b"\n"
            self.wfile.write(b"%x\r\n%s\r\n" % (len(line), line))
        p, run = c.p, uuid.uuid4().hex
        request = dict(run=run, code=ask.get("code", ""), env=ask.get("env_vars") or {})
        pending = memoryview(json.dumps(request).encode() + b"\n")
        os.set_blocking(p.stdin.fileno(), False)
        data, stopped, complete = bytearray(), None, False
        try:
            while not complete:
                if stopped is None and (c.deleted.is_set() or self.gone()):
                    stopped = time.monotonic()
                    if pending: break
                    os.killpg(p.pid, signal.SIGINT)
                if stopped is not None and time.monotonic() - stopped >= .5: break
                ready, writable, _ = select.select([p.stdout], [p.stdin] if pending else [], [], .05)
                if writable: pending = pending[os.write(p.stdin.fileno(), pending[:4096]):]
                if not ready: continue
                part = os.read(p.stdout.fileno(), 65536)
                if not part: break
                data.extend(part)
                while (at := data.find(b"\n")) >= 0:
                    frame = json.loads(data[:at]); del data[:at + 1]
                    if frame.pop("run") != run: continue
                    complete = frame["type"] == "end_of_execution"
                    if stopped is None: send(frame)
                    if complete: break
            if stopped is None:
                if not complete: send(dict(type="error", name="ContextEnded", value="the Python process ended", traceback=""))
                self.wfile.write(b"0\r\n\r\n")
        except OSError:
            self.close_connection = True
        finally:
            # DELETE owns the final reap once it has marked the context.
            if not complete and not c.deleted.is_set():
                c.end(); c.start()

class Server(ThreadingHTTPServer): daemon_threads, request_queue_size = True, 64
Server(("0.0.0.0", 49999), Handler).serve_forever()
