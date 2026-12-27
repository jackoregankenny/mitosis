#!/usr/bin/env python3
"""The part of `mitosis handoff` and `mitosis move` that runs inside the machine. The host calls it as root.

    live.py place          unpack what the host sent, as job.json says
    live.py run            give the agent the task on standard input, and show what it does
    live.py diff           write out.patch: what changed in the folder since `place`
    live.py session        say which files hold the agent's conversation
    carry-on               be the agent, on this terminal"""
import json, os, pwd, re, shutil, subprocess, sys, tarfile

VERSION = 1
HERE = "/var/mitosis"  # for root only
SLOT = len(sys.argv) > 2 and re.fullmatch(r"[a-f0-9]{12}-work-[a-f0-9]{8}", sys.argv[1])
if SLOT: HERE += "/" + sys.argv.pop(1)
LOGINS = ["/dev/shm/mitosis-login", "/dev/shm/mitosis-more"]  # in memory, and so in every copy of the machine
NOTE = """You were moved. You now run inside a Mitosis machine, a small Linux computer, with the same folder at the same path. \
The conversation before this happened on another computer. Programs, MCP servers and approvals from there are not here. \
.env files, keys and files that git ignores were left out, so dependencies may have to be installed again. \
You can use sudo. What you change in the folder goes back to the person as a patch."""

def job(): return json.load(open(HERE + "/job.json"))
def fail(why): print(why, file=sys.stderr); sys.exit(1)
def who(): return pwd.getpwnam("agent")

def drop():
    """From here on this process is the agent's."""
    a = who(); os.setgroups([]); os.setgid(a.pw_gid); os.setuid(a.pw_uid); os.umask(0o022)

def as_agent(do):
    child = os.fork()
    if child == 0:
        try: drop(); do(); sys.stdout.flush(); os._exit(0)
        except BaseException as e: print(e, file=sys.stderr); sys.stderr.flush(); os._exit(1)
    if os.waitpid(child, 0)[1] != 0: fail("the files could not be unpacked")

def login():
    """What the agent signs in with, and the variables that it was given."""
    return dict(l.split("=", 1) for f in LOGINS if os.path.exists(f) for l in open(f).read().splitlines() if "=" in l)

def environment(j):
    e = {**os.environ, "HOME": j["home"], "USER": "agent", "LOGNAME": "agent", "SHELL": "/bin/bash", "IS_SANDBOX": "1",
         # The version is fixed, and nothing but the agent's own work should go out.
         "DISABLE_UPDATES": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", **login()}
    for k in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"): e.pop(k, None)
    return e

def git(*args, index="index", text=True, folder=None, data=None):
    folder = folder or job()["folder"]
    """A repository of our own beside the folder. It leaves the project's alone, and works if there is none."""
    r = subprocess.run(["git", "--git-dir", HERE + "/base.git", "--work-tree", folder, "-c", "core.quotePath=false", "-c", "core.autocrlf=false", *args],
                       env={**os.environ, "GIT_INDEX_FILE": f"{HERE}/{index}", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ATTR_NOSYSTEM": "1"}, cwd=folder, input=data, stdout=subprocess.PIPE)
    if r.returncode: fail("git " + args[0] + " failed in the machine")
    return r.stdout.decode().strip() if text else r.stdout

def place():
    j = job(); folder, home = j["folder"], j["home"]
    for p in (folder, home):
        if not p.startswith("/") or os.path.normpath(p) != p: fail(f"{p} is not a full path")
    if folder == home or (home + "/").startswith(folder + "/"): fail(f"{folder} holds the whole home folder: choose a project in it")
    if SLOT:
        if not folder.startswith(home + "/") or os.path.realpath(folder) != folder:
            fail("home projects must be below the agent home without symlink parents")
        if folder.split("/")[len(home.split("/"))] in (".claude", ".codex"):
            fail("a project cannot replace agent settings")
        # Do not let removing a parent project remove a different active one.
        import fcntl, glob
        registry = open("/var/mitosis/workspaces.lock","a")
        fcntl.flock(registry,fcntl.LOCK_EX)
        for marker in glob.glob("/var/mitosis/*-work-*/owner"):
            path = os.path.dirname(marker)
            if path == HERE: continue
            with open(path+"/job.json") as f: other = json.load(f)["folder"]
            if os.path.commonpath([folder,other]) in (folder,other):
                fail("an overlapping project is already active")
        as_agent(lambda: os.makedirs(folder, exist_ok=False))
        st = os.stat(folder)
        with open(HERE + "/owner", "w") as out: json.dump([st.st_dev,st.st_ino],out)
        registry.close()
    if os.path.lexists(folder) and (not os.path.isdir(folder) or os.listdir(folder)): fail(f"the machine has something at {folder} already")
    a = who()
    os.makedirs(home, exist_ok=True); os.chown(home, a.pw_uid, a.pw_gid)
    # Folders between the two belong to the agent, all others to root.
    at = home if folder.startswith(home + "/") else ""
    if not at: os.makedirs(folder, exist_ok=True); os.chown(folder, a.pw_uid, a.pw_gid)
    lines = open("/etc/passwd").read().splitlines()
    lines = [":".join(l.split(":")[:5] + [home] + l.split(":")[6:]) if l.startswith("agent:") else l for l in lines]
    if not SLOT: open("/etc/passwd", "w").write("\n".join(lines) + "\n")
    def unpack(tar, to):
        with open(tar, "rb") as f:
            def do(): os.makedirs(to, exist_ok=True); tarfile.open(fileobj=f, mode="r|*").extractall(to, filter="tar")
            as_agent(do)
        os.unlink(tar)
    os.link(HERE + "/files.tar", HERE + "/baseline")
    unpack(HERE + "/files.tar", folder)
    with open(HERE + "/modes","w") as modes:
        json.dump({os.path.relpath(os.path.join(root,n),folder):os.lstat(os.path.join(root,n)).st_mode & 0o7777
                   for root,dirs,files in os.walk(folder) for n in files+dirs},modes)
    if os.path.exists(HERE + "/session.tar"): unpack(HERE + "/session.tar", home)
    run = lambda *c: subprocess.run(c, user="agent", group="agent", extra_groups=[], cwd=folder, env={"PATH": os.environ["PATH"], "HOME": home}, check=True, stdout=subprocess.DEVNULL)
    if not os.path.exists(home + "/.gitconfig"):
        run("sh", "-c", """umask 077; printf '%s\\n' '[user]' 'name = Agent in a Mitosis machine' 'email = agent@mitosis.invalid' '[init]' 'defaultBranch = main' > "$HOME/.gitconfig" """)
    # Skips the welcome with its sign-in, which `carry-on` would show first. No document describes this file.
    if not os.path.exists(home + "/.claude.json"): run("sh", "-c", """umask 077; echo '{"hasCompletedOnboarding": true}' > "$HOME/.claude.json" """)
    bundle = HERE + "/history"
    if os.path.exists(bundle):
        mine = "/dev/shm/history-" + os.path.basename(HERE); shutil.move(bundle, mine); os.chown(mine, a.pw_uid, a.pw_gid)
        branch = "refs/heads/" + (j.get("branch") or "main")
        run("git", "init", "-q"); run("git", "fetch", "-q", mine, "HEAD"); run("git", "update-ref", branch, "FETCH_HEAD")
        run("git", "symbolic-ref", "HEAD", branch); run("git", "reset", "-q"); os.unlink(mine)

def secret(path):
    # Keep in step with pack.secret on the host.
    low = path.lower()
    *dirs, name = low.split("/")
    if set(dirs) & {".ssh", ".aws", ".gnupg", ".kube"}: return True
    if name.startswith(".env."): return not name.endswith((".example", ".sample", ".template"))
    return (name in {".envrc", ".npmrc", ".pypirc", ".netrc", ".git-credentials", "credentials.json",
                     ".credentials.json", "auth.json", "secrets.json", "secrets.yml", "secrets.yaml", ".dev.vars"}
            or name.endswith((".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".tfstate", ".tfstate.backup", ".ppk", ".env"))
            or low.endswith(".docker/config.json")
            or name.startswith("service-account") and name.endswith(".json")
            or name.startswith(("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")) and not name.endswith(".pub"))

def extras(folder, omitted, separate):
    # The private index covers every file originally unpacked. Unchanged
    # explicitly included files need no second copy.
    import stat
    staged = set(git("ls-files", "-z", index="index.now", text=False).split(b"\0"))
    groups, selected = {}, []
    count = 0
    def unreadable(error): raise error
    for root, dirs, files in os.walk(folder, onerror=unreadable):
        if ".git" in dirs: dirs.remove(".git")
        for name in files + dirs:
            path = os.path.join(root, name)
            rel = os.path.relpath(path, folder)
            if os.fsencode(rel) in staged and os.fsencode(rel) not in separate: continue
            st = os.lstat(path)
            if stat.S_ISDIR(st.st_mode): continue
            count += 1
            key, slash, _ = rel.partition("/")
            group = groups.setdefault(key + slash, [])
            sensitive = secret(rel)
            group.append((rel, st.st_size, sensitive))
            if (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)) and (not sensitive or "secrets" in sys.argv[2:]):
                selected.append((path, rel))
    for key, items in sorted(groups.items()):
        omitted.append({"detail":f"{key!r}: {len(items)} files, {sum(x[1] for x in items)} bytes"})
        for i, (rel, size, sensitive) in enumerate(items):
            if sensitive or i < 5 and key.endswith("/"):
                omitted.append({"detail":f"{rel!r}: {size} bytes" + (" (looks secret)" if sensitive else "")})
    result = {"scan": 1, "remaining": count, "archive": 0}
    if selected and "archive" in sys.argv[2:]:
        dest = HERE + "/ignored.tar"
        with tarfile.open(dest, "w") as archive:
            for path, rel in selected:
                info = archive.gettarinfo(path, arcname=rel)
                if archive.offset + info.size + 1024 > 1 << 30: break
                if info.isfile():
                    with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as source:
                        archive.addfile(info, source)
                elif info.issym() or info.islnk(): archive.addfile(info)
                else: continue
                result["remaining"] -= 1
        size = os.path.getsize(dest)
        if size > 1 << 30 or result["remaining"] > count - len(selected):
            os.unlink(dest)
            omitted.append({"detail":"archive exceeds 1 GiB, reduce output in the machine and retry"})
            result["remaining"] = count
        else: result["archive"] = size
    return result

def diff():
    # Build the index only on the first return. The archive is the exact
    # selection approved at move time, independent of edits to either copy.
    if not os.path.exists(HERE + "/base"):
        import tempfile
        with tempfile.TemporaryDirectory(dir=HERE) as base:
            with tarfile.open(HERE + "/baseline") as archive:
                archive.extractall(base, filter="tar")
            subprocess.run(["git", "init", "-q", "--bare", HERE + "/base.git"], check=True)
            git("add", "-A", "-f", folder=base)
            tree = git("write-tree", folder=base)
            with open(HERE + "/base.new", "w") as f: f.write(tree)
            os.replace(HERE + "/base.new", HERE + "/base")
        os.unlink(HERE + "/baseline")
    shutil.copyfile(HERE + "/index", HERE + "/index.now")
    git("add", "-A", index="index.now")
    base = open(HERE + "/base").read()
    # git add respects ignores only for untracked paths. Check tracked
    # changes too, including --include files and newly ignored paths.
    ignored = set(git("ls-files", "-ci", "--exclude-standard", "-z", index="index.now", text=False).split(b"\0"))
    changed = git("diff", "--cached", "--no-renames", "--name-only", "--diff-filter=d", "-z",
                  base, index="index.now", text=False).split(b"\0")
    separate = {p for p in changed if p and (p in ignored or secret(os.fsdecode(p)))}
    if separate:
        git("--literal-pathspecs", "reset", "-q", base, "--pathspec-from-file=-", "--pathspec-file-nul",
            data=b"\0".join(separate) + b"\0", index="index.now")
    now = git("write-tree", index="index.now")
    patch = git("diff", "--binary", "--full-index", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", base, now, text=False)
    with open(HERE + "/out.patch", "wb") as out: out.write(patch)
    names = git("diff", "--name-only", "--no-renames", "-z", base, now, text=False).split(b"\0")
    omitted = []
    folder = job()["folder"]
    before = {os.fsdecode(name): mode for name,mode in json.load(open(HERE + "/modes")).items()}
    for root, dirs, files in os.walk(folder):
        if ".git" in dirs: dirs.remove(".git")
        if root != folder and not dirs and not files:
            omitted.append({"detail":"empty directory " + repr(os.path.relpath(root,folder))})
        for name in files + dirs:
            path = os.path.join(root,name)
            rel = os.path.relpath(path,folder)
            if rel in before and not os.path.islink(path):
                old, new = before[rel], os.lstat(path).st_mode & 0o7777
                if old != new and (old ^ new) & ~0o111:
                    omitted.append({"detail":f"mode {old:04o} -> {new:04o} " + repr(rel)})
    report = extras(folder, omitted, separate)
    print(json.dumps({**report, "files": len([n for n in names if n]), "bytes": len(patch), "omitted":omitted}))

def discard():
    if not SLOT: fail("missing workspace")
    if os.path.exists(HERE + "/owner"):
        folder = job()["folder"]
        st = os.lstat(folder)
        if os.path.realpath(folder) != folder or [st.st_dev,st.st_ino] != json.load(open(HERE + "/owner")):
            fail("workspace replaced, refusing removal")
        as_agent(lambda: shutil.rmtree(folder))
    shutil.rmtree(HERE)

def transcripts(j, id):
    """The files of one conversation."""
    if j["agent"] == "claude": roots, end = [j["home"] + "/.claude/projects"], id + ".jsonl"
    else: roots, end = [j["home"] + "/.codex/sessions"], "-" + id + ".jsonl"
    return [os.path.join(d, f) for r in roots for d, _, files in os.walk(r) for f in files if f.endswith(end)] if id else []

def session():
    j = job(); out = []
    for f in transcripts(j, j.get("new")):
        beside = f[:-len(".jsonl")]
        for p in [f] + [os.path.join(d, x) for d, _, files in os.walk(beside) for x in files]:
            if os.path.isfile(p) and not os.path.islink(p): out.append({"path": os.path.relpath(p, j["home"]), "bytes": os.path.getsize(p)})
    print(json.dumps({"files": out}))

def command(j, unattended):
    """How to start the agent, and what to tell it before the task."""
    old, new, there = j.get("session"), j.get("new"), bool(transcripts(j, j.get("new")))
    if j["agent"] == "claude":
        c = ["claude"]
        # The copy gets an ID of its own, so it can never be mixed up with the conversation that stayed behind.
        if there: c += ["--resume", new]
        elif old: c += ["--resume", old, "--fork-session", "--session-id", new]
        else: c += ["--session-id", new]
        # Claude Code goes on with the system prompt of the first request, which describes the old computer. This makes a new one.
        if old: c += ["--system-prompt-snapshot", "off", "--append-system-prompt", NOTE]
        if unattended:
            c += ["-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions"]
            if old or there: c += ["--allow-account-switch"]
        return c, ""
    if j["agent"] == "codex":
        # A fork gets an ID of its own, which it says when it starts.
        go_on = ["resume", new] if there else ["fork", old] if old else []
        if unattended:
            c = ["codex", "exec", "--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox"]
            return c + go_on + ["-"], NOTE + "\n\n" if old and not there else ""
        return ["codex", "--dangerously-bypass-approvals-and-sandbox"] + go_on, ""
    return [j["agent"]], ""

def shown(line, j):
    """One line of what the agent reports, for a person. `None` if there is nothing to say."""
    try: e = json.loads(line)
    except ValueError: return line.rstrip("\n")
    if not isinstance(e, dict): return line.rstrip("\n")
    kind = e.get("type")
    if kind == "assistant":
        out = []
        for b in e.get("message", {}).get("content", []):
            if b.get("type") == "text": out.append(b["text"])
            if b.get("type") == "tool_use":
                i = b.get("input", {}); what = i.get("command") or i.get("file_path") or i.get("pattern") or i.get("description") or ""
                out.append(f"  > {b.get('name')} {str(what).splitlines()[0][:150] if what else ''}")
        return "\n".join(out) or None
    if kind == "item.completed":
        i = e.get("item", {})
        if i.get("type") == "agent_message": return i.get("text")
        if i.get("type") == "command_execution": return "  > " + str(i.get("command"))[:150]
        if i.get("type") == "file_change": return "  > changed " + ", ".join(str(c.get("path")) for c in i.get("changes", []))
    if kind == "result" and e.get("is_error"): return "the agent stopped: " + str(e.get("result") or e.get("subtype"))
    if kind in ("error", "turn.failed"): return "the agent stopped: " + str(e.get("message") or e.get("error"))
    if kind == "thread.started" and j["agent"] == "codex" and not j.get("new"):
        j["new"] = e.get("thread_id"); json.dump(j, open(HERE + "/job.json", "w"))
    return None

def ready(j, env):
    if j["agent"] not in ("claude", "codex"): return
    mine = {"claude": ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"), "codex": ("CODEX_API_KEY", "CODEX_ACCESS_TOKEN")}[j["agent"]]
    files = [".claude/.credentials.json", ".codex/auth.json"]
    if not any(env.get(k) for k in mine) and not any(os.path.exists(j["home"] + "/" + f) for f in files):
        fail(f"{j['agent']} has no login in this machine. Run `mitosis login` on your computer, or set {mine[0]} there")

def run():
    j = job()
    if len(sys.argv) > 2: j["new"] = sys.argv[2]; json.dump(j, open(HERE + "/job.json", "w"))
    env = environment(j); ready(j, env)
    c, before = command(j, True)
    p = subprocess.Popen(c, user="agent", group="agent", extra_groups=[], cwd=j["folder"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, errors="replace")
    try: p.stdin.write(before + sys.stdin.read()); p.stdin.close()
    except BrokenPipeError: pass
    for line in p.stdout:
        s = shown(line, j)
        if s: print(s, flush=True)
    sys.exit(p.wait() & 255)

def carry_on():
    if os.getuid() != 0: fail("run this as root")
    if not os.path.exists(HERE + "/job.json"): fail("nothing was moved into this machine")
    j = job(); env = environment(j); ready(j, env); c, _ = command(j, False)
    if env.get("TERM", "dumb") == "dumb": env["TERM"] = "xterm-256color"
    if os.isatty(0): os.fchown(0, who().pw_uid, -1)
    drop(); os.chdir(j["folder"]); os.execvpe(c[0], c, env)

if __name__ == "__main__":
    what = "carry-on" if os.path.basename(sys.argv[0]) == "carry-on" else (sys.argv[1:] or ["help"])[0]
    todo = {"discard": discard, "place": place, "run": run, "diff": diff, "session": session, "carry-on": carry_on, "version": lambda: print(VERSION)}
    if what not in todo: fail(__doc__)
    todo[what]()
