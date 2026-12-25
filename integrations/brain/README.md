# ECC brain

A small agent runtime that uses ECC's skills without installing ECC's hooks. You give it a project,
a task and a check. It works in a sealed sandbox and hands back a patch. It never edits your files,
pushes or publishes.

## How it fits together

| Layer | Tool | Its one job |
|---|---|---|
| Brain | LangGraph | Decide the next step, save progress, stop for a person |
| Hands | Deep Agents | Read, edit and run commands for one attempt |
| Know-how | ECC skills | Loaded only when the agent opens one |
| Body | NVIDIA OpenShell | Block files, network and credentials outside the sandbox |
| Voice | Any OpenAI-compatible gateway | Serve a role such as `fast` or `reason` |

LangChain is not a separate layer. It is the model and tool interface the first two are built on.

```text
recall -> act -> verify -> review --fine--> ask a person (only for outward actions) -> learn
           ^        |         |
           +-failed-+--doubt--+  (up to --attempts)
```

- **recall** reads proven lessons, and what other agents saved for this project in the
  [ECC Memory Vault](../../docs/design/ecc-memory-vault.md). Those notes are unreviewed, so the agent
  is told to confirm them in the code. Corrected notes are marked. The brain only reads the vault.

- **verify** runs your check. The agent's own opinion that it is done counts for nothing, and files
  named with `--protect` are restored first, so it cannot pass by weakening a test.
- **review** is a second model call that compares the finished code with the task. A doubt sends the
  work back. One that remains is printed as `doubts`, so check it before you use the patch.
- **learn** records a lesson as quarantined. A lesson is used only after it raises the score on
  held-out cases, breaks none of them, and a named person promotes it. No model is trained.

## Run it

You need Python 3.11+, Node.js for the shared memory, an OpenAI-compatible model endpoint and an
[OpenShell](https://github.com/ai-openshell/openshell) gateway with the
[Docker driver](https://github.com/ai-openshell/desktop). Start the gateway with
`OPENSHELL_TELEMETRY_ENABLED=false` and `--log-level warn`; the table below says why.

```bash
cd integrations/brain
pip install -e '.[openshell,dev]'
docker build -t ecc-brain-sandbox:dev image

export BRAIN_OPENSHELL_GATEWAY=127.0.0.1:8080
export BRAIN_GATEWAY_URL=http://127.0.0.1:4000/v1
export BRAIN_SANDBOX_IMAGE=ecc-brain-sandbox:dev

ecc-brain run ~/my-project \
  --task "total() gives wrong answers. Fix it." \
  --check "python3 -m pytest -q" \
  --protect test_prices.py
```

If the model endpoint needs a key, put it in `BRAIN_GATEWAY_KEY` from your password manager at run
time, for example with `op run`. Do not write it to a file.

The endpoint must serve the role names `fast`, `reason` or `local-private` as models. The brain sends
no temperature unless you set `BRAIN_TEMPERATURE`, because some hosted models refuse one.

| Command | What it does |
|---|---|
| `ecc-brain run <project> --resume <run>` | Carry on after a crash, in a new sandbox if needed |
| `ecc-brain show <run>` | Add up model calls, tokens, time, commands and refusals |
| `ecc-brain eval suites/core` | Score the brain on graded tasks |
| `ecc-brain lessons` | List what it has learned |
| `ecc-brain prove <key> suites/house-rules` | Test a lesson with and without it, on held-out tasks |
| `ecc-brain promote <key> --by <name>` | Switch on a proven lesson |

A run stops at `--max-minutes` (60) or `--max-tokens` (2 million). `--retry-role reason` gives a
stronger model only the attempts that need it. The three ECC skills that best fit the task are
offered unless you name some with `--skill`.

[SCORECARD.md](SCORECARD.md) says how good it is, what was measured and what is still missing.

## Safety

| Risk | What stops it |
|---|---|
| Keys written to disk | Text is cleaned before every checkpoint, lesson, and message to the model |
| Keys in gateway logs | A command that contains a key is refused. OpenShell (0.1.9 to 0.1.15) logs a preview of each command at `info` level, so also run the gateway with `--log-level warn` |
| Usage data sent to NVIDIA | OpenShell sends anonymous telemetry unless `OPENSHELL_TELEMETRY_ENABLED=false` |
| Planted notes or files | They reach the agent as unproven text, and the sandbox limits what it can do with them |
| Runaway cost | Token and time limits end the run and keep the work done so far |
| Force push | Refused by the guard. The sandbox also has no git credentials and no network |
| Push, publish, deploy | Never run. Approved ones are returned for you to run |
| No sandbox | The run stops. It never falls back to your own shell |
| Traces sent elsewhere | LangSmith tracing is switched off for each run |

Limits you should know about:

- The guard reads commands, and a script can hide what it does. The sandbox is the real boundary.
- Key detection matches known shapes. An unusual password in a source file can be missed.
- The local gateway in the example has no TLS or sign-in. Keep it on loopback.
- The patch is text only. Binary changes stop the run with an error.

## Tests

```bash
python -m pytest                 # no network, model or gateway needed
BRAIN_OPENSHELL_GATEWAY=127.0.0.1:8080 python -m pytest tests/test_openshell_live.py
```
