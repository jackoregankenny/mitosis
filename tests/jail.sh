#!/bin/bash
source "$(dirname "$0")/host-common.sh" || exit 1
reject() {
 local rc
 local key=$1
 shift
 perl -e 'alarm 5; exec @ARGV' "$@" >"$tmp/stdout" 2>"$tmp/error"
 rc=$?
 [[ $rc == 1 && -s $tmp/error ]] || return 1
 if [[ $1 == "$dir/jailer" ]]; then
   cp "$tmp/error" "$tmp/$key.actual"
 elif [[ -f $tmp/$key.actual ]]; then
   diff -u "$tmp/error" "$tmp/$key.actual"
 fi
}
same_ns() { [[ -e $1 && -e $2 && $(stat -Lc %i "$1") == "$(stat -Lc %i "$2")" ]]; }
different_ns() { [[ -e $1 && -e $2 ]] && ! same_ns "$1" "$2"; }
owned() { [[ $(stat -Lc '%u:%g:%a' "$1") == "65534:65534:$2" ]]; }
detached() {
 local bin=$1 tag=$2
 shift 2
 local root=$tmp/${fc##*/}/$tag/root child
 "$bin" "$@" --id "$tag" --daemonize --new-pid-ns -- --api-sock /run/api || return 1
 for i in {1..100}; do
   if [[ -s $root/${fc##*/}.pid ]]; then
     child=$(cat "$root/${fc##*/}.pid")
     if [[ $child =~ ^[1-9][0-9]*$ ]] && same_ns "/proc/$child/root" "$root"; then
       pids+=("$child")
       check "$tag PID namespace" different_ns "/proc/$child/ns/pid" /proc/self/ns/pid
       check "$tag stdin" same_ns "/proc/$child/fd/0" /dev/null
       check "$tag init" grep -Eq '^NSpid:.*[[:space:]]1$' "/proc/$child/status"
       wait_socket "$root/run/api"
       return $?
     fi
   fi
   sleep .05
 done
 return 1
}
group_run() {
 local bin=$1 tag=$2
 shift 2
 local mount key value version parent pid
 parent="mitosis-${BASHPID}-$tag"
 if [[ -f /sys/fs/cgroup/cgroup.controllers ]]; then
   mount=/sys/fs/cgroup
   version=2
   key=pids.max
   value=256
   if ! grep -qw pids "$mount/cgroup.subtree_control"; then
     echo "SKIP $tag pids controller not delegated"
     return 0
   fi
 else
   mount=$(awk '$3=="cgroup" && $4 ~ /(^|,)pids(,|$)/ { print $2; exit }' /proc/mounts)
   if [[ -z $mount ]]; then echo "SKIP $tag no pids hierarchy"; return 0; fi
   version=1
   key=pids.max
   value=256
 fi
 mkdir "$mount/$parent" || { check "$tag cgroup parent" false; return; }
 cgs+=("$mount/$parent/$tag" "$mount/$parent")
 "$bin" "$@" --id "$tag" --parent-cgroup "$parent" --cgroup-version "$version" --cgroup "$key=$value" -- --api-sock /run/api &
 pid=$!
 pids+=("$pid")
 check "$tag socket" wait_socket "$tmp/${fc##*/}/$tag/root/run/api"
 check "$tag membership" grep -qx "$pid" "$mount/$parent/$tag/cgroup.procs"
 check "$tag property" grep -qx "$value" "$mount/$parent/$tag/$key"
}
run() {
 local bin=$1 tag=$2
 local name=${fc##*/} root=$tmp/${fc##*/}/$2/root
 local args=(--exec-file "$fc" --uid 65534 --gid 65534 --chroot-base-dir "$tmp" --netns "/var/run/netns/$ns" --resource-limit no-file=512 --resource-limit fsize=8388608)
 check "$tag invalid-id" reject invalid-id "$bin" "${args[@]}" --id ../bad
 check "$tag invalid-limit" reject invalid-limit "$bin" "${args[@]}" --id bad --resource-limit no-file=-1
 check "$tag invalid-parent" reject invalid-parent "$bin" "${args[@]}" --id bad --parent-cgroup ../bad
 check "$tag invalid-version" reject invalid-version "$bin" "${args[@]}" --id bad --cgroup-version 3 --cgroup cpu.max=max
 "$bin" "${args[@]}" --id "$tag" -- --api-sock /run/api &
 local pid=$!
 pids+=("$pid")
 check "$tag API socket" wait_socket "$root/run/api"
 check "$tag kvm" test -c "$root/dev/kvm"
 check "$tag tun" test -c "$root/dev/net/tun"
 check "$tag urandom" test -c "$root/dev/urandom"
 check "$tag root" owned "$root" 700
 check "$tag run" owned "$root/run" 700
 check "$tag tun mode" owned "$root/dev/net/tun" 600
 check "$tag PID" grep -qx "$pid" "$root/$name.pid"
 check "$tag network" same_ns "/proc/$pid/ns/net" "/var/run/netns/$ns"
 check "$tag mounts" different_ns "/proc/$pid/ns/mnt" /proc/self/ns/mnt
 for item in Uid Gid; do check "$tag $item" grep -Eq "^${item}:[[:space:]]+65534" "/proc/$pid/status"; done
 check "$tag seccomp" grep -Eq '^Seccomp:[[:space:]]+2' "/proc/$pid/status"
 check "$tag limit" grep -Eq '^Max open files +512 +512' "/proc/$pid/limits"
 check "$tag environment" cmp /dev/null "/proc/$pid/environ"
 check "$tag fsize" grep -Eq '^Max file size +8388608 +8388608' "/proc/$pid/limits"
 check "$tag regular copy" cmp "$fc" "$root/$name"
 find "$root" -printf '%P %y %U:%G %m\n' | LC_ALL=C sort >"$tmp/$tag.tree"
 check "$tag daemon" detached "$bin" "$tag-daemon" "${args[@]}"
 group_run "$bin" "$tag-cg" "${args[@]}"
 check "$tag API" curl -fsS --max-time 3 --unix-socket "$root/run/api" http://localhost/
 if [[ $arch == arm64 ]]; then
   check "$tag MIDR" cmp /sys/devices/system/cpu/cpu0/regs/identification/midr_el1 "$root/sys/devices/system/cpu/cpu0/regs/identification/midr_el1"
 fi
}
run "$dir/jailer" same
mv "$tmp/same.tree" "$tmp/local.tree"
official=${OFFICIAL_JAILER:-$(command -v jailer || true)}
if [[ $official ]]; then
 stop_children
 command rm -rf -- "$tmp/${fc##*/}" || exit 1
 run "$official" same
 check tree diff -u "$tmp/same.tree" "$tmp/local.tree"
 for flag in --version --help; do
   check "$flag" diff -u <("$official" "$flag") <("$dir/jailer" "$flag")
 done
fi
