---
skill_id: system.state.report
version: 0.1.0
kind: executable
status: draft
allowed_resources:
  - { id: system.state, path: resources/system.state/ }
  - { id: audio.device, path: resources/audio.device/ }
resource_scope: ["system.state", "audio.output"]
trigger:
  description: Đọc trạng thái máy cục bộ và danh mục thiết bị âm lượng để trả lời câu hỏi về tình trạng máy.
  examples: ["máy đang thế nào", "báo trạng thái hệ thống", "kiểm tra máy còn bao nhiêu dung lượng"]
variables: []
completion_checks: []
failure_modes:
  - { when: state_unavailable, then: ask_user }
  - { when: audio_enumeration_failed, then: continue }
provenance: { author: coding_agent, created_at: "2026-12-11", source: product_requirement }
---

# Báo trạng thái máy

## Trigger
Dùng khi người dùng hỏi tình trạng máy, tài nguyên còn trống hoặc thiết bị âm lượng.
Không dùng để thay đổi âm lượng.

## Variables
Không có biến bắt buộc.

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `system.read_state` | | — | `abort` |
| 2 | s2 | `audio.list_outputs` | | s1 | `continue` |

## Allowed resources
| Resource | Đường dẫn (tương đối dự án) | Quyền | Capability |
|---|---|---|---|
| `system.state` | `resources/system.state/` | read | `system.read_state` |
| `audio.device` | `resources/audio.device/` | read | `audio.list_outputs` |

## Completion checks
Không có: đây là skill read-only, không tuyên bố hoàn tất side effect.

## Failure handling
| Tình huống | Hành vi |
|---|---|
| không đọc được state | ask_user |
| không liệt kê được thiết bị | vẫn trả trạng thái máy, báo thiếu phần âm lượng |
