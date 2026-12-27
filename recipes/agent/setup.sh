#!/bin/sh
# Runs once, inside the machine that is being built. It puts in Claude Code, Codex, git, node and python.
# Both agents come from their makers, at a fixed version, and are checked against the sums that the makers publish.
set -eu
CLAUDE=2.1.352
CODEX=0.180.0
case "$(uname -m)" in
  aarch64)
    CLAUDE_FOR=linux-arm64-musl CLAUDE_SUM=25faf184d030daada8f53e358b7d54f6b1f57a2e0937d8d7f1423c9213caede4
    CODEX_FOR=aarch64-unknown-linux-musl CODEX_SUM=4ed8e88d543f90fb5d695303f739f3ec50a515cf1d8cf04f6c24e3d5c9b7409c ;;
  *) echo "this recipe has no sums for $(uname -m) yet" >&2; exit 1 ;;
esac
echo 'packages'
# Claude Code needs bash. The rest is what agents reach for.
apk add --no-cache -q bash=5.3.9-r2 sudo=1.9.17_p2-r4 git=2.56.1-r0 nodejs=26.15.1-r0 npm=12.2.3-r0 python3=3.14.11-r0 curl=8.24.0-r0 ripgrep=16.0.0-r0 libgcc=15.2.0-r9 libstdc++=15.2.0-r9 ca-certificates=20261020-r0
cd /root
fetch() { echo "$1"; curl -fsSL --retry 3 -o "$2" "$1"; echo "$3  $2" | sha256sum -c - >/dev/null || { echo "$1 is not what it should be" >&2; exit 1; }; }
fetch "https://downloads.claude.ai/claude-code-releases/$CLAUDE/$CLAUDE_FOR/claude" claude "$CLAUDE_SUM"
install -m 755 claude /usr/local/bin/claude
fetch "https://github.com/openai/codex/releases/download/rust-v$CODEX/codex-$CODEX_FOR.tar.gz" codex.tgz "$CODEX_SUM"
tar -xzf codex.tgz
install -m 755 "codex-$CODEX_FOR" /usr/local/bin/codex
command rm -f claude codex.tgz "codex-$CODEX_FOR"
# Claude Code refuses to run without asking when it is root, so the agent is somebody else.
adduser -D -u 1000 -s /bin/bash agent
echo 'agent ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/agent
mkdir -p /var/mitosis
chmod 700 /var/mitosis
chmod 755 /usr/local/lib/mitosis/live.py
ln -sf /usr/local/lib/mitosis/live.py /usr/local/bin/carry-on
claude --version
codex --version
