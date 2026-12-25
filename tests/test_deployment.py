"""Day 7 deployment checks: Dockerfile, compose file and docs.

These tests are offline and dependency-free: they read the deployment
files as text and assert the contract the demo relies on (non-root
user, /data volume, health check, shared compose volume), so a broken
Docker setup fails in CI instead of at demo time.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_dockerfile_uses_slim_python_and_installs_runtime_only():
    dockerfile = read("Dockerfile")
    assert "FROM python:3.12-slim" in dockerfile
    assert "pip install --no-cache-dir ." in dockerfile
    # Dev extras (pytest etc.) must not bloat the runtime image.
    assert "[dev]" not in dockerfile


def test_dockerfile_runs_as_non_root_with_data_volume():
    dockerfile = read("Dockerfile")
    assert "USER marketpulse" in dockerfile
    assert 'VOLUME ["/data"]' in dockerfile
    assert "MARKETPULSE_DB=/data/marketpulse.db" in dockerfile


def test_dockerfile_serves_api_on_8000_with_healthcheck():
    dockerfile = read("Dockerfile")
    assert "EXPOSE 8000" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "http://127.0.0.1:8000/health" in dockerfile
    assert '"marketpulse-api"' in dockerfile
    assert '"--host", "0.0.0.0"' in dockerfile
    assert '"--db", "/data/marketpulse.db"' in dockerfile


def test_dockerignore_excludes_data_and_caches():
    ignored = read(".dockerignore").splitlines()
    for entry in (".git", ".venv", "__pycache__", "data", "*.db"):
        assert entry in ignored


def test_compose_api_publishes_8000_and_shares_volume():
    compose = read("docker-compose.yml")
    assert '"8000:8000"' in compose
    # API and collector must see the same database volume.
    assert compose.count("marketpulse-data:/data") == 2
    assert "MARKETPULSE_DB: /data/marketpulse.db" in compose


def test_compose_collector_is_opt_in_profile():
    compose = read("docker-compose.yml")
    assert 'profiles: ["collect"]' in compose
    assert "--products" in compose
    assert "--db" in compose
    assert "/data/marketpulse.db" in compose


def test_architecture_doc_covers_pipeline_and_limitations():
    doc = read("docs/ARCHITECTURE.md")
    for term in ("ConnectionManager", "SQLite", "Replay", "FastAPI",
                 "Dashboard", "Limitations"):
        assert term in doc


def test_demo_doc_and_readme_cover_docker_flow():
    demo = read("docs/DEMO.md")
    assert "docker compose up --build" in demo
    assert "--profile collect" in demo
    readme = read("README.md")
    assert "Day 7" in readme
    assert "docker compose up --build" in readme
    assert "docs/ARCHITECTURE.md" in readme
    assert "docs/DEMO.md" in readme
