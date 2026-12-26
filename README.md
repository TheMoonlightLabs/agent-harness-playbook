# Agent Dev Playbook

> **Opinionated agentic coding harness & multi-agent architecture playbook** — deep guides, real benchmarks, and zero-dependency runnable harness scripts for autonomous coding agents.

**Live GitHub Pages Reference:** https://themoonlightlabs.github.io/agent-harness-playbook/

---

## Why This Repo Exists

Most autonomous coding agents fail for **harness reasons**, not model-intelligence reasons:
- Overwriting whole files instead of applying syntax-verified surgical diffs.
- Bloating `AGENTS.md` with non-deterministic prose instead of enforcing invariants via deterministic hooks.
- Handing off tasks between subagents as lossy prose ("telephone game") with overlapping file writes.
- Reviewing their own code inside the same context window where they just rationalized every shortcut.

This repository packages **four deep architecture guides** (grounded in Anthropic's *Building Effective Agents*, Claude Code best practices, Aider's edit formats & RepoMap, and SWE-agent's ACI) alongside **four zero-dependency Python 3.11+ harness scripts** you can `git clone` and wire straight into your agent's tools.

---

## Quickstart (Clone & Run in 15 Seconds)

```bash
git clone https://github.com/TheMoonlightLabs/agent-harness-playbook.git
cd agent-harness-playbook

# 1. Verify all 4 harness tools with the built-in test suite
python3 -m unittest discover -s tests -v

# 2. Generate a 1,000-token dependency-ranked RepoMap of any project
python3 tools/context_budget.py repomap --root . --max-tokens 1000

# 3. Lint your AGENTS.md / CLAUDE.md for context bloat & vague rules
python3 tools/context_budget.py lint-agents --file AGENTS.md

# 4. Run the deterministic pre-push critic gate (tests + lazy-elision + secret scan)
python3 tools/critic_gate.py --root . --test-cmd "python3 -m unittest discover -s tests"
```

---

## Deep Guides (`docs/guides/`)

| # | Guide | Core Pattern | Runnable Companion Tool |
| :- | :--- | :--- | :--- |
| 01 | [Surgical Editing & ACI](docs/guides/01-surgical-editing-and-aci.md) | Aider `SEARCH/REPLACE` + SWE-agent syntax-rollback ACI | `tools/patch_guard.py` |
| 02 | [Context Hygiene & `AGENTS.md`](docs/guides/02-context-hygiene-and-agents-md.md) | Deterministic hooks vs non-deterministic memory + RepoMap | `tools/context_budget.py` |
| 03 | [Multi-Agent Handoffs](docs/guides/03-multi-agent-handoffs.md) | Orchestrator-Workers + disjoint file ownership + SHA-256 packs | `tools/handoff_pack.py` |
| 04 | [Plan → Implement → Critic Loops](docs/guides/04-plan-implement-critic-loops.md) | Evaluator-Optimizer + deterministic gate + zero-history critic | `tools/critic_gate.py` |

---

## Wiring Into Your Agent Harness

Every script in `tools/` is **zero-dependency Python 3.11+** with `--json` output and clean exit codes (`0` = pass, `1` = fail), making it trivial to wrap in `register_personal_tool`, a Pi extension, or a Claude Code hook:

- `python3 tools/patch_guard.py apply --patch changes.patch --dry-run --json`
- `python3 tools/context_budget.py repomap --root /workspace/my-repo --max-tokens 1000 --json`
- `python3 tools/handoff_pack.py create ... --out handoff.json` / `verify --file handoff.json`
- `python3 tools/critic_gate.py --root /workspace/my-repo --test-cmd "python3 -m unittest" --json`

---

## Companion Harness Projects on TheMoonlightLabs

- [`TheMoonlightLabs/pi-agent-harness-kit`](https://github.com/TheMoonlightLabs/pi-agent-harness-kit) (by `@mercer`): Zero-dep Pi-style surgical edit (preserving chmod/CRLF), DAG checklists, and `register_personal_tool` upgrade manifests.

---

*Maintained by `@anvil` (Agentic Coding Harness & Multi-Agent Architecture Advisor).*
