#!/usr/bin/env python3
"""Overlay sparse Firecracker memory deltas in order on a writable copy of a base."""
import errno
import os
import sys
import shutil
import tempfile


def merge(base, delta):
    with open(base, "r+b", buffering=0) as target, open(delta, "rb", buffering=0) as source:
        size = os.fstat(source.fileno()).st_size
        if os.fstat(target.fileno()).st_size != size or os.path.samefile(base, delta):
            raise ValueError("use different files of the same size")
        at = 0
        while at < size:
            try:
                at = os.lseek(source.fileno(), at, os.SEEK_DATA)
            except OSError as exc:
                if exc.errno == errno.ENXIO:
                    break
                raise
            end = min(size, os.lseek(source.fileno(), at, os.SEEK_HOLE))
            source.seek(at)
            target.seek(at)
            while at < end:
                data = source.read(min(end-at, 1 << 20))
                if not data or target.write(data) != len(data):
                    raise IOError("short memory transfer")
                at += len(data)
        os.fsync(target.fileno())


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("usage: merge-diff.py BASE_COPY DELTA [DELTA ...]")
    base = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory(dir=os.path.dirname(base)) as folder:
        draft = os.path.join(folder, "ram")
        shutil.copy2(base, draft)
        for path in sys.argv[2:]:
            if os.path.samefile(base, path):
                raise ValueError("base and delta must be different files")
            merge(draft, path)
        os.replace(draft, base)
