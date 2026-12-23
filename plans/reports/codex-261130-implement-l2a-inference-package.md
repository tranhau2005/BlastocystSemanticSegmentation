Implemented the inference phase within the assigned file scope.

- Added the [serving package](/mnt/sda2/Hau/Hau/blastocyst-wt/l2a-inference-package/src/blastocyst_segmentation/serving/predictor.py) with offline SegFormer loading, original-size masks, overlays, pixel-based morphology metrics, confidence and review flags, plus the SageMaker handler.
- Added [package_model.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l2a-inference-package/scripts/aws/package_model.py) and [calibrate_confidence.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l2a-inference-package/scripts/aws/calibrate_confidence.py). Calibration selects training-partition records by manifest fold; packaging uploads only with `--yes`.
- Added [test_serving_predictor.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l2a-inference-package/tests/test_serving_predictor.py), including an isolated offline archive test and a stubbed upload test.

Verification:

- `pytest tests/test_serving_predictor.py -q`: **7 passed, 1 skipped**.
- `pytest -q`: **34 passed, 1 skipped**.
- The checkpoint-dependent parity test passed separately on three generated images using the authorized checkpoint. A warmed CPU probe took **0.739–0.768 seconds per image** with four threads.
- Both suite runs warned that the requested `slow` marker is not registered. The default runs skipped parity because the checkpoint is absent from this worktree.
- The standalone probe initially imported a different installed package; it passed when rerun with `PYTHONPATH=src`. Calibration requires Matplotlib. The real calibration and archive build were not run, as requested.

The codebase graph search and coverage calls were rejected by the automatic approval policy; I inspected the relevant source directly instead.

Status: DONE_WITH_CONCERNS  
Summary: The assigned inference package and scripts are implemented and tested within the permitted scope.  
Concerns/Blockers: The `slow` marker remains unregistered, and real calibration and packaging remain for the master’s authorized run.