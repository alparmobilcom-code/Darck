"""Local Temporal development server with the Web UI for the Deep Reader workflow.

For development only: workflow history is kept in memory. The server stays
running until Ctrl+C or SIGTERM. Do not use this for production data.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

try:
    import temporalio  # noqa: F401
except ImportError:
    _project_root = Path(__file__).resolve().parent.parent
    _venv_prefix = _project_root / ".venv"
    _venv_python = _venv_prefix / "Scripts" / "python.exe"
    if (
        os.path.normcase(os.path.abspath(sys.prefix)) != os.path.normcase(str(_venv_prefix))
        and _venv_python.exists()
    ):
        raise SystemExit(
            subprocess.call(
                [str(_venv_python), "-B", str(Path(__file__).resolve()), *sys.argv[1:]]
            )
        )
    raise

import asyncio
import signal
from datetime import timedelta

from temporalio.testing import WorkflowEnvironment


def _raise_keyboard_interrupt(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


async def main() -> None:
    env = await WorkflowEnvironment.start_local(
        port=7233,
        ui=True,
        ui_port=8233,
        dev_server_download_version="v1.10.1",
        dev_server_startup_timeout=timedelta(minutes=1),
    )
    try:
        print("Temporal development server started (in-memory history).", flush=True)
        print("Web UI: http://localhost:8233", flush=True)
        await asyncio.Event().wait()
    finally:
        await env.shutdown()
        print("Temporal development server stopped.", flush=True)


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGTERM, _raise_keyboard_interrupt)
    except (AttributeError, ValueError):
        pass
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
