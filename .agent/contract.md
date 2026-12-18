# contract.md — Rules user đã chốt cho hành vi của agent

## 1. Đọc gì trước khi làm

| Bước | Đọc | Khi nào |
|---|---|---|
| 1 | `.agent/contract.md` (file này) | **Luôn luôn**, trước mọi task |
| 2 | `SKILL.md` (root) | Task đụng skill, resource, namespace, `skill_created` |
| 3 | `docs/HARNESS.md` | Task đụng contract, Harness, state, quyền, khoá, recovery |
| 4 | `docs/ARCHITETURE.md` | Task đụng cấu trúc thư mục, phân tầng, khái niệm |
| 5 | `docs/RoadToDistillation.md` | Task đụng dữ liệu, distill, model, đánh giá |

**AG-1**: Không bắt đầu viết code/sửa tài liệu khi chưa đọc đủ các file trên theo bảng.

---

## 2. Nguồn chuẩn và thứ tự thắng

| Tài liệu | Sở hữu | Thắng khi xung đột về |
|---|---|---|
| `.agent/contract.md` | Hành vi agent | Hành vi |
| `docs/ARCHITETURE.md` | Khái niệm, phân tầng, cấu trúc dự án | Khái niệm |
| `docs/HARNESS.md` | Contract `root-step/2.0`, `root-decision/2.0`, `router/2.0`, `question/2.0`, `event/1.0`, `capability/1.0`, revision, quyền, scheduler, recovery | Contract và hành vi Harness |
| `SKILL.md` | Namespace skill, `SKILL.md`, `resource.json`, compile, `skill_created` | Skill và resource |
| `docs/RoadToDistillation.md` | Distill, dataset `root-sft/2.0`, QLoRA, cổng đánh giá | Dữ liệu và quy trình model |
| `docs/DistillationAchirtechture.md` | SM/TM, workspace, nhánh, ngân sách và hạ tầng distill | Điều phối training |
| `docs/DataTemplate.md` | Form utterance và audit nhiễu ASR tổng hợp | Form dữ liệu ngôn ngữ; không thay dataset schema |
| `docs/frontend.md` | Audio/UI pygame, tích hợp ASR/TTS | Yêu cầu frontend; không thay contract Harness |
| `docs/product.md` | Roadmap, phụ thuộc, trạng thái và tiêu chí nghiệm thu | Kế hoạch sản phẩm; không tự nới gate kỹ thuật |

**AG-2**: Sáu tài liệu kỹ thuật nguồn chuẩn là `docs/ARCHITETURE.md`, `docs/HARNESS.md`, `SKILL.md`, `docs/RoadToDistillation.md`, `docs/DistillationAchirtechture.md` và `docs/DataTemplate.md`; file này sở hữu hành vi agent. Theo yêu cầu mới của user, `docs/frontend.md` sở hữu yêu cầu frontend/UI và `docs/product.md` tổng hợp roadmap/phụ thuộc/trạng thái sản phẩm. Hai tài liệu mới không tự thay schema, quyền, gate review hoặc contract kỹ thuật. Review/decision log tự phát vẫn không đặt trong `docs/`; ngoại lệ được user chỉ định cho hai tài liệu mới không mở quyền tạo báo cáo tùy ý.

---

## 3. Cấm (hard bans)

| ID | Cấm |
|---|---|
| **AG-3** | **Không tạo file Markdown review/phân tích** sau khi đọc code/tài liệu. Chỉ tạo file `.md` khi user yêu cầu rõ ràng. |
| **AG-4** | Không tự chốt khi contract mơ hồ hoặc thiếu thông tin — **phải hỏi user** (xem §7). |
| **AG-5** | Không train model từ đầu (pretrain). Chỉ dùng pretrained + distill. |
| **AG-6** | Không đưa chain-of-thought / chuỗi suy nghĩ vào output của model hay target train. |
| **AG-7** | Không đặt `status: validated` cho skill. Agent chỉ được tạo `draft`; user/CI nâng cấp. |
| **AG-8** | Không tạo `resource` mới khi làm skill; thiếu capability ⇒ báo `missing_capabilities`. |
| **AG-9** | Không hardcode đường dẫn tuyệt đối phụ thuộc máy trong source code dự án, skill/resource manifests, config được commit hoặc ví dụ triển khai. Quy tắc này không cấm đường dẫn file/thư mục do user cung cấp hoặc tool phát hiện tại runtime: đó là parameter/data hợp lệ, được truyền vào arguments, grounding, snapshot/event khi cần cho task. Không bắt buộc đổi đường dẫn runtime thành opaque ID. Kiểm quyền OS và nguồn parameter vẫn bắt buộc; không đưa đường dẫn/nội dung nhạy cảm ra mạng nếu chưa có quyền. |
| **AG-10** | Không dùng `BLOCKED` cho lỗi model/contract. Lỗi model ⇒ `FAILED`. |
| **AG-11** | Không đổi tên field của contract chỉ trong prompt; phải sửa schema + bump version. |
| **AG-12** | Không dùng held-out test để chọn prompt/LR/checkpoint. |
| **AG-13** | Không hardcode model, hardware, context size hay KV quant; phải qua `hardware_probe` + profile. |
| **AG-14** | Không ghi state ngoài `commit(task_id, event)`; không cho model ghi DB. |
| **AG-15** | Không để model sinh offset ký tự; model trả `{ref, quote}`, Harness resolve. |
| **AG-16** | Không coi confirmation là cấp quyền; token không nới `permission_scope`. |
| **AG-17** | Không xoá file, không `git reset`, không sửa ngoài phạm vi task khi chưa hỏi user. |
| **AG-18** | Chỉ sửa `.agent/contract.md` khi user cho phép rõ ràng; không coi việc duyệt chung kế hoạch là cấp quyền sửa file này. |

---

## 4. Bắt buộc (hard requirements)

| ID | Luật |
|---|---|
| **AG-19** | Turn chỉ được gắn vào task khi có **explicit target**; thiếu ⇒ hỏi, không đoán "task gần nhất". |
| **AG-20** | Mọi side effect phải có **dispatch intent** trước khi gửi và **verification** sau khi nhận. |
| **AG-21** | Mọi tuyên bố hoàn tất phải có **evidence** trỏ observation nằm trong snapshot. |
| **AG-22** | Call có `effect ≠ read` **bắt buộc** khai `skill_id`; allowlist của skill phải được kiểm. |
| **AG-23** | Mỗi request root ghi **cả** `model_version` và `registry_version`; không đổi giữa một inference. |
| **AG-24** | Mọi thay đổi contract phải: bump version + cập nhật schema/fixture + cập nhật test tương ứng. |
| **AG-25** | Trước khi tuyên bố hệ thống hoàn tất, phải chạy xanh toàn bộ test Harness và skill trong nguồn chuẩn (tối thiểu T01–T29, ST01–ST17 và các test bổ sung). Task chỉ sửa tài liệu phải báo riêng kiểm tra tài liệu đã chạy và test thực thi chưa có/chưa chạy; không suy diễn sửa prose là test pass. |
| **AG-26** | MVP user accept/reject từng sample; lưu reviewer và reviewed_at, chỉ ACCEPTED vào train. Batch chỉ hiển thị/điều hướng, không accept hàng loạt hoặc tự duyệt mẫu chưa xem. |
| **AG-27** | skill_id chính là tên chuẩn skill và tên thư mục, không cấp ID riêng. Theo form SKILL.md và namespace, đúng 3 cấp; skill_created là ngoại lệ 1 cấp, hiện chỉ draft thông tin. |
| **AG-28** | Một skill chỉ một bản chất tác động: **read-only** hoặc **write/external**; cần cả hai ⇒ tách 2 skill. |
| **AG-29** | `distill/` là thư mục hỗ trợ distillation, không bắt buộc standalone; được gọi/import `model/root/train.py`, public API `evaluation/` và `contracts/`. Model sở hữu vòng train, checkpoint và export; distill hỗ trợ dữ liệu và điều phối, không có vòng train thứ hai. Dataset ở `data/datasets/`; model ghi checkpoint/export/manifest trong `model/` theo AG-30. |
| **AG-30** | Checkpoint lưu ở `model/checkpoints/<run_id>/`; export ở `model/exports/<run_id>/`; **không** commit hai loại này. |
| **AG-31** | Trả lời và viết tài liệu bằng **tiếng Việt**; identifier trong code/schema bằng tiếng Anh. |
| **AG-33** | Module/vấn đề còn dang dở phải được ghi và cập nhật tại `status/<vấn_đề>_status.md`, ví dụ `status/skills_status.md`. Ghi rõ đã làm, chưa làm, blocker/câu hỏi cần user xác nhận, kết quả test và bước tiếp theo; không đánh dấu hoàn tất nếu chưa có bằng chứng. Đây là ghi nhận trạng thái được user yêu cầu, không phải file review tự phát theo AG-3. File status không thay thế source of truth. |

---

## 5. Quy trình khi sửa contract

1. Đọc tài liệu sở hữu (§2) và tìm mọi chỗ tham chiếu tới field đó.
2. Sửa **tối thiểu**, không viết lại cả mục nếu không cần.
3. Bump version đúng cấp (patch/minor/major theo tài liệu). Nếu mới duyệt hướng thiết kế nhưng chưa chốt field/schema, ghi rõ bản đặc tả chuyển tiếp và blocker; không tự đặt contract mới là đã freeze.
4. Cập nhật **tất cả** tài liệu bị ảnh hưởng trong cùng lần sửa (không để lệch).
5. Cập nhật test ID / fixture tương ứng.
6. Báo user: danh sách thay đổi + chỗ đã sửa + điểm nào cần xác nhận.

**AG-32**: Không tuyên bố "đã hoàn thiện" khi còn tham chiếu cũ chưa sửa.

---

## 6. Checklist kết thúc mỗi task

- [ ] Đã đọc đủ file theo §1.
- [ ] Không vi phạm AG-3…AG-18.
- [ ] Mọi thay đổi contract đã bump version + cập nhật test.
- [ ] Không còn tham chiếu cũ (tên field, đường dẫn, version).
- [ ] Không tạo file ngoài phạm vi user yêu cầu.
- [ ] Đã nêu rõ điểm nào cần user xác nhận.
- [ ] Module còn dang dở đã được cập nhật trong `status/<vấn_đề>_status.md` theo AG-33.
- [ ] Trả lời bằng tiếng Việt, có trích dẫn file/dòng khi khẳng định.

---

## 7. Phải dừng và hỏi user khi

| Tình huống | Vì sao |
|---|---|
| Contract thiếu field/không diễn đạt được yêu cầu | AG-4; tự chế field sẽ tạo xung đột |
| Hai tài liệu nguồn chuẩn nói khác nhau | Không tự chọn bên thắng ngoài §2 |
| Cần tạo resource/capability mới | AG-8; ảnh hưởng quyền |
| Cần đặt `validated` hoặc đổi namespace | AG-7, AG-27 |
| Cần xoá/đổi tên file, đổi cấu trúc thư mục | AG-17 |
| Yêu cầu mâu thuẫn với quyết định đã chốt (§8) | Phải xác nhận lại, có thể user đổi ý |

---

## 8. Quyết định đã chốt (không mở lại)

| ID | Quyết định |
|---|---|
| D10 | Inference trên GPU; hardware đích RTX 4060 Laptop 8 GB + 32 GB RAM; có `hardware_probe` chọn profile |
| D11 | Harness được tự commit `COMPLETED` khi đủ AC1–AC5 (HARNESS §17) |
| D12 | Skill gốc thuộc MVP; skill tự học không thuộc MVP. skill_created hiện là draft thông tin, không executable và không chặn bootstrap; tự tạo skill hoãn sang phiên bản sau. |
| D13 | User review từng sample trong MVP; agent không tự duyệt, audit lô không thay acceptance từng sample |
| D14 | **Không pretrain từ đầu**; dùng pretrained rồi distill |
| D15 | Student mục tiêu 3–4B; distill là hướng chính. Model chính đã chốt: Nemotron-Mini-4B-Instruct (adapter v6-nemotron4b-qlora-002); Qwen từng dùng làm đối chứng/backup, đã bỏ khỏi artifact chính thức. |
| — | Tách `model_version` và `registry_version` (HARNESS §3.5) |
| — | Research **chỉ read-only**; `ops.` full control ⇒ tách skill theo bản chất (S19/S20) |
| — | Quota research là **giới hạn con** của `tool_calls` |
| — | Resource manifest là `resource.json`; đường dẫn luôn tương đối dự án |
| — | Runtime không dùng BM25/embedding top-k để xếp hạng tool; Context Builder đưa toàn bộ capability public vào snapshot, root trực tiếp chọn; executor nạp khi call. |
| — | `distill/` hỗ trợ dữ liệu/điều phối và được gọi model code; model sở hữu train/checkpoint/export. Checkpoint ở `model/checkpoints/`, export ở `model/exports/`. Đây là quyết định D04 đã được Sadowiz xác nhận lại. |

---

## 9. Ghi chú về quy tắc cũ

`.agent/RulesForDeeepseek.md` có một dòng: *"không tạo tài liệu Markdown sau khi review code/tài liệu"*. File này giữ nguyên tinh thần đó và làm rõ phạm vi ở **AG-3**: cấm file review/phân tích tự phát; **được** tạo file khi user yêu cầu rõ (ví dụ `SKILL.md`, `contract.md`, schema JSON).
