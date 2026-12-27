#!/bin/sh
# Builds the guest: Alpine's stock kernel, and its root file system as an in-memory disk with our /init.
set -eu
cd "$(dirname "$0")"
OUT=../out; TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
mkdir -p "$OUT" dl
B=https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/aarch64
ROOTFS=alpine-minirootfs-3.25.1-aarch64.tar.gz
[ -f dl/vmlinuz-virt ] || curl -fsSL -o dl/vmlinuz-virt "$B/netboot-3.25.1/vmlinuz-virt"
[ -f "dl/$ROOTFS" ] || curl -fsSL -o "dl/$ROOTFS" "$B/$ROOTFS"
echo "ec3045bc27d4fdb0a6f4405f7f8a71058477832225c03f853f062e949d442964  dl/$ROOTFS" | shasum -a 256 -c -
# Alpine's installer has the disk and network drivers for this very kernel. ext4 is added by disk.sh, once it exists.
[ -f dl/initramfs-virt ] || curl -fsSL -o dl/initramfs-virt "$B/netboot-3.25.1/initramfs-virt"
echo "bcb5d2b6662334fe1aaa75b1d04e0a7f66215bc8594b6f25e2c112c1b28dc2be  dl/initramfs-virt" | shasum -a 256 -c -
mkdir -p "$TMP/x" "$TMP/drivers"
bsdtar -xf dl/initramfs-virt -C "$TMP/x" 'usr/lib/modules/*'
for m in virtio_mmio virtio_blk failover net_failover virtio_net af_packet virtio_balloon squashfs; do
  find "$TMP/x" -name "$m.ko" -exec cp {} "$TMP/drivers/" \;
done
[ ! -d dl/ext4 ] || cp dl/ext4/*.ko "$TMP/drivers/"
install -m 755 init "$TMP/init"
# What the control API talks to. Without it `mitosis serve` does not work, and everything else does.
AGENT=; [ ! -f ../out/agent ] || { AGENT=.agent; install -m 755 ../out/agent "$TMP/.agent"; }
# The kernel reads several archives laid end to end. bsdtar keeps the owners recorded in Alpine's.
bsdtar -cf "$TMP/root.cpio" --format=newc "@dl/$ROOTFS"
(cd "$TMP" && bsdtar -cf init.cpio --format=newc --uid 0 --gid 0 init drivers $AGENT)
cat "$TMP/root.cpio" "$TMP/init.cpio" | gzip -1 > "$OUT/initrd.gz"
cp dl/vmlinuz-virt "$OUT/vmlinuz"
ls -la "$OUT"
