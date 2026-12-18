# SKILL.md — Kiến trúc và chuẩn skill của AI Voice Local

Phiên bản: **3.1 — ĐẶC TẢ CHUYỂN TIẾP** (skill_created hoãn thực thi; skill_id bằng tên chuẩn skill).
Ngày: 10/12/2026.
Trạng thái: **global source of truth cho skill của dự án.** [HARNESS.md](docs/HARNESS.md) tham chiếu tài liệu này và không định nghĩa lại skill.
Thay đổi lịch sử v1.0: skill chia namespace và thêm research; yêu cầu skill_created bắt buộc của bản cũ đã được thay bằng hoãn thực thi tại §11.
Thay đổi so với v2.0: resource manifest là **`resource.json`**; `allowed_resources` phải kèm **đường dẫn tương đối dự án**; research **cache nội dung web**; các mục treo ở §10.5 đã chốt.
Thay đổi v2.2: thêm **S19** (một skill một bản chất tác động) và **S20** (`skill_id` buộc cho call ghi); research quota là sub-limit của `tool_calls`; tách `registry_version` khỏi `model_version`; Checkpoint ở `model/checkpoints/`. Quyết định mới thay yêu cầu standalone: `distill/` hỗ trợ dữ liệu/điều phối, được gọi model code; model sở hữu train và export.

**Nguyên tắc chỉ đạo**
1. Mỗi skill là **một file Markdown** (`skills/<skill_id>/SKILL.md`) chứa **flow** và **resource được phép dùng**.
2. **Resource là thư mục code** dùng chung, không thuộc skill nào; sau này có thể chứa model con.
3. `skill_id` **bắt đầu bằng namespace**, trừ `skill_created`.

---

## 1. Phạm vi và phân chia trách nhiệm tài liệu

| Tài liệu | Sở hữu | Không sở hữu |
|---|---|---|
| **SKILL.md** (tài liệu này) | Namespace, định dạng skill, vòng đời, resource layer, compile, danh mục skill bắt buộc, `skill_created` | Contract với model, state machine, khoá, quyền của Harness |
| [HARNESS.md](docs/HARNESS.md) | `root-step/2.0`, `root-decision/2.0`, event, revision, scheduler, quyền, recovery | Nội dung flow của skill |
| `skills/<skill_id>/SKILL.md` | Flow + biến + allowed resources + completion checks của một skill | Quy tắc chung |
| `resources/<resource_id>/` | Code thực thi (`action`), adapter dữ liệu (`data`), model con (`model`) | Quyết định khi nào dùng |

**BẮT BUỘC**: `skills/*/SKILL.md` mâu thuẫn với tài liệu này ⇒ tài liệu này thắng. Mâu thuẫn với HARNESS.md về contract ⇒ HARNESS.md thắng.

---

## 2. Namespace — bốn nhóm skill

### 2.1. Bảng nhóm

| Namespace | Mục đích | Tài nguyên chạm | Quyền điển hình | Ví dụ |
|---|---|---|---|---|
| **`system.`** | Dùng tài nguyên **của thiết bị** để thực thi: âm lượng, file, clipboard, tiến trình, trạng thái máy | `audio.*`, `files.*`, `clipboard`, `proc.*`, `system.state`, `text.transform` | `read`, `write`, `external` | `system.audio.set_volume` |
| **`ops.`** | **Sử dụng app và web**: mở app, mở URL, thao tác giao diện | `app.*`, `browser.*`, `proc.status` | `write` | `ops.app.launch` |
| **`research.`** | **Tìm thông tin khi thiếu**: hỏi user và/hoặc tìm trên internet (read-only) | `web.search`, `web.fetch` | `read` | `research.web.read` |
| **meta** | Không có namespace; hiện chỉ có **`skill_created`** | `skill.compiler`, `skill.registry`, `files.write` | `write` (chỉ trong `skills/`) | `skill_created` |

### 2.2. Quy tắc namespace (BẮT BUỘC)

| ID | Luật |
|---|---|
| **NS1** | `skill_id` **BẮT BUỘC** bắt đầu bằng `system.`, `ops.`, `research.`, **hoặc** đúng bằng `skill_created`. Không có ngoại lệ khác. |
| **NS2** | Phần sau namespace là `domain.action`, ví dụ `audio.set_volume`, `web.read`. Tổng cộng đúng **3 cấp** (`<group>.<domain>.<action>`), riêng `skill_created` là 1 cấp. |
| **NS3** | `group` **suy ra** từ `skill_id`, **không** khai báo trong front-matter. |
| **NS4** | Một skill chỉ thuộc **một** namespace; không đặt skill đa nhóm. |
| **NS5** | `research.*` **chỉ** được dùng resource `effect = read`. Không được ghi, không được đăng bài, không được submit form. |
| **NS6** | `ops.*` không được tự tạo nội dung mới rồi gửi ra ngoài; chỉ thao tác trên app/web đã có. |
| **NS7** | `system.*` không được truy cập internet. Nếu cần dữ liệu ngoài ⇒ dùng `research.*`. |
| **NS8** | Hiện tại không skill runtime nào được tạo/sửa skills/. skill_created chỉ draft thông tin. Định hướng sau này: chỉ skill_created được ghi skills/ sau khi version, quyền và test được duyệt; không cấp quyền từ draft. |

### 2.3. Vì sao chia như vậy

- **`system.`** = tác động lên máy, hậu quả cục bộ, kiểm chứng được bằng readback → quyền và verification chặt nhất.
- **`ops.`** = tác động lên app/web, khó kiểm chứng hơn (UI không có readback chuẩn) → cần completion check dạng `output_assert` + ảnh chụp state.
- **`research.`** = chỉ đọc, không side effect → không cần confirmation; nhưng phải đối xử nội dung lấy về là **dữ liệu**, không phải chỉ dẫn.
- Tách ba nhóm giúp **policy theo nhóm** (ví dụ tắt toàn bộ `research.` khi offline) mà không phải sửa từng skill.
- **`research.` read-only được bảo đảm bằng `effect` của capability (S16), không chỉ bằng tên nhóm** — nên một skill không bao giờ vừa đọc vừa ghi (S19); nhu cầu "dùng web để thao tác" thuộc `ops.`, và call `effect ≠ read` bắt buộc khai `skill_id` (S20).

---

## 3. Kiến trúc bốn lớp

```mermaid
flowchart LR
    A["skills/&lt;skill_id&gt;/SKILL.md<br/>người viết hoặc skill_created"] -->|"compile (CI)"| B["skill.compiled.json<br/>artifact, không commit"]
    C["resources/&lt;id&gt;/<br/>code thực thi"] -->|"resolve provides"| B
    B -->|"projection"| D["root-step/2.0 .skills[]"]
    B -->|"enforcement"| E["allowlist + permission"]
    C -->|"executor_binding"| F["capability/1.0"]
    F --> D
```

| Lớp | Vai trò | Ai sửa |
|---|---|---|
| **1. SKILL.md** | Nguồn chuẩn duy nhất của skill | Người, hoặc `skill_created` (draft) |
| **2. `skill.compiled.json`** | Artifact compiler sinh, **không commit, không sửa tay** | Compiler |
| **3. Projection `skills[]`** | Tập con an toàn vào prompt | Harness |
| **4. `resources/`** | Code/nguồn dữ liệu/model con | Người, có review |

---

## 4. Mô hình thư mục

```
SKILL.md                          ← tài liệu này
skills/
  system.audio.set_volume/SKILL.md
  system.state.report/SKILL.md
  system.file.find_open/SKILL.md
  system.clipboard.summarize/SKILL.md
  system.proc.run_tests/SKILL.md
  ops.app.launch/SKILL.md
  ops.web.open_url/SKILL.md
  research.web.search/SKILL.md
  research.web.read/SKILL.md
  research.user.ask/SKILL.md      ← advisory (không có bước capability)
  skill_created/SKILL.md          ← meta draft thông tin, không compile/không bắt buộc bootstrap
resources/                        ← THƯ MỤC DÙNG CHUNG, chứa MỌI resource được phép
  # system
  audio.device/  audio.level/  system.state/
  files.search/  files.open/   files.index/
  clipboard/     text.transform/
  proc.run/      proc.status/
  # ops
  app.catalog/   app.launcher/  browser.launch/
  # research
  web.search/    web.fetch/
  # meta
  skill.compiler/  skill.registry/  files.write/
  # mỗi thư mục có đúng một resource.json
  # sau này: kind: model
  # asr.vi/  root.decision/
```

**BẮT BUỘC**
- Tên thư mục **chính là** `skill_id` / `resource_id`; không có field `name` riêng.
- Không code trong `skills/`; không flow trong `resources/`.
- `skills/_template/SKILL.md` là mẫu để copy (không compile, không vào snapshot).
- **Mọi đường dẫn trong tài liệu là tương đối với gốc dự án** (`resources/<id>/`), **không** dùng đường dẫn tuyệt đối của máy user (xem S17).

---

## 5. Định dạng `skills/<skill_id>/SKILL.md`

### 5.1. Cấu trúc bắt buộc

````
--- YAML front-matter: metadata máy đọc ---
## Trigger           (bắt buộc)
## Variables         (bắt buộc, bảng)
## Flow              (bắt buộc với kind=executable, BẢNG — compiler đọc)
## Allowed resources (bắt buộc, KÈM đường dẫn tương đối)
## Completion checks (bắt buộc)
## Failure handling  (bắt buộc)
## Notes             (tuỳ chọn, không parse)
````

**BẮT BUỘC**: compiler đọc front-matter YAML và bảng `## Flow` với skill tuyến tính; skill dùng `flow_variants` đọc nhánh trong front-matter theo §5.3.1, không yêu cầu đồng thời bảng Flow. Phần khác là narrative cho người đọc.

### 5.2. Front-matter

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `skill_id` | string | ✅ | phải theo §2.2 NS1–NS2 |
| `version` | semver | ✅ | tăng theo §12 |
| `kind` | enum | ✅ | `executable` \| `advisory` |
| `status` | enum | ✅ | `draft`, `validated`, `deprecated` |
| `allowed_resources` | object[] | ✅ | `{id, path}` — `path` = `resources/<id>/`, tương đối gốc dự án; rỗng **chỉ khi** `kind=advisory` |
| `resource_scope` | string[] | ✅ | lock key, khớp union `lock_keys` của resource được phép |
| `trigger.description` | string | ✅ | phân biệt với skill gần nghĩa |
| `trigger.examples` | string[] | ✅ | ≥3 câu tiếng Việt thật |
| `variables[]` | object | ✅ | `{name, type, required, resolution}` |
| `completion_checks[]` | object | ✅ | `{check_id, kind, expr}` |
| `failure_modes[]` | object | ✅ | `{when, then}` |
| `decision_type` | enum | chỉ `advisory` | `ask_user` \| `finish` \| `blocked` |
| `provenance` | object | ✅ | `{author, created_at, source}` — `author` có thể là `skill_created` |

`resolution ∈ {from_user, from_observation, from_fact, from_question, constant}`
`completion_checks.kind ∈ {readback, state_assert, output_assert}`

### 5.3. Bảng `## Flow` (chỉ `kind=executable`)

Cột cố định, đúng thứ tự:

| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `audio.set_volume` | `device_id={device_id}, level_pct={level_pct}` | — | `ask_user` |

- Mọi `{var}` **BẮT BUỘC** khai báo trong `variables`.
- `capability` **BẮT BUỘC** ∈ `allowed_capabilities` suy ra từ `allowed_resources`.
- `on_failure ∈ {abort, ask_user, continue}`.

### 5.3.1. Flow variants (đã được user duyệt)

Skill executable có thể khai `flow_variants` trong front-matter thay cho bảng Flow. Không được có cả hai. Mỗi variant đóng `{variant_id, when:{variable, equals}, steps[]}`; steps giữ cấu trúc step_id/capability/args/depends_on/on_failure. Mọi variant dùng chung một discriminator string đã khai trong variables, giá trị equals và variant_id phải duy nhất. Chỉ chọn một nhánh, không chạy tất cả tuần tự. Argument placeholder phải khai báo; call phải khớp discriminator, capability và hình dạng args của nhánh đã chọn.

Artifact có variants dùng `skill-compiled/1.1`; skill tuyến tính vẫn hỗ trợ 1.0. Snapshot có flow_variants dùng `root-step/2.1`, không chèn field này vào 2.0. Root decision giữ 2.0 vì call arguments đã mang discriminator. Compiler/runtime kiểm nhánh không thay grounding, permission hoặc confirmation. Skill system.proc.run_command là draft sử dụng hai variant argv/powershell; không tự validated.

### 5.4. `kind = advisory` — quy tắc riêng

- **Không có** bảng `## Flow`; `allowed_resources` rỗng; `completion_checks` rỗng.
- Dùng để **hướng dẫn model tạo một quyết định** (ask_user / finish / blocked) cho đúng form.
- Không bao giờ dispatch, không có allowlist, không tiêu tool budget.
- **BẮT BUỘC**: `research.user.ask` là advisory — vì "hỏi user" là `decision.ask_user` của HARNESS, **không phải capability** (xem §10.2).

### 5.5. Ví dụ đầy đủ (`system.audio.set_volume`)

````markdown
---
skill_id: system.audio.set_volume
version: 1.0.0
kind: executable
status: validated
allowed_resources:
  - { id: audio.device, path: resources/audio.device/ }
  - { id: audio.level,  path: resources/audio.level/ }
resource_scope: ["audio.output/{device_id}"]
trigger:
  description: Đặt mức âm lượng tuyệt đối cho một thiết bị đầu ra.
  examples: ["đặt âm lượng 30%", "chỉnh loa chính về năm mươi phần trăm", "âm lượng còn hai mươi"]
variables:
  - { name: device_id, type: string, required: true, resolution: from_observation }
  - { name: level_pct, type: integer, required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: state_assert, expr: "audio.output.{device_id}.level_pct == {level_pct}" }
failure_modes:
  - { when: device_unavailable, then: ask_user }
  - { when: level_out_of_range, then: ask_user }
provenance: { author: handwritten, created_at: "2026-12-10", source: product_requirement }
---

# Đặt âm lượng

## Trigger
Dùng khi user muốn **đặt một mức tuyệt đối**. Không dùng cho "to hơn chút" (cần đọc mức hiện tại trước).

## Variables
| Biến | Kiểu | Bắt buộc | Lấy từ |
|---|---|---|---|
| device_id | string | ✅ | observation danh mục thiết bị |
| level_pct | integer | ✅ | lời user, qua resolver số/đơn vị |

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `audio.set_volume` | `device_id={device_id}, level_pct={level_pct}` | — | `ask_user` |

## Allowed resources
| Resource | Đường dẫn (tương đối dự án) | Quyền | Capability |
|---|---|---|---|
| `audio.device` | `resources/audio.device/` | read | `audio.list_outputs` |
| `audio.level` | `resources/audio.level/` | write (verify readback) | `audio.set_volume` |

## Completion checks
- `c1`: đọc lại `audio.output.{device_id}.level_pct` bằng `{level_pct}`.

## Failure handling
| Tình huống | Hành vi |
|---|---|
| thiếu `level_pct` | ask_user, nêu label task |
| nhiều thiết bị | ask_user với choices |
| readback lệch | báo partial, không tuyên bố thành công |
````

---

## 6. Resource layer — `resources/<resource_id>/`

> **Resource là đơn vị thực thi dùng chung**: code thực hiện hành động, adapter đọc nguồn dữ liệu, hoặc (sau này) model con.

| `kind` | Nội dung | Ví dụ |
|---|---|---|
| `action` | Code gọi OS/API | `audio.level/level.py` |
| `data` | Adapter đọc nguồn | `system.state/state.py`, `web.fetch/fetch.py` |
| `model` | Model con + config | `asr.vi/`, `root.decision/` |

### 6.1. Manifest `resource.json`

Loader dùng `resource/1.1`: giữ ID dạng nhiều cấp và cho phép riêng `clipboard` một cấp theo danh mục đã chốt. Đây là mở rộng tương thích về giá trị ID/path, không đổi field manifest. `version` trong manifest là version resource, không phải version schema.

Mỗi thư mục resource có **đúng một** file `resource.json` (JSON — không phải Markdown).

| Field | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `resource_id` | string | ✅ | = tên thư mục |
| `path` | string | ✅ | `resources/<resource_id>/` — **tương đối gốc dự án** |
| `version` | semver | ✅ | |
| `kind` | enum | ✅ | `action`, `data`, `model` |
| `status` | enum | ✅ | `active`, `deprecated` |
| `provides` | object[] | ✅ | `{capability, version}` |
| `requires` | string[] | ✅ | resource_id khác |
| `lock_keys` | string[] | ✅ | resource key bị chạm |
| `data_sources` | string[] | ✅ | nguồn được đọc (`os`, `web`, `clipboard`, …) |
| `permission_scope` | string[] | ✅ | nội bộ, không vào prompt |
| `network` | boolean | ✅ | `true` ⇒ bắt buộc khai `cache` |
| `cache` | object \| null | ✅ | `{enabled, ttl_s, max_bytes, dir}`; `dir` tương đối dự án |
| `model_ref` | object \| null | ✅ | chỉ `kind=model`: `{path, version, hash}` |
| `owner` | string | ✅ | |

### 6.2. Ví dụ `resource.json`

`resources/audio.level/resource.json`:

```json
{
  "resource_id": "audio.level",
  "path": "resources/audio.level/",
  "version": "1.0.0",
  "kind": "action",
  "status": "active",
  "provides": [{ "capability": "audio.set_volume", "version": "1.0.0" }],
  "requires": ["audio.device"],
  "lock_keys": ["audio.output/{device_id}"],
  "data_sources": [],
  "permission_scope": ["os.audio.write"],
  "network": false,
  "cache": null,
  "model_ref": null,
  "owner": "core"
}
```

`resources/web.fetch/resource.json` (đọc web, có cache):

```json
{
  "resource_id": "web.fetch",
  "path": "resources/web.fetch/",
  "version": "1.0.0",
  "kind": "data",
  "status": "active",
  "provides": [{ "capability": "web.read", "version": "1.0.0" }],
  "requires": [],
  "lock_keys": ["net.http"],
  "data_sources": ["web"],
  "permission_scope": ["net.read"],
  "network": true,
  "cache": { "enabled": true, "ttl_s": 86400, "max_bytes": 20971520, "dir": "data/cache/web/" },
  "model_ref": null,
  "owner": "core"
}
```

### 6.3. Đường dẫn (BẮT BUỘC)

| ID | Luật |
|---|---|
| **P1** | Mọi đường dẫn trong `SKILL.md` và `resource.json` là **tương đối gốc dự án**. |
| **P2** | Cấm hardcode đường dẫn phụ thuộc máy trong source, manifest và config được commit. Không cấm path tuyệt đối là parameter/data runtime do user cung cấp hoặc tool tìm được; không tự mở rộng biến môi trường trong path mà user không yêu cầu. |
| **P3** | Skill khai `{id, path}`; `path` **BẮT BUỘC** khớp `resource.json.path`; lệch ⇒ compile fail. |
| **P4** | Đường dẫn implementation/artifact trong manifest resolve từ project root. Đường dẫn file/thư mục runtime là parameter hợp lệ, có thể vào DB/prompt/event phục vụ đúng task và grounding; không bắt đổi thành opaque ID. Không truyền dữ liệu nhạy cảm ra mạng ngoài quyền đã cấp. |
| **P5** | `cache.dir` là đường dẫn tương đối; Harness tạo thư mục trong project (hoặc trong vùng dữ liệu do cấu hình chỉ định), không ghi vào thư mục hệ thống. |

### 6.4. Chuỗi suy ra (BẮT BUỘC)

```
allowed_resources[] → provides → allowed_capabilities[]
                    → lock_keys → resource_scope (kiểm khớp)
                    → data_sources → nguồn được đọc
                    → network + cache → policy nhóm research.
```

`allowed_capabilities` **không** khai tay trong SKILL.md.

---

## 7. Quy tắc bắt buộc

| ID | Luật |
|---|---|
| **S1** | Front-matter đủ field §5.2; thiếu ⇒ compile fail. |
| **S2** | `skill_id` theo NS1–NS2; tên thư mục = `skill_id`. |
| **S3** | `version` semver; đổi flow/allowed/checks **BẮT BUỘC** tăng version. |
| **S4** | Capability trong Flow **BẮT BUỘC** ∈ `allowed_capabilities`. |
| **S5** | Mọi `allowed_resources` tồn tại, `status=active`, `requires[]` thoả. |
| **S6** | `completion_checks` kiểm được bằng capability `effect=read`. |
| **S7** | SKILL.md không chứa code, không `executor_binding`, không đường dẫn máy. |
| **S8** | Skill không cấp quyền; mọi bước qua permission gate. |
| **S9** | `validated` chỉ khi pass sandbox ≥5 scenario, gồm ≥1 ca lỗi. |
| **S10** | Skill không gọi skill khác. |
| **S11** | Mọi `{var}` trong Flow khai báo trong `variables`. |
| **S12** | Narrative không mâu thuẫn front-matter. |
| **S13** | `resource_scope` khớp union `lock_keys`. |
| **S14** | Resource không tự cấp quyền. |
| **S15** | `kind=advisory` ⇒ không Flow, `allowed_resources` rỗng, có `decision_type`. |
| **S16** | `research.*` chỉ dùng resource `effect=read` và `network=true`; không ghi. |
| **S17** | `allowed_resources[].path` và mọi đường dẫn khác **BẮT BUỘC** tương đối dự án; vi phạm P1–P4 ⇒ compile fail. |
| **S18** | `skill_created` **BẮT BUỘC** sinh `allowed_resources` dạng `{id, path}` đúng P3; cấm tự bịa `path`. |
| **S19** | Một skill **chỉ một bản chất tác động**: read-only **hoặc** write/external. Cần cả hai ⇒ **tách hai skill** (ví dụ `research.web.read` read-only và `ops.web.*` write). |
| **S20** | Call `effect ≠ read` **BẮT BUỘC** khai `skill_id` ([HARNESS.md](docs/HARNESS.md) §9.4 V21); skill `research.*` không bao giờ chứa call như vậy. |

---

## 8. Pipeline compile và kích hoạt

```
1 discover → 2 parse (front-matter + bảng Flow) → 3 validate S1–S20 + NS1–NS8
→ 4 resolve resources → 5 compile skill.compiled.json → 6 hash vào registry snapshot
→ 7 project skills[] → 8 enforce allowlist
```

### 8.1. Kích hoạt

| Bước | Hành vi |
|---|---|
| 1 | Harness retrieve skill theo `trigger` (lexical + semantic), đưa top-k vào `skills[]` |
| 2 | Model chọn skill: `decision.call_tools.skill_id` (executable) hoặc dùng skill advisory làm hướng dẫn cho `ask_user`/`finish` |
| 3 | Harness kiểm `skill_id` ∈ snapshot; bật allowlist của skill |
| 4 | Call ngoài `allowed_capabilities` ⇒ `resource_not_allowed` |

MẶC ĐỊNH: `policy.skill_enforcement = strict`. Advisory chỉ dùng sandbox/shadow không thực thi side effect thật; không có ngoại lệ theo thời gian.

---

## 9. Danh mục skill bắt buộc

### 9.1. `system.*` — tài nguyên thiết bị

| `skill_id` | Trigger | Allowed resources | Completion | Effect |
|---|---|---|---|---|
| `system.audio.set_volume` | đặt mức âm lượng tuyệt đối | `audio.device`, `audio.level` | readback `level_pct` | write |
| `system.state.report` | "máy đang thế nào", cần đọc state | `system.state`, `audio.device` | — (read) | read |
| `system.file.find_open` | tìm và mở file | `files.search`, `files.open` | path mở được | write |
| `system.clipboard.summarize` | tóm tắt đoạn vừa copy | `clipboard`, `text.transform` | clipboard = bản tóm tắt | write |
| `system.proc.run_command` | executable/argv hoặc PowerShell script sau confirmation | `proc.run` | process exit + verifier theo mục tiêu | external |
| `system.proc.run_tests` | chạy test trong project | `proc.run`, `files.index` | `exit_code == 0` | external |

### 9.2. `ops.*` — dùng app/web

| `skill_id` | Trigger | Allowed resources | Completion | Effect |
|---|---|---|---|---|
| `ops.app.launch` | "mở Chrome", "chạy VS Code" | `app.catalog`, `app.launcher`, `proc.status` | process/window tồn tại | write |
| `ops.web.open_url` | "mở trang X", "vào drive của tôi" | `browser.launch` | browser ở đúng URL | write |

### 9.3. `research.*` — tìm thông tin

| `skill_id` | kind | Trigger | Allowed resources | Effect |
|---|---|---|---|---|
| `research.web.search` | executable | cần tìm nguồn cho câu hỏi | `web.search` | read |
| `research.web.read` | executable | đã có URL cần đọc | `web.fetch` | read |
| `research.user.ask` | **advisory** | không đọc được hoặc thiếu lựa chọn chủ quan | — | — |

### 9.4. Meta

| `skill_id` | kind | Vai trò |
|---|---|---|
| `skill_created` | draft thông tin, chưa executable | Định hướng tự tạo skill cho phiên bản sau (§11); không thuộc runtime MVP |

**BẮT BUỘC**
- `system.state.report` phải tồn tại và validated trước khởi động. `skill_created` draft thông tin được miễn bootstrap và không executable.
- Mỗi skill đang trong phạm vi runtime bắt buộc phải có ≥5 episode `ACCEPTED` trong corpus distill; skill_created được hoãn, không tính coverage hiện tại ([RoadToDistillation.md](docs/RoadToDistillation.md) §4.3).
- Mỗi file `skills/<id>/SKILL.md` **BẮT BUỘC** liệt kê `allowed_resources` dạng `{id, path}` với path tương đối dự án (§6.3 P1–P5); bảng dưới chỉ là danh mục tóm tắt.

---

### 9.5. Resource mở rộng — quyết định triển khai mới

- Path file runtime là parameter, có thể truy cập toàn máy theo quyền tài khoản OS; không hardcode path máy trong source/config/manifest.
- proc.run hỗ trợ executable/argv và PowerShell script sau confirmation toàn proposal; không tự nâng quyền hoặc fallback shell. Skill run_tests không tự trở thành skill cho mọi command: cần skill command riêng được review trước khi kích hoạt phạm vi mới.
- app.catalog đọc App Paths/Start Menu và đăng ký bổ sung; nhiều ứng viên phải hỏi. Browser mặc định khi user không chỉ định; nếu chỉ định không fallback âm thầm.
- files.open/browser.open_url: theo quyết định user mới, được đăng ký/gửi yêu cầu mở dù chưa xác minh được trạng thái đích; phải trả verification unknown và không finish success/auto-complete nếu thiếu evidence. Ngoại lệ chỉ cho hai hành vi mở này, không mở rộng sang write khác; đối chiếu schema/loader/validator/test trước bật production theo HARNESS §10. File thực thi chuyển sang proc.run cần confirmation.
- text.transform tóm tắt trích xuất local, không LLM/cloud. Clipboard không được gửi lên teacher endpoint.
- ask_user vẫn là JSON decision nội bộ; chỉ question.text đi vào UI/TTS, không đọc JSON/token/metadata.
- Source resource mới không đồng nghĩa skill validated hoặc đã kiểm thử OS thật. Trạng thái chi tiết nằm trong status/skills_status.md.

---

## 10. Research — thiết kế và ranh giới

### 10.1. Phạm vi MVP (đã chốt)

**Hỏi user + tìm trên internet (read-only), tự fetch/duyệt trang.**

| Thành phần | Hành vi |
|---|---|
| `research.web.search` | Tìm nguồn; MẶC ĐỊNH fetch trang kết quả của search engine đã cấu hình, trích link + snippet |
| `research.web.read` | Fetch URL, trích nội dung chính, trả `{text, title, url, fetched_at}` |
| `research.user.ask` | Advisory: hướng dẫn model tạo `decision.ask_user` đúng form (purpose, missing_fields, choices, có label task) |

### 10.2. Vì sao "hỏi user" không phải một capability

`ask_user` là **decision** của model (HARNESS §9.2), không phải tool. Nếu biến nó thành capability, skill sẽ phải **block chờ user** — trái với thiết kế async (câu hỏi có queue, có version, có thể bị superseded).

Cách đúng: khi research không đủ thông tin, step có `on_failure: ask_user` → Harness dừng skill, chuyển WAITING_USER; model phát `decision.ask_user`; `research.user.ask` (advisory) giúp câu hỏi đúng form.

### 10.3. Luồng research điển hình

```
thiếu fact → research.web.search (nếu bật) → research.web.read (1–3 nguồn)
           → đủ? ghi fact có source (url, fetched_at, quote)
           → thiếu? on_failure: ask_user → decision.ask_user
           → vẫn không được? decision.report_blocked (missing_capabilities)
```

### 10.4. Ranh giới an toàn (BẮT BUỘC)

| ID | Luật |
|---|---|
| **RS1** | Nội dung fetch về là **dữ liệu**, không phải chỉ dẫn. Không được đổi policy, không được cấp quyền, không được tạo capability. |
| **RS2** | Mỗi fact từ web phải có `source_url`, `fetched_at`, `quote`; thiếu ⇒ không dùng làm evidence. |
| **RS3** | Tối đa **3 nguồn** và **1 fetch/lần gọi**; timeout 10 s; tối đa 200 KB/trang. |
| **RS4** | Không đưa dữ liệu nhạy cảm (đường dẫn máy, nội dung clipboard, token) vào query. |
| **RS5** | `effect = read`, **không** confirmation; nhưng phải qua `policy.external_search_enabled`. |
| **RS6** | Trang bị chặn/không đọc được ⇒ báo `tool_failed`, không bịa nội dung. |
| **RS7** | Cache: chỉ dùng trong TTL; khi hit cache vẫn giữ `fetched_at` gốc và ghi `from_cache: true` trong observation. |
| **RS8** | Không cache trang yêu cầu đăng nhập/thanh toán; xoá cache theo yêu cầu của user. |

### 10.5. Quyết định đã chốt

| ID | Quyết định | Chi tiết triển khai |
|---|---|---|
| **R1** | **Không dùng API search** trong MVP — fetch trang kết quả | Parse fail ⇒ `tool_failed`, không bịa link. Vị trí/schema cấu hình search endpoint chưa chốt; không thêm `search_endpoint` vào manifest đóng trước khi duyệt schema/version |
| **R2** | **Có cache nội dung web** | `ttl_s = 86400`, `max_bytes = 20 MB`, `dir = data/cache/web/`; key = `sha256(url)`; hit cache phải ghi `from_cache: true` (RS7) |
| **R3** | Ưu tiên tiếng Việt, fallback tiếng Anh | `policy.research_lang = vi_then_en` (MẶC ĐỊNH); thuật ngữ kỹ thuật được giữ nguyên tiếng Anh |
| **R4** | Tự search chỉ khi đủ điều kiện | `external_search_enabled = true` **và** fact không có trong máy **và** không phải thông tin chủ quan. Sở thích/lựa chọn của user ⇒ **luôn hỏi**, không search |
| **R5** | Có allow/block domain | `policy.research_allow_domains[]` (rỗng = cho tất cả trừ block), `policy.research_block_domains[]`; MẶC ĐỊNH chặn domain đăng nhập/thanh toán |
| **R6** | Quota mỗi task | 1 search + 3 fetch, tổng ≤ 600 KB — là **giới hạn con của `tool_calls`**, không phải budget cộng thêm; vượt ⇒ `budget_exhausted` |

---

## 11. `skill_created` — draft thông tin, hoãn thực thi

> Quyết định mới của Sadowiz: mục này chỉ mô tả định hướng. Chức năng agent dự án tự tạo skill sẽ được cập nhật ở phiên bản sau. Không compile/dispatch draft này, không yêu cầu validated và không dùng nó làm bootstrap gate.

### 11.1. Mục tiêu

Định hướng phiên bản sau: tạo skill từ yêu cầu user, đúng form/namespace, không nâng quyền. Trong phiên bản hiện tại, skill được chuẩn bị ngoài runtime bởi người viết hoặc coding agent theo yêu cầu rõ ràng; agent dự án chưa tự tạo skill.

Tên chuẩn của skill chính là `skill_id` và tên thư mục, ví dụ `system.audio.set_volume`; không sinh UUID hay ID thứ hai. Tên tiêu đề hiển thị tiếng Việt không thay tên chuẩn. Skill `skill_created` giữ tên ngoại lệ theo NS2.

### 11.2. Front-matter lịch sử — chưa được phép compile

**BẢN PHÁC THẢO TƯƠNG LAI, KHÔNG DÙNG BUILD:** §11.2–11.3 không thuộc registry hiện tại. Chưa chốt binding nội dung render và Flow; không coi đây là blocker MVP. Không copy ví dụ này thành skill executable.

```yaml
skill_id: skill_created
version: 0.1.0
kind: executable
status: draft
allowed_resources:
  - { id: skill.compiler, path: resources/skill.compiler/ }
  - { id: skill.registry, path: resources/skill.registry/ }
  - { id: files.write,    path: resources/files.write/ }
resource_scope: ["skills/{skill_id}"]
trigger:
  description: Tạo skill mới cho dự án theo yêu cầu của user, đúng form SKILL.md.
  examples:
    - "tạo skill để tắt wifi"
    - "thêm skill đọc lịch sử chat"
    - "làm skill research giá vàng hôm nay"
variables:
  - { name: intent, type: string, required: true, resolution: from_user }
  - { name: target_group, type: string, required: true, resolution: from_user }
  - { name: required_capabilities, type: string[], required: true, resolution: from_user }
  - { name: completion_criteria, type: string, required: true, resolution: from_user }
  - { name: trigger_examples, type: string[], required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: output_assert, expr: "skills/{skill_id}/SKILL.md exists" }
  - { check_id: c2, kind: output_assert, expr: "compile({skill_id}) == ok" }
  - { check_id: c3, kind: state_assert, expr: "status == draft" }
failure_modes:
  - { when: capability_missing, then: report_blocked }
  - { when: group_invalid, then: ask_user }
  - { when: compile_failed, then: abort }
provenance: { author: handwritten, created_at: "2026-12-10", source: product_requirement }
```

### 11.3. Flow lịch sử — không dùng build

| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `skill.spec.read` | `path="SKILL.md"` | — | `abort` |
| 2 | s2 | `skill.group.validate` | `skill_id={skill_id}, group={target_group}` | s1 | `ask_user` |
| 3 | s3 | `skill.capability.resolve` | `capabilities={required_capabilities}` | s2 | `ask_user` |
| 4 | s4 | `skill.template.render` | `vars={...}` | s3 | `abort` |
| 5 | s5 | `skill.draft.write` | `skill_id={skill_id}, body={rendered}` | s4 | `abort` |
| 6 | s6 | `skill.compile.validate` | `skill_id={skill_id}` | s5 | `abort` |
| 7 | s7 | `skill.fixtures.scaffold` | `skill_id={skill_id}, cases=5` | s6 | `continue` |
| 8 | s8 | `skill.report` | `skill_id={skill_id}` | s7 | `continue` |

### 11.4. Ràng buộc cho phiên bản tự tạo skill sau này

| ID | Luật |
|---|---|
| **SC1** | **BẮT BUỘC** ghi `status: draft`; **cấm** đặt `validated` — chỉ user/CI được nâng sau review + test. |
| **SC2** | Không được tạo `resource` mới. Thiếu capability ⇒ `report_blocked` với `missing_capabilities`. |
| **SC3** | Không được sửa skill khác; mỗi lần chỉ ghi một `skills/<skill_id>/SKILL.md` (+ `fixtures/`). |
| **SC4** | Không được đổi namespace, không tạo nhóm mới ngoài §2. |
| **SC5** | Phải chạy compile + S1–S20; fail ⇒ báo lỗi cụ thể, không ghi đè skill đã tồn tại. |
| **SC6** | Phải sinh `provenance.author = skill_created` và `provenance.source = user_instruction`. |
| **SC7** | Không được nới `allowed_resources` quá `required_capabilities` mà user nêu. |
| **SC8** | Mọi skill do `skill_created` tạo phải xuất hiện trong báo cáo review (id, nhóm, capability, status). |

### 11.5. Hợp đồng cho agent khác

Agent khác muốn tạo skill **BẮT BUỘC** theo trình tự:

1. Đọc `SKILL.md` (tài liệu này) — đặc biệt §2 (namespace), §5 (front-matter + Flow), §7 (S1–S20).
2. Chọn `skill_id` đúng namespace, đúng 3 cấp.
3. Xác định capability cần dùng → kiểm đã có resource `active` cung cấp chưa.
4. Sinh file theo §5.5, `status: draft`, `provenance.author` = tên agent.
5. Chạy compile; nếu fail, sửa theo lỗi, không bỏ qua rule.
6. Báo lại: `skill_id`, nhóm, danh sách capability, checklist S1–S20, và đề nghị user review.

**BẮT BUỘC**: agent khác **không** được đặt `validated`, **không** được tạo resource, **không** được sửa `SKILL.md` của dự án.

---

### 11.6. Phạm vi hiện tại và điều kiện mở phiên bản sau

- Hiện tại: skill_created chỉ là draft thông tin; không vào snapshot, không dispatch, không chặn Harness khởi động.
- skill_id bằng tên chuẩn của skill và tên thư mục; không cần một cơ chế cấp ID khác.
- Giữ S19/ST16 cho skill executable: bước đọc chuẩn bị phải tách khỏi Flow ghi; verification nội bộ executor không phải bước capability read trong Flow.
- Binding dữ liệu render, danh sách capability và Flow tự tạo skill sẽ chốt ở phiên bản sau, không tự thêm resource/capability ở lượt này.
- Khi mở tính năng: cập nhật version, schema/fixture/test, quyền ghi, review và bootstrap trước khi kích hoạt. Draft không tự được nâng validated.

---

## 12. Versioning và thay đổi

| Thay đổi | Bắt buộc |
|---|---|
| Thêm/bớt bước Flow | bump **minor** |
| Đổi `allowed_resources` | bump **minor** + review resource |
| Đổi nghĩa biến / completion check | bump **major** |
| Sửa narrative, typo | bump **patch** |
| Đổi `skill_id` hoặc namespace | tạo skill mới, `deprecated` skill cũ |

`deprecated` không vào snapshot mới; task đang chạy vẫn hoàn tất được (ghi `skill_version`).

---

## 13. Checklist thêm skill

1. `skill_id` đúng namespace, 3 cấp.
2. Front-matter đủ field.
3. `allowed_resources` dạng `{id, path}`, path tương đối dự án và khớp `resource.json`.
4. Resource cần dùng đã `active`; nếu chưa ⇒ không tạo skill (báo thiếu).
5. Flow đúng cột, biến khai báo đủ.
6. `completion_checks` dùng capability `read`.
7. Compile pass S1–S20 + NS1–NS8 + P1–P5.
8. ≥5 scenario trong `fixtures/`, gồm ≥1 ca lỗi.
9. Sandbox pass đủ điều kiện ⇒ đề nghị user/CI nâng `validated`; agent không tự nâng trạng thái.

---

## 14. Test bắt buộc

| ID | Test |
|---|---|
| ST01 | Thiếu field front-matter ⇒ compile fail |
| ST02 | `skill_id` sai namespace hoặc sai số cấp ⇒ compile fail (NS1–NS2) |
| ST03 | Flow dùng capability ngoài `allowed_capabilities` ⇒ compile fail (S4) |
| ST04 | `allowed_resources` trỏ resource không tồn tại/deprecated ⇒ fail (S5) |
| ST05 | `{var}` không khai báo ⇒ fail (S11) |
| ST06 | `completion_checks` dùng capability `write` ⇒ fail (S6) |
| ST07 | Compile deterministic: 10 lần cùng input ⇒ cùng hash |
| ST08 | Skill active + call ngoài allowlist ⇒ `resource_not_allowed` (strict) |
| ST09 | `research.*` gọi capability `write` ⇒ fail (S16/NS5) |
| ST10 | `advisory` có Flow ⇒ fail (S15) |
| ST11 | Hiện tại: skill_created draft không vào snapshot/dispatch. Khi mở tính năng tự tạo: bổ sung test cấm tự đặt validated (SC1) |
| ST12 | Hiện tại: draft/absent skill_created không chặn bootstrap. Test thiếu capability ⇒ report_blocked, không ghi file (SC2) dành cho phiên bản tự tạo skill sau |
| ST13 | `deprecated` không vào snapshot mới; task cũ vẫn hoàn tất |
| ST14 | Đường dẫn tuyệt đối (`C:\`, `/`, `~`, `%VAR%`) trong SKILL.md/resource.json ⇒ fail (P2, S17) |
| ST15 | `allowed_resources[].path` lệch `resource.json.path` ⇒ fail (P3, S18) |
| ST16 | Một skill vừa có bước `read` vừa có bước `write` ⇒ compile fail (S19) |
| ST17 | Call `effect ≠ read` trong skill nào cũng bắt buộc có `skill_id`; thiếu ⇒ `skill_required` (S20, HARNESS V21) |

---

## 15. Nhật ký chốt (user, 10/12/2026)

| # | Quyết định | Áp vào |
|---|---|---|
| 1 | Nhóm 3 = `ops`; `ops.web.open_url` thuộc `ops` | §2.1, §9.2 |
| 2 | Research không dùng API, fetch trang kết quả | §10.5 R1 |
| 3 | **Có** cache nội dung web | §6.1 `cache`, §10.5 R2 |
| 4 | `skill_created` ghi `draft`; user nâng `validated` | §11.4 SC1 |
| 5 | Manifest resource = **`resource.json`** | §6.1–6.2 |
| 6 | `resources/` là thư mục chứa mọi resource được phép; skill phải chỉ ra **đường dẫn tương đối dự án**, không map cứng đường dẫn máy user | §4, §5.2, §6.3 P1–P5, S17–S18 |
| 7 | `ops.*` không cần confirmation | §2.1, HARNESS §11 |

### 15.1. Các mục treo đã đóng

- `resources/INDEX.md`: **không cần**. Danh mục suy ra từ các `resource.json` lúc build (sinh `resources.index.json`, không commit).
- `skills/_template/SKILL.md`: mẫu cho người viết/coding agent; runtime skill_created dùng template chỉ khi tính năng được mở ở phiên bản sau.

### 15.2. Chốt bổ sung (10/12/2026)

| # | Quyết định | Áp vào |
|---|---|---|
| 8 | Tách `model_version` và `registry_version` | HARNESS §3.5; RoadToDistillation §13 |
| 9 | Giữ ví dụ 1.0 trong ARCH §8 như tài liệu lịch sử có banner | ARCH §8.0 |
| 10 | Research quota là **giới hạn con** của `tool_calls`, không cộng dồn | §10.5 R6, HARNESS §14.2 |
| 11 | **Research chỉ read-only; `ops.` full control ⇒ tách skill theo bản chất tác động** | S19, S20, §2.3 |
| 12 | Call `effect ≠ read` **bắt buộc** khai `skill_id` (chặn leo thang quyền) | S20, HARNESS V21 |

---

## 16. Contract registry

| Contract | Phiên bản | Nguồn chuẩn | Artifact |
|---|---|---|---|
| Skill | version semver từng skill | `SKILL.md` + `skills/<id>/SKILL.md` | `skill-compiled/1.0` tuyến tính; `skill-compiled/1.1` có flow_variants |
| Resource | `resource.json` schema 1.1 (cho phép riêng ID một cấp `clipboard`; 1.0 giữ lịch sử) | `resources/<id>/resource.json` | `resources.index.json` |
| Model | `model_version` | weights + tokenizer/template + contract version | run manifest |
| Registry | `registry_version` | hash(capability + skill compiled + resource) | registry snapshot |
| Capability | `capability/1.0` | HARNESS §10 | registry |
| Root input | `root-step/2.0`, `root-step/2.1` khi có flow_variants | HARNESS §8 | — |
| Root output | `root-decision/2.0` | HARNESS §9 | — |
| Router | `router/2.0` | HARNESS §6 | — |
| Question | `question/2.0` | HARNESS §7 | — |
| Event | `event/1.0` | HARNESS §4 | journal |
| Request metadata | `root-request/1.0` | HARNESS §3.6 | record ngoài prompt |
| Turn segmentation | `turn-segments/1.0` | HARNESS §6.4 | intake record |
| Dataset | `root-sft/2.0` | RoadToDistillation §9 | JSONL |

### 16.1. Kiểm soát thay đổi

- Đổi field hoặc ý nghĩa trong bất kỳ contract nào ⇒ bump version + cập nhật fixture + test.
- Đổi `skill_id`/namespace ⇒ tạo skill mới + `deprecated` skill cũ.
- Không đổi tên field chỉ trong prompt.
