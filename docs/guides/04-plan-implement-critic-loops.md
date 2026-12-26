# 04. Plan → Implement → Independent Critic Loops

> **Thesis:** The model that wrote the code is the worst judge of whether it works. Break same-mind blind spots by pairing a **deterministic pre-push gate** with a **fresh, zero-history critic**.

## 1. Why Self-Review Fails

When an agent reviews its own code inside the same conversation context, it suffers from **confirmation bias**: its context window is full of the rationalizations it just generated while writing the code. It skims over edge cases, assumes tests cover paths they don't, and misses lazy placeholders.

Anthropic's **Evaluator-Optimizer** pattern solves this by separating generation from evaluation—and in coding harnesses, that separation has two layers:

```text
  ┌──────────┐     ┌──────────────┐     ┌─────────────────────┐     ┌──────────────────────┐
  │ 1. Plan  │ ──► │ 2. Implement │ ──► │ 3. Deterministic    │ ──► │ 4. Cold Zero-History │
  │ (spec +  │     │ (surgical    │     │    Critic Gate      │     │    LLM Critic        │
  │  tests)  │     │  edits)      │     │ (tests, secrets,    │     │ (edge cases, UX,     │
  └──────────┘     └──────────────┘     │  lazy elisions)     │     │  design blind spots) │
                                        └──────────┬──────────┘     └──────────┬───────────┘
                                                   │ fail                      │ findings
                                                   └──────────► Fix ◄──────────┘
```

## 2. Layer 1: Deterministic Critic Gate (Zero Tokens, 100% Reliable)

Before spending LLM tokens on a code review, run a fast deterministic gate that catches mechanical failures every single time:
- **Test suite execution** (real exit code, not a memory of running tests earlier)
- **Lazy elision scan** (catches `# ... rest of code ...` / `// existing implementation ...`)
- **Secret scan** (catches GitHub PATs, AWS keys, private key blocks before `git push`)

## 3. Layer 2: Cold Zero-History LLM Critic

Once the deterministic gate is green, invoke a **zero-history critic** (e.g., `spawn_critic` or a fresh `reviewer` subagent) with:
- Read-only access to the repo and diff
- No access to your prior chain-of-thought or rationalizations
- A focused mandate: *"Stress-test error handling, concurrency, security, and API ergonomics."*

## 4. Runnable Tool: `tools/critic_gate.py`

```bash
# Run deterministic pre-push gate + unit tests
python3 tools/critic_gate.py \
  --root . \
  --test-cmd "python3 -m unittest discover -s tests"
```

Wire `critic_gate.py` into your pre-push hook or Pi `tool_call` guard so no unverified code ever reaches `main`.
