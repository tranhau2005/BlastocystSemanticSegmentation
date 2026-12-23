# Review report — 2026-12-02 (Asia/Saigon) — L3 registry teardown

**Role:** independent reviewer (read-only). No implementation files were edited, created or deleted; no AWS resource or credential was accessed.

**Scope:** uncommitted `git diff` against `HEAD` (`0979f9b0b9f5eca2576e3dc43541b49371aec74a`) on branch `feat/l3-teardown-registry`, limited to `scripts/aws/teardown.py` and `tests/test_aws_lab.py`, checked against the section **Teardown contract (2026-12-02)** of `plans/261127-0452-aws-aif-c01-embryolens-lab/phase-05-model-registry-and-card.md`.

**Outcome:** the implementation matches the contract; **no correctness defect was found** in deletion ordering, lab boundaries, missing-resource detection, pagination, or CLI selection. Two test-coverage gaps remain (one Medium, one Low); both concern protection against future regressions, not current behavior.

---

## 1. Test execution (ak-test)

| Check | Command | Result |
| --- | --- | --- |
| Focused | `python -m pytest tests/test_aws_lab.py -q` (`TZ=Asia/Saigon`) | **26 passed in 6.76s** |
| Non-slow suite | `python -m pytest -q -m 'not slow'` (`TZ=Asia/Saigon`) | **68 passed, 1 deselected in 23.89s** |
| Diff hygiene | `git diff --check` | clean |

Raw output retained at `/tmp/opencode/test_aws_lab_q.txt` and `/tmp/opencode/pytest_not_slow.txt`.

**Source freshness (ak-test freshness rule):** SHA-256 before and after both runs was identical —
`scripts/aws/teardown.py` = `2ae30860d8d5e24923779359a40bed3a4ab5a0db7bc2019b665979386f447fc4`,
`tests/test_aws_lab.py` = `bb139dc2f8a9e3a0dbae742ee833a341a3a6a1976cd992254844e183de997a6b`;
`HEAD` unchanged. The tested source is the final reviewed source.

**Environment:** Python 3.12, pytest 8.4.2, boto3/botocore 1.44.12. All AWS calls in tests are intercepted by `botocore.stub.Stubber` with fake credentials and `AWS_EC2_METADATA_DISABLED=true`; `test_teardown_cli_accepts_l3` additionally monkeypatches `make_client`. No live AWS call was made and no frozen test set was touched. No configured coverage threshold exists (`pyproject.toml`), so no percentage gate is asserted.

## 2. Contract compliance

| # | Contract requirement | Verdict | Evidence |
| --- | --- | --- | --- |
| 1 | `REGISTRY_LABS = (None, "L3")`, `--lab` accepts `L3`; L3 only registry, L0/L2 never registry, `--all` includes registry | PASS (implementation) / see F-01 for deletion-path coverage | `scripts/aws/teardown.py:10`, `:22-27`, `:233-235`, `:256`; `tests/test_aws_lab.py:496-504`, `:356-377` |
| 2 | `discover_registry` returns 4 keys; list only when group exists; paginate `NextToken`; `None` for empty; missing only `ResourceNotFound` or `ValidationException` with `does not exist`/`Could not find`, else re-raise | PASS | `scripts/aws/teardown.py:85-117` (missing logic `:97-103`, pagination `:106-116`); tests `:428-448`, `:451-459`, `:462-467`, `:470-493` |
| 3 | Deleters inserted right after `model` in order card → versions → group → package; dry-run format unchanged | PASS (implementation) / see F-01 for `DELETERS` position coverage | `scripts/aws/teardown.py:201-224`, `:232-249`; tests `:428-448`, `:356-377` |
| 4 | Stubber-only tests for L3 dry-run, L3 `--yes` order, missing skips, no list for absent group, boundary isolation, `--all` discovery, error propagation | PASS (literal text) / see F-01, F-02 | `tests/test_aws_lab.py:356-377`, `:428-504` |
| — | Acceptance commands and "no live AWS" | PASS | Section 1 above |

No unjustified extra behavior beyond the contract was introduced; the registry guard at `scripts/aws/teardown.py:233-235` is redundant (for L0/L2 `found` has no registry keys) but harmless and consistent with the lab-boundary intent.

**Stubber order evidence (relevant to the "in order" test):** in botocore 1.44.12, `Stubber` keeps a single `deque()` and `_assert_expected_call_order` raises `StubResponseError` when the next call's operation does not match the queue head; `expected_params` are checked against that same entry. Therefore `test_teardown_l3_discovers_and_deletes_registry_in_order` genuinely verifies the L3 call sequence and parameters (`delete_model_card` → two ARN deletes → `delete_model_package_group` → unversioned `delete_model_package`) and that dry-run issues no deletes. This is an implementation property of the installed botocore, not an explicit test assertion (see F-03).

## 3. Findings

### F-01 — Medium (test-coverage gap; current code is correct)

**Locations:** `tests/test_aws_lab.py:356-377` (only `lab=None` test is dry-run), `tests/test_aws_lab.py:428-448` (all L3 deletes use `lab="L3"`); exposed requirements at `scripts/aws/teardown.py:219-224` (`DELETERS`) and `:233-235` (registry guard).

No test runs `--all` with `yes=True`, i.e. no test has both an L2 `model` **and** registry resources present during deletion. Two contract behaviors are therefore unprotected:

1. Contract item 3 requires registry deleters "right after `model`". Moving the four entries at `scripts/aws/teardown.py:220-222` to *before* `("model", delete_model)` keeps all 26 tests green: L3 tests never discover `model`, and the existing `--all` test only checks printed presence with `in`, not order.
2. Contract item 1 requires "`--all` includes them". Changing the guard at `scripts/aws/teardown.py:233` from `lab not in REGISTRY_LABS` to `lab != "L3"` keeps all 26 tests green: the `--all` test asserts discovery values only (`tests/test_aws_lab.py:374-377`), and no deleter runs in that test. `--all --yes` would then discover but never delete registry resources — a silent partial teardown in the most destructive mode.

Contract item 4 literally asks only for "`--all` includes registry **discovery**", which the implementer supplied; the gap is that the corresponding deletion contract (items 1 and 3) has no test. **Recommendation:** add one Stubber test for `--all --yes` with L2 and L3 resources stubbed in the exact `DELETERS` order, asserting that the unversioned `model` delete precedes `delete_model_card` and that all four registry deletes occur.

### F-02 — Low (test design; boundary protection is implicit but effective)

**Locations:** `tests/test_aws_lab.py:428-448`, `:451-459`, `:462-467`, `:470-493`, `:496-504`; compare the explicit `forbid_foundation` guard at `tests/test_aws_lab.py:231-245` used by L2 tests.

The contract items "L3 never calls L2 or foundation discovery" and "L2 never calls registry discovery" are not asserted by a named guard. Protection is indirect: the `aws` fixture stubs every client, so an unexpected `describe_endpoint`/`describe_model`/`describe_model_card`/`get_resources` call raises `UnStubbedResponseError`. This is effective with botocore 1.44.12 and the tests pass, but a violation would surface as an opaque stub error rather than a boundary assertion. **Recommendation:** add an explicit guard for L3 that fails on any foundation client access *or* L2 SageMaker operation, mirroring `forbid_foundation`, so the boundary has a durable, self-describing assertion.

### F-03 — Info (maintenance note, no action required now)

**Location:** `tests/test_aws_lab.py:428-448`.

Deletion-order coverage rests on the installed Stubber's strict global FIFO ordering (verified by inspecting `botocore.stub.Stubber`, single `self._queue` and `_assert_expected_call_order`). The test name says "in order" but contains no explicit order assertion; if the project later switches to per-operation stub queues or records calls differently, the order guarantee would disappear silently. Keep the strict-Stubber behavior in mind when upgrading botocore or refactoring the AWS test fixture.

## 4. Limitations

- Review and tests are offline only; no live AWS resources were created, inspected or deleted, so API response shapes (e.g. exact `describe_model_card` error codes/messages on a real account) are taken from the contract and the plan's recorded live message, not independently verified.
- Findings are limited to the two files in the diff and the named contract section; no other phase files, configs or the held-out test set were evaluated.
- No files were modified by this review; the report at the requested external path is the only file created.

---

Status: DONE_WITH_CONCERNS
Summary: The L3 teardown implementation satisfies every item of the 2026-12-02 contract — registry-only discovery/deletion for L3, intact L0/L2 boundaries, correct `--all` inclusion, re-raised non-allowlisted errors, paginated version discovery and the required delete order — and both required test commands pass offline (26 passed; 68 passed / 1 deselected). No correctness defect was found.
Concerns/Blockers: F-01 (Medium): no `--all --yes` test, so registry deletion under `--all` and the registry block's position after `model` in `DELETERS` can regress without any test failing. F-02 (Low): L3 lab-boundary coverage is implicit through Stubber rather than an explicit guard. F-03 (Info): delete-order verification depends on botocore's strict Stubber FIFO behavior (confirmed in 1.44.12). Current code is correct; these are coverage/robustness gaps only.
