# HARNESS.md — Harness của AI Voice Local

Phiên bản: **1.2 — CHỐT**. Ngày: 10/12/2026.
Trạng thái: source of truth cho Harness. Thay thế phần mô tả Harness rải rác trong [ARCHITETURE.md](ARCHITETURE.md); nếu có xung đột **về contract hoặc hành vi Harness**, tài liệu này thắng. Về khái niệm/phân tầng, ARCHITETURE.md thắng.
Thay đổi v1.1: skill map sang `SKILL.md` (namespace, `kind`, advisory); `policy` thêm trường research; resource manifest là `resource.json`; mọi đường dẫn tương đối gốc dự án.
Thay đổi v1.2: tách `model_version`/`registry_version` (§3.5); V21 buộc `skill_id` cho call `effect ≠ read`; research quota là sub-limit của `tool_calls`; thêm T27–T29 và mã lỗi `skill_required`, `registry_version_mismatch`.
Liên quan: [SKILL.md](../SKILL.md) (nguồn chuẩn của skill), [RoadToDistillation.md](RoadToDistillation.md) (model quyết định), [DECISION-LOG-v1.1.md](DECISION-LOG-v1.1.md) (D10–D15).

Quy ước: **BẮT BUỘC** = invariant, có test. **MẶC ĐỊNH** = đổi được qua config, phải ghi vào run manifest. **CHƯA CHỐT** = không được trình bày như quyết định.
Mọi contract trong tài liệu này là **đóng**: field không khai báo bị từ chối. Đổi tên/ý nghĩa field = bump major version.

---

## 1. Định nghĩa và ranh giới

### 1.1. Harness là gì

> **Harness là hạt nhân tất định bao quanh một hàm quyết định ngẫu nhiên.** Model đề xuất; Harness là thứ duy nhất được ghi trạng thái, cấp quyền, lấy khoá, và tuyên bố hoàn tất.

Harness = **event loop + validator + outbox + permission gate**. Các module khác (Task Store, Router, Scheduler, Context Builder, Memory, Responses) là dịch vụ được inject, không phải "Harness" theo nghĩa hẹp.

### 1.2. Ba luật bất biến

| Luật | Nội dung | Kiểm bằng |
|---|---|---|
| **L1** | Không có đường nào từ output model tới side effect mà không qua validate + revision check + permission gate | T01, T02, T09 |
| **L2** | Mọi side effect có **ý định bền vững** ghi trước khi gửi, và **xác minh** sau khi nhận | T11, T12 |
| **L3** | Mọi tuyên bố hoàn tất phải có evidence trỏ tới observation đã xác minh **nằm trong snapshot** | T18, T19 |

### 1.3. Ranh giới ba lớp

| Lớp | Sở hữu | Không được làm |
|---|---|---|
| **Model (root)** | `decision`, `argument_sources`, `evidence_refs` | Không ghi state, không cấp quyền, không tuyên bố thành công, không thấy `state_after`, không thấy target tương lai |
| **Harness** | State, revision, quyền, khoá, hàng đợi, commit, notification, ngân sách | Không diễn giải mục tiêu tự do thành lệnh; không tự chọn tool thay model; không sửa output model để "pass" |
| **Executor (capability)** | Thực thi đúng schema đã đăng ký, trả result + verification | Không nhận mục tiêu tự do; không quyết định task xong hay chưa |

### 1.4. Harness không được làm (tám điều)

1. Không giữ transaction/lock trong lúc inference.
2. Không regex-sửa tên tool, không đoán giá trị, không drop argument để ép pass.
3. Không tin tuyên bố "độc lập" của model khi chưa kiểm khoá.
4. Không dùng timeout/TTL để tự gán đáp án hoặc xoá tham chiếu task.
5. Không coi confirmation là cấp quyền.
6. Không coi `exit code 0` là hoàn tất.
7. Không retry mù thao tác không idempotent.
8. Không giữ root loop chạy chờ user.

---

## 2. Kiến trúc thực thi

### 2.1. Luồng một event

```mermaid
flowchart TD
    A["1 Intake: turn commit"] --> B["2 Router"]
    B -->|"thiếu target"| BQ["routing_question (không gọi root)"]
    B --> C["3 commit(event) + tăng task_revision"]
    C --> D["4 Snapshot bất biến + persist (snapshot_id)"]
    D --> E["5 Validate input"]
    E --> F["6 Inference — KHÔNG giữ lock/txn"]
    F --> G["7 Validate output + evidence ⊆ snapshot"]
    G --> H{"8 Commit trong txn: revision khớp?"}
    H -->|"không"| I["stale: dựng snapshot mới, 0 side effect"]
    H -->|"có"| J["9 Ghi dispatch_intent (outbox)"]
    J --> K["10 Locks + revalidate resource → dispatch"]
    K --> L["11 call_result → observation có nguồn"]
    L --> M{"12 Terminal?"}
    M -->|"chưa"| C
    M -->|"rồi"| N["Verify criteria → notification gắn task"]
```

### 2.2. Mười hai bước, người chịu trách nhiệm, chế độ lỗi

| # | Bước | Chủ | Lỗi → mã |
|---|---|---|---|
| 1 | Nhận turn (audio/text), gán `turn_id`, thứ tự đến | Intake | `turn_empty` |
| 2 | Route sang task/question/buffer | Router | `route_unresolved` |
| 3 | `commit()` event + `task_revision += 1` | Task Store | `stale_context` |
| 4 | Snapshot bất biến, persist + `snapshot_id` | Context Builder | `context_overflow` |
| 5 | Validate input (schema đóng, ref tồn tại, version) | Validator | `schema_invalid` |
| 6 | Inference (một worker toàn cục) | Harness | `budget_exhausted`, `model_timeout` |
| 7 | Validate output + evidence ⊆ snapshot | Validator | `evidence_invalid` |
| 8 | Commit decision trong transaction | Harness | `stale_context` |
| 9 | Ghi `dispatch_intent` trước khi gửi | Outbox | — |
| 10 | Lấy lease, revalidate resource, dispatch | Scheduler | `permission_denied`, `tool_timeout` |
| 11 | Nhận result, verification, tạo observation | Executor/Harness | `unknown_side_effect` |
| 12 | Kiểm criteria, notification | Harness | `unsupported_success` |

---

## 3. Contract 0 — Quy ước chung

### 3.1. Định danh

| Đối tượng | Định dạng | Ví dụ |
|---|---|---|
| Task | `task_{n}` (monotonic trong máy) | `task_12` |
| Turn | `turn_{4d}` | `turn_0042` |
| Event | `evt_{6d}` | `evt_000123` |
| Request root | `req_{3d}` | `req_007` |
| Step | `step_{2d}` (trong task) | `task_12:step_07` |
| Call | `call_{3d}` (toàn cục) | `call_012` |
| Question (business) | `q_{2d}` (trong task) | `task_12:q_01` |
| Question (routing) | `rq_{2d}` (toàn cục) | `rq_03` |
| Observation | `obs_{name}` hoặc `obs_{n}` | `obs_device` |
| Memory | `mem_{3d}` | `mem_041` |
| Snapshot | `snap_{12 hex}` | `snap_9a1c4e77b3d0` |
| Notification | `notif_{4d}` | `notif_0007` |

### 3.2. Thời gian, Unicode, số

- `timestamp_utc`: ISO-8601, mili-giây, hậu tố `Z`. **BẮT BUỘC** mọi event có timestamp.
- `text_raw`: giữ nguyên byte-for-byte từ ASR/text input. Không trim, không sửa dấu.
- `text_normalized`: NFC + lowercase + bỏ dấu câu cuối; **chỉ dùng để so khớp/tìm kiếm**.
- Mọi `start`/`end` là **offset Unicode code point** trên `text_raw`, `end` exclusive. **BẮT BUỘC**: cấm offset byte UTF-8.
- Số: số nguyên khi giá trị nguyên (không `30.0`). Tỉ lệ 0–1 phải ghi rõ đơn vị trong schema.

### 3.3. Hai kiểu serialize (khác mục đích, không được lẫn)

| Hàm | Dùng cho | Quy tắc |
|---|---|---|
| `serialize_canonical()` | Hash, so sánh, lưu trữ | Key sort theo code point, không whitespace, UTF-8 |
| `serialize_prompt()` | Prompt cho model | **Thứ tự field cố định** theo §8.2 (không sort) |

**BẮT BUỘC**: `snapshot_id` = `"snap_" + sha256(serialize_canonical(input))[:12]`. `serialize_prompt()` phải ổn định giữa các step của cùng task để prefix cache hit; validator vẫn order-agnostic.

### 3.4. Version stamp

`schema_version` của từng contract: `event/1.0`, `router/1.0`, `question/1.0`, `root-step/1.1`, `root-decision/1.1`, `capability/1.0`, `policy/1.0`, `root-sft/1.1` (dataset). Skill **không có** contract version riêng — nguồn chuẩn là `SKILL.md`; artifact compile dùng `skill-compiled/1.0`.

### 3.5. `model_version` và `registry_version` (tách biệt)

| Version | Gồm | Đổi khi |
|---|---|---|
| `model_version` | weights hash + tokenizer/template hash + contract version + generation settings | đổi checkpoint/quant/template |
| `registry_version` | hash(capability registry + toàn bộ `skill.compiled.json` + `resource.json`) | đổi skill/resource/capability |

**BẮT BUỘC**
- Mỗi request root ghi **cả hai**; không đổi giữa một inference.
- `registry_version` **không** nằm trong `model_version` — đổi một `SKILL.md` không được làm đổi "model version".
- Rollback phải rollback **cặp** đã ghi trong manifest (weights + registry tương ứng), không rollback lẻ.

---

## 4. Contract 1 — Event (`event/1.0`)

### 4.1. Schema

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `schema_version` | string | ✅ | `"event/1.0"` |
| `event_id` | string | ✅ | `evt_{6d}` |
| `type` | enum | ✅ | xem 4.2 |
| `task_id` | string \| null | ✅ | null cho `routing_question_*`, `app_*` |
| `turn_id` | string \| null | ✅ | null với event do recovery sinh |
| `causation_id` | string \| null | ✅ | `req_*` hoặc `event_id` gây ra |
| `timestamp_utc` | string | ✅ | |
| `revision_after` | integer \| null | ✅ | `task_revision` sau commit; null nếu không task-affecting |
| `payload_version` | integer | ✅ | bắt đầu 1, tăng khi payload đổi cấu trúc |
| `payload` | object | ✅ | theo `type` |

### 4.2. Enum `type`

`turn_received`, `route_decided`, `routing_question_asked`, `routing_question_answered`,
`task_created`, `task_updated`, `task_status_changed`, `budget_granted`,
`question_asked`, `question_answered`, `question_superseded`, `question_cancelled`,
`root_requested`, `decision_committed`, `decision_rejected`, `finish_rejected`,
`call_queued`, `call_dispatched`, `call_result`, `call_unknown`, `call_reconciled`,
`observation_recorded`, `memory_proposed`, `memory_activated`, `memory_reverted`,
`notification_queued`, `notification_delivered`, `task_completed_by_harness`,
`model_version_pinned`.

### 4.3. Ví dụ

```json
{
  "schema_version": "event/1.0",
  "event_id": "evt_000123",
  "type": "call_result",
  "task_id": "task_12",
  "turn_id": "turn_0042",
  "causation_id": "req_006",
  "timestamp_utc": "2026-12-10T11:04:07.512Z",
  "revision_after": 7,
  "payload_version": 1,
  "payload": {
    "call_id": "call_012",
    "step_id": "task_12:step_07",
    "status": "succeeded",
    "verification": { "status": "verified", "method": "readback", "resource_revision": 4 }
  }
}
```

**BẮT BUỘC**: journal là append-only. Không UPDATE, không DELETE event. Sửa sai bằng event bù.

---

## 5. Contract 2 — Mô hình revision (giải quyết C01)

| ID | Luật |
|---|---|
| **R1** | `task_revision` ∈ ℕ, bắt đầu `0` khi tạo task, `+1` cho **mỗi event task-affecting**. |
| **R2** | Event **không** task-affecting (`notification_delivered`, `memory_*` ngoài scope task, `model_version_pinned`) **không** tăng revision. |
| **R3** | `snapshot_revision` = `task_revision` tại thời điểm dựng snapshot. Snapshot bất biến, có `snapshot_id`. |
| **R4** | `root-step.task_revision` = `snapshot_revision`. Output **BẮT BUỘC** echo đúng; lệch → `decision_rejected`. |
| **R5** | Commit bị từ chối (`stale_context`) nếu **bất kỳ** điều kiện: `current.task_revision ≠ input.task_revision`; `resource.revision` đã đổi; `question.version` đã đổi. |
| **R6** | Mọi thay đổi state **BẮT BUỘC** đi qua `commit(task_id, event)`. Không có API ghi thứ hai. |
| **R7** | Nhiều request root có thể dùng **cùng** `task_revision` cho các nhánh độc lập của một task. Commit của nhánh này **không** invalidate nhánh kia, trừ khi chạm cùng `resource_key`. Mỗi request có `request_id` riêng. |

**Hệ quả cần nhớ:** một tool result sinh **hai** event (`call_result` + `observation_recorded`) ⇒ revision +2. Đây là lý do ví dụ cũ nhảy 6 → 8.

**Batch `calls` (giải quyết C07):** cả batch được commit trong **một** transaction với revision gốc. Sau đó mỗi call chạy độc lập; kết quả của call trước **không** làm stale các call còn lại trong cùng batch (chúng đã qua commit), nhưng `revalidate` ở outbox vẫn kiểm `resource.revision` trước khi dispatch.

**BẮT BUỘC** (test property-based T03): với mọi chuỗi event hợp lệ, `task_revision` đơn điệu tăng, không nhảy cách, và mỗi snapshot có `task_revision` khớp `snapshot_id`.

---

## 6. Contract 3 — Router (`router/1.0`)

### 6.1. Schema

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `schema_version` | string | ✅ | `"router/1.0"` |
| `turn_id` | string | ✅ | |
| `route_type` | enum | ✅ | `new_task`, `reply`, `update`, `cancel`, `clarify_route` |
| `target_task_id` | string \| null | ✅ | null chỉ với `new_task`, `clarify_route` |
| `target_question_id` | string \| null | ✅ | bắt buộc với `reply` khi task có >1 question mở |
| `explicit_target` | object \| null | ✅ | `{source, task_id, question_id?, surface, span?}`; `source ∈ {ui, voice, text}` |
| `candidate_task_ids` | string[] | ✅ | rỗng khi đã resolve |
| `unresolved_reason` | enum \| null | ✅ | `missing_target`, `ambiguous_label`, `unknown_task`, `ambiguous_question`, `conflicting_target` |

### 6.2. Luật

| ID | Luật |
|---|---|
| **RT1** | `new_task` ⇒ `target_task_id = null`, `unresolved_reason = null`, `explicit_target = null`. |
| **RT2** | `reply`/`update`/`cancel` ⇒ `target_task_id` **và** `explicit_target` bắt buộc. Thiếu một trong hai ⇒ `clarify_route`. |
| **RT3** | Không được gán sang "task gần nhất" khi thiếu explicit target — kể cả khi chỉ có một task đang mở. |
| **RT4** | `reply` khi task có >1 question mở ⇒ `target_question_id` bắt buộc; thiếu ⇒ `clarify_route` với `unresolved_reason = ambiguous_question`. |
| **RT5** | `clarify_route` ⇒ `candidate_task_ids` không rỗng, và sinh **routing question**; **không** gọi root. |
| **RT6** | Router **không** quyết định thực thi. Không có field action/call trong router output. |

### 6.3. Ví dụ

```json
{
  "schema_version": "router/1.0",
  "turn_id": "turn_0042",
  "route_type": "reply",
  "target_task_id": "task_12",
  "target_question_id": "task_12:q_01",
  "explicit_target": {
    "source": "voice",
    "task_id": "task_12",
    "surface": "Tác vụ 12",
    "span": { "start": 0, "end": 9 }
  },
  "candidate_task_ids": [],
  "unresolved_reason": null
}
```

---

## 7. Contract 4 — Question (`question/1.0`)

### 7.1. Schema

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `question_id` | string | ✅ | `q_{2d}` (business) hoặc `rq_{2d}` (routing) |
| `kind` | enum | ✅ | `business`, `confirmation`, `routing` |
| `task_id` | string \| null | ✅ | **null chỉ với `routing`** |
| `turn_id` | string \| null | ✅ | bắt buộc với `routing` |
| `version` | integer | ✅ | +1 mỗi lần diễn đạt lại; confirmation token gắn vào đây |
| `status` | enum | ✅ | `queued`, `presented`, `answered`, `superseded`, `cancelled` |
| `purpose` | enum | ✅ | `missing_argument`, `ambiguity`, `confirmation`, `clarification` |
| `text` | string | ✅ | BẮT BUỘC chứa `task.label` với `business`/`confirmation` |
| `missing_fields` | string[] | ✅ | JSON Pointer vào `input_schema` của capability (vd `/level_pct`) |
| `choices` | array | ✅ | `[{id, label}]`; rỗng = free text |
| `allow_free_text` | boolean | ✅ | |
| `confirms` | object \| null | ✅ | bắt buộc khi `purpose = confirmation`: `{capability, version, arguments_hash, expires_at}` |
| `candidate_task_ids` | string[] | ✅ | chỉ với `routing` |
| `created_revision` | integer \| null | ✅ | null với `routing` |
| `answered_by_turn_id` | string \| null | ✅ | |

### 7.2. Luật

| ID | Luật |
|---|---|
| **Q1** | Tối đa **1 business question** mở mỗi task. |
| **Q2** | Tối đa **1 confirmation** mở mỗi task, gắn với đúng `(capability, version, arguments_hash)`. |
| **Q3** | Tối đa **1 routing question** mỗi turn. |
| **Q4** | Question `routing` **không** chiếm slot business, **không** cần task, được phát TTS như câu hỏi thường. |
| **Q5** | Trả lời cho `version` cũ ⇒ không áp dụng; đánh dấu `superseded`, tạo question mới nếu cần, thông báo cho user. |
| **Q6** | Không TTL, không tự động gán đáp án. Chỉ `superseded`/`cancelled` khi có event. |
| **Q7** | Confirmation hết hiệu lực khi `task_revision` đổi, khi parameters đổi, hoặc khi quá `expires_at` (MẶC ĐỊNH 10 phút). |

---

## 8. Contract 5 — RootStep Input (`root-step/1.1`)

### 8.1. Bảng field (đóng)

| Field | Kiểu | Bắt buộc | Nullable | Ghi chú |
|---|---|---|---|---|
| `schema_version` | string | ✅ | ❌ | `"root-step/1.1"` |
| `request_id` | string | ✅ | ❌ | Harness cấp |
| `task_id` | string | ✅ | ❌ | Root **chỉ** được gọi cho task cụ thể |
| `task_revision` | integer | ✅ | ❌ | = `snapshot_revision` (§5) |
| `snapshot_id` | string | ✅ | ❌ | |
| `trigger` | object | ✅ | ❌ | `{type, event_id, turn_id?, payload?}` |
| `trigger.type` | enum | ✅ | ❌ | `user_request`, `user_reply`, `tool_result`, `recovery`, `resource_changed`, `validation_error`, `finish_rejected` |
| `trigger.payload` | object | ✅ | ✅ | schema theo `type`; xem 8.3 |
| `task` | object | ✅ | ❌ | xem 8.4 |
| `latest_message` | object | ✅ | ✅ | null khi trigger ≠ `user_*` |
| `observations` | array | ✅ | ✅ (rỗng) | xem 8.5 |
| `skills` | array | ✅ | ✅ (rỗng) | xem 8.6 |
| `capabilities` | array | ✅ | ✅ (rỗng) | public view, xem 8.7 |
| `retrieved_memory` | array | ✅ | ✅ (rỗng) | xem 8.8 |
| `recent_steps` | array | ✅ | ✅ (rỗng) | tối đa 8, mới nhất cuối |
| `budget` | object | ✅ | ❌ | `{model_steps_remaining, tool_calls_remaining, context_tokens_remaining}` |
| `policy` | object | ✅ | ❌ | `{external_search_enabled, cross_task_context, auto_complete_enabled, confirmation_required_effects[], max_parallel_calls, skill_enforcement, research_lang, research_allow_domains[], research_block_domains[]}` |

### 8.2. Thứ tự serialize_prompt (BẮT BUỘC, để prefix cache ổn định)

`schema_version → request_id → task_id → task_revision → snapshot_id → policy → task → skills → capabilities → observations → retrieved_memory → recent_steps → latest_message → budget → trigger`

### 8.3. `trigger.payload` theo loại

| `type` | payload |
|---|---|
| `validation_error` | `{reason_code, message, repair_attempt}` |
| `finish_rejected` | `{reason_code, failed_criteria[]}` |
| `recovery` | `{call_ids[], classification}` |
| `resource_changed` | `{resource, old_revision, new_revision}` |
| `user_request`/`user_reply`/`tool_result` | `{}` (thông tin nằm ở `latest_message`/`observations`) |

### 8.4. `task`

`{task_id, label, goal, status, revision, acceptance_criteria[], facts[], open_questions[], steps[], pending_calls[], derived_from_task_id?}`

| Field con | Kiểu | Ghi chú |
|---|---|---|
| `acceptance_criteria[]` | object | `{criterion_id, text, required, verification}` — **không** phải string |
| `facts[]` | object | `{key, value, source_ref, source_revision, as_of}` |
| `open_questions[]` | object | `{question_id, kind, purpose, version, status}` — gồm cả question đang `presented` |
| `steps[]` | object | `{step_id, status, capability, depends_on[], result_ref?}` |
| `pending_calls[]` | object | `{call_id, capability, status}` |

### 8.5. `observations[]`

`{id, source, source_event_ids[], observed_at, revision, trust, resource?, derived_from?, data}`

- `trust ∈ {local_state, tool_output, web, derived, user_stated}`.
- `resource ∈ {key, revision}` — bắt buộc cho observation của state hệ điều hành.
- `source_event_ids[]` **bắt buộc** và phải tồn tại trong journal.

### 8.6. `skills[]`

Projection từ `skills/<skill_id>/SKILL.md` (định nghĩa đầy đủ ở §12.2):
`{skill_id, version, kind, status, trigger, variables[], steps[], completion_checks[], allowed_capabilities[]}`

- Chỉ `status = validated`. Không chứa `provenance`, `permission_scope`, `lock_keys`, đường dẫn máy.
- `allowed_capabilities[]` suy ra từ `allowed_resources`, không khai báo tay.

### 8.7. `capabilities[]` — public view

Chỉ `{name, version, description, input_schema, output_schema, execution{effect, requires_confirmation, idempotency, timeout_ms, verification}}`.
**BẮT BUỘC**: `executor_binding` và `permission_scope` **không** được vào prompt.

### 8.8. `retrieved_memory[]`

`{memory_id, version, kind, scope, key, value, source_event_ids[], undo_available}`. Không đưa history/audit.

### 8.9. Thay đổi so với `root-step/1.0`

| # | Thay đổi | Lý do |
|---|---|---|
| 1 | `context_revision` → `task_revision` + thêm `snapshot_id` | C01 |
| 2 | `trigger.payload` | Q03 |
| 3 | `task.steps[]`, `task.revision` | C21, Q20 |
| 4 | `skills[]` | C04, D12 |
| 5 | `latest_message.asr` | Q08 |
| 6 | `observations[].observed_at/source_event_ids/resource` | Q12 |
| 7 | `facts[].source_revision/as_of` | Q15 |
| 8 | `acceptance_criteria` object có `criterion_id/required/verification` | Q05 |
| 9 | `policy` đóng đủ 5 field | Q09 |
| 10 | `evidence_refs` được phép trỏ `step_id` | C21 |

### 8.10. Ví dụ rút gọn

```json
{
  "schema_version": "root-step/1.1",
  "request_id": "req_007",
  "task_id": "task_12",
  "task_revision": 8,
  "snapshot_id": "snap_9a1c4e77b3d0",
  "trigger": { "type": "tool_result", "event_id": "evt_000124", "turn_id": null, "payload": {} },
  "policy": {
    "external_search_enabled": true,
    "cross_task_context": "explicit_reference_only",
    "auto_complete_enabled": true,
    "confirmation_required_effects": ["destructive", "external"],
    "max_parallel_calls": 1
  },
  "task": {
    "task_id": "task_12",
    "label": "Tác vụ 12 — đặt âm lượng",
    "goal": "Đặt âm lượng loa chính theo mức người dùng chọn.",
    "status": "READY",
    "revision": 8,
    "acceptance_criteria": [
      { "criterion_id": "c1", "text": "Âm lượng loa chính bằng 30%.", "required": true, "verification": "readback" }
    ],
    "facts": [
      { "key": "target_device", "value": "speaker_main", "source_ref": "obs_device", "source_revision": 3, "as_of": "2026-12-10T11:03:52.118Z" }
    ],
    "open_questions": [],
    "steps": [
      { "step_id": "task_12:step_07", "status": "SUCCEEDED", "capability": "audio.set_volume", "depends_on": [], "result_ref": "obs_volume_verified" }
    ],
    "pending_calls": []
  },
  "latest_message": null,
  "observations": [
    {
      "id": "obs_volume_verified",
      "source": "audio.set_volume",
      "source_event_ids": ["evt_000123", "evt_000124"],
      "observed_at": "2026-12-10T11:04:07.590Z",
      "revision": 8,
      "trust": "tool_output",
      "resource": { "key": "audio.output/speaker_main", "revision": 4 },
      "data": { "device_id": "speaker_main", "level_pct": 30, "verified": true }
    }
  ],
  "skills": [],
  "capabilities": [],
  "retrieved_memory": [],
  "recent_steps": [{ "event_id": "evt_000123", "step_id": "task_12:step_07", "type": "call_result" }],
  "budget": { "model_steps_remaining": 9, "tool_calls_remaining": 19, "context_tokens_remaining": 1_400 }
}
```

---

## 9. Contract 6 — RootStep Output / Decision (`root-decision/1.1`)

### 9.1. Envelope (đúng 6 field)

`schema_version`, `request_id`, `task_id`, `task_revision`, `decision`, `evidence_refs`.

### 9.2. Union `decision` (đúng một nhánh)

| `decision.type` | Payload bắt buộc |
|---|---|
| `ask_user` | `question{text, purpose, missing_fields[], choices[], allow_free_text, confirms?}` |
| `call_tools` | `{skill_id?, calls[]}` — `calls` không rỗng; `skill_id` tuỳ chọn, neo allowlist (§12.3 E2) |
| `report_blocked` | `reason_code, message, missing_capabilities[], missing_resources[]` |
| `finish` | `outcome ∈ {success, partial, failed}`, `message`, `criteria_results[{criterion_id, status, evidence_refs[]}]` |

### 9.3. `calls[]`

`{proposal_id, name, version, depends_on[], arguments{}, argument_sources{json_pointer → source}}`

`source` là union có discriminator:

| `kind` | Field | Dùng khi |
|---|---|---|
| `obs` | `ref` (observation_id), `pointer` | Giá trị lấy từ observation; `pointer` **tương đối với `data` của ref** |
| `msg_span` | `ref` (message_id), `quote` | Literal từ lời user; **Harness tự resolve offset**, model không sinh số |
| `fact` | `ref` (fact key), `pointer` | Giá trị từ `task.facts` |
| `capability_default` | `ref` (capability name) | Default khai báo trong schema |

### 9.4. Luật validation (BẮT BUỘC, theo thứ tự, dừng ở lỗi đầu tiên)

| ID | Luật | Mã lỗi |
|---|---|---|
| V1 | Schema envelope đóng, đủ 6 field, không field lạ | `schema_invalid` |
| V2 | 4 field định danh echo khớp input | `schema_invalid` |
| V3 | `decision.type` thuộc union, đúng payload | `schema_invalid` |
| V4 | `evidence_refs` ⊆ ref set của snapshot | `evidence_invalid` |
| V5 | `calls` không rỗng; `proposal_id` duy nhất | `schema_invalid` |
| V6 | `capability` đã đăng ký **và** version khớp snapshot | `unsupported_capability` |
| V7 | `arguments` pass `input_schema` (closed, required, bounds) | `argument_invalid` |
| V8 | Mọi argument bắt buộc có mặt, hoặc có default hợp lệ trong schema | `argument_invalid` |
| V9 | Mọi argument (trừ default) có entry trong `argument_sources` | `grounding_invalid` |
| V10 | `source.ref` tồn tại trong snapshot; `quote` khớp `text_raw`; pointer resolve được | `grounding_invalid` |
| V11 | `depends_on` tạo DAG, không cycle, không self-edge, target tồn tại | `schema_invalid` |
| V12 | Không call capability ngoài snapshot (kể cả đúng tên) | `unsupported_capability` |
| V13 | `ask_user.question.text` chứa `task.label` | `schema_invalid` |
| V14 | `purpose = confirmation` ⇒ có `confirms{}` và effect yêu cầu confirmation | `permission_denied` |
| V15 | `finish.criteria_results` phủ **đúng một lần** mọi `required` criterion | `schema_invalid` |
| V16 | `outcome = success` chỉ khi mọi `required` criterion `met` **và** mỗi `met` có ≥1 evidence ref hợp lệ | `unsupported_success` |
| V17 | Không có `state_after`, không có secret/tiêu chí ẩn trong input | `contract_version_mismatch` |
| V18 | Mọi `ask_user` có `missing_fields` trỏ tới argument thật của capability đang xét | `schema_invalid` |
| V19 | `call_tools.skill_id` (nếu có) phải tồn tại trong `skills[]` của snapshot | `schema_invalid` |
| V20 | Nếu có `skill_id`: mọi `calls[].name` ∈ `allowed_capabilities` của skill đó — chặn khi `skill_enforcement = strict`, cảnh báo khi `advisory` | `resource_not_allowed` |
| V21 | Call có `effect ≠ read` (write/external/destructive) **bắt buộc** có `call_tools.skill_id`; thiếu ⇒ từ chối. Call `read` được phép không cần `skill_id` | `skill_required` |

### 9.5. Xử lý vi phạm

**BẮT BUỘC**: vi phạm ⇒ ghi `decision_rejected`, **không** side effect.
Cho phép **đúng một** lượt sửa format (`repair_attempt = 1`) với `trigger.type = validation_error` và message cụ thể trong `trigger.payload.message`.
Vi phạm lần hai ⇒ task `FAILED` với `reason_code` tương ứng. **Không dùng `BLOCKED`** cho lỗi model/contract (giải quyết C05).

---

## 10. Contract 7 — Capability (`capability/1.0`)

| Field | Kiểu | Ghi chú |
|---|---|---|
| `name` | string | `namespace.verb_object` |
| `version` | semver | |
| `description` | string | Viết cho người đọc; nêu rõ khác biệt với tool gần nghĩa |
| `input_schema` / `output_schema` | JSON Schema | `additionalProperties: false` |
| `execution.effect` | enum | `read`, `write`, `destructive`, `external` |
| `execution.requires_confirmation` | boolean | Bắt buộc `true` với `destructive`/`external` |
| `execution.permission_scope` | string[] | Nội bộ, **không** vào prompt |
| `execution.resource_templates` | string[] | vd `audio.output/{device_id}` |
| `execution.idempotency` | enum | `none`, `keyed`, `natural` |
| `execution.timeout_ms` | integer | Bắt buộc |
| `execution.retry` | object | `{policy: none\|reconcile_before_retry\|safe_retry, max_attempts}` |
| `execution.cancellation` | enum | `before_dispatch`, `cooperative`, `none` |
| `execution.verification` | enum | `readback`, `output_assert`, `none` |
| `executor_binding` | object | Nội bộ, **không** vào prompt; trỏ `{resource_id, entrypoint}` (§12.5) |

**BẮT BUỘC**: capability có `effect ≠ read` và `verification = none` **không** được đăng ký. Lý do: không thể chứng minh hoàn tất (L3).

---

## 11. Contract 8 — Permission & confirmation (`policy/1.0`)

### 11.1. Bảng effect → policy

| effect | Tự động? | Confirmation | Ghi chú |
|---|---|---|---|
| `read` | ✅ | không | Phải idempotent |
| `write` | ✅ nếu `verification ≠ none` | nếu không verify được | |
| `destructive` | ❌ | **bắt buộc** | Token one-shot |
| `external` | ❌ | **bắt buộc** + `policy.external_search_enabled` | |

**Ghi chú (chốt 10/12/2026)**: nhóm skill `ops.*` (mở app/web) **không** cần confirmation — chúng là `effect = write` có verification; chỉ `destructive` và `external` mới cần.

### 11.2. Confirmation token

```
token = HMAC-SHA256(secret,
  task_id | capability | version | arguments_hash | question_version | expires_at)
```

| Luật | Nội dung |
|---|---|
| **P1** | Token **chỉ** dùng một lần; dùng xong ghi event `decision_committed` với `token_consumed = true`. |
| **P2** | `arguments_hash` = hash của `serialize_canonical(arguments)`. Đổi bất kỳ argument ⇒ huỷ token. |
| **P3** | `task_revision` đổi ⇒ huỷ token (giải quyết Q7). |
| **P4** | Token **không** cấp quyền cho capability chưa đăng ký và không nới `permission_scope`. |
| **P5** | `expires_at` MẶC ĐỊNH = tạo + 10 phút. |

### 11.3. Luồng confirmation (BẮT BUỘC)

1. Model trả `ask_user` với `purpose = confirmation` và `confirms{capability, version, arguments_hash}` (V14).
2. Harness ghi `pending_call{arguments, arguments_hash}` vào task và tạo token HMAC. **Model và user không nhận token.**
3. User trả lời; Router gắn câu trả lời vào `question_id`.
4. Nếu câu trả lời là **khẳng định** và cả `question.version`, `task_revision`, `arguments_hash` **chưa đổi** ⇒ Harness commit `call_queued` **không cần inference mới** (0 model step).
5. Nếu **phủ định** ⇒ `question_answered`, huỷ `pending_call`, task về `READY`.
6. Nếu bất kỳ thứ nào đã đổi ⇒ `permission_denied`, huỷ token, quay lại root với `trigger.type = validation_error`.

**Lý do có bước 4:** confirmation là quyết định tất định của user, không cần model suy luận lại. Bỏ bước này sẽ tốn thêm ~4–8 s cho một thao tác mà kết quả đã biết.

---

## 12. Contract 9 — Skill (nguồn chuẩn: `SKILL.md`)

### 12.1. Quan hệ tài liệu (BẮT BUỘC)

Skill **không** được định nghĩa trong tài liệu này. Nguồn chuẩn duy nhất là [SKILL.md](../SKILL.md) ở gốc dự án và từng file `skills/<skill_id>/SKILL.md`.

| Nội dung | Sở hữu |
|---|---|
| Định dạng `SKILL.md`, namespace NS1–NS8, quy tắc S1–S18, resource layer, pipeline compile, checklist thêm skill | **SKILL.md** |
| Projection `skills[]` vào prompt, enforcement allowlist, mã lỗi, test | **HARNESS.md** (mục này) |

**BẮT BUỘC**: `skill/1.0` **không còn là contract nguồn**. JSON chỉ là **artifact compile** (`skill.compiled.json`), không commit, không sửa tay, sinh từ Markdown.

### 12.2. Projection `skills[]` (đưa vào `root-step/1.1`)

`{skill_id, version, kind, status, trigger, variables[], steps[], completion_checks[], allowed_capabilities[]}`

`kind ∈ {executable, advisory}`; advisory có `steps = []`, `allowed_capabilities = []` (E9).

| Luật | Nội dung |
|---|---|
| **PJ1** | Chỉ skill `status = validated` được vào snapshot. |
| **PJ2** | `allowed_capabilities[]` **suy ra** từ `allowed_resources` (SKILL.md §5.4), **không** khai báo tay. |
| **PJ3** | **Không** đưa vào prompt: `allowed_resources` gốc, `permission_scope`, `lock_keys`, `data_sources`, `provenance`, đường dẫn file máy. |
| **PJ4** | `steps[]` là bản đã expand từ bảng `## Flow`, không phải văn bản Markdown thô. |
| **PJ5** | Skill `deprecated` không vào snapshot mới; task đã chạy với nó vẫn hoàn tất được (ghi `skill_version` trong step). |

### 12.3. Enforcement allowlist (E-rules)

S-rules (định dạng) nằm ở SKILL.md; dưới đây là luật **thực thi** của Harness.

| ID | Luật | Mã lỗi |
|---|---|---|
| **E1** | Mọi capability đã đăng ký **BẮT BUỘC** do ≥1 resource `active` cung cấp (`provides`). Capability không có resource ⇒ không được đăng ký. | `resource_not_allowed` |
| **E2** | Khi `decision.call_tools.skill_id` có mặt: **mọi** call trong batch phải có capability ∈ `allowed_capabilities` của skill đó. | `resource_not_allowed` |
| **E3** | `skill_id` phải tồn tại trong `skills[]` của snapshot; ngoài snapshot ⇒ từ chối. | `schema_invalid` |
| **E4** | `policy.skill_enforcement = strict` ⇒ chặn; `advisory` ⇒ ghi `resource_not_allowed` + cảnh báo nhưng vẫn dispatch. **MẶC ĐỊNH 2 tuần đầu: advisory.** | — |
| **E5** | Compile skill là **bước build**, không phải runtime. Runtime chỉ đọc `compiled`; hash compiled vào **registry snapshot** ⇒ `registry_version` (tách khỏi `model_version`, §3.5). | `skill_invalid` |
| **E6** | Skill **không** cấp quyền; mọi bước vẫn qua permission gate §11. | `permission_denied` |
| **E7** | Skill không gọi skill khác (không đệ quy). | `schema_invalid` |
| **E8** | `system.state.report` hoặc `skill_created` thiếu/không `validated` ⇒ Harness **không** được khởi động. | `skill_invalid` |
| **E9** | Skill `kind = advisory` không có Flow, không dispatch, không tiêu `tool_calls`; chỉ là hướng dẫn cho `decision.ask_user`/`finish`/`blocked`. | — |

### 12.4. Danh mục skill BẮT BUỘC (chốt)

| Namespace | `skill_id` | kind | Allowed resources (id; `path` khai trong SKILL.md) | Effect |
|---|---|---|---|---|
| `system.` | `system.audio.set_volume` | executable | `audio.device`, `audio.level` | write |
| `system.` | `system.state.report` | executable | `system.state`, `audio.device` | read |
| `system.` | `system.file.find_open` | executable | `files.search`, `files.open` | write |
| `system.` | `system.clipboard.summarize` | executable | `clipboard`, `text.transform` | write |
| `system.` | `system.proc.run_tests` | executable | `proc.run`, `files.index` | external |
| `ops.` | `ops.app.launch` | executable | `app.catalog`, `app.launcher`, `proc.status` | write |
| `ops.` | `ops.web.open_url` | executable | `browser.launch` | write |
| `research.` | `research.web.search` | executable | `web.search` | read |
| `research.` | `research.web.read` | executable | `web.fetch` | read |
| `research.` | `research.ask_user` | **advisory** | — | — |
| meta | `skill_created` | executable | `skill.compiler`, `skill.registry`, `files.write` | write |

Chi tiết flow, biến, completion check: SKILL.md §9. File `skills/<skill_id>/SKILL.md` **chưa được build** — chờ user review SKILL.md trước.

**BẮT BUỘC**: `system.state.report` **và** `skill_created` phải tồn tại và `validated`; thiếu ⇒ Harness không khởi động.

### 12.5. Resource layer (tóm tắt — chi tiết ở SKILL.md §6)

- `resources/<resource_id>/` là **thư mục code thực thi** dùng chung: `kind ∈ {action, data, model}` (sau này `model` cho model con).
- Manifest là **`resource.json`** (không phải Markdown), khai báo: `resource_id, path, version, kind, status, provides, requires, lock_keys, data_sources, permission_scope, network, cache, model_ref, owner`.
- `path` **BẮT BUỘC** tương đối gốc dự án (`resources/<id>/`); **cấm** đường dẫn tuyệt đối của máy user (SKILL.md §6.3 P1–P5).
- `capability.executor_binding` **BẮT BUỘC** trỏ tới `{resource_id, entrypoint}`, không phải đường dẫn tùy ý.
- **BẮT BUỘC**: resource không tự cấp quyền; `permission_scope` chỉ là khai báo, Harness quyết định (§11).

---

## 13. Contract 10 — Máy trạng thái call/step

Task có máy trạng thái riêng (CREATED, READY, RUNNING, WAITING_TOOL, WAITING_USER, BLOCKED, RECOVERING, COMPLETED, FAILED, CANCELLED) và **thêm `CANCELLING`** (transient, chờ reconcile — giải quyết C15).

Call/step (BẮT BUỘC, mới so với ARCH):

| Trạng thái | Nghĩa | Chuyển tiếp |
|---|---|---|
| `PROPOSED` | Model đề xuất, chưa commit | `REJECTED`, `QUEUED` |
| `QUEUED` | Đã commit, chờ khoá | `DISPATCHING`, `CANCELLED` |
| `DISPATCHING` | Đã ghi intent, chưa xác nhận gửi | `DISPATCHED`, `UNKNOWN` |
| `DISPATCHED` | Đã gửi, chưa có kết quả | `SUCCEEDED`, `FAILED`, `UNKNOWN`, `STOP_REQUESTED` |
| `STOP_REQUESTED` | Đã yêu cầu dừng, chưa xác nhận | `STOPPED`, `UNKNOWN` |
| `SUCCEEDED` | Có result + verification | terminal |
| `FAILED` | Lỗi xác định, không retry được | terminal |
| `STOPPED` | Dừng đã xác nhận | terminal |
| `CANCELLED` | Chưa từng dispatch | terminal |
| `SKIPPED` | Prerequisite fail | terminal |
| `UNKNOWN` | Không biết kết quả | `RECONCILING` |
| `RECONCILING` | Đang đối soát | `SUCCEEDED`, `FAILED`, `UNKNOWN` (dead-letter) |

**BẮT BUỘC**: `UNKNOWN` **không** được tự chuyển thành `FAILED` để retry. Chỉ `RECONCILING` mới được phép.

### 13.3. Response và TTS queue (giải quyết C10)

Ba đường phát, không trộn:

| Queue | Thứ tự | Luật |
|---|---|---|
| `question_tts` | FIFO | Không bị notification ngắt; chỉ **một** câu hỏi phát tại một thời điểm |
| `notification_tts` | gộp theo cửa sổ 5 s, ưu tiên **thấp hơn** question | Chỉ phát khi không có question đang `presented` và không đang thu âm |
| `acknowledgment` | phát ngay khi commit decision | Text do **template**, không do model; không phải notification, không vào journal |

| ID | Luật |
|---|---|
| **AR1** | Chống phát trùng bằng `notification_id`; mỗi task terminal đúng một notification. |
| **AR2** | TTS lỗi ⇒ giữ text, `delivered = false`, cho phát lại. Không mất kết quả task. |
| **AR3** | Không tự thu TTS thành lệnh; cần echo guard trước khi bật always-listening. |
| **AR4** | Gộp nhiều task xong được, nhưng **BẮT BUỘC** nêu kết quả từng task kèm label. |
| **AR5** | Acknowledgment không được chứa thông tin chưa xác minh (không nói "đã xong"). |

---

## 14. Contract 11 — Mã lỗi và ngân sách

### 14.1. Bảng mã lỗi (đóng)

| Mã | Nguồn | Retryable | Ghi chú |
|---|---|---|---|
| `schema_invalid` | Validator | ✅ 1 lượt sửa | |
| `argument_invalid` | Validator | ✅ 1 lượt sửa | |
| `grounding_invalid` | Validator | ✅ 1 lượt sửa | |
| `evidence_invalid` | Validator | ✅ 1 lượt sửa | |
| `unsupported_capability` | Validator | ❌ | |
| `unsupported_success` | Validator | ✅ 1 lượt sửa | |
| `stale_context` | Harness | ✅ (snapshot mới) | |
| `context_overflow` | Context Builder | ❌ (giảm scope) | |
| `permission_denied` | Permission gate | ❌ | |
| `budget_exhausted` | Harness | ❌ | Cần `budget_granted` |
| `loop_detected` | Harness | ❌ | |
| `tool_timeout` | Scheduler | theo `retry.policy` | |
| `tool_failed` | Executor | theo `retry.policy` | |
| `unknown_side_effect` | Recovery | ❌ | Hỏi user hoặc BLOCKED |
| `model_timeout` | Harness | ✅ 1 lần | |
| `contract_version_mismatch` | Validator | ❌ | |
| `resource_not_allowed` | Skill enforcement | ❌ (strict) | Capability ngoài allowlist của skill |
| `skill_invalid` | Compiler/Registry | ❌ | SKILL.md lỗi, hash lệch, hoặc thiếu `system.state.report`/`skill_created` |
| `skill_required` | Validator | ✅ 1 lượt sửa | Call `effect ≠ read` mà thiếu `skill_id` (V21) |
| `registry_version_mismatch` | Harness | ❌ | Registry đổi giữa inference hoặc lệch manifest |
| `model_version_mismatch` | Harness | ❌ | Không resume |
| `turn_empty` | Intake | ❌ | |

### 14.2. Ngân sách

**BẮT BUỘC**: ngân sách tính theo **task lifetime**, không theo request.

| Tham số | MẶC ĐỊNH | Ghi chú |
|---|---|---|
| `model_steps` | 12 | Mỗi inference tính 1; lượt sửa format tính 1; auto-complete tiết kiệm 1 |
| `tool_calls` | 20 | |
| `research` (sub-limit) | 1 search + 3 fetch, ≤ 600 KB | **Con của** `tool_calls`, không cộng dồn; vượt ⇒ `budget_exhausted` |
| Cấp thêm | chỉ qua event `budget_granted` | Có `reason`, `granted_by` |
| `WAITING_USER` | không tiêu thụ | |

**BẮT BUỘC**: nhận diện vòng lặp bằng `(capability, serialize_canonical(arguments), observation.revision)`. Lặp 2 lần không có observation mới ⇒ `loop_detected` ⇒ `BLOCKED` kèm lý do.

---

## 15. Commit protocol và outbox

```python
# BẮT BUỘC: đây là cửa ghi duy nhất.
def commit(task_id, event):
    with store.transaction(task_id) as cur:          # single writer / task
        e = stamp(event, cur.task_revision + 1 if event.is_task_affecting else None)
        journal.append(e)                             # append-only
        if event.is_task_affecting:
            cur.task_revision = e.revision_after
        apply_effects(cur, e)
        return e

def advance(task_id, trigger):
    snap = context.build_snapshot(task_id)            # persist + snapshot_id
    validate_input(snap)
    proposal = root.predict(serialize_prompt(snap))    # KHÔNG giữ lock
    validate_output(proposal, snap)                    # §9.4
    with store.transaction(task_id) as cur:
        if stale(cur, snap):                           # §5 R5
            enqueue_fresh_snapshot(task_id); return
        checked = permission_gate(proposal, cur)       # §11
        commit(task_id, decision_committed(checked))
        outbox.enqueue_dispatch_intents(checked)       # §16
    scheduler.wake()

def outbox_worker():
    for intent in outbox.due():
        with lease(intent.resource_keys, ttl=30s, epoch=owner_epoch):  # lease §18
            if not revalidate(intent):                 # resource revision, permission, task status
                outbox.mark(intent, "skipped"); continue
            outbox.mark_dispatching(intent)            # TRƯỚC khi gửi
            try:
                result = executor.call(intent)
            except TransportError:
                outbox.mark(intent, "unknown"); continue
            commit(intent.task_id, call_result(intent, result))     # +1
            commit(intent.task_id, observation_recorded(...))      # +2
```

**BẮT BUỘC** (L2): `call_dispatched` phải được ghi **sau** khi gửi thật; `dispatch_intent` ghi **trước**. Crash giữa hai bước ⇒ `UNKNOWN`.

---

## 16. Recovery

| Bước | Hành động |
|---|---|
| 1 | Đọc journal, tìm call ở `DISPATCHING`/`DISPATCHED`/`STOP_REQUESTED` |
| 2 | Với mỗi call: đọc job ID, readback state, hoặc query executor → phân loại `succeeded \| failed \| still_running \| unknown` |
| 3 | Ghi `call_reconciled` với evidence; **không** sửa event cũ |
| 4 | Task → `RECOVERING` → `READY`/`BLOCKED`/terminal |
| 5 | `unknown` và không có cách đối soát ⇒ hỏi user hoặc `BLOCKED`; ghi dead-letter sau 3 lần |

**BẮT BUỘC**: không retry mù `destructive`/`external`. Chỉ retry khi `retry.policy = safe_retry` **hoặc** đã `reconcile` xác nhận chưa xảy ra.

---

## 17. Auto-complete (D11)

Harness được phép tự commit `COMPLETED` **chỉ khi** tất cả điều kiện sau đúng:

| ID | Điều kiện |
|---|---|
| **AC1** | Mọi `criterion` có `required = true` có `status = met` |
| **AC2** | Mỗi `met` có ≥1 `evidence_ref` trỏ observation `trust ∈ {tool_output, local_state}` đã `verified` |
| **AC3** | Không còn call/step ở trạng thái không terminal |
| **AC4** | Không còn question mở (mọi loại) |
| **AC5** | `policy.auto_complete_enabled = true` |

Ghi event `task_completed_by_harness` với `payload.completion_source = "harness_auto"`. Khi model tự `finish`, dùng `"model_finish"`.

**BẮT BUỘC**: notification phải giống nhau ở hai đường (cùng outcome, cùng message format). Metric báo tỷ lệ `harness_auto`/`model_finish`.

Nếu bất kỳ AC nào sai ⇒ **không** auto-complete; model vẫn phải `finish` hoặc `report_blocked` (giữ phân phối train — xem RoadToDistillation §14).

---

## 18. Đồng thời và khoá

| Cơ chế | Luật |
|---|---|
| **Single writer / task** | Mọi event của một task đi qua một mailbox tuần tự (D01 ở tầng này) |
| **Root worker** | Đúng **1** inference toàn cục, công bằng giữa task (chống starvation: task chờ lâu nhất được ưu tiên khi cùng ready) |
| **Control lane** | `cancel`, `permission`, `recovery` xử lý **trước** work lane; không xếp sau tool |
| **Lock order** | Sắp xếp `resource_key` theo code point; luôn lấy theo thứ tự này |
| **Unknown scope** | Khoá bảo thủ (khoá toàn bộ namespace) |
| **Lease** | `ttl = 30s`, gia hạn mỗi 10s, có `owner_epoch`; process chết ⇒ lease hết hạn, epoch mới được lấy |
| **Idempotency key** | `{task_id}/{step_id}/{capability}/{attempt}`; giữ nguyên qua retry transport; đổi arguments ⇒ key mới |

---

## 19. Test bắt buộc

| ID | Test | Liên quan |
|---|---|---|
| T01 | Input/output sai schema không dispatch | L1, V1–V3 |
| T02 | Trả lời thiếu explicit target không sửa task nào | RT2, RT3 |
| T03 | Revision đơn điệu, không nhảy cách, snapshot bất biến (property-based) | R1–R6 |
| T04 | Task A chờ user không chặn task B rõ | D02 |
| T05 | Hai task cùng resource không chạy đồng thời; khác resource chạy song song | §18 |
| T06 | Output từ snapshot cũ bị `stale_context` | R5 |
| T07 | Capability ngoài snapshot bị chặn dù đúng tên | V6, V12 |
| T08 | Argument không có source bị chặn | V9 |
| T09 | Confirmation token: dùng lại bị từ chối; đổi argument bị huỷ; revision đổi bị huỷ | P1–P5 |
| T10 | Crash sau `dispatch_intent`, trước `call_dispatched` ⇒ `UNKNOWN`, không side effect lặp | L2, §16 |
| T11 | Duplicate tool result không tạo side effect thứ hai | §15 |
| T12 | Tool timeout + unknown ⇒ reconcile, không retry mù | §16 |
| T13 | Cancel trước dispatch ⇒ `CANCELLED`; cancel sau dispatch ⇒ `STOP_REQUESTED`, báo "đã yêu cầu dừng" | C15 |
| T14 | Trả lời cho question `version` cũ bị từ chối, tạo question mới | Q5 |
| T15 | Task hoàn tất vẫn tham chiếu được đến hết phiên; sửa ⇒ task mới có `derived_from_task_id` | D07 |
| T16 | Undo memory ngừng áp dụng version đã thu hồi; không tuyên bố undo OS | D06 |
| T17 | TTS question/result luôn gắn task; không tự thu TTS thành lệnh | D09 |
| T18 | Context quá lớn: cắt theo cấu trúc, không truncate JSON/schema/criteria | V18, §8 |
| T19 | `finish` success thiếu evidence ⇒ `unsupported_success` | V16 |
| T20 | Auto-complete: thiếu 1 AC ⇒ không auto-complete; đủ ⇒ `harness_auto` | AC1–AC5 |
| T21 | Routing question không chiếm slot business, không gọi root | RT5, Q4 |
| T22 | `skills[]` chỉ chứa `validated` và đúng projection | §8.6, PJ1–PJ3 |
| T23 | Skill gọi capability ngoài `allowed_capabilities` ⇒ `resource_not_allowed` (strict) / cảnh báo (advisory) | E2, V20 |
| T24 | SKILL.md lỗi compile ⇒ `skill_invalid`; thiếu `system.state.report` hoặc `skill_created` ⇒ Harness không khởi động | E5, E8 |
| T25 | Capability không có resource `active` cung cấp ⇒ không đăng ký được | E1 |
| T26 | Hash `skill.compiled.json` khớp registry snapshot; lệch ⇒ `skill_invalid` | E5 |
| T27 | Call `effect ≠ read` mà thiếu `skill_id` ⇒ `skill_required`; call `read` không cần | V21 |
| T28 | Đổi một `SKILL.md` ⇒ `registry_version` đổi, `model_version` **không** đổi | §3.5 |
| T29 | Vượt sub-limit research ⇒ `budget_exhausted`, `tool_calls` chung vẫn còn | §14.2 |

---

## 20. Triển khai

### 20.1. Module

```
runtime/
  eventlog.py      journal append-only, event schema, revision counter
  tasks.py         task store, transaction, commit() — cửa ghi duy nhất
  router.py        explicit binding, routing buffer, routing_question
  questions.py     business/confirmation/routing question, version
  snapshot.py      context builder, token budget, persist + snapshot_id
  validate.py      V1–V21, criteria, evidence
  resolve.py       grounding: resolve quote → offset, pointer, đơn vị
  permissions.py   effect → policy, HMAC token
  skills.py        compile/load SKILL.md → compiled, project skills[], allowlist
  resources.py     load resource.json, map resource → capability, kiểm requires/lock_keys/path
  scheduler.py     DAG, lease locks, outbox, retry
  recovery.py      reconcile, dead-letter
  memory.py        version, undo, candidate
  responses.py     acknowledgment template, notification + TTS queue
  audio.py         capture, VAD, endpointing
  harness.py       event loop, orchestrate — không chứa business logic
```

### 20.2. Thứ tự build (mỗi bước kết thúc bằng test pass, dùng fake root)

| Bước | Nội dung | Test phải pass | Ước lượng |
|---|---|---|---|
| P1a | eventlog + tasks + commit + router + questions | T02, T03, T14, T21 | ~1,5 tuần |
| P1b | snapshot (persist) + validate + resolve | T01, T07, T08, T18, T22 | ~2 tuần |
| P1c | scheduler + lease + outbox + idempotency | T05, T10, T11 | ~2 tuần |
| P1d | recovery + cancel + budget + model version | T06, T12, T13 | ~1,5 tuần |
| P1e | permissions + skills + memory + responses + auto-complete | T04, T09, T15–T17, T19, T20 | ~2 tuần |

Sau P1e mới tải model (P2/PD phase). Mọi lỗi đo được sau đó là lỗi model, không phải lỗi Harness.

---

## 21. Hướng cải thiện sau MVP

| ID | Cải thiện | Điều kiện vào | Ghi chú |
|---|---|---|---|
| F1 | Chạy task song song thật (D05 đầy đủ) | T05 pass + 2 tuần chạy ổn định | Chỉ đổi `max_parallel_calls`; contract không đổi |
| F2 | Memory auto-learn áp dụng (không chỉ candidate) | ≥ 200 correction có nhãn, precision ≥ 95% trên candidate | Cần UI undo trước |
| F3 | Skill tự soạn từ trace (`draft` → review → `validated`) | ≥ 50 trace lặp lại cùng quy trình | Người duyệt vẫn bắt buộc (SK5) |
| F4 | Multi-user | Khi có yêu cầu thật | Schema đã có `user_id` |
| F5 | Executor phân tán (process/plugin riêng) | Khi 1 executor crash làm sập loop | Giữ nguyên outbox + lease |
| F6 | Observability: trace UI, replay từ `snapshot_id` | Sau P1e | `snapshot_id` đã đủ để replay |
| F7 | Rollout model có shadow/canary | Trước P6 | Ghi `model_version` mỗi request |
| F8 | Barge-in, wake-word, AEC | Có benchmark audio | Không đổi quy tắc task |
| F9 | Tối ưu prefix cache + KV quant theo profile | Khi `hardware_probe` có ≥3 profile | Liên quan trực tiếp latency |
| F10 | CI chạy T01–T22 trên mọi commit | Ngay từ P1a | Không có ngoại lệ |

**BẮT BUỘC**: không mở F-item nào khi T01–T22 chưa xanh.

---

## 22. Truy vết các xung đột đã đóng

| Xung đột cũ | Đóng ở đâu |
|---|---|
| C01 revision | §5 (R1–R6) |
| C02 router contract | §6 |
| C03 routing question | §7 (Q3, Q4) |
| C04 thiếu `skills[]` | §8.6, §12 (nguồn chuẩn: SKILL.md) |
| C05 `BLOCKED` lạm dụng | §9.5, §14.1 |
| C06 confirmation token | §11, §11.3 |
| C07 batch nhiều call | §5 R7 + đoạn "Batch `calls`" |
| C08 budget | §14.2 (task lifetime + `budget_granted`) |
| C09 `open_questions` | §8.4 (gồm cả `presented`), Q5 |
| C10 TTS FIFO vs ưu tiên | §13.3 |
| C11 nhiều question/task | Q1, Q2 |
| C12 một decision / nhiều nhánh | §5 R7 + `max_parallel_calls`; mỗi inference đúng một decision, nhánh độc lập là request riêng trên cùng `task_revision` |
| C13 pointer base | §9.3 (`kind = obs` ⇒ pointer tương đối với `data`) |
| C14 `volume_pct` | canonical state path: `audio.output.{device_id}.level_pct` |
| C15 thiếu `CANCELLING` | §13 |
| C16 finish bị từ chối | §8.3 `finish_rejected`, V16, §9.5 |
| C17 normalizer | §8.5 (`trust = derived`), `resolve.py` chạy **sau** proposal, trước dispatch |
| C18–C20 (citation `[S1]`, casing, `text_normalized`) | Ngoài phạm vi tài liệu này — thuộc chỉnh sửa văn bản của ARCHITETURE/RoadToTrainModel |
| C21 task thiếu steps | §8.4 `steps[]` |

**CHƯA CHỐT** (không thuộc phạm vi tài liệu này): chọn TTS engine, chọn ASR checkpoint, ngưỡng latency/accuracy sản phẩm, multi-user. Xem `DECISION-LOG-v1.1.md` O-02…O-10.
