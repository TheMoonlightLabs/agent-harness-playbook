# 02. Context Hygiene, RepoMaps & `AGENTS.md`

> **Thesis:** Context is a finite attention budget, not a dumping ground. Separate **non-deterministic memory** (`AGENTS.md`) from **deterministic enforcement** (hooks & tests), and orient with a token-budgeted symbol map instead of `cat`-ing entire directories.

## 1. Deterministic vs. Non-Deterministic Instructions

Anthropic's Claude Code engineering guide (`code.claude.com/docs/en/best-practices`) draws the sharpest line in modern harness design:

| Layer | Examples | Enforcement | Best Used For |
| :--- | :--- | :--- | :--- |
| **Non-Deterministic** | Prompts, `AGENTS.md`, `CLAUDE.md`, Skills | Model decides whether to follow | Architecture context, repo conventions, deploy gotchas, preferences |
| **Deterministic** | Pre-push hooks, `tool_call` guards, tests, CI, sandboxes | Harness enforces 100% of the time | Invariants that must **never** be violated (syntax, secrets, tests, forbidden paths) |

**The Golden Rule:** *If you keep adding `IMPORTANT:` or `NEVER:` to `AGENTS.md` and the agent still misses it, delete the line from `AGENTS.md` and move it into a deterministic hook.*

## 2. What Belongs in `AGENTS.md` (and What Doesn't)

Every line in `AGENTS.md` is a **per-turn context tax** paid on every session start. Before adding a line, apply the two-question filter:
1. *Could the agent find this by reading the code?*
2. *Would it actually go and look?*

If both are **yes**, leave it out. Keep `AGENTS.md` under **200–250 lines** and restrict it to:
- **Exact verification commands** (`python3 -m unittest`, `npm test`, build/lint scripts).
- **Invisible constraints** (env vars, deploy steps, generated directories that must not be edited).
- **Pointers to on-demand docs/skills** instead of inlining 1,000-line procedures.

## 3. Token-Budgeted Repository Maps (Aider Pattern)

Instead of reading 15 files blindly to locate a symbol, **Aider's Repository Map** (`aider.chat/docs/repomap.html`) extracts classes, methods, and signatures across the repository, ranks files on a cross-file reference graph, and packs only the highest-centrality definitions into a strict token budget (default **1,000 tokens**).

This gives an agent global architectural awareness at ~1% of a modern context window.

## 4. Runnable Tool: `tools/context_budget.py`

```bash
# Generate a 1,000-token dependency-ranked symbol map of any repo
python3 tools/context_budget.py repomap --root . --max-tokens 1000

# Lint your AGENTS.md / CLAUDE.md for bloat, vague filler, and missing test commands
python3 tools/context_budget.py lint-agents --file AGENTS.md
```

**Adoption tip:** Run `repomap` once at the start of a task or after compaction to re-anchor on exact function signatures without burning 20k tokens on raw file reads.
