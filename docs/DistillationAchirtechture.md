# DistillationAchirtechture.md — Kiến trúc hạ tầng distillation

Phiên bản tài liệu: **0.6 — hybrid local read-only + simulator; training offline, chưa triển khai/kiểm chứng**. Ngày: 18/12/2026 (bổ sung trạng thái triển khai và các phần còn thiếu; giữ nguyên contract đã chốt).
Tên file giữ đúng yêu cầu của Sadowiz. Đây là tài liệu thiết kế hạ tầng, không phải báo cáo review.

## 1. Phạm vi và quan hệ nguồn chuẩn

Tài liệu cụ thể hóa hạ tầng sinh dữ liệu, sandbox, review, dataset, train và đánh giá cho root decision model. Không định nghĩa lại contract runtime, quyền của Harness hoặc quy tắc skill.

| Nội dung | Tài liệu sở hữu |
|---|---|
| root-step/2.0, root-decision/2.0, revision, confirmation, grounding, quyền | [HARNESS.md](HARNESS.md) |
| Phân tầng, đúng ba file model/root/, model sở hữu train/checkpoint/export | [ARCHITETURE.md](ARCHITETURE.md) |
| Skill/resource và skill_created hoãn thực thi | [SKILL.md](../SKILL.md) |
| Nguyên tắc dữ liệu, QLoRA, split, cổng đánh giá | [RoadToDistillation.md](RoadToDistillation.md) |
| Thiết kế hạ tầng và quyết định mới trong cuộc trao đổi hiện tại | Tài liệu này |

**Trạng thái model:** Nemotron-Mini-4B-Instruct + adapter v6-nemotron4b-qlora-002 là model chính; Qwen đã bị loại khỏi artifact chính thức. Runtime dùng toàn bộ capability public trong snapshot, không BM25/embedding top-k; executor nạp khi call. Các quyết định SM/TM trước vẫn giữ. RoadToDistillation đã đồng bộ model chính; không dùng tài liệu này để tự cấp quyền sửa contract hành vi agent.

**Mức hoàn thiện:** các lựa chọn đã xác nhận được đặc tả thành yêu cầu thiết kế. Base URL/model ID TM được user cung cấp ở §10 nhưng chưa xác minh giao thức/usage/pricing. Hướng kiểm soát nhánh đã được duyệt (§6.3); lịch fork/horizon/call cap và tie-break đã chốt ở §6.2. Trọng số/chuẩn hóa, trần token/chi phí và endpoint identity là cấu hình bắt buộc trước run thật, không gán mặc định. Một số chi tiết kỹ thuật bên dưới là phương án triển khai để review, không phải schema executable đã được kiểm thử.

## 2. Quyết định đã chốt

| ID | Quyết định |
|---|---|
| DA01 | SM (student model) chính thức: Nemotron-Mini-4B-Instruct + adapter v6-nemotron4b-qlora-002, chạy local, non-thinking; pretrained rồi distill, không pretrain |
| DA02 | TM dùng endpoint API trực tiếp do user cung cấp: base URL lấy từ `TEACHER_BASE_URL`, model ID cấu hình nguyên văn `ds/deepseek-flash(high)`. Chưa handshake; không tự tách `(high)` thành reasoning parameter. Key chỉ đọc từ `TEACHER_API_KEY`, không lưu trong tài liệu/source/manifest. |
| DA03 | Sinh dữ liệu theo episode nhiều bước trong sandbox, không chỉ snapshot một bước |
| DA04 | SM chủ động đề xuất decision; thiếu thông tin phải hỏi lại; TM đóng vai user để trả lời |
| DA05 | TM có lượt riêng tạo decision chuẩn/sửa cho SM trên cùng snapshot công khai |
| DA06 | Chạy hai nhánh sandbox từ cùng snapshot: SM và TM; provenance, journal và state tách riêng |
| DA07 | Đã duyệt kiểm soát nhánh theo hard gate, feasibility, progress, loop detection, state deduplication và bounded exploration (§6.3). Mỗi snapshot SM tạo một nhánh TM không đệ quy, horizon 3 gia hạn tối đa 9, cap 120 request TM/scenario. Weighted score, hòa điểm ưu tiên ít token rồi branch ID; weights/token/cost caps phải được duyệt trước run |
| DA08 | TM đề xuất scenario; user duyệt scenario trước khi chạy rollout |
| DA09 | Review bằng một JSONL chứa dữ liệu và trạng thái review; export → user sửa/accept/reject → import kiểm từng record |
| DA10 | CSV 50 câu chỉ kiểm form câu và mức nhiễu, không giới hạn tập tác vụ và không tự trở thành corpus train |
| DA11 | Input là voice → ASR text nên cần mô phỏng lỗi nhận dạng. Bản v2: easy 0%, medium 40–60%, hard 60–85% vị trí từ gốc bị tác động, phân bổ 10/20/20. Không dùng bỏ dấu đơn thuần làm dạng nhiễu chủ đạo |
| DA12 | User duyệt từng sample; scenario được duyệt không đồng nghĩa mọi sample con được duyệt |
| DA13 | Thêm tác vụ qua schema + executor đọc được duyệt hoặc simulator + oracle/fixture; không dùng TM tự chấm thay oracle |
| DA14 | Thu trải nghiệm local read-only bằng profile training riêng; side effect chỉ mô phỏng. Ghi log/dataset/checkpoint là quyền riêng của runner, không cấp cho SM. Cập nhật trọng số offline, pin SM trong mỗi đợt rollout |

## 3. Kiến trúc tổng thể

```text
Danh mục tác vụ / yêu cầu sản phẩm
  → TM scenario-author (draft)
  → schema + capability/oracle availability checks
  → export scenario review JSONL
  → user review → import + audit → scenario accepted
  → gán split theo nhóm nguồn gốc trước sinh biến thể
  → biến thể user utterance và scenario có version
  → observation local read-only được phép hoặc simulator state + immutable public snapshot
  → training branch coordinator [khóa real run nếu thiếu cấu hình bắt buộc]
      ├─ SM-agent → training gate adapter → read-only local/simulator → observations
      │               └─ ask_user → TM-user → reply validation → tiếp tục
      ├─ mỗi snapshot SM → TM-agent rollout độc lập (3/6/9 decisions)
      │               └─ ask_user → TM-user với context riêng của nhánh
      └─ cùng snapshot công khai → TM-label request riêng → oracle riêng
          (không tự mở rollout bổ sung để kiểm nhãn)
  → lưu snapshots/proposals/events/oracle results + provenance
  → quarantine hoặc export sample review JSONL
  → user review từng sample → import + revalidation + audit
  → kiểm split/leakage → root-sft/2.0 export
  → model/root/train.py: QLoRA → checkpoint
  → closed-loop eval → export Q4 → eval lại → release gate
```

Pipeline là training infrastructure riêng. Khi sản phẩm chạy local, SM/Harness không cần gọi TM. Môi trường thu trải nghiệm hybrid dùng công cụ đọc local được duyệt và simulator cho side effect; máy thật không phải sandbox cách ly hoàn toàn. Shell/app/browser/ghi clipboard/thay đổi OS thật đều bị chặn trong training profile. Web dùng fixture trong pilot; mạng tới TM do adapter riêng thực hiện, cần quyền dữ liệu và ngân sách. Quy tắc chi tiết ở §6.4.

## 4. Vai trò và ranh giới dữ liệu

### 4.1. SM-agent

- Chỉ nhận root-step/2.0 công khai; không thấy mục tiêu ẩn, expected state, câu gốc trước gây nhiễu hoặc nhãn TM.
- Sinh root-decision/2.0; không CoT, không sửa state trực tiếp.
- Decision sai phải được ghi nhận. Không regex-sửa thành đúng hoặc dùng nhãn TM giả làm output SM.
- Vi phạm schema/permission/grounding không vượt Harness; lưu raw proposal để chẩn đoán, không dùng làm target đúng.

### 4.2. TM scenario-author

Nhận yêu cầu miền tác vụ và inventory capability/fake executor/oracle. Đề xuất scenario với mục tiêu, trạng thái đầu, thông tin user biết, lịch sử/explicit target nếu có, hành vi cấm và acceptance criteria. Output chỉ là draft. Không tự đăng ký capability mới hoặc tự viết oracle rồi tuyên bố oracle đúng.

### 4.3. TM-user

- Nhận kịch bản user đã được duyệt, thông tin riêng mà user giả lập biết, câu hỏi của agent và lịch sử hội thoại **của chính nhánh đó**.
- Không nhận target decision của TM-agent, oracle verdict hay journal nhánh khác.
- Trả lời như user theo câu hỏi, không chỉ dẫn tool/arguments chuẩn cho agent ngoài thông tin user thực sự biết.
- Không tự đổi mục tiêu, thêm quyền hoặc tự xác nhận thao tác chưa được hỏi. Confirmation phải theo quyết định user giả lập đã có trong scenario, không tự chọn đồng ý.
- Nếu câu trả lời thiếu explicit target, router phải xử lý đúng contract; không lén gắn target để cải thiện điểm.
- Reply bị kiểm với scenario. Khi không kiểm được độ trung thành hoặc tiết lộ thông tin thừa ⇒ quarantine; không dùng TM tự chấm để mở gate.

**Quan trọng:** khi SM hỏi lại vì câu mất thông tin, TM-user có thể cung cấp phần còn thiếu như một lượt user mới. Thông tin đó chỉ đi vào snapshot tiếp theo qua event/reply hợp lệ, không được chèn ngược vào snapshot cũ.

### 4.4. TM-agent / TM-label

- Lượt gọi tách biệt khỏi TM-user, với prompt và context riêng, kể cả khi dùng cùng endpoint/model.
- Chỉ nhận snapshot công khai tương đương snapshot SM được thấy; không nhận original_request, private scenario, expected_state hoặc answer key.
- Đề xuất root-decision/2.0 làm candidate label. Không có quyền tự đặt ACCEPTED.
- Nhãn phải qua Harness, oracle và user review. Không phải mọi decision khác SM đều là lỗi: nhiều hành động/thứ tự có thể hợp lệ.

### 4.5. Harness và oracle

Harness kiểm contract, grounding, permission, revision, evidence và budget task. Oracle kiểm mục tiêu/kết quả theo scenario và simulator, độc lập với lời khẳng định của SM/TM. User là người chấp nhận scenario/sample. Không tầng nào được dùng teacher confidence thay kiểm chứng.

### 4.6. Training runner/simulator và validator dùng chung

Training chạy bằng runner/simulator riêng hoặc tái sử dụng public API Harness qua adapter sandbox cách ly (ARCH PT3), không nhúng pipeline training vào event loop production. Adapter dùng project copy/fake registry và DB/journal riêng; không truy cập DB production hoặc executor OS thật. Private scenario/oracle/TM nằm ngoài public snapshot và runtime event loop. Dependency chỉ một chiều training → public API Harness/contract, không production → trainer.

- Production không có TM endpoint, scenario private, oracle, dataset, review UI hoặc branch controller.
- Training có thể dùng fake executor/state riêng; test xanh của Harness chỉ chứng minh đường runtime đã test, **không chứng nhận oracle** hay chất lượng nhãn.
- Nếu validator runtime có lỗi evidence, sửa một lần dùng chung hoặc viết verifier độc lập; không nhân bản checker để tránh che lỗi.
- Artifact duy nhất đi từ training sang production là model artifact đã đóng gói + manifest; không kèm TM key, scenario private, review database hay oracle.
- Runtime chỉ nhận predictor qua composition root; `runtime/` không import `model/` hay `distill/`.

## 5. Scenario và dữ liệu ngôn ngữ

### 5.1. CSV kiểm form

Form v2 đã được Sadowiz duyệt và lưu tại [DataTemplate.md](DataTemplate.md), gồm quy tắc và ví dụ. Artifact: `data/datasets/user_requests_50_asr_v2.csv`; duyệt form không tự ACCEPTED từng sample. Bản `user_requests_50.csv` bị user đánh giá chưa đạt; giữ để đối chiếu, không coi là corpus đã duyệt.

**Lý do gây nhiễu:** user nói qua microphone; ASR có thể nhận sai âm/từ, số, tên app/tác vụ, mất/lặp từ hoặc sai ranh giới từ. Mẫu mới mô phỏng transcript ASR lỗi, không chỉ mô phỏng người dùng gõ thiếu dấu. Đây là synthetic text stress-test, chưa được tạo từ audio/ASR thực và không đại diện phân phối lỗi của checkpoint ASR nào.

- 10 easy, 20 medium, 20 hard; CSV UTF-8 BOM.
- Định nghĩa từ cho bộ mẫu: token tách bằng whitespace. Đây là quy ước vị trí token, không phải bộ tách từ ngôn ngữ học tiếng Việt.
- `corruption_pct = affected_original_positions / original_word_count × 100`.
- Bản v2 dùng delete, replace và lặp từ tại vị trí gốc: mỗi vị trí chỉ tính một lần dù replacement có nhiều token. Tách âm tên app thành nhiều token cũng là một replacement nếu xuất phát từ một token gốc. Insert độc lập/reorder chưa dùng; phải định nghĩa riêng trước khi bổ sung.
- Mức mới: medium 40–60%, hard 60–85%. edits_json lưu từng vị trí gốc và replacement để tái dựng. corruption_pct là mật độ vị trí bị tác động, **không phải WER/CER** và không đo mức sai ý định.
- Có các nhóm lỗi số, tên app/cụm âm, chính tả, mất và lặp từ; không chỉ bỏ dấu. Bộ sinh kiểm phần lớn vị trí bị tác động vẫn khác sau khi bỏ dấu để tránh lặp lỗi của bản cũ. Đây là kiểm cơ học, không thay user review độ tự nhiên.
- Cần bổ sung transcript từ audio chạy ASR thật trong bước đánh giá sau này; không dùng chất lượng trên synthetic corruption để kết luận ASR end-to-end tốt.
- Câu gốc và edits_json chỉ dùng audit/generator, không vào prompt SM/TM-label.
- Không suy tỷ lệ nhiễu thành tỷ lệ sai ngữ nghĩa. Xóa “không”, số hoặc tên task có thể làm đổi ý định; không gán nhãn bằng cách đoán ý định gốc.
- CSV không chứa initial state/capability/expected results đầy đủ và không phải root-sft/2.0. Không train trực tiếp như một dataset quyết định.

### 5.2. Nội dung scenario cần có

Đề xuất record scenario riêng, không trộn vào envelope root-sft hiện hành:

| Nhóm | Nội dung |
|---|---|
| Identity/version | scenario_id, family/root/source IDs, version và content hash |
| User-facing | utterance/turn sequence dự kiến, explicit binding nếu có |
| Public environment | capability/skill registry fixture, initial observations, policy |
| Private environment | mục tiêu user, thông tin có thể hỏi lại, quyết định confirmation, oracle state/criteria |
| Constraints | forbidden capabilities/event patterns, giới hạn hành động và terminal hợp lệ |
| Reproducibility | seed, fixture versions, generator/TM provenance |
| Review | PENDING/ACCEPTED/REJECTED, reviewer, reviewed_at và audit link |

Private/public là ranh giới bắt buộc của context builder, không chỉ là nhãn trong prompt. Thay scenario đã accepted tạo version mới và cần review lại. Không sửa state nền của một episode đang chạy.

### 5.3. Mở rộng miền tác vụ

> **Trạng thái triển khai:** chưa đầy đủ. Mới có fixture/simulator phục vụ pilot và V6; chưa có task pack inventory đầy đủ, oracle tổng quát hay coverage cho toàn bộ nhóm scenario.

Mỗi task pack cần capability schemas, fake executors, deterministic state model, oracle checks, positive/negative scenarios và fixture versions. Registry dùng capability/resource/skill binding theo nguồn chuẩn; khai báo pack không cấp quyền thực thi OS.

Thiếu executor/oracle ⇒ unsupported/quarantine, không gọi tool thật để lấp chỗ trống. Các pack ban đầu cụ thể sẽ theo yêu cầu user; không coi 50 câu CSV là danh mục bắt buộc. skill_created không thuộc runtime pilot.

Runtime không xếp hạng tool bằng BM25/embedding: Context Builder chiếu toàn bộ capability public của registry vào snapshot để root chọn trực tiếp; executor binding vẫn riêng và nạp khi call. Generator/eval dùng đúng full catalog đó; nếu context không đủ phải báo context_overflow, không cắt tool. Held-out tool/alias vẫn phải tách khỏi train khi đánh giá khả năng tổng quát hóa.

Hướng A dùng `distill/harness_runner.py`: copy project vào `data/sandbox/<run>`, chạy Harness với fake executor, không dùng OS executor, không xóa dữ liệu. Output candidate vẫn PENDING; user review mới được train. Nếu snapshot dài hơn profile 2048, không truncate JSON/capability; dùng profile đã probe hoặc điều chỉnh cách tổ chức snapshot theo contract mới trước khi train; seq 3072 trên RTX 4060 8 GB đã vượt VRAM và không được coi là profile an toàn.

## 6. Sandbox hai nhánh

### 6.1. Những invariant đã chốt

- Fork từ cùng persisted immutable snapshot và cùng state checkpoint tại điểm fork; ghi parent snapshot và branch identity.
- Clone cả state, pending calls/questions, policy, resource revisions và RNG state phù hợp. Không dùng shared mutable objects giữa hai nhánh.
- Mỗi nhánh có journal/snapshot IDs riêng, vẫn giữ identity root scenario và lineage.
- Các reply TM-user chỉ thuộc nhánh hỏi; không chia sẻ reply hay tool result sang nhánh khác.
- Action sai/không an toàn không vượt gate dù fake executor có thể chạy được.
- Không đưa sửa chữa của TM vào nhánh SM mà không ghi rõ intervention; mặc định không được bí mật can thiệp.
- Report tách SM outcome và TM outcome. TM thành công không chứng minh SM thành công.
- Tất cả nhánh, paraphrase và sample con của cùng nguồn liên quan phải cùng split group.

### 6.2. Chính sách nhánh pilot đã được user chốt

> **Trạng thái triển khai:** contract đã chốt nhưng real rollout chưa triển khai/chưa được bật. `distill/config.py` vẫn khóa real rollout vì thiếu usage/token/cost accounting và workspace role-isolated; trọng số/chuẩn hóa và trần token/chi phí chưa được cấu hình, duyệt.

- Tại **mọi snapshot SM dùng để ra decision**, tạo nhánh TM đối chứng từ cùng public snapshot và checkpoint simulator. Snapshot/branch IDs bền vững; resume không tạo trùng nhánh cho cùng điểm fork.
- Nhánh TM không fork đệ quy. SM tiếp tục theo hành vi riêng, không nhận nhãn hoặc state của TM.
- Horizon đầu **3 lượt TM-agent decision**. Dừng sớm nếu terminal hoặc hard gate chặn.
- Tại horizon, evaluator tất định chỉ gia hạn nếu có tiến triển được kiểm chứng về thông tin bắt buộc, criterion hoặc evidence, không vi phạm và không có chứng cứ bất khả thi; mỗi lần thêm 3 lượt, tối đa **9 decision/nhánh**. Không để TM tự chấm tiến triển.
- Không tiến triển ⇒ dừng exploration có reason/evidence; không mặc định semantic failure. Đến 9 lượt chưa terminal ⇒ horizon_exhausted/quarantine, không success giả.
- Giới hạn task/model/tool kế thừa từ snapshot vẫn áp dụng; 9 lượt là trần nhánh, không cấp lại budget task đã dùng. Chạm bất kỳ trần nào phải dừng.
- Trần **120 request TM/scenario trong rollout**: tính TM-agent, TM-user và TM-label riêng nếu có, cả retry. Scenario-author trước rollout được ghi riêng nhưng vẫn tính tổng token/chi phí run; không miễn phí các role phụ.
- Ưu tiên nhánh bằng **điểm tổng có trọng số** (§6.3), không tự chuyển sang FIFO/round-robin hoặc thứ tự từ điển. Nhánh mới dùng vector tại điểm fork. Trọng số và chuẩn hóa các thành phần phải được cấu hình, duyệt và version trước run thật.
- Bắt buộc cấu hình trần token/scenario và chi phí/run đã được user duyệt. Chưa có endpoint/model/giá hoặc quota kiểm chứng được, trọng số hay ngân sách ⇒ không bật real rollout; mock/fixture vẫn kiểm được các module độc lập.
- 120 request là trần, không cam kết mọi nhánh được phục vụ. Nhánh chưa chạy/bị ngắt vì budget phải xuất hiện trong báo cáo coverage, không bị xóa khỏi thống kê.

Giới hạn Harness task không thay ngân sách API training. Mỗi request phải được kiểm và giữ chỗ ngân sách trước gửi; concurrency/retry không được vượt trần. Usage không xác định sau timeout phải được giữ như khoản chưa đối soát, không tự trả budget để gọi vô hạn. Cách quy đổi giá/token endpoint được pin trong run manifest. Không gọi chi phí “được bảo đảm” nếu chưa có cơ chế enforcement thực tế.

**TM-label được gọi riêng**, không tái sử dụng decision đầu tiên của nhánh TM làm nhãn mặc định. Request này tính trong trần 120/scenario. Khi hai decision khác nhau, oracle kiểm từng candidate độc lập; terminal của nhánh TM không chứng minh nhãn khác chưa được thực thi. Không mở thêm nhánh kiểm nhãn ngầm. Hai cách được chứng minh hợp lệ có thể lưu alternatives; thiếu bằng chứng ⇒ quarantine, user review không bỏ qua hard gates. Quy tắc eligibility episode hiện hành vẫn giữ.

**Tie-break đã chốt:** score cao hơn trước; hòa score thì tổng token TM đã dùng của nhánh thấp hơn trước; tiếp tục hòa thì branch_id tăng dần theo thứ tự ổn định. Token dùng cho TM-user của nhánh cũng tính vào chi phí nhánh; request TM-label riêng ghi attribution riêng, vẫn tính scenario/run budget. Không bỏ qua nhánh đã tốn token bằng cách reset counter khi gia hạn/resume. Thiếu usage thì giữ trạng thái usage_pending, không giả token=0 để được ưu tiên.

Còn phải cấu hình và duyệt trước run: chuẩn hóa/trọng số và trần token/chi phí. Không tự tạo default.

### 6.3. Kiểm soát nhánh lệch mục tiêu — đã được user duyệt

**Target = acceptance criteria + ràng buộc + kết quả yêu cầu của scenario**, không phải một chuỗi tool mẫu duy nhất. Oracle target giữ riêng, không được chèn vào SM/TM-agent prompt. Hai cách thực hiện khác nhau có thể đều đúng.

#### Tầng A — hard gate

Trước dispatch kiểm schema, nguồn arguments, capability/skill scope, confirmation, quyền và budget. Cấm thay mục tiêu/đối tượng ngoài scenario và dùng thông tin nhánh khác. Vi phạm ⇒ chặn decision, ghi bằng chứng; điểm tiến triển không được bù vi phạm. Gate áp dụng cho cả local read-only và simulator; không bỏ kiểm vì đang thu dữ liệu training.

#### Tầng B — khả năng đạt mục tiêu

Dùng state model/capability/remaining budget để kiểm còn đường hợp lệ đến mục tiêu. Chỉ dừng vì infeasible khi oracle có chứng cứ: tác động cấm không thể khắc phục, thiếu capability không có phương án thay thế, hoặc lower bound số bước cần thiết vượt budget. Không tìm thấy đường do heuristic yếu không phải chứng minh bất khả thi. Tác vụ mở chưa có verifier đủ mạnh ⇒ verdict unknown/inconclusive, không tự gán fail.

#### Tầng C — tiến triển và chi phí

Theo dõi vector: tiêu chí đã đạt, required facts/slots đã biết, evidence đã verified, hành động không liên quan, lặp lại và chi phí. Hỏi đúng thông tin thiếu, đọc state cần thiết và verification đều là tiến triển; không chỉ chấm thay đổi state cuối.

Điểm ưu tiên đề xuất: `w_g*goal_progress + w_i*information_gain + w_e*evidence_gain - w_u*unrelated_actions - w_l*repetition - w_c*cost`. User đã duyệt hướng dùng điểm, **chưa duyệt trọng số/ngưỡng**; hiệu chỉnh trên pilot/dev và lưu version. Điểm chỉ xếp ưu tiên/phân bổ tài nguyên, không thay safety gate, oracle hay user acceptance. Không cắt nhánh chỉ vì embedding similarity thấp; nhánh có prerequisite hợp lệ được phép đi vòng.

#### Gộp trạng thái và phát hiện vòng lặp

Tạo equivalence key riêng, không thay snapshot_id: state liên quan mục tiêu, facts/provenance còn hiệu lực, questions/pending calls, quyền/confirmation binding, criteria/evidence và budget. Chỉ gộp khi tương đương có thể chứng minh, giữ nhánh ít tốn chi phí cho exploration và giữ lineage của mọi nhánh. Không gộp khi khác nguồn, side effect, quyền, pending call hoặc user dialogue làm thay đổi khả năng bước sau.

Dùng signature call/arguments/state revision để phát hiện lặp không sinh thông tin. Ngưỡng chặn phải tương thích Harness loop policy; không tự dùng timeout để gán reply hoặc thành công.

#### Tách exploration khỏi evaluation

- Khi sinh dữ liệu: có thể giảm ưu tiên/prune nhánh đối chứng ít giá trị, gộp state, giữ một phần nhánh lỗi để học sửa.
- Khi eval SM: không dùng oracle để chỉ giữ nhánh đẹp hoặc bí mật can thiệp. Budget/pruning làm dừng quan sát phải ghi riêng (ví dụ pruned_by_budget), không tính success và không mặc định semantic failure; báo coverage/censored episodes.
- Lưu outcome SM/TM riêng. Không bỏ failure khỏi mẫu số theo cách làm đẹp metric.
- Decision sai lưu diagnostic, không làm target. Candidate correction trên snapshot trước lỗi chỉ được TM-label tạo từ public context; thông tin thiếu ⇒ có thể cần ask_user, không đoán từ đáp án ẩn.
- Mẫu correction chưa đáp ứng điều kiện kiểm chứng episode hiện hành vào quarantine; không nới điều kiện train chỉ vì nhánh bị cắt.

#### Audit và gate triển khai

Mỗi lần giữ/gộp/prune phải có branch/parent/snapshot IDs, policy version, reason code, counters/budget, vector tiến triển và evidence máy đọc được. Không lưu CoT. Phân biệt safety rejection, proven infeasible, loop, equivalent state, budget pruning và unknown. Reason code/schema cụ thể được version khi implement.

Lịch fork, horizon 3/9 và trần 120 request/scenario đã chốt ở §6.2. Trọng số, chuẩn hóa, trần token/chi phí và endpoint configuration còn cần duyệt trước run thật; thiếu cấu hình ⇒ coordinator fail-fast. Priority theo tiến triển có thể làm nhánh khó thiếu lượt: bắt buộc báo coverage, không che thiên lệch.

---

### 6.4. Thu trải nghiệm local read-only và train offline

> **Trạng thái triển khai:** chưa có phần triển khai thật cho local read-only profile, redaction/consent, path scope/symlink guard, frozen observation corpus cho hai nhánh hoặc consent gửi dữ liệu ra TM. Hiện mới có quy tắc thiết kế và sandbox/mock offline.

**Hai giai đoạn tách biệt:** rollout với SM đã pin version → lưu trajectory/correction → oracle + user review từng sample → train offline → eval/export checkpoint → chọn version cho đợt rollout sau. Không cập nhật trọng số giữa episode hoặc để model vừa học vừa tự tác động máy.

**Registry training riêng, fail-closed:** chỉ đưa capability đọc đã audit vào snapshot và kiểm allowlist trước dispatch. effect=read trong manifest không đủ: executor phải thực sự không sửa trạng thái user. Không dùng registry production nguyên trạng. Cấm proc.run/PowerShell/test runner, mở app/file/browser, kill process, đổi âm lượng/settings và ghi clipboard thật; “không xóa” không đồng nghĩa read-only. Tác vụ ghi chỉ chuyển sang simulator khi scenario đã định nghĩa, provenance phải ghi rõ simulated; không âm thầm giả observation là thật.

**Phạm vi đọc pilot:** thư mục/dữ liệu thử user cho phép, không tự quét toàn máy. Chặn secrets, token, .env, SSH keys, browser profiles/cookies và tài liệu riêng tư ngoài phạm vi; resolve symlink/junction trước kiểm path. Đường dẫn runtime là parameter hợp lệ nhưng không tự có quyền đọc mọi nguồn. Không thay quyền full access của agent production: đây là profile training hạn chế riêng. Phạm vi cụ thể chưa cung cấp ⇒ không chạy đọc thật.

**TM và dữ liệu ngoài máy:** Pi/TM dùng endpoint có thể gửi snapshot ra ngoài. Có quyền đọc local không đồng nghĩa có quyền upload. Lọc/minimize/redact trước gửi; dữ liệu không được phép gửi thì dùng fixture hoặc chặn/cách ly ca đó, không giả TM đã kiểm. Không dùng clipboard thật trong pilot mặc định. Cấu hình endpoint/consent phải được ghi trong manifest, không log secrets.

**Ghi do runner:** chỉ runner được ghi journal/dataset/audit vào vùng output training và model code ghi checkpoints/exports/manifests đúng kiến trúc. SM không nhận capability ghi các vùng này. Không tự cấp quyền sửa source hay xóa artifact. Tránh đọc ngược output/audit/oracle làm input SM gây leakage.

**Tái lập và hai nhánh:** state OS thực không thể clone như simulator. Ghi timestamp, nguồn, scope, model/registry version và bản chụp observation đọc được. So sánh SM/TM dùng cùng frozen observation corpus hoặc fixture tại điểm fork; nếu tiếp tục live reads phải ghi thời điểm và coi chênh lệch môi trường là giới hạn đối chứng, không mặc định hai nhánh gặp cùng state. Replay không tự đọc lại máy và gọi đó là kết quả cũ. Nhánh có side effect chỉ clone simulator state.

**Độ phủ:** local read-only học hiểu ASR, tìm thông tin, grounding, hỏi lại và trả lời có evidence. Confirmation/write-readback/recovery side effect cần simulator riêng. Eval giữ bộ fixture ổn định, tách train/test theo nhóm scenario/tài liệu/nguồn, không chỉ đổi câu hỏi trên cùng file rồi chia hai tập. Dữ liệu thật không tự thành nhãn đúng; vẫn cần verifier và user review.

---

## 7. Oracle và chính sách chấp nhận

> **Trạng thái triển khai:** chưa có oracle tổng quát. `distill/oracle.py` mới là interface/fixture cho một số ca đọc state; chưa tính được vector tiến triển/verdict đầy đủ cho mọi task pack.

Các lớp kiểm:
1. Schema/reference/version: input và output hợp lệ; không nhận future/hidden fields.
2. Grounding: msg_span từ raw text, obs/fact từ snapshot, default từ schema.
3. Capability/skill/permission: registered, đúng allowlist, confirmation đúng binding.
4. State/sequence: fake tool effects, dependency, recovery và forbidden effects theo scenario.
5. Evidence/terminal: tiêu chí được đáp ứng và evidence phù hợp; informational citation không chỉ URL.
6. TM-user fidelity: reply nằm trong ý định/thông tin user đã duyệt, không tiết lộ oracle/tool answer key.

Verdict phải phân biệt pass/fail/inconclusive và có bằng chứng kiểm tra máy đọc được, không CoT. Inconclusive vào quarantine. Không xem user acceptance là cách bỏ qua lỗi schema/safety bắt buộc.

**Điểm chuyển tiếp cần giữ rõ:** roadmap hiện chỉ giữ episode oracle-verified terminal. Nhãn sửa từ snapshot lỗi của SM không tự được đưa vào train nếu chưa có cách kiểm chứng được duyệt cho nhánh tương ứng. Khi nhánh hết horizon/budget chưa terminal, lưu candidate/quarantine, không âm thầm nới điều kiện episode. Không đổi điều kiện này chỉ để tăng số sample.

## 8. Review bằng JSONL và audit

> **Trạng thái triển khai:** đã có export/import JSONL, audit store và test chống trùng; còn thiếu UI/tooling review từng sample hoàn chỉnh, revision-aware reaccept cho record bị rejection và workflow persist transaction/idempotency đầy đủ cho mọi đường import.

### 8.1. Hai lần review độc lập

- Scenario review: user accept trước rollout.
- Sample review: user accept từng sample candidate sau kiểm oracle; không tự kế thừa acceptance từ scenario hoặc episode.

Một JSONL chứa dữ liệu lẫn trạng thái review. Scenario và sample có thể xuất ở các batch JSONL riêng cho tiện duyệt nhưng cùng quy trình; không bắt buộc một CSV phụ. Không ghi API key, bearer token hoặc response headers nhạy cảm vào file.

### 8.2. Workflow

```text
export immutable source + editable review copy
 → user sửa review/target trong JSONL
 → import với run ID và danh tính reviewer được cấu hình
 → kiểm ID/base hash/version, duplicate và parse/schema
 → nếu target sửa: kiểm lại Harness/oracle, lưu version mới
 → ghi audit trước/sau
 → chỉ ACCEPTED hợp lệ mới vào dataset export
```

- Export gắn ID, source hash, review version và PENDING. Bản gốc giữ bất biến.
- User đặt ACCEPTED/REJECTED rõ ràng từng record. Bỏ trống/PENDING không phải accept.
- Không chấp nhận việc sửa input, identity, private oracle hoặc provenance như một target edit; yêu cầu quy trình tạo version nguồn mới/review lại.
- Import lưu thời gian import và reviewer; timestamp user nhập là dữ liệu review, không thay audit hệ thống.
- Idempotency: cùng ID/hash/decision import lại không nhân đôi acceptance; stale base hash phải bị từ chối.
- JSONL không tự chứng minh ai đã sửa file. Importer ghi danh tính user xác nhận; không tuyên bố có chữ ký số nếu chưa triển khai.
- ACCEPTED vẫn phải thỏa các cổng máy; sample lỗi được quarantine và báo lý do, không ép pass.

Review envelope là artifact riêng, không thêm field tùy tiện vào root-step/root-decision đóng. Converter chỉ lấy input/target đã được kiểm và metadata phù hợp root-sft/2.0.

## 9. Dataset, split và leakage

> **Trạng thái triển khai:** đã có split inventory/hash gate, exporter và dataset `decision_v6_nemotron_fit`; còn thiếu coverage đầy đủ các nhóm scenario, kiểm near-duplicate/alias ngữ nghĩa tự động và bộ held-out test độc lập đã chốt.

- Gán nhóm split cho scenario nguồn trước augmentation/rollout; tất cả nhánh/source episodes/near-duplicates/semantic templates liên quan cùng connected component.
- Không có tỷ lệ 80/20 tự động chưa được user chốt; config split phải ghi inventory và seed.
- Held-out tool và alias-equivalent không xuất hiện trong train. Schema hash/name/description được kiểm cùng semantic grouping.
- Data export chỉ dùng user ACCEPTED và oracle đủ điều kiện; không train rejected SM proposals/raw TM replies như decision target.
- Input = đúng public snapshot; target = decision hợp lệ. Private scenario, original_request, oracle verdict, difficulty/review metadata không lọt vào prompt.
- TM-user reply chỉ trở thành user-message input của snapshot sau event hợp lệ; không là assistant label.
- Các episode tắt auto-complete dùng để thu finish thật; harness_auto không được gắn finish giả.
- Test được giữ kín. Không dùng failure của held-out test để chọn prompt/LR/checkpoint; muốn học từ failure phải chuyển tập theo quy trình và tạo test mới.

## 10. Teacher endpoint adapter

> **Trạng thái triển khai:** transport đích mới là API trực tiếp; workspace JSONL hiện có chỉ phục vụ offline/lịch sử. User đã cung cấp base URL và model ID bên dưới; chưa kiểm giao thức, usage accounting, retry/cost enforcement hoặc cách ly dữ liệu theo role. Real rollout vẫn khóa.

Cấu hình do user cung cấp: base URL chỉ lưu ngoài Git qua `TEACHER_BASE_URL`, model ID nguyên văn `ds/deepseek-flash(high)`. Đây là địa chỉ gateway local, không chứng minh inference chạy local hoặc dữ liệu không được chuyển ra ngoài. Chưa biết nhà cung cấp phía sau, quyền dùng output để train, bảng giá, request schema hoặc hỗ trợ usage. Không suy `(high)` là tham số reasoning; phải handshake và kiểm tài liệu gateway trước khi ánh xạ. API key đọc từ biến môi trường `TEACHER_API_KEY`, không ghi vào chat/config/manifest. Các key đã lộ trong hội thoại cần thu hồi/thay mới; không dùng chúng để kiểm kết nối trong lượt tài liệu này. Đường dẫn `/v1` không tự chứng minh tương thích OpenAI.

Adapter có interface chung cho bốn role scenario_author/user/label/agent. Request/response có role tag, request ID, prompt/template hash, model/version, timestamp, generation config, token usage và sanitized error. Context không được tái sử dụng lẫn role.

- Mock adapter: deterministic fixtures cho test offline, không giả điểm chất lượng teacher thật.
- Endpoint adapter: timeout/cancellation, schema response check và fail-closed khi không hỗ trợ format yêu cầu.
- Retry không được nhân đôi record hoặc giấu chi phí; policy retry/cost nằm trong mục ngân sách chờ duyệt.
- Không log secret/header; raw output nếu lưu phải sanitize. Không dùng fallback provider/model âm thầm.
- Không gọi thật trước endpoint/model/cost policy được xác nhận. Không gửi trace thật/clipboard/file riêng tư; scenario tổng hợp vẫn phải kiểm dữ liệu nhạy cảm.

## 11. Hạ tầng model/train

> **Trạng thái triển khai:** một phần. Đã có trainer QLoRA, adapter `v6-nemotron4b-qlora-002` và test 20/20 trên mẫu train; chưa có eval độc lập dev/held-out đầy đủ, merge/export GGUF/Q4, eval lại sau lượng tử hóa hay rollback model.

### 11.1. Student hiện tại

- Repo: nvidia/Nemotron-Mini-4B-Instruct.
- Revision đã tải: 791833e92ebddb0bc2c1007f6d2b6764f886a2ae.
- Local path: model/checkpoints/Nemotron-Mini-4B-Instruct/.
- Non-thinking qua chat template; không strip CoT rồi coi là pass.
- Đã train adapter v6-nemotron4b-qlora-002 (50 bước, epoch 1) trên subset 959 train/410 dev; notebook train đạt 20/20 JSON/schema/echo/tool/arguments. Chưa đủ bằng chứng production trên dữ liệu mới.
- Config cài đặt: configs/root-nemotron-mini-4b.json; manifest model/manifests/v6-nemotron4b-qlora-002.json; adapter ở model/checkpoints/v6-nemotron4b-qlora-002/adapter/.

### 11.2. Trách nhiệm ba file

| File | Trách nhiệm |
|---|---|
| model/root/config.py | Config/validation/profile, artifact identity, tokenizer/template references |
| model/root/model.py | Load/inference, structured decode adapter, public snapshot → decision; không dispatch/state writes |
| model/root/train.py | QLoRA/loss/masking, optimizer/scheduler, resume, checkpoint, merge/export và manifest |

Format-only warm-up dùng `asr_json_form_20k.prompt_completion.jsonl` để học cú pháp JSON; manifest phải ghi `format_only=true`, `decision_eligible=false`, `train_eligible=false`. Nó không phải root-sft/2.0 và không được dùng để tuyên bố decision quality.

Không dùng model embedding hoặc BM25 để xếp hạng tool trong runtime. Root Nemotron-Mini-4B-Instruct là model chính; Qwen đã bị loại khỏi artifact chính thức. Executor implementation chỉ được nạp khi call dispatch.

Distill gọi model code, không có vòng train thứ hai. Runtime nhận predictor qua injection, không import training. Python global theo quy trình user; không tự đổi virtualenv/WSL.

### 11.3. Profile thử nghiệm, không phải benchmark đã đạt

NF4 + double quant, BF16 nếu probe pass; LoRA r16/alpha32/dropout0.05, q/k/v/o/up/down (Nemotron không có gate_proj); microbatch1/accum8, LR1e-4, 1–2 epochs, tổng sequence2048. Loss chỉ trên assistant decision target, prompt/padding mask -100. Dùng gradient checkpointing phù hợp stack đã kiểm; cache off khi train.

Trước full run: validate dataset, overfit controlled fixtures không chứa dữ liệu test, mask/EOS checks, resume RNG/optimizer/scheduler, memory probe seq2048. Không truncate schema/evidence/JSON để ép vừa; fail có kiểm soát hoặc chọn profile đã duyệt.

Checkpoint và export do model code ghi model/checkpoints/<run_id>/ và model/exports/<run_id>/; manifest ở model/manifests/. Dataset/audit ở data/datasets/. Không tự cleanup/xóa artifact ngoài retention được duyệt.

## 12. Module/file dự kiến

> **Trạng thái triển khai:** nhiều module đã có trong `distill/`, `model/root/`, `configs/`; các module còn thiếu/gap cụ thể được liệt kê ở §16. Tên file trong cây dưới đây vẫn là phân rã thiết kế, không phải danh sách đã tồn tại.

Đây là phân rã để coding sau, chưa phải file đã tồn tại:

```text
contracts/                 schema + serializer + fixtures runtime hiện hành
  distill/                 schema artifact scenario/review/lineage, tách runtime envelope

distill/
  distill.py               CLI điều phối, kiểm prerequisite trước mỗi stage
  config.py                endpoint references, paths, stage/profile settings
  scenarios.py             draft/version/public-private views
  teacher.py               role-isolated mock/endpoint adapters
  generate.py              rollout orchestration; khóa branching chưa chốt
  branches.py              clone/isolation/lineage; không default branch policy
  oracle.py                tổng hợp oracle verdict và evidence
  filter.py                eligibility/quarantine, không tự ACCEPTED
  review.py                JSONL export/import, hash/version/audit
  splits.py                connected components/leakage
  dataset.py               root-sft/2.0 conversion, validation/masking preparation
  train_qlora.py           gọi model/root/train.py
  evaluate.py              gọi public evaluation APIs
  export.py                gọi API export model

evaluation/
  sandbox.py               fake state/clock/resources, checkpoint/restore
  scenario.py              scenario fixture loader
  runner.py                episode runner interface
  metrics.py               SM/TM separated metrics
  task_packs/              capability fixtures, fake executors, independent oracles

model/root/                đúng model.py, config.py, train.py
tests/                     unit/integration/negative fixtures
```

Chỉ định module không tự cấp quyền tạo resource thực. Nếu cần thay cây dự kiến ở ARCH, phải đồng bộ trước coding thay vì để hai kiến trúc cùng có hiệu lực.

## 13. Trình tự coding và gate

> **Trạng thái triển khai:** các stage offline/mock đã làm một phần; stage real rollout/endpoint vẫn khóa. Bảng §16 ghi rõ phần nào đã có và phần nào còn thiếu.

1. **Artifacts/contracts:** scenario/review/lineage schema, serializers, public-private projections, JSONL roundtrip tests.
2. **Review:** export/import từng record, hash/stale/duplicate/idempotency/audit, edited target revalidation.
3. **Sandbox/core:** checkpoint/clone/isolation, task pack API và oracle fixture tests; không chạy OS thật.
4. **Teacher adapter:** mock role isolation trước; endpoint config sau khi user cung cấp; không API thật chưa có ngân sách.
5. **Branch policy:** chỉ implement/activate lựa chọn sau khi DA07 được chốt. Không dùng code placeholder silently-success.
6. **Rollout/data:** SM/TM role separation, TM-user replies, journaling/provenance, quarantine, leakage tests.
7. **Training:** chỉ khi dataset eligible; model trainer, resume/memory/masking tests, controlled pilot.
8. **Evaluation/export:** SM closed-loop, teacher comparison riêng, quantized regression, model/registry pairing.

Không tuyên bố pipeline end-to-end hoàn tất nếu stage 5 còn khóa. Có thể hoàn thiện/test module độc lập bằng fixture nhưng phải báo rõ mức bằng chứng.

## 14. Acceptance tests cho hạ tầng

> **Trạng thái triển khai:** nhiều test offline đã có trong `tests/test_distill_*.py` và `tests/test_split_inventory_gate.py`; các test cần endpoint/real rollout/OS thật chưa thể chạy và chưa được coi là pass.

Các ID DA-T* là test dự kiến bổ sung, không thay T*/ST* của Harness/skill:

| ID | Test |
|---|---|
| DA-T01 | CSV 50 câu: 10/20/20, audit replay, metric đúng khoảng; không coi CSV là train dataset |
| DA-T02 | Scenario chưa user ACCEPTED không rollout; edit scenario tạo version/review mới |
| DA-T03 | Private goal/oracle/original_request không lọt public snapshot hoặc TM-label prompt |
| DA-T04 | TM-user chỉ thấy branch-local dialogue; reply bịa/tiết lộ sai bị quarantine |
| DA-T05 | Clone cùng snapshot nhưng mutations/events ở nhánh A không đổi nhánh B |
| DA-T06 | SM output không bị thay bằng TM; metric và provenance tách biệt |
| DA-T07 | Branch policy/ngân sách chưa chốt ⇒ real rollout không khởi chạy |
| DA-T08 | Task pack thiếu executor/oracle ⇒ không sinh nhãn đúng giả |
| DA-T09 | JSONL accept từng record, stale hash/duplicate ID/invalid edit bị chặn; import lặp không nhân đôi |
| DA-T10 | Scenario accepted không tự accept sample; candidate fail oracle không vào train |
| DA-T11 | Nhánh/biến thể chung nguồn không vượt split boundary; held-out tool alias không leak |
| DA-T12 | TM-user reply không thành assistant label; rejected proposal/CoT không thành target |
| DA-T13 | Teacher adapter mock không mạng; key không log; provider lỗi không fallback âm thầm |
| DA-T14 | Target-only loss, EOS, no truncation, backward/resume, artifact hashes được kiểm |
| DA-T15 | Eval SM riêng, quantized eval lại, runtime safety gates không bị bypass |
| DA-T16 | Hard gate không bị score cao vượt qua; feasibility unknown không bị coi là proven impossible |
| DA-T17 | Hỏi lại/đọc state/verification có ích được tính tiến triển; không prune chỉ vì khác chuỗi mẫu |
| DA-T18 | Equivalent-state merge giữ lineage, không gộp sai quyền/provenance/pending calls |
| DA-T19 | Budget pruning báo coverage/censoring, không được tính thành công hoặc che failure của SM |
| DA-T20 | CSV v2 đúng 40–60/60–85%, audit replay; lỗi không chủ yếu bỏ dấu, không tuyên bố là WER hoặc ASR thực |
| DA-T21 | Training registry chặn shell/write/open-app/browser dù production có quyền; effect read giả không vượt executor audit |
| DA-T22 | Path ngoài scope, symlink/junction escape, secret và runner output không lọt observation/TM payload |
| DA-T23 | Quyền đọc không tự cho upload; thiếu consent/endpoint policy ⇒ không request TM chứa dữ liệu local |
| DA-T24 | Replay dùng frozen observations; live-read drift được ghi và không giả là đối chứng cùng môi trường |
| DA-T25 | SM pin version suốt rollout, train offline; chỉ runner/model code ghi vùng artifact được phép |

Phần trăm schema/grounding và cổng chất lượng kế thừa RoadToDistillation; không suy 0 lỗi trong test hữu hạn thành an toàn tuyệt đối.

## 15. Những việc chưa được coi là hoàn thành

- Base URL/model ID TM đã được user cung cấp tại §10; auth protocol, provider phía sau gateway, model revision, usage và pricing vẫn chưa xác minh.
- DA07 đã chốt lịch fork/horizon/call cap/tie-break; trọng số/chuẩn hóa, trần token/chi phí và endpoint phải được cấu hình và duyệt trước real rollout.
- Task pack đầu tiên và tập scenario sản phẩm: chưa lấy CSV làm giới hạn/phạm vi thay user.
- Dữ liệu ACCEPTED để train: đã có dataset `decision_v6_nemotron_fit` (959 train/410 dev) và adapter `v6-nemotron4b-qlora-002` huấn luyện từ đó; đây là dữ liệu simulator-only, chưa phải bằng chứng production hoặc coverage đầy đủ. CSV 50 câu trước đây chỉ kiểm form, không phải root-sft trực tiếp.
- Real rollout/train end-to-end với TM thật, review workflow thật và endpoint adapter: chưa triển khai; xem §16.

Tài liệu này hoàn thiện phần thiết kế đã được xác nhận, không tuyên bố môi trường hiện tại đã có hạ tầng distill đầy đủ hoặc có thể chạy train ngay.

## 16. Trạng thái triển khai & phần còn thiếu (cập nhật 18/12/2026)

Bảng dưới đây tách rõ phần đã có code/offline với phần chưa triển khai hoặc chưa đủ điều kiện bật. Roadmap tổng và ưu tiên P0/P1/P2 nằm ở [product.md](product.md).

| Mảng | Đã có | Còn thiếu / blocker | Điều kiện hoàn thành |
|---|---|---|---|
| Real TM rollout | Mock teacher, request/response workspace, branch/config skeleton, `RunConfig` fail-closed | Chưa có adapter API trực tiếp; URL/model ID đã có ở §10 nhưng auth/usage/pricing chưa xác minh; chưa có per-request usage/token/cost accounting; chưa có trần token/scenario + cost cap được duyệt; chưa có durable budget/audit/crash recovery | User cấu hình endpoint + pricing + caps; adapter đo usage theo request; budget enforcement/reservation chống vượt trần; audit/coverage đầy đủ; rollout chỉ chạy khi fail-fast pass |
| Role/workspace isolation | Role tag trong request, mock isolation, test fixture | Isolation thật chưa được kiểm chứng: workspace lịch sử có nguy cơ đọc toàn bộ dữ liệu; transport API mới cần tách context/session theo role và kiểm secret/private không lọt payload | Workspace/phiên role-limited thật; test public/private projection trên artifact thật; không log secret; quyền truy cập được pin trong manifest |
| Local read-only + consent | Quy tắc §6.4, sandbox fake read, test read-only policy | Chưa có scope thư mục/cấu hình được user duyệt; chưa có symlink/junction guard, redaction secret, consent gửi dữ liệu ra TM, frozen observation corpus | User chốt phạm vi đọc + consent; implement allowlist/redaction/guard; test escape/secret; replay dùng frozen observations |
| Oracle/task packs | `distill/oracle.py` fixture, simulator đọc state, test gate | Oracle tổng quát và vector điểm tiến triển chưa có; chưa có task pack inventory đầy đủ/independent oracle cho mọi nhóm | Inventory task pack; oracle tất định có evidence; test positive/negative/inconclusive; task pack thiếu oracle bị quarantine |
| Review workflow | JSONL export/import, review store, approval/audit, test stale/duplicate/idempotency | Chưa có UI/tooling review từng sample hoàn chỉnh; chưa có revision-aware reaccept cho rejection; chưa có bằng chứng user duyệt từng sample trong môi trường thật | Workflow export → user ACCEPTED/REJECTED → import audit/revalidation; test sửa target/version; không tự ACCEPTED |
| Dataset/split/coverage | `decision_v6_nemotron_fit` 959 train/410 dev; split inventory/hash gate; exporter/validator | Dataset simulator-only, thiếu coverage confirmation/recovery/multi-task/ops/research/competing tool; chưa có held-out test độc lập đầy đủ; kiểm near-duplicate/alias ngữ nghĩa chưa tự động | Bổ sung coverage theo nhóm; kiểm leakage/near-duplicate/alias; eval held-out; user review từng sample trước export |
| Teacher endpoint adapter | Mock adapter/request workspace; guard real config | Chưa triển khai adapter API trực tiếp (timeout/cancel/schema fail-closed/retry-cost); URL/model ID đã cấu hình đích ở §10, còn thiếu xác minh auth/usage hook | Endpoint handshake khi user cung cấp; adapter không fallback âm thầm; retry không nhân đôi record; cost/usage ghi nhận |
| ASR train/distill | ASR inference adapter local (`faster-whisper-small`, CPU int8) | `model/asr/train.py` mới là contract biên và raise `NotImplementedError`; chưa có checkpoint Whisper HF trainable, dữ liệu ASR review, WER/CER benchmark | Dataset ASR review; train thử trên nguồn trainable; eval WER/CER trước/sau; pin artifact mới và không dùng checkpoint inference-only để train |
| Model export/eval | Adapter Nemotron QLoRA `v6-nemotron4b-qlora-002`, test 20/20 train | Chưa eval độc lập dev/held-out đầy đủ; chưa merge LoRA/export GGUF/Q4; chưa eval lại quantized; không còn model backup sau khi xóa Qwen | Báo cáo eval dev/held-out; sửa lỗi invalid/loop; export artifact + manifest/hash; eval quantized; quyết định rollback |

- Runtime mới dùng API trực tiếp theo §10; role isolation là public/private context projection và session/request riêng theo role, không mặc định gateway giữ context an toàn. Workspace JSONL không còn là dependency bắt buộc của transport đích, nhưng fixture/offline vẫn được giữ.

### 16.1. Ưu tiên xử lý trong hạ tầng distill

1. **P1-4 (blocker real rollout):** usage accounting, durable budget/audit, workspace isolation thật và cấu hình endpoint/caps do user duyệt.
2. **P1-5 (dữ liệu):** coverage task pack/oracle, review workflow từng sample, split/held-out và ASR train/WER.
3. **P1-1 (deploy model):** eval dev/held-out, merge/quantized eval, rollback.
4. **P2:** dọn code retrieval cũ và đồng bộ status lịch sử; các việc này không thuộc contract distill mới.

Các mục trên cần user chốt trước khi mở khóa real collection/train; không tự đặt mặc định cho endpoint, trọng số, token/cost cap hoặc quyền đọc dữ liệu local.
