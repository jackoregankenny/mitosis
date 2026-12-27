#!/bin/bash
# Provision an isolated Ubuntu host. No Go installation is required.
set -euo pipefail
cd "$(dirname "$0")"
if (( EUID != 0 )); then echo 'Run sudo ./prepare.sh' >&2; exit 2; fi
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a
arch=$(uname -m)
case "$arch" in
 aarch64)
  goarch=arm64
  sha=73ff6d342a3a318c8c233325dbcbc422ee40713ea174d53c190bf76cd2f6d19d
  kernelsha=10fb17188c2e9eaabe5eac159f24edd8314a263b3e2633b40eb7a4cfb76784d9
  gosha=f9d17b1a3568a74cf5ff519f43de64dd6b90460fb0fc875324b3df8aba991428 ;;
 x86_64)
  goarch=amd64
  sha=400ed33374acad0ab938d0462bfcc4b86a972ea0ae36c8caaab2cf9dc9df5d4a
  kernelsha=9cb9fd35172f639bbdf0ccde6274e0a13175efb8278117fc5d1b0db1f039afef
  gosha=625e6b3f7170876645a980a9c5813c1bba8b3182ba2d06f002b8dcbb599b9f1f ;;
 *) echo 'Unsupported architecture' >&2; exit 2 ;;
esac
test -c /dev/kvm && test -c /dev/net/tun && test -e /sys/fs/cgroup/cgroup.controllers || { echo 'Missing KVM, TUN or cgroup v2'; exit 2; }
sha256sum -c MANIFEST.sha256
timeout 240 apt-get -o Acquire::Retries=2 update
timeout 300 apt-get -y --no-install-recommends install ca-certificates curl python3 iproute2 busybox-static e2fsprogs tar gzip coreutils
tmp=$(mktemp -d /var/tmp/gate-prep.XXXXXXXX)
trap 'command rm -rf "$tmp"' EXIT
fetch(){
 curl --retry 2 --retry-max-time 240 -fsSL --max-time 180 "$1" -o "$tmp/$2"
 echo "$3  $tmp/$2" | sha256sum -c -
}
fetch "https://github.com/firecracker-microvm/firecracker/releases/download/v1.19.0/firecracker-v1.19.0-$arch.tgz" release "$sha"
fetch "https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/20261223-b7cee793f541-0/$arch/vmlinux-6.1.188" kernel "$kernelsha"
fetch "https://go.dev/dl/go1.26.12.linux-$goarch.tar.gz" go.tgz "$gosha"
tar xzf "$tmp/release" -C "$tmp"
tar xzf "$tmp/go.tgz" -C "$tmp"
mkdir -p official
for tool in firecracker jailer; do
 install -m755 "$tmp/release-v1.19.0-$arch/$tool-v1.19.0-$arch" "official/$tool"
done
install -m644 "$tmp/kernel" kernel
command cp -f sdk.go vs.go clients.sh "$tmp"
export PATH="$tmp/go/bin:$PATH" GOPATH="$tmp/gopath" GOCACHE="$tmp/cache" GOTOOLCHAIN=local CGO_ENABLED=0 GOFLAGS=-trimpath
export GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org
(cd "$tmp"; timeout 360 bash clients.sh)
install -m755 "$tmp/sdk" "$tmp/firectl" "$tmp/vs" .
sha256sum kernel official/firecracker official/jailer sdk firectl vs > prepared.sha256
