---
phase: 6
title: "Bedrock report generation"
status: pending
priority: P1
effort: "2h"
dependencies: [1]
---

# Phase 6 (Lab L4): Bedrock report generation

## Goal

Dùng Bedrock Converse API để model multimodal đọc ảnh overlay cùng `metrics.json` và viết báo cáo hình thái theo schema JSON cố định. Thử nghiệm các kỹ thuật prompt và tham số inference.

## Key insights

- Domain D2 và D3: token, context window, temperature, top-p, max tokens; zero-shot, few-shot và chain-of-thought; hallucination; chi phí tính theo token input/output; so sánh Playground với API.
- Model: Claude Haiku-class, đã chốt với bạn. Trong lab guide vẫn có một đoạn lý thuyết so sánh Haiku và Sonnet về chi phí và chất lượng (không chạy Sonnet).
- Báo cáo **chỉ mô tả hình thái**, kèm dòng "cần chuyên viên xác nhận". Không đưa ra quyết định chuyển phôi (phase 8 sẽ dùng Guardrail để chặn việc này).
- Ép output đúng schema bằng tool use (`toolConfig` với JSON schema) thay vì chỉ dặn trong prompt. Đây là ví dụ thực tế cho chủ đề structured output.

## Files to create / modify

- Create: `deploy/aws/prompts/report_system_v1.txt`. System prompt gồm vai trò, phạm vi được phép, định dạng output và ràng buộc an toàn.
- Create: `deploy/aws/prompts/report_schema.json`. Các trường: `structures_detected`, `expansion_estimate`, `icm_description`, `te_description`, `zp_description`, `quality_flags`, `limitations`, `citations[]`.
- Create: `scripts/aws/bedrock_report.py`. Gồm `generate_report(overlay_png, metrics, context_chunks=None, guardrail=None) -> dict`. Có tham số CLI `--temperature`, `--shots 0|2` và `--cot`. Ghi lại token usage và latency.
- Modify: `docs/aws-aif-c01-lab-guide.md`. Thêm bảng so sánh output theo temperature (0, 0.5, 1) và số shot, cùng 5 câu ôn thi.

## Tasks & steps

1. Thử trên Bedrock Playground: upload overlay và dán metrics.
2. Viết `bedrock_report.py` và chạy trên 3 ảnh mẫu với 4 cấu hình.
3. Ghi nhận các trường hợp hallucination, ví dụ model bịa ra số đo không có trong metrics. Đây là lý do cần RAG và Guardrail ở các phase sau.

## Verification

- Output parse được và đúng schema (script tự validate bằng `jsonschema`, hoặc kiểm tra key thủ công nếu không muốn thêm dependency).
- Script in ra token usage input/output và ước tính chi phí cho mỗi lần gọi.

## Risks

- Model ID thay đổi theo thời gian. ID chỉ đọc từ `configs/aws_lab.yaml`, nên kiểm tra trên Console trước khi chạy.
