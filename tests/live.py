#!/usr/bin/env python3
"""Agents in machines: login, handoff, move, tell. Needs out/disk from guest/disk.sh, git, and internet the first time, when
it builds the agent machine in out/live (400 MB). No real login, session or model is used: HOME is a new folder, the
sessions are made here by Claude Code and Codex in a machine, and stand_in_model.py answers them there.
Takes: returns handoff move codex fork self remote keep (default: all)"""
import glob, hashlib, json, os, pty, re, select, shutil, signal, stat, subprocess, sys, tempfile, threading, time
ROOT = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
os.chdir(ROOT); sys.path[:0] = ["clients", "tools"]; sys.dont_write_bytecode = True
from mitosis import Mitosis, Error
from agent_machine import build
bad = 0
def check(what, ok, more=""):
    global bad
    print("ok   " if ok else "FAIL ", what, flush=True); bad |= not ok
    if not ok and more: print("      " + str(more)[-3000:].replace("\n", "\n      "), flush=True)
only = sys.argv[1:]
def part(name): return not only or name in only
if not os.path.exists("out/disk"): sys.exit("run guest/disk.sh first")
M = ROOT + "/out/mitosis"; STATE = ROOT + "/out/live"
T = os.path.realpath(tempfile.mkdtemp(prefix="live")); HOME = T + "/home"; P = HOME + "/my proj"; os.makedirs(P)
FAKE = "sk-ant-api03-FAKE" + os.urandom(12).hex()
# Nothing of the real environment comes along, so no login or session of this computer can.
ENV = {"PATH": os.environ["PATH"], "HOME": HOME, "MITOSIS_DIR": STATE, "TERM": "dumb"}
BASE = {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9001"}
def mit(*a, input="", env={}, cwd=T, wait=300):
    if "--back" in a:
        master,slave=pty.openpty()
        try:
            os.write(master,(input or "yes\n").encode())
            r=subprocess.run([M,*a],stdin=slave,env={**ENV,**env},cwd=cwd,capture_output=True,text=True,timeout=wait)
            r.all=r.stdout+r.stderr
            return r
        finally: os.close(master);os.close(slave)
    r = subprocess.run([M, *a], input=input, env={**ENV, **env}, cwd=cwd, capture_output=True, text=True, timeout=wait); r.all = r.stdout + r.stderr; return r
def git(*a, cwd=P): return subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture-invalid", *a], cwd=cwd, env=ENV, capture_output=True, text=True).stdout.strip()
def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb" if isinstance(text, bytes) else "w") as f: f.write(text)
def tree(top):
    """Every file, link and mode below a folder."""
    out = {}
    for d, _, files in os.walk(top):
        for f in files:
            p = os.path.join(d, f); s = os.lstat(p)
            out[os.path.relpath(p, top)] = (s.st_mode, os.readlink(p) if stat.S_ISLNK(s.st_mode) else hashlib.sha256(open(p, "rb").read()).hexdigest())
    return out
def mode(p): return stat.S_IMODE(os.lstat(p).st_mode)
def machine(id): return next(m for m in api.machines() if m.id == id)
def moved(text): return re.findall(r"^machine (\w+) has", text, re.M)
# Runs a program on a terminal in a machine, presses keys once it is quiet, and prints what it wrote.
SCREEN = r"""import fcntl, os, pty, re, select, struct, sys, termios, time
pid, fd = pty.fork()
if pid == 0: os.environ["TERM"] = "xterm-256color"; os.execvp(sys.argv[1], sys.argv[1:2])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 200, 0, 0)); out = b""
for key in [None, *sys.argv[2:]]:
    if key: os.write(fd, key.encode())
    end = time.time() + 20; quiet = time.time() + 3
    while time.time() < min(end, quiet):
        if select.select([fd], [], [], .2)[0]:
            try: out += os.read(fd, 65536)
            except OSError: sys.exit(out.decode(errors="replace"))
            if len(out) % 7: quiet = max(quiet, time.time() + 1)
out = re.sub(rb"\x1b\[\d*C", b" ", out); print(re.sub(rb"\x1b\[[0-9;?<>=]*[a-zA-Z]|\x1b\][^\x07]*\x07", b"", out).decode(errors="replace"))"""
def asked(m): return [json.loads(l)["body"] for l in m.read("/tmp/model.log").decode().splitlines() if '"path": "/v1/messages?' in l or "responses" in l]

server = subprocess.Popen([M, "serve", STATE, "out/vmlinuz", "out/initrd.gz", "--disk", "out/disk"], stdin=subprocess.DEVNULL, stderr=open(T + "/serve.log", "w"))
for _ in range(600):
    if server.poll() is not None: sys.exit(open(T + "/serve.log").read())
    if "serving" in open(T + "/serve.log").read(): break
    time.sleep(.1)
api = Mitosis("out/live/api.sock"); before = {m.id for m in api.machines()}
# Whatever is typed on a command line, all users can see.
seen = set(); watching = True
def watch():
    while watching:
        seen.update(subprocess.run(["ps", "-axww", "-o", "command"], capture_output=True, text=True).stdout.splitlines()); time.sleep(.1)
watcher = threading.Thread(target=watch); watcher.start()
sshd = None
try:
    # The agent machine is kept between runs, but not with an older recipe.
    want = hashlib.sha256(b"".join(open(f, "rb").read() for f in sorted(glob.glob("recipes/agent/*")))).hexdigest(); note = STATE + "/recipe.sum"
    have = {s["id"] for s in api.snapshots()}
    if "agent" not in have or not os.path.exists(note) or open(note).read() != want:
        if "agent" in have: api.delete_snapshot("agent")
        t = time.monotonic(); build(api, show=True); put(note, want); print(f"     built the agent machine in {time.monotonic() - t:.0f} s")
    if "agent-test" in have: api.delete_snapshot("agent-test")
    m = api.create("agent", internet=True)
    r = m.sh("claude --version; codex --version; git --version; node --version; python3 --version; id agent; free -m")
    check("the agent machine has both agents, git, node and python", all(w in r.stdout for w in ("2.1.352", "0.180.0", "git version", "Python 3", "uid=1000")), r)
    r = m.sh("find / -xdev \\( -name .credentials.json -o -name auth.json -o -name '*.jsonl' \\) | grep -v node_modules; ls -A $(awk -F: '$1==\"agent\"{print $6}' /etc/passwd); ls -ld /var/mitosis")
    check("and no login or conversation", "credentials" not in r.stdout and "auth.json" not in r.stdout and "jsonl" not in r.stdout and "drwx------" in r.stdout, r)
    # For the tests: a stand-in for the model, a stand-in for an agent, and the makers' addresses lead nowhere.
    m.write("/root/model.py", open("tests/stand_in_model.py", "rb").read())
    m.write("/usr/local/bin/stand-in", br'''#!/bin/bash
task=$(cat); echo "task: $task"; printf '\033[31mred\033[0m\n'; echo "I am $(id -un) in $PWD, home $HOME, login ${ANTHROPIC_API_KEY:-none}, extra ${EXTRA:-none}"
if [ "$task" = results ]; then
    mkdir -p output; printf answer >output/result; printf key >output/.env
    printf changed >output/edited; mv rename-me renamed; chmod +x run
fi
sleep 2; echo later >&2
ls -A | tr '\n' ' '; echo; git log --oneline 2>/dev/null | wc -l
echo "$task" >> notes.txt; rm -f old.txt; mkdir -p new; printf '\0\1\2\377' > new/data.bin; ln -sf ../notes.txt new/link; printf '#!/bin/sh\n' > new/run.sh; chmod +x new/run.sh
git add notes.txt 2>/dev/null && git commit -qm "in between"
[ "$task" != fail ] || exit 7
''', 0o755)
    toml = 'model_provider="s"\nmodel="gpt-test"\n[model_providers.s]\nname="s"\nbase_url="http://127.0.0.1:9001/v1"\nwire_api="responses"\nenv_key="CODEX_API_KEY"\n'
    m.sh(f"mkdir -p {HOME}/.codex; cat > {HOME}/.codex/config.toml; chown -R agent {HOME}", stdin=toml)
    m.sh("for h in api.anthropic.com platform.claude.com claude.ai statsig.anthropic.com api.openai.com chatgpt.com auth.openai.com; do echo 127.0.0.1 $h; done >> /etc/hosts; setsid python3 /root/model.py 9001 /tmp/model.log >/dev/null 2>&1 & sleep 1")
    m.snapshot("agent-test"); m.delete()
    # A project with a bit of everything.
    put(P + "/notes.txt", "one\n"); put(P + "/old.txt", "old\n"); put(P + "/.gitignore", "build/\n*.log\n"); put(P + "/ünï.txt", "x\n")
    git("init", "-q", "-b", "main"); git("add", "-A"); git("commit", "-qm", "first")
    put(P + "/notes.txt", "one\ntwo\n"); put(P + "/untracked.txt", "u\n")
    put(P + "/.env", "TOKEN=hidden-1\n"); put(P + "/deploy/id_rsa", "hidden-2\n"); put(P + "/build/big.o", "o"); put(P + "/x.log", "l"); os.symlink("notes.txt", P + "/short")
    start = tree(P); status = git("status", "--porcelain")

    if part("returns"):
        import tarfile
        q = HOME + "/returns"
        put(q+"/.env", "original")
        put(q+"/.gitignore", "output/\n")
        put(q+"/old.txt", "old")
        put(q+"/rename-me","rename")
        put(q+"/run","run")
        put(q+"/output/edited","before")
        put(q+"/output/unchanged","same")
        git("init","-q",cwd=q); git("add","-A",cwd=q); git("commit","-qm","start",cwd=q)
        parent = git("rev-parse","HEAD",cwd=q)
        git("update-index","--add","--cacheinfo","160000",parent,"module",cwd=q)
        git("commit","-qm","module",cwd=q)
        put(q+"/.env","private edit")
        args = ["--agent","stand-in","--from","agent-test","--yes","--separate"]
        r = mit("handoff",q,"results",*args,"--include","output","--keep")
        ident = moved(r.all)[0]
        back = ["move","--back",ident]
        r = mit(*back,"--branch","results")
        check("branch preserves excluded HEAD blob and agent deletion",
              not r.returncode and git("show","results:.env",cwd=q)=="original" and
              "old.txt" not in git("ls-tree","--name-only","results",cwd=q).splitlines(),r)
        check("gitlink, rename, symlink and executable mode survive",
              git("rev-parse","results:module",cwd=q)==parent and
              git("show","results:renamed",cwd=q)=="rename" and
              git("ls-tree","results","new/link",cwd=q).startswith("120000") and
              git("ls-tree","results","run",cwd=q).startswith("100755"),r)
        r = mit(*back)
        check("plain return reports ignored sizes","output/" in r.all and "16 bytes" in r.all and ".env" in r.all,r)
        r = mit(*back,"--end","--yes")
        check("yes cannot discard ignored files",r.returncode and "--discard-ignored" in r.all and ident in {m.id for m in api.machines()},r)
        if r.returncode:
            r = mit(*back,"--ignored","--end")
            archives = glob.glob(q+"*.tar")
            check("secret stays behind",r.returncode and len(archives)==1 and
                  sorted(tarfile.open(archives[0]).getnames())==["output/edited","output/result"],r)
            r = mit(*back,"--ignored","--ignored-secrets","--end","--yes",input="no\n")
            check("yes flag cannot authorize secrets",r.returncode and len(glob.glob(q+"*.tar"))==1,r)
            r = mit(*back,"--ignored","--ignored-secrets","--end")
            check("explicit secret archive permits teardown",not r.returncode and
                  any("output/.env" in tarfile.open(a).getnames() for a in glob.glob(q+"*.tar")),r)

        r = mit("handoff",q,"results",*args)
        check("automatic cleanup refuses to drop output",r.returncode and "--discard-ignored" in r.all,r)
        if r.returncode and moved(r.all):
            ident = moved(r.all)[0]
            m = machine(ident)
            m.run("truncate","-s","1073741825",q+"/output/large")
            back = ["move","--back",ident,"--end"]
            r = mit(*back,"--ignored")
            check("oversized archive keeps the workspace",r.returncode and "exceeds 1 GiB" in r.all and
                  ident in {x.id for x in api.machines()},r)
            r = mit(*back,"--discard-ignored")
            check("deliberate discard ends the workspace",not r.returncode and ident not in {x.id for x in api.machines()},r)

    # Regression cases use only the disposable state under T.
    for cmd in (["handoff", P, "test"], ["move", P, "--on", "unreachable"]):
        r = mit(*cmd, "--after-turn", "--look")
        check("internal wait cannot skip consent " + cmd[0], r.returncode and "--after-turn" in r.all, r)
    r = mit("login", input="sk-ant-oat01-TEST\n")
    check("no subscription token through login", r.returncode and not os.path.exists(STATE + "/login"), r)
    put(P + "/private/.env", "fake")
    r = mit("handoff", P, "test", "--look", "--include", "private", "--include", "build")
    check("expanded paths and warning", "private/.env (looks secret)" in r.all and "build/big.o" in r.all and "build/big.o" not in r.all.split("stays here:")[-1], r)
    shutil.rmtree(P + "/private")
    put(T + "/hook", "#!/bin/sh\ntouch " + T + "/called\n")
    os.chmod(T + "/hook", 0o700)
    git("config", "core.fsmonitor", T + "/hook")
    r = mit("handoff", P, "test", "--look")
    git("config", "--unset", "core.fsmonitor")
    check("repository monitor was never invoked", not os.path.exists(T + "/called"), r)
    put(T + "/bin/git", '#!/bin/sh\nfor word do [ "$word" != log ] || exit 1; done\nexec /usr/bin/git "$@"\n')
    os.chmod(T + "/bin/git", 0o700)
    r = mit("handoff", P, "test", "--look", env={"PATH": T + "/bin:" + ENV["PATH"]})
    check("failed history scan excludes history", "no old commits" in r.all, r)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="mitosis-review-") as local:
        put(local + "/marker", "safe")
        os.symlink(STATE + "/api.sock", local + "/api.sock")
        r = mit("handoff", P, "test", "--from", "missing", "--in", local, "--agent", "stand-in")
        check("failed local handoff preserves state under /tmp/mitosis-", os.path.exists(local + "/marker"), r)

    # Logins.
    r = mit("move", P); check("a move without a conversation says so", r.returncode == 1 and "no conversation" in r.all, r)
    r = mit("handoff", P, "x"); check("without a login nothing starts", r.returncode == 1 and "mitosis login" in r.all and {x.id for x in api.machines()} == before, r)
    r = mit("login", input="hello world\n"); check("what is no token is refused", r.returncode == 1, r)
    r = mit("login", input=FAKE + "\n"); check("a login is kept, and not shown", r.returncode == 0 and FAKE not in r.all and "ANTHROPIC_API_KEY" in r.all, r)
    check("in a file for its owner only", mode(STATE + "/login") == 0o600 and mode(STATE) == 0o700 and open(STATE + "/login").read() == f"ANTHROPIC_API_KEY={FAKE}\n")
    r = mit("login", "CODEX_API_KEY", input="fake-codex\n"); check("one login does not replace another", open(STATE + "/login").read().count("\n") == 2, r)

    if part("handoff"):
        # A linked checkout and a local gitlink, without a network fetch.
        linked = T + "/linked"
        git("worktree","add","--detach",linked,"HEAD")
        git("update-index","--add","--cacheinfo","160000",git("rev-parse","HEAD"),"module",cwd=linked)
        put(linked+"/module/not-moved","private")
        linked_before=tree(linked)
        r=mit("handoff",linked,"x","--look")
        check("linked worktree leaves the gitlink and checkout untouched",r.returncode==0 and "module" in r.all and tree(linked)==linked_before,r)
        git("worktree","remove","--force",linked)
        probe = T + "/storage"
        put(probe + "/tar", "#!/bin/sh\necho 'No space left on device' >&2\nexit 1\n")
        os.chmod(probe + "/tar",0o700)
        for arguments in (["handoff",P,"x"], ["handoff",P,"x","--from","missing"]):
            before_project = tree(P)
            r=mit(*arguments,env={"PATH":probe+":"+ENV["PATH"]} if len(arguments)==3 else {})
            check("packing failure or absent machine preserves originals",r.returncode and tree(P)==before_project and {x.id for x in api.machines()}==before,r)
        put(P+"/odd \n--'name","odd")
        os.symlink("notes.txt",P+"/odd link")
        r=mit("handoff",P,"x","--look")
        check("odd untracked names and a symlink can be scanned",r.returncode==0,r)
        os.unlink(P+"/odd \n--'name"); os.unlink(P+"/odd link")
        r = mit("handoff", P, "x", "--look", "--from", "agent-test", "--agent", "stand-in")
        check("--look only shows what would go", r.returncode == 0 and ".env, deploy/id_rsa" in r.all and "build/" in r.all and {x.id for x in api.machines()} == before, r)
        t = time.monotonic(); p = subprocess.Popen([M, "handoff", P, "write a note", "--from", "agent-test", "--agent", "stand-in", "--branch", "agent/one", "--env", "EXTRA"], env={**ENV, "EXTRA": "yes"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        first = p.stdout.readline(); early = time.monotonic(); out, err = p.communicate(timeout=300); out = first + out; end = time.monotonic()
        check(f"a handoff does its task, in {end - t:.1f} s with an agent that takes 2", p.returncode == 0 and "task: write a note" in out and "later" in err, out + err)
        check("its output comes while it works", end - early > 1.5)
        check("a machine cannot colour the terminal", "\x1b" not in out + err and "?[31mred" in out)
        check("the agent is not root, at the same path, and gets no login that is not for it", f"I am agent in {P}, home {HOME}, login none, extra yes" in out, out)
        check("secrets and ignored files stay behind", ".env" not in out and "id_rsa" not in out and "build" not in out and "x.log" not in out and "untracked.txt" in out, out)
        check("nothing in the folder changed", {k: v for k, v in tree(P).items() if not k.startswith(".git/")} == {k: v for k, v in start.items() if not k.startswith(".git/")} and git("status", "--porcelain") == status, git("status", "--porcelain"))
        patch = re.search(r"less '([^']+)'", err).group(1); shutil.copytree(P, T + "/copy", symlinks=True)
        check("the patch is for its owner only", mode(patch) == 0o600)
        line = re.search(r"^apply:  (.*)$", err, re.M).group(1).replace(P, T + "/copy"); r = subprocess.run(["sh", "-c", line], capture_output=True, text=True); C = T + "/copy/"
        check("the line that it prints puts the changes in", r.returncode == 0 and open(C + "notes.txt").read() == "one\ntwo\nwrite a note\n" and not os.path.exists(C + "old.txt") and open(C + "new/data.bin", "rb").read() == b"\0\1\2\377" and os.readlink(C + "new/link") == "../notes.txt" and os.access(C + "new/run.sh", os.X_OK) and os.path.exists(C + ".env"), r)
        names = git("diff", "--name-only", "agent/one~", "agent/one").split()
        check("the branch has the agent's changes, and only those, in its last commit", sorted(names) == ["new/data.bin", "new/link", "new/run.sh", "notes.txt", "old.txt"] and git("rev-parse", "agent/one~2") == git("rev-parse", "main") and git("branch", "--show-current") == "main", names)
        check("no secret is in the branch", not set(git("ls-tree", "-r", "--name-only", "agent/one").split("\n")) & {".env", "deploy/id_rsa", "x.log"})
        check("the machine is gone, the archives too", {x.id for x in api.machines()} == before and not glob.glob(STATE + "/live/work-*/*.tar"))
        r = mit("handoff", P, "fail", "--from", "agent-test", "--agent", "stand-in", "--include", ".env", "--include", "build")
        check("an agent that fails keeps its machine, and its changes come back all the same", r.returncode == 7 and "less '" in r.all and len(api.machines()) == len(before) + 1 and ".env" in r.stdout and "build" in r.stdout, r)
        for x in api.machines(): x.id in before or x.delete()
        # A folder without git, and one inside a repository.
        put(HOME + "/plain/a.txt", "a\n"); put(HOME + "/plain/.gitignore", "skip\n"); put(HOME + "/plain/skip", "s"); put(HOME + "/plain/id_ed25519", "k"); put(P + "/sub/old.txt", "old\n")
        r = mit("handoff", HOME + "/plain", "t", "--from", "agent-test", "--agent", "stand-in")
        check("a folder without git works", r.returncode == 0 and ".gitignore a.txt" in r.stdout and "skip" not in r.stdout and "id_ed" not in r.stdout, r)
        r = mit("handoff", ".", "t", "--from", "agent-test", "--agent", "stand-in", cwd=P + "/sub"); line = re.search(r"^apply:  (.*)$", r.stderr, re.M).group(1)
        subprocess.run(["cp", "-R", P + "/sub", C + "sub"]); subprocess.run(["sh", "-c", line.replace(P, C[:-1])])
        check("so does a part of a repository", os.path.exists(C + "sub/new/run.sh") and not os.path.exists(C + "sub/old.txt"), r); shutil.rmtree(P + "/sub")
        put(P + "/.npmrc", "k"); git("add", "-f", ".npmrc"); git("commit", "-qm", "oops", ".npmrc"); git("rm", "-q", "--cached", ".npmrc"); git("commit", "-qm", "sorry"); os.unlink(P + "/.npmrc")
        r = mit("handoff", P, "t", "--from", "agent-test", "--agent", "stand-in", "--look"); check("old commits with a key in them stay behind", ".npmrc is in old commits" in r.all, r)
        git("reset", "-q", "--soft", "HEAD~2"); git("rm", "-q", "--cached", ".npmrc")
        for f in (HOME, "/"): r = mit("handoff", f, "t", "--agent", "stand-in"); check(f"{f and 'the home folder' if f == HOME else f} is refused", r.returncode == 1 and "home folder" in r.all, r)

    # A conversation, made by the real programs in a machine, with the stand-in for the model.
    C1 = "11111111-2222-4333-8444-555555555555"; cdir = re.sub(r"[^A-Za-z0-9]", "-", P); projects = HOME + "/.claude/projects/"
    m = api.create("agent-test"); m.sh(f"mkdir -p '{P}'; chown agent '{P}'")
    who = f"export HOME={HOME} IS_SANDBOX=1 ANTHROPIC_BASE_URL={BASE['ANTHROPIC_BASE_URL']} ANTHROPIC_API_KEY=fake CODEX_API_KEY=fake; cd '{P}'; "
    r = m.run("su", "agent", "-c", who + f"claude -p --session-id {C1} --permission-mode bypassPermissions", stdin="The word is PLUM.\nRUN: echo made > /tmp/x; echo TOOL-SAID-THIS")
    r2 = m.run("su", "agent", "-c", who + "codex exec --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox -", stdin="The word is PEAR.")
    roll = m.sh(f"cd {HOME}/.codex; find sessions -name '*.jsonl'").stdout.strip(); X1 = roll[-42:-6]
    put(f"{projects}{cdir}/{C1}.jsonl", m.read(f"{projects}{cdir}/{C1}.jsonl")); put(f"{HOME}/.codex/{roll}", m.read(f"{HOME}/.codex/{roll}")); m.delete()
    file = f"{projects}{cdir}/{C1}.jsonl"; text = open(file).read()
    check("Claude Code names a project's folder as we do", os.path.getsize(file) > 1000 and "TOOL-SAID-THIS" in text and "PEAR" in open(f"{HOME}/.codex/{roll}").read(), (r, r2))
    put(f"{projects}{cdir}/{C1}/tool-results/big.txt", "a result beside the conversation\n"); put(f"{projects}{cdir}/memory/MEMORY.md", "a note\n"); put(HOME + "/.claude/settings.json", "{}"); put(HOME + "/.claude/.credentials.json", "never")
    original = tree(HOME + "/.claude")
    go = ["--from", "agent-test", "--env", "ANTHROPIC_BASE_URL"]

    if part("home"):
        m = api.create("agent-test")
        assert m.sh("mv /usr/local/bin/claude /usr/local/bin/vendor-cli").exit_code == 0
        m.write("/usr/local/bin/claude", br'''#!/bin/sh
if [ "$1" = auth ]; then
    [ -t 0 ] || exit 4
    stty -echo
    echo 'https://example.invalid/authorize'
    read code || exit 5
    [ "$code" = test-code ] || exit 6
    mkdir -p "$HOME/.claude"; echo '{}' > "$HOME/.claude/.credentials.json"
    exit 0
fi
export ANTHROPIC_API_KEY=fake ANTHROPIC_BASE_URL=http://127.0.0.1:9001
exec /usr/local/bin/vendor-cli "$@"
''',0o755)
        if any(s["id"]=="home-test" for s in api.snapshots()): api.delete_snapshot("home-test")
        m.snapshot("home-test"); m.delete()
        os.rename(STATE+"/login",STATE+"/login.off")
        args=["move",P,"--session",C1,"--from","home-test","--yes"]
        def sign(code):
            master,slave=pty.openpty()
            proc=subprocess.Popen([M,*args],stdin=slave,stdout=slave,stderr=slave,env=ENV)
            out=b""; sent=False; until=time.monotonic()+15
            try:
                while proc.poll() is None and time.monotonic()<until:
                    if not select.select([master],[],[],0.1)[0]: continue
                    out+=os.read(master,65536)
                    if not sent and b"example.invalid/authorize" in out:
                        os.write(master,code); sent=True
                proc.wait(timeout=5)
                while select.select([master],[],[],0)[0]: out+=os.read(master,65536)
            finally:
                if proc.poll() is None: proc.kill();proc.wait()
                os.close(master);os.close(slave)
            return proc.returncode,out.decode().replace("\r","")
        for code in (b"wrong\n",b"\x03"):
            status,output=sign(code)
            check("terminal rejects or cancels sign-in "+repr(code),status!=0 and "example.invalid" in output and not os.path.exists(STATE+"/home.id") and not api.machines(),output)
        status,output=sign(b"test-code\n")
        check("native terminal authenticates without echo",status==0 and "test-code" not in output,output)
        handle=re.search(r"machine (\S+) has",output)[1]
        homeid=open(STATE+"/home.id").read(); m=machine(homeid)
        marker=m.run("cat",HOME+"/.claude/.credentials.json").stdout
        server.terminate();server.wait(10)
        server=subprocess.Popen([M,"serve",STATE,"out/vmlinuz","out/initrd.gz","--disk","out/disk"],stdin=subprocess.DEVNULL,stderr=subprocess.PIPE)
        assert b"serving" in server.stderr.readline()
        check("server restart retains the home machine and synthetic CLI login",
              marker.strip()=="{}" and machine(homeid).look()["login"] and m.run("cat",HOME+"/.claude/.credentials.json").stdout==marker)

        for action in (lambda:m.snapshot("forbidden",keep_login=True),lambda:m.fork()):
            try: action();status=200
            except Error as e:status=e.status
            check("private machine refuses copies",status==409)
        r=mit(*args);check("same project cannot displace active workspace",r.returncode!=0 and m.look()["login"],r)
        r=mit("tell",handle,"what was the word?")
        check("home CLI uses stand-in model",r.returncode==0 and "stand-in" in r.all,r)
        assert m.run("sh","-ec",'cd "$1"; chmod 0600 notes.txt; mkdir empty; echo x > change',"sh",P).exit_code==0
        r=mit("move","--back",handle,"--end","--yes",input="no\n")
        check("non-Git changes reported", "0644 -> 0600" in r.all and "empty directory 'empty'" in r.all, r)
        check("--yes never authorizes a transcript",r.returncode!=0 and tree(HOME+"/.claude")==original,r)
        saved_notes=open(P+"/notes.txt").read()
        put(P+"/notes.txt",saved_notes+"edited here\n")
        r=mit("move","--back",handle,"--end","--branch","main")
        check("branch conflict preserves guest work for retry",r.returncode and "Retry:" in r.all and m.run("cat",P+"/change").stdout=="x\n",r)
        r=mit("move","--back",handle,"--end","--branch","returned-home",input="view\nyes\n")
        check("view before import and successful branch retry","PLUM" in r.all and git("show","returned-home:change")=="x",r)
        check("local edit survives branch creation",open(P+"/notes.txt").read()==saved_notes+"edited here\n")
        put(P+"/notes.txt",saved_notes)
        check("ending project keeps home",not r.returncode and m.look()["login"],r)
        put(STATE+"/login","test-key")
        subprocess.run([sys.executable,"-B","tools/forget_home.py",STATE,"--delete-home-and-keys"],env=ENV,check=True)
        check("forget removes private home and local key", not os.path.exists(STATE+"/home.id") and not os.path.exists(STATE+"/login") and not any(x.id==homeid for x in api.machines()))
        api.delete_snapshot("home-test")
        os.rename(STATE+"/login.off",STATE+"/login")
        for f in set(tree(HOME+"/.claude"))-set(original): os.unlink(HOME+"/.claude/"+f)

    if part("move"):
        r = mit("move", P, *go, env=BASE); check("a move asks first", r.returncode == 1 and "--yes" in r.all and "any secret that was typed or read" in r.all and {x.id for x in api.machines()} == before, r)
        put(file, text[:text.rindex('{"parentUuid"', 0, text.index('"tool_result"'))]); r = mit("move", P, *go, "--yes", env=BASE); check("a conversation in the middle of a turn is not copied", r.returncode == 1 and "middle of a turn" in r.all, r); put(file, text)
        t = time.monotonic(); r = mit("move", P, *go, "--yes", "--task", "what was the word?", env=BASE); took = time.monotonic() - t
        check(f"a conversation moves and goes on, in {took:.1f} s", r.returncode == 0 and "stand-in: got" in r.stdout, r)
        m = machine(moved(r.all)[0]); q = asked(m)[-1]; said = json.dumps(q["messages"])
        check("the model gets the whole conversation, with the tool's answer, and the new question", "The word is PLUM." in said and "TOOL-SAID-THIS" in said and "what was the word?" in said and said.index("PLUM") < said.index("what was"), said)
        check("it is told that it moved", "You were moved" in json.dumps(q) and "Platform: linux" in json.dumps(q))
        r = m.sh(f"cd {projects}{cdir}; ls -A; ls -A {HOME}/.claude memory; stat -c '%a %U %n' *.jsonl; sha256sum {C1}.jsonl; cat {C1}/tool-results/big.txt; stat -c '%a %U' /dev/shm/mitosis-login; ls '{P}' -A; su agent -c \"cd '{P}'; git log --oneline\"")
        check("its files are at the same path, for the agent only", r.stdout.count("600 agent") == 2 and hashlib.sha256(text.encode()).hexdigest() in r.stdout and "a result beside" in r.stdout, r)
        check("logins, settings, notes and secrets are not", "credentials" not in r.stdout and "settings.json" not in r.stdout and "MEMORY.md" not in r.stdout and "\n.env" not in r.stdout and "id_rsa" not in r.stdout and "600 root" in r.stdout and "first" in r.stdout, r)
        check("the conversation here is untouched", tree(HOME + "/.claude") == original)
        r = mit("tell", m.id, "RUN: echo from-the-machine > made.txt; echo OK"); check("it can be told more", r.returncode == 0 and "> Bash" in r.stdout and "made.txt" in r.stdout, r)
        # Two questions come first: whether to trust the folder, and whether to use the key. Down and up choose yes.
        m.write("/root/screen.py", SCREEN.encode()); r = m.run("python3", "/root/screen.py", "carry-on", "\x1b[B", "\r", "\x1b[A", "\r", timeout_ms=100000)
        check("carry-on shows the conversation on the agent's own screen", "The word is PLUM." in r.stdout and "from-the-machine" in r.stdout, r.stdout[-1500:] + r.stderr[-500:])
        own = json.loads(m.read("/var/mitosis/job.json"))["new"]
        transcript = f"{projects}{cdir}/{own}.jsonl"
        saved = m.read(transcript)
        m.write(transcript, b'{"type":"user","message":{}}\n')
        r = mit("move", "--back", m.id)
        check("Claude rejects a malformed transcript at the right path", r.returncode and tree(HOME + "/.claude") == original, r)
        m.write(transcript, saved)
        m.sh(f"mkdir -p {projects}{cdir}/{own}; touch {projects}{cdir}/{own}/bad")
        r = mit("move", "--back", m.id)
        check("unexpected auxiliary files cannot be imported", r.returncode and tree(HOME + "/.claude") == original, r)
        m.sh(f"rm -f {projects}{cdir}/{own}/bad")
        r = mit("move", "--back", m.id); early = [f for f in tree(HOME + "/.claude") if f not in original]
        mit("tell", m.id, "one more thing"); r = mit("move", "--back", m.id); C2 = early[0][-42:-6]; there = HOME + "/.claude/" + early[0]
        check("every return creates a new file", r.returncode == 0 and "one more thing" not in open(there).read() and len(set(tree(HOME + "/.claude")) - set(original)) == 2, r)
        keep = open(there).read(); put(there, keep + '{"type":"here"}\n'); mit("tell", m.id, "more")
        prior = tree(HOME + "/.claude")
        r = mit("move", "--back", m.id, "--end"); now = tree(HOME + "/.claude"); new = [f for f in now if f not in prior]
        check("return never changes a local continuation", r.returncode == 0 and len(new) == 1 and {k: now[k] for k in prior} == prior and mode(HOME + "/.claude/" + new[0]) == 0o600, (r, new))
        C2 = new[0][-42:-6]; back = open(HOME + "/.claude/" + new[0]).read(); check("with all that was said there", C2 in r.all and "PLUM" in back and "from-the-machine" in back)
        check("and its changes as a patch", "made.txt" in open(re.search(r"less '([^']+)'", r.all).group(1)).read() and not os.path.exists(P + "/made.txt") and {x.id for x in api.machines()} == before and not os.path.exists(f"{STATE}/live/{m.id}.json"), r)
        r = mit("move", P, *go, "--yes", "--session", C2, "--task", "and now?", env=BASE); m = machine(moved(r.all)[0]); said = json.dumps(asked(m)[-1]["messages"])
        check("what came back can go on elsewhere, still whole", "PLUM" in said and "from-the-machine" in said and "what was the word?" in said, r); m.delete()

    if part("codex"):
        r = mit("move", P, "--from", "agent-test", "--agent", "codex", "--yes", "--task", "which fruit?"); check("a Codex conversation moves too", r.returncode == 0 and "stand-in: got" in r.stdout, r)
        m = machine(moved(r.all)[0]); r = mit("tell", m.id, "once more"); said = json.dumps(asked(m)[-1]["input"])
        check("with all of it", all(w in said for w in ("The word is PEAR.", "which fruit?", "once more", "You were moved")), said)
        job = json.loads(m.read("/var/mitosis/job.json"))
        other = "22222222-2222-4222-8222-222222222222"
        fake = f"{HOME}/.codex/sessions/2026/12/26/rollout-2026-12-26T00-00-00-{other}.jsonl"
        m.sh("mkdir -p " + os.path.dirname(fake))
        m.write(fake, json.dumps({"type":"session_meta","payload":{"id":other,"cwd":P}}).encode())
        m.write("/var/mitosis/job.json", json.dumps(dict(job,new=other)).encode())
        old = tree(HOME + "/.codex")
        r = mit("move", "--back", m.id)
        check("Codex cannot change its assigned thread", r.returncode and tree(HOME + "/.codex") == old, r)
        m.write("/var/mitosis/job.json", json.dumps(job).encode())
        r = mit("move", "--back", m.id, "--end"); now = tree(HOME + "/.codex"); new = [f for f in now if f not in old]
        check("and comes back beside the old one", len(new) == 1 and {k: now[k] for k in old} == old and X1 not in new[0] and "once more" in open(f"{HOME}/.codex/{new[0]}").read() and "codex resume" in r.all, r)

    if part("fork"):
        r = mit("move", P, *go, "--session", C1, "--yes", "--task", "RUN: echo A > a.txt", "--task", "RUN: echo B > b.txt", "--task", "RUN: echo C > c.txt", env=BASE); ids = moved(r.all)
        check("three tasks make three copies of the agent", r.returncode == 0 and len(ids) == 3 and all(f"[{i}]   > Bash" in r.stdout for i in (1, 2, 3)), r)
        every = [asked(machine(i))[-1] for i in ids]; check("all with the same memory", all("PLUM" in json.dumps(q["messages"]) for q in every))
        got = [mit("move", "--back", i, "--end", "--branch", f"copy-{n}") for n, i in enumerate(ids)]
        check("each comes back as a conversation and a branch of its own", all(g.returncode == 0 for g in got) and [git("diff", "--name-only", f"copy-{n}~", f"copy-{n}") for n in range(3)] == ["a.txt", "b.txt", "c.txt"] and len({re.search(r"--resume (\S+)", g.all).group(1) for g in got}) == 3, got)

    if part("self"):
        inside = {**BASE, "CLAUDE_CODE_SESSION_ID": C1}; cut = text.rindex('{"parentUuid"', 0, text.index("stand-in: got")); put(file, text[:cut])
        r = mit("move", *go, "--yes", "--task", "carry on", cwd=P, env=inside); check("an agent that moves itself is told to end its turn", r.returncode == 0 and "End" in r.stdout or "end it now" in r.stdout, r)
        time.sleep(5); check("nothing is copied before that", {x.id for x in api.machines()} == before)
        put(file, text); log = f"{STATE}/live/{C1}.log"
        for _ in range(120):
            if "bring it back with" in open(log).read(): break
            time.sleep(.5)
        r = open(log).read(); check("then it moves and starts its task", "stand-in: got" in r and "PLUM" in json.dumps(asked(machine(moved(r)[0]))[-1]["messages"]), r); os.unlink(log)
        for i in moved(r): machine(i).delete()
        r = mit("move", *go, "--yes", "--on", "far", cwd=P, env=inside); check("an agent cannot send itself to another computer", r.returncode == 1 and "a person has to" in r.all, r)

    if part("keep"):
        import fcntl
        m = api.create("agent-test")
        with open(STATE + "/machines/" + m.id + "/login.lock", "a") as guard:
            fcntl.lockf(guard, fcntl.LOCK_EX)
            for op in ["login", "snapshot", "fork"]:
                try:
                    api.call("PUT" if op == "login" else "POST", m._at("/" + op), b"fake" if op == "login" else {})
                    code = 200
                except Error as e: code = e.status
                check(op + " respects a concurrent login or copy", code == 409, code)
        m.delete()
        r = mit("login", "--keep", "signed-in", "--from", "agent-test"); s = next((s for s in api.snapshots() if s["id"] == "signed-in"), {})
        check("a saved machine with a login in it is marked", r.returncode == 0 and s.get("login") is True and FAKE not in r.all, r)
        check("and no other is", not any(s["login"] for s in api.snapshots() if s["id"] != "signed-in"))
        check("its files are for their owner only", all(mode(p) & 0o077 == 0 for p in [STATE + "/snapshots/signed-in", *glob.glob(STATE + "/snapshots/signed-in/*")]))
        m = api.create("signed-in", internet=True)
        check("server administrator can read guest keys", FAKE.encode() in m.read("/dev/shm/mitosis-login"))
        f = m.fork()[0]; check("so are its copies, and theirs", m.look()["login"] and f.look()["login"])
        def saves(x, **o):
            try: return x.snapshot("again", **o)["login"]
            except Error as e: return e.status
        check("saving one takes an explicit word", saves(m) == 409 and saves(f) == 409 and saves(f, keep_login=True) is True); api.delete_snapshot("again"); m.delete(); f.delete()
        os.rename(STATE + "/login", STATE + "/login.off"); r = mit("handoff", P, "hello", "--from", "signed-in", "--env", "ANTHROPIC_BASE_URL", env=BASE); os.rename(STATE + "/login.off", STATE + "/login")
        check("an agent in a copy is ready without a login from here", r.returncode == 0 and "stand-in: got" in r.stdout, r); api.delete_snapshot("signed-in")

    if part("remote"):
        # A real ssh server on this computer, with keys and settings of its own.
        S = T + "/ssh"; os.mkdir(S, 0o700)
        for k in ("host", "key"): subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", f"{S}/{k}"], check=True)
        shutil.copy(S + "/key.pub", S + "/allowed"); port = 22000 + os.getpid() % 1000
        put(S + "/sshd", f"Port {port}\nListenAddress 127.0.0.1\nHostKey {S}/host\nPidFile none\nAuthorizedKeysFile {S}/allowed\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nUsePAM no\nStrictModes no\nAllowStreamLocalForwarding yes\n")
        put(S + "/known", f"[127.0.0.1]:{port} " + open(S + "/host.pub").read()); put(S + "/config", f"Host far\nHostName 127.0.0.1\nPort {port}\nIdentityFile {S}/key\nIdentitiesOnly yes\nIdentityAgent none\nUserKnownHostsFile {S}/known\nLogLevel ERROR\n")
        put(S + "/bin/ssh", f'#!/bin/sh\necho "$@" >> {S}/args\nexec /usr/bin/ssh -F {S}/config "$@"\n'); os.chmod(S + "/bin/ssh", 0o755)
        sshd = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", S + "/sshd"], stderr=open(S + "/log", "w")); time.sleep(1)
        near = T + "/near"; os.mkdir(near, 0o700); shutil.copy(STATE + "/login", near); far = {"PATH": f"{S}/bin:{ENV['PATH']}", "MITOSIS_DIR": near, **BASE}; os.symlink(STATE, T + "/m"); there = ["--on", f"far:{T}/m"]
        r = mit("move", P, *go, *there, "--session", C1, "--yes", env=far); check("--yes is not enough for another computer", r.returncode == 1 and "on a terminal" in r.all and {x.id for x in api.machines()} == before, r)
        def typed(word):
            pid, fd = pty.fork()
            if pid == 0: os.execve(M, [M, "move", P, *go, *there, "--session", C1, "--task", "what was the word?"], {**ENV, **far})
            out = b""; sent = False; end = time.monotonic() + 200
            while time.monotonic() < end:
                if not select.select([fd], [], [], 1)[0]: continue
                try: got = os.read(fd, 65536)
                except OSError: break
                if not got: break
                out += got
                if b"Type yes" in out and not sent: os.write(fd, word + b"\n"); sent = True
            return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) if hasattr(os, "waitstatus_to_exitcode") else os.waitpid(pid, 0)[1] >> 8, out.decode().replace("\r", "")
        code, r = typed(b"y"); check("nor is a quick y", code == 1 and {x.id for x in api.machines()} == before, r)
        code, r = typed(b"yes"); check("a person's yes moves it there over ssh", code == 0 and "stand-in: got" in r and "leaves this computer" in r, r + open(S + "/log").read())
        check("both ssh connections require host key checks", sum("StrictHostKeyChecking=ask" in l for l in open(S + "/args")) >= 2)
        i = moved(r)[0]; check("whole", "PLUM" in json.dumps(asked(machine(i))[-1]["messages"]))
        r = mit("tell", i, "RUN: echo far > far.txt", env=far); r = mit("move", "--back", i, "--end", env=far); check("and back", r.returncode == 0 and "far.txt" in open(re.search(r"less '([^']+)'", r.all).group(1)).read() and "--resume" in r.all, r)
        check("no way to the other computer stays open", not glob.glob("/tmp/mitosis-*/") and not [l for l in subprocess.run(["ps", "-axww", "-o", "command"], capture_output=True, text=True).stdout.splitlines() if S + "/config" in l])
        r = mit("move", P, *go, "--on", "far:/nowhere", "--session", C1, "--look", env=far); check("--look does not need the other computer", r.returncode == 0, r)

    watching = False; watcher.join()
    check("no login was ever on a command line", not any(FAKE in l for l in seen))
    found = [p for d, _, files in os.walk(STATE + "/live") for p in [os.path.join(d, f) for f in files] if FAKE.encode() in open(p, "rb").read()]
    check("nor in a record, a patch or a log", not found and FAKE not in open(T + "/serve.log").read(), found)
    check("all that is kept is for its owner only", all(mode(os.path.join(d, f)) & 0o077 == 0 or "/none.git/" in d or ".git" in d for d, _, files in os.walk(STATE + "/live") for f in files))
except BaseException as e:
    bad = 1
    if not isinstance(e, KeyboardInterrupt): import traceback; traceback.print_exc()
finally:
    watching = False
    for m in api.machines():
        if m.id not in before: m.delete()
    if any(s["id"] == "agent-test" for s in api.snapshots()): api.delete_snapshot("agent-test")
    server.terminate(); server.wait()
    if sshd: sshd.terminate(); sshd.wait()
    shutil.rmtree(STATE + "/live", ignore_errors=True)
    if os.path.exists(STATE + "/login"): os.unlink(STATE + "/login")
    if bad: print("     kept", T)
    else: shutil.rmtree(T)
sys.exit(bad)
