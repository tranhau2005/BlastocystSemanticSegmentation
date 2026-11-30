---
phase: 5
title: "Model Registry and Model Card"
status: pending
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
