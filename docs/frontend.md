# Frontend — Audio, ASR streaming, TTS và UI pygame

Phiên bản: **0.1 — đặc tả phần còn thiếu**. Ngày: 18/12/2026.
Tài liệu này mô tả phần frontend người dùng/âm thanh chưa triển khai trong dự án. Đây là thiết kế để triển khai tiếp, không phải báo cáo đã hoàn thành. Contract runtime vẫn thuộc [HARNESS.md](HARNESS.md); cấu trúc tổng thể thuộc [ARCHITETURE.md](ARCHITETURE.md).

## 1. Mục tiêu và trạng thái hiện tại

Mục tiêu MVP:

`Push-to-talk (pygame) → thu âm → ASR → transcript → Harness → root model → tool/sandbox → hiển thị text phản hồi + đổi màu trạng thái → TTS (khi có engine)`.

Hiện có:

| Thành phần | File hiện tại | Trạng thái |
|---|---|---|
| Audio frontend protocol | `runtime/audio.py` (`AudioFrontend`, `Utterance`, `NullAudioFrontend`) | Chỉ có protocol/null frontend; chưa thu âm, chưa VAD |
| ASR adapter file | `model/asr/model.py`, `model/asr/config.py`, `configs/asr-whisper-small.json` | Chạy file audio trên CPU int8; chưa streaming/partial, chưa gắn microphone |
| TTS queue | `runtime/responses.py` (`TTSQueue`, `TTSItem`) | Chỉ xếp hàng/ưu tiên text; chưa tổng hợp/phát tiếng |
| Pipeline demo | `tools/run_voice_pipeline.py` | Demo sandbox file audio → ASR → Harness → Nemotron → một call tool; tắt bootstrap, dừng sau dispatch đầu |
| UI | Chưa có | Chưa có ứng dụng pygame |

## 2. Audio frontend

### 2.1. Trách nhiệm

- Thu audio từ thiết bị đầu vào được chọn rõ, ghi sample rate, channels, thời gian bắt đầu/kết thúc, utterance ID.
- Push-to-talk là mặc định MVP; wake-word/VAD là chế độ bổ sung sau khi có benchmark và echo control.
- Chỉ chốt utterance final sau khi thả nút/endpointing; partial transcript chỉ dùng hiển thị, **không** dispatch tool/task.
- Resample/downmix theo đúng sample rate checkpoint ASR; không hardcode 16 kHz nếu config ASR khác.
- Giữ metadata biến đổi; từ chối segment quá ngắn, im lặng, lỗi thiết bị hoặc quá dài theo config.

### 2.2. Thành phần cần triển khai

| Module đề xuất | Nội dung | Ghi chú |
|---|---|---|
| `runtime/audio_device.py` hoặc adapter tương đương | Liệt kê/chọn input device, mở/đóng stream, capture PCM/WAV | Cần chọn thư viện capture thực tế; pygame không phải audio capture backend |
| `runtime/audio_frontend.py` | State machine `idle → listening → finalizing → error`, push-to-talk, giới hạn thời lượng, lưu file tạm/utterance | Bọc `AudioFrontend`; không thay contract task |
| `runtime/vad.py` | VAD/endpointing và cấu hình ngưỡng | Có thể để giai đoạn sau nếu MVP chỉ push-to-talk |
| `runtime/asr_streaming.py` (đề xuất) | Điều phối partial/final transcript, gọi adapter trong `model/asr/model.py` | Không thêm file thứ tư vào `model/asr/`; partial không được đưa vào `submit_turn` |

### 2.3. Quy tắc dữ liệu

- `text_raw` từ ASR được giữ nguyên trong turn; `text_normalized` do runtime tạo, không viết lại text user cần trích dẫn.
- Lỗi ASR ở tên task, số, tên file phải xử lý bằng hỏi lại/đọc state theo Harness, không tự sửa bằng suy đoán.
- UI hiển thị rõ đang nghe/đang xử lý; không hiển thị partial như kết quả cuối.

## 3. ASR streaming và nối pipeline

### 3.1. Luồng MVP

1. User giữ nút push-to-talk trong cửa sổ pygame.
2. Frontend ghi audio; thả nút → tạo utterance final + file WAV tạm.
3. `LocalWhisperASR.transcribe(...)` chạy ở worker thread (không block vòng lặp UI).
4. Transcript final được giữ nguyên; metadata vào `Harness.submit_turn(..., asr=...)` chỉ gồm `{utterance_id, language, confidence}` theo HARNESS §8.11. `confidence` là null nếu chưa có chỉ số phù hợp; xác suất nhận diện ngôn ngữ không phải độ tin cậy transcript. `model_id`, `revision`, `decode_seconds` lưu trong log/artifact frontend riêng, không chèn vào object contract đóng.
5. Harness/model chạy; UI chỉ cập nhật trạng thái theo event/sự kiện, không tự gọi tool hay tự kết luận thành công.
6. Khi có câu hỏi hoặc task terminal, UI hiển thị text tương ứng; nếu TTS khả dụng thì đưa vào hàng phát.

### 3.2. Yêu cầu kỹ thuật

- Worker thread/queue tách khỏi main loop pygame; UI không đứng hình khi ASR/model/tool chạy.
- Có hủy utterance đang ghi; không dispatch từ partial.
- Có timeout/lỗi rõ khi ASR không đọc được file hoặc thiếu checkpoint.
- Chạy ASR trên CPU là mặc định hiện tại; GPU chỉ bật khi cài đủ runtime CTranslate2 (`cublas64_12.dll`, cuDNN tương thích) và có benchmark.
- Metadata `asr` truyền vào turn theo contract hiện hành; không tự bịa confidence nếu backend không trả.

## 4. TTS output

### 4.1. Trạng thái hiện tại

- `TTSQueue` chỉ quản lý thứ tự: câu hỏi ưu tiên hơn notification; chưa có engine phát âm.
- Chưa chọn TTS engine local. Không giả lập đã phát thành công.

### 4.2. Yêu cầu triển khai

- Adapter TTS nhận `text`, `language/voice`, `rate/pitch` nếu engine hỗ trợ; khai báo rõ control nào được hỗ trợ.
- Hàng đợi phát tuần tự; không cắt lời câu hỏi đang phát vì notification.
- Lưu trạng thái `queued/playing/delivered/failed`; lỗi phát vẫn giữ text để phát lại.
- Không đọc JSON nội bộ, token, metadata; chỉ đọc `question.text`/notification message theo contract.
- Hỗ trợ tạm dừng/giảm âm khi push-to-talk; barge-in/echo cancellation là giai đoạn sau và phải benchmark trước khi bật always-listening.
- Engine đề xuất để user chốt; ứng viên cần kiểm tra license, tiếng Việt, offline, độ trễ và tài nguyên GPU/CPU trước khi chọn.

## 5. UI pygame tối giản

### 5.1. Mục tiêu UI

UI chỉ cần giúp user biết agent đã/đang chạy và xem text sau khi phân tích; không thay thế Harness task store.

### 5.2. Thành phần giao diện

| Vùng | Nội dung | Ghi chú |
|---|---|---|
| Nút push-to-talk | Giữ để ghi âm, thả để gửi | MVP ưu tiên nút này; text input có thể bổ sung sau |
| Thanh trạng thái | Text trạng thái + đổi màu nền/viền theo trạng thái | Bắt buộc |
| Vùng phản hồi | Text sau khi phân tích: câu trả lời, câu hỏi làm rõ/xác nhận, thông báo hoàn tất/lỗi | Hiển thị sau khi có kết quả, không hiện raw chain-of-thought |
| Vùng câu hỏi/task | Câu hỏi đang mở và danh sách task đang chờ để chọn explicit target | Bắt buộc theo lựa chọn user |
| Vùng lỗi | Thông báo lỗi ASR/model/tool; gợi ý thử lại là đề xuất bổ sung | Không tự retry thao tác có side effect |

### 5.3. Trạng thái và màu sắc

Khi agent đổi trạng thái, UI đổi màu ngay. **Các màu dưới đây là đề xuất, chưa được user chốt**; trạng thái UI không thêm enum vào contract task:

| Trạng thái | Màu gợi ý | Khi nào |
|---|---|---|
| `IDLE` | Xám | Chưa có yêu cầu |
| `LISTENING` | Đỏ | Đang giữ push-to-talk/ghi âm |
| `TRANSCRIBING` | Cam | ASR đang xử lý |
| `ANALYZING` | Vàng | Harness/root model đang phân tích |
| `CALLING_TOOL` | Tím | Có call đang chờ/đang dispatch |
| `WAITING_USER` | Xanh dương nhạt | Có câu hỏi làm rõ/xác nhận đang mở |
| `COMPLETED` | Xanh lá | Task hoàn tất có xác minh |
| `ERROR` | Đỏ đậm | ASR/model/tool/lỗi hệ thống |

Màu chỉ là tín hiệu UI; trạng thái chuẩn vẫn lấy từ event/task của Harness. Không tự chuyển sang `COMPLETED` chỉ vì đã gửi request hoặc tool trả exit code 0.

### 5.4. Luồng tương tác

- Nhấn giữ nút → `LISTENING`; thả → `TRANSCRIBING` → `ANALYZING`.
- Khi Harness gọi tool → `CALLING_TOOL`; khi có câu hỏi → `WAITING_USER` và hiển thị câu hỏi + task liên quan.
- Khi task terminal → `COMPLETED` hoặc `ERROR`, hiển thị text phản hồi cuối; đưa notification vào TTS queue nếu có engine.
- UI đọc event/notification/question từ Harness theo poll/event adapter; không sửa trực tiếp DB/task.
- Đóng ứng dụng phải dừng worker an toàn, không để thread treo; không tự xóa task/journal.

### 5.5. Cấu trúc mã đề xuất

```text
apps/frontend_pygame/
  app.py              # main loop, cửa sổ, vẽ UI, xử lý chuột/phím
  state.py            # ánh xạ Harness event/view → trạng thái UI + màu
  audio_worker.py     # capture/ASR worker + queue
  tts_worker.py       # tiêu thụ TTSQueue + adapter phát
  presenter.py        # chuyển notification/question/task thành text hiển thị
```

Các file trên là **đề xuất, chưa tồn tại**. Không đưa logic contract/permission/model vào UI; UI chỉ là lớp trình bày và chuyển utterance đã chốt vào Harness.

## 6. Pipeline composition root

- Cần một composition root production (chưa có): nạp `configs/runtime.json`, `LocalWhisperASR`, `LocalPredictor` Nemotron, registry/skills đã compile và Harness; không dùng `RuleRoot` của demo.
- `tools/run_voice_pipeline.py` hiện là demo sandbox: chỉ có resource `system.state`, `mode=fake`, `bootstrap_enforced=False`, dừng sau một lần dispatch. Không được dùng làm runtime production.
- Composition root phải fail-closed khi thiếu checkpoint/config/skill validated; không âm thầm fallback model hoặc executor.
- Pipeline cần trả lời được 4 trạng thái tách biệt: đang nghe, đang phân tích, đang gọi tool, kết quả cuối; đúng cả khi ASR/tool lỗi.

## 7. Phần còn thiếu và task checklist

- [ ] Chọn backend capture audio và TTS engine.
- [ ] Triển khai `AudioFrontend` thật + push-to-talk + đóng/mở thiết bị an toàn.
- [ ] Triển khai ASR worker/streaming partial và nối vào `submit_turn`.
- [ ] Triển khai `TTSQueue` consumer + adapter phát tiếng, trạng thái delivery/retry.
- [ ] Tạo app pygame tối giản với nút push-to-talk, vùng text phản hồi, câu hỏi/task chờ và đổi màu trạng thái.
- [ ] Tạo composition root production, bỏ phụ thuộc `RuleRoot`/bootstrap tắt.
- [ ] Test fake/không cần microphone thật: state transition, màu, hiển thị text sau phân tích, lỗi ASR, lỗi model, câu hỏi làm rõ.
- [ ] Test thủ công có user đồng ý với microphone/TTS thật; không tự động hóa thao tác OS/audio ngoài phạm vi được phép.

## 8. Implementation bước đầu và cách chạy

Cài dependency: `python -m pip install -r configs/requirements-frontend.txt` (Python global).
Chạy: `python -m tools.run_frontend --sandbox --tts`.

Đã có `runtime/microphone.py` (capture có giới hạn), `runtime/windows_tts.py` (Microsoft An vi-VN, không fallback), `tools/voice_session.py` và `tools/run_frontend.py`. TTS đã được kiểm tổng hợp WAV, chưa kiểm phát tiếng/microphone thật. Các đường dẫn module ở trên là thiết kế đề xuất; implementation bước đầu dùng `tools/`, chưa có `apps/frontend_pygame/`.

Frontend luôn dùng fake executor và project/DB tạm, full public catalog; `--sandbox` cho phép bypass bootstrap chỉ trong bản copy cách ly. Không có cờ bật executor thật. Khi không có `--sandbox`, bootstrap vẫn kiểm skill validated và hiện có thể fail vì skill draft. Đây chưa phải composition root production.

Giới hạn: chưa có VAD/streaming partial, routing-question UI đầy đủ, lịch sử cuộn/hiển thị đầy đủ confirmation dài, delivery/retry TTS tích hợp journal hoặc benchmark end-to-end. UI chỉ hiển thị một số dòng; không dùng giao diện này để phê duyệt command thật. Teacher API không được gọi bởi frontend. Không coi các checklist phía trên đã hoàn tất.

### Tiêu chí nghiệm thu tối thiểu

- Một câu nói push-to-talk đi hết pipeline và hiển thị text sau phân tích.
- Không dispatch từ partial transcript; lỗi ASR/model/tool không làm treo UI.
- Màu trạng thái đổi đúng theo event Harness; không báo `COMPLETED` khi task chưa được xác minh.
- TTS lỗi không mất text; câu hỏi ưu tiên không bị notification cắt ngang.
- Không có raw CoT/JSON nội bộ hiển thị hoặc phát ra TTS.
