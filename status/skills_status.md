# Skills/resources — trạng thái triển khai

Trạng thái: đã tạo source ban đầu cho 12 resource còn thiếu; chưa nghiệm thu production. Không skill nào được tự nâng validated.

## Quyết định user đã xác nhận trong lượt hiện tại

- Tạo các resource còn thiếu cho skill dự kiến; không gồm skill_created.
- ask_user giữ JSON nội bộ; UI/TTS chỉ nhận question.text, không phát JSON/token/metadata.
- File access: full access theo quyền tài khoản hệ điều hành. Không tự suy thành capability xóa file hoặc quyền truyền dữ liệu ra ngoài.
- User đã duyệt thêm skill riêng system.proc.run_command, giữ run_tests dành cho test. Đã tạo draft system.proc.run_command version 0.2.0 với hai Flow variants argv/powershell theo lựa chọn user. Compiler/registry hỗ trợ skill-compiled/1.1; snapshot có variants dùng root-step/2.1, decision vẫn 2.0. Validator/authorization kiểm chọn đúng nhánh. Chưa tự nâng validated.
- proc.run: executable/argv và PowerShell script tùy ý sau confirmation; không tự nâng Administrator hoặc đổi shell. Đây là mở rộng ngoài run_tests, cần đồng bộ skill/capability/policy và kiểm schema/hash của toàn bộ command/cwd/arguments/script.
- text.transform: tóm tắt trích xuất local, không LLM/cloud.
- web.search: DuckDuckGo HTML, không API; không vượt CAPTCHA/paywall; lỗi parse không bịa kết quả.
- Browser: không chỉ định dùng browser mặc định; chỉ định dùng đúng browser, không fallback âm thầm.
- Mở browser chưa có adapter đọc URL tab: chỉ báo đã gửi yêu cầu mở, verification unknown; không báo hoàn tất giả.
- app.catalog: đọc Start Menu/App Paths và catalog user đăng ký bổ sung. Nhiều ứng viên phải hỏi, không chạy thử exe để đoán.
- files.open: dùng ứng dụng liên kết mặc định hoặc đúng app user chỉ định; chưa xác minh hiển thị thì verification unknown, không COMPLETED giả.

## Đã làm

- Thêm AG-33 và checklist trong .agent/contract.md: module dang dở lưu status/<vấn_đề>_status.md.
- Kiểm kê trước: có resources/audio.device, audio.level, system.state; ba skill draft system.audio.set_volume, system.state.report, research.user.ask.
- Lượt sửa Harness trước có 107 tests pass; không suy đây là test pass cho resources chưa tạo.

## Source đã tạo trong lượt hiện tại — chưa nghiệm thu

Đã tạo executor + manifest/capabilities cho 12 resource dưới đây (13 capability), tiện ích launch/web và tests/test_resource_expansion.py. Đây mới là bản implementation đầu, không phải toàn bộ skill đã hoạt động.

Blocker clipboard đã được user duyệt và sửa: thêm resource/1.1 cho phép riêng clipboard một cấp, loader dùng 1.1, giữ 1.0 lịch sử. Registry load được. Kết quả toàn suite mới nhất: **131 passed**, gồm 15 case resource expansion và 9 case Flow variants. git diff --check không lỗi whitespace.

Web cache đã thêm TTL 86400s/cap 20MB, giữ fetched_at trên cache hit, bỏ qua Set-Cookie/private/no-store/challenge pages; chưa kiểm concurrency/atomicity cache hoặc network thật. ask_user→question.text→TTSQueue có integration test. Đã render confirmation proc.run từ proposal với toàn script/executable/argv/cwd/timeout. Còn dang dở: các skill draft khác, test integration confirmation command đầy đủ và unknown-result toàn flow, verifier mục tiêu cho từng skill. Real executors chưa kiểm trên OS thật. Không coi source đã có là resource production sẵn sàng.

## Danh mục source mới

- files.search, files.open, files.index.
- clipboard, text.transform.
- proc.run, proc.status.
- app.catalog, app.launcher.
- browser.launch.
- web.search, web.fetch.

## Blocker/chi tiết cần làm rõ hoặc kiểm trước code

- app.catalog/launcher và files.open đã chốt cách lựa chọn và giới hạn verification; còn triển khai/test.
- User đã làm rõ: path runtime là parameter được phép tuyệt đối; không cần opaque ID. Đã sửa AG-9 và SKILL P2/P4. Cấm hardcode path máy trong source/manifest/config vẫn giữ.
- Đã chốt executable/argv và PowerShell script. Confirmation không tự nâng quyền OS.
- TTS engine thật chưa chọn; text output và queue có thể hoàn thiện độc lập, không giả có voice engine.
- Browser unknown verification phải được test với Harness: không nâng thành SUCCEEDED verified/COMPLETED chỉ vì exit code 0.

## Phát hiện source sẵn có từ lượt kiểm trước

- audio.level chọn default endpoint dù nhận device_id; chưa có binding endpoint ổn định.
- audio.level reconcile đang gọi thao tác set, không chỉ đọc; cần sửa trước bật audio thật.
- system.state chưa có pin/RAM khả dụng.

## Bước tiếp

1. Chốt các câu hỏi ảnh hưởng thực thi/quyền/verification.
2. Đọc contract/schema/compiler/executor interfaces và cập nhật thiết kế tương ứng.
3. Triển khai resource manifest + capability schemas + executor fake/real, draft skill nếu được phép trong phạm vi.
4. Unit/integration tests fake; không mở app/browser, chạy shell tùy ý hoặc sửa clipboard thật trong test mặc định.
5. Cập nhật trạng thái bằng kết quả test cụ thể; resource chưa verify đầy đủ vẫn ghi rõ giới hạn.
