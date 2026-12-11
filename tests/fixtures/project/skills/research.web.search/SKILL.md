---
skill_id: research.web.search
version: 1.0.0
kind: executable
status: validated
allowed_resources:
  - { id: test.search, path: resources/test.search/ }
resource_scope: ["net.http"]
trigger:
  description: Tìm nguồn web giả lập (read-only).
  examples: ["tìm thông tin về giá vàng", "tra cứu tài liệu", "tìm nguồn trên mạng"]
variables:
  - { name: query, type: string, required: true, resolution: from_user }
completion_checks:
  - { check_id: c1, kind: output_assert, expr: "citation present" }
failure_modes:
  - { when: blocked_domain, then: ask_user }
provenance: { author: tests, created_at: "2026-12-10", source: fixture }
---

# Fixture tìm kiếm

## Flow
| # | step_id | capability | args | depends_on | on_failure |
|---|---|---|---|---|---|
| 1 | s1 | `test.web_search` | `query={query}` | — | `abort` |
