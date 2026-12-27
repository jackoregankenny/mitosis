"""A client for `mitosis serve`. Python's standard library is all it needs.

    from mitosis import Mitosis
    m = Mitosis("STATE/api.sock").create()
    m.run("echo", "hello").stdout
    m.write("/root/x.txt", b"data")
    copies = m.fork(20)

Saved machines (see SAVED.md):
    api.build("recipes/blender")
    m = api.create("blender", env={"KEY": "value"})
    m.snapshot("mine", env={"MODE": "test"}, cwd="/work")
"""
import stat, base64, http.client, json, os, socket, urllib.parse
from collections import namedtuple

Result = namedtuple("Result", "exit_code signal timed_out stdout stderr truncated")

class Error(Exception):
    def __init__(self, status, text):
        super().__init__(text); self.status = status

class _File(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost"); self.path = path
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.connect(self.path)

class Mitosis:
    def __init__(self, path=None, port=None, token=""):
        self.path, self.port, self.token = path, port, token
    def open(self, method, where, body=None):
        c = _File(self.path) if self.path else http.client.HTTPConnection("127.0.0.1", self.port)
        if isinstance(body, dict):
            if isinstance(body.get("env"), dict): body = {**body, "env": [f"{k}={v}" for k, v in body["env"].items()]}
            body = json.dumps(body)
        c.request(method, "/v1/" + where, body, {"Authorization": "Bearer " + self.token} if self.token else {})
        r = c.getresponse()
        if r.status >= 300:
            text = r.read().decode()
            raise Error(r.status, json.loads(text)["error"] if text.startswith("{") else text)
        return r
    def call(self, method, where, body=None):
        got = self.open(method, where, body).read()
        return json.loads(got) if got else None
    def create(self, snapshot="base", **options): return self.many(1, snapshot, **options)[0]
    def many(self, count, snapshot="base", **options):
        return [Machine(self, m) for m in self.call("POST", "machines", {"from": snapshot, "count": count, **options})["machines"]]
    def machines(self): return [Machine(self, m) for m in self.call("GET", "machines")["machines"]]
    def snapshots(self): return self.call("GET", "snapshots")["snapshots"]
    def delete_snapshot(self, name): self.call("DELETE", "snapshots/" + name)
    def build(self, folder, say=None, *, replace=False, from_="base", **options):
        """Use from_=NAME to allow a parent and replace=True to replace a saved machine."""
        root = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        def read(path):
            fd = os.dup(root)
            try:
                for part in path.split("/"):
                    if part in ("", ".."): raise ValueError(f"{path} is outside {folder}")
                    child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                    os.close(fd)
                    fd = child
                if not stat.S_ISREG(os.fstat(fd).st_mode): raise ValueError(f"{path} is not a regular file")
                with os.fdopen(fd, "rb", closefd=False) as f: return f.read()
            except OSError as e:
                raise ValueError(f"{path} is missing or outside {folder}") from e
            finally: os.close(fd)
        try:
            manifest = json.loads(read("recipe.json"))
            if "replace" in manifest: raise ValueError("a recipe has no 'replace'")
            recipe = {"name": os.path.basename(os.path.realpath(folder)), **manifest, **options}
            for g in recipe.get("files", []):
                if "from" in g: g["base64"] = base64.b64encode(read(g["from"])).decode()
        finally: os.close(root)
        query = urllib.parse.urlencode({"from": from_, "replace": "true" if replace else "false"})
        for line in self.open("POST", "build?" + query, recipe):
            line = json.loads(line)
            if "error" in line: raise Error(500, "\n".join(filter(None, (line["error"], line["output"]))))
            if "saved" in line: return line["saved"]
            if say: say(line)
        raise Error(500, "the server stopped before it was done")

class Machine:
    def __init__(self, api, info):
        self.api, self.info, self.id = api, info, info["id"]
    def _at(self, what=""): return f"machines/{self.id}" + what
    def port(self, guest): return next(p["host"] for p in self.info["ports"] if p["guest"] == guest)
    def look(self): self.info = self.api.call("GET", self._at()); return self.info
    def run(self, *cmd, **options): return Result(**self.api.call("POST", self._at("/exec"), {"cmd": cmd, **options}))
    def sh(self, script, **options): return self.run("sh", "-c", script, **options)
    def stream(self, *cmd, **options):
        """Yields {"stdout": ...} and {"stderr": ...} as they come, then {"exit_code": ...}."""
        with self.api.open("POST", self._at("/exec"), {"cmd": cmd, "stream": True, **options}) as response:
            for line in response: yield json.loads(line)
    def _file(self, path, **more): return self._at("/files?" + urllib.parse.urlencode({"path": path, **more}))
    def read(self, path): return self.api.open("GET", self._file(path)).read()
    def write(self, path, data, mode=0o644): self.api.call("PUT", self._file(path, mode=f"{mode:o}"), data)
    def pause(self): self.info = self.api.call("POST", self._at("/pause"))
    def resume(self): self.info = self.api.call("POST", self._at("/resume"))
    def snapshot(self, name="", **options): return self.api.call("POST", self._at("/snapshot"), {"name": name, **options})
    def fork(self, count=1, **options): return [Machine(self.api, m) for m in self.api.call("POST", self._at("/fork"), {"count": count, **options})["machines"]]
    def console(self): return self.api.open("GET", self._at("/console")).read().decode(errors="replace")
    def delete(self): self.api.call("DELETE", self._at())
