#!/bin/bash
source "$(dirname "$0")/host-common.sh" || exit 1
check create ip -n "$ns" tuntap add dev testtap mode tap
check link ip -n "$ns" link set testtap up
start() {
 ip netns exec "$ns" "$fc" --api-sock "$tmp/$1" &
 pids+=("$!")
 wait_socket "$tmp/$1"
}
put() {
 local status
 status=$(curl --max-time 3 -sS -o "$tmp/reply" -w '%{http_code}' --unix-socket "$tmp/$1" -X PUT http://localhost/network-interfaces/eth0 -H 'Content-Type: application/json' -d "{\"iface_id\":\"eth0\",\"host_dev_name\":\"$2\"}") || return 1
 [[ $status == "$3" ]] || { cat "$tmp/reply"; return 1; }
}
check first-api start api
check absent put api absent 400
check attach put api testtap 204
check second-api start second
check busy put second testtap 400
check user-mode put second mitosis 204
# A jailed guest uses a separate TAP in the same network namespace.
boot_ping() {
 local root=$tmp/${fc##*/}/ping/root sock=$tmp/${fc##*/}/ping/root/run/api
 ip -n "$ns" tuntap add dev pingtap mode tap user 65534 || return 1
 ip -n "$ns" addr add 10.0.2.2/24 dev pingtap || return 1
 ip -n "$ns" link set pingtap up || return 1
 "$dir/jailer" --exec-file "$fc" --uid 65534 --gid 65534 --chroot-base-dir "$tmp" --netns "/var/run/netns/$ns" --id ping -- --api-sock /run/api >"$tmp/console" 2>&1 &
 pids+=("$!")
 wait_socket "$sock" || { cat "$tmp/console"; return 1; }
 install -m644 out/vmlinuz "$root/kernel" && install -m644 out/initrd.gz "$root/initrd" || return 1
 request() {
   curl --max-time 5 --fail-with-body -sS --unix-socket "$sock" -X PUT "http://localhost/$1" -H 'Content-Type: application/json' -d "$2"
 }
 request boot-source '{"kernel_image_path":"/kernel","initrd_path":"/initrd","boot_args":"console=ttyS0 panic=-1"}' &&
 request network-interfaces/eth0 '{"iface_id":"eth0","host_dev_name":"pingtap","guest_mac":"02:4d:49:54:4f:15"}' &&
 request actions '{"action_type":"InstanceStart"}' &&
 perl -e 'alarm 35; exec @ARGV' bash -c 'until ip netns exec "$1" ping -c1 -W1 10.0.2.15; do sleep .2; done' _ "$ns" && return 0
 cat "$tmp/console"
 return 1
}
check jailed-guest-ping boot_ping
