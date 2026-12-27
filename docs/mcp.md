# Give an agent a machine

**Before you copy a machine** — Firecracker snapshots and the CLI commands `mitosis freeze` and `mitosis fork` do not check for logins. Every snapshot and fork copies API keys passed into the guest as environment variables. Start from a clean machine before sharing a copy.

Build the current guest and host first. Use a fresh folder so the guest has terminal support.

```sh
./tools/build-linux.sh && ./guest/build.sh && ./tools/build.sh
./out/mitosis serve "$HOME/machines" out/vmlinuz out/initrd.gz
```

Leave that running. In another terminal, try these from the same checkout.

```sh
./out/mitosis call "$HOME/machines" make '{"from":"base","env":["COLOR=blue"]}'
./out/mitosis shell "$HOME/machines" ID
```

Replace ID with the id from make. Try `echo "$COLOR"`, then `exit`.
For a single command use `mitosis call DIR run '{"id":"ID","command":"pwd"}'`.
The other commands are `mitosis mcp DIR` and `mitosis shell DIR ID`.
Prefix any of these with `--on NAME` after the binary. In Blood the entry points are
`mitosis.remote.run(host, args)` and `mitosis.mcp.shell(dir, id)`.

## Another computer

Install the matching mitosis on the other computer's SSH PATH. On ARM64 Linux use
`out/linux-arm64/mitosis` and an account with access to /dev/kvm.
Start serve there with a guest built for that host. Use its folder, relative to the SSH login directory or absolute.

```sh
./out/mitosis --on user@box call machines make '{"from":"base"}'
./out/mitosis --on user@box shell machines ID
./out/mitosis --on user@box mcp machines
```

SSH carries stdin and stdout. The remote mitosis opens the socket there. No port to open.
Use your usual SSH host checks and sign-in. Snapshots stay on one host. Build them again when you switch CPU or hypervisor.
The client leaves serve under your control so you choose the kernel, disk, folder and lifetime.

## Connect a client

Pick one of these. Run it from this checkout.

```sh
claude mcp add --transport stdio mitosis -- "$PWD/out/mitosis" mcp "$HOME/machines"
codex mcp add mitosis -- "$PWD/out/mitosis" mcp "$HOME/machines"
```

For Cursor, put this in .cursor/mcp.json with your own absolute paths.

```json
{"mcpServers":{"mitosis":{"command":"/path/to/out/mitosis","args":["mcp","/path/to/machines"]}}}
```

For the remote example use `--on user@box mcp machines` as the arguments.
See [Claude Code](https://code.claude.com/docs/en/mcp), [Codex](https://developers.openai.com/codex/mcp/)
and [Cursor](https://cursor.com/docs/context/mcp).
We use [MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/lifecycle)
over stdio and also answer the older initialize handshake.

Ask the agent to make a machine, run a test, fork two copies and delete all three when done.
For a long job, call session with the machine id and action start. Use send with literal text
including a trailing newline, read for more output and stop to hang up. One shell per machine per MCP connection.
Each reply has output, running and exit_code. Only a guest exit supplies a code. Send at most 32 KiB at once.
The shell keeps its folder, variables and jobs. Stop or disconnect to end the shell and its detached jobs.
This needs a guest kernel with PID namespaces. Rebuild the guest and start with a fresh base.
Cancelling run closes the command connection. Cancelling a session read leaves the shell open.
The interactive terminal filters control strings and terminal queries. Some terminal features will be unavailable.
Use run for separate commands with a 60 second timeout and up to 2,500 bytes each of stdout and stderr. File tools handle text.
Replies cut off after about 32 KiB. Input lines can be up to 256 KiB.

## Limits

Use a separate serve folder for agents. They can see every machine in it, and delete all but a private home.
The defaults count all machines and snapshots in that folder, including base.
To change them, put this in DIR/mcp.json on the host running serve.

```json
{"machines":8,"ttl_s":900,"snapshots":8}
```

With these settings, agents can have at most eight machines. They all end within 900 seconds
after the last creation request. A fork cannot outlive its parent’s deadline. Starting from a saved
snapshot gets a fresh lifetime within the same count. Use matching client and server versions.
make and fork accept a shorter ttl_s. Internet starts off unless requested. Copies keep the parent's internet setting.
Run and shell inherit the saved folder and environment. Values supplied through MCP override those settings and follow forks. These overrides stay out of saved snapshots.
Snapshots last until you remove them. Counts do not limit disk bytes. Other API clients can bypass these limits.
Only run code you trust.

## Forking from inside (design only)

Keep it off unless the person opts in at creation. Add a dedicated guest request with no paths or API access.
The keeper would identify the caller from its connection and reserve one slot in a host-side family budget
before capture. Allow at most four descendants and two generations. Children inherit the earlier expiry,
the same or fewer network rights and the remaining shared budget. Never reset that budget on restore.
