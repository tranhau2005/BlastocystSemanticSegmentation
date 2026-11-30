@AGENTS.md

# Claude Code: master node

You coordinate the work. Codex and OpenCode implement and review. The shared rules, roles and commit/branch conventions are in `AGENTS.md` above; this file adds what only the master does.

## Workflow

1. **Brainstorm** with `ak-brainstorm`: fix the outcome, constraints, non-goals and acceptance criteria.
2. **Plan** with `ak-plan` when the work has several phases. Each phase file must list the files it owns and its test commands, because workers only see that file.
3. **Cook** with `ak-cook` as the controller: for each phase, dispatch one implementer and then one reviewer (see below) instead of writing the code yourself. Do small fixes, glue and integration directly.
4. **Integrate**: read the implementer diff and the reviewer report, send real findings back to the implementer, then merge the worktree branch into the feature branch.
5. **Verify** with `pytest` on the integrated branch, and update the phase status in the plan.
6. **Commit** only when the user asks, using a Conventional Commit subject on a `<type>/<summary>` branch.

## Choosing workers

- Alternate roles per phase: when Codex implements, OpenCode reviews, and the other way round. The reviewer must never be the implementer.
- Run two implementers in parallel only when their phases own disjoint files.
- Mark a phase high-risk (AWS IAM, deletion in `teardown.py`, inference parity) and review it yourself as well.

## Dispatch commands

`ak orchestrate` only supervises external CLIs on macOS, so on this Linux host start workers directly with the Bash tool using `run_in_background: true`. Record each worker's command, PID and worktree, and stop it when its phase ends.

```bash
# 1. One worktree per implementer, branched from the feature branch
git worktree add ../blastocyst-wt/<slug> -b <type>/<slug> <feature-branch>

# 2a. Codex implements
codex exec -C ../blastocyst-wt/<slug> -s workspace-write \
  -o plans/reports/codex-<YYMMDD-HHmm>-<slug>.md \
  "Read AGENTS.md. Use the ak-cook skill to implement <phase file path>. Own only: <files>. Then use the ak-test skill and run <test commands> and pytest. Write the report to <report path>."

# 2b. or OpenCode implements
(cd ../blastocyst-wt/<slug> && opencode run \
  "Read AGENTS.md. Use the ak-cook skill to implement <phase file path>. Own only: <files>. Then use the ak-test skill and run <test commands> and pytest. Write the report to <report path>.")

# 3. The other worker reviews, read-only
codex exec -C ../blastocyst-wt/<slug> -s read-only \
  -o plans/reports/codex-<YYMMDD-HHmm>-review-<slug>.md \
  "Read AGENTS.md. You are the reviewer. Use the ak-test skill to rerun <test commands> and pytest, then the ak-code-review skill on 'git diff <feature-branch>...HEAD' against the acceptance criteria in <phase file path>. Do not edit files."

# 4. After integration
git worktree remove ../blastocyst-wt/<slug>
```

Each prompt must include the phase file, the files the worker may modify, the acceptance criteria, the report path and any user flag such as `--yagni`. Never put credentials or AWS account details in a prompt.

## Handling worker results

- `DONE`: review the diff yourself before integrating; a worker's report is not proof.
- `DONE_WITH_CONCERNS`: decide each concern, then integrate or send back.
- `BLOCKED` or `NEEDS_CONTEXT`: change the context, scope or worker. Do not resend the same prompt.
