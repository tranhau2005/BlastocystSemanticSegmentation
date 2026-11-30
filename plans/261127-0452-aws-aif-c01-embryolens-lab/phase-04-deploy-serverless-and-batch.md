---
phase: 4
title: "Deploy serverless and batch"
status: pending
priority: P1
effort: "2.5h"
dependencies: [3]
---

# Phase 4 (Lab L2b): Deploy serverless and batch

## Goal

Deploy `model.tar.gz` thành SageMaker Serverless endpoint và chạy Batch Transform trên 20 ảnh. Từ đó so sánh thực tế 4 kiểu inference: Real-time, Serverless, Async và Batch.

## Key insights

- Domain D1 hay hỏi tình huống chọn kiểu inference:
  - **Real-time**: độ trễ thấp và ổn định, nhưng tính tiền theo giờ instance.
  - **Serverless**: dùng tới đâu trả tới đó, nhưng có cold start, không có GPU, payload tối đa 4 MB, RAM tối đa 6 GB.
  - **Async**: payload lớn và xử lý lâu, input/output đi qua S3, có thể scale về 0.
  - **Batch Transform**: xử lý offline cả bộ dữ liệu, không cần endpoint chạy thường trực.
- Image: Hugging Face PyTorch Inference DLC cho CPU. Lấy URI bằng `sagemaker.image_uris.retrieve` hoặc tra trong bảng DLC, rồi ghi vào config.
- Serverless dùng `MemorySizeInMB=4096` và `MaxConcurrency=2`.

## Files to create / modify

- Create: `scripts/aws/deploy_endpoint.py`. Tạo Model, EndpointConfig (ServerlessConfig) và Endpoint, có gắn tag, rồi chờ `InService`.
- Create: `scripts/aws/invoke_endpoint.py`. Gửi một ảnh lên endpoint, lưu mask và overlay vào `artifacts/aws_lab/invoke/`, đo latency cold và warm, và kiểm tra parity với predictor local (Dice ≥ 0.999).
- Create: `scripts/aws/run_batch_transform.py`. Chạy job trên `ml.m5.large`, đọc `batch/input/`, ghi `batch/output/`, `SplitType=None`, mỗi ảnh một record.
- Modify: `scripts/aws/teardown.py`. Thêm deleter cho endpoint, endpoint config và model.
- Modify: `deploy/aws/iam/lab-execution-policy.json`. Cấp quyền đọc `models/` và `batch/`, ghi `batch/output/`, và quyền dùng KMS key.
- Modify: `docs/aws-aif-c01-lab-guide.md`. Thêm bảng so sánh 4 kiểu inference, ghi lại latency và chi phí đo được, cùng 5 câu ôn thi.

## Tasks & steps

1. Deploy serverless, rồi gọi endpoint 2 lần để thấy rõ cold start và warm.
2. Chạy Batch Transform và tải output về để kiểm tra JSON.
3. Mở CloudWatch logs của endpoint và job để biết vị trí log, phục vụ việc xử lý lỗi sau này.
4. *(Đọc, không deploy)* Ghi chú khi nào chọn Async hoặc Real-time cho tình huống "phòng lab chụp ảnh time-lapse liên tục".

## Verification

- `invoke_endpoint.py` in ra parity Dice ≥ 0.999 và latency warm dưới 5 giây.
- `batch/output/` có 20 file `.out` theo đúng schema JSON.

## Risks

- Cold start serverless có thể vượt timeout 60 giây khi load model 110 MB và import transformers. Nếu xảy ra thì tăng memory lên 6144 MB, và trong lab guide ghi lại rằng đây chính là trade-off của serverless.
- Batch Transform tính tiền theo thời gian instance. Job tự dừng khi xong, nhưng nên kiểm tra trạng thái `Completed`.

## Teardown

`python scripts/aws/teardown.py --lab L2 --yes`. Endpoint serverless không tốn tiền khi không có request, nhưng vẫn nên xóa sau phase 9.
