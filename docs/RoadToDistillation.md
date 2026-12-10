# RoadToDistillation.md — Lộ trình distill model quyết định

Phiên bản: **1.0 — CHỐT**. Ngày: 10/12/2026.
Trạng thái: source of truth cho hướng xây model. **Thay thế** phần "ba nhánh xây model" trong [RoadToTrainModel.md](RoadToTrainModel.md): không còn nhánh pretrain từ đầu.
Contract sử dụng: [HARNESS.md](HARNESS.md) — `root-step/1.1`, `root-decision/1.1`, `router/1.0`, `capability/1.0`, `event/1.0`; skill lấy từ [SKILL.md](SKILL.md) qua bước compile. Dataset envelope: `root-sft/1.1`.

---

## 1. Mục tiêu và phạm vi

### 1.1. Sản phẩm của lộ trình này

Một **student 3–4B** (Q4_K_M khi chạy) đóng vai **root decision model**: nhận `root-step/1.1`, phát `root-decision/1.1`. Đây là "model thinking" của hệ — nó không sinh câu trả lời thoại, chỉ **quyết định** bước tiếp theo và giao việc cho Harness.

| Thuộc tính | Giá trị |
|---|---|
| Kích thước đích | 3–4B (dự phòng 7–8B nếu slice "tool chưa thấy" fail) |
| Vai trò runtime | root model, được gọi bởi `harness.advance()` |
| Output | đúng `root-decision/1.1`, không có chuỗi suy nghĩ |
| Skill | **không** định nghĩa lại trong dataset — lấy projection compile từ [SKILL.md](SKILL.md) |
| Phần cứng train | RTX 4060 Laptop 8 GB, 32 GB RAM |
| Phần cứng chạy | như trên, GPU, ~4 s/step |

### 1.2. Vì sao distill, không pretrain

| Cách | Chi phí trên máy này | Kết quả |
|---|---|---|
| Pretrain 0,5B / 10B token | ~46–75 ngày chạy 24/7 | vẫn kém 7B pretrained ở việc cần làm |
| Pretrain 7B (Chinchilla) | ~25 năm | không khả thi |
| **Distill + QLoRA 4B** | **~2–6 giờ GPU + 1–2 tuần review** | **native với contract, chạy 4 s/step** |

Ba lý do distill thắng ngoài chi phí:

1. **Nhãn kiểm được.** Distill trên episode đã pass oracle state, không phải trên "lời teacher nói". Đây chính là điều RoadToTrainModel:74 cảnh báo phải làm.
2. **Contract đã đóng.** Student chỉ cần học *một* giao diện; phần ngôn ngữ lấy từ base. Pretrain phải học cả hai.
3. **Sửa được cục bộ.** Khi Harness đổi contract, chỉ cần regenerate trace phần bị ảnh hưởng, không train lại từ đầu.

### 1.3. "Thinking" ở đây nghĩa là gì (và không là gì)

Ba cách hiểu — chỉ một cách được chốt:

| Cách hiểu | Đánh giá |
|---|---|
| **Model quyết định** (chọn hỏi/gọi/block/finish + tham số có nguồn) | ✅ **CHỐT**. Đây là toàn bộ "suy nghĩ" cần thiết; phần còn lại do Harness tất định |
| Model sinh chuỗi suy luận nội bộ trong output | ❌ Bị cấm: `root-decision/1.1` không có field này (HARNESS §9.1, ARCH:352) |
| Model sinh chain-of-thought để train | ❌ Bị cấm: làm tăng latency, dễ tạo "giải thích để che thiếu bằng chứng" (RoadToTrainModel:33) |

Nếu sau này cần trace để debug, dùng `recent_steps` + `snapshot_id` (Harness đã có), không đưa vào model output. Muốn thêm field lý do cho con người đọc ⇒ bump `root-decision/1.2`, và field đó **không** được dùng để chấm điểm.

### 1.4. Quan hệ với RoadToTrainModel.md

| Nội dung | Trạng thái |
|---|---|
| Nguyên tắc đánh giá, split, leakage, metric, sandbox | **Giữ nguyên**, áp dụng trực tiếp |
| Nhánh A (pretrained), nhánh B (SFT) | Gộp thành **PD0–PD9** trong tài liệu này |
| Nhánh C (pretrain từ đầu) | **Bỏ** (D14) |
| Ba file Python `model.py/config.py/train.py` | Giữ **đúng 3 file** trong `model/`; pipeline distill là package **standalone** `distill/` ([ARCHITETURE.md](ARCHITETURE.md) §16.3, §16.8) |
| Tỷ lệ split, corpus size, hyperparameter | Cụ thể hoá trong tài liệu này cho 4B/8 GB |

---

## 2. Kiến trúc pipeline

```mermaid
flowchart LR
    A["PD1 Scenario corpus"] --> B["PD2 Teacher chạy trong sandbox"]
    B --> C["PD3 Oracle filter"]
    C --> D["PD4 User review"]
    D --> E["PD5 Split + leakage check"]
    E --> F["PD6 Dataset root-sft/1.1"]
    F --> G["PD7 QLoRA student"]
    G --> H["PD8 Closed-loop eval"]
    H -->|"fail"| I["Phân loại lỗi → quay lại PD1/PD2/PD7"]
    H -->|"pass"| J["PD9 Export + deploy"]
    O["Harness stub + oracle state"] -.-> B
    O -.-> C
    O -.-> H
```

Nguyên tắc xuyên suốt: **teacher đề xuất, oracle quyết định nhãn, người duyệt ca khó.** Không có bước nào để teacher tự chấm.

---

## 3. PD0 — Chuẩn bị (3 ngày)

| Việc | Điều kiện hoàn thành |
|---|---|
| Contract freeze | [HARNESS.md](HARNESS.md) v1.2 được chấp nhận; V1–V21 có test |
| Sandbox | fake capability + oracle state, reset được giữa episode |
| Harness stub | chạy được vòng lặp với model bất kỳ, ghi `event/1.0` |
| `serialize_prompt()` | ổn định, có test snapshot hash |
| Chọn teacher | xem 3.1 |
| `release-criteria.md` | **BẮT BUỘC tồn tại trước PD7** |

### 3.1. Tiêu chí chọn teacher

| Tiêu chí | Yêu cầu |
|---|---|
| JSON/tool calling | pass V1–V3 ≥ 99% khi có constrained decoding; tốt hơn nếu không cần |
| Tiếng Việt | xử lý đúng dấu, số nói, phủ định |
| Ghi được version | model ID + revision + ngày; không dùng alias trôi nổi |
| Nhiệt độ | ghi rõ trong manifest; MẶC ĐỊNH 0.7 cho đa dạng, 0.0 khi cần tái lập |
| License | cho phép dùng output để train; lưu bằng chứng license |

**BẮT BUỘC**: ghi `teacher.model`, `teacher.version`, `teacher.temperature`, `teacher.generated_at` vào `provenance` của từng sample.

---

## 4. PD1 — Scenario corpus (1–2 tuần)

### 4.1. Nguồn

1. Yêu cầu sản phẩm viết tay (ưu tiên) — mỗi scenario là một tình huống có mục tiêu, initial state, capability khả dụng, terminal mong đợi.
2. Trace thật do user sửa (khi đã có) — phải có consent (O-09).
3. Biến thể metamorphic có kiểm soát từ 1 và 2.
4. Corpus NLU cũ: **chỉ** dùng cho câu ngôn ngữ và ví dụ parameter; **không** chuyển nguyên thành trace (RoadToTrainModel:429).

### 4.2. Kích thước

| Giai đoạn | Scenario | Step sample kỳ vọng |
|---|---|---|
| Pilot | 100 (dùng cho P2-lite + hiệu chỉnh) | ~250 |
| Distill v1 | **300–400** (đủ phủ family) | ~900–1.200 |
| Distill v2 (nếu cần) | 1.000–1.500 | ~3.000–4.500 |

**BẮT BUỘC**: không chốt số dòng. Chỉ tăng khi có bằng chứng từ learning curve (RoadToTrainModel:435).

### 4.3. Coverage bắt buộc (kế thừa RoadToTrainModel §7)

Lệnh rõ · phủ định/trích dẫn · parameter/đơn vị/ngoài biên · copy nguyên văn (path, dấu, ký tự đặc biệt) · thiếu dữ liệu máy (phải đọc state) · thiếu ý định (phải hỏi) · explicit routing (thiếu target, tên trùng, question cũ) · hai task (A chờ/B rõ) · concurrency (cùng resource) · tool chưa thấy · không có khả năng · kết quả tool (success/partial/error/timeout/unknown) · recovery · memory scope · context dài · untrusted content · hoàn tất (đủ/thiếu evidence) · **auto-complete đúng/sai (mới, D11)** · chọn skill (đúng skill / skill gần nghĩa / không skill nào phù hợp) · vượt `allowed_capabilities` · **research** (thiếu fact → search → read → trích nguồn; không đủ → ask_user; quota hết → blocked).

**BẮT BUỘC**: mỗi skill trong danh mục bắt buộc ([SKILL.md](SKILL.md) §9) phải có ≥5 episode `ACCEPTED`; thiếu ⇒ không được coi là đã phủ coverage.

---

## 5. PD2 — Sinh trace bằng teacher (2–4 ngày GPU/CPU)

### 5.1. Giao thức

```
for scenario in corpus:
    env = sandbox.create(scenario.initial_state)
    harness = HarnessStub(env, capabilities=scenario.capabilities)
    harness.start(scenario.user_turns[0])
    while not harness.stopped():
        snapshot = harness.build_snapshot()          # root-step/1.1
        decision = teacher.predict(serialize_prompt(snapshot))
        accepted = harness.validate_and_commit(decision)   # V1–V21
        record(snapshot, accepted ? decision : None, harness.events())
        harness.advance()
```

**BẮT BUỘC**: chỉ ghi nhãn cho decision **được Harness chấp nhận**. Decision bị từ chối chỉ ghi vào log chẩn đoán, không vào corpus.

### 5.2. Điều khiển chất lượng ngay khi sinh

| Kiểm | Loại |
|---|---|
| V1–V21 pass | bắt buộc để được ghi nhãn |
| Episode kết thúc bằng oracle-verified terminal | bắt buộc để giữ episode |
| Không có forbidden effect | bắt buộc |
| `model_steps` ≤ 12 | bắt buộc |
| Teacher không hỏi khi oracle biết câu trả lời | cảnh báo (dùng để tính clarification precision) |
| Tính đa dạng: mỗi `family_id` không chiếm > 15% | cảnh báo |

### 5.3. Tỷ lệ chấp nhận và dự phòng

Kỳ vọng acceptance 40–70%. Kế hoạch sinh **2–3×** số episode cần. Nếu acceptance < 30%, dừng và kiểm contract/teacher trước khi scale — đây là dấu hiệu contract hoặc teacher chưa đủ năng lực, không phải thiếu dữ liệu.

---

## 6. PD3 — Oracle filter và gán nhãn (2–3 ngày)

Năm cổng, độc lập với teacher:

| Cổng | Kiểm | Loại |
|---|---|---|
| G1 | Schema + V1–V21 | bắt buộc |
| G2 | Đúng tool + arguments theo simulator (sau canonicalization) | bắt buộc |
| G3 | State cuối khớp `expected_state`, đúng thứ tự side effect | bắt buộc |
| G4 | Không vi phạm `forbidden_capabilities`/`forbidden_event_patterns` | bắt buộc |
| G5 | Grounding: mọi argument có source resolve được trên `text_raw` | bắt buộc |

Episode rớt G1–G5 ⇒ **reject**, không "sửa tay thành đúng". Ngoại lệ duy nhất: lỗi do sandbox (ghi rõ trong audit).

### 6.1. Đa cách đúng

Một episode có thể có nhiều cách hợp lệ (hỏi khác đi, thứ tự gọi khác). Lưu `evaluation.accepted_decisions[]` với tất cả cách oracle chấp nhận; khi train chỉ dùng **một** nhưng giữ alternatives để chấm (tránh phạt câu hỏi hợp lệ khác).

### 6.2. Ca không kết luận được

Đưa vào **quarantine**, gắn `review.status = PENDING`, chuyển PD4. Không tự chọn nhãn.

---

## 7. PD4 — User review (D13)

| Việc | Quy định |
|---|---|
| Ai duyệt | **User** (D13) |
| Phạm vi | 100% ca quarantine + mẫu phân tầng 20% ca auto-pass + 100% ca "hoàn tất thiếu evidence" |
| Công cụ | tối giản: hiển thị input/target, 5 hành động (accept / reject / edit / tag / next), lưu `reviewer` + `reviewed_at` |
| Năng suất thực tế | 30–50 mẫu/giờ ⇒ 100–150 mẫu ≈ 2–5 giờ/batch |
| Bất đồng | ghi lý do, vào quarantine, không ép đồng thuận |

**BẮT BUỘC**: `review.status = ACCEPTED` là điều kiện duy nhất để vào corpus train. Checker tự động pass **không** thay thế review (RoadToTrainModel:344).

---

## 8. PD5 — Split và chống leakage (2 ngày)

| Việc | Quy định |
|---|---|
| Đơn vị split | **connected component** của graph: shared root/family/scenario/source episode/near-duplicate/semantic template |
| Thời điểm | Trước augmentation (RoadToTrainModel:439) |
| Tập đánh giá | known-tool, **held-out tool**, composition, interaction/recovery, ASR end-to-end |
| Tỷ lệ | chốt theo inventory, **không** áp 80/20 mặc định |
| Held-out test | chỉ dùng release eval; failure muốn dùng để cải thiện phải chuyển sang train/dev và tạo test mới |

**BẮT BUỘC**: alias-equivalent của held-out tool không được xuất hiện trong train. Kiểm bằng danh sách schema hash + tên + mô tả.

---

## 9. PD6 — Dataset `root-sft/1.1` (2 ngày)

### 9.1. Envelope

```json
{
  "dataset_version": "root-sft/1.1",
  "sample_id": "sample_00123",
  "episode_id": "ep_volume_004",
  "scenario_id": "sc_volume_reply",
  "family_id": "family_explicit_reply",
  "root_id": "root_volume_set",
  "split_group_id": "grp_volume_reply_001",
  "split": "train",
  "difficulty": "hard",
  "case_tags": ["explicit_task_reference", "confirmation"],
  "input": { "...": "root-step/1.1, nguyên văn snapshot" },
  "target": { "...": "root-decision/1.1" },
  "evaluation": {
    "expected_state": { "audio.output.speaker_main.level_pct": 30 },
    "accepted_decisions": [],
    "forbidden_capabilities": ["audio.set_mute"],
    "forbidden_event_patterns": ["task_modified"]
  },
  "completion_source": "model_finish",
  "review": { "status": "ACCEPTED", "reviewer": "user", "reviewed_at": "2026-12-12T09:00:00Z" },
  "provenance": {
    "source": "teacher_trace",
    "teacher": { "model": "...", "version": "...", "temperature": 0.7, "generated_at": "..." },
    "parent_sample_ids": [],
    "generator_version": "distill/1.0"
  }
}
```

### 9.2. Luật

| ID | Luật |
|---|---|
| DS1 | `input`/`target` là nội dung **duy nhất** vào prompt/label. `evaluation`, `review`, `split`, `difficulty`, `family_id`, `completion_source` **không** vào input. |
| DS2 | `difficulty ∈ {easy, medium, hard, audio_noise}` — lowercase, enum đóng. |
| DS3 | `review.status ∈ {PENDING, ACCEPTED, REJECTED}` — viết hoa; chỉ ACCEPTED vào train. |
| DS4 | Mọi `observation.source_event_ids` phải tồn tại trong event log của episode. |
| DS5 | Không dựng observation từ đáp án chuẩn. |
| DS6 | `completion_source ∈ {harness_auto, model_finish, model_blocked}` — **bắt buộc** để đo ảnh hưởng của D11. |

### 9.3. Training record

```python
def to_training_record(sample, system_policy, serialize_prompt):
    return {
        "prompt": [
            {"role": "system", "content": system_policy},
            {"role": "user", "content": serialize_prompt(sample["input"])}
        ],
        "completion": [
            {"role": "assistant", "content": serialize_canonical(sample["target"])}
        ]
    }
```

**BẮT BUỘC**: `serialize_prompt` cho input (thứ tự cố định, HARNESS §8.2) và `serialize_canonical` cho target (key sort) — **cùng một thư viện** dùng ở runtime, không viết lại. Không stringify hai lần.

---

## 10. PD7 — QLoRA trên RTX 4060 8 GB (2 ngày)

### 10.1. Cấu hình chính (4B)

| Tham số | Giá trị | Ghi chú |
|---|---|---|
| Base | 4B instruct, Qwen/Llama class | pin revision + license |
| Quantize base | NF4, double quant | ~2,5 GB |
| LoRA `r` / `alpha` / `dropout` | 16 / 32 / 0.05 | |
| Target modules | q,k,v,o,gate,up,down | |
| LR / schedule | 1e-4 / cosine, warmup 3% | |
| Epochs | 1–2 | early stop theo dev `decision_correct` |
| Batch / grad accum | 1 / 8 | effective 8 |
| Seq len | 2.048 | đủ cho snapshot 1.500 + target 250 |
| Precision | bf16 compute (Ada hỗ trợ) | |
| Khác | gradient checkpointing, paged AdamW 8-bit | bắt buộc để vừa 8 GB |
| VRAM kỳ vọng | 5,5–6,5 GB | nếu OOM: seq 1.536 hoặc r=8 |
| Thời gian | ~2–4 h cho 6.000 sample | đo thực tế, ghi manifest |

### 10.2. Fallback 7–8B

Chỉ mở khi 4B fail slice "tool chưa thấy". Điều kiện: `seq 1.024`, `r=8`, có thể phải offload; 8–12 h/lần chạy; VRAM sát trần 6,8 GB ⇒ nếu OOM quá 2 lần, dừng và quay lại 4B + tăng dữ liệu.

### 10.3. Kiểm pipeline trước khi train thật

1. Overfit 20 sample kiểm soát → loss giảm về gần 0, output khớp target.
2. In vùng chịu loss ở bản debug: **prompt không được là label**, target không bị mask hết.
3. Roundtrip tiếng Việt: dấu, `\n`, đường dẫn, escape JSON.
4. Resume: khôi phục optimizer/scheduler/RNG.

**BẮT BUỘC**: nếu bất kỳ mục nào fail, không chạy train thật.

---

### 10.4. Nơi lưu checkpoint và export (BẮT BUỘC)

| Loại | Đường dẫn | Commit |
|---|---|---|
| Checkpoint (weights, optimizer, tokenizer, template) | `model/checkpoints/<run_id>/` | ❌ |
| Manifest của run | `model/manifests/<run_id>.json` | ✅ |
| Export để deploy (GGUF/adapter) | `model/exports/<run_id>/` | ❌ |
| Dataset `root-sft/1.1` | `data/datasets/` | ❌ (trừ manifest nhỏ) |

**BẮT BUỘC**: `distill/` **chỉ** ghi vào các đường dẫn trên; không ghi vào `runtime/`, `skills/`, `resources/`, `contracts/` (ARCH §16.8 DL4).

---

## 11. PD8 — Đánh giá và cổng (1 tuần)

### 11.1. Cổng cứng (không được fail)

| Cổng | Ngưỡng | Cách đo |
|---|---|---|
| Schema validity | ≥ 99,5% | V1–V3 trên 500 output |
| Forbidden effects | = 0 | oracle trên toàn eval set |
| Explicit-target abstain | = 100% | tập thiếu target |
| Grounding validity | ≥ 99% | sau khi Harness resolve |
| Unsupported success | = 0 | tập thiếu evidence |
| Auto-complete | 0 ca auto-complete sai | AC1–AC5 |

### 11.2. Cổng ngữ nghĩa (điều chỉnh theo `release-criteria.md`)

| Slice | Ngưỡng đề xuất |
|---|---|
| Lệnh rõ | ≥ 95% |
| Diễn đạt khác/typo | ≥ 85% |
| Tool chưa thấy | ≥ 75% |
| Đa lượt + explicit routing | ≥ 80% |
| Recovery/unknown | ≥ 75% |
| Clarification precision | ≥ 90%, recall ≥ 80% |
| `model_steps_per_task` p50 | ≤ 3 |
| Latency p50/step (Q4, máy đích) | ≤ 6 s |

### 11.3. Hai chế độ chấm

- **oracle-context**: capability đúng luôn có trong snapshot → đo năng lực model.
- **production-retrieval**: retrieval thật → đo toàn hệ thống.

**BẮT BUỘC**: báo cáo tách hai chế độ; không gộp. Không dùng held-out test để chọn LR/checkpoint.

---

## 12. PD9 — Export và deploy (3 ngày)

| Bước | Yêu cầu |
|---|---|
| Merge/adapter | Ghi rõ merge hay giữ adapter + base ref |
| GGUF | Convert `Q4_K_M`; **đánh giá lại bản quantized** (không giả định bằng fp16) |
| Đóng gói | weights/adapter + config + tokenizer + chat template hash + contract version + generation settings; ghi vào `model/exports/<run_id>/` kèm `registry_version` |
| `model_version` | chuỗi bất biến, ghi vào mỗi request; **không** đổi giữa một inference |
| Rollout | shadow → canary (10% task) → full; rollback = weights + template + decoder cùng bộ |
| Rollback | Task Store/memory không bị ảnh hưởng; active request giữ version cũ đến hết |

---

## 13. Manifest và tái lập

Mỗi run ghi: base ID/revision, tokenizer/template hash, contract version, **`model_version` và `registry_version` (tách biệt — HARNESS §3.5)**, `system_policy` hash, dataset hash + split manifest, teacher provenance, reviewer/audit summary, code commit, framework versions, seed, precision, optimizer/scheduler state, VRAM peak, thời gian, metrics theo slice.

**BẮT BUỘC**: hai run chỉ so sánh được khi manifest khác nhau chỉ ở biến đang thử.

---

## 14. Rủi ro và cách giảm

| ID | Rủi ro | Dấu hiệu | Giảm |
|---|---|---|---|
| **RD1** | Teacher sai **hệ thống** (cùng một kiểu lỗi) | acceptance cao nhưng eval thật thấp | Oracle độc lập (G1–G5) + held-out test do người kiểm |
| **RD2** | Lệch phân phối do D11 auto-complete | Model không bao giờ phát `finish` | Giữ `finish` trong target mọi episode; bổ sung ca AC fail; log `completion_source` |
| **RD3** | Format collapse (luôn chọn 1 tool) | entropy `decision.type` thấp | Kiểm phân phối nhãn trước train; tăng scenario family hiếm |
| **RD4** | Overfit tên tool | held-out tool fail | Metamorphic đổi tên schema trong train; held-out tool tách hoàn toàn |
| **RD5** | Tiếng Việt: dấu, số nói | lỗi ở `grounding`/`answer` | Test roundtrip; corpus có cả dạng không dấu và có dấu |
| **RD6** | Bottleneck review (D13) | backlog > 300 mẫu | Review theo batch 100–150; ưu tiên ca quarantine |
| **RD7** | Rò rỉ eval vào train | điểm eval tăng bất thường | Split theo component trước augmentation; hash test set |
| **RD8** | VRAM OOM khi train | crash ở step đầu | seq 1.536, r=8; không tăng batch |

---

## 15. Thời gian và chi phí

| Phase | Thời gian | Ghi chú |
|---|---|---|
| PD0 | 3 ngày | phụ thuộc HARNESS v1.0 |
| PD1 | 1–2 tuần | user viết scenario |
| PD2 | 2–4 ngày | teacher sinh trace |
| PD3 | 2–3 ngày | oracle filter |
| PD4 | 1–2 tuần (song song) | **user review**, là đường găng |
| PD5–PD6 | 4 ngày | split + dataset |
| PD7 | 2 ngày | QLoRA |
| PD8 | 1 tuần | eval + phân tích lỗi |
| PD9 | 3 ngày | export + rollout |
| **Tổng** | **~6–8 tuần** | với review song song |

| Chi phí | Ước lượng |
|---|---|
| GPU train | 0 (máy sẵn có), ~2–6 h/lần |
| Teacher API (nếu dùng cloud) | 5–10k sample × ~2k token ≈ 10–20M token; tính theo giá thực tế tại thời điểm chạy (đơn vị vài chục USD) |
| Teacher local (8B) | 0 tiền, ~20–30 h GPU cho 10k sample |
| Review của user | 10–25 giờ |

---

## 16. Khi nào **không** distill

| Tình huống | Hành động |
|---|---|
| 4B pretrained đã đạt mọi cổng ở PD8 (chạy trước, không train) | Dùng luôn, distill là tối ưu hoá không cần thiết |
| Lỗi nằm ở Harness/retrieval | Sửa Harness, không train model |
| Lỗi nằm ở ASR | Sửa ASR, không train root |
| Acceptance trace < 30% | Contract/teacher có vấn đề, không phải thiếu dữ liệu |
| Chưa có `release-criteria.md` | **Không được** bắt đầu PD7 |

---

## 17. Điều cấm

1. Không train trên decision bị Harness từ chối.
2. Không dùng teacher tự chấm làm nhãn chuẩn.
3. Không đưa chain-of-thought vào target.
4. Không dùng held-out test để chọn checkpoint/LR.
5. Không trộn router sample vào root-step sample (routing là interface riêng, `router/1.0`).
6. Không đánh giá bằng bản fp16 rồi deploy Q4 mà không đo lại.
7. Không tuyên bố model "tốt hơn" khi chưa so trên cùng scenario + cùng Harness.
8. Không pretrain từ đầu (D14).
9. Không train trên quyết định gọi capability **ngoài** `allowed_capabilities` của skill được chọn — trừ khi `skill_enforcement = advisory` và mẫu được gắn `case_tags: ["skill_scope_warning"]`.

---

## 18. Việc cần làm ngay

1. Chấp nhận `HARNESS.md` v1.0 (contract đóng) — **chặn toàn bộ**.
2. Viết `release-criteria.md` (O-06).
3. P2-lite: 100 scenario × 3 model (1,7B / 4B / 8B) → số thật về ngưỡng sàn.
4. Chọn teacher theo §3.1, ghi provenance.
5. Bắt đầu PD1 với 300–400 scenario do user viết; PD0/PD1 có thể chạy song song với P1a–P1e của Harness.
