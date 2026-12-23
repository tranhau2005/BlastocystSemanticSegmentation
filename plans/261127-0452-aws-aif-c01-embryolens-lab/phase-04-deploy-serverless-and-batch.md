---
phase: 4
title: "Deploy serverless and batch"
status: completed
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

## Quota (kiểm tra 2026-11-30)

- Serverless: tối đa 5 endpoint, tổng concurrency 10, đủ cho lab.
- Batch Transform: quota bằng 0 cho mọi instance. Đã xin tăng `ml.m5.large for transform job usage` (L-236AE59F) lên 1, trạng thái PENDING.
- Quyết định của người dùng: vẫn viết đủ `run_batch_transform.py`; trong lúc chờ quota, chạy 20 ảnh `batch/input/` bằng cách gọi serverless endpoint lần lượt (`invoke_endpoint.py --batch`), ghi kết quả vào `batch/output/`.

## Implementation contract (2026-12-01)

The user created the Model, endpoint config and endpoint in the Console (names, image and memory in `configs/aws_lab.yaml` under `sagemaker:`; serverless memory is 3072 MB because of the account quota). `deploy_endpoint.py` is dropped. The IAM policy is already updated by the master. Workers never call AWS; every test uses `botocore.stub.Stubber`.

Files the worker owns:

- Create `scripts/aws/invoke_endpoint.py`, reusing `scripts/aws/common.py` (`load_lab_config`, `make_client`).
  - Single mode: `--image PATH` sends a local image to `sagemaker.endpoint_name` with `ContentType` from the suffix (`.bmp` → `image/bmp`, `.png` → `image/png`, `.jpg/.jpeg` → `image/jpeg`) and `Accept=application/json`. `--repeat N` (default 2) times every call with `time.perf_counter`; the first call is reported as cold, the rest as warm (min/mean). Decode the response (schema from `src/blastocyst_segmentation/serving/sagemaker_handler.py::output_fn`: `masks` {ICM, TE, ZP} base64 PNG, `overlay` base64 PNG, `metrics`, `confidence`) and write `artifacts/aws_lab/invoke/<stem>/{ICM,TE,ZP,overlay}.png` and `response.json` (without the base64 fields).
  - `--parity`: extract `artifacts/aws_lab/model.tar.gz` into a temporary directory, load it with `blastocyst_segmentation.serving.predictor.load_predictor`, predict the same image locally, and print the per-class Dice between endpoint and local masks. Exit 1 if any class is below 0.999. Treat two empty masks as Dice 1.0.
  - `--batch`: list objects under `prefixes.batch` + `input/` in the configured bucket, invoke the endpoint for each, and write the JSON response body to `prefixes.batch` + `output/<input file name>.out` (same naming as Batch Transform). Dry-run by default (print the planned keys); `--yes` performs the reads, invokes and `put_object` calls, passing `ExpectedBucketOwner` from STS. Print a per-image line (latency, `needs_review`) and a summary (count, review rate, mean latency).
- Create `scripts/aws/run_batch_transform.py`. Dry-run by default: print the `create_transform_job` request. With `--yes`, create the job: `ModelName` from config, input `S3Prefix` `s3://<bucket>/batch/input/`, `ContentType=image/bmp`, `SplitType=None`, output `s3://<bucket>/batch/output/` with `Accept=application/json`, `AssembleWith=None` and `KmsKeyId=<kms_key_alias>`, `TransformResources` one `sagemaker.transform_instance_type`, `MaxPayloadInMB=6`, `BatchStrategy=SingleRecord`, tags from `standard_tags(config, "L2")`, job name `embryolens-lite-batch-<UTC yyyymmdd-HHMMSS>`. Before creating, read the service quota `L-236AE59F` (service-quotas `get_service_quota`); if it is below 1, print a clear message and exit 2 without creating. `--wait` polls `describe_transform_job` with `wait_until` until `Completed`/`Failed`/`Stopped` and prints the final status and failure reason.
- Modify `scripts/aws/teardown.py`: add lab `L2` to `--lab` choices and deleters for the SageMaker endpoint, endpoint config and model named in `sagemaker:` (in that order, before the existing ones), skipping resources that do not exist (`ValidationException` "Could not find"). `--all` includes them. Dry-run must not call any delete API.
- Tests: create `tests/test_aws_inference.py` (Stubber) covering content-type selection, cold/warm reporting, response decoding to files under `tmp_path`, Dice parity pass/fail (including two empty masks), `--batch` dry-run makes no `invoke_endpoint`/`put_object` call, `--batch --yes` writes `<name>.out`, transform dry-run makes no create call, transform exits 2 when quota is 0, and the request shape when quota is 1. Extend `tests/test_aws_lab.py` for the L2 deleters (dry-run lists, `--yes` deletes endpoint → config → model, missing resources are skipped).

Do not modify: `configs/aws_lab.yaml`, `deploy/aws/iam/*`, `docs/`, `plans/`, the serving package, `README.md`, `src/blastocyst_segmentation/models/factory.py`.

Test commands: `pytest tests/test_aws_inference.py tests/test_aws_lab.py -q`, then `pytest -q -m "not slow"`.

## Results

- 2026-12-01: code for invoke/batch/transform/teardown implemented by OpenCode, reviewed by Codex (4 findings fixed: L2 teardown scoped to SageMaker only, wait for endpoint deletion, nested batch output keys, `BatchStrategy` removed), 60 tests pass.
- 2026-12-01 first invoke on a development image (serverless 3072 MB): cold 35.5 s, warm 2.97 s (min of 2), parity Dice ICM/TE/ZP = 1.000000. Confidence 0.907, `needs_review=false`.
- 2026-12-01: AWS declined quota L-236AE59F (case closed). User decision: cover Batch Transform with the dry-run request only; the serverless `--batch` run supplies `batch/output/`. L2b section of the lab guide written. Phase complete.
- 2026-12-01 20-image `--batch` run through the serverless endpoint: 20 `.out` files in `batch/output/` (SSE-KMS). First call cold 33.9 s, the other 19 warm 2.77–2.98 s, mean 4.44 s. 4 of 20 (20%) flagged `needs_review` (R12-0293a, R12-0354, R16-0157a, R16-0270A).
