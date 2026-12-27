#!/usr/bin/env python3
"""Makes the template that E2B's code interpreter packages ask for, `code-interpreter-v1`, from a disk with Python on it:

    ./guest/disk.sh agent
    export E2B_API_URL=http://127.0.0.1:3000 E2B_SANDBOX_URL=http://127.0.0.1:3000 E2B_API_KEY=$(cat DIR/token)
    python examples/code_interpreter.py

After that `run_code` works for Python. guest/run_code.py says what it can do. Python is already running in the template, so
a new sandbox answers at once."""
import os
from e2b import Sandbox

NAME = "code-interpreter-v1"
server = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "guest", "run_code.py")).read()
with Sandbox.create(timeout=120) as box:
    box.files.write("/usr/local/lib/run_code.py", server, user="root")
    box.commands.run("python3 /usr/local/lib/run_code.py", background=True, timeout=0)
    box.commands.run("until python3 -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:49999/health')\" 2>/dev/null; do sleep 0.1; done", timeout=30)
    Sandbox.delete_snapshot(NAME)
    box.create_snapshot(name=NAME)
print("made", NAME)
