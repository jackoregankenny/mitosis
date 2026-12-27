"""Build test-only binaries with barriers around the publication of a recovery, and before that of a batch."""
from pathlib import Path
import subprocess as sp,sys,shutil
p=Path("src/keeper.blood")
original=p.read_text()
def barrier(name,indent):
 return ("""
if std.sys.Fs.exists("block-NAME") ?? false {
    let _ = mitosis.outside.open("waiting-NAME", .Appending) catch { _e => -1 }
    let empty: [u64; 1] = [0]
    while std.sys.Fs.exists("block-NAME") ?? false { let _ = mitosis.host.Libc.poll(mut empty, 0, 10) }
}
""".replace("NAME",name).strip().replace("\n","\n"+indent)+"\n"+indent)
a='if !mitosis.outside.rename(draft, "snapshots/$name")'
b='if !mitosis.outside.rename("making/${o.id}", "machines/${o.id}")'
c='let turn = mitosis.pool.share("pool.lock")?'
assert a in original and b in original
try:
 p.write_text(original.replace(c,barrier("turn"," "*16)+c).replace(a,barrier("save"," "*16)+a).replace(b,'''if (std.sys.Fs.exists("block-batch") ?? false) && !((mitosis.outside.open("first", .New) catch { _e => -1 }) >= 0) {
            '''+barrier("batch"," "*12)+'''
        }
        '''+b))
 for target in sys.argv[1:]:
  binary=Path("out/linux-arm64/mitosis" if target=="linux" else "out/mitosis")
  backup=binary.with_name("standard")
  binary.rename(backup)
  try:
   sp.run(["tools/build-linux.sh" if target=="linux" else "tools/build.sh"],check=True)
   binary.replace(binary.with_name("hooked"))
  finally:backup.replace(binary)
finally:p.write_text(original)
