"""M0 P02：离线/真实模型网关的**唯一构造入口**。

为什么是唯一入口：以前 /api/analysis/ask 与 /api/knowledge/ask 各自就地拼
ModelGateway，use_real_model=False 的"离线"分支在环境里有密钥时**仍然联网**
（构造函数回落读 env）。同一个开关两条路径两种结果 —— Review Focus #5 那个
「offline=True 有环境密钥却仍联网」的 bug 就是这么来的。

规则（14 计划 Task P02 / Global Constraints）：
- 离线/真实由服务端判定；**客户端不能传 execution_kind**；
- 没有凭据的调用一律 stub，绝不算 real；
- 测试替身显式标 test-double，也不算 real；
- 显式 use_real_model=False → API 层调 gateway.force_offline() 强制离线，
  即使环境/管理配置里有密钥也不联网。
"""

from __future__ import annotations

from fastapi import Request

from ..agents.model_gateway import ModelGateway


def get_model_gateway(request: Request) -> ModelGateway:
    """FastAPI Depends 入口：按运行时配置（admin DB > env > 空）构造网关。

    只负责"有没有凭据、连哪里"；offline/execution_kind 不接受任何客户端
    输入 —— 显式离线由 API 层在拿到底层事实后调用 force_offline()。
    """
    from ..core.runtime_config import resolve_model_settings

    settings = resolve_model_settings(getattr(request.app.state, "runtime_config", None))
    # 确定性采样与评测同默认：temperature=0（工具选择不靠采样）；
    # seed 留给显式配置 —— 线上入口不接受请求级覆盖。
    return ModelGateway(**settings.as_gateway_kwargs(), temperature=0.0)
