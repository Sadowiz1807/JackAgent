---
skill_id: system.state.report
version: 1.0.0
kind: executable
status: validated
allowed_resources:
  - { id: test.state, path: resources/test.state/ }
resource_scope: ["test.state"]
trigger:
  description: Đọc trạng thái máy giả lập cho test Harness.
  examples: ["máy đang thế nào", "báo trạng thái hệ thống", "kiểm tra máy"]
variables: []
completion_checks: []
failure_modes:
  - { when: state_unavailable, then: ask_user }
provenance: { author: tests, created_at: "2026-12-10", source: fixture }
---

# Fixture trạng thái

## Trigger
Dùng trong test để thoả bootstrap gate E8.

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `test.read_state` | | — | `abort` |
