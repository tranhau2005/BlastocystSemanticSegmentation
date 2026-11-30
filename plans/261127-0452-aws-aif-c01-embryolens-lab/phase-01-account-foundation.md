---
phase: 1
title: "Account foundation"
status: completed
priority: P1
effort: "1.5h"
dependencies: []
---

# Phase 1 (Lab L0): Account foundation

## Goal

Chuẩn bị một tài khoản AWS an toàn và có giới hạn chi phí: budget alarm, IAM role, S3 bucket mã hóa bằng KMS và quyền truy cập model Bedrock. **Bạn tự tạo tài nguyên trên Console** theo runbook trong lab guide. Code chỉ cung cấp config, policy để dán vào Console, script kiểm tra chỉ đọc, và script teardown.

## Key insights

- Domain D5: shared responsibility model, IAM least privilege, mã hóa dữ liệu lúc lưu trữ (at rest).
- Quyết định 2026-11-27: tài nguyên phase 1 được tạo bằng tay trên Console để học thao tác, không dùng script tạo. `verify_account.py` chỉ gọi API đọc (Get/List/Describe) và so kết quả với `configs/aws_lab.yaml`.
- Mọi tài nguyên gắn tag `project=embryolens-lite` và `lab=L0`. Teardown dò tài nguyên qua Resource Groups Tagging API, và dùng tên trong config cho những gì Tagging API không liệt kê (Budget, IAM role).
- Bucket dùng SSE-KMS với customer managed key ngay từ đầu. Phase 10 chỉ kiểm tra lại.
- Cập nhật 2026-11-27: người dùng tạo IAM user `lab-user` (AdministratorAccess) thay cho Identity Center user, CLI dùng access key qua profile `embryolens`. Tài nguyên lab vẫn ở `us-east-1`. Access key phải xóa khi xong lab.

## Files to create / modify (worker owns exactly these)

- Create `configs/aws_lab.yaml`: `region: us-east-1`, `project: embryolens-lite`, `bucket` (giá trị mặc định `embryolens-lite-CHANGE-ME`, người dùng tự sửa vì tên bucket là duy nhất toàn cầu), `kms_key_alias: alias/embryolens-lite`, `execution_role_name: embryolens-lite-execution`, `budget: {name: embryolens-lite-monthly, limit_usd: 15, thresholds_pct: [50, 80, 100]}`, `prefixes` (`incoming/`, `results/`, `models/`, `kb/`, `batch/`, `a2i/`), `bedrock` model ID cho Claude Haiku-class và `amazon.titan-embed-text-v2:0`, `a2i.tau: 0.5` (tạm, phase 3 ghi đè), `tags: {project: embryolens-lite}`. Không chứa email, account ID hay credentials.
- Create `scripts/aws/common.py`: `load_lab_config(path=None) -> dict` (mặc định `configs/aws_lab.yaml` tính từ gốc repo, báo lỗi rõ nếu thiếu key bắt buộc), `make_client(service, config, session=None)` (dùng region trong config), `standard_tags(config, lab) -> list[dict]` (dạng `[{"Key":..., "Value":...}]`), `wait_until(predicate, timeout_s, interval_s)`.
- Create `scripts/aws/verify_account.py`: kiểm tra chỉ đọc, in bảng PASS/FAIL/WARN, exit code 1 nếu có FAIL. Các kiểm tra:
  1. `bucket` trong config không còn `CHANGE-ME`.
  2. Bucket tồn tại; Block Public Access bật đủ 4 cờ; default encryption là `aws:kms` và key ID trỏ tới đúng key của alias; bucket có tag `project`.
  3. KMS alias tồn tại, key ở trạng thái `Enabled`, là customer managed; rotation bật thì PASS, tắt thì WARN.
  4. Budget tên trong config tồn tại, limit 15 USD, kiểu COST, có notification ở 50/80/100%, mỗi notification có ít nhất một subscriber (không in email ra).
  5. IAM role tồn tại; trust policy cho phép `sagemaker.amazonaws.com` và `lambda.amazonaws.com`.
  6. Bedrock: hai model ID trong config có trong `list_foundation_models`; nếu botocore có `get_foundation_model_availability` thì gọi thêm và báo trạng thái truy cập (WARN nếu chưa authorized, không FAIL).
  Account ID lấy từ `sts.get_caller_identity`. Chỉ được gọi API đọc.
- Create `scripts/aws/render_iam.py`: thay placeholder `${bucket}`, `${region}`, `${account_id}`, `${kms_key_alias}` trong `deploy/aws/iam/lab-execution-policy.json` bằng giá trị từ config (account ID lấy từ `--account-id` hoặc STS) và in JSON ra stdout để dán vào Console. Không ghi file.
- Create `scripts/aws/teardown.py`: `--lab L0` hoặc `--all`; mặc định dry-run, chỉ liệt kê; `--yes` mới xóa. Deleter phase 1: làm rỗng rồi xóa bucket, xóa budget theo tên, gỡ policy và xóa IAM role theo tên. KMS key chỉ lên lịch xóa (7 ngày) khi có thêm cờ `--schedule-kms-deletion`. Thiết kế dạng danh sách deleter để các phase sau thêm vào.
- Create `deploy/aws/iam/lab-execution-role-trust.json` (trust cho SageMaker và Lambda) và `deploy/aws/iam/lab-execution-policy.json` (S3 Get/Put/List giới hạn ở bucket, KMS Encrypt/Decrypt/GenerateDataKey giới hạn ở key qua alias condition hoặc ARN placeholder, CloudWatch Logs cho Lambda). Dùng placeholder, không chứa account ID thật.
- Create `docs/aws-aif-c01-lab-guide.md` (tiếng Anh): mục lục L0 đến L8, ảnh kiến trúc `architecture/embryolens-aws-architecture.drawio.png`, và mục L0 đầy đủ gồm "Console runbook" (từng bước bấm Console theo thứ tự ở Tasks bên dưới, có giá trị cần nhập lấy từ config), "Verify" (`python scripts/aws/verify_account.py`), "Exam questions" (5 câu D5: shared responsibility, root account, IAM role và IAM user, SSE-S3 và SSE-KMS, Budgets và Cost Explorer, có đáp án) và "Teardown". Các lab L1 đến L8 chỉ là tiêu đề kèm "TBD".
- Create `tests/test_aws_lab.py`: test bằng `botocore.stub.Stubber`, không gọi AWS thật. Bao phủ: load config và báo lỗi khi thiếu key; `standard_tags`; verify PASS khi mọi response đúng; verify FAIL cho ít nhất bucket không mã hóa KMS, budget sai limit, và bucket còn `CHANGE-ME`; teardown dry-run không gọi API xóa nào; teardown `--yes` không lên lịch xóa KMS nếu thiếu `--schedule-kms-deletion`; `render_iam` thay hết placeholder; hai file JSON IAM parse được.
- Modify `pyproject.toml`: thêm extra `aws = ["boto3>=1.40"]` (PyYAML đã là dependency chính).

## Tasks & steps

0. Git (master đã làm 2026-11-27): đổi tên nhánh cũ thành `feat/brain-tumor-segmentation` và tạo `feat/aws-aif-c01-lab` từ `main`.
1. Worker viết code và test ở danh sách trên.
2. Người dùng làm trên Console theo runbook: bật MFA cho root; tạo IAM Identity Center user `lab-admin` và chạy `aws configure sso`; tạo KMS key (symmetric, customer managed, alias trong config, bật rotation, tag); tạo S3 bucket (Block Public Access, SSE-KMS với key trên, bật Bucket Key, tag); tạo IAM role (dán trust và policy từ `render_iam.py`, tag); tạo Budget 15 USD với cảnh báo 50/80/100% gửi về email của bạn; kiểm tra quyền truy cập Claude Haiku-class và Titan Text Embeddings V2 trong Bedrock.
3. Người dùng sửa `bucket` trong `configs/aws_lab.yaml` cho khớp tên đã tạo.
4. Master chạy `python scripts/aws/verify_account.py` (chỉ đọc) và `python scripts/aws/teardown.py --all` (dry-run) để kiểm tra lại.

## Verification

- `pytest tests/test_aws_lab.py -q` và `pytest -q` pass, không gọi mạng.
- Sau bước Console: `verify_account.py` không còn FAIL; teardown dry-run liệt kê đúng bucket, key, role, budget.

## Risks

- Quên kiểm tra quyền truy cập model sẽ khiến phase 6 và 7 lỗi `AccessDeniedException`.
- Budget chỉ cảnh báo chứ không tự chặn chi phí. Teardown sau mỗi lab là bắt buộc.
- Teardown xóa thật khi có `--yes`; KMS cần cờ riêng. Master tự review phần này (high-risk).

## Security

- Không commit credentials, email hay account ID. `.gitignore` đã chặn `credentials*.json` và `.env*`. Bucket bật Block Public Access.

## Result (2026-11-28)

- `verify_account.py` exit 0, không còn FAIL. Bucket thực tế: `blastocyst-bucket`.
- Còn WARN: KMS rotation đang tắt (tùy chọn); Bedrock trả `NOT_AUTHORIZED` cho Claude Haiku 4.5 và Titan Embed v2, xử lý ở phase 6 trước khi gọi model.
- Teardown dry-run tìm đủ bucket, budget, role và KMS key. Chưa teardown vì các phase sau dùng lại tài nguyên này.
- Sửa kèm: verifier chấp nhận notification không có `ThresholdType` (API bỏ trường này khi là PERCENTAGE); teardown in rõ hành động dry-run.
