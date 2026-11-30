---
phase: 7
title: "Knowledge Base RAG"
status: pending
priority: P1
effort: "2h"
dependencies: [6]
---

# Phase 7 (Lab L5): Knowledge Base RAG

## Goal

Tạo Bedrock Knowledge Base từ 3 PDF có giấy phép CC và một file tóm tắt Gardner tự viết, dùng S3 Vectors làm vector store. Nối KB vào `bedrock_report.py` để báo cáo có trích dẫn.

## Key insights

- Domain D3: so sánh RAG, fine-tuning, continued pre-training và prompt engineering (chi phí, độ tươi của dữ liệu, độ phức tạp); embeddings; vector database; chunking; `Retrieve` và `RetrieveAndGenerate`.
- Nguồn tài liệu và giấy phép: xem [KB sources report](../reports/research-261127-1126-blastocyst-grading-kb-sources.md). Tài liệu Istanbul 2025 có giấy phép CC BY-NC, chỉ dùng cho học tập.
- **Không dùng OpenSearch Serverless**, vì chi phí tối thiểu theo OCU sẽ vượt ngân sách. Dùng S3 Vectors.
- Embedding model là Titan Text Embeddings V2. Chunking dùng fixed-size khoảng 300 token, overlap 20%. Có thể thử thêm semantic chunking để so sánh.

## Files to create / modify

- Create: `deploy/aws/kb/gardner-grading-summary.md`. Tự viết bằng lời của bạn: expansion 1–6, ICM/TE A/B/C, ICM/TE chỉ được chấm từ expansion 3 trở đi, có trích dẫn tài liệu 1 và 2.
- Create: `deploy/aws/kb/sources.yaml`. Gồm URL, giấy phép, đường dẫn S3 đích và metadata (`type`, `year`, `topic`).
- Create: `scripts/aws/create_knowledge_base.py`. Tải 3 PDF về thư mục tạm, upload lên `kb/` cùng `<file>.metadata.json`, tạo S3 vector bucket và index, tạo KB, data source, rồi chạy ingestion job và chờ hoàn tất.
- Create: `scripts/aws/query_kb.py`. Chạy 4 câu hỏi test có sẵn nguồn mong đợi, in kết quả kèm citation và tự kiểm tra nguồn trả về có đúng không.
- Modify: `scripts/aws/bedrock_report.py`. Thêm `--kb`: gọi `Retrieve` với query sinh từ metrics, rồi đưa các chunk vào prompt và trường `citations`.
- Modify: `deploy/aws/iam/lab-execution-policy.json`, `scripts/aws/teardown.py` (deleter cho KB, data source, vector index và vector bucket), và `docs/aws-aif-c01-lab-guide.md`.

## Tasks & steps

1. Viết file tóm tắt Gardner và `sources.yaml`.
2. Tạo KB bằng script. Sau đó mở Console để xem lại cấu hình, nhằm làm quen giao diện.
3. Chạy `query_kb.py` với bộ câu hỏi test và thử dùng metadata filter `topic=morphometry`.
4. So sánh báo cáo có KB và không có KB về số lần bịa thông tin.

## Verification

- Ingestion job ở trạng thái `COMPLETE` và có 4 tài liệu.
- Ít nhất 3/3 câu hỏi về nội dung trả đúng nguồn mong đợi.
- `report.json` có `citations` không rỗng, trỏ về các URI trong `kb/`.

## Risks

- Hỗ trợ S3 Vectors cho KB hoặc API của nó có thể khác ở region đang dùng. Nếu không có, phương án dự phòng là Aurora PostgreSQL Serverless v2 với pgvector, đặt min ACU bằng 0 nếu được hỗ trợ, và ghi rõ chi phí. Không dùng OpenSearch Serverless.
- PDF bị lỗi khi tải tự động thì tải bằng tay và đặt vào thư mục tạm.
