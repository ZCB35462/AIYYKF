// 计划 T15 resultModel：仅当事件属于活动 run 且条件修订号匹配时才更新结果。
// 纯函数、无副作用——竞态丢弃（旧响应晚到）在这里可测。

import type { AnalysisResultView } from "../../app/contracts";

export interface ResultState {
  activeRunId: string | null;
  revision: number | null;
  updating: boolean;
  result: AnalysisResultView | null;
}

export const initialResultState: ResultState = {
  activeRunId: null,
  revision: null,
  updating: false,
  result: null,
};

export interface ResultEvent {
  run_id: string;
  revision?: number | null;
  result: AnalysisResultView | null;
}

export function acceptResult(
  state: ResultState,
  event: ResultEvent
): ResultState {
  if (event.run_id !== state.activeRunId) return state;
  if (
    state.revision !== null &&
    event.revision !== null &&
    event.revision !== undefined &&
    event.revision !== state.revision
  ) {
    return state;
  }
  return { ...state, result: event.result, updating: false };
}
