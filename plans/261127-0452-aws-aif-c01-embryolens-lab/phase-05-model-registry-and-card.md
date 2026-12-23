---
phase: 5
title: "Model Registry and Model Card"
status: in-progress
priority: P2
effort: "1h"
dependencies: [4]
---

# Phase 5 (Lab L3): Model Registry and Model Card

## Goal

Đăng ký model vào SageMaker Model Registry, đặt trạng thái phê duyệt, và tạo Model Card ghi rõ mục đích sử dụng, metric và giới hạn của model.

## Key insights

- Domain D1 về MLOps (versioning, approval) và D4 về transparency, documentation (Model Card, AI Service Cards).
- Số liệu lấy từ repo: macro Dice CV 0.8936 ± 0.0053. Dice trên tập held-out: ICM 0.926, TE 0.875, ZP 0.915 (theo `summary.csv`). TE là class khó nhất. Dữ liệu chỉ đến từ một nguồn với 172 ảnh dev.

## Files to create / modify

- Create: `scripts/aws/register_model.py`. Tạo Model Package Group `embryolens-segformer`, rồi tạo Model Package trỏ tới `model.tar.gz` và image, kèm `ModelMetrics` (upload `summary.json` lên S3), trạng thái `PendingManualApproval`.
- Create: `scripts/aws/create_model_card.py`. Tạo Model Card gồm các mục intended uses (hỗ trợ nghiên cứu và giáo dục, không dùng cho quyết định lâm sàng), training details, evaluation, ethical considerations (bias do dữ liệu một nguồn, rủi ro tự động hóa quá mức) và caveats.
- Modify: `scripts/aws/teardown.py`. Thêm deleter cho model card, model package và package group.
- Modify: `docs/aws-aif-c01-lab-guide.md`. Thêm 5 câu ôn thi: Model Registry, Model Card, AI Service Cards, approval workflow, lineage.

## Tasks & steps

1. Chạy `register_model.py`, rồi vào Console phê duyệt bằng tay (đổi sang `Approved`).
2. Chạy `create_model_card.py` và xem kết quả trên Console.

## Verification

- `aws sagemaker list-model-packages --model-package-group-name embryolens-segformer` trả về 1 version ở trạng thái Approved.
- Model Card hiển thị trên Console với đủ các mục.

## Risks

- Không có rủi ro đáng kể về chi phí, vì Registry và Model Card đều miễn phí.

## Teardown contract (2026-12-02)

Owner files: `scripts/aws/teardown.py`, `tests/test_aws_lab.py`. Names come from `configs/aws_lab.yaml` under `sagemaker:` (`model_package_name`, `model_package_group_name`, `model_card_name`).

1. Add `REGISTRY_LABS = (None, "L3")` and `"L3"` to the `--lab` choices. `--lab L3` touches only the registry resources below; `--lab L2` and `--lab L0` never touch them; `--all` includes them.
2. Add `discover_registry(config, clients)` returning four keys, each `None` when absent:
   - `model_card`: `describe_model_card(ModelCardName=...)`; the name when found.
   - `model_package_group`: `describe_model_package_group(ModelPackageGroupName=...)`; the name when found.
   - `model_package_versions`: only when the group exists, every `ModelPackageArn` from paginated `list_model_packages(ModelPackageGroupName=...)`; `None` when the list is empty.
   - `model_package`: `describe_model_package(ModelPackageName=...)` for the unversioned package; the name when found.
   Treat a resource as missing only for `ResourceNotFound`, or for `ValidationException` whose message contains `does not exist` or `Could not find` (live message: `ModelPackage arn:... does not exist.`). Re-raise every other error.
3. Add deleters and insert them into `DELETERS` right after `model`, in this order: `model_card` (`delete_model_card`), `model_package_versions` (`delete_model_package(ModelPackageName=<arn>)` for each ARN), `model_package_group` (`delete_model_package_group`, after its versions), `model_package` (`delete_model_package(ModelPackageName=<name>)`). Dry-run and the existing print format stay unchanged.
4. Tests with `botocore.stub.Stubber` only: L3 dry-run lists all four and deletes nothing; L3 `--yes` deletes in the order above; missing resources are skipped (including group absent, so no `list_model_packages` call); L3 never calls L2 or foundation discovery; L2 never calls registry discovery; `--all` includes registry discovery (update the existing `--all` tests); an unexpected `describe_*` error propagates.

Acceptance: `pytest tests/test_aws_lab.py -q` and `pytest -q -m "not slow"` pass; no live AWS calls.

## Results

- 2026-12-01: `create-model-package-group` failed with `ResourceLimitExceeded`: account quota L-BC8DC54C (Model Package Groups) is 0 (AWS default 250). Model card versions quota L-EF24FBDB is also 0 (default 100). Model package versions do not accept tags (they inherit the group's).
- 2026-12-02 user decision: request both quota increases in the Console, and meanwhile register an unversioned model package (no approval status, which does not apply to unversioned packages). Model Card content written to the L3 section of the lab guide, ready to paste once the quota is granted. `register_model.py`/`create_model_card.py` are dropped: the user runs the CLI and Console steps.
- 2026-12-02: the unversioned package request failed with `Environment variable map cannot be specified when using non-versioned ModelPackages`; nothing was created. Retry without the `Environment` map (the container loads `code/inference.py` by convention). Quota requests L-BC8DC54C and L-EF24FBDB are open.
- 2026-12-02: unversioned model package `embryolens-segformer-v1` created without the `Environment` map; status Completed, tags project=embryolens-lite and lab=L3, no approval status (not applicable to unversioned packages).
- 2026-12-02: `teardown.py --lab L3` implemented by Codex, reviewed by OpenCode (no defects; added an `--all --yes` order test), integrated: 27 passed in tests/test_aws_lab.py, 69 passed / 1 deselected overall. Live dry-run found only `embryolens-segformer-v1` (WOULD DELETE) and reported the absent card and group as not found, confirming the missing-resource error handling against the real API. Remaining: group, approval and Model Card once quotas L-BC8DC54C and L-EF24FBDB are granted.
- 2026-12-23: AWS closed both quota requests (L-BC8DC54C and L-EF24FBDB) and the quota values remain 0, so the group, version approval and Model Card cannot be created on this account. Model Card content stays in the lab guide. Project report written in `docs/project-report.md`.
