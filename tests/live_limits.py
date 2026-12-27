"""Hostile exec streams on an isolated local control socket. No real guest or account."""
import http.server, json, os, socketserver, subprocess, tempfile, threading

def exercise(binary):
    with tempfile.TemporaryDirectory() as home:
        os.mkdir(home + "/live")
        record = dict(id="testvm", key="test", host="", moved=False, agent="stand-in",
                      folder=home, session="", new="", head="", tree="")
        with open(home + "/live/testvm.json", "w") as f: json.dump(record, f)
        class Reply(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Length", str(len(self.server.data)))
                self.end_headers()
                try: self.wfile.write(self.server.data)
                except (BrokenPipeError, ConnectionResetError): pass
        with socketserver.UnixStreamServer(home + "/api.sock", Reply) as server:
            piece = b'{"stdout":"' + b"x" * (1 << 20) + b'"}\n'
            tell = ["tell", "testvm", "test"]
            for data, args, expected in [
                (b"x" * (9 << 20), tell, b"command line too long"),
                (piece * 5, tell, b"command line too long"),
                (piece.replace(b"x", b" ") * 17 + b'{"stdout":"{}"}\n', ["move", "--back", "testvm"], b"the machine makes no sense"),
            ]:
                server.data = data + b'\n{"exit_code":0}\n'
                worker = threading.Thread(target=server.handle_request, daemon=True)
                worker.start()
                r = subprocess.run([binary, *args], env={"HOME":home, "MITOSIS_DIR":home},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)
                worker.join(2)
                assert r.returncode and expected in r.stderr, r.stderr[:200]

if __name__ == "__main__":
    exercise(os.path.abspath("out/mitosis"))
