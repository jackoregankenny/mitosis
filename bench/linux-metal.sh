#!/bin/sh
# Runs every suite, and then the search for hanging guests, on an ARM64 Linux server of its own. See docs/linux.md.
#   On the Mac:     bench/linux-metal.sh pack            writes out/linux-metal.tgz
#   On the server:  tar -xzf linux-metal.tgz && sudo ./linux-metal/bench/linux-metal.sh
# The second one takes about 80 minutes, and leaves linux-metal-logs.tgz beside the folder. MINUTES (60) is the length of the
# search. API_COPIES (20), INFRA_COPIES (50), SANDBOX_COPIES (8) and HANG_COPIES (8) are how many machines each suite makes at once.
set -u
cd "$(dirname "$0")/.."
if [ "${1:-}" = pack ]; then
  set -e
  for f in linux-arm64/mitosis initrd.gz vmlinuz disk vmlinux-6.1.188; do [ -f out/$f ] || { echo "out/$f is missing. docs/linux.md says how to make it."; exit 1; }; done
  T=$(mktemp -d); trap 'command rm -rf "$T"' EXIT; mkdir -p "$T/linux-metal/out"
  tar --exclude __pycache__ -cf - tests clients bench | tar -xf - -C "$T/linux-metal"
  for f in linux-arm64/mitosis initrd.gz vmlinuz disk vmlinux-6.1.188; do ln -s "$PWD/out/$f" "$T/linux-metal/out/$(basename $f)"; done
  COPYFILE_DISABLE=1 tar --no-xattrs --uid 0 --gid 0 --uname root --gname root -czLf out/linux-metal.tgz -C "$T" linux-metal
  du -h out/linux-metal.tgz; exit
fi
[ "$(uname -s) $(uname -m)" = "Linux aarch64" ] || { echo "This needs Linux on ARM64."; exit 1; }
[ "$(id -u)" = 0 ] || { echo "Run this as root."; exit 1; }
[ -e /dev/kvm ] || { echo "There is no /dev/kvm. Is this a bare-metal server?"; exit 1; }
for x in python3 timeout tar; do command -v $x >/dev/null || { echo "$x is missing."; exit 1; }; done
HERE=$PWD; L=$HERE/linux-metal-logs; mkdir -p "$L"; bad=0; image=; follow=
tidy() {
  [ -z "$follow" ] || kill "$follow" 2>/dev/null
  [ -z "$image" ] || { umount "$HERE/out" 2>/dev/null; command rm -f "$image"; }
}
trap tidy EXIT; trap 'exit 1' INT TERM

fallocate -d out/disk  # The archive has its holes filled with zeros.
# Copies of a disk are only cheap, and only tested as they should be, on a file system that can share blocks.
if ! cp --reflink=always out/initrd.gz out/reflink 2>/dev/null && [ -z "${NO_IMAGE:-}" ]; then
  command -v mkfs.xfs >/dev/null || { echo "This file system cannot share blocks between files. Install xfsprogs, or set NO_IMAGE=1 to go on without."; exit 1; }
  image=$HERE/out.xfs; truncate -s 40G "$image"; mkfs.xfs -q "$image" && mount -o loop "$image" /mnt && cp --sparse=always out/* /mnt/ && umount /mnt && mount -o loop "$image" out || exit 1
fi
command rm -f out/reflink

{ date -u; uname -srvm; grep PRETTY /etc/os-release; echo "inside: $(systemd-detect-virt 2>/dev/null)"; echo "page size $(getconf PAGESIZE)"; nproc; free -m; lscpu
  uptime; cat /sys/kernel/mm/transparent_hugepage/enabled; df -hT out; dmesg | grep -i -E 'kvm|gic' ; } > "$L/host" 2>&1
# "none" is what this script is for. Inside a virtual machine the results are about that machine's host, too.
grep '^inside' "$L/host"
[ "$(getconf PAGESIZE)" = 4096 ] || echo "Warning: Mitosis was only ever tested on hosts with 4 KB pages."
mountpoint -q /sys/kernel/debug || mount -t debugfs none /sys/kernel/debug
dmesg --follow > "$L/dmesg" 2>/dev/null & follow=$!

run() { # name, limit in seconds, command
  name=$1 limit=$2; shift 2; began=$(date +%s)
  timeout -k 10 "$limit" "$@" > "$L/$name" 2>&1; code=$?
  [ $code = 0 ] || bad=1
  echo "$name: $([ $code = 0 ] && echo ok || echo "FAILED ($code)"), $(($(date +%s) - began)) s" | tee -a "$L/summary"
  # A suite that was cut off may leave machines behind. They all run from this folder.
  for p in $(pgrep -x mitosis); do case "$(readlink /proc/$p/exe)" in "$HERE"/out/*) kill -9 "$p";; esac; done
}
if command -v cc >/dev/null && cc -O2 -o out/kvm-memory bench/kvm-memory.c 2> "$L/cc"; then :; fi
if [ -x out/kvm-memory ]; then
  run kvm-info 60 out/kvm-memory info
  run kvm-cost 300 out/kvm-memory cost
  run kvm-turns 300 out/kvm-memory turns 0 1024
  run kvm-vmid 120 out/kvm-memory vmid 30
  run kvm-cow 180 out/kvm-memory cow 60 out/kvm-memory.data 8192
else echo "kvm-memory: skipped, there is no C compiler" | tee -a "$L/summary"; fi
run api 1200 env COPIES="${API_COPIES:-20}" python3 tests/api.py
run infra 1200 env COPIES="${INFRA_COPIES:-50}" python3 tests/infra.py
run firecracker 1200 python3 tests/firecracker.py out/vmlinux-6.1.188
if command -v uv >/dev/null; then run sandbox 1200 env COPIES="${SANDBOX_COPIES:-8}" python3 tests/sandbox.py
else echo "sandbox: skipped, uv is not installed" | tee -a "$L/summary"; fi
MINUTES=${MINUTES:-60}
run hang $((MINUTES * 60 + 900)) env COPIES="${HANG_COPIES:-8}" LOGS="$L/hang.d" python3 tests/hang.py "$MINUTES"
tail -1 "$L/hang"
uptime >> "$L/host"
tar -czf "$HERE/../linux-metal-logs.tgz" -C "$HERE" linux-metal-logs
echo "The logs are in $(cd "$HERE/.." && pwd)/linux-metal-logs.tgz"; exit $bad
