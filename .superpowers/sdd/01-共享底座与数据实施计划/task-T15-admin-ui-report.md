# Task T15-admin-ui Report — 管理后台入口（演示级）

## Status
DONE

## Deliverables
1. `frontend/src/features/admin/AdminLayout.tsx` — 管理后台壳 + 子导航（发布管理 / 反馈处理 / 资产目录 / 运行时健康）
2. `frontend/src/features/admin/ReleasesPage.tsx` — GET `/api/admin/config/releases` + POST `/api/admin/config/activate`
3. `frontend/src/features/admin/FeedbackPage.tsx` — GET `/api/feedback/mine` + POST `/api/feedback/{id}/review`
4. `frontend/src/features/admin/ScenariosPage.tsx` — 资产目录 stub（指标/语料/数据集/评测，无写操作）
5. `frontend/src/features/admin/HealthPage.tsx` — GET `/health/live` + `/health/ready`
6. `frontend/src/features/admin/api.ts` — 共享 CSRF login + typed fetch（403 → 无权访问）
7. `frontend/src/main.tsx` — sidebar 增加「管理后台」tab（经营分析 | 制度咨询 | 管理后台）

## Sidebar
```
经营分析 | 制度咨询 | 管理后台
```

## Auth / CSRF
- 复用 `POST /api/auth/login`（session cookie + `X-CSRF-Token`），登录 `permission_admin` / `demo-admin`
- 所有管理接口携带 `credentials: "include"` + `X-CSRF-Token`
- 403 响应统一显示「无权访问」

## 403 handling
`api.ts` 的 `apiGet` / `apiPost` 捕获 `status === 403` 时将消息替换为「无权访问」，各页面 `error` state 显示。

## Build
```
tsc -b && vite build  →  ✓ built in 386ms
dist/index.html 0.40 kB
dist/assets/index-OW3PyQse.css 1.41 kB
dist/assets/index-BK-JkYrf.js 161.39 kB
```

## Backend regression
```
pytest tests/  →  300 passed, 1 warning in 31.05s
```
（与 T19 基线 300/300 一致，无回归）

## Evidence index
`reports/evidence-index.md` §5.2 新增 `07-admin-ui.png` 行，状态 PENDING。

## Files touched
- `demos/aiyykf/frontend/src/features/admin/AdminLayout.tsx` (new)
- `demos/aiyykf/frontend/src/features/admin/ReleasesPage.tsx` (new)
- `demos/aiyykf/frontend/src/features/admin/FeedbackPage.tsx` (new)
- `demos/aiyykf/frontend/src/features/admin/ScenariosPage.tsx` (new)
- `demos/aiyykf/frontend/src/features/admin/HealthPage.tsx` (new)
- `demos/aiyykf/frontend/src/features/admin/api.ts` (new)
- `demos/aiyykf/frontend/src/main.tsx` (sidebar + route)
- `demos/aiyykf/reports/evidence-index.md` (admin UI screenshot PENDING)

## Notes
- ScenariosPage 是 stub：agent/dataset 管理接口未在后端计划内提供，不展示假数据。
- 管理员账号 `permission_admin` / `demo-admin` 与现有 AnalysisPage 的 `ops_east` 不同；本页独立登录。
- HealthPage 无需认证（/health/* 为公开端点）。
- 后端代码零改动。
