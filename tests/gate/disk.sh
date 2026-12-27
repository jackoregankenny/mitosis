#!/bin/bash
set -eu
mkdir -p tree/{proc,dev,sys,bin,tmp}
command cp -f "$(which busybox)" tree/bin/
ln -s busybox tree/bin/sh
command cp -f "$1/init" tree/
command cp -f "$1/vs" tree/bin/
command cp -f "$(which curl)" tree/bin/
for lib in $(ldd "$(which curl)" | awk '/=> \//{print $3} $1 ~ /^\//{print $1}'); do
 command cp -f --parents "$lib" tree/
done
truncate -s 96M base
mkfs.ext4 -q -F -d tree base
python3 "$1/initrd.py"
