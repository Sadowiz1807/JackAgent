---
skill_id: system.domain.action
version: 0.1.0
kind: executable
status: draft
allowed_resources:
  - { id: resource.id, path: resources/resource.id/ }
resource_scope: ["resource.lock.key"]
trigger:
  description: Một câu mô tả ngắn giúp phân biệt skill này với skill gần nghĩa.
  examples: ["ví dụ tiếng Việt thật", "ví dụ thứ hai", "ví dụ thứ ba"]
variables:
  - { name: target, type: string, required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: state_assert, expr: "resource.state.{target} == expected" }
failure_modes:
  - { when: target_missing, then: ask_user }
provenance: { author: coding_agent, created_at: "2026-12-11", source: template }
---

# Tên skill

## Trigger
Mô tả khi nào dùng và khi nào không dùng.

## Variables
| Biến | Kiểu | Bắt buộc | Lấy từ |
|---|---|---|---|
| target | string | ✅ | lời user |

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `capability.name` | `target={target}` | — | `ask_user` |

## Allowed resources
| Resource | Đường dẫn (tương đối dự án) | Quyền | Capability |
|---|---|---|---|
| `resource.id` | `resources/resource.id/` | read/write | `capability.name` |

## Completion checks
- `c1`: mô tả cách đọc lại trạng thái.

## Failure handling
| Tình huống | Hành vi |
|---|---|
| thiếu target | ask_user |
