#!/bin/bash
set -euo pipefail
go mod init gate
sdk=github.com/firecracker-microvm/firecracker-go-sdk@v1.0.1-0.20261110195418-ef254567cf5d
ctl=github.com/firecracker-microvm/firectl@v0.2.1-0.20261110195343-bca0fabfea7e
module_source() {
 go mod download -json "$1" | python3 -c 'import json,sys
m=json.load(sys.stdin)
if m.get("Sum")!=sys.argv[1]: raise SystemExit("Go module checksum mismatch")
print(m["Dir"])' "$2"
}
module_source "$sdk" 'h1:R5Kw9yhdgxYRh6yXiBLGfyRbgB8cqhuS4iOCP+a6hm0=' >/dev/null
go get "$sdk"
go mod verify
go build -o sdk sdk.go
go build -o vs vs.go
src=$(module_source "$ctl" 'h1:8NTM1tsZXRif1Mp+nJvmaUQlhIKeA6aFOPA39sWfFNI=')
out="$PWD"
(cd "$src"; go build -o "$out/firectl" .)
