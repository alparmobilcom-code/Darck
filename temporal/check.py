"""Isolated Temporal retry test for the Deep Reader workflow.

This test uses only stand-in activities under the real activity names. It makes
no real service calls, touches no files from the app and needs no account.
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
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any, Dict

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from workflows import TASK_QUEUE, DeepReaderAnalysisWorkflow

_attempts = {"extract_keywords": 0}


@activity.defn(name="validate_document_input")
def standin_validate_document_input(request: Dict[str, Any]) -> Dict[str, Any]:
    return {"filename": "sample.txt", "format": "txt"}


@activity.defn(name="extract_document")
def standin_extract_document(request: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "title": "Sample",
        "full_text": "Temporal retries a failed activity step. The workflow resumes from the last saved step.",
        "sections": [
            {
                "index": 0,
                "text": "Temporal retries a failed activity step. The workflow resumes from the last saved step.",
                "page_number": None,
                "section_label": None,
            }
        ],
        "page_count": None,
        "truncated": False,
    }


@activity.defn(name="compute_content_hash")
def standin_compute_content_hash(text: str) -> Dict[str, Any]:
    return {"content_hash": "stand-in-hash"}


@activity.defn(name="detect_language")
def standin_detect_language(text: str) -> Dict[str, Any]:
    return {"language": "en", "confidence": 0.9}


@activity.defn(name="classify_document")
def standin_classify_document(request: Dict[str, Any]) -> Dict[str, Any]:
    return {"classification": "general_text"}


@activity.defn(name="extract_keywords")
def standin_extract_keywords(request: Dict[str, Any]) -> Dict[str, Any]:
    _attempts["extract_keywords"] += 1
    if _attempts["extract_keywords"] == 1:
        raise RuntimeError("Stand-in transient failure on the first attempt")
    return {"keywords": ["temporal", "workflow"]}


@activity.defn(name="identify_topics")
def standin_identify_topics(request: Dict[str, Any]) -> Dict[str, Any]:
    return {"topics": ["software_engineering"]}


@activity.defn(name="extract_facts")
def standin_extract_facts(request: Dict[str, Any]) -> Dict[str, Any]:
    return {"facts": []}


@activity.defn(name="summarize_document")
def standin_summarize_document(request: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "text": "Stand-in summary.",
        "provider": "stand_in",
        "is_ai_generated": False,
    }


STANDINS = [
    standin_validate_document_input,
    standin_extract_document,
    standin_compute_content_hash,
    standin_detect_language,
    standin_classify_document,
    standin_extract_keywords,
    standin_identify_topics,
    standin_extract_facts,
    standin_summarize_document,
]


async def main() -> None:
    request = {
        "filename": "sample.txt",
        "format": None,
        "content_b64": "c3RhbmQtaW4gZG9jdW1lbnQ=",
    }
    async with await WorkflowEnvironment.start_local(
        dev_server_download_version="v1.10.1",
        dev_server_startup_timeout=timedelta(minutes=1),
    ) as env:
        with ThreadPoolExecutor() as executor:
            async with Worker(
                env.client,
                task_queue=TASK_QUEUE,
                workflows=[DeepReaderAnalysisWorkflow],
                activities=STANDINS,
                activity_executor=executor,
            ):
                result = await env.client.execute_workflow(
                    DeepReaderAnalysisWorkflow.run,
                    request,
                    id="deep-reader-check",
                    task_queue=TASK_QUEUE,
                )

    attempts = _attempts["extract_keywords"]
    assert result["content_hash"] == "stand-in-hash", result
    assert result["keywords"] == ["temporal", "workflow"], result
    assert result["summary"] == "Stand-in summary.", result
    assert attempts == 2, f"Expected exactly 2 attempts, got {attempts}"

    print(f"Workflow status: completed")
    print(f"Retried activity: extract_keywords")
    print(f"Attempt count: {attempts}")


if __name__ == "__main__":
    asyncio.run(main())
