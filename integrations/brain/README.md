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
recall -> act -> verify --passed--> ask a person (only for outward actions) -> learn
           ^        |
           +-failed-+  (up to --attempts)
```

- **verify** runs your check. The agent's own opinion that it is done counts for nothing, and files
  named with `--protect` are restored first, so it cannot pass by weakening a test.
- **learn** records a lesson as quarantined. A lesson is used only after it raises the score on
  held-out cases, breaks none of them, and a named person promotes it. No model is trained.

## Run it

You need Python 3.11+, an [OpenShell gateway](https://docs.nvidia.com/openshell/) and an
OpenAI-compatible model endpoint.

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

`ecc-brain run <project> --resume <run>` carries on after a crash, in a new sandbox if the old one is
gone. `ecc-brain lessons` lists what it has learned. Lessons are scored from Python with
`LessonBook.evaluate`, because only you can supply the held-out cases.

## Safety

| Risk | What stops it |
|---|---|
| Keys written to disk | Text is cleaned before every checkpoint, lesson, and message to the model |
| Keys in gateway logs | A command that contains a key is refused. OpenShell 0.1.9 logs a preview of each command at `info` level, so also run the gateway with `--log-level warn` |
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
