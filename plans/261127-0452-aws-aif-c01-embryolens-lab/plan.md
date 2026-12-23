---
title: "EmbryoLens Lite: AWS AIF-C01 lab với model blastocyst segmentation"
description: "Deploy SegFormer-B2 lên SageMaker và xây lớp GenAI (Bedrock, KB, Guardrails) cùng A2I human review để thực hành AWS AI Practitioner AIF-C01."
status: pending
priority: P2
effort: 22h
branch: feat/aws-aif-c01-lab
tags: [infra, feature, aws, learning]
blockedBy: []
blocks: []
created: 2026-11-27
---

# EmbryoLens Lite: AWS AIF-C01 lab

## Overview

Ảnh blastocyst được upload lên S3 sẽ kích hoạt một Lambda orchestrator. Lambda gọi SageMaker Serverless endpoint (SegFormer-B2) để lấy mask ICM/TE/ZP, chỉ số hình thái và điểm tin cậy. Nếu điểm tin cậy thấp, Lambda mở một human loop trên A2I. Sau đó Lambda truy vấn Knowledge Base về chuẩn chấm điểm phôi và gọi Bedrock Converse (có Guardrail) để viết báo cáo nháp có trích dẫn. Mỗi phase là một lab gắn với domain của đề AIF-C01 và có bước teardown riêng.

Nguồn: [brainstorm trong session], [KB sources report](../reports/research-261127-1126-blastocyst-grading-kb-sources.md).

## Architecture

![EmbryoLens Lite AWS architecture](./assets/embryolens-aws-architecture.drawio.png)

Nguồn có thể chỉnh sửa: [embryolens-aws-architecture.drawio](../../docs/architecture/embryolens-aws-architecture.drawio). File PNG có nhúng sẵn XML nên mở bằng draw.io cũng sửa được. Các bước 3 đến 5 vẽ theo thứ tự xử lý; thực tế Lambda gọi lần lượt SageMaker, Knowledge Base và Bedrock. Sơ đồ không vẽ Batch Transform (phase 4) và Model Registry/Model Card (phase 5) để giữ hình gọn.

## Key decisions

- **Region us-east-1.** Ở đây có đủ model Bedrock, S3 Vectors và A2I. Mọi tài nguyên đều gắn tag `project=embryolens-lite` để script teardown tìm và xóa.
- **Serverless endpoint, chạy CPU.** Ảnh xám 450×351 được resize về 384px, payload chỉ khoảng 0.5 MB, nằm trong giới hạn 4 MB của serverless. Không dùng instance GPU.
- **Hugging Face PyTorch inference DLC** đã có sẵn `transformers`. File `config.json` của SegFormer được đóng gói vào `model.tar.gz`, nên endpoint không cần tải gì từ Hugging Face Hub.
- **Endpoint tự vẽ overlay.** Nhờ vậy Lambda chỉ cần `boto3` và thư viện chuẩn, không phải tạo layer.
- **KB dùng S3 Vectors, không dùng OpenSearch Serverless.** OpenSearch Serverless có chi phí tối thiểu theo OCU, sẽ phá ngân sách 15 USD.
- **Ngưỡng A2I `tau` được calibrate trên dự đoán out-of-fold** của 5 checkpoint fold, không dùng tập test frozen.
- **Cấu hình nằm trong `configs/aws_lab.yaml`.** Code không hardcode tên tài nguyên.
- **Quyết định đã chốt với bạn (2026-11-27):** code nằm trên branch mới `feat/aws-aif-c01-lab` tạo từ `main`. Model viết báo cáo là Claude Haiku-class. `docs/aws-aif-c01-lab-guide.md` viết hoàn toàn bằng tiếng Anh.
- **Quyết định 2026-11-29: Bedrock đang bị chặn ở cấp tài khoản.** Gọi Claude Haiku 4.5 và Titan Embed v2 đều trả `ValidationException: Operation not allowed`, form use case của Anthropic chưa gửi. Làm nhánh SageMaker (phase 2 → 5) trước trong lúc chờ Support. Nếu tới phase 6 vẫn bị chặn, phần sinh report dùng một LLM API bên thứ 3 sau hàm `generate_report`, chọn backend qua `configs/aws_lab.yaml` (mặc định `bedrock`), API key để trong Secrets Manager và chỉ gửi số liệu, không gửi ảnh. Phase 7 và 8 chờ quyền Bedrock.

## Phases

| # | Phase | Domain AIF-C01 | Effort | Status |
|---|-------|----------------|--------|--------|
| 1 | [Account foundation](./phase-01-account-foundation.md) | D5 | 1.5h | Done (2026-11-28) |
| 2 | [ML lifecycle and data](./phase-02-ml-lifecycle-and-data.md) | D1 | 1h | Done (2026-11-30) |
| 3 | [Inference package](./phase-03-inference-package.md) | D1 | 4h | Done (2026-11-30) |
| 4 | [Deploy serverless and batch](./phase-04-deploy-serverless-and-batch.md) | D1 | 2.5h | Done (2026-12-01); Batch Transform dry-run only (quota declined) |
| 5 | [Model Registry and Model Card](./phase-05-model-registry-and-card.md) | D1, D4 | 1h | Partial: unversioned package only (group and card quotas declined 2026-12-23) |
| 6 | [Bedrock report generation](./phase-06-bedrock-report-generation.md) | D2, D3 | 2h | Pending |
| 7 | [Knowledge Base RAG](./phase-07-knowledge-base-rag.md) | D3 | 2h | Pending |
| 8 | [Guardrails](./phase-08-guardrails.md) | D4 | 1.5h | Pending |
| 9 | [A2I human review and orchestrator](./phase-09-human-review-a2i-and-orchestrator.md) | D4, D3 | 3.5h | Pending |
| 10 | [Security and governance](./phase-10-security-and-governance.md) | D5 | 1.5h | Pending |
| 11 | [Build vs buy and teardown](./phase-11-build-vs-buy-and-teardown.md) | D1, D3 | 1.5h | Pending |

Thứ tự phụ thuộc: 1 → 2 → 3 → 4 → 5. Nhánh GenAI 6 → 7 → 8 chỉ cần phase 1. Phase 9 cần cả 4 và 8. Phase 10 và 11 chạy cuối cùng.

## Success criteria

- [ ] Upload một ảnh vào `incoming/` thì sinh ra `results/<id>/` gồm mask, overlay, `metrics.json` và `report.json` có trích dẫn từ KB.
- [ ] Mask trả về từ endpoint khớp với kết quả chạy local (Dice ≥ 0.999 với cùng ảnh).
- [ ] Ảnh có điểm tin cậy dưới `tau` tạo được một human loop, và kết quả review được ghi vào S3.
- [ ] Guardrail chặn câu hỏi về quyết định chuyển phôi.
- [ ] Mỗi phase có 5 câu ôn thi trong `docs/aws-aif-c01-lab-guide.md`.
- [ ] Tổng chi phí dưới 15 USD. Chạy `teardown.py --all` xong thì Tag Editor không còn tài nguyên tính phí nào (trừ KMS key đang chờ xóa).

## Budget estimate

| Item | Ước tính |
|---|---|
| SageMaker Serverless (khoảng 200 lần gọi) và Batch Transform ml.m5.large (dưới 15 phút) | khoảng 1 USD |
| Bedrock: Claude Haiku-class và Titan Embed v2, vài trăm lần gọi | khoảng 2 USD |
| A2I: khoảng 20 object, mỗi object 0.08 USD | khoảng 2 USD |
| KMS key, Macie (một job dưới 100 MB), S3, Lambda, CloudTrail | khoảng 2 USD |
| Dự phòng | khoảng 8 USD |
- Quyết định 2026-11-30: từ phase 3 trở đi, người dùng tự tạo và thao tác mọi tài nguyên AWS trên Console theo runbook trong lab guide. Script boto3 chỉ dùng để kiểm tra chỉ đọc, chuẩn bị file cục bộ (build `model.tar.gz`, calibrate tau) và teardown dry-run; master không tự gọi API tạo, sửa hay xóa tài nguyên.
