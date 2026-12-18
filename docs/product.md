# Product roadmap — các phần còn thiếu và điều kiện hoàn thành

Phiên bản: **0.1 — roadmap triển khai**. Ngày: 18/12/2026.
Tài liệu này tổng hợp các phần chưa triển khai/chưa nghiệm thu của dự án AI Voice Local (`D:/JackAgent`), ưu tiên theo P0/P1/P2, phụ thuộc và tiêu chí done. Đây là tài liệu kế hoạch; contract chi tiết vẫn thuộc bộ tài liệu source-of-truth. Frontend chi tiết ở [frontend.md](frontend.md); hạ tầng distill chi tiết ở [DistillationAchirtechture.md](DistillationAchirtechture.md).

## 1. Trạng thái nền hiện tại

Đã có:

- Harness core trong `runtime/`: router, snapshot, validation, permission, scheduler, recovery, memory service, responses, event journal; test hiện tại **192 passed**.
- Model root: Nemotron-Mini-4B-Instruct + adapter `v6-nemotron4b-qlora-002`; đã test 20/20 mẫu **train**.
- ASR local: `faster-whisper-small`, CPU `int8`, adapter file audio tại `model/asr/`; pipeline demo `tools/run_voice_pipeline.py` đã chạy file audio → ASR → Harness → Nemotron → một call tool fake.
- Distill core, simulator/mock teacher, review store, split gate, exporter, QLoRA trainer; dataset cuối `data/datasets/decision_v6_nemotron_fit/` (959 train/410 dev).
- Resource source cho 12 resource mới và 4 skill draft; chưa có skill `validated`.

Lưu ý trung thực: test xanh chỉ chứng minh các đường đã test; không đồng nghĩa model đạt chất lượng production, executor thật đã nghiệm thu hoặc distillation end-to-end đã hoàn tất.

## 2. Roadmap ưu tiên

### P0 — cần làm để có bản chạy end-to-end đáng tin cậy

| ID | Hạng mục | Khoảng trống chính | Phụ thuộc | Điều kiện hoàn thành |
|---|---|---|---|---|
| P0-1 | Audio frontend + TTS + UI pygame | `runtime/audio.py` chỉ có protocol/null frontend; chưa có capture mic, push-to-talk, VAD, TTS engine, playback, UI; chưa có composition root production | Chọn backend capture + TTS engine (user chốt) | Theo `docs/frontend.md`: push-to-talk → ASR → Harness → text phản hồi, đổi màu trạng thái, TTS queue/playback hoạt động; test fake + test thủ công có user đồng ý; không dispatch partial/không báo completed giả |
| P0-2 | Eval độc lập Nemotron + sửa lỗi decision | Chỉ có 20/20 trên train; chưa có báo cáo dev/held-out JSON/schema/tool/arguments/error; đã quan sát lỗi loop `system.read_state` và arguments sai trên snapshot 16 capability | Dataset dev/held-out hiện có + tiêu chí chất lượng user chốt | Báo cáo eval trên dev riêng và held-out với metric từng phần; giảm lỗi invalid/loop; không dùng test set để tune; có báo cáo giới hạn |
| P0-3 | Tích hợp predictor vào runtime production | `tools/run_demo.py` vẫn dùng `RuleRoot`; `tools/run_voice_pipeline.py` là demo sandbox tắt bootstrap, dừng sau dispatch đầu; `configs/runtime.json` mới pin `model_version`, chưa có composition root nạp `LocalPredictor` | P0-2 đạt ngưỡng tối thiểu + skill validated | Composition root production fail-closed, nạp đúng model/asr/registry/Harness; chạy text và voice qua runtime thật; không fallback model/executor âm thầm |
| P0-4 | Bootstrap skill + sửa executor lỗi đã biết | `system.state.report` và các skill chỉ `draft`; `audio.level` bỏ qua `device_id` dùng default endpoint; `system.state` thiếu pin/RAM khả dụng | Review/test skill; user/CI nâng `validated` | `system.state.report` validated làm bootstrap gate; `audio.level` bind đúng thiết bị hoặc fail rõ; bổ sung battery/available RAM; test fake/sandbox + kế hoạch test OS thật có user cho phép |
| P0-5 | Release criteria + end-to-end benchmark | Chưa có `docs/release-criteria.md`; chưa đo p50/p95, WER/CER, RAM/VRAM, error rate, token | P0-1..P0-4 | Tài liệu release gate; benchmark trên thiết bị đích; ngưỡng chốt trước release; báo cáo pass/fail rõ ràng |

### P1 — hoàn thiện chất lượng/dữ liệu và mở khóa distill thật

| ID | Hạng mục | Khoảng trống chính | Phụ thuộc | Điều kiện hoàn thành |
|---|---|---|---|---|
| P1-1 | Xuất/deploy model và rollback | Chưa merge LoRA, chưa GGUF/Q4, chưa eval lại sau lượng tử hóa; đã xóa Qwen nên không có backup | Chốt định dạng deploy + ngưỡng chất lượng | Artifact deploy + manifest/hash; eval lại quantized; có quy trình rollback/backup được user duyệt |
| P1-2 | Skill/resource production đầy đủ | Catalog mới có 4 skill draft; `skill_created` chưa triển khai (chỉ draft thông tin); executor thật chưa nghiệm thu OS; browser/files.open verification còn unknown; web cache chưa kiểm mạng thật | Product scope skill user chốt + quyền test thật | Catalog skill mục tiêu compiled; từng skill có verifier + test sandbox ≥5 case gồm lỗi; executor thật chỉ test trong phạm vi user cho phép; skill không tự validated |
| P1-3 | Memory tự học và undo | `MemoryService` có API/test nhưng chưa có luồng tự phát hiện lời sửa của user, chưa có UI xem học/undo | Frontend/UI + contract memory | Lời sửa có target tạo proposal đúng scope, có undo; không áp dụng chéo task; test hồi quy |
| P1-4 | Distillation real rollout | Real rollout vẫn bị khóa trong code; transport đích mới là API trực tiếp, chưa có usage/token/cost accounting, role isolation và durable budget/audit/crash recovery; thiếu local read-only scope/redaction/consent | Xác minh gateway/model đã cung cấp tại §5, pricing/caps và phạm vi dữ liệu | Không tự mở khóa; rollout cần usage accounting, budget enforcement và audit/coverage; sample vẫn PENDING tới khi user duyệt |
| P1-5 | Dữ liệu coverage + ASR train | V6 là simulator-only, thiếu coverage confirmation/recovery/multi-task/ops/research/competing tool; chưa có ASR fine-tune (`model/asr/train.py` raise NotImplementedError) và bộ WER/CER | P1-4 + dữ liệu user duyệt + checkpoint Whisper trainable | Dataset split family/lineage đúng; báo cáo coverage; ASR train thử trên dữ liệu đã review, có WER/CER trước/sau; không coi synthetic là ASR thật |
| P1-6 | ASR GPU và audio thực tế | GPU ASR thiếu `cublas64_12.dll`/cuDNN tương thích; chưa có benchmark nhiễu/multi-speaker | Cài dependency có kiểm soát | GPU chạy nếu có lợi và ổn định; có benchmark CPU vs GPU; không tự đổi môi trường global trái quy trình |

### P2 — vận hành, dọn dẹp và mở rộng

| ID | Hạng mục | Khoảng trống chính | Điều kiện hoàn thành |
|---|---|---|---|
| P2-1 | CI/release gate | Chưa có workflow CI trong repo; đây là việc tồn đọng cần đưa vào từ đầu, không chờ P2 mới làm | CI chạy test + contract checks; gate rõ ràng cho merge/release |
| P2-2 | Dọn retrieval cũ | Còn `runtime/retrieval.py`, `model/embedding.py`, `tools/capability_recall.py`, `tests/test_capability_retrieval.py` không được runtime dùng | Quyết định xóa hoặc giữ baseline có chú thích; không gây hiểu nhầm runtime dùng BM25/embedding |
| P2-3 | Đồng bộ status/docs lịch sử | `status/*.md` còn đoạn nói Qwen là model chính, mâu thuẫn Nemotron hiện tại | Cập nhật/đánh dấu historical; source-of-truth thống nhất |
| P2-4 | Mở rộng tool/discovery | Snapshot đầy đủ 16 capability ~3.371 token; context 4096 mỏng; chưa có thiết kế discovery khi số tool tăng vượt budget | Contract/version mới nếu cần; vẫn không âm thầm top-k; `context_overflow` có kiểm soát |
| P2-5 | UI/wake-word/echo nâng cao | Wake-word, VAD always-listening, barge-in, echo cancellation, device picker UI nâng cao | Benchmark và test thật trước khi bật; không ảnh hưởng mặc định push-to-talk |

## 3. Chi tiết theo mảng

### 3.1. Model root Nemotron

Hiện trạng: adapter `v6-nemotron4b-qlora-002` train 50 steps; test train 20/20 JSON/schema/tool/arguments; file model tại `model/root/{config.py,model.py,train.py}`; config `configs/root-nemotron-mini-4b.json`.

Còn thiếu:

- Eval độc lập dev split và held-out; tách metric JSON valid, schema valid, echo request/task/revision, tool name đúng, arguments đúng, tỷ lệ finish/loop/invalid.
- Điều tra và sửa lỗi quan sát được trong pipeline: model gọi lặp `system.read_state`, sinh capability `/query@1.0.0` hoặc arguments `query/url` sai khi snapshot có nhiều capability; chưa tự finish ổn định.
- Không dùng 20/20 train làm bằng chứng tổng quát hóa; nếu cần cải thiện phải bổ sung dữ liệu train đúng quy trình review/split.
- Composition root production nạp `LocalPredictor` + adapter; xử lý `context_overflow` thống nhất; đo latency/VRAM thực tế.
- Export/deploy: merge LoRA, tùy chọn GGUF/Q4, manifest/hash; eval lại; quyết định rollback (hiện không còn model backup sau khi xóa Qwen).
- Chưa có release threshold/model quality gate do user chốt.

### 3.2. Harness, skill và resource

Hiện trạng: Harness core/tests đã có; resource mới có source fake/test; skill draft gồm `system.state.report`, `system.audio.set_volume`, `system.proc.run_command`, `research.user.ask`. Không skill nào `validated`.

Còn thiếu:

- Catalog skill/ resource theo phạm vi sản phẩm; skill bootstrap `system.state.report` validated trước khi bật enforcement.
- Verifier mục tiêu cho từng skill; test confirmation đầy đủ; test unknown-result toàn flow; test task `WAITING_USER`/routing/update/cancel theo contract.
- Executor thật chưa kiểm OS theo quy tắc dự án; `audio.level` chưa bind `device_id`; `system.state` thiếu pin/RAM khả dụng; `browser.launch`/`files.open` chưa xác minh kết quả thực; `app.launcher` chưa xác minh process/foreground; web cache chưa kiểm mạng thật.
- Memory tự học từ lời sửa + UI undo.
- Recovery với crash thật giữa dispatch; hiện mới test logic/fake.
- `skill_created` chỉ là draft thông tin, chưa executable và không thuộc MVP runtime; nếu mở phải cập nhật version/schema/quyền/test trước.

### 3.3. Distillation và dữ liệu

Hiện trạng: core module distill, mock teacher, simulator, review store, split gate, exporter, trainer; dataset `decision_v6_nemotron_fit`; real rollout bị khóa.

Còn thiếu:

- Mở khóa real TM rollout: xác minh API/model tại §5, auth, per-request usage/token/cost accounting, trần token/scenario và chi phí/run, durable budget/audit/crash recovery, context/session cách ly theo role, local read-only scope/redaction/consent. Workspace JSONL chỉ còn offline/lịch sử, không phải transport đích.
- Oracle tổng quát và task pack inventory đầy đủ; oracle hiện mới là fixture/callback.
- Review workflow từng sample có UI/tooling hoàn chỉnh; agent không tự ACCEPTED; audit/revision-aware reaccept cho rejection.
- Dataset coverage các nhóm còn thiếu; kiểm near-duplicate/alias held-out; cân bằng split theo family/lineage.
- ASR fine-tune/distill và WER/CER dataset; `model/asr/train.py` chưa triển khai.
- Không dùng CSV 50 câu hoặc synthetic V6 làm bằng chứng ASR/production.

### 3.4. Đánh giá, vận hành và tài liệu

- Chưa có `docs/release-criteria.md`: ngưỡng chất lượng, điều kiện release, rollback, dữ liệu benchmark.
- Chưa có benchmark end-to-end chính thức: audio → ASR → router/root → tool/call → phản hồi text/TTS; đo p50/p95, WER/CER, tỷ lệ đúng tool/arguments, số lượt hỏi, token, RAM/VRAM.
- Chưa có CI workflow; chưa có bộ đo hồi quy tự động ngoài pytest.
- Working tree có thay đổi ASR/pipeline và tài liệu chưa commit tại lần rà soát này; đây là trạng thái quan sát, không phải điều kiện sản phẩm lâu dài.
- Dọn retrieval cũ và cập nhật các status lịch sử.

## 4. Phụ thuộc giữa các phần

```text
P0-1 frontend/audio/TTS/UI ──┐
P0-2 eval + sửa model ───────┼─→ P0-3 composition root production
P0-4 skill/executor fixes ───┘        │
                                      ├─→ P0-5 benchmark + release criteria
P1-1 export/rollback ─────────────────┘
P1-2 skill catalog/executor thật ─────→ P1-3 memory UI + P2-4 discovery
P1-4 real distill (cần user config) ──→ P1-5 coverage + ASR train
P1-6 ASR GPU ─────────────────────────→ P0-1/benchmark
```

Thứ tự dưới đây là **đề xuất chưa được user chốt**, không thay các gate kỹ thuật; CI phải thiết lập sớm theo HARNESS F10. Thứ tự đề xuất: P0-4 (bootstrap/fix lỗi skill nhỏ) → P0-2 (eval model) → P0-1 (frontend/audio/TTS/UI) → P0-3 (composition root) → P0-5 (benchmark/release criteria) → P1-4/P1-2/P1-1/P1-5/P1-3/P1-6 → P2.

## 5. Quyết định cần user chốt

1. Backend capture audio và TTS engine local (license, tiếng Việt, offline, GPU/CPU).
2. Ngưỡng chất lượng model root cho dev/held-out và release criteria; định dạng deploy (merge LoRA/GGUF/Q4) + chấp nhận/không chấp nhận rollback.
3. Phạm vi đưa skill nào lên `validated` và ai/CI duyệt; quyền test executor OS thật trong phạm vi nào.
4. Teacher API trực tiếp đã được user chọn: base URL đọc từ `TEACHER_BASE_URL` (không lưu trong Git), model ID nguyên văn `ds/deepseek-flash(high)`. Còn phải xác minh provider/giao thức/auth/usage/pricing và ý nghĩa `(high)`; cấu hình key qua `TEACHER_API_KEY`, không lưu secret. Chưa có quyền gọi thật hoặc ngân sách được duyệt. Local gateway không đồng nghĩa dữ liệu không ra ngoài; isolation theo role và consent vẫn bắt buộc.
5. Phạm vi dữ liệu local read-only được đọc trong training (thư mục/loại file), consent gửi dữ liệu ra ngoài, cách redaction.
6. Thời điểm và nguồn cho ASR fine-tune/WER/CER; có cài dependency GPU ASR không.
7. Có triển khai wake-word/always-listening/barge-in trong giai đoạn này không, hay chỉ push-to-talk MVP.

## 6. Implementation bước đầu (không phải release)

- Đã thêm frontend pygame/capture/TTS Microsoft An và composition sandbox tại `tools/run_frontend.py`, `tools/voice_session.py`; hướng dẫn và giới hạn tại frontend.md §8.
- Đã thêm `distill/api_teacher.py`: cấu hình qua `TEACHER_BASE_URL`, `TEACHER_API_KEY`, `TEACHER_MODEL`; không lưu giá trị URL/key vào Git. Request stateless theo role, không retry/redirect, response JSON cần usage hợp lệ và review vẫn PENDING. Đây là transport primitive, **chưa nối durable reservation/coordinator**, không mở khóa real rollout; không dùng `approved=True` để thay consent/ngân sách.
- Kiểm tra: 196 pytest pass; compile các module mới; Microsoft An tổng hợp WAV thành công (không phát tiếng). Chưa chạy microphone/UI/model end-to-end hoặc API thật. Không coi roadmap toàn bộ đã hoàn tất.

## 7. Checklist nghiệm thu tổng

- [ ] Push-to-talk pygame → ASR → Harness → Nemotron → text phản hồi hoạt động end-to-end, đổi màu trạng thái.
- [ ] Không còn `RuleRoot`/demo tắt bootstrap trong đường production.
- [ ] Eval model root trên dev/held-out có báo cáo và đạt ngưỡng user chốt; không loop/invalid tool nghiêm trọng.
- [ ] `system.state.report` validated làm bootstrap gate; các lỗi `audio.level`/`system.state` đã sửa.
- [ ] `docs/release-criteria.md` + benchmark end-to-end chạy được.
- [ ] Export/deploy model có manifest/hash, eval quantized, rollback.
- [ ] Real distill rollout mở khóa khi đủ usage accounting/workspace isolation; sample vẫn qua user review.
- [ ] Bổ sung coverage dữ liệu/ASR train; CI xanh; dọn retrieval cũ và status lệch.
