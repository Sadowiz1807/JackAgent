---
skill_id: system.audio.set_volume
version: 0.1.0
kind: executable
status: draft
allowed_resources:
  - { id: audio.level, path: resources/audio.level/ }
resource_scope: ["audio.output/{device_id}"]
trigger:
  description: Đặt mức âm lượng tuyệt đối cho một thiết bị đầu ra. Không dùng cho "to hơn chút" khi chưa đọc mức hiện tại.
  examples: ["đặt âm lượng 30 phần trăm", "chỉnh loa chính về năm mươi", "âm lượng còn hai mươi phần trăm"]
variables:
  - { name: device_id, type: string, required: true, resolution: from_observation }
  - { name: level_pct, type: integer, required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: state_assert, expr: "audio.output.{device_id}.level_pct == {level_pct}" }
failure_modes:
  - { when: device_unavailable, then: ask_user }
  - { when: level_out_of_range, then: ask_user }
  - { when: readback_mismatch, then: abort }
provenance: { author: coding_agent, created_at: "2026-12-11", source: product_requirement }
---

# Đặt âm lượng

## Trigger
Dùng khi người dùng muốn **đặt một mức tuyệt đối**. Không dùng cho "to hơn chút"
(nếu chưa có mức hiện tại thì phải đọc state trước bằng skill đọc).

## Variables
| Biến | Kiểu | Bắt buộc | Lấy từ |
|---|---|---|---|
| device_id | string | ✅ | observation danh mục thiết bị (`audio.list_outputs`) |
| level_pct | integer | ✅ | lời user, qua resolver số/đơn vị |

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `audio.set_volume` | `device_id={device_id}, level_pct={level_pct}` | — | `ask_user` |

## Allowed resources
| Resource | Đường dẫn (tương đối dự án) | Quyền | Capability |
|---|---|---|---|
| `audio.level` | `resources/audio.level/` | write (verify readback) | `audio.set_volume` |

## Completion checks
- `c1`: đọc lại `audio.output.{device_id}.level_pct` bằng `{level_pct}`.

## Failure handling
| Tình huống | Hành vi |
|---|---|
| thiếu `level_pct` | ask_user, nêu label task |
| nhiều thiết bị | ask_user với choices |
| readback lệch | báo partial, không tuyên bố thành công |
