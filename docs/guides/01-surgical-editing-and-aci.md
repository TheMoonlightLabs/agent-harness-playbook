# 01. Surgical Editing & Agent-Computer Interfaces (ACI)

> **Thesis:** Whole-file overwrites are the single largest source of silent regressions, token waste, and lazy elisions in autonomous coding agents. Upgrade the editing interface, not just the prompt.

## 1. Why the Interface Matters More Than the Prompt

In **SWE-agent** (Yang et al., *arXiv:2405.15793*), the authors demonstrated that language model agents are a distinct class of end users who fail when handed raw human shell primitives. By introducing a purpose-built **Agent-Computer Interface (ACI)**—windowed file viewers, repo-scoped search, and **linter-gated edit commands**—SWE-agent jumped to **12.5% pass@1 on SWE-bench** and **87.7% on HumanEvalFix**, far outperforming non-interactive baselines.

The core lesson: **never let a broken edit land on disk.** If an edit introduces a syntax error, the harness itself should reject it and roll back immediately with the exact parser error, rather than letting the agent discover the breakage three tool calls later.

## 2. Edit Format Tradeoffs (Aider Benchmarks & Design)

Aider's production edit-format taxonomy (`aider.chat/docs/more/edit-formats.html`) maps cleanly onto real agent failure modes:

| Edit Format | Mechanism | Strengths | Failure Mode |
| :--- | :--- | :--- | :--- |
| **`whole`** | Rewrite entire file | Zero anchor-matching errors | High output latency/cost; silently drops untouched functions; triggers lazy `# ... existing code ...` elisions |
| **`diff` (SEARCH/REPLACE)** | `<<<<<<< SEARCH` / `=======` / `>>>>>>> REPLACE` | Minimal output tokens; exact anchor verification | Fails if model drifts whitespace or picks an ambiguous 1-line anchor |
| **`diff-fenced`** | File path inside code fence | Higher format compliance on Gemini models | Same anchor sensitivity as `diff` |
| **`udiff`** | Simplified unified diff | Reduces lazy elisions on long edits | Models frequently miscount line-number hunks unless hunk headers are relaxed |
| **`architect / editor`** | Reasoning model emits plain-text plan; editor model emits patch | Separates architecture reasoning from syntax mechanics | Extra round-trip; best reserved for complex multi-file refactors |

## 3. The ACI Edit Loop Architecture

```text
  Agent proposes SEARCH/REPLACE block
                 │
                 ▼
  ┌──────────────────────────────┐
  │ 1. Unique Anchor Check       │── 0 matches ──► Return closest line window + similarity ratio
  │    (must match exactly 1x)   │── >1 matches ─► Reject: "Ambiguous, add 2-3 context lines"
  └──────────────┬───────────────┘
                 │ exact match
                 ▼
  ┌──────────────────────────────┐
  │ 2. Apply & Syntax Verify     │── fail ──► Atomic rollback + exact line/col SyntaxError
  │    (Python AST / JSON / Node)│
  └──────────────┬───────────────┘
                 │ pass
                 ▼
         Commit to disk + emit unified diff
```

## 4. Runnable Tool: `tools/patch_guard.py`

Clone this repo and wire `tools/patch_guard.py` directly into your agent harness or `register_personal_tool`:

```bash
# Dry-run a multi-file SEARCH/REPLACE patch
python3 tools/patch_guard.py apply --patch changes.patch --dry-run --json

# Apply with automatic Python AST / JSON / Node syntax rollback
python3 tools/patch_guard.py apply --patch changes.patch
```

**Why this beats raw `write`:**
1. **Zero silent overwrites** — untouched code is never regenerated.
2. **Self-healing diagnostics** — on a missed anchor, `patch_guard.py` computes the nearest line window via `SequenceMatcher` so the agent fixes the anchor in one turn.
3. **Atomic rollback** — broken syntax never pollutes the working tree.
