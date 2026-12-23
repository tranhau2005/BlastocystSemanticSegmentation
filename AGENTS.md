# Repository Guidelines

## Project Structure & Module Organization

The installable Python package lives under `src/blastocyst_segmentation/`. Keep dataset loading and transforms in `data/`, model construction in `models/`, training logic in `training/`, and metrics/inference in `evaluation/`. The CLI entry point is `cli.py`. Tests mirror these areas in `tests/` and use names such as `test_metrics.py`. Experiment settings belong in `configs/*.yaml`; reusable launchers belong in `scripts/`. Store fold definitions in `manifests/`, exploratory work in `notebooks/`, raw datasets in `data/`, and generated checkpoints or reports in `artifacts/`. Do not commit caches or generated experiment output.

## Build, Test, and Development Commands

- `python -m pip install -e '.[train,test]'` installs the package in editable mode with training and pytest dependencies.
- `pytest` runs the complete suite configured in `pyproject.toml`; use `pytest tests/test_metrics.py -q` for a focused check.
- `blastocyst-seg prepare-blastocyst` audits the blastocyst dataset and prepares grouped folds.
- `blastocyst-seg crossval-blastocyst --config configs/blastocyst_experiment.yaml` runs the standard model benchmark.
- `bash scripts/train_blastocyst_2x3090.sh` launches the resumable two-GPU profile. Do not run held-out evaluation until cross-validation and final retraining finish.

## Coding Style & Naming Conventions

Target Python 3.10 or newer. Use four-space indentation, type hints on public functions, `pathlib.Path` for paths, and small, single-purpose functions. Follow standard Python naming: `snake_case` for modules, functions, and variables; `PascalCase` for classes; `UPPER_CASE` for constants. Keep imports grouped as standard library, third-party, then local package imports. Treat YAML configuration as the source of truth for paths and experiment budgets rather than embedding machine-specific values in code.

## Testing Guidelines

Tests use pytest and should be deterministic, CPU-friendly where possible, and named `test_<behavior>()`. Add regression tests beside the closest existing module test. Verify metrics with small explicit arrays and isolate filesystem work with pytest temporary paths. Run `pytest` before submitting changes; no numeric coverage threshold is configured, so prioritize changed branches and edge cases.

## Commit, Branch & Pull Request Guidelines

Commit subjects must follow Conventional Commits: `<type>(<optional-scope>)!: <imperative summary>`, at most 72 characters, for example `fix: prevent specimen leakage` or `feat(serving): add single-image predictor`. Allowed types are `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore` and `revert`. Do not mention AI tools in commit messages.

Branch names must be `<type>/<kebab-case-summary>` using the same types, for example `feat/aws-aif-c01-lab` or `fix/fold-leakage`. `main` is the only exception. Never commit directly to `main`.

Both rules are enforced by the hooks in `.githooks/`. Enable them once per clone with `bash scripts/setup_git_hooks.sh`.

Pull requests should explain the scientific or behavioral change, list commands run, identify modified configs/data assumptions, and link related issues. Include tables or plots for metric changes and call out any action that consumes the frozen test set.

## Multi-Agent Workflow

Claude Code is the master node. Codex and OpenCode are worker nodes. All three read this file; Claude also reads `CLAUDE.md`.

| Role | Agent | Skills | Owns |
|------|-------|--------|------|
| Master | Claude Code | `ak-brainstorm`, `ak-plan`, `ak-cook` | Requirements, plans in `plans/`, dispatch, integration, final verification, commits |
| Implementer | Codex or OpenCode | `ak-cook`, then `ak-test` | Code and tests for exactly one assigned phase, inside its own worktree |
| Reviewer | the other worker | `ak-test`, `ak-code-review` | An independent review report; no edits to the implementer's files |

### Rules for worker nodes (Codex, OpenCode)

- Work only on the phase file and file list named in your task. Do not edit `plans/*/plan.md`, other phases, `AGENTS.md` or `CLAUDE.md`.
- Implementer: load `ak-cook` and implement the assigned phase, then load `ak-test` and run the focused tests followed by `pytest`. Do not weaken or skip failing tests.
- Reviewer: load `ak-test` and rerun the tests yourself, then load `ak-code-review` and review the diff against the phase acceptance criteria. Report findings; do not fix them.
- Do not commit, push, merge, or switch branches. The master node owns git history.
- Never create or touch AWS resources, credentials or dotenv files. Scripts that call AWS are tested with `botocore.stub.Stubber`, not live calls.
- Never read or evaluate the frozen held-out test set.
- Write your report to the path given in the task (normally `plans/reports/<agent>-<YYMMDD-HHmm>-<slug>.md`) and end it with:

```text
Status: DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT
Summary: one or two sentences
Concerns/Blockers: optional
```
