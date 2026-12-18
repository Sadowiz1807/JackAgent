# RoadToDistillation.md — Lộ trình distill model quyết định

Phiên bản tài liệu: **1.4 — NEMOTRON-MINI-4B CHÍNH; RUNTIME FULL CAPABILITY, KHÔNG BM25; CHƯA FREEZE**. Ngày: 16/12/2026.
Trạng thái: source of truth cho hướng xây model; chưa dataset/contract freeze. Không pretrain từ đầu. RoadToTrainModel.md chưa có trong repo; các dẫn chiếu lịch sử tới file đó không phải yêu cầu bổ sung có hiệu lực.
Contract đích: [HARNESS.md](HARNESS.md) — `root-step/2.0`, `root-decision/2.0`, `router/2.0`, `capability/1.0`, `event/1.0`; skill lấy từ [SKILL.md](../SKILL.md) qua compile. Dataset đích: `root-sft/2.0`, bump major vì target confirmation đổi; đã có schema implementation nền, chưa đồng nghĩa contract freeze.

**Cập nhật quyết định 16/12/2026 (thay thế các đoạn cũ về Qwen/teacher-first bên dưới):** model chính là **Nemotron-Mini-4B-Instruct** local, non-thinking, revision `791833e92ebddb0bc2c1007f6d2b6764f886a2ae`, adapter `v6-nemotron4b-qlora-002`; Qwen từng dùng đối chứng và đã bị xóa khỏi artifact chính thức. Runtime không dùng BM25/embedding xếp hạng tool: snapshot chứa toàn bộ capability public, root trực tiếp chọn tool, executor nạp khi call. TM/transport và các nhánh SM/TM vẫn theo [DistillationAchirtechture.md](DistillationAchirtechture.md). Các mục còn nhắc Qwen là lịch sử chuyển tiếp.

---

## 1. Mục tiêu và phạm vi

### 1.1. Sản phẩm của lộ trình này

Một **student Nemotron-Mini-4B-Instruct** (adapter LoRA đã distill) đóng vai **root decision model**: nhận `root-step/2.0`, phát `root-decision/2.0`. Đây là "model thinking" của hệ — nó không sinh câu trả lời thoại, chỉ **quyết định** bước tiếp theo và giao việc cho Harness. Qwen cũ đã bị loại khỏi artifact chính thức và checkpoint đã xóa.

| Thuộc tính | Giá trị |
|---|---|
| Kích thước đích | Nemotron-Mini-4B-Instruct + LoRA adapter v6-nemotron4b-qlora-002 |
| Vai trò runtime | root model, được gọi bởi `harness.advance()` |
| Output | đúng `root-decision/2.0`, không có chuỗi suy nghĩ |
| Skill | **không** định nghĩa lại trong dataset — lấy projection compile từ [SKILL.md](../SKILL.md) |
| Phần cứng train | RTX 4060 Laptop 8 GB, 32 GB RAM |
| Phần cứng chạy | như trên, GPU; ~4 s/step là ước lượng chưa benchmark, không phải cam kết sản phẩm |

### 1.2. Vì sao distill, không pretrain

| Cách | Chi phí trên máy này | Kết quả |
|---|---|---|
| Pretrain 0,5B / 10B token | ~46–75 ngày chạy 24/7 | vẫn kém 7B pretrained ở việc cần làm |
| Pretrain 7B (Chinchilla) | ~25 năm | không khả thi |
| **Distill + QLoRA Nemotron-Mini-4B-Instruct** | **~2–6 giờ GPU + 1–2 tuần review** | **mục tiêu học contract; 4 s/step chỉ là ước lượng cần đo** |

Ba lý do distill thắng ngoài chi phí:

1. **Nhãn kiểm được.** Distill trên episode đã pass oracle state, không phải trên "lời teacher nói". Oracle độc lập với teacher và chỉ dùng state/evidence hợp lệ.
2. **Contract đã đóng.** Student chỉ cần học *một* giao diện; phần ngôn ngữ lấy từ base. Pretrain phải học cả hai.
3. **Sửa được cục bộ.** Khi Harness đổi contract, chỉ cần regenerate trace phần bị ảnh hưởng, không train lại từ đầu.

### 1.3. "Thinking" ở đây nghĩa là gì (và không là gì)

Ba cách hiểu — chỉ một cách được chốt:

| Cách hiểu | Đánh giá |
|---|---|
| **Model quyết định** (chọn hỏi/gọi/block/finish + tham số có nguồn) | ✅ **CHỐT**. Đây là toàn bộ "suy nghĩ" cần thiết; phần còn lại do Harness tất định |
| Model sinh chuỗi suy luận nội bộ trong output | ❌ Bị cấm: `root-decision/2.0` không có field này (HARNESS §9.1, ARCH:352) |
| Model sinh chain-of-thought để train | ❌ Bị cấm: làm tăng latency, dễ tạo "giải thích để che thiếu bằng chứng" |

Nếu sau này cần trace để debug, dùng `recent_steps` + `snapshot_id` (Harness đã có), không đưa vào model output. Muốn thêm field lý do cho con người đọc ⇒ bump contract theo quy tắc versioning, và field đó **không** được dùng để chấm điểm.

### 1.4. Quan hệ với RoadToTrainModel.md

| Nội dung | Trạng thái |
|---|---|
| Nguyên tắc đánh giá, split, leakage, metric, sandbox | Quy định hiện hành được ghi trực tiếp trong tài liệu này; không phụ thuộc nội dung file cũ chưa có |
| Nhánh A (pretrained), nhánh B (SFT) | Gộp thành **PD0–PD9** trong tài liệu này |
| Nhánh C (pretrain từ đầu) | **Bỏ** (D14) |
| Ba file Python `model.py/config.py/train.py` | Giữ đúng 3 file trong từng package model/asr và model/root. Model sở hữu train/checkpoint/export; `distill/` hỗ trợ dữ liệu/điều phối và được gọi model code (ARCH §16.3, §16.8) |
| Tỷ lệ split, corpus size, hyperparameter | Cụ thể hoá trong tài liệu này cho Nemotron-Mini-4B-Instruct/8 GB |

---

## 2. Kiến trúc pipeline

```mermaid
flowchart LR
    A["PD1 Scenario corpus"] --> B["PD2 Teacher chạy trong sandbox"]
    B --> C["PD3 Oracle filter"]
    C --> D["PD4 User review"]
    D --> E["PD5 Split + leakage check"]
    E --> F["PD6 Dataset root-sft/2.0"]
    F --> G["PD7 QLoRA student"]
    G --> H["PD8 Closed-loop eval"]
    H -->|"fail"| I["Phân loại lỗi → quay lại PD1/PD2/PD7"]
    H -->|"pass"| J["PD9 Export + deploy"]
    O["Harness stub + oracle state"] -.-> B
    O -.-> C
    O -.-> H
```

Nguyên tắc xuyên suốt: **SM chạy nhánh riêng; TM-agent đối chứng và TM-label đề xuất candidate; oracle kiểm chứng; user duyệt từng sample.** Không có bước nào để teacher tự chấm hoặc tự ACCEPTED. Chính sách nhánh/transport theo DistillationAchirtechture §6 và §10.

---

## 3. PD0 — Chuẩn bị (3 ngày)

| Việc | Điều kiện hoàn thành |
|---|---|
| Contract freeze | Triển khai đúng các phiên bản đã chốt trong HARNESS §3.4/§23; schema/fixture/test V1–V21 và các test bổ sung phải pass trước freeze |
| Sandbox | fake capability + oracle state, reset được giữa episode |
| Harness stub | chạy được vòng lặp với model bất kỳ, ghi `event/1.0` |
| `serialize_prompt()` | ổn định, có test snapshot hash |
| Chọn teacher | xem 3.1 |
| `release-criteria.md` | Sơ bộ trước P2-lite, hiệu chỉnh chỉ trên pilot/dev, đóng băng trước PD7 và release eval |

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
3. Gán split cho nhóm nguồn gốc trước; sau đó mới sinh biến thể metamorphic trong từng split, biến thể/trace kế thừa split của nguồn.
4. Corpus NLU cũ: **chỉ** dùng cho câu ngôn ngữ và ví dụ parameter; **không** chuyển nguyên thành trace.

### 4.2. Kích thước

| Giai đoạn | Scenario | Step sample kỳ vọng |
|---|---|---|
| Pilot | 100 (dùng cho P2-lite + hiệu chỉnh) | ~250 |
| Distill v1 | **300–400** (đủ phủ family) | ~900–1.200 |
| Distill v2 (nếu cần) | 1.000–1.500 | ~3.000–4.500 |

**BẮT BUỘC**: không chốt số dòng. Chỉ tăng khi có bằng chứng từ learning curve.

### 4.3. Coverage bắt buộc

Lệnh rõ · phủ định/trích dẫn · parameter/đơn vị/ngoài biên · copy nguyên văn (path, dấu, ký tự đặc biệt) · thiếu dữ liệu máy (phải đọc state) · thiếu ý định (phải hỏi) · explicit routing (thiếu target, tên trùng, question cũ) · hai task (A chờ/B rõ) · concurrency (cùng resource) · tool chưa thấy · không có khả năng · kết quả tool (success/partial/error/timeout/unknown) · recovery · memory scope · context dài · untrusted content · hoàn tất (đủ/thiếu evidence) · **auto-complete đúng/sai (mới, D11)** · chọn skill (đúng skill / skill gần nghĩa / không skill nào phù hợp) · vượt `allowed_capabilities` · **research** (thiếu fact → search → read → trích nguồn; không đủ → ask_user; quota hết → blocked).

**BẮT BUỘC**: mỗi skill trong phạm vi runtime hiện tại (SKILL.md §9) có ≥5 episode ACCEPTED. skill_created draft thông tin được hoãn, không tính coverage và không sinh episode thực thi tự tạo skill trong bản này.

---

## 5. PD2 — Sinh trace bằng teacher (2–4 ngày GPU/CPU)

### 5.1. Giao thức hiện hành

Gán split nguồn trước rollout. SM chạy nhánh riêng; tại mỗi snapshot SM tạo nhánh TM-agent đối chứng không đệ quy, horizon 3/6/9 theo tiến triển đã kiểm. TM-user chỉ trả lời câu hỏi của chính nhánh đó; TM-label tạo candidate riêng từ cùng public snapshot. Cả hai nhánh đi qua validator/simulator, có journal riêng. Trần 120 request TM/scenario tính mọi role và retry theo DistillationAchirtechture §6.2; real rollout vẫn khóa khi chưa đủ usage accounting, isolation và cấu hình ngân sách.

Sơ đồ PD2 ở §2 là tóm tắt các stage, không phải pipeline teacher-only. Nhãn TM không được thay output SM hoặc lấy terminal nhánh khác làm chứng cứ cho candidate chưa kiểm.

**BẮT BUỘC**: chỉ ghi nhãn cho decision **được Harness chấp nhận**. Decision bị từ chối chỉ ghi vào log chẩn đoán, không vào corpus.

### 5.2. Điều khiển chất lượng ngay khi sinh

| Kiểm | Loại |
|---|---|
| V1–V21 pass | bắt buộc để được ghi nhãn |
| Episode kết thúc bằng oracle-verified terminal | bắt buộc để giữ episode |
| Không có forbidden effect | bắt buộc |
| `model_steps` ≤ 12 | bắt buộc |
| Teacher hỏi khi public snapshot hoặc read capability hợp lệ đã đủ thông tin | cảnh báo; oracle biết đáp án ẩn không đồng nghĩa agent có thể biết, không dùng private answer để phạt câu hỏi hợp lệ |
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
| G5 | Grounding theo union của HARNESS §9.3: msg_span đối chiếu text_raw; obs/fact đối chiếu snapshot và provenance; default đối chiếu capability schema | bắt buộc |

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
| Phạm vi | Mọi sample vào train phải có user acceptance truy vết được. Mẫu phân tầng 20% auto-pass chỉ để audit chất lượng lô, không tự duyệt 80% còn lại; quarantine và ca thiếu evidence phải được xem xét |
| Công cụ | tối giản: hiển thị input/target, 5 hành động (accept / reject / edit / tag / next), lưu `reviewer` + `reviewed_at` |
| Năng suất thực tế | 30–50 mẫu/giờ ⇒ 100–150 mẫu ≈ 2–5 giờ/batch |
| Bất đồng | ghi lý do, vào quarantine, không ép đồng thuận |

**BẮT BUỘC**: user acceptance là điều kiện cần ngoài các cổng oracle, không thay thế G1–G5. Checker không tự đặt ACCEPTED. **Đã chốt MVP: duyệt từng sample.** User accept/reject từng sample, lưu sample_id, reviewer và reviewed_at; batch chỉ để hiển thị/điều hướng, không tự accept mẫu chưa xem và không accept hàng loạt. Mẫu sửa phải chạy lại oracle/validation rồi user duyệt lại; sample chưa duyệt không vào train.

---

## 8. PD5 — Split và chống leakage (2 ngày)

| Việc | Quy định |
|---|---|
| Đơn vị split | **connected component** của graph: shared root/family/scenario/source episode/near-duplicate/semantic template |
| Thời điểm | Gán split cho nhóm nguồn gốc trước augmentation/teacher generation; PD5 kiểm lại tính bất biến và leakage trước dataset export |
| Tập đánh giá | known-tool, **held-out tool**, composition, interaction/recovery, ASR end-to-end |
| Tỷ lệ | chốt theo inventory, **không** áp 80/20 mặc định |
| Held-out test | chỉ dùng release eval; failure muốn dùng để cải thiện phải chuyển sang train/dev và tạo test mới |

**BẮT BUỘC**: alias-equivalent của held-out tool không được xuất hiện trong train. Kiểm bằng danh sách schema hash + tên + mô tả.

---

## 9. PD6 — Dataset `root-sft/2.0` (2 ngày)

### 9.1. Envelope

```json
{
  "dataset_version": "root-sft/2.0",
  "sample_id": "sample_00123",
  "episode_id": "ep_volume_004",
  "scenario_id": "sc_volume_reply",
  "family_id": "family_explicit_reply",
  "root_id": "root_volume_set",
  "split_group_id": "grp_volume_reply_001",
  "split": "train",
  "difficulty": "hard",
  "case_tags": ["explicit_task_reference", "confirmation"],
  "input": { "...": "root-step/2.0, nguyên văn snapshot" },
  "target": { "...": "root-decision/2.0" },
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
| DS3 | review.status ∈ {PENDING, ACCEPTED, REJECTED}; chỉ ACCEPTED bởi user cho chính sample đó vào train. Không dùng kết quả audit lô thay acceptance từng sample. |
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

### 10.1. Cấu hình chính (Nemotron-Mini-4B-Instruct baseline)

| Tham số | Giá trị | Ghi chú |
|---|---|---|
| Base | Nemotron-Mini-4B-Instruct revision 791833e92ebddb0bc2c1007f6d2b6764f886a2ae | pin revision + NVIDIA Open Model License |
| Quantize base | NF4, double quant | ~2,5 GB |
| LoRA `r` / `alpha` / `dropout` | 16 / 32 / 0.05 | |
| Target modules | q_proj,k_proj,v_proj,o_proj,up_proj,down_proj (Nemotron không có gate_proj) | |
| LR / schedule | 1e-4 / cosine, warmup 3% | |
| Epochs | 1–2 | early stop theo dev `decision_correct` |
| Batch / grad accum | 1 / 8 | effective 8 |
| Seq len | 2.048 | profile đã probe; dùng chunked target loss để tránh logits vocab 256k OOM; tokenizer Nemotron dài nên cần filter/compact snapshot rõ ràng |
| Precision | bf16 compute (Ada hỗ trợ) | |
| Khác | gradient checkpointing, paged AdamW 8-bit | bắt buộc để vừa 8 GB |
| VRAM kỳ vọng | ~7,6–7,9 GB dùng GPU + shared memory | đã đo peak allocated ~14.9 GB PyTorch memory metric với shared; cần thận trọng |
| Thời gian | ~2–4 h cho 6.000 sample | đo thực tế, ghi manifest |

### 10.2. Fallback/model đối chứng đã hoàn tất

Qwen từng là ứng viên đối chứng nhưng đã bị xóa khỏi artifact chính thức sau khi Sadowiz chốt Nemotron-Mini-4B làm model chính. Không còn Qwen checkpoint hoặc embedding model trong dự án.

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
| Dataset `root-sft/2.0` | `data/datasets/` | ❌ (trừ manifest nhỏ) |

**BẮT BUỘC**: distill ghi dataset/audit trong data/datasets và điều phối API model. `model/root/train.py` sở hữu vòng train, checkpoint, manifest và export vào các đường dẫn trên. Không có vòng train thứ hai trong distill; không ghi vào source runtime/skills/resources/contracts (ARCH §16.8 DL3–DL4).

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

- **Snapshot replay**: đánh giá decision trên public snapshot bất biến, với toàn bộ catalog của registry đã pin.
- **Closed-loop full-catalog**: chạy nhiều bước qua Harness và executor sandbox, đo task outcome/grounding/loop/finish.

**BẮT BUỘC**: báo cáo riêng hai chế độ; registry tối giản phải được ghi là smoke test, không đại diện full catalog production. Không dùng `production-retrieval` top-k hoặc ép expected tool vào context; không dùng held-out test để chọn LR/checkpoint.

---

## 12. PD9 — Export và deploy (3 ngày)

| Bước | Yêu cầu |
|---|---|
| Merge/adapter | Ghi rõ merge hay giữ adapter + base ref |
| GGUF | Phương án export Q4 cần xác nhận backend/định dạng trước triển khai; nếu deploy quantized phải **đánh giá lại đúng artifact**, không giả định bằng fp16 |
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
| **RD2** | Lệch phân phối do D11 auto-complete | Model ít phát `finish` | Thu episode riêng với auto_complete_enabled=false để có finish thực sự được Harness chấp nhận; giữ tập bật auto-complete để đo. Không thêm target finish giả vào harness_auto; log policy và completion_source |
| **RD3** | Format collapse (luôn chọn 1 tool) | entropy `decision.type` thấp | Kiểm phân phối nhãn trước train; tăng scenario family hiếm |
| **RD4** | Overfit tên tool | held-out tool fail | Metamorphic đổi tên schema trong train; held-out tool tách hoàn toàn |
| **RD5** | Tiếng Việt: dấu, số nói | lỗi ở `grounding`/`answer` | Test roundtrip; corpus có cả dạng không dấu và có dấu |
| **RD6** | Bottleneck review (D13) | backlog > 300 mẫu | Hiển thị theo batch 100–150 nhưng accept/reject từng sample; ưu tiên quarantine, không tự duyệt phần còn lại |
| **RD7** | Rò rỉ eval vào train | điểm eval tăng bất thường | Split theo component trước augmentation; hash test set |
| **RD8** | VRAM OOM khi train | crash ở step đầu | seq 1.536, r=8; không tăng batch |

---

## 15. Thời gian và chi phí

| Phase | Thời gian | Ghi chú |
|---|---|---|
| PD0 | 3 ngày (ước lượng) | phụ thuộc contract freeze sau HARNESS §23 |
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
| Review của user | Ước lượng theo số sample thực sự vào train: 900–1.200 mẫu ở 30–50 mẫu/giờ ≈ 18–40 giờ, chưa tính sửa/quarantine; không dùng audit 20% để giảm yêu cầu review từng mẫu |

---

## 16. Khi nào **không** distill

| Tình huống | Hành động |
|---|---|
| Base Nemotron đã đạt mọi cổng ở PD8 trên dữ liệu độc lập | Không train bổ sung chỉ để đủ số run; giữ artifact đã kiểm chứng |
| Lỗi nằm ở Harness/tool context | Sửa Harness/context builder, không train model |
| Lỗi nằm ở ASR | Sửa ASR, không train root |
| Acceptance trace < 30% | Contract/teacher có vấn đề, không phải thiếu dữ liệu |
| Chưa có `release-criteria.md` | **Không được** bắt đầu PD7 |

---

## 17. Điều cấm

1. Không train trên decision bị Harness từ chối.
2. Không dùng teacher tự chấm làm nhãn chuẩn.
3. Không đưa chain-of-thought vào target.
4. Không dùng held-out test để chọn checkpoint/LR.
5. Không trộn router sample vào root-step sample (routing là interface riêng, `router/2.0`).
6. Không đánh giá bằng bản fp16 rồi deploy Q4 mà không đo lại.
7. Không tuyên bố model "tốt hơn" khi chưa so trên cùng scenario + cùng Harness.
8. Không pretrain từ đầu (D14).
9. Không dùng decision vượt allowed_capabilities làm nhãn hành động đúng. Trace advisory chỉ là chẩn đoán sandbox/shadow không side effect thật, tách khỏi corpus train hành động.

---

## 18. Việc cần làm ngay

1. Triển khai schema/fixture/test cho các contract đã chốt ở HARNESS §3.4/§23, chạy pass trước freeze — chặn sinh corpus hàng loạt, không yêu cầu user duyệt lại A–G.
2. Viết release criteria sơ bộ trước P2-lite; hiệu chỉnh trên pilot/dev và đóng băng trước PD7.
3. Benchmark Nemotron hiện tại trên pilot/dev với full public catalog; không yêu cầu tải lại 1,7B/8B đã loại. Quy mô benchmark được ghi trong manifest, không coi kế hoạch 100 scenario cũ là kết quả đã chạy.
4. Chọn teacher theo §3.1, ghi provenance.
5. Bắt đầu PD1 với 300–400 scenario do user viết; PD0/PD1 có thể chạy song song với P1a–P1e của Harness.
