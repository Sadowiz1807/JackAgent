---
skill_id: system.test.destructive
version: 1.0.0
kind: executable
status: validated
allowed_resources:
  - { id: test.destructive, path: resources/test.destructive/ }
resource_scope: ["test.destructive/{path}"]
trigger:
  description: Xoá một file fixture; bắt buộc confirmation.
  examples: ["xoá file nháp", "xóa tệp tạm", "dọn file thử"]
variables:
  - { name: path, type: string, required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: output_assert, expr: "test.destructive file gone" }
failure_modes:
  - { when: file_missing, then: continue }
provenance: { author: tests, created_at: "2026-12-10", source: fixture }
---

# Fixture xoá file

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `test.destructive` | `path={path}` | — | `abort` |
