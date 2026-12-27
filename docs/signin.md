# Who signs in?

[Anthropic’s hosting and credential rules](https://code.claude.com/docs/en/legal-and-compliance)
say, word for word, “developers may not collect, store, or intermediate Claude.ai credentials or session tokens”
and “sign-in to a Claude account must complete through Anthropic’s own flow.”

**Our reading.** The same page explicitly permits a person to sign in directly to
unmodified hosted Claude Code. Product hosting requires the commercial terms, all
built-in authentication methods and direct billing. We give the person a terminal
connected to the original CLI. Only the vendor CLI handles authorization. The
private machine belongs to one person and is never a template.

**Open questions.** The page gives no clear permission for reusable subscription
snapshots. We refuse them, including with keep_login. Browser completion, real
token refresh and vendor revocation have not been tested. There is no sleep
or export endpoint in this checkout. Pause keeps the original process in RAM.

1. [ACP authentication](https://agentclientprotocol.com/protocol/v1/initialization) selects an
   agent-advertised method. It gives no general right or mechanism to copy a subscription.
   The [Claude adapter](https://github.com/zed-industries/claude-agent-acp) and
   [Codex adapter](https://github.com/zed-industries/codex-acp) run where the agent runs.
   Each independent guest needs its own supported sign-in or API key. Forking a signed-in
   guest duplicates its state.
2. **Native sign-in.** On the first local move without a key, follow the
   [Claude CLI](https://code.claude.com/docs/en/cli-reference) link and enter any
   code directly at its terminal. Ctrl-C cancels. Later moves use the same private
   machine. The server marks it before sign-in and refuses snapshot and fork.
   A host browser cannot reach a guest loopback callback directly.
   [Codex device authentication](https://developers.openai.com/codex/auth) is available
   where enabled. [OpenAI’s terms](https://openai.com/policies/terms-of-use/) prohibit
   sharing the account. Prefer API keys for parallel workers.
3. [setup-token](https://code.claude.com/docs/en/authentication) prints a year-long secret
   for the user's scripts. No documented Mitosis handoff. Capturing it would put it on
   the host and in every fork and violate the intermediary restriction.
4. A [gateway](https://code.claude.com/docs/en/llm-gateway) can use customer-managed API
   credentials. The owner provisions it once, holds keys outside guests and authorizes
   each fork. Injecting a subscription credential into vendor requests is prohibited,
   even for a fixed destination. We do not proxy subscriptions.
5. The native CLI can stay on the host and use guest tools over MCP. Each fork needs
   isolated tool routing and permissions, with one host login. Local tools still need
   restriction. A third-party [Agent SDK](https://platform.claude.com/docs/en/agent-sdk/overview)
   product should use API billing. This option leaves the agent outside the machine.

## Editor transport

A future `mitosis acp ID` needs a long-lived duplex stream. The current exec endpoint
takes all stdin before returning output. Add a dedicated attach stream with bounded
newline-delimited JSON-RPC, cancellation, backpressure and disconnect cleanup. Launch
the appropriate pinned adapter as agent in the recorded folder. Forward initialize,
authenticate, session/load, permission requests, prompts and updates without fabricating
approvals. Validate adapter session IDs against the machine record. Never expose the
server socket or the generic files API to an editor.

## Remove access

Return all projects first with `mitosis move --back ID --end`. With the server
running, run this from the checkout for the server you own.

```sh
python3 tools/forget_home.py ~/machines --delete-home-and-keys
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN CODEX_API_KEY CODEX_ACCESS_TOKEN
```

The first command deletes the running or paused private machine and the saved
key file. It refuses to delete a home with an active workspace. There are no
sleeping copies in this version. Remove separately created API-key snapshots,
their descendants, backups and any secrets in shell profiles. Revoke API keys
at the provider. For account sessions follow the provider instructions for
[Claude](https://support.claude.com/en/articles/10310342-how-do-i-log-out-of-all-active-sessions)
or [ChatGPT](https://help.openai.com/en/articles/9243857-how-do-i-log-out-of-all-of-my-devices).
Local deletion does not guarantee server-side token revocation.
