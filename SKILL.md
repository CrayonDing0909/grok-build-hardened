---
name: grok-build-hardened
description: 以隔離唯讀 Grok 執行研究、計畫與程式碼複審。
version: 1.0.2
metadata:
  hermes:
    tags: [grok, second-opinion, review, oauth, read-only]
---

# Grok Build Hardened

Use the official Grok Build CLI as a **secondary reviewer**, never as Hermes' unverified final authority.

## When to Use

- 需要隔離、唯讀的第二意見、研究挑戰或程式碼複審。
- Dylan 啟用 Grok-first 額度節省模式，且任務不需要 Grok 寫檔、執行 shell 或接觸 credentials。

## When NOT to Use

- 安裝、升級、重新驗證 installer／binary、首次 OAuth／初始 isolation smoke → `grok-build-hermes-setup`。
- 格式整理、例行摘要、檔案寫入、部署、交易或不可逆動作。
- 任務必須把完整私人對話或敏感目錄交給外部模型。

## Contract

- Inputs: one narrow sanitized prompt or copied sanitized project under OS temp、requested mode and optional web flag。
- Outputs: secondary-review text plus Hermes independent verification；Grok output is never final authority。
- Side Effects: local temporary copy and xAI inference only；no write/shell/deploy/transaction authority。
- Approval Gate: sending material to xAI requires the user-requested Grok task and sanitized scope；web access、new disclosure classes or any external action outside inference require separate exact authorization。
- Failure / Fallback: fail closed on route/auth/isolation mismatch；never fall back to an API key or broaden disclosed context automatically。

## Security boundary

- Pinned CLI: `grok 1.0.46` from `https://x.ai/cli/`, Developer ID `X.AI Corporation (5Y6N3AJ54S)`.
- OAuth credentials live in `~/.grok/auth.json` with mode `0600`; never read, print, copy, or include them in prompts.
- Default working directory is an empty private directory under the OS temp root, outside the user's real Home. Review targets under the real Home are rejected; copy only sanitized review artifacts into an OS-temp directory first.
- The wrapper runs with an isolated `HOME`, `CLAUDE_CONFIG_DIR`, and `XDG_CONFIG_HOME`, while `GROK_HOME` points only to the official Grok credential/config directory. Both environment isolation and an out-of-Home working directory are required: Grok walks parent directories and can discover `~/.claude/settings.local.json` when the CWD is anywhere below the real Home. Verify `permissions.sources=[]` with `grok inspect --json`; see `references/quota-routing-and-cli-isolation.md`.
- The wrapper enforces `--sandbox strict`, a positive tool allowlist (`read_file,grep,list_dir`), a minimal system-prompt override plus `--verbatim`, plan mode, disables memory/subagents/auto-update, and disables web access unless explicitly requested.
- It strips Grok's `thought`, raw tool traces, token details, and request identifiers from output.
- It removes inherited API keys/secrets from the child environment and fails closed unless `modelUsage` reports exactly `grok-4.7`.
- Before the sandboxed call, the wrapper runs `grok --no-auto-update models` outside the sandbox (isolated env, no prompt content, stdin closed, 30 s timeout, whole process group killed) so the CLI can renew an expired OAuth token; `--sandbox strict` blocks `~/.grok/auth.json.lock` and would otherwise misreport expiry as "unknown model id".
- If that step times out, fails, or does not list `grok-4.7`, the wrapper exits 4 with a Traditional Chinese `error` asking Dylan to run `grok login`; forward it as-is and do not retry with a different model.
- Never point Grok at your home directory, `~/.hermes`, `~/.ssh`, `~/.grok`, `~/Library`, or a directory containing `.env`, private keys, credential files, or package-registry auth.
- Grok output goes to xAI. Include only material appropriate to disclose to that provider.

## Consult without files

```bash
python3 "$SKILL_DIR/scripts/ask_grok.py" \
  --mode consult \
  --prompt "Give an independent answer and state the strongest uncertainty."
```

## Review a sanitized project

1. Resolve the requested project directory.
2. Run the wrapper with `--cwd`; its preflight refuses known sensitive files.
3. Ask for findings with exact file/line evidence.
4. Independently verify important claims before replying to the user.
5. For a judging or rubric task, pack the rubric and every artifact into one file and tell Grok to read it once; a multi-file directory can exhaust the turn limit.
6. Grok through this wrapper reads text only and never sees rendered output. Score visual criteria from it as structural only, state in the report what each judge could see, and do not count its agreement with a screenshot-based judge as independent visual confirmation.

```bash
python3 "$SKILL_DIR/scripts/ask_grok.py" \
  --mode review \
  --cwd /absolute/sanitized/project \
  --prompt "Review this project read-only. Return prioritized findings with file and line evidence."
```

Use `--web` only when fresh web research is necessary. Cite and independently open primary sources afterward. Treat a planning sentence, progress note, or “I’ll research…” response as incomplete even when the wrapper returns `ok: true`: verify that the text contains the requested findings, citations, and decisions before attributing research to Grok. Retry once with an explicit completed-output instruction. If the second result remains non-substantive, stop looping; gather and verify public sources with Hermes web tools, then pass a sanitized evidence packet to a normal Grok consult for synthesis. Report the actual split rather than saying Grok performed the web collection.

## Rules

- The reviewed browser/device OAuth path currently exposes `grok-4.7`, confirmed by `grok models`. Accept that route only when the wrapper has removed inherited secrets, verified an active mode-0600 OAuth session, and found no `api_key`, `env_key`, or custom `base_url` in Grok config layers. Treat any model or route change as a new review gate.
- Do not infer remaining quota, billing status, or reset timing from `grok models`, local session files, or token counts. Do not call the route free or unlimited unless current official evidence says so.
- Default routing is one focused Grok challenge for non-trivial code, high-blast-radius decisions, or hard reasoning. If Dylan explicitly activates quota-saving mode, route all **eligible read-only reasoning, research, and review** through Grok first; Hermes still owns tool execution, writes, transactions, and independent verification.
- In default mode, prefer one Grok call per task and a soft ceiling of roughly two calls per day. An explicit temporary “Grok first” instruction overrides that soft ceiling, not the security boundary or route verification.
- **Attribute execution from evidence, not routing intent.** A skill/config preference for Grok-first does not mean the current task used Grok. Before saying Grok handled research, coding, or production, require a successful wrapper result from that task and name the actual split: main Hermes model, native `delegate_task` model, standalone Grok Build CLI, and deterministic local tools. If only the rule changed, say “future eligible work will route to Grok,” not “this work is through Grok.”
- Native `xai-oauth` and the standalone Grok Build CLI are separate routes. `hermes auth status xai-oauth` proves only stored authentication; native subagent routing requires a real successful inference/tool-loop check. A healthy standalone `grok-4.7` wrapper result does not prove that Hermes `delegate_task` or the active chat is using Grok.
- Do not use this wrapper for formatting, tone, routine summaries, incremental edits, file writes, shell execution, deployment, credentials, financial transactions, or irreversible actions.
- Do not pass hidden reasoning, full conversation history, or private user context merely to make the prompt richer; send a finished artifact plus one narrow review question.
- Agreement between Hermes and Grok is not proof; verify against source files, execution, or primary sources.
- If Grok reports quota/auth failure, report it honestly. Treat bounded capacity retries as transient, and never fall back to an xAI API key automatically.

## Verification

A healthy call returns JSON containing only `ok`, `model`, `route`, `mode`, and `text`. The current reviewed OAuth route is `grok-4.7`; treat any route change as a review trigger. The smoke-test marker is `LOBSTER-READONLY-47`; never treat an older installation smoke test as ongoing proof after model or CLI changes.
