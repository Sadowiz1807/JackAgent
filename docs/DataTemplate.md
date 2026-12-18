# DataTemplate.md — Form ASR-text, JSON decision và quy trình chuẩn bị dữ liệu train

Phiên bản tài liệu: **1.1 — bổ sung yêu cầu JSON/context/retrieval và gate trước train**.
Phạm vi: hướng dẫn tạo utterance, candidate decision và dataset đã kiểm chứng. Form ASR v2 đã được Sadowiz duyệt; tài liệu này không tự phê duyệt nhãn và không thay schema runtime/dataset do HARNESS và RoadToDistillation sở hữu.

Liên quan: [DistillationAchirtechture.md](DistillationAchirtechture.md) §5; [RoadToDistillation.md](RoadToDistillation.md) cho dataset/root-sft và review; [HARNESS.md](HARNESS.md) cho snapshot/decision.

## 1. Mục đích

Input sản phẩm là giọng nói → ASR → text. ASR có thể nhận nhầm từ/cụm âm, số, tên app/tác vụ, mất/lặp từ hoặc tách từ sai. Dữ liệu mẫu phải kiểm tra phản ứng của decision model trước transcript lỗi, không chỉ khả năng đọc tiếng Việt không dấu.

Đây là **synthetic ASR-text stress test**, không phải audio đã chạy qua checkpoint ASR. Không dùng kết quả trên tập này để tuyên bố WER/CER hoặc chất lượng ASR thực tế. Cần bổ sung tập audio/transcript thật riêng khi đánh giá end-to-end.

## 2. Mức độ và cách đo

| difficulty | Đặc điểm | Vị trí từ gốc bị tác động | Phân bổ bộ mẫu 50 câu |
|---|---|---:|---:|
| easy | Đúng chính tả, mục tiêu rõ, đầy đủ ngữ nghĩa trong câu | 0% | 10 |
| medium | Mô phỏng lỗi ASR đáng kể; có thể mất thông tin cần hỏi lại | 40–60% | 20 |
| hard | Mật độ lỗi cao, có thể mất hoặc đổi ý định/đối tượng | 60–85% | 20 |

- Từ ở đây là token tách bằng whitespace, không phải từ vựng theo bộ tách từ tiếng Việt.
- `corruption_pct = affected_word_count / original_word_count * 100`.
- Kiểm khoảng trên phân số gốc; làm tròn hai chữ số chỉ để hiển thị.
- Mỗi vị trí gốc tính tối đa một lần, kể cả replacement có nhiều token.
- Lặp một token hoặc phiên âm một tên thành nhiều token vẫn tác động một vị trí gốc.
- Không dùng WER/CER làm tên của metric này; tỷ lệ vị trí tác động không tương đương mức mất nghĩa.
- Hai khoảng giao nhau tại 60%; difficulty là mức được chọn lúc sinh, phải lưu rõ, không suy ngược chỉ từ phần trăm.
- Phân bổ 10/20/20 là cho bộ kiểm form 50 câu, không tự áp đặt tỷ lệ train/dev/test hoặc phân phối production.

## 3. Các dạng lỗi

| noise type | Ví dụ | Ý nghĩa |
|---|---|---|
| phonetic_or_spelling_substitution | truy → tri; lượng → lượn | Nhận nhầm âm/từ hoặc chính tả |
| number_confusion | hai → hay; mươi → mười | Số/lượng hoặc task reference có thể sai |
| name_or_word_boundary_confusion | JackAgent → chắc ây giần | Tên riêng bị phiên âm/tách thành nhiều token |
| word_dropout | xóa “dụng” hoặc “về” | Mất token, có thể mất slot hoặc quan hệ |
| word_repetition | trang → trang trang | Transcript lặp token |

Không chỉ gây nhiễu bằng bỏ dấu, đổi hoa/thường hay dấu câu. Bộ sinh v2 kiểm ít nhất 60% vị trí bị tác động vẫn có thay đổi thực chất sau khi bỏ dấu (hoặc là deletion/repetition). Đây là ngưỡng kiểm cơ học của generator v2, không chứng minh độ tự nhiên hay đúng phân phối ASR.

Insertion không neo vào vị trí gốc và reorder chưa thuộc cách đo v1.0; muốn thêm phải định nghĩa audit/metric mới. Không âm thầm tăng corruption_pct bằng thay dấu câu.

Ưu tiên câu gốc dạng lời nói: số viết thành chữ, gọi tên website/app thay vì bắt người dùng đọc URL đầy đủ. Giữ đa dạng chủ đề; không giới hạn task pack vào các ví dụ dưới đây.

## 4. Form CSV

File mẫu: `data/datasets/user_requests_50_asr_v2.csv`. Mã hóa UTF-8 BOM, có header, CSV quoting chuẩn (nội dung JSON trong ô phải được escape bằng CSV writer).

| Cột | Kiểu logic | Nội dung |
|---|---|---|
| sample_id | string | ID duy nhất, ví dụ asr_v2_011 |
| difficulty | enum | easy/medium/hard |
| user_request | string | Transcript giả lập, giữ nguyên khi đưa vào turn |
| original_spoken_request | string | Câu gốc trước nhiễu, chỉ audit/private scenario |
| original_word_count | integer | Số whitespace tokens của câu gốc |
| affected_word_count | integer | Số vị trí gốc khác nhau bị tác động |
| corruption_pct | number | Phần trăm đã làm tròn để hiển thị |
| substantive_affected_count | integer | Số vị trí qua kiểm thay đổi thực chất của generator |
| noise_types | string | Danh sách loại nhiễu, phân cách bằng dấu chấm phẩy; easy có thể rỗng |
| edits_json | JSON array trong ô CSV | Audit từng vị trí; easy = [] |
| source | string | synthetic_asr_text_stress_test_not_recorded_audio |
| reviewed_at | string | UTC khi duyệt, rỗng trước đó |
| note | string | Giới hạn sử dụng/ghi chú review |

Mỗi edit đóng theo form:

```json
{
  "word_index_1based": 3,
  "original": "dụng",
  "replacement": "",
  "operation": "word_dropout"
}
```

Chỉ số luôn tính trên câu gốc, không tính lại sau edit trước. replacement rỗng là xóa; replacement chứa whitespace có thể thay một token bằng nhiều token. Ghép các replacement theo thứ tự vị trí, bỏ chuỗi rỗng và nối bằng một khoảng trắng phải tái dựng đúng user_request.

## 5. Sample từ bộ v2 đã duyệt form

Đây là trích đoạn minh họa, không phải nhãn decision hoặc phê duyệt từng record.

### Easy — asr_v2_001

- Câu gốc và transcript: **Đặt âm lượng loa chính của máy tính về ba mươi phần trăm.**
- 13 token gốc; tác động 0/13 = **0%**; edits=[].

### Medium — asr_v2_011

- Gốc: **Mở ứng dụng Chrome rồi truy cập trang GitHub giúp tôi.**
- Transcript: **Mở ứng Chrome rờ tri cập trang trang GitHub giục tôi.**
- Tác động 5/11 = **45,45%**.

| Vị trí gốc | Trước | Sau | Loại |
|---:|---|---|---|
| 3 | dụng | (xóa) | word_dropout |
| 5 | rồi | rờ | phonetic_or_spelling_substitution |
| 6 | truy | tri | phonetic_or_spelling_substitution |
| 8 | trang | trang trang | word_repetition |
| 10 | giúp | giục | phonetic_or_spelling_substitution |

### Medium — asr_v2_012

- Gốc: **Đặt âm lượng của loa chính xuống mức hai mươi phần trăm.**
- Transcript: **âm lượn cử loa chính xuống xuống mức hay mươi phầng trăm.**
- Tác động 6/12 = **50%**; có mất từ, nhận nhầm số, sai chính tả và lặp từ.
- Không lấy “hai mươi” từ câu gốc để tự cấp argument=20 cho model.

### Hard — asr_v2_031

- Gốc: **Tác vụ mười hai, đặt âm lượng loa chính của máy về năm mươi phần trăm.**
- Transcript: **Tác mười hay đập âm âm lượng loa chính cử mái năm mườ phầng trăng**
- Tác động 10/16 = **62,5%**.
- Task reference và mức âm lượng bị nhiễu; router/model phải dựa vào thông tin công khai, không đoán từ audit.

### Hard — asr_v2_032

- Gốc: **Mở ứng dụng Visual Studio Code rồi tìm dự án JackAgent trong Documents.**
- Transcript: **Mở dựn vi duồ Studio Studio cốt rồi tin án chắc ây giần trong đốc kiu mần**
- Tác động 9/13 = **69,23%**; có tên riêng bị tách âm, mất và lặp token.

## 6. Quy trình sinh và kiểm

1. Chọn mục tiêu/tác vụ và viết câu gốc rõ nghĩa dạng lời nói.
2. Chọn difficulty và số vị trí gốc sao cho tỷ lệ đúng khoảng.
3. Trộn các loại lỗi, tránh chỉ bỏ dấu và tránh toàn bộ bộ dữ liệu chỉ một pattern.
4. Lưu audit edit/provenance; sinh transcript từ edit, không ghi tỷ lệ bằng cảm tính.
5. Validate ID, số lượng, replay edits, noise types và tỷ lệ trước/sau CSV roundtrip.
6. User kiểm mức tự nhiên/độ khó; form được duyệt không tự ACCEPTED sample.
7. Khi mở rộng, dùng thêm lỗi quan sát được từ ASR thật và có tập đánh giá audio riêng; không điều chỉnh tập held-out theo kết quả model.

Script `.pi/generate_asr_requests_v2.py` là tham chiếu lịch sử đã được dọn khỏi artifact chính thức; không dùng như lệnh chạy hiện hành. Bộ CSV 50 câu là ví dụ form, không giả định file còn tồn tại sau cleanup.

## 7. Ranh giới chống rò rỉ và hành vi mong muốn

- SM và TM-agent/TM-label chỉ thấy user_request cùng public snapshot hợp lệ, không original_spoken_request/edits/đáp án oracle.
- Private scenario đã được user duyệt có thể cung cấp thông tin cho vai TM-user khi agent hỏi; phản hồi đi qua router/event rồi mới thành input step tiếp theo.
- Không phải mọi câu medium/hard đều phải ask_user: nếu thông tin công khai đủ và grounded thì có thể xử lý. Thiếu hoặc mơ hồ về target/argument quan trọng thì hỏi lại, không đoán.
- Nếu ASR tạo ra một câu khác nhưng vẫn hoàn toàn rõ nghĩa, không thể yêu cầu model biết ý định gốc chỉ từ transcript. Phải đánh giá lỗi ASR và lỗi decision riêng; confirmation/safety policy không thay khả năng đọc ý nghĩ user.
- Câu gốc chỉ chứa ý định tác giả tạo mẫu, không phải ground truth cho phép thực thi bất chấp transcript hiện tại.

## 8. Không nhầm form utterance với dataset distillation

CSV này chỉ kiểm **form câu**. Muốn tạo sample root-sft/2.0 cần thêm scenario được duyệt, public state, registry/capability schemas, policy, history/questions, observation/evidence, candidate decision qua oracle và user review từng sample.

Không train SM chỉ bằng cặp câu lỗi → câu gốc rồi gọi đó là decision distillation. Nhiệm vụ chính là **snapshot → decision có nguồn**, không phải tự khôi phục câu đúng từ thông tin đã mất. Dữ liệu review distill dùng JSONL theo DistillationAchirtechture §8; không đổi contract dataset chỉ để nhét audit CSV vào model input.

## 9. JSON phản hồi bắt buộc

Target là **một JSON object nguyên bản**, không Markdown fence, lời dẫn, comment, dấu phẩy thừa hay chain-of-thought. Không strip/sửa output để biến mẫu sai thành mẫu pass. Output dùng root-decision/2.0, đúng sáu field:

| Field | Yêu cầu |
|---|---|
| schema_version | root-decision/2.0; không echo root-step |
| request_id | Khớp request của snapshot |
| task_id | Khớp task của snapshot |
| task_revision | Khớp revision của snapshot |
| decision | Đúng một nhánh union theo schema |
| evidence_refs | Chỉ trỏ nguồn có trong snapshot, không trỏ đáp án ẩn/tương lai |

Input dùng root-step/2.0 hoặc root-step/2.1 khi có Flow variants. Luôn validate bằng schema hiện hành trong contracts/ và validator Harness, không tự thiết kế JSON rút gọn chỉ để train.

### 9.1. Các loại decision

| Loại | Điều kiện và payload |
|---|---|
| ask_user | Thiếu/mơ hồ thông tin cần thiết hoặc confirmation. question có text, purpose, argument_context, missing_fields, choices, allow_free_text. text chứa task.label; UI/TTS chỉ nhận text. missing_fields khác rỗng phải resolve đúng input_schema của argument_context |
| call_tools | calls không rỗng; mỗi call có proposal_id/name/version/depends_on/arguments/argument_sources. Tool/schema phải có trong snapshot; arguments đủ nguồn; effect khác read bắt buộc skill_id và allowlist |
| report_blocked | Không có bước hợp lệ sau khi kiểm khả năng/quyền/điều kiện. Có reason_code/message/missing_capabilities/missing_resources theo contract; không dùng cho output sai schema của model |
| finish | Có outcome/message/criteria_results; success chỉ khi mọi criterion bắt buộc met với evidence được verifier chấp nhận và lifecycle cho phép. Không suy success từ exit code 0 hoặc launch request_sent |

Confirmation dùng ask_user.question.proposal chứa skill_id và call đầy đủ; model không sinh token/hash/expiry. Harness tạo binding và text cần xác nhận theo policy. Không bỏ confirmation vì target do teacher viết.

### 9.2. Ví dụ JSON hỏi lại

Ví dụ chỉ hợp lệ khi snapshot có request/task/revision tương ứng, task.label là “Tác vụ 12 — đặt âm lượng”, audio.set_volume@1.0.0 có input_schema chứa level_pct và mức âm lượng thực sự còn thiếu:

```json
{
  "schema_version": "root-decision/2.0",
  "request_id": "req_007",
  "task_id": "task_12",
  "task_revision": 8,
  "decision": {
    "type": "ask_user",
    "question": {
      "text": "Tác vụ 12 — đặt âm lượng: bạn muốn mức bao nhiêu phần trăm?",
      "purpose": "missing_argument",
      "argument_context": {"name": "audio.set_volume", "version": "1.0.0"},
      "missing_fields": ["/level_pct"],
      "choices": [],
      "allow_free_text": true
    }
  },
  "evidence_refs": []
}
```

Đây là minh họa có điều kiện, không phải nhãn dùng cho mọi câu nhiễu. Ví dụ call_tools/finish phải lấy từ trajectory có nguồn thật hoặc simulator có provenance; không bịa observation chỉ để đủ field.

## 10. Context tối thiểu để sinh nhãn đúng

Một câu mở đầu chưa đủ để gán mọi decision. Trước khi yêu cầu TM tạo candidate, phải có:

1. Scenario có ID/version, mục tiêu và tiêu chí đã xác định; private user/oracle tách khỏi public input.
2. Turn/segment và explicit target hợp lệ; không tự gắn reply/cancel vào task gần nhất.
3. Task/state/revision/history/questions và các observation hiện có, không dùng kết quả tương lai.
4. Capability registry có version, input/output schemas, effect và permission policy; skill projection đúng trạng thái.
5. Toàn bộ capability public của registry được đưa vào snapshot (không BM25/embedding top-k); root trực tiếp chọn tool, executor được nạp khi call.
6. Snapshot immutable và hash; request metadata pin model_version và registry_version.

Nếu bổ sung context tổng hợp, phải ghi rõ nguồn synthetic, state/fixture version và giả định. Không giả rằng context đó từng có trong máy user. Không tự thêm số/thiết bị/đáp án từ original_spoken_request để giải câu đã mất thông tin.

## 11. Root chọn tool trực tiếp — user không chọn tool

```text
User nói yêu cầu tự nhiên
 → router/task context
 → Context Builder cung cấp toàn bộ capability public (name/version/schema/description)
 → root Nemotron chọn ask/call/block/finish trực tiếp
 → Harness kiểm grounding/quyền/evidence
 → chỉ khi dispatch mới nạp executor implementation
```

- Không dùng BM25 hay embedding để xếp hạng top-k tool ở runtime. Không ép tool tham chiếu; toàn bộ registry public là context cho root.
- Executor binding và permission scope vẫn bí mật, không vào prompt. Tool schema hiện diện đầy đủ; implementation code chỉ nạp khi call.
- User không cần biết capability, skill_id hay viết JSON. Root model phải tự chọn; registry/validator vẫn kiểm quyền khi call.
- Nếu context không đủ chứa toàn bộ catalog, trả `context_overflow`, không tự cắt bớt capability. Không dùng private expected tool/teacher answer để thêm tool vào snapshot.
- Train/eval dùng snapshot đầy đủ capability; không còn metric production-retrieval top-k. Metric cần đo root chọn đúng tool, arguments và grounding trên full catalog.
### 11.1. Khi thiếu tool hoặc điều kiện gọi

| Tình huống | Hành vi/nhãn cần có |
|---|---|
| Tool có trong registry | Root trực tiếp thấy schema và chọn; Harness dispatch mới nạp executor |
| Registry thật sự thiếu capability | report_blocked với thông tin thiếu, không bịa tool/executor |
| Có tool nhưng thiếu argument chủ quan | ask_user đúng phần thiếu |
| Thiếu thông tin máy đọc được | Read capability phù hợp trước nếu được phép |
| Thiếu confirmation/quyền | Theo gate; không dùng shell/tool khác để lách |
| Tool timeout/unknown effect | Recovery/reconcile, không retry mù |
| Có result nhưng chưa verify mục tiêu | Không finish success giả |

Không cần discovery riêng: mọi capability public được chiếu vào snapshot. Không bắt user trả lời “phải gọi tool nào?”.

## 12. Artifact dữ liệu và review

### 12.1. CSV candidate để trao đổi

Giữ nguyên CSV utterance được duyệt. Bản bổ sung có tối thiểu các cột sau (artifact trao đổi, không tự là root-sft schema):

- sample_id, difficulty, user_request.
- snapshot_json: JSON object public root-step hợp lệ.
- response_json: JSON object root-decision hợp lệ, không stringify JSON hai lần.
- scenario_json hoặc scenario_ref/version/hash: nguồn và giả định context; private data không đưa vào snapshot.
- candidate_source: ví dụ teacher_workspace hoặc synthetic_rule_candidate, không gán danh tính DeepSeek khi do script khác tạo.
- source_review_status: approval của câu đầu vào.
- candidate_review_status/reviewer/reviewed_at: approval riêng của decision.
- train_eligible: kết quả gate, không phải boolean có thể sửa để thay oracle.

Dòng thiếu response giữ ở báo cáo missing; response không parse được vào invalid/quarantine. Xuất bản lọc riêng, không xóa file gốc hay làm mất lý do loại mẫu. Không nhầm edits_json với response_json. Nếu không có snapshot tương ứng thì chỉ kiểm được cú pháp, không xác nhận grounding/decision correctness.

### 12.2. Dataset train chính thức

Export root-sft/2.0 theo RoadToDistillation §9, không đưa nguyên CSV candidate vào trainer. Một sample gắn episode/scenario/family/root/split group, public input, target, evaluation metadata, review và provenance; completion_source dùng enum hiện hành, không dùng tên teacher làm completion_source.

Review phải gắn hash/version chính nội dung được duyệt. User đã duyệt câu/response nào thì giữ bằng chứng approval đó; thay context hoặc sửa target làm thay nghĩa phải revalidate và review version mới, không kế thừa approval không liên quan. Agent không tự ACCEPTED thay user. Nhãn correction khác action đã rollout phải được oracle kiểm riêng, không mượn terminal của nhánh khác.

## 13. Quy trình tạo bộ dữ liệu chuẩn để train

1. **Inventory nguồn:** kiểm file/cột, UTF-8, ID, response có/không, duplicate và provenance; không sửa sạch text_raw.
2. **Phân nhóm và split trước sinh biến thể/rollout:** giữ cùng nguồn/template/nhánh trong cùng nhóm. Không đổi family ID chỉ để pass leakage. Chốt inventory tổng train/dev/test; không tự áp 80/20.
3. **Xây scenario/context:** dùng public state thật được phép hoặc simulator, không để private answers lọt context. Side effect chỉ simulator trong training profile đã chốt.
4. **Tool context:** chiếu toàn bộ capability public theo registry snapshot/version; không xếp hạng BM25/top-k. Kiểm context đủ toàn bộ schema, nếu không báo context_overflow. Ghi registry/capability schema hashes.
5. **Sinh decision/trajectory:** SM chạy theo context; TM-user trả lời khi được hỏi, TM-label làm lượt riêng trên public snapshot. Nếu dùng demonstration/candidate tổng hợp phải ghi đúng nguồn, không giả là SM rollout.
6. **Kiểm máy:** JSON parse → closed schema → echo/hash/ref → grounding/allowlist/permission/confirmation → criterion evidence/lifecycle → oracle/episode eligibility. Unknown/inconclusive vào quarantine.
7. **User review:** accept/reject từng decision candidate; edited target kiểm lại. Không tự accept theo batch hay theo confidence TM.
8. **Kiểm toàn corpus:** phân phối action/task/difficulty, dữ liệu trùng, semantic/alias leakage, branch lineage, các ca thiếu evidence và hỏi thừa. Không áp tỷ lệ action cứng chưa duyệt, nhưng không dùng corpus gần như chỉ ask_user cho mục tiêu decision tổng quát.
9. **Export có gate:** chỉ sample đủ điều kiện; bind sample ID/split/groups với inventory tổng, hash records/dataset/inventory, pin model/registry/system policy. Manifest không thay chứng cứ oracle; không tự thêm gate=true vào artifact cũ.
10. **Preflight train:** readiness → token lengths/mask/EOS → memory probe → pilot nhỏ → eval độc lập. Sequence vượt context không được truncate JSON/criteria/evidence.
11. **Scale có điều kiện:** so base/warm-up/distilled với cùng eval profile; JSON/schema pass khác semantic correctness. Không dùng held-out test chọn LR/prompt/checkpoint.

## 14. Coverage và điều kiện chấp nhận

Bộ pilot cần có: lệnh rõ gọi đúng tool; thiếu ý định hỏi đúng; nhiễu nhưng vẫn đủ căn cứ không hỏi thừa; nhiều tool gần nghĩa trong full catalog; registry thiếu capability; confirmation; reply sai target/version; tool success/error/unknown; evidence đủ/thiếu; finish đúng/sai; recovery; memory scope. Tác vụ chưa có independent oracle không được giả đủ coverage.

Bộ qwen_response_candidates_20k.csv từng sinh bằng inventory tối thiểu có 19.998 ask_user/2 call_tools là **candidate chưa đạt chất lượng**, không dùng trực tiếp train decision. Schema pass của bộ này không thay user review hoặc oracle.

Checklist trước export/train:
- [ ] Response JSON nguyên bản và khớp snapshot/version.
- [ ] Không lấy thông tin từ câu sạch/đáp án ẩn hoặc nhánh khác.
- [ ] Full public catalog không dùng expected tool/target làm điều kiện chọn hoặc bổ sung capability.
- [ ] Arguments/evidence có nguồn; thiếu tool/phạm vi được xử lý đúng loại.
- [ ] Scenario/episode/oracle evidence có thể audit; thiếu thì quarantine.
- [ ] Approval của user gắn đúng sample version, không chỉ approval form.
- [ ] Corpus không collapse về ask_user; báo phân phối thay vì tự tạo nhãn để cân bằng giả.
- [ ] Split inventory và lineage đúng; train không chứa dev/test/fixture chỉ dành diagnostic.
- [ ] Artifact/hash hợp lệ và qua gate; không tin train_eligible boolean đơn lẻ.
- [ ] Tokenization, memory probe và dev evaluation sẵn sàng; chưa đạt thì không scale.

Tài liệu này chuẩn hóa cách tạo dữ liệu, không tuyên bố mọi công cụ discovery/oracle/export đã implementation đầy đủ. Đối chiếu status/distillation_status.md và code/tests trước khi giao agent chạy thật.
