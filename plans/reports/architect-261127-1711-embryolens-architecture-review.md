# Review kiến trúc EmbryoLens Lite (AWS AIF-C01 lab)

Ngày: 2026-11-27. Branch: `feat/aws-aif-c01-lab`. Phạm vi: plan `261127-0452-aws-aif-c01-embryolens-lab`, sơ đồ `docs/architecture/embryolens-aws-architecture.drawio`, code đã có (`scripts/aws/*`, `deploy/aws/iam/*`, package `blastocyst_segmentation`).

## Kết luận

Kiến trúc tổng thể hợp lý cho mục tiêu học AIF-C01 với ngân sách 15 USD: đúng dịch vụ, đúng trade-off chi phí (Serverless thay vì instance, S3 Vectors thay vì OpenSearch Serverless), có teardown và kỷ luật frozen test set. Không cần đổi hướng. Tuy vậy có bốn điểm cần sửa trước khi code phase 3 và 9, vì chúng làm hỏng tiêu chí nghiệm thu hoặc tạo bug khó thấy:

1. Tín hiệu `confidence` dựa trên dải xác suất 0.3–0.7 nhiều khả năng gần như luôn bằng 1, nên A2I sẽ không bao giờ được kích hoạt.
2. Tiêu chí parity "Dice ≥ 0.999 với đường evaluation hiện có" so sánh hai không gian khác nhau.
3. Lambda orchestrator chạy đồng bộ một chuỗi dài và không idempotent, trong khi S3 event tự retry.
4. Một IAM role dùng chung cho cả SageMaker và Lambda.

## 1. Phân tích kiến trúc

| Lớp | Thành phần | Đánh giá |
|---|---|---|
| ML core | Package `blastocyst_segmentation`, SegFormer-B2, 5-fold grouped CV | Tốt. Leakage-safe, có manifest hash, test set được khóa bằng code (`evaluate_blastocyst_test`). |
| Serving | `serving/predictor.py` dùng chung cho local, endpoint, Batch Transform | Đúng hướng: một đường code, ba nơi chạy. |
| Orchestration | Một Lambda: S3 → endpoint → A2I → KB Retrieve → Converse → S3 | Đủ cho lab, nhưng là điểm yếu nhất (mục 2.3). |
| GenAI | Bedrock Haiku-class, KB trên S3 Vectors, Guardrails | Hợp lý, rẻ, bám sát domain D2/D3/D4. |
| Governance | KMS, CloudTrail, Macie, Budgets, tag `project` | Tốt; IAM cần tách role (mục 2.4). |

## 2. Vấn đề và khuyến nghị

### 2.1 Confidence/`tau` (cao, phase 3 và 9)

- Model được train bằng BCE + soft-Dice. Dice loss đẩy xác suất về 0/1, nên tỉ lệ pixel trong dải 0.3–0.7 thường rất nhỏ trên mọi ảnh. Khi đó `confidence ≈ 1`, A2I không kích hoạt và tiêu chí "ít nhất 1 human loop" chỉ đạt được nhờ ép tay.
- `tau` được calibrate trên 5 checkpoint fold, nhưng endpoint chạy `final.pt` (train trên 172 ảnh, 62 epoch cố định). Phân phối ambiguity của hai loại model khác nhau, nên `tau` bị lệch có hệ thống.
- "Chọn `tau` để 10–15% ảnh bị gắn cờ" là một hạn mức review (review quota), không phải calibration. Nên gọi đúng tên trong lab guide.

Khuyến nghị: dùng `needs_review = ambiguity_flag OR qc_rule_flag`. Trong đó `qc_rule_flag` là các kiểm tra hình thái rẻ và giải thích được: class rỗng; số connected component của ICM > 1; ICM không nằm trong vùng bao bởi TE; ZP không bao ngoài TE; tỉ lệ ICM/(ICM+TE) nằm ngoài khoảng quan sát được trong OOF. Calibrate trên OOF nhưng báo cáo rõ độ lệch khi áp vào `final.pt` (chạy `final.pt` trên chính 172 ảnh train chỉ để so phân phối ambiguity, không dùng để chọn ngưỡng). Phương án ensemble 5 fold cho độ bất định tốt hơn nhưng tốn 5 lần chi phí inference, không đáng cho lab.

### 2.2 Parity và không gian đánh giá (cao, phase 3)

`evaluate_blastocyst_test` và vòng CV đều tính Dice ở không gian 384×384 đã pad (`data/blastocyst.py:103-104`). Predictor mới trả mask ở kích thước gốc sau `undo_pad_resize`. Hai con số này không so trực tiếp được.

Khuyến nghị:
- Test parity so sánh trong cùng không gian: logits 384 của predictor với logits 384 của `BlastocystDataset(training=False)` + model, trên cùng ảnh. Ngưỡng nên là sai số tuyệt đối của xác suất (ví dụ `max |Δp| < 1e-4`) cộng Dice ≥ 0.999 sau threshold.
- Predictor phải gọi lại đúng `pad_resize` và cách chuẩn hóa `/255 → (x - mean)/std` từ metadata, không viết lại. Nên tách phần preprocess đó thành một hàm dùng chung mà cả `BlastocystDataset` và predictor gọi (thay đổi nhỏ, nhưng là chỗ duy nhất loại bỏ được rủi ro train/serve skew).
- Quyết định một lần: upsample xác suất (bilinear) rồi mới threshold, hay threshold ở 384 rồi upsample nearest. Ghi vào lab guide rằng metric morphometry ở kích thước gốc không cùng không gian với Dice đã công bố trong README.

### 2.3 Orchestrator (cao, phase 9)

- S3 → Lambda là gọi bất đồng bộ, Lambda tự retry tối đa 2 lần khi lỗi. Một lần timeout ở bước Converse sẽ gọi lại endpoint, Bedrock và có thể mở human loop lần thứ hai (tốn 0.08 USD mỗi object và gây trùng review).
- Chuỗi đồng bộ endpoint (cold start với model 110 MB + import `transformers` có thể 30–60 giây) → Retrieve → Converse trong timeout 90 giây là sát giới hạn.

Khuyến nghị, theo thứ tự ưu tiên:
1. Idempotency: `HumanLoopName` sinh tất định từ id ảnh (A2I từ chối tên trùng, nên đây là khóa idempotency miễn phí); bỏ qua bước nào đã có output trong `results/<id>/`.
2. Tách hai giai đoạn: Lambda A (segment + metrics + A2I) ghi `results/<id>/metrics.json`; Lambda B được trigger bởi object đó và làm Retrieve + Converse. Mỗi Lambda ngắn, retry độc lập, lỗi Bedrock không gọi lại endpoint. Thêm SQS DLQ hoặc on-failure destination để không mất event.
3. Step Functions chỉ đáng dùng nếu muốn học thêm orchestration; với lab này nó là chi phí phụ không cần thiết.

Lưu ý: SageMaker Asynchronous Inference khớp tự nhiên với luồng S3-in/S3-out và là đáp án đề thi hay gặp, nhưng cần instance (scale về 0 được, có độ trễ khởi động). Giữ Serverless cho luồng chính và chỉ so sánh Async trên lý thuyết như phase 4 đã ghi là đúng.

### 2.4 IAM (trung bình, phase 1/9/10)

`deploy/aws/iam/lab-execution-role-trust.json` cho cả `sagemaker.amazonaws.com` và `lambda.amazonaws.com` assume cùng một role. Theo đà các phase, role này sẽ tích lũy quyền invoke endpoint, Bedrock, A2I, ghi S3, nghĩa là endpoint container cũng có quyền gọi Bedrock và mở human loop.

Khuyến nghị: bốn role riêng, mỗi role một trust principal: SageMaker execution (đọc `models/`, ghi `batch/output/`), Lambda orchestrator, A2I flow definition (đọc overlay, ghi `a2i/output/`), Bedrock KB service role (đọc `kb/`, S3 Vectors). Thêm `aws:SourceAccount`/`aws:SourceArn` vào trust policy để tránh confused deputy. Đây cũng là câu hỏi D5 điển hình. Policy S3 hiện cấp `GetObject/PutObject` trên `bucket/*`; nên thu hẹp theo prefix ngay từ lúc thêm role, đừng để tới phase 10.

### 2.5 Lớp GenAI (trung bình, phase 6–8)

- Không để LLM sinh ra số đo. Các trường số (diện tích, tỉ lệ, độ dày, đường kính) nên được ghép vào `report.json` bằng code từ `metrics.json`; LLM chỉ viết phần mô tả. Sau đó kiểm tra mọi con số xuất hiện trong văn bản đều có trong `metrics.json`. Cách này loại bỏ hẳn loại hallucination mà phase 6 định "quan sát".
- `expansion_estimate` (Gardner) từ một ảnh 2D đơn lẻ đã là một nhận định gần lâm sàng. Nên đánh dấu là "ước lượng mô tả, không phải grading" trong schema và prompt.
- Guardrails: ngoài denied topic "quyết định chuyển phôi", nên bật **contextual grounding check** với các chunk từ KB. Đây đúng là tính năng D4 về hallucination và khớp với kiến trúc RAG đang có.
- Model ID `anthropic.claude-haiku-4-5-...` ở us-east-1 có thể yêu cầu gọi qua inference profile (`us.` prefix) thay vì on-demand ID trực tiếp. Kiểm tra trên Console trước phase 6.

### 2.6 Sơ đồ kiến trúc (thấp, nhưng là tài liệu học)

Sơ đồ hiện vẽ luồng tuyến tính, gây hiểu sai ba chỗ:
- Mũi tên "low confidence" đi từ SageMaker sang A2I; thực tế Lambda gọi `StartHumanLoop`.
- KB → Claude gợi ý `RetrieveAndGenerate`; plan dùng `Retrieve` rồi Lambda gọi `Converse`.
- Thiếu EventBridge + Lambda `review_callback` và Cognito workteam.

Nên vẽ lại dạng hub-and-spoke với Lambda ở giữa, đúng như plan đã thừa nhận ở phần ghi chú dưới sơ đồ.

### 2.7 Teardown (thấp)

- `DELETERS` hiện xóa role trước các tài nguyên còn dùng role (endpoint, Lambda, KB sẽ được thêm sau). Khi mở rộng, thứ tự nên là: S3 notification/EventBridge → Lambda → endpoint/config/model → flow definition/task UI/workteam/user pool → KB/data source/vector index/vector bucket → bucket → role → budget → KMS.
- S3 bucket notification và một số tài nguyên (Cognito user pool, S3 Vectors) không xuất hiện trong Resource Groups Tagging API theo cách bucket xuất hiện; cần discovery theo tên từ `configs/aws_lab.yaml`, như cách đang làm với role và budget.
- `--lab` hiện chỉ chấp nhận `L0`; plan dùng `L2`, `L6b`… Cần thống nhất nhãn lab giữa tag, CLI và phase file.

## 3. Định hướng công nghệ

| Lựa chọn | Giữ/Đổi | Lý do |
|---|---|---|
| SageMaker Serverless, CPU | Giữ | Payload 0.5 MB, lưu lượng thấp, rẻ. Trade-off cold start là nội dung bài học. |
| HF PyTorch DLC + `config.json` đóng gói | Giữ, ghim `transformers` | Tránh tải Hub; khác phiên bản có thể đổi key state_dict. |
| Một Lambda orchestrator | Đổi thành hai Lambda + idempotency | Retry an toàn, timeout ngắn. |
| KB trên S3 Vectors | Giữ, có fallback đã ghi | OpenSearch Serverless phá ngân sách. |
| A2I custom task, private workforce | Giữ | Đúng nội dung D4; đổi tín hiệu kích hoạt (mục 2.1). |
| Một IAM role chung | Đổi thành bốn role | Least privilege, D5. |

## 4. Chiến lược thực hiện

Không cần thêm phase. Cập nhật nội dung các phase hiện có:
- Phase 1 (bổ sung): tách trust policy, thêm điều kiện `aws:SourceAccount`.
- Phase 3: thêm hàm preprocess dùng chung, sửa test parity về không gian 384, thêm QC rule vào `compute_confidence`, báo cáo độ lệch OOF so với `final.pt`.
- Phase 6: số đo do code ghi, LLM chỉ mô tả; kiểm tra số trong văn bản.
- Phase 8: thêm contextual grounding check.
- Phase 9: tách hai Lambda, `HumanLoopName` tất định, DLQ/on-failure destination.
- Sơ đồ: vẽ lại dạng hub-and-spoke.

## 5. Bước tiếp theo

1. Trước khi viết predictor: chạy 5 checkpoint fold trên tập val OOF tương ứng và vẽ histogram tỉ lệ pixel 0.3–0.7. Nếu gần như bằng 0 thì xác nhận mục 2.1 và chốt QC rule. Việc này rẻ, chạy local, không động tới test set.
2. Đo cold start thực tế bằng cách load `final.pt` + import `transformers` trong container DLC CPU local (`docker run`) trước phase 4, để chốt memory 4096 hay 6144 MB và timeout Lambda.
3. Cập nhật các phase file như mục 4 trước khi dispatch implementer.

## Câu hỏi chưa giải quyết

- Có muốn giữ một Lambda duy nhất cho đơn giản (chấp nhận rủi ro retry) hay tách hai Lambda như khuyến nghị?
- Có chấp nhận sửa nhỏ `data/blastocyst.py` để tách hàm preprocess dùng chung không, hay predictor chỉ import `pad_resize` và tự chuẩn hóa (kèm test parity bảo vệ)?
- Tỉ lệ px/µm của ảnh dataset có biết không? Nếu có, metrics nên xuất cả µm.
