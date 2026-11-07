# Brief T15-admin-ui — 管理后台入口（演示级）

## Goal
Frontend tabs/pages for admin surfaces already on API: agent/dataset (stub), assets (catalogs), feedback, releases, runtime health.

## Deliverables
1. `frontend/src/features/admin/AdminLayout.tsx` + simple pages: Releases, Feedback, Scenarios, Health
2. Sidebar: 经营分析 | 制度咨询 | 管理后台
3. Reuse CSRF login; 403 shows 无权访问
4. `tests` optional frontend unit; backend unchanged unless needed
5. Update evidence-index: admin UI screenshot PENDING

## Constraints
Chinese; no fake green checks; match tokens.css. npm run build must pass.
No git. No subagents.
Report task-T15-admin-ui-report.md. Ledger `Task T15-admin-ui: complete (...)`
