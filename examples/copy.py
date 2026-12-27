"""Copy a live guest, then delete the guests and stop our private server."""
import pathlib
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "clients"))
from mitosis import Mitosis

count, vm, images = sys.argv[1:]
with tempfile.TemporaryDirectory(dir="out") as state:
    server = subprocess.Popen([vm, "serve", state, images + "/vmlinuz",
                               images + "/initrd.gz"], stdout=subprocess.DEVNULL)
    guests = []
    try:
        sock = pathlib.Path(state, "api.sock")
        for _ in range(300):
            if sock.exists() or server.poll() is not None:
                break
            time.sleep(.05)
        original = Mitosis(str(sock)).create()
        guests.append(original)
        count = int(count)
        if count < 1:
            raise ValueError("expected a positive fork count")
        original.write("/tmp/revision", b"42")
        print(f"parent {original.id}  /tmp/revision=42", flush=True)
        ids = {original.id}
        tokens = set()
        elapsed = 0
        for offset in range(0, count, 5):
            n = min(count - offset, 5)
            start = time.perf_counter_ns()
            guests.extend(original.fork(n))
            elapsed += time.perf_counter_ns() - start
            for child in guests[1:]:
                result = child.sh("cat /proc/sys/kernel/random/uuid; cat /tmp/revision")
                token, revision = result.stdout.splitlines()
                if (result.exit_code or child.id in ids or token in tokens
                        or not token or revision != "42"):
                    raise RuntimeError(f"fork verification failed: {child.id}")
                ids.add(child.id)
                tokens.add(token)
                print(f"{child.id}  {token}  revision={revision}")
            while len(guests) > 1:
                guests[-1].delete()
                guests.pop()
        if len(tokens) != count:
            raise RuntimeError("unexpected fork count")
        print(f"{count} VM IDs, {count} distinct UUIDs, {count} inherited revisions")
        print(f"{(count+4)//5} fork calls, {elapsed/1e6:.1f} ms total (verification and teardown excluded)")
    finally:
        try:
            for guest in reversed(guests):
                guest.delete()
        finally:
            server.terminate()
            server.wait()
