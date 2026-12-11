---
skill_id: research.user.ask
version: 0.1.0
kind: advisory
status: draft
allowed_resources: []
resource_scope: []
trigger:
  description: Hướng dẫn model tạo decision.ask_user đúng form khi thiếu lựa chọn chủ quan hoặc thiếu thông tin không đọc được.
  examples: ["bạn thích kiểu nào", "chọn tác vụ nào", "dùng thư mục nào"]
variables: []
completion_checks: []
failure_modes:
  - { when: user_does_not_answer, then: abort }
decision_type: ask_user
provenance: { author: coding_agent, created_at: "2026-12-11", source: product_requirement }
---

# Hỏi người dùng (advisory)

Skill này không dispatch và không tiêu tool budget. Nó chỉ nhắc form câu hỏi:
text có label task, purpose đúng, missing_fields/argument_context nhất quán,
choices có id/label; confirmation phải kèm proposal do Harness xác thực.
