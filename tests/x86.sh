#!/bin/sh
# An Alpine host under TCG runs the monitor with KVM.
set -eu
cd "$(dirname "$0")/../out/linux-x86_64"
kernel=dl/linux-virt-7.3.11-r0.apk
busy=dl/busybox-static-1.38.0-r13.apk
[ -f "$busy" ] || curl -fsSLo "$busy" "https://dl-cdn.alpinelinux.org/alpine/v3.25/main/x86_64/${busy##*/}"
echo "5822fd18865b838db1b7a803084e9c54c72055d6d471d2482ac2444315a6a41d  $busy" | shasum -a 256 -c -
host=$(mktemp -d host.XXXXXX)
mkdir -p "$host/bin" "$host/dev" "$host/proc" "$host/sys" "$host/tmp"
bsdtar -xOf "$busy" bin/busybox.static > "$host/bin/busybox"
chmod +x "$host/bin/busybox"
ln "$host/bin/busybox" "$host/bin/sh"
for m in irqbypass kvm kvm-amd; do
    bsdtar -xOf "$kernel" "*/$m.ko.gz" > "$host/$m.ko.gz"
    gzip -d "$host/$m.ko.gz"
done
mkdir -p "$host/lib"
bsdtar -xOf dl/alpine-minirootfs-3.25.1-x86_64.tar.gz ./lib/ld-musl-x86_64.so.1 > "$host/lib/ld-musl-x86_64.so.1"
chmod +x "$host/lib/"*
while read -r sha apk; do
    [ -f "dl/$apk" ] || curl -fsSLo "dl/$apk" "https://dl-cdn.alpinelinux.org/alpine/v3.25/main/x86_64/$apk"
    echo "$sha  dl/$apk" | shasum -a 256 -c -
    bsdtar -xf "dl/$apk" -C "$host" --exclude '.SIGN*' --exclude '.PKGINFO'
done <<'PACKAGES'
36aee186fa374692a3450e36da5aad3c89730a26bed9c12721514ba76c07b8d9  e2fsprogs-1.47.4-r0.apk
fcb06a8568fda76828ce397e9b521cb30161adb9d9aebb93fd32784caaf810d5  e2fsprogs-libs-1.47.4-r0.apk
8d8dba04a09fb82112933432d3e254b6a11a4f12022da3845eb4a50772a7e03a  libblkid-2.42.4-r3.apk
cabba48c794d9cf74f74b6d2455c3337ccda190aa328e3ddc51f3c920b72a1cf  libcom_err-1.47.4-r0.apk
d1a8276a8f57514f5a35dc8fca7b6ecea109ce5f6e228ebd6278eca5aa8ec561  libuuid-2.42.4-r3.apk
fc55659af035ee48370ec45d60e14d4c5d4aa332fd9836663216e96663fce587  libeconf-0.8.8-r0.apk
PACKAGES
cp vmlinuz initrd.gz mitosis "$host/"
cat >"$host/init" <<'INIT'
#!/bin/sh
export PATH=/bin
/bin/busybox --install -s /bin
mount -t devtmpfs dev /dev
mount -t proc proc /proc
mount -t sysfs sys /sys
insmod irqbypass.ko
insmod kvm.ko
insmod kvm-amd.ko
truncate -s 32M /disk
/sbin/mke2fs -F -t ext4 -q /disk || poweroff -f
/mitosis freeze /vmlinuz /initrd.gz /snap --net --disk /disk \
    --setup 'uname -m; ip link show eth0; mount -t ext4 /dev/vda /mnt && echo disk-marker >/mnt/value && sync && umount /mnt; ls /sys/bus/acpi/devices; dmesg | grep -Ei "vmgenid|ACPI Error|kvm-clock"' &&
/mitosis fork /snap 2 'mount -t ext4 /dev/vda /mnt && cat /mnt/value && umount /mnt; echo restored-{}; head -c 16 /dev/urandom | od -An -tx1; cat /sys/firmware/acpi/interrupts/gpe00; dmesg | grep -Ei "reseed|vmgen|ACPI.*error"' &&
echo FORK_OK
echo "poweroff -f" | /mitosis fork /snap && echo POWERED_OFF
poweroff -f
INIT
chmod +x "$host/init"
(cd "$host" && find . | cpio -o -H newc >../host.cpio)
gzip -1c host.cpio >host.gz
perl -e 'alarm 180; exec @ARGV' qemu-system-x86_64 -accel tcg,thread=single -cpu max,vendor=AuthenticAMD,+svm \
    -smp 2 -m 2816 -nographic -no-reboot -nic none -kernel vmlinuz -initrd host.gz \
    -append 'console=ttyS0 quiet panic=1' >smoke.log 2>&1
cat smoke.log
grep -q '^FORK_OK' smoke.log
[ "$(grep -c 'ms.*disk-marker' smoke.log)" -ge 2 ]
grep -q 'state UP' smoke.log
grep -q '2 of 2 answered' smoke.log
[ "$(grep -c 'crng reseeded due to virtual machine fork' smoke.log)" = 2 ]
[ "$(grep -E '^ [0-9a-f]{2} ' smoke.log | sort -u | wc -l)" -eq 2 ]
grep -q 'POWERED_OFF' smoke.log
