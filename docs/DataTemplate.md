# DataTemplate.md — Form sinh câu user mô phỏng transcript ASR

Phiên bản: **1.0 — form v2 đã được Sadowiz duyệt**.
Phạm vi: chuẩn tạo mẫu ngôn ngữ và audit nhiễu, không phải schema dataset decision hay nhãn train đã duyệt.

Liên quan: [DistillationAchirtechture.md](DistillationAchirtechture.md) §5; [RoadToDistillation.md](RoadToDistillation.md) cho dataset/root-sft và review; [HARNESS.md](HARNESS.md) cho snapshot/decision.

## 1. Mục đích

Input sản phẩm là giọng nói → ASR → text. ASR có thể nhận nhầm từ/cụm âm, số, tên app/tác vụ, mất/lặp từ hoặc tách từ sai. Dữ liệu mẫu phải kiểm tra phản ứng của decision model trước transcript lỗi, không chỉ khả năng đọc tiếng Việt không dấu.

Đây là **synthetic ASR-text stress test**, không phải audio đã chạy qua checkpoint ASR. Không dùng kết quả trên tập này để tuyên bố WER/CER hoặc chất lượng ASR thực tế. Cần bổ sung tập audio/transcript thật riêng khi đánh giá end-to-end.

User đã duyệt **form bộ v2**, không đồng nghĩa ACCEPTED mọi sample, scenario hoặc decision target. Không thay review_status của CSV chỉ vì form được duyệt.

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
| review_status | enum | PENDING/ACCEPTED/REJECTED; khởi tạo PENDING |
| reviewer | string | Rỗng khi chưa duyệt |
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

Script kiểm form hiện tại: `.pi/generate_asr_requests_v2.py`; đây là công cụ tạo mẫu, không phải pipeline production.

## 7. Ranh giới chống rò rỉ và hành vi mong muốn

- SM và TM-agent/TM-label chỉ thấy user_request cùng public snapshot hợp lệ, không original_spoken_request/edits/đáp án oracle.
- Private scenario đã được user duyệt có thể cung cấp thông tin cho vai TM-user khi agent hỏi; phản hồi đi qua router/event rồi mới thành input step tiếp theo.
- Không phải mọi câu medium/hard đều phải ask_user: nếu thông tin công khai đủ và grounded thì có thể xử lý. Thiếu hoặc mơ hồ về target/argument quan trọng thì hỏi lại, không đoán.
- Nếu ASR tạo ra một câu khác nhưng vẫn hoàn toàn rõ nghĩa, không thể yêu cầu model biết ý định gốc chỉ từ transcript. Phải đánh giá lỗi ASR và lỗi decision riêng; confirmation/safety policy không thay khả năng đọc ý nghĩ user.
- Câu gốc chỉ chứa ý định tác giả tạo mẫu, không phải ground truth cho phép thực thi bất chấp transcript hiện tại.

## 8. Không nhầm form utterance với dataset distillation

CSV này chỉ kiểm **form câu**. Muốn tạo sample root-sft/2.0 cần thêm scenario được duyệt, public state, registry/capability schemas, policy, history/questions, observation/evidence, candidate decision qua oracle và user review từng sample.

Không train SM chỉ bằng cặp câu lỗi → câu gốc rồi gọi đó là decision distillation. Nhiệm vụ chính là **snapshot → decision có nguồn**, không phải tự khôi phục câu đúng từ thông tin đã mất. Dữ liệu review distill dùng JSONL theo DistillationAchirtechture §8; không đổi contract dataset chỉ để nhét audit CSV vào model input.
