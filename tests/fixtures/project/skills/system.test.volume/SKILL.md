---
skill_id: system.test.volume
version: 1.0.0
kind: executable
status: validated
allowed_resources:
  - { id: test.volume, path: resources/test.volume/ }
resource_scope: ["audio.output/{device_id}"]
trigger:
  description: Đặt mức âm lượng tuyệt đối cho thiết bị fixture.
  examples: ["đặt âm lượng 30 phần trăm", "chỉnh loa chính về hai mươi", "âm lượng còn năm mươi"]
variables:
  - { name: device_id, type: string, required: true, resolution: from_observation }
  - { name: level_pct, type: integer, required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: state_assert, expr: "audio.output.{device_id}.level_pct == {level_pct}" }
failure_modes:
  - { when: level_out_of_range, then: ask_user }
provenance: { author: tests, created_at: "2026-12-10", source: fixture }
---

# Fixture âm lượng

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `audio.set_volume` | `device_id={device_id}, level_pct={level_pct}` | — | `ask_user` |
