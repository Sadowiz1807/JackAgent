# Kế hoạch đồng bộ contract và xử lý xung đột tài liệu

Trạng thái: **ĐÃ ĐƯỢC SADOWIZ DUYỆT VỀ PHƯƠNG ÁN**. D04 đã được xác nhận riêng: `distill/` là thư mục hỗ trợ, được gọi model code; model sở hữu train/checkpoint/export. Đã bắt đầu đồng bộ tài liệu nguồn theo yêu cầu tiếp theo của Sadowiz; chưa kiểm chứng thực thi. Các blocker schema/Flow được công khai trong HARNESS §23 và SKILL §11.6.
Phạm vi: bộ tài liệu trong JackAgent; chưa triển khai runtime hoặc train model.

## 1. Mục tiêu và giới hạn phê duyệt

Đưa bộ tài liệu về một baseline có thể chuyển thành schema và test mà không phải tự đoán hành vi. Mỗi vấn đề phải có quyết định, nơi sửa và bằng chứng kiểm tra.

Duyệt kế hoạch là đồng ý hướng xử lý, không phải xác nhận các vấn đề đã được sửa. Chỉ đánh dấu hoàn tất sau khi áp dụng thay đổi và kiểm chứng. Những quyết định chưa được duyệt phải tiếp tục mang trạng thái CHƯA CHỐT.

- Không thay đổi các quyết định nền: explicit target, không pretrain, không chain-of-thought trong output/target, user review dữ liệu, research read-only, draft trước validated, không tự tạo resource.
- Không tạo tài liệu review trong `docs/`. Kế hoạch này nằm ở root và không phải nguồn chuẩn.
- Sadowiz đã cho phép rõ ràng sửa `.agent/contract.md` trong lượt đồng bộ này; được cập nhật AG-29 và các quy tắc liên quan đúng phạm vi. Không suy rộng quyền này sang thay đổi chưa duyệt.
- Không cài công cụ, tải model, train, thực thi side effect thật, xóa/đổi tên file hoặc commit Git trong giai đoạn này.
- Không tạo lại decision log hay tài liệu nền bị thiếu bằng cách suy đoán nội dung cũ.

## 2. Các quyết định cần duyệt trước khi sửa

### D01 — Revision và các nhánh độc lập

**Vấn đề:** HARNESS §5 R1/R5 yêu cầu mọi commit kiểm revision toàn task, nhưng R7 cho phép các request cùng revision không invalidate nhau.

**Đề xuất:** giữ optimistic concurrency theo revision toàn task. Request chưa commit bị stale khi task thay đổi; các call trong một batch đã commit được tiếp tục độc lập theo resource revalidation. Nhiều task và executor vẫn có thể chạy song song. Bỏ ngoại lệ R7 dành cho các request riêng cùng revision.

**Lựa chọn khác:** version theo branch/read-set, nhưng cần đặc tả thêm conflict detection và test; chưa đưa vào MVP nếu chưa duyệt.

**Nghiệm thu:** ví dụ hai request cùng revision có kết quả xác định; batch đã commit không bị hủy chỉ vì call cùng batch trả kết quả; sửa/hủy của user vẫn được kiểm trước dispatch.

### D02 — Confirmation có proposal bền vững

**Vấn đề:** confirmation chỉ mang hash nhưng Harness cần arguments để dispatch; reply có thể tự làm revision đổi và hủy token.

**Đề xuất:** thiết kế pending proposal bất biến chứa capability/version, arguments, argument_sources, skill_id và registry binding. Harness validate/ground proposal trước khi tạo question và tự tính hash. Token gắn proposal ID, question version, authorization revision và expiry. Model không sinh token.

Luồng trả lời phải kiểm revision trước khi áp dụng reply, rồi atomically ghi answer + consume token + enqueue intent. Event trả lời hợp lệ trong chính transaction này không tự làm confirmation thất hiệu lực; thay đổi task ngoài luồng đó vẫn hủy token. Không dùng ngoại lệ rộng cho mọi revision.

**Đã duyệt bổ sung:** model gửi proposal đầy đủ ngay trong ask_user; Harness validate, lưu và tự tính hash/token. Đặc tả đích: question.proposal = {skill_id, call}, call = {name, version, arguments, argument_sources}; root-decision/2.0 thay model-supplied confirms bằng proposal. Schema/fixture/test và schema nội bộ còn phải hoàn thiện trước freeze.

**Nghiệm thu:** confirm chạy được không cần inference lại; từ chối token replay, proposal thay đổi, revision ngoài luồng thay đổi, registry đổi, hết hạn; lời từ chối không dispatch; crash không dispatch trùng.

### D03 — Quy tắc skill và bootstrap

**Quyết định bổ sung mới nhất của Sadowiz (thay phần bootstrap/tự tạo dưới đây):** skill_id bằng tên chuẩn skill; skill_created hiện chỉ draft thông tin, không executable/không bootstrap gate. Binding render và Flow tự tạo hoãn sang phiên bản sau, không chặn MVP. Người viết/coding agent chuẩn bị skill ngoài runtime theo yêu cầu rõ ràng.

**Vấn đề:** `research.ask_user` sai quy tắc 3 cấp; `skill_created` trộn đọc/ghi và có biến chưa khai báo; thiếu capability có hai hành vi khác nhau.

**Đề xuất:**
- Đổi tên skill advisory dự kiến thành `research.user.ask`, đồng bộ toàn bộ danh mục/tham chiếu. Hiện chưa có thư mục skill thực tế để rename.
- Giữ nguyên S19/ST16: không tự cho phép skill ghi có bước read. Tách workflow chuẩn bị/đọc specification khỏi workflow ghi draft; các bước read chạy ở decision/skill đọc riêng, không gọi skill lồng nhau.
- Đặc tả rõ việc đọc để verification bên trong executor không đồng nghĩa một bước capability read trong Flow. Không mở ngoại lệ cho Flow nếu chưa được duyệt.
- Khai báo biến `skill_id`, dữ liệu render và binding kết quả bước trước bằng cấu trúc máy đọc được; không dùng `{...}` trong Flow chuẩn.
- Thiếu capability: `report_blocked` + `missing_capabilities`; chỉ hỏi user khi thiếu lựa chọn/ý định.
- Bootstrap `system.state.report` và `skill_created` do user/CI validate sau sandbox, không để agent tự nâng status.

**Cần duyệt:** danh mục skill đọc bổ sung nếu cần và cách biểu diễn output binding; không tự bổ sung resource/capability chưa tồn tại.

**Nghiệm thu:** tất cả skill bắt buộc thỏa namespace, variables và effect rules; mô tả bootstrap không vòng lặp; compilation không yêu cầu gọi skill đệ quy.

### D04 — Distill là thư mục hỗ trợ quá trình distillation (ĐÃ CHỐT)

**Quyết định của Sadowiz:** model quyết định được xây theo hướng distillation. `distill/` chỉ là thư mục hỗ trợ quá trình này, không còn yêu cầu package standalone; được gọi/import model code.

**Phân chia trách nhiệm:**
- `model/root/train.py` sở hữu train/distillation ở mức model, lưu checkpoint và export; giữ quy ước ba file Python trong model package.
- `distill/` hỗ trợ scenario, teacher trace, lọc, review, split, dataset và điều phối gọi phần train của model; không triển khai một vòng train thứ hai.
- Checkpoint tiếp tục ở `model/checkpoints/<run_id>/`, export ở `model/exports/<run_id>/`, manifest ở `model/manifests/`; dataset ở `data/datasets/`.
- Đồng bộ cây thư mục, dependency diagram và CLI pipeline: bỏ yêu cầu distill standalone và lệnh cấm import model code. Không mở chiều phụ thuộc ngược từ runtime vào training.
- Không bắt buộc `distill/` có package/dependency riêng chỉ nhằm chuyển ra ngoài dự án.

**Quyền sửa đã có:** Sadowiz đã cấp riêng quyền sửa `.agent/contract.md`; AG-29 và DL3 đã được đồng bộ theo D04. Việc này không đồng nghĩa schema/runtime đã triển khai.

**Nghiệm thu:** chỉ có một implementation train ở mức model; distill gọi được model code theo giao diện được đặc tả; mọi bảng ownership/import/write paths thống nhất với quyết định trên.

### D05 — Oracle, review và nhãn finish

**Đề xuất:**
- G5 validate theo discriminator: msg_span đối chiếu raw text; obs/fact đối chiếu snapshot; default đối chiếu schema. Không ép mọi argument có mặt trong text_raw.
- Mọi sample train phải có user acceptance truy vết được. Sampling 20% chỉ là kiểm chất lượng lô, không tự biến 80% chưa review thành ACCEPTED. Đã chốt: MVP user duyệt từng sample; batch chỉ hiển thị, không accept hàng loạt.
- Không thêm target finish giả vào episode harness_auto. Tạo tập episode riêng với auto_complete_enabled=false để thu decision finish thực sự được chấp nhận; vẫn có tập bật auto-complete để đánh giá Harness.
- Split nhóm gốc trước augmentation/teacher generation cho từng split; biến thể và trace con kế thừa split. Giữ test kín, không dùng chọn checkpoint.

**Nghiệm thu:** không có nhãn ngoài trace được chấp nhận; không có sample train thiếu user acceptance; nguồn observation/default hợp lệ qua G5; không rò rỉ family/biến thể giữa splits.

### D06 — Độ chặt của allowlist

**Đề xuất:** strict trước khi bật tác động thật. Advisory chỉ trong sandbox/shadow không thực thi side effect thật; permission gate luôn độc lập và không bị nới.

**Cần duyệt:** thay mặc định “advisory hai tuần đầu” bằng điều kiện môi trường thay vì thời gian.

**Nghiệm thu:** capability ngoài skill scope không được dispatch thật, kể cả khi có skill_id hợp lệ.

### D07 — Những phần contract chưa đủ biểu diễn

**Đề xuất cần duyệt:**
- Hash snapshot trên canonical payload loại `snapshot_id`; định nghĩa chính xác tập field và thuật toán verify.
- Pin model_version/registry_version trong request metadata bền vững ngoài prompt; schema metadata riêng liên kết request_id và snapshot_id. Nếu chọn đưa vào root input phải bump contract tương ứng.
- Định nghĩa đầy đủ latest_message, ASR metadata nullable, policy, question, criterion status, verification evidence và error payload; bỏ ký hiệu object mở nếu contract đóng.
- Cho clarify_route có candidate list rỗng khi unknown_task/no candidates; vẫn hỏi user, không gọi execution root.
- Định nghĩa intake segmentation cho một turn nhiều yêu cầu trước routing; từng segment giữ nguồn raw text và explicit target riêng. Chưa tự suy diễn toàn bộ turn thuộc cùng task.
- missing_fields rỗng hợp lệ cho clarification/confirmation không điền argument; nếu có pointer phải bind tới capability cụ thể và resolve được.
- Quy định memory-to-argument: memory hợp lệ được project thành fact có provenance trước khi dùng nguồn kind=fact, hoặc bổ sung source kind mới nếu user chọn.
- Phân biệt web evidence cho informational finish và verified local/tool observations cho auto-complete; không ép informational task có side effect.
- Định nghĩa trường search_endpoint trong resource config hoặc schema mở rộng có version, thay vì chỉ nhắc trong prose.
- Loại nhánh policy cho write không verify được, vì capability loại đó hiện bị cấm đăng ký; giữ nguyên cấm trừ khi user yêu cầu thay đổi.

**Nghiệm thu:** mỗi tình huống có representation hợp lệ duy nhất hoặc quy tắc rõ; không cần người implement tự chế field.

### D08 — Quản trị tài liệu và release criteria

**Đề xuất:**
- Giữ review ngoài docs theo quy tắc agent; sửa cây thư mục/mô tả ARCH tương ứng.
- User làm rõ câu AG-2 bị đảo nghĩa và cách áp dụng AG-25 cho task chỉ sửa tài liệu. Không tự sửa contract.md.
- Không dựa vào RoadToTrainModel/DECISION-LOG bị thiếu để chốt yêu cầu. User cung cấp bản gốc, hoặc duyệt chuyển các nguyên tắc cần thiết thành nội dung tự đủ trong nguồn chuẩn hiện có; không dựng lịch sử giả.
- Có release criteria sơ bộ trước P2-lite; benchmark dùng dev/pilot rồi freeze tiêu chí trước PD7 và release eval. Phân biệt cổng an toàn cố định với ngưỡng ngữ nghĩa/latency cần đo.
- Label mọi số latency, chi phí và thời gian train chưa benchmark là ước lượng.

## 3. Các pha thực hiện sau khi được duyệt

### P0 — Chốt phạm vi và quyết định
- [ ] Đọc lại nguồn chuẩn và git diff để không đè thay đổi mới của user.
- [ ] Ghi kết quả duyệt D01–D08 trong kế hoạch; hỏi riêng từng quyết định còn mơ hồ.
- [ ] Chốt cách xử lý file được bảo vệ; nếu chưa có quyền, đánh dấu blocker thay vì tự sửa.
- [ ] Lập bảng contract hiện tại → thay đổi → mức bump → file chịu ảnh hưởng. Đổi tên/ý nghĩa field tuân thủ major bump theo nguồn chuẩn; không mặc định mọi thay đổi là 1.2.

### P1 — Sửa đặc tả Harness trước
- [ ] Đồng bộ revision, stale check, batch và confirmation.
- [ ] Hoàn thiện snapshot hashing, metadata, router, questions, grounding và evidence.
- [ ] Đồng bộ permission, allowlist, error handling và state transitions.
- [ ] Thay ví dụ hiện hành bằng JSON hợp lệ, đủ field và đúng version đã duyệt.

Tài liệu chính: docs/HARNESS.md; cập nhật các phần ARCH/SKILL/RoadToDistillation bị ảnh hưởng trong cùng đợt, không để trạng thái trung gian được coi là baseline hoàn tất.

### P2 — Sửa skill/resource và ownership distill
- [ ] Đồng bộ namespace, danh mục và projection advisory.
- [ ] Thiết kế lại skill_created, binding variables, failure handling và bootstrap.
- [ ] Đưa S19–S20 vào pipeline/checklist; đối chiếu ST01–ST17.
- [ ] Đồng bộ import graph, vòng train, CLI và đường dẫn export theo D04.

### P3 — Sửa pipeline dữ liệu và cổng đánh giá
- [ ] Đồng bộ G5 với Harness source union.
- [ ] Chốt review acceptance và audit; cập nhật ước lượng công sức theo phạm vi thực tế.
- [ ] Tách finish-training episodes khỏi harness_auto evaluation.
- [ ] Chốt thứ tự split/augmentation và các cổng release.
- [ ] Làm rõ lỗi model, retrieval, ASR và Harness không thể bị quy hết về model chỉ vì fake-root tests pass.

### P4 — Đồng bộ tham chiếu và phiên bản
- [ ] Cập nhật HARNESS v1.0 cũ, T01–T22 cũ, S1–S18 cũ tại các mục checklist đang có hiệu lực.
- [ ] Sửa link SKILL.md từ docs về ../SKILL.md.
- [ ] Xử lý link tới file thiếu theo quyết định D08, không bịa file lịch sử.
- [ ] Giữ ví dụ ARCH §8 phiên bản 1.0 với banner lịch sử; không migration các ví dụ được chủ ý giữ lại.
- [ ] Đồng bộ contract registry, changelog và tất cả ví dụ hiện hành.

### P5 — Kiểm chứng contract, không triển khai toàn runtime

Đây là phần mở rộng cần được duyệt cùng kế hoạch vì repo chưa có code/schema/test.

- [ ] Tạo schema/fixture tối thiểu trong contracts/ cho các contract đã chốt và thay đổi; không tuyên bố freeze khi mới có prose.
- [ ] Tạo kiểm tra JSON, required/unknown fields, enum, refs, version và hash; test negative cases tương ứng với từng vấn đề.
- [ ] Bổ sung kiểm tra link local, tham chiếu version/test IDs và namespace trong tài liệu có hiệu lực; loại rõ các block lịch sử khỏi kiểm tra migration.
- [ ] Lập mapping T01–T29/ST01–ST17: test nào đã thực thi, test nào mới là specification và phụ thuộc runtime chưa build.
- [ ] Review diff toàn bộ, bảo đảm không có thay đổi ngoài phạm vi và không sửa file được bảo vệ.

## 4. Bộ tình huống nghiệm thu tối thiểu

| Nhóm | Ca cần kiểm |
|---|---|
| Revision | Hai request cùng revision; batch đã commit; user update/cancel trong inference; resource đổi trước dispatch |
| Confirmation | Approve/deny; reply làm tăng revision trong transaction hợp lệ; revision ngoài luồng đổi; token replay/expiry; arguments/registry đổi; crash trước/sau enqueue |
| Skill | Tên 2 cấp bị từ chối; advisory đúng form; mixed read/write bị từ chối; biến chưa khai báo; thiếu capability không ghi file; bootstrap không tự validated |
| Grounding | msg_span, obs, fact, default; nguồn không tồn tại; quote lặp/không khớp; memory bị thu hồi |
| Routing | Không có candidate; task không tồn tại; nhiều task trong turn; thiếu target; reply câu hỏi version cũ |
| Dataset | Không train nhãn rejected; user acceptance; finish thực; harness_auto không target giả; split trước biến thể |
| Snapshot | Hash tái lập; loại snapshot_id khỏi hash; thay nội dung làm hash đổi; metadata pin bất biến |
| Policy | Ngoài allowlist không dispatch thật; confirmation không cấp quyền; write thiếu verification không đăng ký |
| Docs | Link đúng; JSON parse được; version đồng bộ; phân biệt lịch sử; imports/write paths không trái nhau |

## 5. Đầu ra và tiêu chí kết thúc

Đầu ra dự kiến:
1. Bộ nguồn chuẩn đã đồng bộ theo các quyết định user duyệt.
2. Contract schema/fixtures và kiểm tra tối thiểu nếu phạm vi P5 được chấp thuận.
3. Báo cáo trong chat: vấn đề → quyết định → file/dòng sửa → kiểm tra → trạng thái còn lại.
4. Kế hoạch cập nhật checklist theo bằng chứng thực tế, không chỉ đánh dấu vì đã sửa prose.

Phân biệt ba mức:
- **Đã quyết định:** user đã chấp nhận phương án.
- **Đã đồng bộ đặc tả:** mọi nguồn có hiệu lực đã sửa và kiểm tra nhất quán.
- **Đã kiểm chứng thực thi:** schema/test hoặc runtime test tương ứng đã chạy pass.

Không tuyên bố T01–T29/ST01–ST17 xanh khi chưa có runtime. Nếu AG-25 chưa được user làm rõ, báo hoàn tất phần tài liệu có giới hạn và giữ trạng thái kiểm chứng toàn hệ thống là chưa hoàn tất.

## 6. Hướng dẫn duyệt

Sadowiz đã duyệt D04 mới, proposal confirmation inline và toàn bộ đề xuất A–G: request metadata ngoài prompt, latest_message đóng, argument_context, segmentation trước routing, memory→fact, hai nhóm evidence và user review từng sample. Các lựa chọn này đã chuyển vào nguồn chuẩn; schema/fixture/test chưa triển khai không được đánh dấu pass.

Yêu cầu hiện tại chỉ là lập/xuất kế hoạch. Sau khi nhận phản hồi, agent cập nhật kế hoạch và xác nhận phạm vi thực thi trước khi sửa tài liệu nguồn.
