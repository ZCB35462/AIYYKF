// 角色文案独立模块（供 shell 与路由守卫共用）。

import type { MeView } from "./contracts";

export function roleLabel(me: MeView | null): string {
  if (!me) return "";
  if (me.user_id.startsWith("ops_")) return "运营人员";
  if (me.user_id === "content_editor") return "内容维护者";
  if (me.user_id === "technical_reviewer" || me.user_id === "permission_admin")
    return "技术维护者";
  return me.user_id;
}
