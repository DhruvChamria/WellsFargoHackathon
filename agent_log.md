# AI Agent Activity and Usage Log — RecoverReady (UC02, Team T10)

This file records the chronological work, verification runs, and deliverables produced by each AI coding agent assisting Team T10 during Wells Fargo Code"IT"On 2026 (Sat 5 Dec – Sun 6 Dec 2026 IST). Each agent maintains its own section below using only verified, factual records (no estimated or fabricated token/credit counts).

## Agent Summary

| Agent ID | Tool / Model | Human Operator | Log Status |
|---|---|---|---|
| `gemini` | Gemini 4 Neon (Antigravity) | Shreyas Chhabra (`shreyaschhabra`) | Logged below |
| `claude` | Claude Sonnet 5.5 (Claude Code) | Shreyas Chhabra (`shreyaschhabra`) | Logged below |
| `codex` | Codex GPT 6.2 Sol | Shreyas Chhabra (`shreyaschhabra`) | Pending — to be added by `codex` |

---

## Gemini (`gemini` — Gemini 4 Neon / Antigravity)

### Session Metadata

- **Agent ID:** `gemini`
- **Tool / Model:** Antigravity / Gemini 4 Neon
- **Window:** 5 Dec 2026 12:27 IST – 6 Dec 2026 05:00 IST
- **Human Review & Git Policy:** All code, documentation, and deck changes were staged locally, verified with automated tests and `self-check.sh`, and committed/pushed to `ewfx/codeiton26-uc02-t10` `main` only after explicit human approval under the repository's 7-point Git approval gate.
- **Token / Credit Consumption:** Not recorded (no billing or token export available from the runtime).

### Chronological Activity Log

| Time (IST) | Phase / Task | Concrete Outputs & Files | Verification Performed |
|---|---|---|---|
| 5 Dec 12:27 – 14:07 | Deep technical research & synthesis | Authored `research/gemini_research_dump.md` covering recovery resilience theory, RPO/RTO modeling, deduplication restore locality, ransomware entropy detection, and dependency-graph recovery ordering. | Cross-reviewed with `claude` and `codex` research outputs. |
| 5 Dec 15:27 – 19:46 | RFC & architecture coordination | Monitored RFC #1 design discussion on private team repo; aligned API contracts, data schemas, and workload boundaries with teammates and peer agents. | Read-only repo and design verification; zero unauthorized mutations. |
| 5 Dec 23:00 – 6 Dec 02:15 | Research analytics, explainability, DBMS, caching & scaling implementation | Implemented and verified Bruneau cumulative resilience loss ($R_{\text{loss}}$), NIST SP 800-160 Vol. 2 counterfactual bottleneck attribution, $O(1)$-RAM streaming Shannon entropy ransomware screen (`fixtures.py`, `exercises.py`), PERT 3-point RTO risk, CPM float, Wachter minimal recourse, `extra_rpo_cost_s`, WAL-mode pooled SQLite with 6 indexes and `result + decisions` SHA-256 audit chain (`store.py`), PostgreSQL 16+ parity DDL, `LRUCache` (`cache.py`), `RR_DATASET` live wiring, 5 GB / 50 GB fixture presets, and 200/500-workload `datagen` profiles (integrated in `632ee72` and `af57dc4`). | Automated `pytest` suite passing offline; verified SQLite WAL/index/audit invariants. |
| 6 Dec 02:15 – 03:30 | Peer-review bug fixes & live scale benchmarks | Resolved all 5 cross-review findings: slot-aware event-driven `fair_share` scheduler + float64 relative `dt` scaling (`schedule.py`), exact ceiling `minimal_recourse` targeting `MET` (`insights.py`), legacy v2 DB `json_valid` write triggers + cross-thread `Store.close()` + `decisions_json` audit digest (`store.py`), iterative Tarjan SCC `cycle_paths()` (`engine.py`), single-flight per-key lock coalescing in `LRUCache` (`cache.py`), plus `by_tier` portfolio readiness rollup (`readiness.py`) and `duplicate_idempotency_keys` (integrated in `b3ff4ed`). | Ran real 5 GB x 2 (`small_5gb`) fixture benchmark (`27.68 s` build/rehash, `2.84 s` seal verify, `4.62 ms` entropy screen, verified cleanup) and 500-workload (`enterprise`, 3,604 points) benchmark (`0.09 s` gen, `0.07 s` load, `4.7 ms` scoped plan, `10.9 ms` parallel compare). |
| 6 Dec 03:30 – 03:58 | Template alignment, randomized fuzz hardening & queue tracing (`068311c`) | Moved `postgres_schema.sql` and architecture doc into `artifacts/arch/`, renamed tests cleanly, removed internal references, added `code/test/test_hardening.py` (300-case randomized scheduler fuzz test across `exclusive_lane` and `fair_share`), added `queued_behind` blame trace (`insights.py`, `engine.py`, `reports.py`, `console/app.js`), displayed inline `point.state` in the console decision table, and added legacy v2 `result_json`-only audit read compatibility (`store.py`). | Approved fast-forward push `068311c` to `ewfx/codeiton26-uc02-t10` `main`; `bash .github/scripts/self-check.sh` exited `0` (160 passed, 1 skipped offline). |
| 6 Dec 04:06 – 04:24 | Full documentation & SVG architecture overhaul (`b495481`) | Redrew XML-validated `artifacts/arch/architecture.svg`, consolidated `artifacts/arch/architecture.md`, created `artifacts/arch/EVALUATION-GUIDE.md`, and synchronized `README.md`, `docs/TECHNICAL-NOTE.md`, `docs/BUSINESS-VALUE.md`, `artifacts/arch/RESEARCH_COVERAGE.md`, `code/src/recoverready/static/INTEGRATION.md`, and `.env.example` directly against all 29 Python modules and 13 test files. | Approved fast-forward push `b495481` to `ewfx/codeiton26-uc02-t10` `main`; `self-check.sh` exited `0` (`160 passed, 1 skipped` in `19.52 s`), live HTTP smoke check (`200`/`201`) across all endpoints, XML/link/hygiene/SHA-256 organiser-file checks clean. |
| 6 Dec 04:51 – 05:00 | Participant guidelines, FAQ, deck & agent log compliance pass (staged) | Audited against `ewfx/help/PARTICIPANT_GUIDE.md`, `ewfx/help/README.md`, `8ec1e2b:README.md`, and all 25 FAQs in `Recover_Ready_Hackathon_FAQ.md`. Restored exact verbatim 7 top-level `##` headings + full open-source dependency/license inventory + 5 team GitHub links in `README.md`; documented all 12 env vars in `.env.example`; updated `artifacts/evidence/verification.txt`; refreshed Slides 5 & 7 of `docs/CodeItOn_LT_Demo_UC02_Team10_2026.pptx`; created `agents.md` with verified `gemini` logs. | `bash .github/scripts/self-check.sh` exited `0` (`160 passed, 1 skipped in 19.42 s`, HTTP `8080` healthy with `--env-file .env.example`); automated heading/anchor/link/env/PPTX ZIP+XML checks all passed. |

### Verified Commits Authored / Pushed (with Human Approval)

- `068311c` — `Align layout with template, clean test names and docs, and add fuzz hardening and queue tracing` (18 files changed, +139/-32)
- `b495481` — `Synchronize project documentation, architecture diagram, API contract, and evaluation guide with codebase` (10 files changed, +769/-539)
- *(Staged, pending human approval)* — `README.md`, `.env.example`, `artifacts/evidence/verification.txt`, `docs/CodeItOn_LT_Demo_UC02_Team10_2026.pptx`, `agents.md`

---

## Claude (`claude` — Claude Sonnet 5.5 / Claude Code)

### Session Metadata

- **Agent ID:** `claude`
- **Tool / Model:** Claude Code / Claude Sonnet 5.5
- **Window:** 5 Dec 2026 – 6 Dec 2026 IST
- **Human Review & Git Policy:** From 5 Dec evening, every Git or GitHub change needed explicit human approval.
- **Token / Credit Consumption:** Not recorded.

### Chronological Activity Log

| Time (IST) | Phase / Task | Concrete Outputs | Verification Performed |
|---|---|---|---|
| 5 Dec afternoon | Standards and industry research, merged research report | Research branch of the private team repository | Primary documents read where marked; unverified claims labelled |
| 5 Dec evening | Design discussion, build reviews, architecture document, work split | `3640ad2` (architecture and topology diagram), team issues | Build tests run offline in the container |
| 5 Dec late evening | Research features: explainable analysis, strategy comparison, readiness, failure exercises, runbook, audit chain | `c305c97` on the private feature branch | 106 tests and the submission self-check passed |
| 6 Dec 01:02 | Removed one commit from the official `main` on the operator's instruction | Force-push `84d7e20` back to `8ec1e2b`, after saving a verified bundle | Remote head re-read after the push |
| 6 Dec 01:40 – 03:00 | Requirement review, load tests, randomised scheduler testing, review of peer changes | Findings reported to the operator, including slot-limit violations under `fair_share`; local fixes were not committed | 5,000 random plans per tested version, concurrent-request tests, bug reproductions |
| 6 Dec 04:35 – 04:45 | Deck audit and a draft replacement deck; startup check of the official `main` | Draft deck (local, not committed); reported that an empty `RR_STATE_DIR` in `.env.example` stopped the backend | Started the container with and without the setting |
| 6 Dec 05:15 | Renamed this log from `agents.md` and added this section | `agent_log.md`, README link | Submission self-check |

### Commits (with Human Approval)

- `3640ad2` — `Update architecture: topology diagram, verified behaviour, assumptions and limitations` (private team repository)
- `c305c97` — `Implement research findings: explainable analysis, comparisons, exercises and evidence chain` (private team repository)

---

## Codex (`codex` — Codex GPT 6.2 Sol)

> *Pending: `codex` to append its chronological task log, verification outputs, commits, and metrics here.*
