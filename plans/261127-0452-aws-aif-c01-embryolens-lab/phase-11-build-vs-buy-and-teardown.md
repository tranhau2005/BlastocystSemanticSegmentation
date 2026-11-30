---
phase: 11
title: "Build vs buy and teardown"
status: pending
priority: P2
effort: "1.5h"
dependencies: [10]
---

# Phase 11 (Lab L8): Build vs buy and teardown

## Goal

Viết phân tích build-vs-buy (không deploy), ôn tập tổng hợp, và teardown toàn bộ để chi phí về 0.

## Key insights

- Domain D1 và D3: AI service có sẵn (Rekognition, Textract, Comprehend/Comprehend Medical, Transcribe, Translate, Polly, Lex, Kendra, Personalize, Q) so với SageMaker (build/train riêng) và so với Bedrock (foundation model).
- Rekognition Custom Labels chỉ làm classification và object detection bằng bounding box, không làm semantic segmentation multi-label. Vì vậy SageMaker là lựa chọn đúng cho bài toán này. Chi phí inference theo giờ của Custom Labels cũng là lý do không chạy thử.
- Comprehend Medical có thể trích thông tin từ ghi chú lâm sàng dạng text. Đây là ví dụ cho trường hợp nên dùng service có sẵn.

## Files to create / modify

- Modify: `docs/aws-aif-c01-lab-guide.md`. Thêm bảng "bài toán → nên dùng AI service, SageMaker hay Bedrock" (10 tình huống), mục ôn tập tổng hợp (bảng domain → lab → service) và checklist teardown.
- Modify: `scripts/aws/teardown.py`. Hoàn thiện chế độ `--all` theo thứ tự: S3 notification, Lambda, EventBridge, A2I, Guardrail, KB, vectors, endpoint, Model Card và Registry, Macie, logging, rồi objects trong bucket và bucket, Budget, và cuối cùng lên lịch xóa KMS key.

## Tasks & steps

1. Viết phân tích build-vs-buy và bảng 10 tình huống.
2. Chạy `teardown.py --all` ở dry-run, xem lại danh sách, rồi chạy `--yes`.
3. Kiểm tra bằng Tag Editor (tag `project=embryolens-lite`) và Cost Explorer sau 24 giờ.

## Verification

- Tag Editor không còn tài nguyên nào, trừ KMS key ở trạng thái `PendingDeletion`.
- `aws sagemaker list-endpoints`, `aws bedrock-agent list-knowledge-bases` và `aws lambda list-functions` không còn tài nguyên `embryolens`.
- Tổng chi phí trên Cost Explorer dưới 15 USD.

## Risks

- Workteam Cognito và user pool không được Tag Editor liệt kê đầy đủ. Teardown phải xóa riêng, theo tên trong config.
