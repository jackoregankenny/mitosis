#!/bin/sh
# Fetches firecracker-go-sdk and firectl at pinned commits into out/.clients and builds them for macOS.
# Neither project is changed. Three libraries that they need exist for Linux only in part: go.mod is told to use copies
# of these with one file more, from tests/clients/macos. The names in it compile, and fail when used.
set -eu
cd "$(dirname "$0")"; HERE=$PWD; cd ../..; C=$PWD/out/.clients
mkdir -p "$C/src" "$C/bin"
export GOPATH="$C/go" GOMODCACHE="$C/go/mod" GOCACHE="$C/go/cache" GOFLAGS=-modcacherw GOTOOLCHAIN=local
fetch() { # NAME COMMIT
  if [ ! -d "$C/src/$1" ]; then
    git init -q "$C/src/$1"
    git -C "$C/src/$1" fetch -q --depth 1 "https://github.com/firecracker-microvm/$1" "$2"
    git -C "$C/src/$1" checkout -q FETCH_HEAD
  fi
  [ "$(git -C "$C/src/$1" rev-parse HEAD)" = "$2" ] && [ -z "$(git -C "$C/src/$1" status --porcelain)" ] || { echo "$1 is not the pinned source" >&2; exit 1; }
  command cp -f "$C/src/$1/go.mod" "$C/$1.mod"; command cp -f "$C/src/$1/go.sum" "$C/$1.sum"
  for lib in github.com/containernetworking/plugins:ns:pkg/ns github.com/vishvananda/netlink:netlink:. golang.org/x/sys:unix:unix; do
    path=${lib%%:*}; rest=${lib#*:}; file=${rest%%:*}; to="$C/deps/$1/$path"
    if [ ! -d "$to" ]; then
      from=$(cd "$C/src/$1" && go mod download -json "$path@$(go list -m -f '{{.Version}}' "$path")" | sed -n 's/.*"Dir": "\(.*\)".*/\1/p')
      mkdir -p "$(dirname "$to")"; command cp -R "$from" "$to"
    fi
    command cp -f "$HERE/macos/$file.go" "$to/${rest#*:}/zz_macos.go"
    [ $file != unix ] || sed -i '' 's/^func Mount(\(.* dir string\)/func mountOfDarwin(\1/' "$to/unix/syscall_bsd.go" "$to"/unix/zsyscall_darwin_*.go
    echo "replace $path => $to" >> "$C/$1.mod"
  done
}
fetch firecracker-go-sdk ef254567cf5dfd40e096e6e8a7a32c25937463e0   # The last one: the project ended on 10 November 2026.
fetch firectl bca0fabfea7e8076263f1aec3984573f652d1a5b              # The last one too. It uses version 1.0.0 of the SDK.
(cd "$C/src/firecracker-go-sdk" && go build -modfile="$C/firecracker-go-sdk.mod" ./...)
(cd "$C/src/firectl" && go build -modfile="$C/firectl.mod" -o "$C/bin/firectl" .)
