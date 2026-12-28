"""Temporal workflow for the Deep Reader document analysis pipeline.

The workflow is deterministic: it only schedules activities and passes plain
dicts between them. Network, file, database and LLM work happens in activities.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    import activities

TASK_QUEUE = "deep-reader-pipeline"


@workflow.defn
class DeepReaderAnalysisWorkflow:
    @workflow.run
    async def run(self, request: Dict[str, Any]) -> Dict[str, Any]:
        valid = await workflow.execute_activity(
            activities.validate_document_input,
            request,
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        extracted = await workflow.execute_activity(
            activities.extract_document,
            {
                "filename": valid["filename"],
                "format": valid["format"],
                "content_b64": request["content_b64"],
            },
            start_to_close_timeout=timedelta(seconds=120),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        full_text = extracted["full_text"]

        content_hash = await workflow.execute_activity(
            activities.compute_content_hash,
            full_text,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        language = await workflow.execute_activity(
            activities.detect_language,
            full_text,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        classification = await workflow.execute_activity(
            activities.classify_document,
            {
                "format": valid["format"],
                "text": full_text,
                "title": extracted["title"],
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        keywords = await workflow.execute_activity(
            activities.extract_keywords,
            {
                "text": full_text,
                "language": language["language"],
                "top_k": 12,
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        topics = await workflow.execute_activity(
            activities.identify_topics,
            {
                "text": full_text,
                "keywords": keywords["keywords"],
                "max_topics": 4,
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        facts = await workflow.execute_activity(
            activities.extract_facts,
            {
                "sections": extracted["sections"],
                "source_ref": f"file:{valid['filename']}",
                "max_facts": 8,
            },
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        summary = await workflow.execute_activity(
            activities.summarize_document,
            {
                "title": extracted["title"],
                "text": full_text,
                "max_chars": 8000,
            },
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(maximum_attempts=5),
        )

        result: Dict[str, Any] = {
            "filename": valid["filename"],
            "format": valid["format"],
            "title": extracted["title"],
            "page_count": extracted["page_count"],
            "truncated": extracted["truncated"],
            "content_hash": content_hash["content_hash"],
            "language": language["language"],
            "language_confidence": language["confidence"],
            "classification": classification["classification"],
            "keywords": keywords["keywords"],
            "topics": topics["topics"],
            "facts": facts["facts"],
            "summary": summary["text"],
            "summary_provider": summary["provider"],
            "summary_is_ai_generated": summary["is_ai_generated"],
        }
        return result
