import type { MeView } from "./contracts";

export function defaultWorkspace(me: Pick<MeView, "capabilities" | "data_scopes"> | null): string {
  return me?.capabilities.includes("run_analysis") && me.data_scopes.length ? "/analysis" : "/knowledge";
}
