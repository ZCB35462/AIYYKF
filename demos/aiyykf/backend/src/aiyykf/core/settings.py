"""Server settings and hard budget caps (T01)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping


@dataclass(frozen=True)
class Budget:
    """Hard caps for one Agent turn. Values are starting limits, not perf promises."""

    max_model_requests_per_turn: int = 12
    max_tool_calls_per_turn: int = 20
    max_sql_executions_per_turn: int = 40
    max_external_requests_per_turn: int = 40
    max_turn_duration_seconds: int = 120
    max_sql_duration_seconds: int = 2
    max_sql_rows: int = 1000
    output_token_reserve: int = 2048
    max_evidence_tokens: int = 8192


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. for_test injects a dependency checker only."""

    root: Path
    api_host: str = "127.0.0.1"
    api_port: int = 8765
    frontend_port: int = 5173
    qdrant_host: str = "127.0.0.1"
    qdrant_port: int = 6333
    qdrant_grpc_port: int = 6334
    budget: Budget = field(default_factory=Budget)
    _dependency_checker: Callable[[], Mapping[str, bool]] | None = field(
        default=None, repr=False, compare=False
    )

    @classmethod
    def for_test(
        cls,
        path: Path,
        *,
        dependencies_ready: bool,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> "Settings":
        """Test-only constructor: injects whether external dependencies are ready."""

        def _checker() -> Mapping[str, bool]:
            return {
                "business_db": dependencies_ready,
                "qdrant": dependencies_ready,
                "model_config": dependencies_ready,
            }

        return cls(
            root=path,
            api_host=host,
            api_port=port,
            _dependency_checker=_checker,
        )

    def dependency_status(
        self,
        *,
        model_api_key: str | None = None,
        model_name: str | None = None,
    ) -> dict[str, bool]:
        """Probe deps; ``model_*`` args override env (admin runtime config)."""
        if self._dependency_checker is not None:
            return dict(self._dependency_checker())
        return self._probe_dependencies(model_api_key, model_name)

    def _probe_dependencies(
        self,
        model_api_key: str | None = None,
        model_name: str | None = None,
    ) -> dict[str, bool]:
        """Production probe: business DB file + real Qdrant HTTP + model config."""
        import os

        from .probes import probe_model_config, probe_qdrant

        db_path = self.root / "var" / "app_state.sqlite"
        qdrant = probe_qdrant(self.qdrant_host, self.qdrant_port)
        key = (
            model_api_key
            if model_api_key is not None
            else os.environ.get("AIYYKF_MODEL_API_KEY")
        )
        name = (
            model_name
            if model_name is not None
            else (
                os.environ.get("AIYYKF_MODEL_NAME")
                or os.environ.get("AIYYKF_MODEL_PROFILE")
            )
        )
        model = probe_model_config(key, name)
        return {
            "business_db": db_path.exists(),
            "qdrant": qdrant.ok,
            "model_config": model.ok,
        }
