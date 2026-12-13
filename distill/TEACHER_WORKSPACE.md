# DeepSeek Harness — giao thức TM qua workspace

Distill không gọi API và không khởi chạy agent. User mở DeepSeek Harness để xử lý request được xuất. Workspace trao đổi đặt trong data/datasets/<run_id>/teacher/ (không commit); không dùng thư mục chứa private dataset làm workspace cho TM-label nếu cần cách ly thật.

## Quy trình

1. Runner tạo một file requests/<request_id>.jsonl gồm một record teacher-request/1.0, ID, scenario_id, role, context_policy, payload và request_hash.
2. TM chỉ đọc request đúng role. Label/agent dùng phiên mới chỉ nhận public snapshot; user role nhận kịch bản riêng. Không đọc sang thư mục private/source/audit để tìm đáp án.
3. TM ghi responses/<request_id>.jsonl; không sửa request hoặc state của runner.
4. Runner kiểm ID/hash/role, kiểm output bằng validator/oracle và tạo receipt. Receipt luôn PENDING, không tự duyệt nhãn train.
5. Không có response ⇒ WAITING_TEACHER, không coi timeout là câu trả lời, không tự gọi API thay thế.

## Response envelope

```json
{
  "format": "teacher-response/1.0",
  "request_id": "req_1",
  "request_hash": "COPY_FROM_REQUEST",
  "role": "label",
  "status": "completed",
  "output": {},
  "teacher": {
    "agent": "deepseek-harness",
    "session_id": "ACTUAL_SESSION_REFERENCE",
    "context_isolated": true
  }
}
```

output phải theo schema của role: label/agent là root-decision, user là reply theo scenario, author là draft scenario. Không CoT, không shell execution hoặc hành động OS. Nếu không thể trả lời dùng status=blocked và output chứa lý do; runner không coi blocked là decision hợp lệ để train.

Mẫu trên chỉ minh họa envelope, output={} không phải nhãn decision hợp lệ. context_isolated=true là lời khai, không chứng minh isolation. Nếu phiên đã đọc private answers, phải khai false; runner quarantine label/agent. Không tự chỉnh true để qua gate.

## Giới hạn hiện tại

- Module teacher.py chỉ thực hiện giao thức file và validation callback; runner/oracle/role schemas chưa hoàn thiện.
- File hashes chống response cũ/nhầm/đổi sau import, không xác thực danh tính chống agent có toàn quyền sửa workspace.
- Request/receipt ghi exclusive; file bị cắt do crash sẽ fail closed, không tự khôi phục nội dung.
- Không biết token/chi phí phía DeepSeek nếu agent không cung cấp số liệu đáng tin. Không coi mỗi request file là đúng một inference/API call; chưa được dùng số giả để xếp hạng/khẳng định hard cost cap.
- DeepSeek trên máy có thể dùng model cloud; quyền đọc file không tự là quyền gửi dữ liệu ra ngoài.
