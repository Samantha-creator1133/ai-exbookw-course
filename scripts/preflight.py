#!/usr/bin/env python3
"""Run sequential pre-push checks for The Secret Library."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
IMAGE_TAGS: list[str] = []


class CheckFailed(RuntimeError):
    """A preflight stage failed with an actionable explanation."""


def _run(
    command: list[str], *, cwd: Path = ROOT, label: str, timeout: int | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as error:
        raise CheckFailed(f"{label}: command not found: {command[0]}") from error
    except subprocess.TimeoutExpired as error:
        raise CheckFailed(f"{label}: command timed out after {error.timeout} seconds") from error

    if result.returncode:
        output = (result.stdout + result.stderr).strip()
        lines = output.splitlines()
        if label.startswith("Docker build"):
            useful = [
                line
                for line in lines
                if "ERROR:" in line
                or line.startswith(" > ")
                or line.startswith("Dockerfile:")
                or "npm ERR!" in line
                or "failed to solve" in line
            ]
            tail = "\n".join(useful[-12:] or lines[-8:])
        else:
            tail = "\n".join(lines[-18:])
        reason = f"{label} failed (exit {result.returncode})."
        if tail:
            reason += f"\n{tail}"
        raise CheckFailed(reason)
    return result


def _progress(message: str) -> None:
    print(f"  → {message}", flush=True)


def check_python() -> None:
    _progress("Compiling Python modules in app/, scripts/ and check_db.py")
    _run(
        [sys.executable, "-m", "compileall", "-q", "app", "scripts", "check_db.py"],
        label="Python compilation",
    )


def _ensure_docker() -> str:
    docker = shutil.which("docker")
    if not docker:
        raise CheckFailed("Docker CLI was not found. Install/start Docker Desktop and retry.")
    result = subprocess.run(
        [docker, "info"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        raise CheckFailed("Docker is installed but its daemon is unavailable. Start Docker Desktop and retry.")
    return docker


def _build_image(docker: str, dockerfile: str, context: Path, suffix: str) -> str:
    tag = f"secret-library-preflight-{os.getpid()}-{suffix}"
    IMAGE_TAGS.append(tag)
    _run(
        [docker, "build", "--progress=plain", "--file", dockerfile, "--tag", tag, str(context)],
        label=f"Docker build ({dockerfile})",
    )
    return tag


def _docker_python(docker: str, image: str, code: str, label: str) -> None:
    _progress(label)
    _run(
        [docker, "run", "--rm", "--entrypoint", "python", image, "-c", code],
        label=label,
    )


def check_react() -> None:
    """Build the frontend in its Node Docker stage without installing Node locally."""
    docker = _ensure_docker()
    _progress("Building the React frontend in Docker (no local Node/npm needed)")
    # The frontend Dockerfile copies frontend/ and therefore expects repository root context.
    _build_image(docker, "frontend/Dockerfile", ROOT / "frontend", "react")


def check_docker() -> None:
    docker = _ensure_docker()
    _progress("Building the local Dockerfile")
    local_image = _build_image(docker, "Dockerfile", ROOT, "local")
    _progress("Building Dockerfile.render")
    render_image = _build_image(docker, "Dockerfile.render", ROOT, "render")

    _docker_python(
        docker,
        local_image,
        "import app.main; assert callable(app.main.main)",
        "Local image runtime import",
    )
    _docker_python(
        docker,
        render_image,
        (
            "from pathlib import Path; from sqlalchemy import create_engine; "
            "from app.api import app, health_check, readiness_check; "
            "assert health_check() == {'status': 'ok', 'service': 'The Secret Library'}; "
            "app.state.database_engine = create_engine('sqlite://'); "
            "assert readiness_check()['status'] == 'ok'; "
            "paths = {route.path for route in app.routes}; "
            "assert {'/health', '/ready', '/api/books/search'}.issubset(paths); "
            "assert any(getattr(route, 'name', None) == 'frontend' for route in app.routes); "
            "assert Path('/app/frontend_dist/index.html').is_file()"
        ),
        "Render image API/frontend smoke check",
    )


def _changed_files() -> list[str]:
    tracked = _run(
        ["git", "diff", "--name-only", "--no-ext-diff", "-z", "HEAD"],
        label="Git changed-file discovery",
    ).stdout
    latest_commit = _run(
        ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "HEAD"],
        label="Git latest-commit file discovery",
    ).stdout
    untracked = _run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        label="Git untracked-file discovery",
    ).stdout
    candidates = [*tracked.split("\0"), *latest_commit.split("\0"), *untracked.split("\0")]
    return sorted({name for name in candidates if name and (ROOT / name).is_file()})


def check_secrets() -> None:
    _progress("Scanning changed, latest-commit and untracked files with detect-secrets")
    scanner = shutil.which("detect-secrets-hook")
    if not scanner:
        raise CheckFailed(
            "detect-secrets-hook was not found. Install the existing scanner with "
            "`python -m pip install detect-secrets`, then retry."
        )

    baseline = ROOT / ".secrets.baseline"
    if not baseline.is_file():
        raise CheckFailed("The project .secrets.baseline file is missing.")

    files = _changed_files()
    if not files:
        return

    try:
        result = subprocess.run(
            [scanner, "--json", "--baseline", str(baseline), *files],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise CheckFailed(f"Could not start detect-secrets-hook: {error}") from error

    try:
        report = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as error:
        raise CheckFailed(
            "detect-secrets-hook returned an unreadable report; raw output was suppressed."
        ) from error

    findings = report.get("results", {})
    if result.returncode or findings:
        safe_findings = []
        for filename, entries in findings.items():
            for finding in entries:
                safe_findings.append(
                    f"{filename}:{finding.get('line_number', '?')} ({finding.get('type', 'candidate')})"
                )
        detail = ", ".join(safe_findings) if safe_findings else "scanner returned an error"
        raise CheckFailed(
            "Potential secret(s) detected: "
            f"{detail}. Values were suppressed; inspect the listed lines locally."
        )


def _require_file(relative_path: str) -> str:
    path = ROOT / relative_path
    if not path.is_file():
        raise CheckFailed(f"Required project file is missing: {relative_path}")
    return path.read_text(encoding="utf-8")


def check_config() -> None:
    _progress("Checking environment examples, ignore rules, Docker and Render configuration, and frontend boundaries")
    ignore_text = _require_file(".gitignore")
    dockerignore_text = _require_file(".dockerignore")
    env_example = _require_file(".env.example")
    dockerfile = _require_file("Dockerfile")
    render_dockerfile = _require_file("Dockerfile.render")
    render_config = _require_file("render.yaml")
    render_entrypoint = _require_file("app/render_api.py")
    api_source = _require_file("app/api.py")
    package = json.loads(_require_file("frontend/package.json"))
    requirements = _require_file("requirements.txt")
    _require_file("docker-compose.yml")

    env_keys = {
        line.partition("=")[0].strip()
        for line in env_example.splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    }
    required_env_keys = {
        "BOT_TOKEN",
        "DATABASE_URL",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "ADMIN_PASSWORD",
        "ADMIN_SESSION_SECRET",
        "PORT",
        "API_PROXY_TARGET",
    }
    missing_env = sorted(required_env_keys - env_keys)
    if missing_env:
        raise CheckFailed(".env.example is missing variable names: " + ", ".join(missing_env))

    for ignored_path in (".env", ".env.local"):
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", "-q", ignored_path],
            cwd=ROOT,
            check=False,
        )
        if result.returncode:
            raise CheckFailed(f".gitignore does not protect {ignored_path}.")

    tracked = _run(["git", "ls-files", "-z"], label="Git tracked-file check").stdout.split("\0")
    exposed_env_files = [
        path
        for path in tracked
        if path == ".env" or (path.startswith(".env.") and path != ".env.example")
    ]
    if exposed_env_files:
        raise CheckFailed("Environment file(s) are tracked by Git: " + ", ".join(exposed_env_files))

    required_dockerignore = (".git", ".env", ".env.*", "!.env.example", "node_modules", "__pycache__")
    missing_dockerignore = [pattern for pattern in required_dockerignore if pattern not in dockerignore_text]
    if missing_dockerignore:
        raise CheckFailed(".dockerignore is missing exclusions: " + ", ".join(missing_dockerignore))

    if "build" not in package.get("scripts", {}):
        raise CheckFailed("frontend/package.json must define the React build script.")
    for dependency in ("react", "react-dom", "vite"):
        if dependency not in package.get("dependencies", {}) | package.get("devDependencies", {}):
            raise CheckFailed(f"frontend/package.json is missing dependency {dependency}.")

    if "Dockerfile.render" not in render_config or "healthCheckPath: /ready" not in render_config:
        raise CheckFailed("render.yaml must use Dockerfile.render and the /ready health check.")
    if "python -m app.render_api" not in render_config or '"python", "-m", "app.render_api"' not in render_dockerfile:
        raise CheckFailed("Render must start the API with app.render_api.")
    if "os.getenv(\"PORT\"" not in render_entrypoint or "host=\"0.0.0.0\"" not in render_entrypoint:
        raise CheckFailed("app.render_api must bind to 0.0.0.0 and read the PORT environment variable.")
    if '@app.get("/health"' not in api_source or '@app.get("/ready"' not in api_source:
        raise CheckFailed("The API must define both /health and /ready endpoints.")
    if "watchfiles" not in dockerfile or "python -m app.main" not in dockerfile:
        raise CheckFailed("The local Dockerfile must retain the Telegram bot entry point.")
    if not re.search(r"(?i)fastapi", requirements) or not re.search(r"(?i)sqlalchemy", requirements):
        raise CheckFailed("requirements.txt must include FastAPI and SQLAlchemy.")

    frontend_sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "frontend" / "src").rglob("*")
        if path.is_file() and path.suffix in {".js", ".jsx", ".ts", ".tsx"}
    )
    browser_secret_access = re.search(
        r"(?:import\.meta\.env|process\.env)\.(?:VITE_)?(?:OPENAI_API_KEY|DATABASE_URL|BOT_TOKEN)"
        r"|https?://api\.openai\.com",
        frontend_sources,
        flags=re.IGNORECASE,
    )
    if browser_secret_access:
        raise CheckFailed("Frontend source contains a direct secret/API access pattern.")


def _cleanup_images(docker: str | None) -> None:
    if not docker:
        return
    for tag in reversed(IMAGE_TAGS):
        subprocess.run(
            [docker, "image", "rm", "--force", tag],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def main() -> int:
    stages = [
        ("Python", check_python),
        ("React", check_react),
        ("Docker", check_docker),
        ("Secrets", check_secrets),
        ("Config", check_config),
    ]
    completed: list[str] = []
    docker = shutil.which("docker")
    try:
        for name, check in stages:
            print(f"{name}: running...", flush=True)
            try:
                check()
            except CheckFailed as error:
                print(" | ".join([*(f"{stage} OK" for stage in completed), f"{name} FAILED"]))
                print(f"{name}: {error}", file=sys.stderr)
                return 1
            except Exception as error:  # Keep failures actionable without hiding the stage.
                print(" | ".join([*(f"{stage} OK" for stage in completed), f"{name} FAILED"]))
                print(f"{name}: unexpected {type(error).__name__}: {error}", file=sys.stderr)
                return 1
            completed.append(name)
            print(f"{name} OK", flush=True)
        print(" | ".join(f"{stage} OK" for stage in completed) + " | PASSED")
        return 0
    finally:
        _cleanup_images(docker)


if __name__ == "__main__":
    raise SystemExit(main())
