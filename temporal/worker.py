"""Temporal worker for the Deep Reader document analysis pipeline."""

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
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.envconfig import ClientConfig
from temporalio.worker import Worker

import activities
from workflows import TASK_QUEUE, DeepReaderAnalysisWorkflow


async def main() -> None:
    config = ClientConfig.load_client_connect_config()
    config.setdefault("target_host", "localhost:7233")
    client = await Client.connect(**config)

    with ThreadPoolExecutor() as executor:
        worker = Worker(
            client,
            task_queue=TASK_QUEUE,
            workflows=[DeepReaderAnalysisWorkflow],
            activities=activities.ACTIVITIES,
            activity_executor=executor,
        )
        print(
            f"Worker listening on task queue '{TASK_QUEUE}'. Press Ctrl+C to stop.",
            flush=True,
        )
        await worker.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
