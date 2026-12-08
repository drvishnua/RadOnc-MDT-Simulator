# RadOnc MDT Simulator — Agent Operating Instructions

Repository-level continuity, clinical safety, and engineering contract. Keep this file static (never add dates, turn counters, PR numbers, or live TODO lists).

## Mission & Scope
Build a reliable, auditable, locally runnable **38-role, four-round** Radiation Oncology MDT **educational simulator**. Prioritize case integrity, reasoning quality, evidence traceability, and safety over speed or superficial consensus. Preserve `educational_simulation_only` and `not_a_treatment_instruction: true`; this is not a clinical decision-support system.

## Source-of-Truth Precedence
1. Exact user-provided case text.
2. Immutable, SHA-256 hash-verified run case snapshot (`CaseVersion`).
3. Saved per-agent outputs from Rounds 1–3.
4. Round 4 Chair report (`SG-07`) and per-round metadata.
5. Current repository source code and deterministic tests.
6. CI/runtime logs and telemetry.

Never silently reconcile conflicts, fill gaps, or treat prior assistant output as evidence. Inspect live `git` state (`branch`, `HEAD`, `status`) before writing.

## Clinical Integrity & Evidence Safety
- Missing or not-reported fields are never confirmed absent; empty arrays do not establish negative findings.
- Never invent TNM stage, biomarkers, sex, comorbidities, smoking/alcohol history, prior treatment, patient goals, labs, imaging, or ECOG/KPS.
- Hydrate Rounds 1–4 with `LOCKED CLINICAL FACTS` and preserve raw case text provenance. Never hardcode fallback TNM strings when staging is absent.
- Never turn age alone into treatment eligibility/ineligibility, or claim guideline concordance without validated Evidence Grid / catalogue citation linkage.
- JSON validity and passing tests do not prove clinical accuracy; qualified clinical review is required.

## Four-Round Architecture & Chair Rules
- Retain **38 unique roles** across 4 rounds (`115` generation records: `38 R1 + 38 R2 + 38 R3 + 1 Chair`): (1) Independent Assessment, (2) MDT Debate with explicit `old -> new` position transitions, (3) Adversarial Review, (4) Chair Synthesis (`SG-07`) reconciling saved records.
- Position labels are descriptive, not votes (`conditional` is not support; `insufficient_information` is not opposition). Never claim unanimity from uniform labels alone.
- Populate minority/dissent only with genuine distinct views, material challenges, or position changes; place stable uncertainty in missing-information sections. Never emit empty `dissenting_roles: []`.
- Ensure clean clinical English grammar, capitalization, punctuation, and zero verbatim duplication across distinct schema fields (`provisional_conclusion`, `preferred_educational_option`, `perspective_summary`).

## Architecture, Security & CodeQL Hygiene
- **Single-Owner Law:** Extend existing canonical modules (`clinical_parser.py`, `safety_flags.py`, `phi_guard.py`, `services/staging/`, `services/evidence/`, `case_integrity.py`, `mdt_chair_reconciler.py`) instead of duplicating regexes, normalizers, or citation verifiers.
- **Zero-Alert CodeQL:** Never write PII or clinical demographics into `localStorage`/`sessionStorage` (use explicit non-PII allowlists); use bounded linear-time regexes only (use `\.(?!\d)` for decimal-safe sentence splitting so digit-ending tokens like `t2n0m0.` still split); validate URLs with `urllib.parse.urlparse`; strip PII/auth keys from forensic scripts/logs.
- **Ollama & Runtime:** Keep `batch_concurrency=1` for local GPU runs. Disable env proxy inheritance (`trust_env=False` via `local_httpx_kwargs`) for local loopback (`127.0.0.1`, `localhost`, `::1`) `httpx` clients, and keep `PYTEST_CURRENT_TEST` spawn guards mock-aware (`subprocess.Popen is _REAL_SUBPROCESS_POPEN`). Use read-only diagnostics (`ollama ps`, `nvidia-smi`). Never restart `uvicorn` or Ollama, unload models, or launch live 38-role runs without explicit user approval.

## Engineering Definition of Done & Git Workflow
1. Inspect live code/tests first and make the smallest coherent change; check `docs/development_plan.json` before editing catalog or release-scoped files.
2. Add regression tests for the defect and adjacent edge cases.
3. Run targeted tests, full `python -m pytest backend/tests/ -q` (no `--ignore` flags), and `cd frontend && npx tsc --noEmit && npm run build`.
4. Work on feature branches (`feat/...`, `fix/...`); never commit, push, open a PR, or merge to `main` without explicit user permission.