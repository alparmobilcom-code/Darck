# Temporal durable workflow: Deep Reader document analysis

This folder adds a Temporal durable workflow around an existing multi-step
process in this project. The application code is not changed. Nothing in the
running app calls this workflow until you wire it in.

## What Temporal does

When a step fails, Temporal retries it. When the process crashes, the workflow resumes from the last saved step instead of starting over. Temporal calls this durable execution, and it is open source (MIT).

Temporal is not a queue, a scheduler, a task runner or a message broker. It is
a durable workflow runtime: workflow state (the event history) is saved by the
Temporal service after every step, and workflows must stay deterministic.
Network, file, database and LLM calls belong in activities, not in workflow
code.

## The process

Process: Deep Reader document analysis pipeline.
Source: `deep_reader/service.py` (`DeepReaderService.analyze_bytes`), which
composes module-level functions from `deep_reader/validation.py`,
`deep_reader/extractors.py`, `deep_reader/analyzer.py` and
`deep_reader/summarizer.py`.

The workflow `DeepReaderAnalysisWorkflow` calls these activities in order:

1. `validate_document_input` (`deep_reader/validation.py`) - checks size,
   filename, format and magic bytes. Retryable failures: transient error while
   loading `config/deep_reader.json` or memory pressure while inspecting a DOCX
   archive.
2. `extract_document` (`deep_reader/extractors.py`) - extracts title, sections
   and full text from the document bytes. Retryable failures: transient I/O or
   memory errors while parsing PDF/DOCX/HTML content.
3. `compute_content_hash` (`deep_reader/analyzer.py`) - computes the normalized
   SHA-256 hash used for duplicate detection. Retryable failures: transient
   memory pressure on large text.
4. `detect_language` (`deep_reader/analyzer.py`) - detects language and
   confidence. Retryable failures: transient resource errors.
5. `classify_document` (`deep_reader/analyzer.py`) - classifies the document
   type. Retryable failures: transient resource errors.
6. `extract_keywords` (`deep_reader/analyzer.py`) - ranks top keywords.
   Retryable failures: transient resource errors.
7. `identify_topics` (`deep_reader/analyzer.py`) - identifies domain topics.
   Retryable failures: transient resource errors.
8. `extract_facts` (`deep_reader/analyzer.py`) - extracts source-attributed
   facts. Retryable failures: transient resource errors.
9. `summarize_document` (`deep_reader/summarizer.py`) - creates the configured
   summarizer and summarizes the text. Retryable failures: AI provider network
   timeout, rate limit (HTTP 429) or temporary 5xx response. With no provider
   configured, the extractive fallback runs locally.

Each activity has `RetryPolicy(maximum_attempts=5)` and a
`start_to_close_timeout` above its slowest run (60 s for validation and summary,
120 s for extraction, 30 s for the analyzer steps).

## Files

- `temporal/activities.py` - `@activity.defn` wrappers. Each wrapper imports
  the real project function inside its body, so tests need no app dependencies.
  Inputs and results are plain dicts (document bytes are base64 strings). No
  secrets, hashes or tokens are stored in inputs or results.
- `temporal/workflows.py` - deterministic `@workflow.defn` class
  `DeepReaderAnalysisWorkflow`. It calls `workflow.execute_activity` per step
  with a retry policy and imports `activities` through
  `workflow.unsafe.imports_passed_through()`.
- `temporal/worker.py` - connects a Temporal `Client`, registers the workflow
  and activities on the task queue `deep-reader-pipeline`, and runs the worker.
- `temporal/starter.py` - connects a client and starts one workflow for a
  document path you pass on the command line. It reads the file and calls the
  real activities, and `summarize_document` can call the configured AI provider
  over the network. It is idempotent by workflow ID: the ID is
  `deep-reader-analysis-<sha256 of file bytes>`, so starting the same file
  again attaches to the existing workflow instead of creating a new one.
- `temporal/server.py` - starts a local Temporal development server with the
  Web UI on http://localhost:8233 and stays running until Ctrl+C or SIGTERM.
  For development only; its history is kept in memory.
- `temporal/check.py` - isolated test. It starts a local Temporal development
  server, runs a worker with stand-in activities under the real activity names,
  and asserts that one activity that fails once is retried exactly once and the
  workflow completes. It makes no real service calls and needs no account.

## Commands

The project virtual environment is `.venv` (created with the project Python;
`temporalio==1.37.0` is listed in `requirements.txt`). Run commands from the
project root. With your app dependencies installed in `.venv`:

```
.venv\Scripts\python.exe temporal\server.py
.venv\Scripts\python.exe temporal\worker.py
.venv\Scripts\python.exe temporal\starter.py path\to\document.txt
```

Run each in its own terminal. `server.py` must stay open; open
http://localhost:8233 to inspect workflow runs and retries. `worker.py` must be
running before `starter.py` starts a workflow.

The isolated retry test uses only stand-ins:

```
.venv\Scripts\python.exe -B temporal\check.py
```

Warning: `starter.py` runs the real pipeline, including the configured
summarizer network call. The application itself is unchanged until the
workflow is wired into it.

Tutorials: https://learn.temporal.io/getting_started/python/
