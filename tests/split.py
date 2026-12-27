#!/usr/bin/env python3
"""Reads a film made by `mitosis show`: every copy must have kept drawing, and no two may have lived the same life."""
import struct, sys
LOOK = 1024 + 320 * 200
path, want = sys.argv[1], int(sys.argv[2])
f = open(path, "rb"); at = 0; frames = []
end = f.seek(0, 2)
while at < end:
    f.seek(at); frames.append((at + 16, struct.unpack("<QQ", f.read(16))[1])); at += 16 + frames[-1][1] * LOOK
after = [a for a, n in frames if n == want and (want > 1)]
def picture(a, i): f.seek(a + i * LOOK); return f.read(LOOK)
def life(i): return tuple(hash(picture(a, i)) for a in after[::30])
lives = [life(i) for i in range(want)]
moved = sum(len(set(l)) > 3 for l in lives)
print(f"{len(after)} frames after the split; {moved} of {want} copies kept playing; {len(set(lives))} different games")
sys.exit(0 if after and moved == want and len(set(lives)) == want else 1)
