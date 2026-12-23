Added [test_teardown_all_yes_deletes_l2_before_registry](/mnt/sda2/Hau/Hau/blastocyst-wt/l3-teardown-registry/tests/test_aws_lab.py:428). It uses ordered Stubber responses to check endpoint deletion and waiting, followed by the endpoint config, model, model card, package versions, group, and unversioned package.

- `pytest tests/test_aws_lab.py -q` — 27 passed.
- `pytest -q -m 'not slow'` — 69 passed, 1 deselected.
- `git diff --check` — passed.

Status: DONE  
Summary: Added the requested all-labs teardown regression test and passed both requested test commands.  
Concerns/Blockers: None.