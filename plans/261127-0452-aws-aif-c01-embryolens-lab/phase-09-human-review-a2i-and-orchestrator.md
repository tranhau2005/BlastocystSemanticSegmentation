---
phase: 9
title: "A2I human review and orchestrator"
status: pending
priority: P1
effort: "3.5h"
dependencies: [4, 8]
---

# Phase 9 (Lab L6b): A2I human review and orchestrator

## Goal

Ghép toàn bộ hệ thống: khi có ảnh mới trong S3, Lambda gọi endpoint. Nếu `needs_review`, Lambda mở A2I human loop với private workforce. Sau đó Lambda gọi KB và Converse (có Guardrail) rồi ghi kết quả vào `results/<id>/`.

## Key insights

- Domain D4, nhóm human oversight: A2I dùng cho các dự đoán có độ tin cậy thấp. Phân biệt A2I với Ground Truth (gán nhãn dữ liệu để train) và Mechanical Turk (lực lượng làm việc công cộng). Dữ liệu y tế phải dùng private workforce.
- A2I cho model tự build dùng **custom task type**: tạo Flow Definition (human review workflow), worker task template và Cognito private workteam, rồi gọi `StartHumanLoop` từ Lambda.
- Template dùng `crowd-classifier` để hiển thị overlay. Câu hỏi: "Mask đúng / Sai ICM / Sai TE / Sai ZP / Ảnh không đạt chất lượng", kèm ô ghi chú. Overlay được truyền qua presigned URL hoặc grant `s3:GetObject` cho A2I.
- Lambda **không chờ** human loop xong. Nó đánh dấu `review_status=pending` trong `report.json`. Kết quả review được ghi vào `a2i/output/`. Một EventBridge rule bắt sự kiện "SageMaker A2I HumanLoop Status Change" và cập nhật lại `report.json` qua Lambda.
- Giá A2I cho custom task được tính theo mỗi object được review. Kiểm tra trang pricing trước khi chạy. Ngân sách dự kiến cho khoảng 20 object.

## Files to create / modify

- Create: `deploy/aws/a2i/worker-template.html`. Template crowd-html hiển thị overlay, metrics và các lựa chọn phân loại.
- Create: `scripts/aws/create_human_review.py`. Tạo private workteam (Cognito, mời email của bạn), upload template (`CreateHumanTaskUi`) và tạo Flow Definition với output `a2i/output/`.
- Create: `deploy/aws/lambda/orchestrator.py`. Chỉ dùng thư viện chuẩn và boto3. Hàm `handler(event)`: đọc S3 key → `invoke_endpoint` → ghi mask, overlay và metrics → nếu cần review thì `start_human_loop` → `retrieve` → `converse` (có guardrail) → ghi `report.json`. Mỗi bước là một hàm nhỏ, nhận client qua tham số để test được.
- Create: `deploy/aws/lambda/review_callback.py`. Handler cho EventBridge, ghi kết quả review vào `report.json`.
- Create: `scripts/aws/deploy_orchestrator.py`. Đóng gói zip, tạo hoặc cập nhật 2 Lambda (timeout 90 giây, 512 MB), gắn S3 notification cho prefix `incoming/` và hậu tố `.bmp`/`.png`, tạo EventBridge rule.
- Create: `tests/test_lambda_orchestrator.py`. Dùng `botocore.stub.Stubber` cho các client: trường hợp bình thường không cần review; trường hợp cần review thì gọi `start_human_loop`; trường hợp guardrail can thiệp thì report ghi `blocked`; trường hợp endpoint lỗi thì ghi `error.json` và không gọi Bedrock.
- Modify: `deploy/aws/iam/*.json` (role cho Lambda: invoke endpoint, bedrock retrieve/converse/apply-guardrail, sagemaker-a2i StartHumanLoop, S3 prefix, KMS), `scripts/aws/teardown.py` (Lambda, notification, EventBridge rule, flow definition, task UI, workteam, user pool) và `docs/aws-aif-c01-lab-guide.md`.

## Tasks & steps

1. Tạo workteam và nhận email mời. Đăng nhập worker portal một lần.
2. Tạo flow definition, rồi thử `StartHumanLoop` bằng tay với một overlay.
3. Viết test cho orchestrator trước, sau đó cài đặt và chạy `pytest tests/test_lambda_orchestrator.py -q`.
4. Deploy Lambda và upload 5 ảnh vào `incoming/`. Trong đó chọn ít nhất 1 ảnh có confidence thấp, dựa theo danh sách OOF ở phase 3.
5. Review ảnh trong worker portal và kiểm tra `report.json` được cập nhật.

## Verification

- 5 ảnh upload sinh ra 5 thư mục `results/<id>/` đầy đủ.
- Ít nhất 1 human loop ở trạng thái `Completed` và `report.json` có `review_status=completed`.
- Test unit pass. `pytest` toàn bộ pass.

## Risks

- S3 trigger ghi kết quả vào cùng bucket có thể tạo vòng lặp vô hạn. Chỉ trigger theo prefix `incoming/` và ghi kết quả ra `results/`.
- Lambda timeout do cold start của endpoint. Đặt timeout 90 giây, và nếu `invoke_endpoint` timeout thì retry một lần.
- Không gửi dữ liệu bệnh nhân thật vào workforce. Lab chỉ dùng ảnh dataset.
