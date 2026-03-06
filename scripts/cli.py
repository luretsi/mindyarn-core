"""
MindYarn CLI Management Tool
============================
Command-line interface for managing the MindYarn development environment,
container lifecycle, and maintenance tasks.

Usage:
    mindyarn --help
    mindyarn dev            # Start development server
    mindyarn worker         # Start Celery worker
    mindyarn beat           # Start Celery beat scheduler
    mindyarn db migrate     # Run database migrations
    mindyarn db reset       # Reset database (dev only)
    mindyarn health         # Check service health
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# Project root is one level above the scripts/ directory
PROJECT_ROOT = Path(__file__).parent.parent


def _require_env(name: str) -> str:
    """Return env var value or exit with a helpful error."""
    value = os.environ.get(name)
    if not value:
        print(f"Error: environment variable {name!r} is required.", file=sys.stderr)
        sys.exit(1)
    return value


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_dev(args: list[str]) -> int:
    """Start the FastAPI development server with auto-reload."""
    port = os.environ.get("MINDYARN_API_PORT", "8000")
    host = os.environ.get("MINDYARN_API_HOST", "127.0.0.1")
    cmd = [
        sys.executable, "-m", "uvicorn",
        "api.main:app",
        "--host", host,
        "--port", port,
        "--reload",
        "--reload-dir", str(PROJECT_ROOT),
        "--log-level", "debug",
    ]
    print(f"Starting dev server on http://{host}:{port}")
    return subprocess.call(cmd, cwd=PROJECT_ROOT)


def cmd_worker(args: list[str]) -> int:
    """Start a Celery worker process."""
    queue = args[0] if args else "default"
    cmd = [
        sys.executable, "-m", "celery",
        "-A", "orchestration.scheduler.celery_app:celery_app",
        "worker",
        "--loglevel=info",
        f"--queues={queue}",
        "--concurrency=4",
    ]
    print(f"Starting Celery worker (queue: {queue})")
    return subprocess.call(cmd, cwd=PROJECT_ROOT)


def cmd_beat(args: list[str]) -> int:
    """Start the Celery beat periodic-task scheduler."""
    cmd = [
        sys.executable, "-m", "celery",
        "-A", "orchestration.scheduler.celery_app:celery_app",
        "beat",
        "--loglevel=info",
        "--scheduler=celery.beat:PersistentScheduler",
    ]
    print("Starting Celery beat scheduler")
    return subprocess.call(cmd, cwd=PROJECT_ROOT)


def cmd_db(args: list[str]) -> int:
    """Database management sub-commands (migrate, reset, shell)."""
    sub = args[0] if args else "help"

    if sub == "migrate":
        print("Running Alembic migrations...")
        return subprocess.call(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=PROJECT_ROOT,
        )

    if sub == "reset":
        env = os.environ.get("MINDYARN_ENV", "development")
        if env == "production":
            print("Error: cannot reset the database in production.", file=sys.stderr)
            return 1
        print(f"Resetting database (env={env})...")
        return subprocess.call(
            [sys.executable, "-m", "alembic", "downgrade", "base"],
            cwd=PROJECT_ROOT,
        )

    if sub == "revision":
        message = args[1] if len(args) > 1 else "auto"
        return subprocess.call(
            [sys.executable, "-m", "alembic", "revision",
             "--autogenerate", "-m", message],
            cwd=PROJECT_ROOT,
        )

    print(f"Unknown db sub-command: {sub!r}. Available: migrate, reset, revision")
    return 1


def cmd_health(args: list[str]) -> int:
    """Check the health of all MindYarn services."""
    import urllib.error
    import urllib.request

    port = os.environ.get("MINDYARN_API_PORT", "8000")
    host = os.environ.get("MINDYARN_API_HOST", "127.0.0.1")
    url = f"http://{host}:{port}/health"

    print(f"Checking {url} ...")
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            body = resp.read().decode()
            print(f"  status: {resp.status}")
            print(f"  body:   {body}")
            return 0
    except urllib.error.URLError as exc:
        print(f"  FAILED: {exc}", file=sys.stderr)
        return 1


COMMANDS = {
    "dev": cmd_dev,
    "worker": cmd_worker,
    "beat": cmd_beat,
    "db": cmd_db,
    "health": cmd_health,
}

HELP = """\
MindYarn CLI — AI Agent Framework management tool

Usage:
  mindyarn <command> [args...]

Commands:
  dev               Start FastAPI dev server with --reload
  worker [queue]    Start Celery worker (default queue: "default")
  beat              Start Celery beat scheduler
  db migrate        Apply pending Alembic migrations
  db reset          Downgrade all migrations (dev only)
  db revision [msg] Create a new Alembic revision
  health            Ping the /health endpoint

Options:
  --help, -h        Show this message

Environment variables (with defaults):
  MINDYARN_ENV          development
  MINDYARN_API_HOST     127.0.0.1
  MINDYARN_API_PORT     8000
"""


def main() -> None:
    argv = sys.argv[1:]

    if not argv or argv[0] in ("-h", "--help"):
        print(HELP)
        sys.exit(0)

    command = argv[0]
    rest = argv[1:]

    if command not in COMMANDS:
        print(f"Unknown command: {command!r}\n", file=sys.stderr)
        print(HELP, file=sys.stderr)
        sys.exit(1)

    # Change to project root so relative imports and paths resolve correctly
    os.chdir(PROJECT_ROOT)
    sys.exit(COMMANDS[command](rest))


if __name__ == "__main__":
    main()
