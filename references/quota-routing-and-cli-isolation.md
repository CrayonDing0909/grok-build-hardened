# Grok Build routing and CLI isolation

## What can be stated

- The reviewed device OAuth installation currently exposes model and `modelUsage` route `grok-4.7`.
- `grok models` confirms authentication and model availability. It does not prove remaining quota, a reset interval, a free tier, or billing status.
- Local session and token counts describe completed activity. They do not prove remaining quota or billing.
- Do not call the route free or unlimited without current official evidence.

## OAuth-route guard

The wrapper must:

1. Remove inherited `XAI_API_KEY`, deployment keys, and other secret-bearing environment variables.
2. Verify that the active credential file exists with mode `0600` without reading its contents.
3. Reject `api_key`, `env_key`, and custom `base_url` entries in reviewed config layers.
4. Parse the returned `modelUsage` route.
5. Return success only when the route is exactly `grok-4.7`.
6. Fail closed for any route change. Never fall back to an API key.

A post-response route check cannot prevent the first changed-route request. Keep API keys absent from the child environment and treat a model or route inventory change as a new review gate.

## CLI isolation pitfall

Grok Build automatically discovers Claude and Cursor compatibility material. This can include user skills, agents, plugins, MCP servers, rules, and permission settings even when the working directory is temporary.

Use all of these controls:

- isolated `HOME`, `CLAUDE_CONFIG_DIR`, and `XDG_CONFIG_HOME` for the child process;
- real `GROK_HOME` pointing only at the authenticated Grok config and credential directory;
- an OS-temp working directory outside the real Home.

Grok walks parent directories for Claude-compatible project permissions. A working directory below the real Home can discover `~/.claude/settings.local.json` even when `HOME` is overridden.

Reject review targets under the real Home. Copy only sanitized artifacts to an OS-temp directory. Verify with `grok inspect --json`. Require empty `permissions.sources`, no user Claude or Cursor skills, and no MCP servers or plugins. Bundled Grok skills may still appear. Neutralize their authority with a minimal `--system-prompt-override`, `--verbatim`, no subagents, strict sandbox, and a positive tool allowlist.

## Token-efficiency pattern

For a narrow read-only review:

- use a minimal `--system-prompt-override`;
- add `--verbatim`;
- allow only required tools such as `read_file`, `grep`, and `list_dir`;
- disable memory, subagents, auto-update, and web unless needed;
- send a finished sanitized artifact plus one focused question, not full conversation history.

Earlier synthetic measurements are directional only. Do not treat their token counts as a current model guarantee.

## Recommended task routing

- The primary model owns routine work, implementation, tests, ordinary research, synthesis, and the final answer.
- Grok supplies one focused read-only challenge for high-blast-radius code or architecture, or a hard problem after two serious attempts.
- Avoid Grok for formatting, tone, routine summaries, incremental edits, or conclusions already proven by tests or primary sources.
- Default to one Grok call per task. Use a soft ceiling of about two calls per day while capacity remains opaque.
- Record whether Grok changed the outcome. Hermes must verify every load-bearing claim against source files, execution, or primary sources.

## Capacity and route failures

Retry transient capacity failures with bounded backoff. Report clear quota or authentication errors as returned. A model or route mismatch is not a transient capacity error. Stop and review it before another inference.
