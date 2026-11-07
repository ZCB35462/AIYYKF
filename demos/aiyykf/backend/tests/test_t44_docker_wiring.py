"""T44 wiring: the container configuration must match the code it ships.

These tests exist because T44 found two real mismatches between the
documented configuration and the code:

  1. ``AIYYKF_QDRANT_HOST`` was documented in ``.env.example`` but never
     read by the server, so a Qdrant running in another container was
     never contacted and the readiness probe always hit 127.0.0.1.
  2. No production code ever passed ``vector_store=`` to the retrieval
     layer, so a running Qdrant was never actually used — the dense path
     silently fell back to a local cosine over the same chunks.

They assert the wiring, not the container itself (docker is not available
in every test environment).
"""

from __future__ import annotations

import importlib
import sys

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _module(name: str):
    return importlib.import_module(name)


# --- settings honour the documented env vars -------------------------------


def test_qdrant_host_env_is_read(monkeypatch) -> None:
    """AIYYKF_QDRANT_HOST must reach Settings (compose runs Qdrant elsewhere)."""
    main = _module("aiyykf.main")
    monkeypatch.setenv("AIYYKF_QDRANT_HOST", "qdrant")
    monkeypatch.setenv("AIYYKF_QDRANT_PORT", "6333")
    settings = main._settings_from_env()
    assert settings.qdrant_host == "qdrant"
    assert settings.qdrant_port == 6333


def test_qdrant_host_defaults_to_loopback(monkeypatch) -> None:
    main = _module("aiyykf.main")
    monkeypatch.delenv("AIYYKF_QDRANT_HOST", raising=False)
    monkeypatch.delenv("AIYYKF_QDRANT_PORT", raising=False)
    settings = main._settings_from_env()
    assert settings.qdrant_host == "127.0.0.1"
    assert settings.qdrant_port == 6333


# --- the retrieval layer can actually use Qdrant ----------------------------


def test_answer_policy_question_accepts_a_vector_store() -> None:
    answer = _module("aiyykf.knowledge.answer")
    import inspect

    params = inspect.signature(answer.answer_policy_question).parameters
    assert "vector_store" in params


def test_extract_procedure_accepts_a_vector_store() -> None:
    procedure = _module("aiyykf.knowledge.procedure")
    import inspect

    params = inspect.signature(procedure.extract_procedure).parameters
    assert "vector_store" in params


def test_knowledge_api_builds_a_vector_store_from_the_env(monkeypatch) -> None:
    """The knowledge route must consult Qdrant when one is reachable."""
    knowledge = _module("aiyykf.api.knowledge")
    vector = _module("aiyykf.knowledge.vector")
    monkeypatch.setenv("AIYYKF_QDRANT_HOST", "qdrant")
    monkeypatch.setenv("AIYYKF_QDRANT_PORT", "6333")
    # Reachability is the only thing that needs faking here: the point of the
    # test is that the configured host/port reach the store.
    monkeypatch.setattr(vector.QdrantVectorStore, "available", lambda self: True)

    class _Req:
        class app:  # noqa: N801
            class state:  # noqa: N801
                vector_store = None

    store = knowledge._vector_store(_Req())
    assert store is not None
    assert store.base == "http://qdrant:6333"


def test_knowledge_api_returns_none_when_qdrant_is_unreachable(monkeypatch) -> None:
    """An unreachable Qdrant must degrade to local ranking, not raise."""
    knowledge = _module("aiyykf.api.knowledge")
    monkeypatch.setenv("AIYYKF_QDRANT_HOST", "127.0.0.1")
    monkeypatch.setenv("AIYYKF_QDRANT_PORT", "1")  # nothing listens here

    class _Req:
        class app:  # noqa: N801
            class state:  # noqa: N801
                vector_store = None

    assert knowledge._vector_store(_Req()) is None


def test_an_explicit_app_state_store_wins(monkeypatch) -> None:
    """Tests and deployments can inject a store without touching the env."""
    knowledge = _module("aiyykf.api.knowledge")
    sentinel = object()

    class _Req:
        class app:  # noqa: N801
            class state:  # noqa: N801
                vector_store = sentinel

    assert knowledge._vector_store(_Req()) is sentinel


# --- the container files exist and agree with the code ---------------------


ROOT = Path(__file__).resolve().parents[2]


def test_backend_dockerfile_exists_and_pins_python_312() -> None:
    text = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.12-slim-bookworm" in text
    assert "requirements.lock" in text
    assert "USER aiyykf" in text  # non-root
    assert "/health/live" in text


def test_backend_dockerfile_copies_assets_from_the_right_context() -> None:
    """Assets resolve relative to the package tree, so they must be copied."""
    text = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY backend/src/ /app/src/" in text
    assert "COPY assets/ /app/assets/" in text


def test_frontend_dockerfile_builds_and_serves_with_nginx() -> None:
    text = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "npm ci" in text
    assert "npm run build" in text
    assert "nginx" in text


def test_nginx_proxies_the_api_to_the_backend() -> None:
    text = (ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "location /api/" in text
    assert "proxy_pass http://aiyykf_api" in text
    assert "server backend:8765" in text


def test_compose_defines_the_three_services() -> None:
    text = (ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8")
    for service in ("backend:", "frontend:", "qdrant:"):
        assert service in text, service


def test_compose_gates_the_frontend_on_a_healthy_backend() -> None:
    """nginx resolves the upstream at start-up; it must not start too early."""
    text = (ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8")
    assert "condition: service_healthy" in text


def test_compose_passes_the_model_configuration_to_the_backend() -> None:
    text = (ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8")
    for var in (
        "AIYYKF_MODEL_PROVIDER",
        "AIYYKF_MODEL_NAME",
        "AIYYKF_MODEL_API_KEY",
        "AIYYKF_MODEL_BASE_URL",
    ):
        assert var in text, var


def test_compose_tells_the_backend_where_qdrant_is() -> None:
    """The backend container must point at the qdrant service, not localhost."""
    text = (ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8")
    assert "AIYYKF_QDRANT_HOST: qdrant" in text


def test_demo_script_exists_and_covers_the_demo_chain() -> None:
    text = (ROOT / "scripts" / "demo-one-command.sh").read_text(encoding="utf-8")
    for marker in ("docker compose", "login", "datasets/jobs", "datasets/activate", "ask"):
        assert marker in text, marker
