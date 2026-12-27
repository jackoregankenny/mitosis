#!/bin/sh
# Builds out/disk: an ext4 disk with Alpine and the packages named on the command line, made by a Mitosis machine.
# macOS can open neither ext4 nor Alpine's driver archive, but a guest can open both.
#   guest/disk.sh nodejs git
#   guest/disk.sh agent           what coding agents expect: bash, python3, pip, git, node, npm, curl and sudo without a password
#   DISK=out/other guest/disk.sh  makes that file instead of out/disk
set -eu
cd "$(dirname "$0")/.."
command -v expect >/dev/null
AGENT=
if [ "${1:-}" = agent ]; then shift; AGENT=1; set -- bash python3 py3-pip git nodejs npm curl ca-certificates sudo "$@"; fi
export PORT="${PORT:-18080}" PACKAGES="$*" AGENT DISK="${DISK:-out/disk}"
MIRROR=https://dl-cdn.alpinelinux.org/alpine/v3.25
LIB='
  set timeout 300
  proc cmd {c} {
    send "$c && echo do\"\"ne\r"
    expect -brace { "\ndone" {} "mitosis# " { puts "\nFAILED: $c"; exit 1 } timeout { puts "\nTIMED OUT: $c"; exit 1 } eof { exit 1 } }
    expect "mitosis# "
  }
  proc finish {} { send "exit\r"; expect eof; exit [lindex [wait] 3] }'
if [ ! -f guest/dl/ext4/ext4.ko ]; then
  [ -f guest/dl/modloop-virt ] || curl -fsSL -o guest/dl/modloop-virt "$MIRROR/releases/aarch64/netboot-3.25.1/modloop-virt"
  # The guest opens the archive and hands the drivers over through its network.
  expect -c "$LIB"'
    spawn ./out/mitosis run out/vmlinuz out/initrd.gz --disk guest/dl/modloop-virt --port $env(PORT):80
    expect "mitosis# "
    cmd "insmod /drivers/squashfs.ko && mount -t squashfs /dev/vda /mnt && mkdir /k"
    cmd "cp \$(find /mnt -name ext4.ko* -o -name jbd2.ko* -o -name mbcache.ko* -o -name crc16.ko*) /k/ && tar -cf /k.tar -C /k ."
    cmd "(nc -l -p 80 < /k.tar &) && sleep 0.2"
    exec sh -c "nc 127.0.0.1 $env(PORT) </dev/null > guest/dl/ext4.tar"
    finish' </dev/null
  mkdir -p guest/dl/ext4
  tar -xf guest/dl/ext4.tar -C guest/dl/ext4
  gunzip -f guest/dl/ext4/*.gz 2>/dev/null || true
  rm -f guest/dl/ext4.tar
  ./guest/build.sh >/dev/null
fi
# Sparse: it only takes the space that gets used.
rm -f "$DISK"
dd if=/dev/zero of="$DISK" bs=1 count=0 seek=4g 2>/dev/null
expect -c "$LIB"'
  spawn ./out/mitosis run out/vmlinuz out/initrd.gz --disk $env(DISK) --net
  expect "mitosis# "
  cmd "apk add -q --no-progress e2fsprogs"
  cmd "mkfs.ext4 -q -E lazy_itable_init=0 /dev/vda && mount -t ext4 /dev/vda /mnt"
  cmd "mkdir -p /mnt/etc/apk && cp -r /etc/apk/keys /etc/apk/repositories /mnt/etc/apk/"
  cmd "apk add -q --no-progress --root /mnt --initdb alpine-base $env(PACKAGES)"
  if {$env(AGENT) ne ""} {
    # Lets pip install beside the packages of Alpine. In a sandbox that is thrown away it does no harm.
    cmd "echo \"user ALL=(ALL) NOPASSWD: ALL\" > /mnt/etc/sudoers.d/user && chmod 440 /mnt/etc/sudoers.d/user"
    cmd "printf \"\[global\]\\nbreak-system-packages = true\\n\" > /mnt/etc/pip.conf && cat /mnt/etc/pip.conf"
  }
  cmd "df -h /mnt && umount /mnt"
  finish' </dev/null
ls -lh "$DISK"; du -h "$DISK"
