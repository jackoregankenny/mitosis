#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
out="$PWD/out/linux-x86_64"
mkdir -p "$out/dl"
tmp=$(mktemp -d "$out/build.XXXXXX")
mkdir -p "$tmp/drivers"
install -m 755 guest/init "$tmp/init"
install -m 755 "$out/agent" "$tmp/.agent"
cd "$out/dl"
base=https://dl-cdn.alpinelinux.org/alpine/v3.25
root=alpine-minirootfs-3.25.1-x86_64.tar.gz
linux=linux-virt-7.3.11-r0.apk
[ -f "$root" ] || curl -fsSLo "$root" "$base/releases/x86_64/$root"
[ -f "$linux" ] || curl -fsSLo "$linux" "$base/main/x86_64/$linux"
echo "b1382140c8e6c1b83d2aa7a1e2f1ea96d049110e9e75f79ea64af63ec0fa5a53  $root" | shasum -a 256 -c -
echo "f74b08817b02fba8ec093c3c56f637b40bc6e059fc4543b404e67883f63654b6  $linux" | shasum -a 256 -c -
bsdtar -xOf "$linux" boot/vmlinuz-virt > "$out/vmlinuz"
bsdtar -cf "$tmp/root.cpio" --format=newc "@$root"
for m in virtio_blk failover net_failover virtio_net af_packet virtio_balloon crc16 mbcache jbd2 ext4; do
  bsdtar -xOf "$linux" "*/$m.ko.gz" > "$tmp/drivers/$m.ko.gz"
  gzip -d "$tmp/drivers/$m.ko.gz"
done
cd "$tmp"
bsdtar -cf init.cpio --format=newc --uid 0 --gid 0 init drivers .agent
cat root.cpio init.cpio | gzip -1 > "$out/initrd.gz"
