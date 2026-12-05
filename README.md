# grok-build-hardened

`grok-build-hardened` runs the official [Grok Build CLI](https://x.ai/cli/) as a read-only second reviewer inside a multi-agent system. The main agent writes the code. Grok reads a sanitized copy and returns findings. Grok never writes files, runs a shell, or sees credentials.

I run my personal agent system on [Hermes Agent](https://github.com/NousResearch/hermes-agent). Every Grok review in that system goes through this wrapper.

![How a review request moves through the wrapper](docs/architecture.png)

## What the wrapper enforces

- Grok runs with `--sandbox strict`, plan mode, and the tool allowlist `read_file,grep,list_dir`. Memory, subagents, and auto-update are off. Web access is off unless you pass `--web`.
- The child process gets its own `HOME`, `CLAUDE_CONFIG_DIR`, and `XDG_CONFIG_HOME`. `GROK_HOME` points only at the Grok credential directory.
- The wrapper refuses a working directory inside your real home directory. The default is a scratch directory under the OS temp root. A preflight scan refuses directories that contain `.env` files, private keys, or credential files.
- The wrapper removes every environment variable whose name contains `API_KEY`, `SECRET`, `TOKEN`, `PASSWORD`, or `ACCESS_KEY`. It rejects `api_key`, `env_key`, and a custom `base_url` in Grok config. It never falls back to an API key.
- A call succeeds only when `modelUsage` reports `grok-4.7`. Any other route fails closed.
- The output has five keys: `ok`, `model`, `route`, `mode`, and `text`. The wrapper strips thoughts, tool traces, token details, and request IDs.

## Findings for the Grok Build team

I found these while I ran Grok Build unattended. Each one has a workaround in this repository.

1. **Grok Build reads Claude settings from parent directories.** Grok walks up from the working directory and loads `~/.claude/settings.local.json`, even when `HOME` points somewhere else. A temporary directory under the real home still inherits those permissions. The wrapper therefore refuses any working directory inside the real home. After each CLI upgrade, I run `grok inspect --json` and confirm that `permissions.sources` is empty.
2. **An expired sign-in can show up as `unknown model id`.** Under `--sandbox strict`, the CLI cannot write `~/.grok/auth.json.lock`, so it cannot refresh the OAuth token. It then reports `unknown model id` instead of an authentication error. `unknown model id` appeared in 10 of my weekly runs. The wrapper now runs `grok --no-auto-update models` outside the sandbox first, with no prompt content and a 30 second timeout, so the CLI can refresh the token.
3. **Setting the model failed with `Invalid params`.** `Couldn't set model 'grok-4.5': Invalid params` appeared in 7 weekly runs. The same error for `grok-4.7` appeared in 3 more.
4. **Reviewing many files can hit the turn limit.** `review` mode on a directory with many files can stop at the maximum turn count before it answers. Packing the rubric and every artifact into one file avoids the limit.

## How I use it

These counts come from my machine on 2026-12-05.

- A weekly cron job has sent my agent system's skill and memory architecture to Grok for review since 2026-07-18. The job has run 25 times and written 11 review reports.
- The Grok Build CLI recorded 214 sessions from September to November 2026. The monthly counts are 7, 59, and 148.
- My task tracker does not close a unit until a verifier from a different model family passes it. Grok is one of the two accepted families.
- Grok has judged blind A/B comparisons between two versions of my agent setup.
- Grok's verdict is never final. The main agent checks every load-bearing claim against source files or test output.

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

`SKILL.md` is the contract that the agent reads. `references/quota-routing-and-cli-isolation.md` explains each isolation choice. `docs/architecture.html` is the source of the diagram.

## Tests

The tests use a fake `grok` binary, so they need no account and no network.

```bash
python3 -m unittest discover -s tests
```

## License

MIT. See [LICENSE](LICENSE).
