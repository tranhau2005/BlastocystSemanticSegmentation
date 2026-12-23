# OpenCode worker report — L2b inference scripts (phase 4, contract 2026-12-01)

Worktree: `/mnt/sda2/Hau/Hau/blastocyst-wt/l2b-inference-scripts` (branch `feat/l2b-inference-scripts`)

## Owned files delivered

- Created `scripts/aws/invoke_endpoint.py` — reuses `common.load_lab_config` / `common.make_client`.
  - Single-image mode maps `.bmp/.png/.jpg/.jpeg` to `ContentType`, sends `Accept=application/json`,
    times `--repeat` invocations with `time.perf_counter`, prints cold and warm min/mean, and writes
    `artifacts/aws_lab/invoke/<stem>/{ICM,TE,ZP,overlay}.png` plus a base64-free `response.json`.
  - `--parity` extracts `model.tar.gz` into a temporary directory, calls
    `blastocyst_segmentation.serving.predictor.load_predictor`, prints per-class Dice, returns exit 1
    when any class is below 0.999; two empty masks score 1.0 via `dice_score`.
  - `--batch` lists `batch/input/`, prints planned `<name>.out` keys by default, and with `--yes`
    performs `get_object` / `invoke_endpoint` / `put_object` with `ExpectedBucketOwner` from STS,
    printing per-image latency and `needs_review` plus a count/review-rate/mean-latency summary.
- Created `scripts/aws/run_batch_transform.py` — dry-run prints the `create_transform_job` request;
  `--yes` checks quota `L-236AE59F` (exit 2 when value < 1) then creates the job with `S3Prefix`,
  `SplitType=None`, `KmsKeyId`, `AssembleWith=None`, `MaxPayloadInMB=6`, `BatchStrategy=SingleRecord`,
  one `transform_instance_type`, L2 `standard_tags` and a UTC-stamped job name. `--wait` polls
  `describe_transform_job` via `wait_until` and prints final status and failure reason.
- Modified `scripts/aws/teardown.py` — added `--lab L2`, SageMaker discovery that skips
  `ValidationException` "Could not find", and deleters ordered endpoint → endpoint config → model
  before the existing ones; `--all` includes them; dry-run issues no delete API calls.
- Created `tests/test_aws_inference.py` — 13 Stubber-only tests covering content types, cold/warm
  reporting, file decoding, parity pass/fail/empty masks, batch dry-run and `--yes`, transform dry-run,
  quota=0 exit 2, request shape at quota=1, and `--wait` status polling.
- Extended `tests/test_aws_lab.py` — 4 Stubber-only tests for L2 dry-run listing, ordered deletes,
  missing-resource skipping, and `--all` inclusion (plus the `sagemaker` client in the existing fixture).

## Verification

- `pytest tests/test_aws_inference.py tests/test_aws_lab.py -q` → **30 passed**.
- `pytest -q -m 'not slow'` → **58 passed, 1 deselected**.
- All AWS calls in tests are intercepted with `botocore.stub.Stubber`; no live AWS API calls,
  credentials, dotenv files or AWS resources were created or touched.
- The frozen held-out test set was not read or evaluated; no commits, pushes or branch changes were made.
- No files outside the five owned files were edited (no journal file was added, per worker file scope).

Status: DONE
Summary: Implemented all five owned files for the 2026-12-01 phase-4 contract (single/batch endpoint invocation, parity, Batch Transform with quota gate, L2 teardown deleters) with Stubber-only tests; both required pytest commands pass.
Concerns/Blockers: None. Real-account latency, parity and quota values remain unverified by design because workers never call AWS; `deploy_endpoint.py`, IAM policy and docs were left to the master as specified by the contract.

## Fixes after review

Four verified findings fixed inside the five owned files; no AWS calls, commits or branch changes.

1. **`scripts/aws/teardown.py` lab boundaries.** `discover()` now returns only SageMaker
   resources for `--lab L2` and only foundation resources (tagged bucket, KMS key, IAM role,
   budget) for `--lab L0` or `--all` (`lab is None`). No `get_resources`, `describe_key`,
   `get_role` or `describe_budget` call is made for L2, so the named role/budget and the L0
   bucket/key can neither be discovered nor deleted. Added
   `test_teardown_l2_yes_leaves_foundation_resources_alone`: foundation clients are wrapped
   so any use of them raises, discovery asserts the four foundation values are `None`, and
   exactly three `DELETE` lines are printed; the L2 dry-run test asserts the same isolation.
2. **`scripts/aws/teardown.py` endpoint deletion wait.** `delete_endpoint()` calls
   `delete_endpoint` and then polls `describe_endpoint` with `common.wait_until` until it
   returns `ValidationException` / "Could not find" (600 s timeout, 10 s interval). A timeout
   raises `RuntimeError` before the rest of the `DELETERS` registry runs, so endpoint config,
   model, bucket, budget, role and key are left untouched and the process exits non-zero.
   `test_teardown_l2_yes_waits_for_endpoint_then_deletes_config_then_model` uses ordered
   Stubber responses (delete → still present → gone → config delete → model delete) and a
   deterministic `wait_until` double; `test_teardown_l2_endpoint_wait_timeout_stops_remaining_deletes`
   asserts the `RuntimeError` and that no config/model delete was reached.
3. **`scripts/aws/invoke_endpoint.py --batch` nested paths.** `output_key_for()` now takes the
   key path relative to `batch/input/`, so `batch/input/a/x.bmp` becomes
   `batch/output/a/x.bmp.out`. Updated the dry-run test with `a/x.bmp`, `b/x.bmp` and
   `root.bmp` (asserting three distinct targets) and the `--yes` test with an exact
   `put_object` expectation for `batch/output/a/x.bmp.out`.
4. **`scripts/aws/run_batch_transform.py` request shape.** Removed `BatchStrategy`
   (`SingleRecord` is incompatible with `SplitType=None`). The request-shape and dry-run
   tests now assert `BatchStrategy` is absent while `SplitType` stays `"None"`.

Verification after fixes (ak-cook/ak-test workflow, final source):
- `python -m py_compile` on all five owned files → clean.
- `pytest tests/test_aws_inference.py tests/test_aws_lab.py -q` → **32 passed**.
- `pytest -q -m 'not slow'` → **60 passed, 1 deselected**.
- All AWS interactions remain `botocore.stub.Stubber`-only; no live AWS calls, credentials,
  dotenv files or AWS resources were touched. The frozen held-out test set was not read.
  No commit, push or branch change was made.

Status: DONE
Summary: Fixed all four verified phase-4 review findings in the owned scripts and tests — lab-scoped teardown discovery, endpoint-delete completion wait with fail-fast on timeout, collision-free nested batch output keys, and removal of BatchStrategy — with Stubber-only regression tests.
Concerns/Blockers: None; timeouts and waits are exercised with deterministic test doubles rather than real AWS calls or real sleeps.
