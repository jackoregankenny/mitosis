# Agents in machines

Three ways to put a coding agent (Claude Code or Codex) in a Mitosis machine:

- run one inside
- hand it a job
- move the one you're talking to

## Set it up once

Experimental. Real login remains unverified. Run `export PATH="$PWD/out:$PATH"` at the checkout root in both shells before using the examples.

```sh
mitosis serve ~/machines out/vmlinuz out/initrd.gz --disk out/disk    # leave this running
tools/agent_machine.py ~/machines                                     # makes the saved machine "agent", downloads about 400 MB
mitosis move ~/code/shop --task "carry on"                            # review the list and follow the guest CLI
```

A local move without a key uses one long-lived private home per server directory.
Sign in on the guest terminal once. Each project has a separate workspace ID.
Projects run as the same unprivileged user and can see each other and use the login.
Only move trusted projects below your home. A second move to the same folder fails.
Use `--separate` with an API key for isolation. A private home cannot fork or save.

Read [sign-in options and limitations](signin.md) before trying it. Browser completion is unverified.
For unattended runs, use `mitosis login` with an API key or set `ANTHROPIC_API_KEY` or
`CODEX_API_KEY`. Delete `~/machines/login` to remove saved API keys. See [remove access](signin.md#remove-access) to delete the private home. Mitosis does not use this computer's CLI login.

## Stopping and restarting

Stopping the server leaves the home machine running. Start the server again with
the same directory and disk to reconnect. The machine and the synthetic CLI login
survived this test. Pausing also retains the machine in memory.

Restarting the Mac ends the running machine. This checkout cannot restore it.
Return projects first. You must sign in again after a reboot. If old records
remain, keep the state directory for recovery and use a fresh server directory
and agent template. Do not copy a signed-in disk into another machine.

## Hand off a job

```sh
mitosis handoff ~/code/shop "make the tests pass"
```

- A separate machine gets a copy of the folder, and an agent gets to work in it.
- You see what it does while it does it. Ctrl-C stops the agent but not the machine. `mitosis move --back ID --end` gets what it did
  so far and ends the machine.
- You get a patch at the end, and the line that applies it. Your files don't change until you run that line.
- Want a git branch as well? Add `--branch agent/tests`.
- Your own agent can run this command too.

## Move in

```sh
mitosis move ~/code/shop --task "carry on, and run the whole test suite"
```

- Takes the last conversation in that folder, all of it. No summary.
- The agent continues at the same path. A paused home resumes on move.
- It shows you what goes and what stays, then asks.
- Say more to it: `mitosis tell ID "now fix the docs"`
- Bring it back: `mitosis move --back ID`. You get the changes as a patch, and the conversation next to the old one.
- The old conversation is still there, just as it was.

Tell your agent "move into a machine and carry on there" and it can run this itself, with `--yes`. The move then waits until it
ends its turn, so nothing is copied halfway.

**Split it with an API key.** Same memory, a job each:

```sh
mitosis move ~/code/shop --separate --task "try it with SQLite" --task "try it with Postgres"
```

**Another computer.** `mitosis move ~/code/shop --on vps` goes over ssh to a Mitosis server there. The folder, conversation, and any supplied API key leave
this computer, so somebody has to type yes on a terminal. An agent that tries it for itself is told to ask you.

## Run one inside

```sh
mitosis move ~/code/shop          # or start with a handoff, and add --keep
mitosis tell ID "what's in here?"
```

For a separate machine, from a terminal inside it run `carry-on` as root. The CLI may ask whether to trust the project or use a key.

## What stays home

- Files that git ignores, like `node_modules`. The agent may have to install things again.
- Files that look like secrets: `.env`, keys, `.npmrc` and so on. **We only look at the name.** A password in `config.js` goes along.
- Old commits if a name looks secret or the history scan fails. `--history` opts out of that scan.
- Running programs, MCP servers, approvals, settings and memory files. `--memory` takes the memory files along.

`--look` shows the list and does nothing. `--include PATH` takes a file along anyway.

**The conversation goes as it is.** If a password was ever typed or read in it, that goes too.

## Good to know about logins

The server socket and API token give full administrator access, including arbitrary
commands and reads of credentials in guests. Keep them out of MCP and other restricted
clients. File path filters alone cannot restrict a client with command execution.

- Any program in the machine can use the login you gave it, and the machine has internet. So only put in work you'd trust with it.
- Copies of an API-key machine have its key too. They all count as you: same limits, same bill.
- Machines with a login are marked: `"login": true` in the list. The mark only knows logins that came from these commands.
- Only API-key machines may be saved with explicit permission. To keep a login in a saved machine on purpose:

```sh
mitosis login --keep my-agent
mitosis handoff ~/code/shop "make the tests pass" --from my-agent
```

**Every copy of `my-agent`, and any program in it, can use that login.** Its files are for you only. Don't give them to anybody.

## Good to know about coming back

- A branch starts from the original HEAD with the packed files overlaid, including local edits. Tracked paths left out of the move keep their HEAD versions. The last commit applies the agent’s patch.
- Returns list new or changed ignored output by top folder and size. Use `mitosis move --back ID --ignored --end` to save a separate tar beside the project. Inspect it before extracting into an empty directory. The patch and archive each have a 1 GiB limit.
- Secret-looking output stays behind unless you also add `--ignored-secrets` and type `yes` on a terminal. Automatic handoff cleanup and `--end` keep the workspace if output remains. Reduce oversized output and retry, or use `--end --discard-ignored` to deliberately lose the remaining files. `--yes` does neither.
- Read the patch before you apply it. Git omits empty directories and most mode changes, such as 0644 to 0600. The return lists those separately for manual recreation.
- A returned transcript requires a separate terminal decision. Type `view`, then `yes` or `no`. The move flag `--yes` cannot approve import.
- The conversation that comes back was written in the machine. Your agent will believe what's in it.
- `mitosis move --back ID --end` ends the workspace. The private home stays running.
- Not done yet? Each return creates a new transcript, up to 32 MiB. Additional transcript files are refused. The original project archive stays private on the server for branches until the last move ends.
- Patches stay in `~/machines/live` until you delete them.
- Commits made in there come back as part of the patch, not as commits.

## Limits

- Arm machines only for now (Apple silicon, or Arm Linux).
- Folders up to 1 GB. Submodules and repositories inside the folder stay home.
- Machines have 512 MB of memory. Claude Code asks for more, so big jobs may run out.
- Your Claude Code should be about as old as the one in the machine (2.1.352). A much newer one may write its file differently.
- Tested on a Mac, and on Arm Linux in a virtual machine on that Mac. There it works but is slow: Claude Code can take 30 to 40 seconds per answer.
- We tested all this with a stand-in for the model. With a real login it hasn't been tried yet:

```sh
cd ~/code/some-small-project
claude -p "The word is plum. Say ok."
mitosis move . --task "What was the word?"        # it should say plum
```

## Disposable first try

Use the checkout root with the built Mac executable and guest disk, a shell
outside Claude Code, a signed-in local Claude CLI with the default configuration,
and no API key or token environment variables. Leave the first command running
in the background and wait for "serving" before the second. The local Claude
command and guest task can both consume account usage.

```sh
TRY=$(mktemp -d "$HOME/mitosis-try.XXXXXXXX") && mkdir "$TRY/project" && touch "$TRY/.disposable"
out/mitosis serve "$TRY/state" out/vmlinuz out/initrd.gz --disk out/disk & SERVER=$!
tools/agent_machine.py "$TRY/state" && (cd "$TRY/project" && claude -p "Remember plum. Say OK.") && out/mitosis move "$TRY/project" --in "$TRY/state" --task "What word did I ask you to remember?"
```

Check the list, confirm, then follow the guest CLI's sign-in link on your
terminal. Expect "plum". Use the workspace ID printed by move below. Review
the returned transcript with `view` before typing `yes`. Stop if any command
fails. Delete the temporary directory only after checking its printed path.

```sh
out/mitosis move --in "$TRY/state" --back ID --end
python3 -B tools/forget_home.py "$TRY/state" --delete-home-and-keys
kill "$SERVER"; wait "$SERVER"
printf '%s\n' "$TRY"
test -f "$TRY/.disposable" && command rm -rf -- "$TRY"
```

The host CLI keeps its original and returned conversations separately.
Before deleting the project, find its transcript directory with
`python3 -c 'import re,sys; print(sys.argv[1]+"/.claude/projects/"+re.sub("[^A-Za-z0-9]", "-", sys.argv[2]))' "$HOME" "$TRY/project"`.
Inspect it and remove only the two disposable conversations if desired. Revoke the guest session at the provider as
described in [remove access](signin.md#remove-access). Testing used a fake
sign-in and loopback model. Real account authorization remains unverified.
