---
phase: 3
title: "Inference package"
status: pending
priority: P1
effort: "4h"
dependencies: [2]
---

# Phase 3 (Lab L2a): Inference package

## Goal

Viết phần code inference cho một ảnh đơn, có test, dùng chung cho chạy local, SageMaker endpoint và Batch Transform. Output gồm mask, overlay, chỉ số hình thái và điểm tin cậy. Đóng gói thành `model.tar.gz` chạy được mà không cần internet.

## Key insights (từ repo)

- `final.pt` chứa `model_state` và `metadata` (`model`, `classes`, `normalization_mean`, `normalization_std`, `manifest_hash`). Kích thước khoảng 110 MB, toàn bộ là trọng số fp32.
- Preprocess hiện có: đọc ảnh bằng PIL và `convert("RGB")`, rồi `pad_resize(image, 384)` (`data/transforms.py`), sau đó chuẩn hóa theo mean/std trong metadata. Hậu xử lý là `sigmoid >= 0.5` trên 3 kênh độc lập (multi-label).
- `build_model("segformer_b2", pretrained=False)` gọi `SegformerConfig.from_pretrained("nvidia/mit-b2", local_files_only=True)`, nên sẽ lỗi trong container không có cache. Vì vậy cần đóng gói `config.json` vào `model.tar.gz` và dựng model từ thư mục đó.
- `models/factory.py` đang có thay đổi chưa commit của bạn. **Không sửa file này.** Predictor sẽ tái sử dụng `SegFormerWrapper`.
- Mask phải được trả về kích thước ảnh gốc (450×351) bằng cách đảo ngược `pad_resize`.

## Requirements

- Hàm `predict(image_bytes) -> PredictionResult` gồm: 3 mask nhị phân ở kích thước gốc, overlay PNG, `metrics` và `confidence`.
- **Metrics (theo pixel, có thể đổi sang µm nếu biết tỉ lệ px/µm)**: diện tích từng class; tỉ lệ ICM/(ICM+TE); độ dày trung bình của ZP và TE (ước lượng bằng diện tích chia chiều dài contour trung tuyến, cách đơn giản và có test); đường kính tương đương của blastocyst.
- **Confidence**: với mỗi class, tính tỉ lệ pixel "mơ hồ" (`0.3 < p < 0.7`) trên số pixel foreground dự đoán. `confidence = 1 - max_class_ambiguity`. Gắn cờ `needs_review` khi `confidence < tau` hoặc có class bị rỗng.
- Hiệu năng: inference trên CPU dưới 3 giây mỗi ảnh ở 384px.

## Files to create / modify

- Create: `src/blastocyst_segmentation/serving/__init__.py`
- Create: `src/blastocyst_segmentation/serving/predictor.py`. Gồm `load_predictor(model_dir)`, `preprocess`, `predict`, `undo_pad_resize`, `compute_metrics`, `compute_confidence`, `render_overlay`.
- Create: `src/blastocyst_segmentation/serving/sagemaker_handler.py`. Gồm `model_fn`, `input_fn` (`image/*` hoặc `application/x-image`), `predict_fn`, `output_fn` (JSON chứa mask PNG base64 và overlay base64).
- Create: `scripts/aws/package_model.py`. Gom `final.pt`, `config/` (`SegformerConfig.save_pretrained`), `code/inference.py` (gọi lại handler), `code/requirements.txt` và bản copy package `blastocyst_segmentation` thành `model.tar.gz`, rồi upload lên `s3://<bucket>/models/`.
- Create: `scripts/aws/calibrate_confidence.py`. Chạy 5 checkpoint fold `segformer_b2/fold_k/best.pt` trên đúng tập val của từng fold (lấy từ manifest) để tính điểm tin cậy OOF. Fit `tau` sao cho khoảng 10–15% ảnh có Dice thấp nhất bị gắn cờ. Ghi kết quả vào `configs/aws_lab.yaml` và lưu biểu đồ confidence theo Dice vào `artifacts/aws_lab/`.
- Create: `tests/test_serving_predictor.py`

## Tests (CPU, deterministic)

- `undo_pad_resize` là phép đảo ngược của `pad_resize` với mask hình chữ nhật biết trước.
- `compute_metrics` trên mask tổng hợp (hình tròn và vành khuyên có bán kính biết trước) cho diện tích và độ dày nằm trong sai số cho phép.
- `compute_confidence`: xác suất 0/1 cho confidence bằng 1. Xác suất toàn 0.5 cho `needs_review` bằng True. Class rỗng cũng cho `needs_review` bằng True.
- Handler round-trip với một model nhỏ giả lập (stub `torch.nn.Module` trả logits cố định): `input_fn` → `predict_fn` → `output_fn` ra JSON đúng schema.
- Test parity *(đánh dấu `@pytest.mark.slow`, bỏ qua nếu không có checkpoint)*: predictor và đường evaluation hiện có cho Dice ≥ 0.999 trên 3 ảnh.

## Tasks & steps

1. Viết các test trước cho metrics, confidence và undo resize.
2. Cài đặt `predictor.py` với các hàm nhỏ, mỗi hàm một việc, có type hint.
3. Cài đặt handler và `package_model.py`. Kiểm tra local bằng cách giải nén tar vào thư mục tạm, gọi `model_fn` và `predict_fn` với `HF_HUB_OFFLINE=1`.
4. Chạy `calibrate_confidence.py` và ghi `tau` vào config.
5. Lab guide: viết ý tưởng về inference pipeline, vì sao Dice/IoU phù hợp hơn accuracy khi class mất cân bằng, và khái niệm calibration/confidence.

## Verification

- `pytest tests/test_serving_predictor.py -q` pass. `pytest` toàn bộ pass.
- `HF_HUB_OFFLINE=1 python -c "..."` load được model từ tar đã giải nén.
- `model.tar.gz` có trên S3, dung lượng dưới 200 MB.

## Risks

- Phiên bản `transformers` trong DLC khác bản local có thể làm khác tên key trong state_dict. Cần ghim phiên bản trong `code/requirements.txt` cho khớp local, hoặc chọn DLC có cùng phiên bản.
- Ước lượng độ dày theo pixel chỉ mang tính tương đối. Báo cáo phải ghi rõ đơn vị.
