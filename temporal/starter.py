"""Start one Deep Reader analysis workflow for a document on disk.

Warning: this runs the real activities. It reads the given file and the
summarize_document activity can call the configured AI provider over the network.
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
import base64
import hashlib

from temporalio.client import Client
from temporalio.envconfig import ClientConfig
from temporalio.service import RPCError

from workflows import TASK_QUEUE, DeepReaderAnalysisWorkflow


async def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python temporal/starter.py <document-path>", flush=True)
        return 2

    document = Path(sys.argv[1])
    if not document.is_file():
        print(f"File not found: {document}", flush=True)
        return 2

    raw = document.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()[:16]
    workflow_id = f"deep-reader-analysis-{digest}"
    request = {
        "filename": document.name,
        "format": None,
        "content_b64": base64.b64encode(raw).decode("ascii"),
    }

    config = ClientConfig.load_client_connect_config()
    config.setdefault("target_host", "localhost:7233")
    client = await Client.connect(**config)

    handle = client.get_workflow_handle(workflow_id)
    try:
        await handle.describe()
        already_exists = True
    except RPCError:
        already_exists = False

    if already_exists:
        print(f"Workflow {workflow_id} already exists; attaching to it.", flush=True)
    else:
        await client.start_workflow(
            DeepReaderAnalysisWorkflow.run,
            request,
            id=workflow_id,
            task_queue=TASK_QUEUE,
        )
        print(f"Started workflow {workflow_id}.", flush=True)

    result = await handle.result()
    print("Status: completed", flush=True)
    print(
        f"File: {result.get('filename')} format={result.get('format')} "
        f"language={result.get('language')} classification={result.get('classification')}",
        flush=True,
    )
    print(
        f"Keywords: {len(result.get('keywords', []))} "
        f"Topics: {len(result.get('topics', []))} "
        f"Facts: {len(result.get('facts', []))}",
        flush=True,
    )
    print(f"Summary provider: {result.get('summary_provider')}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        sys.exit(130)
