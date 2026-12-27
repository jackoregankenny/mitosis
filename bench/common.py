import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import time
from pathlib import Path


def parser():
    p = argparse.ArgumentParser()
    p.add_argument('--mitosis', default='out/mitosis')
    p.add_argument('--samples', type=int, default=10)
    p.add_argument('--counts', nargs='+', type=int, default=[1, 10, 50])
    p.add_argument('--force', action='store_true')
    p.add_argument('--host', required=True, choices=['bare', 'nested', 'unknown'])
    p.add_argument('-o', required=True)
    return p


def read(*cmd):
    try:
        return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True).strip()
    except OSError:
        return 'unknown'
    except subprocess.CalledProcessError:
        return 'unknown'


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(4194304), b''):
            h.update(chunk)
    return h.hexdigest()


class Run:
    def __init__(self, a, binaries, images):
        if min(a.samples, *a.counts) < 1 or max(a.counts) > 100:
            raise ValueError('positive samples and counts 1..100 required')
        if Path(a.o).exists():
            raise FileExistsError(a.o)
        mac = platform.system() == 'Darwin'
        chip = read('sysctl', '-n', 'machdep.cpu.brand_string') if mac else read('lscpu')
        power = read('pmset', '-g', 'batt') if mac else {
            p.parent.name: p.read_text().strip()
            for p in Path('/sys/class/power_supply').glob('*/online')}
        self.rows = []
        self.path = a.o
        self.data = dict(options=vars(a), chip=chip, power=power or 'unknown',
                         os=platform.platform(), kernel=platform.release(),
                         release=platform.mac_ver()[0] if mac else read('cat', '/etc/os-release'),
                         python=platform.python_version(), images={p: digest(p) for p in images},
                         binaries={k: dict(sha256=digest(v), version=read(v, '--version'))
                                   for k, v in binaries.items()}, samples=self.rows)
        load = os.getloadavg()
        limit = (os.cpu_count() or 1) / 2
        self.data.update(load=load, limit=limit, busy=load[0] > limit, started=time.time())
        if load[0] > limit and not a.force:
            raise SystemExit(f'1-minute load {load[0]} exceeds {limit}, use --force to mark run')

    def measure(self, metric, fn, mib=None):
        start = time.perf_counter()
        result = fn()
        seconds = time.perf_counter() - start
        self.add(metric, mib / seconds if mib else seconds * 1000, 'MiB/s' if mib else 'ms')
        return result

    def add(self, metric, value, unit):
        self.rows.append(dict(series=self.series, trial=self.trial, metric=metric,
                              value=value, unit=unit))

    def finish(self):
        with open(self.path, 'x') as f:
            json.dump(self.data, f, indent=2)
        if self.data['options']['force']:
            print('FORCED')
        print(f'{"series / metric":38} {"median":>10} {"p95":>10}    n')
        groups = {}
        for r in self.rows:
            key = f"{r['series']} / {r['metric']} ({r['unit']})"
            groups.setdefault(key, []).append(r['value'])
        for key, values in groups.items():
            n = len(values)
            print(f'{key:38} {statistics.median(values):10.3f} {sorted(values)[math.ceil(.95*n)-1]:10.3f} {n:4}')
