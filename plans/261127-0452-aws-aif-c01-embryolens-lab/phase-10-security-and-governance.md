---
phase: 10
title: "Security and governance"
status: pending
priority: P2
effort: "1.5h"
dependencies: [9]
---

# Phase 10 (Lab L7): Security and governance

## Goal

Kiểm tra lại bảo mật và quản trị của hệ thống đang chạy: IAM least privilege, mã hóa KMS, Macie quét bucket, CloudTrail ghi lại các lần gọi Bedrock và SageMaker, và Bedrock invocation logging.

## Key insights

- Domain D5: IAM policy và role, KMS, Macie (phát hiện PII trong S3), CloudTrail (ghi lại API call), AWS Config, Inspector, Artifact (báo cáo tuân thủ như HIPAA, ISO), Audit Manager, Trusted Advisor; data residency; shared responsibility với dịch vụ managed AI. Bedrock không dùng dữ liệu của khách hàng để train model nền.
- Dữ liệu demo không có PII. Lab cố tình upload một file giả lập chứa `PID-123456` và tên giả để Macie phát hiện.

## Files to create / modify

- Create: `scripts/aws/security_audit.py`. In báo cáo gồm: cấu hình mã hóa bucket; policy của role (thu hẹp `Resource` về bucket/prefix, endpoint ARN, KB ARN và guardrail ARN cụ thể); trạng thái CloudTrail; 10 event Bedrock và SageMaker gần nhất qua `LookupEvents`.
- Create: `deploy/aws/security/macie-test-object.txt`. Dữ liệu PII giả lập, ghi rõ là fake.
- Modify: `deploy/aws/iam/lab-execution-policy.json`. Thay các wildcard còn lại bằng ARN cụ thể.
- Modify: `scripts/aws/teardown.py`. Tắt Macie job và Macie, tắt Bedrock invocation logging, và lên lịch xóa KMS key sau 7 ngày, phải có xác nhận riêng.
- Modify: `docs/aws-aif-c01-lab-guide.md`. Thêm bảng "service → câu hỏi bảo mật/tuân thủ" và 5 câu ôn thi.

## Tasks & steps

1. Bật Bedrock model invocation logging, ghi ra `logs/bedrock/` trong bucket.
2. Chạy một Macie one-time sensitive data discovery job, chỉ quét prefix `security-test/`, rồi xem finding.
3. Dùng IAM Access Analyzer để sinh policy từ CloudTrail và so sánh với policy hiện tại.
4. Chạy `security_audit.py` và ghi kết quả vào lab guide.
5. Đọc AWS Artifact (không tốn phí) và ghi chú về HIPAA BAA.

## Verification

- Macie có ít nhất 1 finding cho file giả lập.
- CloudTrail có event `InvokeModel`/`Converse` và `InvokeEndpoint`.
- Policy không còn `"Resource": "*"`, trừ các action bắt buộc như `bedrock:ListFoundationModels`.

## Risks

- Macie tính phí theo lượng dữ liệu quét. Giới hạn job ở prefix `security-test/` và tắt Macie trong phase 11.
