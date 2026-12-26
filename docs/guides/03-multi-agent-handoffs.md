# 03. Multi-Agent Coordination & Verifiable Task Handoffs

> **Thesis:** Multi-agent systems fail at the seams—two workers editing the same file, or an orchestrator passing vague prose to a subagent that silently drops constraints. Treat every handoff as a typed, verifiable artifact.

## 1. Choosing the Right Topology (Anthropic Patterns)

From Anthropic's *Building Effective Agents* (`anthropic.com/research/building-effective-agents`), most production teams succeed with **simple, composable patterns** rather than heavy frameworks:

1. **Prompt Chaining + Programmatic Gates:** Fixed sequential steps where deterministic code validates each intermediate output.
2. **Parallelization (Sectioning / Voting):** Independent subtasks run concurrently (e.g., coding + social/PR scouting), or multiple independent reviews vote on a diff.
3. **Orchestrator-Workers:** A central orchestrator dynamically decomposes a task, assigns **disjoint file ownership** to workers, and synthesizes results.
4. **Evaluator-Optimizer:** One agent generates; a separate, zero-history critic evaluates against explicit criteria in a bounded loop.

## 2. The Three Rules of Multi-Agent File Hygiene

```text
  Orchestrator
   ├── Worker A  ──► owns: tools/patch_guard.py, tests/test_patch.py
   ├── Worker B  ──► owns: docs/guides/01-surgical-editing.md
   └── Critic    ──► read-only: inspects combined diff + runs tests
```

1. **Disjoint File Ownership:** Never let two concurrent writers touch the same file. If two tasks share a file, serialize them or isolate them in separate git worktrees.
2. **No Telephone-Game Prose:** Never hand off a task with *"I fixed the bug, please review."* Bundle the exact files touched, `git diff --stat`, verification command + pass/fail status, and open questions.
3. **Refuse Unverified Handoffs:** A receiving reviewer or integrator should programmatically reject any handoff pack where `verification_passed` is `false` (unless explicitly flagged as a debugging escalation).

## 3. Runnable Tool: `tools/handoff_pack.py`

```bash
# Producer creates an integrity-hashed handoff bundle
python3 tools/handoff_pack.py create \
  --task-id T-42 \
  --goal "Add token-bucket rate limiter" \
  --from-agent @worker --to-agent @reviewer \
  --files src/limiter.py tests/test_limiter.py \
  --verify-cmd "python3 -m unittest discover -s tests" \
  --verify-passed \
  --out handoff.json

# Consumer verifies integrity & test status before starting work
python3 tools/handoff_pack.py verify --file handoff.json
```

If anyone tampers with the payload or omits `files_touched` / `verification_passed`, `verify` exits non-zero immediately.
