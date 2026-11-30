Implemented the account foundation phase, including the read-only verifier, IAM templates, Console runbook, and teardown script. Teardown defaults to a preview; KMS deletion requires both `--yes` and `--schedule-kms-deletion`.

Verification passed without real AWS calls:

- `pytest tests/test_aws_lab.py -q` — 12 passed.
- `pytest -q` — 27 passed.
- Script entry-point and IAM JSON rendering checks passed.

Live account verification and teardown discovery remain pending until the resources are created in the Console. The destructive teardown path also remains subject to the master’s review.

Status: DONE_WITH_CONCERNS  
Summary: Implemented and tested the assigned phase within the authorized files.  
Concerns/Blockers: Live AWS verification and the master’s teardown review remain outstanding.