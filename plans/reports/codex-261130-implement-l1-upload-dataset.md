Implemented the L1 dataset uploader and its offline tests.

Files changed:

- [upload_dataset.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l1-upload-dataset/scripts/aws/upload_dataset.py) — selects disjoint manifest-listed images, checks normalized keys, and defaults to a dry run.
- [test_upload_dataset.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l1-upload-dataset/tests/test_upload_dataset.py) — tests selection, error cases, dry-run behavior, and Stubber-verified upload requests.
- [aws_lab.yaml](/mnt/sda2/Hau/Hau/blastocyst-wt/l1-upload-dataset/configs/aws_lab.yaml) — adds the `samples/` prefix.
- [aws-aif-c01-lab-guide.md](/mnt/sda2/Hau/Hau/blastocyst-wt/l1-upload-dataset/docs/aws-aif-c01-lab-guide.md) — adds the L1 lifecycle mapping and five exam questions.

Validation:

- `pytest tests/test_upload_dataset.py -q` — **6 passed**.
- `pytest -q` — **33 passed**.
- The real-data dry run could not complete because the training-image directory is absent from this worktree. No AWS calls were made, and the held-out image directory was not read.

Status: DONE_WITH_CONCERNS  
Summary: The implementation and offline checks are complete.  
Concerns/Blockers: Preview against the real dataset remains unverified until the training images are available in this worktree.