import os
import signal
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path

from common import Run, parser

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'clients'))
from mitosis import Mitosis


def command(box, sdk):
    result = box.commands.run('true') if sdk else box.run('true')
    if result.exit_code != 0 or (not sdk and (result.signal or result.timed_out)):
        raise RuntimeError(result)


def trial(sdk):
    with ExitStack() as stack:
        box = run.measure('create', Sandbox.create if sdk else api.create)
        stack.callback(box.kill if sdk else box.delete)
        run.measure('first command', lambda: command(box, sdk))
        run.measure('exec', lambda: command(box, sdk))
        for n in dict.fromkeys(a.counts):
            with ExitStack() as copies:
                children = run.measure(f'fork x{n}', lambda: box.fork(count=n))
                if sdk and not isinstance(children, list):
                    children = [children]
                for child in children:
                    copies.callback(child.kill if sdk else child.delete)
                if len(children) != n:
                    raise RuntimeError('incomplete fork')
                for child in children:
                    command(child, sdk)
        snap = run.measure('snapshot', box.create_snapshot if sdk else box.snapshot)
        if sdk:
            Sandbox.delete_snapshot(snap.snapshot_id)
        else:
            api.delete_snapshot(snap['id'])
        path = '/tmp/bench'
        data = os.urandom(a.mib * 1048576)
        files = box.files if sdk else box
        run.measure('upload', lambda: files.write(path, data), a.mib)
        got = run.measure('download', lambda: files.read(path, format='bytes') if sdk
                          else files.read(path), a.mib)
        if got != data:
            raise RuntimeError('file mismatch')


if __name__ == '__main__':
    p = parser()
    p.add_argument('--sdk', action='store_true', help='also run the official E2B client')
    p.add_argument('--port', type=int, default=23951)
    p.add_argument('--mib', type=int, default=4)
    a = p.parse_args()
    if a.mib < 1:
        p.error('positive MiB required')
    images = ['out/vmlinuz', 'out/initrd.gz', 'out/disk']
    run = Run(a, {'Mitosis': a.mitosis}, images)
    with tempfile.TemporaryDirectory(dir='out') as folder:
        state = folder + '/s'
        args = [a.mitosis, 'serve', state, *images[:2], '--disk', images[2]]
        if a.sdk:
            run.data['sdk'] = version('e2b')
            args.extend(['--e2b', str(a.port)])
        server = subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, text=True)
        try:
            line = server.stderr.readline()
            if 'serving' not in line:
                raise RuntimeError(line)
            api = Mitosis(state + '/api.sock')
            if a.sdk:
                url = f'http://127.0.0.1:{a.port}'
                os.environ.update(E2B_API_URL=url, E2B_SANDBOX_URL=url,
                                  E2B_API_KEY=Path(state + '/token').read_text(),
                                  NO_PROXY='127.0.0.1', no_proxy='127.0.0.1')
                for key in ('E2B_DEBUG', 'E2B_DOMAIN', 'E2B_ACCESS_TOKEN'):
                    os.environ.pop(key, None)
                from e2b import Sandbox
            for run.trial in range(a.samples):
                run.series = 'Native'
                trial(False)
                if a.sdk:
                    run.series = 'E2B SDK'
                    trial(True)
        finally:
            try:
                os.killpg(server.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            server.wait()
    run.finish()
