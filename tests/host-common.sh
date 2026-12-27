# Sourced by jail.sh and tap.sh.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
[[ $(id -u) == 0 && $(uname) == Linux ]] || { echo "Run on Linux as root"; exit 1; }
arch=$(uname -m)
[[ $arch != aarch64 ]] || arch=arm64
dir=$PWD/out/linux-$arch
fc=${FC:-$dir/firecracker}
tmp=$(mktemp -d "${TMPDIR:-/var/tmp}/mitosis.XXXXXXXX") || exit 1
ns=mitosis-${BASHPID}
created=0
passed=0
failed=0
pids=()
cgs=()
check() {
 local label=$1
 shift
 if "$@"; then echo "ok $label"; ((passed+=1)); else echo "FAIL $label"; ((failed+=1)); fi
 return 0
}
stop_children() {
 local p path
 for p in "${pids[@]}"; do
   kill -KILL "$p" 2>/dev/null || true
   wait "$p" 2>/dev/null || true
 done
 pids=()
 for path in "${cgs[@]}"; do
   if [[ -d $path ]]; then rmdir "$path" || ((failed+=1)); fi
 done
 cgs=()
}
cleanup() {
 stop_children
 if ((created)); then ip netns del "$ns" || ((failed+=1)); fi
 command rm -rf -- "$tmp" || ((failed+=1))
 echo "$passed passed, $failed failed"
 ((failed==0)) || exit 1
}
trap cleanup EXIT
trap 'exit 1' INT TERM
newns() { ip netns add "$ns" && created=1; }
wait_socket() {
 for i in {1..100}; do [[ ! -S $1 ]] || return 0; sleep .05; done
 return 1
}
check namespace newns
