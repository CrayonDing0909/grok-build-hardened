# grok-build-hardened

A Python wrapper that runs the official [Grok Build CLI](https://x.ai/cli/) as a read-only second reviewer inside a multi-agent system. The main agent writes the code. Grok gets a sanitized copy, reads it, and returns findings. Grok never writes files, runs a shell, or sees credentials.

I run my personal agent system on [Hermes Agent](https://github.com/NousResearch/hermes-agent). This wrapper is how Grok takes part in that system's reviews.

## What the wrapper enforces

- Grok runs with `--sandbox strict`, plan mode, and the tool allowlist `read_file,grep,list_dir`. Memory, subagents, auto-update, and web access are off. You turn on web access with `--web`.
- The child process gets an isolated `HOME`, `CLAUDE_CONFIG_DIR`, and `XDG_CONFIG_HOME`. `GROK_HOME` points only at the Grok credential directory.
- The working directory must sit under the OS temp root. Grok walks parent directories and picks up `~/.claude/settings.local.json` from any directory below your real home, even with `HOME` overridden.
- The wrapper removes every environment variable whose name contains `API_KEY`, `SECRET`, `TOKEN`, `PASSWORD`, or `ACCESS_KEY`. It rejects `api_key`, `env_key`, and custom `base_url` in Grok config. It never falls back to an API key.
- The call succeeds only when `modelUsage` reports the expected model. Any route change fails closed.
- Output contains only `ok`, `model`, `route`, `mode`, and `text`. Thoughts, tool traces, token details, and request IDs are stripped.

## Usage

Ask a question without files:

```bash
python3 scripts/ask_grok.py --mode consult \
	--prompt "Give an independent answer and state the strongest uncertainty."
```

Review a sanitized copy of a project:

```bash
python3 scripts/ask_grok.py --mode review \
	--cwd /tmp/sanitized-project \
	--prompt "Review this project read-only. Return prioritized findings with file and line evidence."
```

`SKILL.md` is the agent-facing contract. `references/quota-routing-and-cli-isolation.md` explains the isolation choices.

## How I use it

These counts come from my machine on 2026-12-05.

- A weekly cron job has sent my agent system's skill and memory architecture to Grok for review since 2026-07-18. It has run 25 times and written 11 review reports.
- The Grok Build CLI recorded 214 sessions from September to November 2026: 7 in September, 59 in October, and 148 in November.
- My task tracker refuses to close a unit until a verifier from a different model family passes it, and Grok is one of the two accepted families. Grok has also judged blind A/B comparisons.
- Grok's verdict is never final. The main agent checks every load-bearing claim against source files or test output.

## Problems I hit with Grok Build

- The weekly job failed in 10 runs with `Couldn't set model 'grok-4.5': Invalid params` or the same error for `grok-4.7`.
- Under `--sandbox strict`, an expired OAuth token showed up as `unknown model id` in 10 runs. The sandbox blocks `~/.grok/auth.json.lock`, so the CLI cannot refresh the token and reports the wrong error. The wrapper now runs `grok --no-auto-update models` outside the sandbox first, with no prompt content and a 30 second timeout, to refresh the token.
- `review` mode on a directory with many files can hit the turn limit. Packing the rubric and every artifact into one file avoids it.

## Tests

The tests use a fake `grok` binary, so they need no account and no network.

```bash
python3 -m unittest discover -s tests
```

## License

MIT. See [LICENSE](LICENSE).
