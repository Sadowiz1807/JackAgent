---
skill_id: system.test.echo
version: 1.0.0
kind: executable
status: validated
allowed_resources:
  - { id: test.echo, path: resources/test.echo/ }
resource_scope: ["test.echo"]
trigger:
  description: Trả lại văn bản đã nhận cho test.
  examples: ["nhắc lại câu này", "echo nội dung", "đọc lại đoạn văn"]
variables:
  - { name: text, type: string, required: true, resolution: from_user }
completion_checks: []
failure_modes:
  - { when: empty_text, then: ask_user }
provenance: { author: tests, created_at: "2026-12-10", source: fixture }
---

# Fixture echo

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `test.echo` | `text={text}` | — | `abort` |
