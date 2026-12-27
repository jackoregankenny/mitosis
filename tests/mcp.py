#!/usr/bin/env python3
"""Real stdio, guest terminals, and a stand-in for ssh."""
import socket, fcntl, json, os, pty, select, struct, subprocess, tempfile, termios, time
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
exe = "./out/mitosis"

def check_terminal(state, mid):
    master, slave = pty.openpty()
    p = subprocess.Popen([exe, "shell", state, mid], stdin=slave, stdout=slave, stderr=slave)
    os.close(slave)
    def expect(word):
        data = b""
        end = time.monotonic() + 6
        while word not in data:
            assert select.select([master], [], [], max(0, end-time.monotonic()))[0], data
            data += os.read(master, 8192)
        return data
    try:
        expect(b"#")
        os.write(master, b"stty -echo\n")
        time.sleep(.15)
        os.write(master, b"printf '\\033]52;c;'; sleep .1; printf 'SGk=\\007\\033[6n\\033Pbad\\033\\\\\\033[32mSAFE\\033[0m\\n'\n")
        seen = expect(b"SAFE")
        assert b"SGk=" not in seen and b"bad" not in seen and b"\x1b[6n" not in seen and b"\x1b[32m" in seen, seen
        for rows in (31, 45):
            fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, 91, 0, 0))
            time.sleep(.25)
            os.write(master, b"stty size\n")
            expect(f"{rows} 91".encode())
        os.write(master, b"sleep 60\n")
        time.sleep(.2)
        os.write(master, b"\x03")
        time.sleep(.2)
        os.write(master, b"exit 7\n")
        try: assert p.wait(5) == 7
        except subprocess.TimeoutExpired:
            if select.select([master], [], [], .1)[0]: print(os.read(master, 8192))
            raise
    finally:
        if p.poll() is None: p.kill()
        p.wait()
        os.close(master)

def reservation(state, mid):
    """Hold a save inside serve while both the caller and the listener die."""
    global server
    path = state + "/machines/" + mid + "/control"
    os.rename(path, path+".real")
    try:
        with socket.socket(socket.AF_UNIX) as stall:
            stall.bind(path)
            stall.listen()
            stall.settimeout(4)
            caller = subprocess.Popen([exe,"call",state,"save",json.dumps(dict(id=mid,name="blocked"))])
            try:
                with stall.accept()[0] as pending:
                    assert b"state" in pending.recv(512)
                    caller.kill()
                    caller.wait()
                    server.kill()
                    server.wait()
                    server = subprocess.Popen([exe,"serve",state],stderr=subprocess.PIPE,text=True)
                    assert "serving" in server.stderr.readline()
                    attempt = subprocess.run([exe,"call",state,"save",json.dumps(dict(id=mid,name="second"))],capture_output=True,timeout=5)
                    assert attempt.returncode and b"another agent" in attempt.stderr, attempt
            finally:
                if caller.poll() is None: caller.kill()
                caller.wait()
    finally:
        os.replace(path+".real",path)
    time.sleep(.1)

def exercise(state, client):
    def line(s):
        client.stdin.write(s + "\n")
        client.stdin.flush()
        assert select.select([client.stdout], [], [], 30)[0]
        return json.loads(client.stdout.readline())
    def rpc(method, **params):
        return line(json.dumps(dict(jsonrpc="2.0", method=method, params=params, id="a")))["result"]
    def tool(tool_name, error=False, **args):
        r = rpc("tools/call", name=tool_name, arguments=args)
        t = r["content"][0]["text"]
        assert r["isError"] == error, t[:300]
        print(tool_name, t[:350], flush=True)
        return t
    assert line("{")["error"]["code"] == -32700
    assert line("x"*300000)["error"]["code"] == -32600
    assert line("[]")["error"]["code"] == -32600
    assert line(json.dumps({"jsonrpc":"2.0","id":9,"method":"server/discover","params":{"_meta":{"io.modelcontextprotocol/protocolVersion":"unknown"}}}))["error"]["code"] == -32022
    assert rpc("server/discover", _meta={"io.modelcontextprotocol/protocolVersion":"2026-07-28"})["supportedVersions"][0]=="2026-07-28"
    assert rpc("initialize", protocolVersion="2025-11-25")["protocolVersion"] == "2025-11-25"
    client.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
    assert len(rpc("tools/list")["tools"]) == 9
    tool("make", True, ttl_s=121)
    tool("make", True, ttl_s=0)
    tool("make", True, **{"from":"absent"})
    parent = json.loads(tool("make", ttl_s=90, env=["X=blue"]))["machines"][0]
    mid = parent["id"]
    marker = os.path.join(state, "machines", mid, "private")
    with open(marker, "x"): pass
    try:
        for name, args in [("run", dict(command="true")), ("read", dict(path="/etc/hosts")),
                           ("write", dict(path="/tmp/test", text="")), ("session", dict(action="start")), ("delete", {})]:
            assert "private home" in tool(name, error=True, id=mid, **args)
    finally:
        os.unlink(marker)
    reservation(state, mid)
    tool("write", id=mid, path="/tmp/ctl", text="\x1b]52;x\x07")
    master, slave = pty.openpty()
    try:
        subprocess.run([exe,"call",state,"read",json.dumps(dict(id=mid,path="/tmp/ctl"))],stdout=slave,check=True)
        assert b"\x1b" not in os.read(master,1024)
    finally:
        os.close(master)
        os.close(slave)
    tool("write", id=mid, path="/tmp/a &+", text="hello")
    assert tool("read", id=mid, path="/tmp/a &+") == "hello"
    assert json.loads(tool("run", id=mid, command="echo $X"))["stdout"]=="blue\n"
    big = tool("run", id=mid, command="yes abc | head -c 100000")
    assert len(big) < 33000 and json.loads(big)["truncated"] and json.loads(big)["exit_code"] == 0
    check_terminal(state, mid)
    def cancel(name, **args):
        call = dict(jsonrpc="2.0", method="tools/call",id=47,params=dict(name=name,arguments=args))
        client.stdin.write(json.dumps(call)+"\n")
        client.stdin.flush()
        time.sleep(.08)
        start = time.monotonic()
        result = line(json.dumps(dict(jsonrpc="2.0",method="notifications/cancelled",params=dict(requestId=47))))
        assert "cancelled" in str(result) and time.monotonic()-start < 1, result
    cancel("run", id=mid, command="sleep 1; touch /tmp/cancelled")
    orphan = subprocess.Popen([exe,"mcp",state],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    orphan.stdin.write(json.dumps(dict(jsonrpc="2.0",id=2,method="tools/call",params=dict(name="run",arguments=dict(id=mid,command="touch /tmp/begun; sleep 1; touch /tmp/orphan"))))+"\n")
    orphan.stdin.flush()
    time.sleep(.25)
    orphan.kill()
    orphan.wait()
    time.sleep(1.1)
    assert json.loads(tool("run",id=mid,command="test -f /tmp/begun && ! test -f /tmp/orphan && ! test -f /tmp/cancelled"))["exit_code"] == 0
    def session(action, text=""):
        return json.loads(tool("session", id=mid, action=action, text=text))["output"]
    session("start")
    session("send", "cd /tmp; export A=red\n")
    data = session("send", "echo $A-$X-$PWD\n")
    for _ in range(5):
        if "red-blue-/tmp" in data: break
        data += session("read")
    assert "red-blue-/tmp" in data
    session("send","stty -echo\n")
    session("read")
    cancel("session", id=mid, action="read")
    split = session("send",r"printf '\342'; sleep .4; printf '\202\254'"+"\n")
    time.sleep(.5)
    for _ in range(4): split += session("read")
    assert "€" in split and "\ufffd" not in split, split
    marker = json.loads(tool("session",id=mid,action="send",text="echo '[exit 7]'\n"))
    assert marker["running"] and marker["exit_code"] is None and "[exit 7]" in marker["output"]
    result = json.loads(tool("session",id=mid,action="send",text="exit 9\n"))
    for _ in range(4):
        if not result["running"]: break
        result = json.loads(tool("session",id=mid,action="read"))
    assert result["exit_code"] == 9
    session("start")
    session("send","setsid sh -c 'trap \"\" HUP; touch /tmp/job; sleep 1; touch /tmp/leak' &\n")
    time.sleep(.15)
    ready = session("send","stty raw -echo && echo raw''ready && sleep 60\n")
    for _ in range(8):
        if "rawready" in ready: break
        ready += session("read")
    assert "rawready" in ready, ready
    session("send","x"*32768)
    assert "input is full" in tool("session",True,id=mid,action="send",text="y"*32768)
    assert "input is full" in tool("session",True,id=mid,action="send",text="x"*90000)
    session("stop")
    time.sleep(1.1)
    assert json.loads(tool("run",id=mid,command="test -f /tmp/job && ! test -f /tmp/leak"))["exit_code"] == 0
    tool("fork", True, id=mid, count=2)
    copy = json.loads(tool("fork", id=mid, count=1))["machines"][0]
    assert copy["expires"] == parent["expires"]
    child = copy["id"]
    tool("make", True)
    tool("save", True, id=child, name="base")
    tool("save", id=child, **{"name":"demo"})
    assert json.loads(tool("run", id=child, command="echo $X"))["stdout"].strip() == "blue"
    tool("delete", id=child)
    tool("delete", id=mid)
    made = json.loads(tool("make", ttl_s=2, **{"from":"demo"}))["machines"][0]
    assert made["expires"] - made["created"] == 2
    time.sleep(2.4)
    assert not json.loads(tool("list"))["machines"]

with tempfile.TemporaryDirectory(dir="out") as tmp:
    state = tmp + "/s"
    server = subprocess.Popen([exe,"serve",state,"out/vmlinuz","out/initrd.gz"], stderr=subprocess.PIPE, text=True)
    try:
        msg = server.stderr.readline()
        assert "serving" in msg, msg
        Path(state,"mcp.json").write_text('{"machines":2,"ttl_s":120}')
        ssh = Path(tmp,"ssh")
        ssh.write_text("""#!/usr/bin/env python3
import os, shlex, sys
assert sys.argv[1:4] == ['-T', '--', 'user@box']
args = shlex.split(sys.argv[4])
assert args[0]=='mitosis'
os.execv('./out/mitosis', args)
""")
        ssh.chmod(0o700)
        env = dict(os.environ, PATH=tmp+":"+os.environ["PATH"])
        assert subprocess.run([exe,"--on","-oProxyCommand=x","mcp",state], env=env).returncode != 0
        local = subprocess.check_output([exe,"call",state,"list","{}"])
        assert json.loads(local) == {"machines":[]}
        remote = subprocess.check_output([exe,"--on","user@box","call",state,"list","{}"],env=env)
        assert remote == local
        client = subprocess.Popen([exe,"--on","user@box","mcp",state], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
        try: exercise(state, client)
        finally:
            client.stdin.close()
            client.wait(5)
            import sys
            sys.dont_write_bytecode = True
            sys.path.insert(0,"clients")
            from mitosis import Mitosis
            for machine in Mitosis(state+"/api.sock").machines(): machine.delete()
    finally:
        server.terminate()
        server.wait(5)
