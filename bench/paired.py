import http.client
import json
import os
import secrets
import selectors
import socket
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from common import Run, parser, read


class Unix(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(60)
        self.sock.connect(self.host)


class VM:
    def __init__(self, stack, command, folder, index):
        path = f'{folder}/{index}.sock'
        self.p = subprocess.Popen(command + ['--api-sock', path], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE)
        stack.callback(self.close)
        self.path = path
        deadline = time.monotonic() + 10
        while self.p.poll() is None and time.monotonic() < deadline:
            try:
                self.info = self.api('/', method='GET')
                return
            except (FileNotFoundError, ConnectionRefusedError):
                time.sleep(.0005)
        raise RuntimeError('API unavailable')

    def close(self):
        self.p.kill()
        self.p.wait()
        self.p.stdin.close()
        self.p.stdout.close()

    def api(self, path, method='PUT', **body):
        c = Unix(self.path)
        try:
            c.request(method, path, json.dumps(body) if body else None,
                      {'Content-Type': 'application/json', 'Host': 'localhost'})
            response = c.getresponse()
            data = response.read()
            if response.status not in (200, 204):
                raise RuntimeError((path, response.status, data))
            return json.loads(data) if data else None
        finally:
            c.close()

    def wait(self, marker):
        deadline = time.monotonic() + 45
        buf = b''
        with selectors.DefaultSelector() as sel:
            sel.register(self.p.stdout, selectors.EVENT_READ)
            while sel.select(max(0, deadline - time.monotonic())):
                chunk = os.read(self.p.stdout.fileno(), 16384)
                if not chunk:
                    break
                buf = (buf + chunk)[-65536:]
                if marker + b'\n' in buf.replace(b'\r', b''):
                    return
                if time.monotonic() >= deadline:
                    break
        raise RuntimeError(buf[-1024:])

    def restore(self, folder):
        self.api('/snapshot/load', snapshot_path=folder+'/state', resume_vm=True,
                 mem_backend=dict(backend_type='File', backend_path=folder+'/ram'))
        token = secrets.token_hex(6).encode()
        self.p.stdin.write(b'echo LIVE' + b'""' + token + b'\n')
        self.p.stdin.flush()
        self.wait(b'LIVE' + token)


def trial(run, command, folder):
    with ExitStack() as stack:
        vm = run.measure('API ready', lambda: VM(stack, command, folder, 'boot'))
        run.data['binaries'][run.series]['api'] = vm.info
        vm.api('/machine-config', vcpu_count=1, mem_size_mib=256)
        vm.api('/boot-source', kernel_image_path=os.path.abspath(a.kernel if run.series == 'Mitosis' else 'out/vmlinux'), initrd_path=os.path.abspath('out/root.gz'),
               boot_args='console=ttyS0 quiet rootflags=noload reboot=k panic=1 init=/bin/sh -- -c "echo READY; exec /bin/sh"')
        vm.api('/drives/root', drive_id='root', path_on_host=os.path.abspath(a.disk),
               is_root_device=True, is_read_only=True)

        def boot():
            vm.api('/actions', action_type='InstanceStart')
            vm.wait(b'READY')

        run.measure('boot', boot)
        time.sleep(.5)
        run.add('idle RSS', int(read('ps', '-o', 'rss=', '-p', str(vm.p.pid))) / 1024, 'MiB')
        run.measure('pause', lambda: vm.api('/vm', 'PATCH', state='Paused'))
        run.measure('snapshot', lambda: vm.api('/snapshot/create', snapshot_type='Full', sync_snapshot_files=True,
                                               snapshot_path=folder+'/state', mem_file_path=folder+'/ram'))
    def cycle():
        with ExitStack() as stack:
            vm=VM(stack,command,folder,'cycle')
            vm.restore(folder)
            vm.p.stdin.write(b'reboot -f\n')
            vm.p.stdin.flush()
            with selectors.DefaultSelector() as selector:
                pidfd=os.pidfd_open(vm.p.pid)
                try:
                    selector.register(pidfd,selectors.EVENT_READ)
                    if not selector.select(12): raise TimeoutError('guest did not stop')
                finally: os.close(pidfd)
            if vm.p.wait()!=0: raise RuntimeError('unclean shutdown')
    run.measure('restore command shutdown',cycle)
    for n in dict.fromkeys(a.counts):
        with ExitStack() as stack, ThreadPoolExecutor(n) as pool:
            machines = [VM(stack, command, folder, f'{n}-{i}') for i in range(n)]
            run.measure(f'restore x{n}', lambda: list(pool.map(lambda m: m.restore(folder), machines)))


if __name__ == '__main__':
    p = parser()
    p.add_argument('--firecracker')
    p.add_argument('--kernel', default='out/vmlinux-6.1.188')
    p.add_argument('--disk', default='out/disk')
    a = p.parse_args()
    binaries = {'Mitosis': a.mitosis}
    if a.firecracker:
        binaries['Firecracker'] = a.firecracker
    run = Run(a, binaries, [a.kernel, a.disk, 'out/vmlinux', 'out/root.gz'])
    for run.trial in range(a.samples):
        for run.series, binary in binaries.items():
            print(run.trial,run.series,flush=True)
            with tempfile.TemporaryDirectory(dir='out') as folder:
                trial(run, [binary] + (['firecracker'] if run.series == 'Mitosis' else []), folder)
            with open(a.o+'.partial','w') as f:json.dump(run.data,f)
    run.finish()
