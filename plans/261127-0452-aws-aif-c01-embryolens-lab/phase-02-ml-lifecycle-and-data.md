---
phase: 2
title: "ML lifecycle and data"
status: completed
priority: P2
effort: "1h"
dependencies: [1]
---

# Phase 2 (Lab L1): ML lifecycle and data

## Goal

Ánh xạ project hiện có vào vòng đời ML trên AWS, rồi đưa dataset dùng cho lab lên S3.

## Key insights

- Domain D1: các bước trong vòng đời ML (thu thập dữ liệu, gán nhãn, EDA, feature, train, đánh giá, deploy, monitor) và service AWS tương ứng (Ground Truth, Data Wrangler, Studio, Training Jobs, Endpoints, Model Monitor).
- Project đã train xong ở local, nên lab này chỉ ánh xạ lại các bước, không train lại trên AWS.
- Chỉ upload ảnh. Mask đã nằm trong repo local và không cần cho inference. 15 ảnh dev đủ cho demo, còn Batch Transform dùng 20 ảnh.
- Tập 63 ảnh held-out đã được đánh giá xong (`heldout_val_evaluation_three_models/summary.csv`). Lab chỉ dùng ảnh dev để không phải lấy tập test ra dùng thêm lần nữa.

## Files to create / modify

- Create: `scripts/aws/upload_dataset.py`. Chọn ngẫu nhiên N ảnh có seed cố định từ `data/blastocyst/semantic/images/train`, bỏ qua các specimen bị loại vì rò rỉ (dùng `manifests/`). Upload vào `batch/input/` và `samples/`, tên file được chuẩn hóa (bỏ khoảng trắng).
- Modify: `docs/aws-aif-c01-lab-guide.md`. Thêm bảng "Vòng đời ML ↔ project ↔ AWS service" và 5 câu ôn thi D1 (supervised và unsupervised, semantic và instance segmentation, vì sao chia train/val/test, overfitting, Ground Truth).

## Implementation contract (bổ sung 2026-11-30)

- Ảnh được phép là đúng các `image_id` trong `manifests/blastocyst_folds.csv` (172 ảnh), file ở `data/blastocyst/semantic/images/train/<image_id>.BMP`. Thư mục `val/` không bao giờ được đọc.
- `select_images(manifest, image_dir, n_batch, n_samples, seed=42) -> (batch, samples)`: chọn ngẫu nhiên có seed, hai tập không trùng nhau, báo lỗi rõ nếu không đủ ảnh hoặc thiếu file.
- `s3_key_name(image_id)`: thay khoảng trắng và ký tự ngoài `[A-Za-z0-9._-]` bằng `_`, giữ đuôi `.bmp` chữ thường. Hai ảnh khác nhau không được trùng key (báo lỗi nếu trùng).
- Upload bằng `put_object` vào `prefixes.batch` + `input/` và `samples/` (prefix lấy từ `configs/aws_lab.yaml`, thêm `samples/` vào `prefixes` nếu chưa có), `ContentType: image/bmp`, `ExpectedBucketOwner` lấy từ STS. Không tự đặt SSE; bucket đã có default SSE-KMS.
- CLI: `--n-batch 20 --n-samples 5 --seed 42 --config`, mặc định in danh sách (dry-run), chỉ upload khi có `--yes`. In ra `image_id -> key` để kiểm tra.
- Test trong `tests/test_upload_dataset.py`, chỉ dùng `tmp_path` và `botocore.stub.Stubber`: chọn ảnh tất định và không trùng, không bao giờ chọn ảnh ngoài manifest, chuẩn hóa tên có khoảng trắng, dry-run không gọi `put_object`, `--yes` gọi đúng key và tham số.
- Worker sở hữu: `scripts/aws/upload_dataset.py`, `tests/test_upload_dataset.py`, `docs/aws-aif-c01-lab-guide.md` (chỉ mục L1), `configs/aws_lab.yaml` (chỉ thêm prefix `samples/`). Lệnh test: `pytest tests/test_upload_dataset.py -q` rồi `pytest -q`.
- Master tự chạy upload thật sau khi review.

## Tasks & steps

1. Đọc `README.md` và điền bảng ánh xạ, ví dụ: EDA là `notebooks/01_blastocyst_eda.ipynb` và tương ứng với Data Wrangler hoặc Studio notebook.
2. Viết và chạy `upload_dataset.py --n-batch 20 --n-samples 5`.
3. *(Không bắt buộc, có phí)* Mở SageMaker Studio để xem giao diện, sau đó xóa space/app. Không giữ app đang chạy.

## Verification

- `aws s3 ls s3://<bucket>/batch/input/ | wc -l` trả về 20.
- Không có tên file nào thuộc partition `val` trong danh sách upload. Script in ra danh sách để kiểm tra.

## Risks

- Tên file có khoảng trắng (`Blast_PCRM_1202041 D5.BMP`) có thể làm hỏng S3 event key. Phải chuẩn hóa tên.

## Result (2026-11-30)

- Codex implement, master review (OpenCode chưa dùng được). `pytest -q`: 33 passed.
- Dry-run trên dữ liệu thật: 25 ảnh khác nhau, đều thuộc manifest, không ảnh nào thuộc `val`. Upload thật: 20 object ở `batch/input/`, 5 ở `samples/`, `image/bmp`, SSE-KMS với Bucket Key.
