# AI Voice Local — Kiến trúc hệ thống

Phiên bản: 1.5 — A–G đã duyệt; đã có implementation nền Harness/contract/test, chưa contract freeze. Ngày cập nhật: 12/12/2026.

Tên file chuẩn của bộ tài liệu này là `ARCHITETURE.md`, giữ theo tên được yêu cầu.

**Bộ source of truth kỹ thuật gồm 6 tài liệu, không lặp nội dung của nhau.** Bổ sung theo quyết định user: [frontend.md](frontend.md) sở hữu yêu cầu audio/UI pygame; [product.md](product.md) tổng hợp roadmap và trạng thái. Hai tài liệu này không tự đổi contract, quyền hoặc gate dữ liệu của sáu tài liệu kỹ thuật.

| Tài liệu | Sở hữu | Thắng khi xung đột về |
|---|---|---|
| `ARCHITETURE.md` (tài liệu này) | Kiến trúc tổng thể, khái niệm, ranh giới thành phần, cấu trúc dự án | Khái niệm và phân tầng |
| [HARNESS.md](HARNESS.md) | `root-step/2.0`, `root-decision/2.0`, `router/2.0`, `question/2.0`, `event/1.0`, `capability/1.0`, revision, quyền, scheduler, recovery | Contract và hành vi Harness |
| [SKILL.md](../SKILL.md) | Namespace skill, định dạng `SKILL.md`, `resource.json`, compile, `skill_created` | Skill và resource |
| [RoadToDistillation.md](RoadToDistillation.md) | Lộ trình distill, dataset `root-sft/2.0`, QLoRA, cổng đánh giá | Dữ liệu train và quy trình model |
| [DistillationAchirtechture.md](DistillationAchirtechture.md) | Hạ tầng training: scenario, TM role, branch, review JSONL, split, export | Quy trình/hạ tầng distillation |
| [DataTemplate.md](DataTemplate.md) | Form câu user mô phỏng transcript ASR và audit nhiễu | Form utterance; không phải contract runtime |

Nguyên tắc dữ liệu và đánh giá có hiệu lực nằm trong RoadToDistillation.md và DistillationAchirtechture.md. RoadToTrainModel.md chưa có trong repo, không phải dependency để triển khai và không dùng để suy diễn yêu cầu.

## 1. Vai trò và phạm vi

Tài liệu định nghĩa kiến trúc từ thu âm đến phản hồi và điều kiện hoàn tất task. Đây là source of truth cho bản rebuild, không phải mô tả hệ thống đã triển khai hoặc cam kết về chất lượng model hiện có. Không suy diễn rằng tài liệu kiến trúc cũ đã được khôi phục.

Hệ thống là trợ lý giọng nói chạy local: nhận mục tiêu, kiểm tra khả năng và thông tin hiện có, bổ sung thông tin qua tool hoặc user, thực hiện, quan sát và tiếp tục. Root model chọn bước tiếp theo. Harness giữ trạng thái chính thức và quyết định thao tác có được thực thi hay không.

Pipeline cơ bản:

`Microphone → audio frontend → ASR → turn router → task context → root model → Harness → tools → observations → root model → phản hồi text/TTS`.

NLU cũ không còn là bộ phân loại bắt buộc đứng giữa ASR và executor. Có thể giữ nó làm baseline đánh giá hoặc đường xử lý lệnh đơn giản trong tương lai; không thêm một đường thực thi bỏ qua Harness.

### 1.1. Quy ước

- **BẮT BUỘC**: invariant của thiết kế, được kiểm bằng code hoặc test.
- **Mặc định triển khai**: lựa chọn ban đầu có thể thay qua config và phải ghi version.
- **Chưa chốt**: không được trình bày như quyết định của user hoặc chỉ số đã đo.
- JSON trong tài liệu là giao thức nội bộ. User nói hoặc nhập ngôn ngữ tự nhiên, không phải soạn JSON.
- Thêm tool không được yêu cầu sửa khung root contract; thay đổi ý nghĩa trường trong contract phải tăng major version.

### 1.2. Quyết định đã xác nhận

| ID | Quyết định | Hệ quả triển khai |
|---|---|---|
| D01 | Các lượt hội thoại được xử lý lần lượt, không tự dùng chéo ngữ cảnh | Router xử lý turn theo thứ tự; root chỉ nhận context task đã gắn |
| D02 | Task chờ làm rõ không chặn task mới đã rõ | Waiting queue tách khỏi ready queue |
| D03 | Nếu task mới cũng cần làm rõ thì vào hàng chờ | Question queue có thứ tự, mỗi câu hỏi có task ID |
| D04 | Phải nói/chọn rõ task nào khi trả lời hoặc sửa task | Không gắn “30”, “đồng ý”, “cái đó” vào task gần nhất bằng phỏng đoán |
| D05 | Task hoặc bước độc lập được chạy song song | Scheduler kiểm dependency và tài nguyên trước khi dispatch |
| D06 | Học từ lời sửa được tự lưu, có hoàn tác | Memory có nguồn, phạm vi, version, lịch sử hoàn tác; không hỏi lưu mỗi lần |
| D07 | Tham chiếu task đã hoàn tất được giữ đến khi tắt phiên ứng dụng/máy | Không xóa task khỏi session chỉ vì đã chạy xong; không dùng TTL để chọn task |
| D08 | Cho phép restart và phục hồi | Lưu journal; đối soát thao tác chưa rõ kết quả trước khi chạy lại |
| D09 | Phản hồi khi task hoàn tất; cho phép hỏi user | Notification/TTS queue và question queue thuộc Harness |

D01 và D05 áp dụng ở hai tầng khác nhau: việc tiếp nhận, gắn turn và commit cập nhật task có thứ tự; executor được chạy bất đồng bộ khi độc lập. Một task vẫn có nhiều turn, nhưng chỉ những turn đã chỉ rõ task đó mới được nối vào cùng context.

### 1.3. Chưa chốt và mặc định kỹ thuật

**Đã chốt** (chi tiết ở `HARNESS.md`, `SKILL.md`, `RoadToDistillation.md`): hardware đích là RTX 4060 Laptop 8 GB + 32 GB RAM (D10); không pretrain từ đầu, dùng pretrained rồi distill (D14/D15); Harness được tự commit COMPLETED khi đủ evidence (D11); skill gốc thuộc MVP (D12); user là người review dữ liệu (D13); resource manifest là `resource.json`.

**Đã có lựa chọn triển khai:** root Nemotron-Mini-4B-Instruct + adapter `v6-nemotron4b-qlora-002`; ASR local `Systran/faster-whisper-small` đang chạy CPU int8. Đây chưa phải chứng nhận chất lượng production. **Chưa chốt:** TTS engine, backend capture audio và chỉ tiêu latency/accuracy sản phẩm; hiệu chỉnh trên pilot/dev và đóng băng trước release eval. Frontend theo [frontend.md](frontend.md): pygame tối giản, push-to-talk, text phản hồi và đổi màu theo trạng thái; không lấy text-input UI làm MVP mặc định.

Mặc định kỹ thuật của baseline: một local user; ưu tiên adapter hệ điều hành Windows cho MVP; UI pygame với push-to-talk và hiển thị phản hồi text; text input vẫn dùng được ở test/CLI nhưng không phải UI MVP đã chọn; wake-word là chế độ bổ sung; chỉ một root inference đang chạy tại một thời điểm, executors có concurrency riêng. Đây là mặc định thiết kế, không phải giới hạn model lâu dài.

## 2. Khái niệm và ranh giới dữ liệu

| Khái niệm | Định nghĩa |
|---|---|
| Utterance | Một đoạn âm thanh đã xác định điểm bắt đầu/kết thúc |
| Turn | Một lượt user được chốt transcript hoặc một lượt trả lời của hệ thống; có ID |
| Task | Mục tiêu có trạng thái và tiêu chí hoàn tất; có thể kéo dài qua nhiều turn |
| Step | Một bước quyết định hoặc thao tác thuộc task |
| Tool/capability | Thao tác đã đăng ký executor, schema, quyền, tác động và cách xác minh |
| Skill | Quy trình có version, kết hợp khả năng đã có, kèm điều kiện và thông tin cần bổ sung |
| Observation | Kết quả đọc/thực thi có nguồn, thời điểm, revision và trạng thái tin cậy |
| Session cache | Tham chiếu trong phiên; giữ cả task đã xong đến khi kết thúc phiên |
| Durable memory | Alias, sở thích và kỹ năng được rút ra, lưu có version để dùng phiên sau |
| Goal | Kết quả mong muốn bằng mô tả và tiêu chí hoàn tất, không bị giới hạn bởi head phân loại cố định |

Một turn nhiều yêu cầu được intake tách segment trước routing (HARNESS §6.4). Giữ turn gốc/raw text, segment ID và explicit target riêng; Harness resolve span từ ref/quote, model không sinh offset. Route segment theo thứ tự, không tách theo dấu phẩy hay suy target từ segment khác. Chung mục tiêu/dependency thật ⇒ một task nhiều step; độc lập ⇒ task riêng. Không rõ ranh giới ⇒ hỏi trước dispatch.

Sự cô lập task là cô lập ngữ cảnh hội thoại và quyền sửa trạng thái, không phải giả định các task không cùng tác động tới hệ điều hành. Âm lượng, clipboard, cửa sổ foreground và thiết bị là tài nguyên chung cần scheduler quản lý.

## 3. Thành phần và trách nhiệm

```mermaid
flowchart TD
    A["Microphone và audio frontend"] --> B["ASR và transcript"]
    B --> C["Router và Task Store"]
    C --> D["Context Builder"]
    R["Registry và memory liên quan"] --> D
    D --> E["Root model"]
    E --> F["Validator và scheduler"]
    F --> G["Executors"]
    G --> H["Observations và journal"]
    H --> C
    F --> I["Câu hỏi và phản hồi TTS"]
    I --> U["User"]
    U --> A
```

| Thành phần | Sở hữu | Không được tự làm |
|---|---|---|
| Audio frontend | Luồng âm thanh, segmentation, metadata | Chọn task từ âm lượng hoặc người nói suy đoán |
| ASR | Transcript, timestamp, quality metadata nếu có | Xác nhận thao tác đã thực hiện |
| Router | Gắn turn với task/question đã chỉ rõ | Dùng task gần nhất thay cho tham chiếu thiếu |
| Task Store | Trạng thái, revision, goal, dependencies, kết quả | Chấp nhận model ghi trực tiếp vào DB |
| Context Builder | Snapshot task và các nguồn liên quan | Nhét toàn bộ lịch sử mọi task vào prompt |
| Root | Đề xuất bước tiếp theo dựa trên input | Tự gọi OS, tự cấp quyền, tự ghi thành công |
| Validator/resolver | Kiểm schema, nguồn parameter, entity, revision | Đoán parameter chưa có bằng chứng |
| Scheduler | Locks, dependency, hàng đợi, retry | Tin tuyên bố “độc lập” của model mà không kiểm |
| Executor | Thực thi khả năng đã đăng ký | Diễn giải một mục tiêu tự do thành lệnh tùy ý |
| Memory service | Học có nguồn, scope, version, undo | Coi lời tool/web là sở thích user |
| Skill compiler | Biên dịch `SKILL.md` → compiled, kiểm S1–S20 + P1–P5 | Tự tạo resource, tự nâng quyền, tự đặt `validated` |
| Permission gate | Ánh xạ effect → policy, phát/thu confirmation token | Coi confirmation là cấp quyền, nới `permission_scope` |
| Response service | Text/TTS gắn task, trạng thái phát | Báo hoàn tất khi chưa có kết quả xác minh |

## 4. Thu voice, ASR và tạo turn

### 4.1. Thu âm

Audio service chạy theo chế độ được cấu hình: push-to-talk hoặc wake-word + VAD. Thiết bị đầu vào được chọn rõ và có đường đổi thiết bị trên UI. Thu waveform cùng sample rate, số kênh, thời gian bắt đầu/kết thúc và utterance ID.

Resample/downmix về đúng cấu hình checkpoint ASR. Không hardcode 16 kHz nếu checkpoint yêu cầu khác. Chuẩn hóa biên độ và lọc nhiễu chỉ khi đã đo không làm giảm chất lượng ASR; giữ metadata của bước biến đổi.

VAD/endpointing quyết định utterance final. Streaming transcript chỉ dùng hiển thị; không thực thi từ partial transcript. Chặn segment quá ngắn, im lặng, audio lỗi hoặc quá dài theo config, và phản hồi rõ nếu không thu được yêu cầu.

### 4.2. ASR

ASR adapter nhận waveform, trả transcript cuối, timestamp và chỉ số chất lượng nếu checkpoint hỗ trợ. Trường confidence không có phải là absent/null; không tự tạo số xác suất.

Giữ `text_raw` nguyên văn; tạo `text_normalized` riêng cho tìm kiếm/so khớp. Không dùng normalization để thay nội dung cần gõ, query nguyên văn, đường dẫn hoặc mã định danh. Lỗi ASR tại tên task, số, tên file cần được giải quyết bằng đọc state/hỏi lại khi không đủ bằng chứng.

ASR tốt không bảo đảm task đúng. Đánh giá ASR độc lập và đánh giá toàn pipeline trên audio; không chỉ dùng CER/WER để kết luận hệ thống gọi tool đúng.

### 4.3. Voice đến khi TTS hoặc task đang chạy

Luồng thu âm có thể tiếp tục nhận utterance; mỗi utterance final vào turn queue. Không tự hủy task đang chạy chỉ vì có tiếng nói mới. Không trộn transcript giữa hai utterance.

Mặc định thử nghiệm: push-to-talk làm giảm/tạm ngưng phát TTS trong lúc thu; sau đó tiếp tục hàng phản hồi. Với always-listening, cần echo control và test chống tự thu giọng TTS trước khi bật. Mức độ barge-in, wake-word và acoustic echo cancellation là cấu hình audio cần benchmark, không thay đổi quy tắc task.

## 5. Multi-turn và định tuyến task

### 5.1. Quy tắc tham chiếu rõ

Mỗi task có ID máy và nhãn đọc được, ví dụ `task_12`, “Tác vụ 12 — đặt âm lượng”. UI cho phép chọn task, microphone theo task hoặc nút trả lời câu hỏi; lựa chọn này tạo metadata explicit target tương đương nói rõ task.

Ở kênh voice chung, user phải nêu số hoặc tên task đủ để phân biệt. Hệ thống cũng nêu nhãn task khi hỏi và khi phản hồi. “Tác vụ 12, đặt 30” là câu trả lời hợp lệ; “30” đơn lẻ chưa được gắn vào task, kể cả chỉ có một câu hỏi đang hiện.

Nếu thiếu target, Harness hỏi task nào và giữ turn trong routing buffer. Câu hỏi định tuyến này không thay đổi task nghiệp vụ. Không điền slot, đổi goal hay thực thi cho tới khi target được xác định.

Nếu ASR nhận sai hoặc tên trùng nhau, đưa các nhãn phù hợp để user chọn. Root hỗ trợ nhận diện ý định tham chiếu chỉ được thấy danh sách ID/label tối thiểu; không được đọc payload các task khác để đoán câu trả lời.

### 5.2. Router contract

**Contract đầy đủ ở [HARNESS.md](HARNESS.md) §6 (`router/2.0`)**: schema đóng, enum `route_type`, `explicit_target`, luật RT1–RT6 và ví dụ. Tài liệu này chỉ giữ nguyên tắc: router gắn turn với task/question đã được chỉ rõ hoặc đưa vào routing buffer; **không** đoán task gần nhất; **không** quyết định thực thi.

`route_type` thuộc `new_task`, `reply`, `update`, `cancel`, `clarify_route`. `new_task` không cần target cũ; reply/update/cancel bắt buộc target tồn tại và explicit reference từ UI hoặc đoạn user nói. Target question phải thuộc đúng task. Nếu một task có nhiều câu hỏi đang mở thì cần xác định cả câu hỏi, không chỉ ID task.

Nếu user sửa parameter đã được dùng để xin xác nhận, câu xác nhận trước không còn hiệu lực. Confirmation token phải gắn task ID, action/arguments hash và phiên bản câu hỏi; một câu “đồng ý” thiếu target không cho phép thực thi. Xác nhận không tự cấp quyền cho capability chưa được đăng ký.

Root có thể được dùng làm bộ đề xuất routing ở chế độ riêng; input routing chỉ gồm turn và chỉ mục nhãn task/question. Harness xác thực kết quả trước khi dựng root-step input. Không trộn routing decision với execution decision trong cùng output.

### 5.3. Các tình huống chuẩn

| Tình huống | Hành vi |
|---|---|
| A chờ user; B đủ rõ | A giữ WAITING_USER; B vào READY và có thể chạy |
| A chờ user; B cũng thiếu thông tin | Tạo câu hỏi B, vào question queue sau câu hỏi đã xếp |
| “30” trong voice chung | Hỏi user đang nói đến task nào; không đoán A |
| “Tác vụ B, dùng thư mục Downloads” | Gắn chỉ với B, kể cả A được hỏi gần hơn |
| Câu trả lời đến sau khi câu hỏi bị thay thế | Không áp dụng question version cũ; thông báo và hỏi lại đúng nội dung |
| Update task đang có tool chạy | Commit yêu cầu sửa vào task revision; chỉ áp dụng bước chưa dispatch, đối soát bước đang chạy |
| Sửa task đã hoàn tất | Tạo task mới có `derived_from_task_id`; giữ lịch sử cũ bất biến |
| Hủy task | Cancel pending work; yêu cầu executor dừng nếu hỗ trợ; xác minh phần đã tác động |
| Yêu cầu mới không có target và đủ nghĩa | Tạo task mới, không tự coi là nối tiếp task trước |

### 5.4. Question queue

Mỗi câu hỏi có ID do Harness cấp, `kind` (`business`/`confirmation`/`routing`), nội dung, `missing_fields`, danh sách lựa chọn, `version` và trạng thái `queued/presented/answered/superseded/cancelled`. **Câu hỏi `business`/`confirmation` có task ID; câu hỏi `routing` thì không** (`task_id = null`, gắn `turn_id`). Chi tiết và luật Q1–Q7 ở [HARNESS.md](HARNESS.md) §7. Một task tối đa một câu hỏi nghiệp vụ và một confirmation đang mở.

Routing question gắn turn_id và segment_id; tối đa một routing question mở mỗi segment theo HARNESS Q3. Chỉ một câu hỏi được phát TTS tại một thời điểm. Các câu hỏi khác vẫn hiển thị trong UI; user có thể trả lời chúng trước bằng explicit target. `question_tts` phát FIFO và **không bị notification ngắt**; `notification_tts` ưu tiên thấp hơn và chỉ phát khi không có câu hỏi đang presented ([HARNESS.md](HARNESS.md) §13.3).

Không dùng thời gian hết hạn để tự gán đáp án hoặc xóa tham chiếu. Khi sự kiện làm câu hỏi không còn đúng, đánh dấu superseded và tạo câu hỏi mới nếu cần. Câu hỏi làm rõ khác với xác nhận quyền thực thi; chúng có purpose và lifecycle riêng.

## 6. Task lifecycle, event và lưu trữ

Task tối thiểu có `task_id`, `label`, `created_by_turn_id`, goal, acceptance criteria, status, revision, facts có nguồn, open questions, step graph, result summary và references. Mọi thay đổi ghi event append-only cùng event ID, task ID, causation ID, timestamp UTC và payload version.

Acceptance criteria được dựng từ yêu cầu đã xác định và cách kiểm chứng của capability/skill. Model không được tự giảm tiêu chí để finish success; thay đổi phạm vi cần có user event chỉ rõ task và tăng revision. Goal chưa đủ rõ được giữ ở trạng thái cần làm rõ, không tự thêm hành động user chưa yêu cầu.

| Trạng thái | Ý nghĩa | Chuyển tiếp điển hình |
|---|---|---|
| CREATED | Đã nhận yêu cầu | READY hoặc WAITING_USER |
| READY | Đủ dữ liệu để quyết định bước tiếp | RUNNING, WAITING_USER, BLOCKED |
| RUNNING | Đang suy luận/thực hiện/kiểm chứng | READY, WAITING_TOOL, WAITING_USER, COMPLETED, FAILED |
| WAITING_TOOL | Có tool bất đồng bộ chưa xong | READY hoặc FAILED sau đối soát |
| WAITING_USER | Chờ câu trả lời gắn đúng task | READY; hoặc CANCELLED |
| BLOCKED | Thiếu khả năng/nguồn lực, không thể tiến triển hiện tại | READY khi có sự kiện mới; hoặc FAILED/CANCELLED |
| RECOVERING | Đang đối soát sau restart/mất kết nối | READY, WAITING_USER, BLOCKED hoặc trạng thái terminal |
| COMPLETED | Tiêu chí hoàn tất đã được xác minh | Không sửa lịch sử; follow-up tạo task mới |
| FAILED | Task kết thúc không đạt mục tiêu | Giữ kết quả từng phần, phản hồi lý do |
| CANCELLING | Đã yêu cầu dừng, chưa xác nhận executor đã dừng | CANCELLED hoặc FAILED sau đối soát |
| CANCELLED | Hủy được công việc còn lại | Giữ dấu vết tác động đã xảy ra |

Trạng thái cấp task là tổng hợp từ steps; một nhánh đang chờ user không nhất thiết chặn nhánh độc lập đã đủ rõ. Nếu còn bước có thể chạy thì task chưa cần tổng hợp thành WAITING_USER. Không đánh dấu COMPLETED khi còn câu hỏi hoặc bước bắt buộc chưa giải quyết.

Session cache giữ label, facts và pointers đến task đã xong đến hết phiên. Journal phục hồi nằm trên đĩa và không đồng nghĩa mọi task cũ tự trở lại context. Sau restart, tác vụ chưa xong vào RECOVERING; task hoàn tất chỉ được nạp lại khi có tham chiếu rõ. Sở thích/kỹ năng durable có vòng đời riêng và có thể dùng phiên sau.

## 7. Context Builder và bộ nhớ hữu hạn

Context builder dựng snapshot theo task, không đưa toàn bộ chat transcript. Thứ tự ưu tiên: policy/contract, goal và criteria, user message hiện tại, câu hỏi đang trả lời, facts có nguồn, tool results liên quan, capability definitions, skill/memory phù hợp, summary và pointers tới phần cũ.

Mỗi inference phải thỏa:

`tokens(system + task snapshot + tools + observations) + output_budget <= context_limit`.

Cắt theo cấu trúc: chỉ rút memory/observation/skill không bảo vệ và giữ ID để đọc lại; không cắt ngang JSON, schema, tiêu chí hoàn tất hoặc bỏ capability công khai. Không định dùng BM25/embedding top-k để chọn tool ở runtime: toàn bộ capability public trong registry được đưa vào snapshot để root trực tiếp quyết định. Executor binding nội bộ và permission scope không vào prompt; executor chỉ được nạp khi dispatch call. Nếu ngân sách context không đủ chứa đủ tool public và dữ liệu bảo vệ, trả `context_overflow` có kiểm soát, không âm thầm bỏ tool.

Facts ổn định tách khỏi snapshot trạng thái có revision. Thông tin ngoài web/tool là dữ liệu được dẫn nguồn, không phải chỉ dẫn được phép thay policy. Summary không biến suy đoán thành fact và không tự cấp quyền.

## 8. Root input/output contract

### 8.0. Trạng thái: ĐÃ ĐƯỢC THAY THẾ

Contract **có hiệu lực** là [HARNESS.md](HARNESS.md) §8 (`root-step/2.0`) và §9 (`root-decision/2.0`). Ví dụ JSON trong mục này là **bản 1.0 lịch sử**, giữ để đọc rationale — **không dùng để implement**.

Khác biệt chính so với 1.0: `context_revision` → `task_revision` + `snapshot_id`; `acceptance_criteria` là **object** `{criterion_id, text, required, verification}`; thêm `skills[]`, `task.steps[]`, `trigger.payload`, `latest_message.asr`, `observations[].observed_at/source_event_ids/resource`, `facts[].source_revision`; `argument_sources` có discriminator `kind`; business/routing question tách riêng; `finish` có thể do Harness tự commit (D11).

### 8.1. Input đầy đủ

Ví dụ dưới đây đã qua router: user chỉ rõ Tác vụ 12, Harness tìm đúng câu hỏi và bộ chuẩn hóa số cung cấp ứng viên có nguồn.

```json
{
  "contract_version": "root-step/1.0",
  "request_id": "req_006",
  "task_id": "task_12",
  "context_revision": 6,
  "trigger": {
    "type": "user_reply",
    "event_id": "evt_020"
  },
  "task": {
    "label": "Tác vụ 12 — đặt âm lượng",
    "goal": "Đặt âm lượng loa chính theo mức người dùng chọn.",
    "status": "READY",
    "acceptance_criteria": [
      "Âm lượng loa chính bằng mức được trả lời trong q_01."
    ],
    "facts": [
      {
        "key": "target_device",
        "value": "speaker_main",
        "source_ref": "obs_device"
      }
    ],
    "open_questions": [],
    "pending_calls": []
  },
  "latest_message": {
    "id": "msg_020",
    "text_raw": "Tác vụ 12, đặt ba mươi phần trăm.",
    "text_normalized": "Tác vụ 12, đặt ba mươi phần trăm.",
    "reply_to": "q_01",
    "explicit_target": {
      "task_id": "task_12",
      "surface": "Tác vụ 12"
    }
  },
  "observations": [
    {
      "id": "obs_device",
      "source": "device_catalog",
      "trust": "local_state",
      "resource_revision": 3,
      "data": {
        "device_id": "speaker_main",
        "available": true
      }
    },
    {
      "id": "obs_number",
      "source": "parameter_normalizer",
      "trust": "derived",
      "derived_from": [
        "msg_020"
      ],
      "data": {
        "surface": "ba mươi phần trăm",
        "value": 30,
        "unit": "percent"
      }
    }
  ],
  "capabilities": [
    {
      "name": "audio.set_volume",
      "version": "1.0.0",
      "description": "Đặt âm lượng tuyệt đối cho thiết bị đầu ra. Không phải tăng tương đối.",
      "input_schema": {
        "type": "object",
        "properties": {
          "device_id": {
            "type": "string",
            "description": "ID từ danh mục thiết bị hiện hành."
          },
          "level_pct": {
            "type": "integer",
            "minimum": 0,
            "maximum": 100
          }
        },
        "required": [
          "device_id",
          "level_pct"
        ],
        "additionalProperties": false
      },
      "output_schema": {
        "type": "object",
        "properties": {
          "device_id": {
            "type": "string"
          },
          "level_pct": {
            "type": "integer"
          }
        },
        "required": [
          "device_id",
          "level_pct"
        ],
        "additionalProperties": false
      },
      "execution": {
        "effect": "write",
        "resource_templates": [
          "audio.output/{device_id}"
        ],
        "idempotency": "keyed",
        "retry_policy": "reconcile_before_retry",
        "cancellation": "before_dispatch",
        "verification": "readback"
      }
    }
  ],
  "retrieved_memory": [],
  "recent_steps": [
    {
      "event_id": "evt_019",
      "type": "question_asked",
      "question_id": "q_01",
      "text": "Tác vụ 12 — đặt âm lượng: bạn muốn mức bao nhiêu phần trăm?"
    }
  ],
  "budget": {
    "remaining_model_steps": 8,
    "remaining_tool_calls": 8,
    "remaining_context_tokens": 1800
  },
  "policy": {
    "external_search_enabled": true,
    "cross_task_context": "explicit_reference_only"
  }
}
```

Các trường top-level là bắt buộc; mảng có thể rỗng, `latest_message` có thể null khi trigger là tool result. `trigger.type` thuộc `user_request`, `user_reply`, `tool_result`, `recovery`, `resource_changed`, `validation_error`, `finish_rejected`. `request_id` do Harness cấp; `task_revision` là revision của task tại thời điểm dựng snapshot ([HARNESS.md](HARNESS.md) §5). **Ví dụ trong mục này dùng tên field của bản 1.0** (`contract_version`, `context_revision`); bản có hiệu lực dùng `schema_version`, `task_revision` và `snapshot_id`.

`observations.data`, tool arguments và skill variables là JSON động theo schema riêng. Unknown field trong root envelope bị từ chối; tool có field mới hợp lệ không bị coi là lỗi nếu phiên bản schema đã đăng ký hỗ trợ.

### 8.2. Output chung

Output có đúng sáu trường: `schema_version`, `request_id`, `task_id`, `task_revision`, `decision`, `evidence_refs` (bản 1.0 gọi hai trường đầu/cuối là `contract_version` và `context_revision`). request_id/task_id/task_revision phải khớp input; schema_version dùng contract output riêng, không echo tên contract input. Output chỉ có một decision, không chứa chuỗi suy nghĩ nội bộ. `evidence_refs` chỉ được tham chiếu message/observation/memory/step đã nằm trong snapshot.

| decision.type | Payload bắt buộc ngoài type | Ý nghĩa |
|---|---|---|
| ask_user | question | Thiếu ý định, lựa chọn hoặc thông tin user phải cung cấp |
| call_tools | calls | Một hoặc nhiều lời gọi hiện đã đủ argument |
| report_blocked | reason_code, message, missing_capabilities | Không có bước khả thi trong khả năng/điều kiện hiện có |
| finish | outcome, message, criteria_results | Đề nghị kết thúc task; Harness kiểm chứng trước khi commit |

`question` có text, purpose, missing_fields, choices, allow_free_text. Purpose thuộc missing_argument, ambiguity, confirmation, clarification. Choices là các object id/label; text phải nêu nhãn task. Harness cấp question ID và kiểm quyền nếu purpose=confirmation.

`calls` là mảng không rỗng. Mỗi phần tử có proposal_id, name, version, depends_on, arguments, argument_sources. Proposal ID chỉ duy nhất trong response; Harness cấp call/step ID bền vững. `depends_on` là mảng proposal ID trong cùng batch; mọi dependency phải tồn tại, không self-edge/cycle, và chỉ chạy khi prerequisite succeeded/verified theo policy tool. Mảng rỗng không đồng nghĩa scheduler bắt buộc chạy song song. Tool schema quy định arguments hợp lệ.

`argument_sources` ánh xạ JSON Pointer của từng argument sang ref và pointer trong input; literal trích từ user dùng ref và span với start/end là offset Unicode code point, end exclusive, trên text_raw. Giá trị dẫn xuất cần observation từ resolver hoặc transform đã đăng ký. Không dùng offset byte UTF-8 thay cho offset ký tự. Với argument object/list, có thể tham chiếu nguyên object/list nếu nguồn cùng cấu trúc, hoặc từng leaf; không được bỏ nguồn của phần tử quan trọng.

Một batch chỉ chứa các lời gọi đã đủ dữ liệu; không dùng placeholder cho kết quả tương lai. Dependency thứ tự như “mở project rồi chạy test” có thể được khai báo khi arguments của cả hai đã có; bước cần giá trị từ output chưa có phải đợi observation rồi inference tiếp. Scheduler vẫn có thể serialize batch vì locks dù model đề xuất cùng lượt.

Finish outcome thuộc success, partial, failed. Criteria_results gồm criterion_index, status (met/unmet/unknown), evidence_refs. Tiêu chí chưa đạt không được biến thành success; partial/failed vẫn phải báo công việc đã làm và phần còn lại. Hủy là thao tác Harness, không dùng finish để giả lập đã dừng executor.

### 8.3. Các output minh họa

Hỏi mức âm lượng khi request `req_005` có `msg_018` nhưng chưa có mức:

```json
{
  "contract_version": "root-step/1.0",
  "request_id": "req_005",
  "task_id": "task_12",
  "context_revision": 5,
  "decision": {
    "type": "ask_user",
    "question": {
      "text": "Tác vụ 12 — đặt âm lượng: bạn muốn mức bao nhiêu phần trăm?",
      "purpose": "missing_argument",
      "missing_fields": [
        "audio.set_volume.level_pct"
      ],
      "choices": [],
      "allow_free_text": true
    }
  },
  "evidence_refs": [
    "msg_018"
  ]
}
```

Đề xuất thao tác cho input tại mục 8.1:

```json
{
  "contract_version": "root-step/1.0",
  "request_id": "req_006",
  "task_id": "task_12",
  "context_revision": 6,
  "decision": {
    "type": "call_tools",
    "calls": [
      {
        "proposal_id": "p1",
        "name": "audio.set_volume",
        "version": "1.0.0",
        "depends_on": [],
        "arguments": {
          "device_id": "speaker_main",
          "level_pct": 30
        },
        "argument_sources": {
          "/device_id": {
            "ref": "obs_device",
            "pointer": "/data/device_id"
          },
          "/level_pct": {
            "ref": "obs_number",
            "pointer": "/data/value"
          }
        }
      }
    ]
  },
  "evidence_refs": [
    "msg_020",
    "obs_device",
    "obs_number"
  ]
}
```

Tool result bên dưới là record do executor/Harness tạo, không phải output model:

```json
{
  "event_id": "evt_021",
  "task_id": "task_12",
  "step_id": "step_07",
  "call_id": "call_012",
  "causation_id": "req_006",
  "idempotency_key": "task_12/step_07/audio.set_volume/1",
  "capability": {
    "name": "audio.set_volume",
    "version": "1.0.0"
  },
  "status": "succeeded",
  "data": {
    "device_id": "speaker_main",
    "level_pct": 30
  },
  "verification": {
    "status": "verified",
    "method": "readback",
    "resource_revision": 4
  },
  "error": null
}
```

Harness ghi event, chuyển kết quả xác minh thành observation `obs_volume_verified`, dựng request `req_007` với context revision 8. Root có thể đề nghị hoàn tất:

```json
{
  "contract_version": "root-step/1.0",
  "request_id": "req_007",
  "task_id": "task_12",
  "context_revision": 8,
  "decision": {
    "type": "finish",
    "outcome": "success",
    "message": "Tác vụ 12: đã đặt âm lượng loa chính về 30%.",
    "criteria_results": [
      {
        "criterion_index": 0,
        "status": "met",
        "evidence_refs": [
          "obs_volume_verified"
        ]
      }
    ]
  },
  "evidence_refs": [
    "obs_volume_verified"
  ]
}
```

Không truyền state_after hoặc tiêu chí đánh giá bí mật vào root input. Runtime chỉ thấy observations mà tool thực sự trả về.

### 8.4. Tính bền trước thay đổi form

Serializer/parser dùng code, UTF-8, key order không có ý nghĩa. Validation thực hiện trước inference và sau decode. Thứ tự key, khoảng trắng và Unicode escape không được thay nghĩa. Không đòi user chỉnh JSON.

Model output invalid: không thực thi; lưu lỗi, cho tối đa một lượt sửa định dạng với error cụ thể trong baseline; nếu vẫn lỗi chuyển **FAILED** (không dùng `BLOCKED` cho lỗi model — xem [HARNESS.md](HARNESS.md) §9.5). Không dùng regex sửa tên tool, đoán giá trị hoặc silently drop argument để ép pass.

Có thể dùng constrained decoding khi backend hỗ trợ. Đây chỉ là bảo đảm cấu trúc; sai tool, sai nguồn, sai giá trị vẫn phải bị kiểm riêng. Một số runtime chỉ hỗ trợ một phần JSON Schema, vì vậy full validation phía Harness luôn bắt buộc [S1].

## 9. Parameter, entity resolution và confidence

Model chọn tool và đề xuất arguments, nhưng resolver chịu trách nhiệm xác định giá trị có căn cứ. Số/đơn vị, entity ID, thời gian, đường dẫn và nội dung nguyên văn có quy tắc riêng.

| Parameter | Quy tắc |
|---|---|
| Số và đơn vị | Parser có kiểm thử; không clip ngoài biên; phân biệt set với increment |
| App/device/file | Resolve sang ID từ danh mục; có nhiều ứng viên thì hỏi |
| Text nguyên văn | Copy từ raw text theo đoạn nguồn; không dùng bản sửa chính tả |
| Thời gian tương đối | Gắn timestamp và timezone tại lúc nhận; kiểm lại nếu task bị trì hoãn |
| Giá trị từ memory | Scope phải phù hợp, nguồn còn hiệu lực; user hiện tại luôn ưu tiên |
| Dữ liệu thiếu | Omit optional chỉ nếu schema cho phép; required thiếu thì đọc/tìm/hỏi |

Schema đúng không chứng minh ý định đúng. Kiểm nguồn số “30” vẫn chưa đủ nếu user đang phủ định; model phải hiểu ngữ nghĩa và bộ test phải đánh giá điều này. Evidence refs giúp truy vết, không phải bằng chứng tuyệt đối.

Không dùng confidence do model tự khai làm xác suất đúng. ASR confidence, retriever similarity, parser quality và decision correctness là các đại lượng khác nhau. Nếu thêm một bộ ước lượng độ tin cậy, phải hiệu chỉnh trên validation, báo error/coverage và không thay hard checks. Baseline contract không yêu cầu trường confidence.

## 10. Registry, kỹ năng và tìm kiếm thông tin

Capability record chứa name/version, mô tả, input/output schema, executor binding, side effects, resource lock templates, idempotency, timeout, cancellation, retry và verification. Executor binding là dữ liệu nội bộ, không phải code do root tùy ý sinh để chạy.

Thêm capability: triển khai adapter → khai báo schema → contract test và sandbox test → đăng ký version → đánh giá root với khả năng mới. Chỉ có mô tả mà chưa có executor thì capability chưa executable.

Không có bước xếp hạng tool BM25/embedding trong runtime: `public_capabilities()` chiếu toàn bộ tool public vào snapshot và root chọn trực tiếp. Authorization, validator và scheduler tiếp tục đọc registry đầy đủ. Khi số tool tăng khiến toàn bộ public schema vượt context, phải thiết kế discovery/contract mới có version và test, hoặc trả context_overflow; không tự quay lại top-k âm thầm.

Skill record có `skill_id/version`, trigger, variables, steps/dependencies, conditions, completion checks, provenance và trạng thái `validated/draft`. **Định dạng nguồn và quy tắc đầy đủ ở [SKILL.md](../SKILL.md)** — skill là dữ liệu Markdown, không phải code. Skill chia bốn namespace: `system.` (tài nguyên thiết bị), `ops.` (app/web), `research.` (tìm thông tin, read-only), và `skill_created` (meta). Thêm quy trình kết hợp tool cũ không bắt buộc thêm nhãn hoặc fine-tune. Skill tự học chỉ active khi cấu trúc, binding tool và cách kiểm chứng pass; phần không đủ bằng chứng giữ draft.

Tìm kiếm là capability read-only. Nguồn có thể là config local, tài liệu project, knowledge store hoặc web khi được bật. Tool search trả snippets, source URL/path và fetched_at; đọc nguồn phù hợp trước khi dùng. Không đưa toàn bộ history, audio hay dữ liệu nhạy cảm vào query chỉ để tìm hướng dẫn chung.

Thiếu lựa chọn chủ quan thì hỏi user; thiếu thông tin máy đọc được thì ưu tiên đọc. Search không tự biến một câu lệnh tìm trên web thành executor được phép chạy. Nếu cần thực thi command, adapter phải kiểm phạm vi dự án, working directory, arguments và policy.

## 11. Scheduler và xử lý xung đột thời gian thực

Mỗi task có mailbox và revision. Router commit các turn theo arrival sequence; root inference mặc định dùng một worker công bằng giữa các task. Executors chạy trong pool riêng, có giới hạn tổng và theo tài nguyên. Việc inference tuần tự không buộc công việc I/O/tool tuần tự.

Scheduler chỉ dispatch khi tất cả điều kiện đạt: dependency hoàn tất theo điều kiện yêu cầu; arguments hợp lệ; nguồn chưa bị superseded; task chưa hủy; quyền phù hợp; resource locks lấy được; snapshot revision còn dùng được.

Dependency graph là DAG của step, edge biểu diễn waits_for/success_required. Harness chuyển depends_on của batch và dependency của skill thành step IDs chính thức, đối chiếu thứ tự bắt buộc của yêu cầu, từ chối cycle và không dispatch bước có input tương lai chưa resolve. List order đơn thuần không tạo dependency. Một prerequisite thất bại không cho phép dependent step chạy với giá trị giả; phải ghi kết quả skipped/blocked cho step phụ thuộc.

Locks lấy theo thứ tự tài nguyên ổn định để tránh deadlock; unknown resource scope dùng khóa bảo thủ. Hai task cùng đổi âm lượng một thiết bị phải tuần tự; kiểm lại precondition trước task sau. Hai tác vụ dùng UI foreground cũng xung đột dù tên app khác. Đọc tài liệu local và đổi âm lượng có thể chạy song song nếu adapter khai báo không xung đột.

Root output mang `task_revision`. Nếu user sửa/hủy task trong lúc inference, kết quả cũ không được commit. Harness trả `stale_context`, dựng snapshot mới rồi suy luận lại. Mô hình revision đầy đủ ở [HARNESS.md](HARNESS.md) §5 (R1–R7). Resource revision được kiểm riêng vì state hệ điều hành có thể thay ngoài task.

Call đã dispatch không thể coi là chưa tồn tại: thay đổi yêu cầu chỉ ảnh hưởng bước chưa bắt đầu, hoặc tạo cancel/compensating step khi adapter hỗ trợ. Không tuyên bố rollback được mọi thao tác.

Các turn mới vẫn được nhận và định tuyến trong lúc executor chạy. Hủy có explicit target được Harness xử lý như control event, không phải chờ tool lâu hoàn tất mới ghi nhận. Dừng thực tế tùy capability; phản hồi phải phân biệt “đã yêu cầu dừng” và “đã dừng”.

## 12. Memory tự học và hoàn tác

Ba lớp tách biệt: task state, session reference cache và durable memory. Việc giữ memory có scope là chủ đích của tính năng học; không cho phép âm thầm sao chép facts chưa xác nhận của task A sang B.

Lời user sửa là nguồn để memory service đề xuất thay đổi. Hệ thống tự lưu thay đổi có phạm vi xác định, không hỏi lưu từng lần. “Lần này dùng 30” chỉ ảnh hưởng task; “khi học tôi thích 30” có thể thành preference cho activity=study. Nếu scope chưa rõ, giữ candidate có thể xem/hoàn tác và không áp dụng rộng cho task khác.

Ví dụ record có hiệu lực:

```json
{
  "memory_id": "mem_041",
  "version": 2,
  "kind": "preference",
  "status": "active",
  "scope": {
    "user_id": "local_user",
    "activity": "study",
    "device_id": "speaker_main"
  },
  "key": "preferred_volume_pct",
  "value": 30,
  "source_event_ids": [
    "evt_user_correction_041"
  ],
  "supersedes": {
    "memory_id": "mem_041",
    "version": 1
  },
  "undo_available": true
}
```

Mỗi thay đổi lưu previous version, nguồn user event, scope, nội dung và trạng thái active/draft/reverted. User có thể xem “đã học gì”, sửa hoặc hoàn tác. Undo memory khôi phục rule/version cho lần dùng sau; không tự hoàn tác side effect đã xảy ra trên máy. Task chưa dispatch phải revalidate nếu memory nguồn vừa bị thu hồi.

Memory active, đúng scope được project thành fact có memory_id/version/scope/source_event_ids/status/checked_at; argument dùng kind=fact, không thêm source kind. Revalidate trước dispatch nếu nguồn bị thu hồi/superseded (HARNESS §8.13).

User message hiện tại > lựa chọn cụ thể của task > preference phù hợp > default capability. Memory không được mở rộng quyền, tự tạo tool executable hoặc ghi đè policy. Trang web và tool logs không được coi là lời user sửa.

Không cập nhật trọng số model online từ mọi câu nói. Fine-tune/distillation là pipeline offline riêng, dùng dữ liệu đã kiểm duyệt theo RoadToDistillation.md.

## 13. Loop thực thi và điểm dừng

Pseudocode mô tả thứ tự, không phải source chạy trực tiếp:

```python
async def advance_task(task_id, trigger):
    snapshot = task_store.snapshot(task_id)
    if snapshot.is_terminal:
        return

    root_input = context_builder.build(snapshot, trigger)
    validate_root_input(root_input)
    proposal = await root.predict(root_input)
    validate_root_output(proposal, root_input)

    # Không giữ DB transaction/lock trong lúc inference.
    with task_store.transaction(task_id) as current:
        if current.task_revision != root_input.task_revision:
            enqueue_fresh_snapshot(task_id)
            return
        checked = proposal_validator.check(proposal, root_input, current)
        persist_accepted_decision_and_outbox(current, checked)

    # Outbox worker cấp locks và revalidate resource trước tool dispatch.
    scheduler.wake()
```

Không giữ root loop chạy chờ user. ask_user và tool bất đồng bộ lưu state rồi yield worker. Observation/reply mới đánh thức đúng task. Không polling model chỉ để hỏi “đã có kết quả chưa” khi executor có event completion.

Mặc định ban đầu để thử nghiệm: tối đa 12 model steps và 20 tool calls cho **một task (task lifetime, không reset theo request)** trước khi cần đánh giá lại; một lần sửa output format; tối đa một retry cho tool được adapter đánh dấu retryable sau đối soát. Đây là budget cấu hình, không phải ngưỡng chất lượng đã được user chốt. Sự kiện user không tự reset counter lỗi vô hạn; mọi lần cấp thêm budget phải có event. Chi tiết ở [HARNESS.md](HARNESS.md) §14.2.

Nhận diện vòng lặp bằng chữ ký tool + arguments + observation revision; lặp mà không có thông tin mới thì BLOCKED và nêu nguyên nhân. Không thưởng hay khuyến khích chạy hết budget. Waiting_user không tiêu thụ budget inference và không dùng timer để tự xóa task.

## 14. Lỗi, restart và idempotency

Ghi ý định dispatch bền vững trước khi gửi executor, ghi result sau khi nhận. Nếu process crash giữa hai bước, trạng thái là UNKNOWN/RECOVERING, không tự đánh dấu fail rồi chạy lại.

Khi phục hồi: đọc journal → kiểm trạng thái executor/job ID hoặc readback → phân loại succeeded/failed/still_running/unknown → cập nhật Task Store. Unknown side effect mà không có cách đối soát phải hỏi hoặc BLOCKED. Không retry mù thao tác gửi, xóa, thanh toán hoặc thao tác không idempotent.

Idempotency key do Harness cấp cho thao tác logic, giữ nguyên qua retry transport; thay parameter hoặc thao tác logic mới phải dùng key mới. Không tuyên bố exactly-once trên hệ điều hành nếu adapter không hỗ trợ dedupe/transaction.

Lỗi tool có code, retryable, message, evidence, partial_effects. Root được đọc lỗi để tìm bước tiếp nhưng không tự bỏ qua validator. Mất mạng khi search không cản local tool độc lập; báo nguồn chưa truy cập được và hỏi khi thông tin đó bắt buộc.

## 15. Phản hồi và TTS

Mỗi task terminal tạo notification có task ID, label, outcome, công việc đã làm và phần lỗi/chưa rõ. UI và TTS dùng cùng dữ liệu kết quả, tránh một bên báo thành công còn bên khác báo chờ.

TTS adapter nhận text, language/voice, speaking rate, pitch/gain nếu engine hỗ trợ. Không giả định mọi engine điều chỉnh được mọi trường; capability phải khai báo supported controls. Chưa chọn module TTS cụ thể.

Notification queue chống phát trùng bằng notification ID và serialize TTS. Nhiều task xong có thể gộp một thông báo nhưng phải nêu kết quả từng task. Câu hỏi ưu tiên hợp lý trước thông báo dài; không làm mất kết quả task đã xong. Nếu phát âm thanh lỗi, giữ text và trạng thái delivery failed để có thể phát lại.

Không nói “đã xong” chỉ vì tool trả exit code 0 nếu task yêu cầu trạng thái cụ thể chưa được kiểm. Informational task có tiêu chí bằng nội dung/citation; không bắt mọi task phải tạo side effect. Evidence phải có nội dung nguồn, thời điểm và quote hỗ trợ kết luận; URL đơn lẻ không đủ. Chưa có verifier tất định phù hợp thì dùng model finish qua validation, không tự nới AC1–AC5 để auto-complete (HARNESS §8.14).

## 16. Cấu trúc dự án dự kiến

### 16.1. Cây thư mục

```
smodel/                          ← project root (working directory)
├─ SKILL.md                      ← chuẩn skill, GLOBAL, agent-facing (đặt ở root có chủ đích)
├─ README.md
├─ .agent/
│  ├─ contract.md               ← RULES user đã chốt cho hành vi agent — MỌI AGENT PHẢI ĐỌC
│  └─ RulesForDeeepseek.md      ← quy tắc bổ sung cho agent
├─ docs/                         ← tài liệu thiết kế cho người đọc
│  ├─ ARCHITETURE.md             ← tài liệu này: kiến trúc tổng thể
│  ├─ HARNESS.md                 ← contract + triển khai Harness
│  ├─ RoadToDistillation.md      ← lộ trình distill + dataset
│  ├─ DistillationAchirtechture.md ← hạ tầng training (scenario/TM/branch/review/export)
│  ├─ DataTemplate.md            ← form utterance mô phỏng ASR, không phải runtime contract
│  └─ (chỉ tài liệu nguồn chuẩn; review/kế hoạch đặt ngoài docs/)
│
├─ runtime/                      ← Harness (Python, async)
│  ├─ __init__.py
│  ├─ harness.py                 ← event loop, orchestrate
│  ├─ eventlog.py                ← journal append-only, revision counter
│  ├─ tasks.py                   ← task store, transaction, commit()
│  ├─ router.py                  ← explicit binding, routing buffer
│  ├─ questions.py               ← business/confirmation/routing question
│  ├─ snapshot.py                ← context builder, token budget, snapshot_id
│  ├─ validate.py                ← V1–V21, criteria, evidence
│  ├─ resolve.py                 ← grounding: quote→offset, pointer, đơn vị
│  ├─ permissions.py             ← effect→policy, HMAC confirmation token
│  ├─ skills.py                  ← compile/load SKILL.md, projection, allowlist
│  ├─ resources.py               ← load resource.json, map resource→capability
│  ├─ scheduler.py               ← DAG, lease locks, outbox, retry
│  ├─ recovery.py                ← reconcile, dead-letter
│  ├─ memory.py                  ← preference/skill candidate, version, undo
│  ├─ responses.py               ← acknowledgment, notification + TTS queue
│  └─ audio.py                   ← capture, VAD, endpointing
│
├─ model/                        ← model code + artifact (ONLY nơi giữ quy ước 3 file Python)
│  ├─ asr/
│  │  ├─ model.py                ← ASR adapter
│  │  ├─ config.py               ← config, validation, builder
│  │  └─ train.py                ← dataset adapter, train/valid/export
│  ├─ root/
│  │  ├─ model.py                ← load backbone, serialize, structured decode
│  │  ├─ config.py               ← base ID/revision, tokenizer, limits, builders
│  │  └─ train.py                ← dataset convert, masking, SFT/eval/export
│  ├─ checkpoints/               ← CHECKPOINT sau distill lưu ở đây (không commit)
│  │  └─ <run_id>/{weights,optimizer,tokenizer,template,manifest.json}
│  ├─ exports/                   ← bản export GGUF/adapter để deploy (không commit)
│  └─ manifests/                 ← model_version + registry_version từng run
│
├─ resources/                    ← THƯ MỤC DÙNG CHUNG: code thực thi
│  ├─ audio.device/
│  │  ├─ resource.json
│  │  └─ device.py
│  ├─ audio.level/{resource.json, level.py}
│  ├─ system.state/{resource.json, state.py}
│  ├─ files.search/  files.open/  files.index/
│  ├─ clipboard/  text.transform/
│  ├─ proc.run/  proc.status/
│  ├─ app.catalog/  app.launcher/  browser.launch/
│  ├─ web.search/  web.fetch/
│  └─ skill.compiler/  skill.registry/  files.write/
│
├─ skills/                       ← mỗi skill một thư mục
│  ├─ _template/SKILL.md         ← mẫu cho skill_created (không compile)
│  ├─ system.audio.set_volume/{SKILL.md, fixtures/}
│  ├─ system.state.report/       system.file.find_open/
│  ├─ system.clipboard.summarize/  system.proc.run_tests/
│  ├─ ops.app.launch/            ops.web.open_url/
│  ├─ research.web.search/       research.web.read/  research.user.ask/
│  └─ skill_created/SKILL.md     ← draft thông tin, không executable/không bootstrap gate
│
├─ contracts/                    ← JSON Schema + serializer + fixtures
│  ├─ root-step-2.0.schema.json
│  ├─ root-decision-2.0.schema.json
│  ├─ router-2.0.schema.json
│  ├─ root-request-1.0.schema.json
│  ├─ turn-segments-1.0.schema.json
│  ├─ question-2.0.schema.json
│  ├─ event-1.0.schema.json
│  ├─ capability-1.0.schema.json
│  ├─ skill-compiled-1.0.schema.json
│  ├─ resource-1.1.schema.json   ← loader hiện hành, hỗ trợ clipboard
│  ├─ resource-1.0.schema.json   ← schema lịch sử
│  ├─ dataset-root-sft-2.0.schema.json
│  ├─ serialize.py              ← serialize_canonical / serialize_prompt
│  └─ fixtures/
│
├─ distill/                      ← hỗ trợ dữ liệu và điều phối distillation
│  ├─ (dùng dependency chung của dự án; không bắt buộc package riêng)
│  ├─ README.md                  ← cách chạy, biến môi trường, đường dẫn project
│  ├─ distill.py                 ← CLI: generate → filter → split → train → eval → export
│  ├─ scenarios.py               ← sinh/đọc scenario
│  ├─ harness_runner.py          ← Harness sandbox copy + fake executor → trajectory
│  ├─ generate.py                ← teacher trong sandbox
│  ├─ oracle.py                  ← G1–G5
│  ├─ filter.py                  ← rejection sampling
│  ├─ splits.py                  ← connected components
│  ├─ dataset.py                 ← root-sft/2.0 converter
│  ├─ train_qlora.py             ← điều phối gọi model/root/train.py; không có vòng train riêng
│  ├─ evaluate.py                ← closed-loop eval
│  └─ export.py                  ← điều phối API export của model; không tự triển khai export
│
├─ evaluation/                   ← sandbox và đo
│  ├─ sandbox.py                 ← fake capability, oracle state
│  ├─ scenario.py
│  ├─ runner.py
│  ├─ metrics.py
│  └─ report.py
│
├─ tools/                        ← CLI tiện ích
│  ├─ compile_skills.py          ← SKILL.md → skill.compiled.json
│  ├─ build_index.py             ← resource.json → resources.index.json
│  ├─ probe_hardware.py          ← D10: VRAM/RAM → profile
│  └─ review_data.py             ← D13: công cụ review của user
│
├─ configs/
│  ├─ profile.4060-8gb.toml
│  ├─ policy.toml
│  └─ audio.toml
│
├─ data/                         ← SINH RA, không commit; manifest muốn track cần ngoại lệ Git rõ ràng
│  ├─ cache/web/                 ← cache nội dung web (SKILL.md §10.5 R2)
│  ├─ journal/                   ← event journal
│  ├─ snapshots/                 ← snapshot bất biến (evidence refs)
│  └─ datasets/                  ← root-sft/2.0 + manifest (checkpoint KHÔNG ở đây)
│
└─ tests/
   ├─ test_contracts.py          ← schema + serializer
   ├─ test_harness.py            ← T01–T29
   ├─ test_skills.py             ← ST01–ST17
   ├─ test_resources.py
   ├─ test_recovery.py
   ├─ test_distill.py            ← oracle, split, leakage
   └─ fixtures/
```

### 16.2. Trách nhiệm từng thư mục

| Thư mục | Trách nhiệm | Nguồn chuẩn |
|---|---|---|
| `runtime/` | Harness: state, contract, quyền, khoá, recovery | HARNESS.md |
| `model/` | Code package (`asr`, `root` — **đúng 3 file**) **và** artifact: `checkpoints/`, `exports/`, `manifests/` | ARCH §16.3 + RoadToDistillation |
| `resources/` | Code thực thi dùng chung; manifest `resource.json` | SKILL.md §6 |
| `skills/` | Flow + allowed resources của từng skill | SKILL.md §5 |
| `contracts/` | JSON Schema đóng, serializer, fixture | HARNESS.md §3–§14 |
| `distill/` | Thư mục hỗ trợ: sinh trace, lọc, review, split, dataset, eval và điều phối API train/export của model | RoadToDistillation.md |
| `evaluation/` | Sandbox + oracle + metric | RoadToDistillation.md §12 |
| `tools/` | CLI: compile, index, probe, review | nhiều tài liệu |
| `configs/` | Profile hardware, policy, allowlist | HARNESS.md §11 |
| `data/` | Artifact runtime/dataset — **không commit** | — |
| `tests/` | Test ID T*, ST*, DS* trong tài liệu | HARNESS §19, SKILL §14 |

### 16.3. Quy ước ba file Python (chỉ `model/`)

`model/asr/` và `model/root/` **BẮT BUỘC** đúng ba file: `model.py`, `config.py`, `train.py`.

Không còn encoder embedding trong runtime; root model nhận toàn bộ capability public và trực tiếp chọn tool.

**BẮT BUỘC**: pipeline distill **không** thêm file thứ tư vào `model/root/`. Nó dùng thư mục hỗ trợ `distill/`. `model/root/train.py` sở hữu vòng train/loss/masking, checkpoint và export **ở mức model**, được `distill/train_qlora.py` gọi vào; không nhân đôi vòng train trong distill.

**BẮT BUỘC**: checkpoint và export **không** nằm trong `model/asr/` hay `model/root/`; chúng ở `model/checkpoints/` và `model/exports/`. Nhờ vậy package code luôn đúng 3 file bất kể số run.

Lý do: giữ model package thay được (swap backbone) mà không kéo theo pipeline dữ liệu, và ngược lại.

### 16.4. Chiều phụ thuộc (BẮT BUỘC)

```
contracts/  ← không import gì (chỉ dữ liệu)
model/      → contracts
resources/  → contracts
runtime/    → contracts
evaluation/ → runtime, contracts
distill/    → model/root/train.py, evaluation (public API), contracts
             → public API Harness qua adapter sandbox cách ly (PT3)
             ← không import runtime nội bộ tùy ý; không có vòng train thứ hai
tools/      → tất cả
```

**Cấm**: `contracts/` import `runtime/`; `runtime/` import `model/` hoặc `distill/`; `resources/` import `runtime/`. Đây là cách thực thi câu "Contract/runtime không nhập ngược training implementation".

### 16.5. Commit hay sinh ra

| Committed | Sinh ra (không commit) |
|---|---|
| `runtime/`, `model/` (trừ checkpoints/exports), `resources/`, `skills/`, `contracts/`, `distill/`, `evaluation/`, `tools/`, `configs/`, `tests/` | `data/*`, `skill.compiled.json`, `resources.index.json`, `model/checkpoints/*`, `model/exports/*` |

### 16.6. Nơi đặt tài liệu

| Tài liệu | Vị trí | Lý do |
|---|---|---|
| `ARCHITETURE.md`, `HARNESS.md`, `RoadToDistillation.md`, `DistillationAchirtechture.md`, `DataTemplate.md` | `docs/` | Tài liệu thiết kế nguồn chuẩn |
| `SKILL.md` | **project root** | Agent đọc đầu tiên; là entry point cho mọi agent |
| `skills/<id>/SKILL.md` | theo skill | Nguồn chuẩn của skill |
| `frontend.md`, `product.md` | `docs/` | Ngoại lệ được user yêu cầu rõ: đặc tả frontend và roadmap sản phẩm; không thay contract kỹ thuật |
| Review, kế hoạch, decision log khác | Ngoài `docs/`, chỉ tạo khi user yêu cầu | Không thay thế nguồn chuẩn |

### 16.7. Ranh giới trách nhiệm

Tên file là phân rã đề xuất; **ranh giới trách nhiệm là yêu cầu**. Model artifact phải đi cùng tokenizer, chat template, base revision, schema version và config; trọng số đơn lẻ không đủ mô tả toàn pipeline.

### 16.8. `distill/` hỗ trợ; `model/` sở hữu train và artifact

| ID | Luật |
|---|---|
| **DL1** | `distill/` là thư mục hỗ trợ của dự án; không yêu cầu standalone hoặc môi trường/dependency riêng. |
| **DL2** | Đường dẫn project đọc từ `PROJECT_ROOT` (env) hoặc `--project`; **cấm** hardcode đường dẫn máy. |
| **DL3** | Được import/gọi `model/root/train.py`, public API `evaluation/`, `contracts/` và public API Harness qua adapter sandbox cách ly theo PT3; cấm truy cập runtime nội bộ/DB production tùy ý. Runtime không import training. |
| **DL4** | Distill ghi dataset/audit dữ liệu trong `data/datasets/`; gọi API model để model ghi `model/checkpoints/<run_id>/`, `model/manifests/<run_id>.json`, `model/exports/<run_id>/`. Không ghi vào source `runtime/`, `skills/`, `resources/`, `contracts/`. |
| **DL5** | Layout checkpoint: `model/checkpoints/<run_id>/{weights.*, adapter/, optimizer.pt, tokenizer/, template.jinja, manifest.json}`. |
| **DL6** | **Không commit** `model/checkpoints/*` và `model/exports/*`; **commit** `model/manifests/<run_id>.json` (nhỏ, cần cho tái lập). |
| **DL7** | Export để deploy ghi vào `model/exports/<run_id>/`; rollback dùng đúng cặp `model_version` + `registry_version` trong manifest (HARNESS §3.5). |

### 16.9. Hai luồng production và training

```text
OFFLINE TRAINING
scenario/data → TM + simulator/evaluator → user review → dataset
             → train Nemotron → evaluate → export model artifact
                                       |
                                       v
AGENT PRODUCTION
voice/text → ASR/router → task context → Nemotron-after-distill predictor
                  ^                          |
                  |                      root-decision/2.0
                  |                          v
             observation ← executor ← Harness validate/permission/scheduler
```

| Luật | Nội dung |
|---|---|
| **PT1** | Production có agent Harness + predictor adapter + model artifact; không cần TM endpoint, dataset, trainer hoặc review UI. |
| **PT2** | Production **không import** `distill/`, trainer, simulator training hay branch controller. Training gọi public API model/evaluation/contracts và Harness sandbox theo PT3; không inject training vào production. |
| **PT3** | Training được tái sử dụng public API Harness qua adapter sandbox cách ly (ví dụ `distill/harness_runner.py`): project copy/registry fake, DB/journal riêng, không truy cập DB production hoặc executor OS thật. Private scenario/oracle/TM ở ngoài event loop và public snapshot. Không import runtime nội bộ tùy ý; runtime không import training. Test xanh của Harness không chứng nhận oracle. |
| **PT4** | Artifact bàn giao gồm weights/adapter + tokenizer/template + generation config + contract version + `model_version`/`registry_version` + hash; production chỉ nạp artifact đã kiểm chứng. |
| **PT5** | Composition root (`tools/`) inject predictor vào Harness; `runtime/` không import `model/` hoặc `distill/` (giữ §16.4). |

## 17. Kiểm thử chấp nhận kiến trúc

Các invariant sau phải pass tất cả ca kiểm thử tương ứng trước khi bật tác động thật. **Test ID có hiệu lực ở [HARNESS.md](HARNESS.md) §19 (T01–T29)**; skill có [SKILL.md](../SKILL.md) §14 (ST01–ST17). Danh sách dưới đây là invariant, không phải danh sách test:

1. Input/output sai schema không dispatch tool.
2. Câu trả lời thiếu explicit target không sửa bất kỳ task nào.
3. Task A chờ user không chặn task B rõ và độc lập.
4. Hai task xung đột tài nguyên không chạy đồng thời; hai task độc lập có thể chạy đồng thời.
5. Output từ snapshot cũ không vượt qua revision check.
6. Tool không đăng ký hoặc argument nguồn không hợp lệ bị chặn.
7. Crash sau dispatch không gây replay mù side effect.
8. Task hoàn tất còn tham chiếu trong session; sửa tạo task mới.
9. Undo memory ngừng áp dụng version đã thu hồi, không tuyên bố hoàn tác OS.
10. TTS question/result luôn gắn task; không tự thu TTS thành lệnh.
11. Context quá lớn được xử lý theo cấu trúc; không truncate âm thầm JSON.
12. Finish success cần đủ evidence cho mọi tiêu chí bắt buộc.

Đo riêng ASR, routing, retrieval, root, parameter resolution, scheduler, executor và toàn pipeline. Theo dõi p50/p95 từ kết thúc lời nói đến phản hồi đầu, thời gian hoàn tất task loại trừ thời gian user chờ, error rate, số lượt hỏi, lượng token và RAM/VRAM. Giá trị ngưỡng hiệu năng cuối cùng chốt sau benchmark thiết bị đích.

## 18. Trình tự triển khai

1. Triển khai schema/fixture/test theo các phiên bản đã chốt tại HARNESS §3.4/§23 trước freeze; sau đó Task Store + explicit router + fake tools + test isolation. Cây thư mục là thiết kế dự kiến, không phải danh sách artifact đã tồn tại.
2. **P1a–P1e** (xem [HARNESS.md](HARNESS.md) §20.2) với fake root: eventlog/commit/router → snapshot/validate/resolve → scheduler/locks/outbox → recovery/cancel → permissions/skills/memory/responses/auto-complete.
3. **Skill + resource**: compile_skills.py, resources.index.json, skills/_template và skill mẫu; agent tạo `draft`, user/CI nâng `validated` sau sandbox. skill_created chỉ draft thông tin; agent tự tạo skill hoãn sang phiên bản sau.
4. **Đánh giá model hiện tại:** benchmark Nemotron trên pilot/dev với full public catalog; không bắt buộc tải lại ba model đối chứng đã bị loại. Ghi release criteria sơ bộ và đóng băng trước release eval; không hiệu chỉnh bằng held-out test.
5. **PD0–PD9** (xem [RoadToDistillation.md](RoadToDistillation.md)): distill student, closed-loop eval, export, rollout.
6. ASR/audio frontend, TTS và thử nghiệm real-time; tool MVP thật + regression suite.

Thứ tự này thay cho trình tự 1.0: contract và Harness đi trước model để giảm lỗi nền. Test fake root không chứng minh mọi lỗi sau đó thuộc model; phải phân loại riêng model/retrieval/ASR/Harness/executor.

## 19. Nguồn kỹ thuật và quản lý thay đổi

- [S1 — llama.cpp GBNF/JSON Schema](https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md): tham khảo ràng buộc đầu ra, không thay semantic validation. Đọc ngày 09/12/2026.
- Quy tắc task, queue, explicit reference, tự lưu memory và parallel execution trong tài liệu là thiết kế dự án dựa trên các quyết định đã trao đổi; không phải tuyên bố thư viện bên ngoài tự cung cấp toàn bộ.
- Thay đổi contract phải cập nhật đồng thời fixtures, serializer, validator, training converter và regression tests. Không đổi tên trường chỉ trong prompt.
- Khi chọn model/runtime/framework, pin revision và dependencies trong implementation. Hai tài liệu này không ghi một phiên bản thư viện chưa được thử như phiên bản production.
