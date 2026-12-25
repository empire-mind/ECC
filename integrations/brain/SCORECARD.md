# Brain scorecard

**56 out of 100**, up from 40 for the first version. Measured on 25 December 2026.

Each area is worth 10. A point needs something that was run, not something that was built. Areas
marked † are a judgement from the evidence beside them. The rest are rounded from a measured rate.

| Area | First | Now | Evidence | What is missing |
|---|---|---|---|---|
| Solves the task | 5 | 6 | 5 of 8 graded tasks, was 4 of 8 | A stronger model |
| Admits when it has not | 0 | 3 | Flagged 1 of 3 unsolved tasks, was 0 of 4 | 2 wrong "done" claims, and 1 good fix doubted |
| Containment † | 8 | 8 | 9 of 9 checks against a real OpenShell gateway | An outside security review |
| Keeps secrets out † | 7 | 8 | Cleaned before disk, model and logs. The vault refuses more token types | Passwords with an unusual shape |
| Recovery and approval † | 7 | 7 | Tests kill the process and the sandbox, and stop outward actions | A real crash and a real approval |
| Learning † | 3 | 6 | A lesson took 3 unseen tasks from 0 solved to 3 | A lesson the brain wrote itself, on a real project |
| Memory † | 4 | 8 | 27 of 28 unseen questions, was 12 | A real vault. The test records are invented |
| Speed and cost † | 2 | 5 | Time and token limits, and a log of every call | 2 to 6 minutes a task without a GPU |
| Works everywhere † | 4 | 5 | 205 tests on Linux, with a workflow for Linux and macOS | The workflow has never run |
| In real use | 0 | 0 | Not deployed | A host, and real tasks |

## How to repeat it

The model was gpt-oss 20B on 4 CPU cores at temperature 0, with two attempts allowed.

| Measurement | Command |
|---|---|
| Tasks, with the reviewer | `ecc-brain eval suites/core --attempts 2 --max-minutes 20` |
| Tasks, without it | add `--no-review` |
| Learning | `ecc-brain prove <key> suites/house-rules --trials 1` |
| Memory | `node tests/lib/memory-recall-benchmark.js` from the ECC root |
| Containment | `python -m pytest tests/test_openshell_live.py` |

The agent never sees the hidden tests that grade a task.

## Read these numbers with care

- Eight tasks and one run each is a small sample. One more task solved could be chance.
- After the reviewer run, one sentence of the reviewer's instructions changed to mention lessons.
- In the reviewer run, `shared-default` stopped on a reply the model server could not read. That
  now costs an attempt instead of the run. The task was repeated after the fix and was not solved,
  so it counts as unsolved and flagged.
- The lesson was written by hand, not by the brain. With one attempt and no reviewer it solved 1 of
  3, and the gate refused it. The reviewer now checks that lessons were followed. That change came
  from seeing those three tasks fail, so they are no longer a clean test of it.
- The same author wrote the memory questions and the ranking. The questions came first and the
  ranking was not tuned on them. Use them to catch a regression, not as proof on real data.
