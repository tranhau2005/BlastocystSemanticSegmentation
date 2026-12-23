Implemented the L3 teardown contract in [teardown.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l3-teardown-registry/scripts/aws/teardown.py), with Stubber-based coverage in [test_aws_lab.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l3-teardown-registry/tests/test_aws_lab.py). Registry discovery handles pagination and missing resources, and deletion follows the required order. Existing L0/L2 output and selection behavior are preserved.

Validation:

- `pytest tests/test_aws_lab.py -q` — 26 passed.
- `pytest -q -m 'not slow'` — 68 passed, 1 deselected.
- `git diff --check` — passed.

Status: DONE  
Summary: The requested teardown behavior and offline regression tests are complete.  
Concerns/Blockers: Independent review remains for the designated reviewer.