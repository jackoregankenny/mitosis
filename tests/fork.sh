#!/bin/bash
# Freezes Linux once, wakes 100 copies at a time, and checks that they are correct and separate.
# macOS allows 128 virtual machines in all, and one that can hold others (as Lima's may) takes many of them.
# If hv_vm_create is refused, close those, or set COPIES to fewer.
set -u
N=${COPIES:-100}
cd "$(dirname "$0")/.."
S=$(mktemp -d)/snap; trap 'rm -rf "$(dirname "$S")"' EXIT
bad=0; check() { if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "FAIL  $1: got $2, wanted $3"; bad=1; fi; }
rows() { ./out/mitosis fork "$S" "$N" "$1" 2>&1 | awk -F'\t' 'NF>2'; }
./out/mitosis freeze out/vmlinuz out/initrd.gz "$S" || exit 1
before=$(shasum "$S/memory")
check "every copy does its own work"       "$(rows 'echo $(({}*7))' | awk -F'\t' '$3==$1*7' | wc -l | tr -d ' ')" "$N"
check "copies do not see each other"       "$(rows 'echo {} >/tmp/x; sleep 1; cat /tmp/x' | awk -F'\t' '$3==$1' | wc -l | tr -d ' ')" "$N"
check "random numbers differ"              "$(rows 'cat /proc/sys/kernel/random/uuid' | awk -F'\t' '{print $3}' | sort -u | wc -l | tr -d ' ')" "$N"
check "the kernel knows it was copied"     "$(rows 'dmesg | grep -c "crng reseeded due to virtual machine fork"' | awk -F'\t' '$3==1' | wc -l | tr -d ' ')" "$N"
check "the frozen machine is unchanged"    "$(shasum "$S/memory")" "$before"
head -c 5000 "$S/state" > "$S/cut"; mv "$S/cut" "$S/state"
check "a damaged snapshot is refused"      "$(./out/mitosis fork "$S" 1 true 2>&1 | grep -c 'damaged')" 1
check "nothing is left running"            "$(pgrep -f "$S" | wc -l | tr -d ' ')" 0
exit $bad
