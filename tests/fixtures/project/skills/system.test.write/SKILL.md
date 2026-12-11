---
skill_id: system.test.write
version: 1.0.0
kind: executable
status: validated
allowed_resources:
  - { id: test.write, path: resources/test.write/ }
resource_scope: ["test.file/{path}"]
trigger:
  description: Ghi một file fixture trong data/test_files.
  examples: ["ghi file báo cáo", "tạo file nháp", "lưu nội dung vào file"]
variables:
  - { name: path, type: string, required: true, resolution: from_user }
  - { name: content, type: string, required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: output_assert, expr: "test.write path exists" }
failure_modes:
  - { when: readback_mismatch, then: abort }
provenance: { author: tests, created_at: "2026-12-10", source: fixture }
---

# Fixture ghi file

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `test.write` | `path={path}, content={content}` | — | `abort` |
