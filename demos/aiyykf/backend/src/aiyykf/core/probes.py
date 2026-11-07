"""Environment probes: Docker/Qdrant/model config (T01 completion)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProbeResult:
    name: str
    ok: bool
    detail: str
    data: dict[str, Any] | None = None


def probe_qdrant(host: str = "127.0.0.1", port: int = 6333, timeout: float = 2.0) -> ProbeResult:
    """HTTP GET /readyz + /collections — real service, not a stub."""
    base = f"http://{host}:{port}"
    try:
        with urllib.request.urlopen(f"{base}/readyz", timeout=timeout) as resp:
            ready_body = resp.read().decode("utf-8", errors="replace")
            ready_status = resp.status
        with urllib.request.urlopen(f"{base}/collections", timeout=timeout) as resp:
            collections = json.loads(resp.read().decode("utf-8"))
            collections_status = resp.status
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return ProbeResult("qdrant", False, f"unreachable: {exc}")

    ok = ready_status == 200 and collections_status == 200
    names = [c.get("name") for c in collections.get("result", {}).get("collections", [])]
    return ProbeResult(
        "qdrant",
        ok,
        f"readyz={ready_status} collections={len(names)}",
        {"readyz": ready_body.strip(), "collections": names},
    )


def probe_docker_server(timeout: float = 5.0) -> ProbeResult:
    """Check docker engine via CLI (compose path is docker-compose on this host)."""
    import shutil
    import subprocess

    docker = shutil.which("docker")
    if not docker:
        return ProbeResult("docker", False, "docker CLI not found")
    try:
        proc = subprocess.run(
            [docker, "version", "--format", "{{.Server.Version}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ProbeResult("docker", False, f"error: {exc}")
    if proc.returncode != 0:
        return ProbeResult("docker", False, proc.stderr.strip()[:200] or "server unavailable")
    version = proc.stdout.strip()
    return ProbeResult("docker", True, f"server {version}", {"server_version": version})


def probe_model_config(api_key: str | None, model_name: str | None) -> ProbeResult:
    """Config presence only — real tool roundtrip is a separate compatibility probe."""
    missing = []
    if not api_key:
        missing.append("api_key")
    if not model_name:
        missing.append("model_name")
    if missing:
        return ProbeResult("model_config", False, "missing: " + ",".join(missing))
    return ProbeResult(
        "model_config",
        True,
        f"profile={model_name}",
        {"model_name": model_name},
    )


def run_all_probes(
    *,
    qdrant_host: str = "127.0.0.1",
    qdrant_port: int = 6333,
    model_api_key: str | None = None,
    model_name: str | None = None,
    business_db_ready: bool = False,
) -> dict[str, ProbeResult]:
    results = {
        "business_db": ProbeResult(
            "business_db", business_db_ready, "ready" if business_db_ready else "not initialized"
        ),
        "docker": probe_docker_server(),
        "qdrant": probe_qdrant(qdrant_host, qdrant_port),
        "model_config": probe_model_config(model_api_key, model_name),
    }
    return results
