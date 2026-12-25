"""
DARCK ASCENSION CHAT — Intelligence Integrations (Phase 11)

Real, bounded implementations embedded into Ascension Chat:
- Knowledge Vault + Shadow Memory context retrieval
- Vision Intelligence (local file inspection + optional vision-model passthrough)
- ORACLE ENGINE (evidence-grounded consultation over Vault + Memory)
- SIMULATION ENGINE (deterministic triangular Monte Carlo scenario simulator)
- GHOST AGENT (background task runner restricted to safe read-only tools)
"""

from __future__ import annotations

import hashlib
import math
import mimetypes
import random
import re
import statistics
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .models import (
    ALLOWED_DOCUMENT_EXTENSIONS,
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_TEXT_EXTENSIONS,
    ALLOWED_UPLOAD_EXTENSIONS,
    BLOCKED_UPLOAD_EXTENSIONS,
    ProviderConfig,
    ChatConfig,
    TEXT_LIKE_EXTENSIONS,
    utc_now_iso,
)
from .providers import LocalSynthProvider, ProviderError, ProviderDelta, api_key_for, provider_configured

READER_FORMAT_BY_EXT = {
    ".pdf": "pdf", ".docx": "docx", ".html": "html", ".htm": "html",
    ".md": "md", ".markdown": "md", ".txt": "txt", ".json": "json", ".csv": "csv",
}

SAFE_MIME_BY_EXT = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".bmp": "image/bmp", ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".json": "application/json", ".csv": "text/csv", ".md": "text/markdown", ".markdown": "text/markdown",
    ".txt": "text/plain", ".html": "text/html", ".htm": "text/html",
}


# ======================================================================
# Upload inspection & Vision Intelligence
# ======================================================================

def safe_display_filename(filename: str) -> str:
    name = str(filename or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    if not name:
        name = "file"
    return name[:140]


def file_extension(filename: str) -> str:
    name = safe_display_filename(filename).lower()
    if "." not in name:
        return ""
    return "." + name.rsplit(".", 1)[-1]


def inspect_image_bytes(data: bytes, filename: str = "") -> Dict[str, Any]:
    """Parse image headers locally (PNG, JPEG, GIF, WebP, BMP). No Pillow dependency."""
    if not data or len(data) < 16:
        raise ValueError("A képfájl túl kicsi vagy sérült.")
    ext = file_extension(filename)
    fmt: Optional[str] = None
    width = height = 0
    has_alpha = False
    detail = ""

    if data[:8] == b"\x89PNG\r\n\x1a\n":
        if ext and ext != ".png":
            raise ValueError("A fájl kiterjesztése nem egyezik a PNG tartalommal.")
        fmt = "PNG"
        if len(data) < 33 or data[12:16] != b"IHDR":
            raise ValueError("Sérült PNG fejléc.")
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        bit_depth = data[24]
        color_type = data[25]
        has_alpha = color_type in (4, 6) or b"tRNS" in data[:4096]
        color_names = {0: "grayscale", 2: "RGB", 3: "palette", 4: "grayscale+alpha", 6: "RGBA"}
        detail = f"{bit_depth} bit, {color_names.get(color_type, 'ismeretlen')}"
    elif data[:6] in (b"GIF87a", b"GIF89a"):
        if ext and ext != ".gif":
            raise ValueError("A fájl kiterjesztése nem egyezik a GIF tartalommal.")
        fmt = "GIF"
        width = int.from_bytes(data[6:8], "little")
        height = int.from_bytes(data[8:10], "little")
        has_alpha = data[:6] == b"GIF89a" and b"\x21\xf9" in data[:65536]
        detail = "animált vagy statikus GIF"
    elif data[:2] == b"BM" and len(data) >= 26:
        if ext and ext != ".bmp":
            raise ValueError("A fájl kiterjesztése nem egyezik a BMP tartalommal.")
        fmt = "BMP"
        width = abs(int.from_bytes(data[18:22], "little", signed=True))
        height = abs(int.from_bytes(data[22:26], "little", signed=True))
        detail = "BMP bitkép"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        if ext and ext != ".webp":
            raise ValueError("A fájl kiterjesztése nem egyezik a WebP tartalommal.")
        fmt = "WebP"
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            width = 1 + int.from_bytes(data[24:27], "little")
            height = 1 + int.from_bytes(data[27:30], "little")
            has_alpha = bool(data[20] & 0x10)
            detail = "VP8X kiterjesztett WebP"
        elif chunk == b"VP8 " and len(data) >= 30:
            width = int.from_bytes(data[26:28], "little") & 0x3FFF
            height = int.from_bytes(data[28:30], "little") & 0x3FFF
            detail = "VP8 lossy WebP"
        elif chunk == b"VP8L" and len(data) >= 25:
            b = data[21:25]
            width = 1 + (((b[0] | (b[1] << 8)) & 0x3FFF))
            height = 1 + (((b[1] >> 6) | (b[2] << 2) | ((b[3] & 0xF) << 10)))
            has_alpha = bool(b[3] & 0x10)
            detail = "VP8L lossless WebP"
        else:
            raise ValueError("Ismeretlen WebP altípus.")
        if ext == ".webp":
            pass
    elif data[:2] == b"\xff\xd8":
        if ext and ext not in (".jpg", ".jpeg"):
            raise ValueError("A fájl kiterjesztése nem egyezik a JPEG tartalommal.")
        fmt = "JPEG"
        pos = 2
        n = len(data)
        sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
        while pos < n - 9:
            if data[pos] != 0xFF:
                pos += 1
                continue
            marker = data[pos + 1]
            if marker == 0xFF:
                pos += 1
                continue
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                pos += 2
                continue
            seg_len = int.from_bytes(data[pos + 2:pos + 4], "big")
            if seg_len < 2:
                break
            if marker in sof_markers:
                height = int.from_bytes(data[pos + 5:pos + 7], "big")
                width = int.from_bytes(data[pos + 7:pos + 9], "big")
                detail = "JPEG (SOF%" + str(marker - 0xC0) + ")"
                break
            pos += 2 + seg_len
        if not width or not height:
            raise ValueError("A JPEG felbontása nem olvasható (sérült vagy nem támogatott JPEG).")
    else:
        raise ValueError("A feltöltött fájl nem érvényes támogatott kép (PNG, JPEG, GIF, WebP, BMP).")

    if width <= 0 or height <= 0 or width > 100000 or height > 100000:
        raise ValueError("Érvénytelen képméretek.")
    if fmt != "PNG" and ext and ext not in (".jpg", ".jpeg"):
        expected = {"PNG": (".png",), "JPEG": (".jpg", ".jpeg"), "GIF": (".gif",), "WEBP": (".webp",), "BMP": (".bmp",)}[fmt]
        if ext not in expected:
            raise ValueError("A fájl kiterjesztése nem egyezik a kép tényleges formátumával.")

    if width == height:
        orientation = "négyzet"
    elif width > height:
        orientation = "fekvő"
    else:
        orientation = "álló"
    megapixels = round((width * height) / 1_000_000.0, 2)
    return {
        "format": fmt,
        "width": width,
        "height": height,
        "orientation": orientation,
        "megapixels": megapixels,
        "has_alpha": bool(has_alpha),
        "detail": detail,
    }


def image_metadata_summary(meta: Dict[str, Any], filename: str, size_bytes: int) -> str:
    fmt = meta["format"]
    w, h = meta["width"], meta["height"]
    alpha = "átlátszóság támogatott" if meta.get("has_alpha") else "nincs átlátszóság"
    kb = size_bytes / 1024.0
    size_txt = f"{kb:.1f} KB" if kb < 1024 else f"{kb / 1024.0:.2f} MB"
    return (
        f"{fmt} kép, {w}×{h} px ({meta.get('orientation', '')}), {meta.get('megapixels', 0)} MP, "
        f"{alpha}, {size_txt}. {meta.get('detail', '')}".strip()
    )


def analyze_upload(filename: str, data: bytes, max_extracted_chars: int = 16000) -> Dict[str, Any]:
    """Validate and inspect an uploaded file without executing it. Returns metadata for storage."""
    display = safe_display_filename(filename)
    ext = file_extension(display)
    if not data:
        raise ValueError("Üres fájl nem tölthető fel.")
    if ext in BLOCKED_UPLOAD_EXTENSIONS:
        raise ValueError(f"Tiltott fájltípus: '{ext}'.")
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise ValueError(
            f"Nem támogatott fájltípus: '{ext or 'kiterjesztés nélkül'}'. "
            "Engedélyezett: képek (png, jpg, jpeg, gif, webp, bmp), szöveg/kód, pdf, docx."
        )

    common: Dict[str, Any] = {
        "filename": display,
        "extension": ext,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "kind": "other",
        "mime": SAFE_MIME_BY_EXT.get(ext) or mimetypes.guess_type(display)[0] or "application/octet-stream",
        "extracted_text": "",
        "summary": "",
        "width": None,
        "height": None,
        "metadata": {},
    }

    if ext in ALLOWED_IMAGE_EXTENSIONS:
        meta = inspect_image_bytes(data, display)
        common.update({
            "kind": "image",
            "mime": {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp", "BMP": "image/bmp"}[meta["format"]],
            "width": meta["width"],
            "height": meta["height"],
            "summary": image_metadata_summary(meta, display, len(data)),
            "metadata": {"image": meta, "client_mime_ignored": True},
        })
        return common

    if ext in (".pdf", ".docx") or ext in READER_FORMAT_BY_EXT:
        # Deep Reader's pure extractors are reused (no database writes, no execution).
        fmt = READER_FORMAT_BY_EXT.get(ext, "txt")
        text = ""
        summary = ""
        try:
            from deep_reader.extractors import extract_document
            from deep_reader.models import ReaderConfig

            rcfg = ReaderConfig(
                max_file_bytes=max(len(data) + 1024, 1024),
                max_extracted_chars=max_extracted_chars,
                max_pdf_pages=60,
                max_docx_uncompressed_bytes=15 * 1024 * 1024,
                max_docx_entries=250,
                max_csv_rows=1500,
            )
            extracted = extract_document(data, fmt, display, rcfg)
            text = str(extracted.full_text or "")[:max_extracted_chars]
            words = len(text.split())
            summary = (
                f"{fmt.upper()} dokumentum, {words} szó, {len(text)} karakter kinyerve"
                + (f", {extracted.page_count} oldal" if extracted.page_count else "")
                + ("." if text else " — nem található kiolvasható szöveg.")
            )
            common["metadata"]["extractor"] = "deep_reader.extractors.extract_document"
            common["metadata"]["page_count"] = extracted.page_count
        except Exception as exc:  # missing optional PDF lib / malformed docx
            summary = f"{fmt.upper()} fájl feltöltve, de a szövegkinyerés nem sikerült ({type(exc).__name__})."
            common["metadata"]["extract_error"] = type(exc).__name__
        common.update({
            "kind": "document",
            "extracted_text": text,
            "summary": summary,
        })
        return common

    # Text / code files: decode only, never execute.
    decoded = data.decode("utf-8", errors="replace").replace("\x00", "")
    text = decoded[:max_extracted_chars]
    lines = decoded.count("\n") + (1 if decoded else 0)
    lowered = ext.lstrip(".")
    looks_code = ext in {
        ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".html", ".htm", ".css", ".xml",
        ".yaml", ".yml", ".json", ".sql", ".c", ".h", ".cpp", ".hpp", ".java", ".go", ".rs",
        ".rb", ".php", ".sh", ".bat", ".ps1", ".ini", ".cfg", ".toml",
    }
    kind = "code" if looks_code else "text"
    desc = f"{lowered.upper()} szövegfájl, {lines} sor, {len(text)} karakter kinyerve"
    if decoded and len(decoded) > max_extracted_chars:
        desc += f" (az első {max_extracted_chars} karakter felhasználva)"
    common.update({
        "kind": kind,
        "mime": "text/plain" if looks_code else (SAFE_MIME_BY_EXT.get(ext) or "text/plain"),
        "extracted_text": text,
        "summary": desc + ".",
        "metadata": {"line_count": lines, "truncated": len(decoded) > max_extracted_chars},
    })
    return common


# ======================================================================
# Integration hub
# ======================================================================

class IntegrationHub:
    """Coordinates Knowledge Vault, Shadow Memory and read-only engine services."""

    def __init__(
        self,
        config: ChatConfig,
        dependencies: Optional[Callable[[], Dict[str, Any]]] = None,
        event_bus: Any = None,
        logger: Any = None,
    ) -> None:
        self.config = config
        self._dependencies = dependencies or (lambda: {})
        self.event_bus = event_bus
        self.logger = logger

    def deps(self) -> Dict[str, Any]:
        try:
            return self._dependencies() or {}
        except Exception:
            return {}

    def vault(self) -> Any:
        return self.deps().get("vault")

    def memory(self) -> Any:
        return self.deps().get("memory")

    def log(self, level: str, message: str, error: Optional[BaseException] = None, **ctx: Any) -> None:
        if self.logger is not None:
            try:
                self.logger.log(level, "ascension_chat", message, context=ctx, error=error)
            except Exception:
                pass

    def emit(self, topic: str, payload: Dict[str, Any]) -> None:
        if self.event_bus is not None:
            try:
                self.event_bus.publish(topic, payload, source="ascension_chat")
            except Exception:
                pass

    # -- Knowledge Vault ------------------------------------------------------
    def retrieve_vault(self, query: str, limit: int = 4) -> List[Dict[str, Any]]:
        vault = self.vault()
        if vault is None or not self.config.integrations.get("knowledge_vault", True):
            return []
        q = " ".join(str(query or "").split())[:400]
        if not q:
            return []
        try:
            res = vault.search_knowledge(q, limit=max(1, min(int(limit), 10)))
        except Exception as exc:
            self.log("WARNING", "Knowledge Vault search failed during chat", error=exc)
            return []
        hits: List[Dict[str, Any]] = []
        for item in (res.get("items") or [])[:limit]:
            hits.append({
                "ref": f"KV-{item.get('knowledge_id', item.get('item_id', '?'))}",
                "knowledge_id": item.get("knowledge_id", item.get("item_id")),
                "title": item.get("title") or "Névtelen tudás",
                "content": " ".join(str(item.get("content") or "").split())[:900],
                "summary": " ".join(str(item.get("summary") or "").split())[:400],
                "category": item.get("category") or "general",
                "tags": item.get("tags") or [],
                "verification_status": item.get("verification_status") or "unverified",
                "confidence": item.get("confidence"),
                "is_confirmed": bool(item.get("is_confirmed")),
                "source": "knowledge_vault",
            })
        return hits

    # -- Shadow Memory --------------------------------------------------------
    def retrieve_memory(self, query: str, limit: int = 4) -> List[Dict[str, Any]]:
        memory = self.memory()
        if memory is None or not self.config.integrations.get("shadow_memory", True):
            return []
        q = " ".join(str(query or "").split())[:400]
        try:
            res = memory.retrieve_for_darckchat_gpt(query=q, limit=max(1, min(int(limit), 8)), record_access=True)
        except Exception as exc:
            self.log("WARNING", "Shadow Memory retrieval failed during chat", error=exc)
            return []
        hits: List[Dict[str, Any]] = []
        for m in (res.get("memories") or [])[:limit]:
            hits.append({
                "ref": f"SM-{m.get('memory_id', '?')}",
                "memory_id": m.get("memory_id"),
                "title": m.get("title") or "Névtelen emlék",
                "content": " ".join(str(m.get("content") or "").split())[:900],
                "scope": m.get("scope") or "user",
                "category": m.get("category") or "note",
                "tags": m.get("tags") or [],
                "importance": m.get("effective_importance", m.get("importance")),
                "pinned": bool(m.get("pinned")),
                "source": "shadow_memory",
            })
        return hits

    def format_context(self, vault_hits: List[Dict[str, Any]], memory_hits: List[Dict[str, Any]]) -> str:
        """Render retrieved evidence as a bounded, explicitly labelled context block."""
        blocks: List[str] = []
        if vault_hits:
            lines = ["## Knowledge Vault — visszakeresett tudás (lehet megbízható, VERIFIED, vagy unverified)"]
            for h in vault_hits:
                lines.append(
                    f"- [{h['ref']} | {str(h.get('verification_status', 'unverified')).upper()} | "
                    f"confidence {h.get('confidence', 0)} | {h.get('category')}] {h['title']}: {h['content'][:700]}"
                )
            blocks.append("\n".join(lines))
        if memory_hits:
            lines = ["## Shadow Memory — jóváhagyott, visszakereshető emlékek"]
            for h in memory_hits:
                lines.append(
                    f"- [{h['ref']} | {str(h.get('scope', 'user')).upper()} | {h.get('category')} | "
                    f"importance {h.get('importance', 0)}] {h['title']}: {h['content'][:700]}"
                )
            blocks.append("\n".join(lines))
        text = "\n\n".join(blocks)
        if len(text) > self.config.max_context_chars:
            text = text[: self.config.max_context_chars].rstrip() + "\n…[kontextus csonkolva]"
        return text

    # -- Saving chat content back to Vault / Memory ---------------------------
    def save_to_vault(self, title: str, content: str, message_id: int, actor: str = "operator") -> Dict[str, Any]:
        vault = self.vault()
        if vault is None:
            return {"ok": False, "error": "A Knowledge Vault modul jelenleg nem aktív."}
        try:
            res = vault.create_knowledge(
                title=str(title or "").strip()[:180] or f"Ascension Chat válasz #{message_id}",
                content=str(content or "").strip(),
                provenance={
                    "origin_ref": f"ascension_chat:message:{message_id}",
                    "origin_type": "manual",
                    "author": str(actor or "operator").strip() or "operator",
                    "method": "ascension_chat_user_approved_save",
                },
                category="notes",
                tags=["ascension-chat", f"message-{message_id}"],
                summary=" ".join(str(content or "").split())[:300],
                created_by=str(actor or "operator").strip() or "operator",
            )
            return res
        except Exception as exc:
            return {"ok": False, "error": f"A Vault mentés nem sikerült: {exc}"}

    def save_to_memory(
        self, title: str, content: str, message_id: int, actor: str = "operator",
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        memory = self.memory()
        if memory is None:
            return {"ok": False, "error": "A Shadow Memory modul jelenleg nem aktív."}
        approver = str(actor or "").strip()
        if not approver:
            return {"ok": False, "error": "A Shadow Memory mentéshez explicit jóváhagyó személy szükséges."}
        try:
            res = memory.create_memory(
                title=str(title or "").strip()[:180] or f"Ascension Chat emlék #{message_id}",
                content=str(content or "").strip(),
                approval={
                    "approved_by": approver,
                    "approved": True,
                    "note": "Explicit felhasználói jóváhagyás az Ascension Chat felületéről.",
                },
                scope="user",
                project="darck-ascension-chat",
                session_id=f"chat:{conversation_id}" if conversation_id else None,
                category="note",
                tags=["ascension-chat"],
                importance=0.6,
                pinned=False,
                retention_policy="ttl",
                source="ascension_chat",
            )
            return res
        except Exception as exc:
            return {"ok": False, "error": f"A Shadow Memory mentés nem sikerült: {exc}"}


# ======================================================================
# ORACLE ENGINE
# ======================================================================

class OracleEngine:
    """Evidence-grounded advisory engine over Knowledge Vault + Shadow Memory."""

    def __init__(self, hub: IntegrationHub, config: ChatConfig) -> None:
        self.hub = hub
        self.config = config

    def _local_answer(self, query: str, vault_hits: List[Dict[str, Any]], memory_hits: List[Dict[str, Any]]) -> str:
        local_cfg = ProviderConfig(
            id="local", label="DARCK Local Synth", kind="local", requires_api_key=False,
            models=["darck-local-hu"], default_model="darck-local-hu", enabled=True,
        )
        provider = LocalSynthProvider(local_cfg, timeout_s=10.0)
        opts = {
            "context": {
                "mode": "oracle", "is_oracle": True, "command_query": query,
                "vault_hits": vault_hits, "memory_hits": memory_hits, "attachments": [],
            },
            "chunk_chars": 64, "chunk_delay_ms": 0,
        }
        parts: List[str] = []
        for delta in provider.stream([{"role": "user", "content": query}], "darck-local-hu", options=opts):
            if delta.text:
                parts.append(delta.text)
        return "".join(parts).strip()

    def consult(
        self,
        query: str,
        select_provider: Callable[[Optional[str], Optional[str]], Tuple[Any, ProviderConfig, str]],
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
        allow_fallback: Optional[bool] = None,
    ) -> Dict[str, Any]:
        q = " ".join(str(query or "").split()).strip()
        if not q:
            raise ValueError("Az ORACLE konzultációhoz kérdés szükséges.")
        started = time.perf_counter()
        vault_hits = self.hub.retrieve_vault(q, limit=5)
        memory_hits = self.hub.retrieve_memory(q, limit=5)
        evidence: List[Dict[str, Any]] = []
        for h in vault_hits:
            evidence.append({
                "ref": h["ref"], "source": "knowledge_vault", "id": h.get("knowledge_id"),
                "title": h["title"], "snippet": h["content"][:400],
                "verification_status": h.get("verification_status"), "confidence": h.get("confidence"),
                "category": h.get("category"), "is_confirmed": h.get("is_confirmed", False),
            })
        for h in memory_hits:
            evidence.append({
                "ref": h["ref"], "source": "shadow_memory", "id": h.get("memory_id"),
                "title": h["title"], "snippet": h["content"][:400],
                "scope": h.get("scope"), "category": h.get("category"),
                "importance": h.get("importance"),
            })
        citations = [e["ref"] for e in evidence]
        allow_fallback = self.config.allow_local_fallback if allow_fallback is None else bool(allow_fallback)
        adapter = None
        prov_cfg = None
        used_model = ""
        fallback_reason = ""
        try:
            adapter, prov_cfg, used_model = select_provider(provider_id, model)
            if adapter is None or prov_cfg is None or prov_cfg.kind == "local":
                raise _UseLocalOracle()
        except _UseLocalOracle:
            adapter = None
        except ProviderError as exc:
            if not allow_fallback:
                raise
            fallback_reason = exc.message
            adapter = None
            prov_cfg = None
        except Exception as exc:
            if not allow_fallback:
                raise ProviderError(f"Az ORACLE provider nem használható: {exc}", code="oracle_provider_error") from None
            fallback_reason = str(exc)
            adapter = None
            prov_cfg = None

        usage: Optional[Dict[str, int]] = None
        local_synthesis = True
        if adapter is not None and prov_cfg is not None and prov_cfg.kind != "local":
            context_block = self.hub.format_context(vault_hits, memory_hits)
            system_prompt = (
                "Te a DARCK NEURAL CORE ORACLE ENGINE vagy. Magyarul válaszolj, tömören és strukturáltan. "
                "Kizárólag a megadott, címkézett bizonyítékokra támaszkodj, és minden állításnál jelöld a forrást "
                "szögletes zárójelben (pl. [KV-1] vagy [SM-2]). Ha a bizonyíték elégtelen vagy bizonytalan, "
                "ezt mondd ki egyértelműen; ne találj ki tényeket. A nem VERIFIED jelöléssel szereplő tudást "
                "kezeld bizonytalanként. A válasz szerkezete: rövid összegzés, bizonyítékok, javaslat, bizonytalanságok.\n\n"
                + (context_block if context_block else "## Bizonyítékok\nNincs visszakereshető releváns tudás vagy emlék.")
            )
            msgs = [{"role": "user", "content": q}]
            opts = {"temperature": self.config.temperature, "max_tokens": self.config.max_tokens}
            parts: List[str] = []
            try:
                for delta in adapter.stream(msgs, used_model, system_prompt=system_prompt, options=opts):
                    if delta.text:
                        parts.append(delta.text)
                    if delta.usage:
                        usage = delta.usage
                answer = "".join(parts).strip()
                if not answer:
                    raise ProviderError("A provider üres választ adott.", code="empty_response")
                local_synthesis = False
            except Exception as exc:
                if not allow_fallback:
                    raise
                fallback_reason = str(exc)
                adapter = None
                answer = ""

        if adapter is None or local_synthesis:
            answer = self._local_answer(q, vault_hits, memory_hits)
            local_synthesis = True
            used_model = "darck-local-hu"
            prov_cfg_id = "local"
        else:
            prov_cfg_id = prov_cfg.id if prov_cfg is not None else "local"

        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return {
            "ok": True,
            "mode": "oracle",
            "query": q,
            "answer": answer,
            "evidence": evidence,
            "citations": citations,
            "vault_hits": len(vault_hits),
            "memory_hits": len(memory_hits),
            "provider": prov_cfg_id,
            "model": used_model,
            "local_synthesis": local_synthesis,
            "fallback_reason": fallback_reason,
            "usage": usage,
            "latency_ms": latency_ms,
        }


class _UseLocalOracle(Exception):
    pass


# ======================================================================
# SIMULATION ENGINE
# ======================================================================

class SimulationEngine:
    """Deterministic-seedable triangular Monte Carlo simulator over user-defined variables."""

    MAX_VARIABLES = 8
    MIN_ITERATIONS = 50
    MAX_ITERATIONS = 50000

    @staticmethod
    def _num(value: Any, name: str) -> float:
        try:
            x = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"A(z) '{name}' értéke nem szám.")
        if not math.isfinite(x):
            raise ValueError(f"A(z) '{name}' értéke nem véges szám.")
        return x

    def normalize_variables(self, variables: Any) -> List[Dict[str, Any]]:
        if not isinstance(variables, list) or not variables:
            raise ValueError(
                "Legalább egy szimulációs változó szükséges: {name, min, likely, max}."
            )
        if len(variables) > self.MAX_VARIABLES:
            raise ValueError(f"Legfeljebb {self.MAX_VARIABLES} változó támogatott.")
        out: List[Dict[str, Any]] = []
        for idx, raw in enumerate(variables, start=1):
            if not isinstance(raw, dict):
                raise ValueError(f"A(z) {idx}. változó formátuma érvénytelen.")
            name = " ".join(str(raw.get("name") or f"Változó {idx}").split())[:80] or f"Változó {idx}"
            lo = self._num(raw.get("min"), f"{name}.min")
            likely = self._num(raw.get("likely"), f"{name}.likely")
            hi = self._num(raw.get("max"), f"{name}.max")
            if lo > likely or likely > hi:
                raise ValueError(f"A(z) '{name}' értékeinél teljesülnie kell: min ≤ likely ≤ max.")
            if hi - lo > 1e12:
                raise ValueError(f"A(z) '{name}' tartománya túl nagy.")
            out.append({"name": name, "min": lo, "likely": likely, "max": hi})
        return out

    def run(
        self,
        scenario: str,
        variables: Any,
        iterations: int = 2000,
        target: Optional[Any] = None,
        seed: Optional[Any] = None,
    ) -> Dict[str, Any]:
        scenario_clean = " ".join(str(scenario or "").split())[:240]
        if not scenario_clean:
            raise ValueError("A szimulációs forgatókönyv leírása szükséges.")
        try:
            n_iter = int(iterations)
        except (TypeError, ValueError):
            raise ValueError("Az iterációk száma egész szám legyen.")
        if n_iter < self.MIN_ITERATIONS or n_iter > self.MAX_ITERATIONS:
            raise ValueError(f"Az iterációk száma {self.MIN_ITERATIONS} és {self.MAX_ITERATIONS} között legyen.")
        norm_vars = self.normalize_variables(variables)
        target_val: Optional[float] = None
        if target is not None and str(target).strip() != "":
            target_val = self._num(target, "target")
        if seed is None or str(seed).strip() == "":
            seed_int = random.SystemRandom().randrange(0, 2**31 - 1)
        else:
            try:
                seed_int = int(seed)
            except (TypeError, ValueError):
                raise ValueError("A seed értéke egész szám legyen.")
            seed_int = abs(seed_int) % (2**31 - 1)
        rng = random.Random(seed_int)
        samples: Dict[str, List[float]] = {v["name"]: [] for v in norm_vars}
        totals: List[float] = []
        for _ in range(n_iter):
            total = 0.0
            for v in norm_vars:
                val = rng.triangular(v["min"], v["max"], v["likely"])
                samples[v["name"]].append(val)
                total += val
            totals.append(total)

        def pct(sorted_vals: List[float], p: float) -> float:
            if not sorted_vals:
                return 0.0
            idx = (len(sorted_vals) - 1) * p
            lo_i = int(math.floor(idx))
            hi_i = int(math.ceil(idx))
            if lo_i == hi_i:
                return sorted_vals[lo_i]
            frac = idx - lo_i
            return sorted_vals[lo_i] * (1.0 - frac) + sorted_vals[hi_i] * frac

        totals_sorted = sorted(totals)
        total_mean = statistics.fmean(totals)
        total_median = pct(totals_sorted, 0.5)
        total_stdev = statistics.pstdev(totals) if len(totals) > 1 else 0.0
        total_min = totals_sorted[0]
        total_max = totals_sorted[-1]
        p05 = pct(totals_sorted, 0.05)
        p10 = pct(totals_sorted, 0.10)
        p25 = pct(totals_sorted, 0.25)
        p50 = total_median
        p75 = pct(totals_sorted, 0.75)
        p90 = pct(totals_sorted, 0.90)
        p95 = pct(totals_sorted, 0.95)
        prob_above = None
        if target_val is not None:
            prob_above = sum(1 for t in totals if t >= target_val) / len(totals)

        def r2(x: float) -> float:
            return round(float(x), 2)

        var_results: List[Dict[str, Any]] = []
        for v in norm_vars:
            vals = samples[v["name"]]
            mean = statistics.fmean(vals)
            var_results.append({
                "name": v["name"], "min": r2(v["min"]), "likely": r2(v["likely"]), "max": r2(v["max"]),
                "mean": r2(mean), "stdev": r2(statistics.pstdev(vals) if len(vals) > 1 else 0.0),
                "share_pct": r2((mean / total_mean * 100.0) if total_mean else 0.0),
            })

        # Histogram (10 bins)
        bins: List[Dict[str, Any]] = []
        if total_max > total_min:
            bin_count = 10
            width = (total_max - total_min) / bin_count
            counts = [0] * bin_count
            for t in totals:
                bi = min(bin_count - 1, int((t - total_min) / width)) if width > 0 else 0
                counts[bi] += 1
            for i, c in enumerate(counts):
                bins.append({
                    "from": r2(total_min + i * width),
                    "to": r2(total_min + (i + 1) * width),
                    "count": c,
                    "pct": r2(c / len(totals) * 100.0),
                })
        else:
            bins.append({"from": r2(total_min), "to": r2(total_max), "count": len(totals), "pct": 100.0})

        result = {
            "scenario": scenario_clean,
            "iterations": n_iter,
            "seed": seed_int,
            "target": r2(target_val) if target_val is not None else None,
            "variables": var_results,
            "variables_input": norm_vars,
            "totals": {
                "mean": r2(total_mean), "median": r2(total_median), "stdev": r2(total_stdev),
                "min": r2(total_min), "max": r2(total_max),
                "p05": r2(p05), "p10": r2(p10), "p25": r2(p25), "p50": r2(p50),
                "p75": r2(p75), "p90": r2(p90), "p95": r2(p95),
                "prob_above_target": round(prob_above, 4) if prob_above is not None else None,
            },
            "histogram": bins,
        }
        result["summary"] = self.render_summary(result)
        return result

    @staticmethod
    def render_summary(result: Dict[str, Any]) -> str:
        t = result["totals"]
        lines = [f"### SIMULATION ENGINE — {result['scenario']}", ""]
        lines.append(
            f"**Módszer:** háromszög-eloszlású Monte Carlo összegzés · **iterációk:** {result['iterations']:,} · "
            f"**seed:** `{result['seed']}` (reprodukálható)"
        )
        if result.get("target") is not None:
            lines.append(f"**Célérték:** {result['target']:,} · **P(összeg ≥ cél):** {t['prob_above_target'] * 100:.1f}%")
        lines.append("")
        lines.append("| Változó | Min | Valószínű | Max | Átlag | Szórás | Részesedés |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        for v in result["variables"]:
            lines.append(
                f"| {v['name']} | {v['min']:,} | {v['likely']:,} | {v['max']:,} | {v['mean']:,} | "
                f"{v['stdev']:,} | {v['share_pct']:.1f}% |"
            )
        lines.append("")
        lines.append("#### Összeredmény (a változók összege)")
        lines.append(f"- **Várható érték (átlag):** {t['mean']:,}")
        lines.append(f"- **Medián (P50):** {t['median']:,}")
        lines.append(f"- **Szórás:** {t['stdev']:,}")
        lines.append(f"- **90%-os bizonytalansági sáv (P5–P95):** {t['p05']:,} – {t['p95']:,}")
        lines.append(f"- **Teljes tartomány:** {t['min']:,} – {t['max']:,}")
        if result.get("target") is not None:
            p = t["prob_above_target"] * 100.0
            verdict = "magas" if p >= 75 else ("közepes" if p >= 40 else "alacsony")
            lines.append(f"- **Cél elérésének valószínűsége:** {p:.1f}% ({verdict} esély)")
        lines.append("")
        lines.append("#### Értelmezés")
        spread = f"{(t['p95'] - t['p05']):,}"
        lines.append(
            f"A szimuláció {result['iterations']:,} független futásában az összeg átlagosan {t['mean']:,} körül alakult, "
            f"a P5–P95 sáv szélessége {spread}. A modell a megadott háromszög-eloszlásokon alapul, "
            "nem tartalmaz korrelációt vagy külső piaci adatot; a seeddel az eredmény pontosan reprodukálható."
        )
        return "\n".join(lines)


# ======================================================================
# GHOST AGENT
# ======================================================================

class GhostAgentRunner:
    """Bounded background task runner. Only registered read-only tools are callable."""

    KINDS = ("auto", "oracle_research", "vault_search", "memory_recall", "project_scan", "simulation", "chat_summary")

    def __init__(
        self,
        hub: IntegrationHub,
        config: ChatConfig,
        storage: Any,
        oracle: OracleEngine,
        simulator: SimulationEngine,
        select_provider: Callable[[Optional[str], Optional[str]], Tuple[Any, ProviderConfig, str]],
        post_assistant_message: Callable[..., Dict[str, Any]],
    ) -> None:
        self.hub = hub
        self.config = config
        self.storage = storage
        self.oracle = oracle
        self.simulator = simulator
        self.select_provider = select_provider
        self.post_assistant_message = post_assistant_message
        self._lock = threading.RLock()
        self._cancels: Dict[int, threading.Event] = {}
        self._threads: Dict[int, threading.Thread] = {}

    def plan_kind(self, goal: str, explicit_kind: Optional[str] = None) -> str:
        kind = str(explicit_kind or "auto").strip().lower()
        if kind in self.KINDS and kind != "auto":
            return kind
        low = goal.lower()
        if any(w in low for w in ("szimul", "simul", "monte carlo", "forgatókönyv", "kockázat")):
            return "simulation"
        if any(w in low for w in ("vault", "tudásbázis", "tudástár", "tény", "knowledge")):
            return "vault_search"
        if any(w in low for w in ("memóri", "emlék", "shadow memory", "recall")):
            return "memory_recall"
        if any(w in low for w in ("kód", "projekt", "fájl", "bug", "code", "scan", "struktúra")):
            return "project_scan"
        if any(w in low for w in ("összefoglal", "summary", "foglald össze")) and "beszélget" in low:
            return "chat_summary"
        return "oracle_research"

    def launch(self, task_id: int) -> None:
        with self._lock:
            existing = self._threads.get(task_id)
            if existing is not None and existing.is_alive():
                return
            ev = threading.Event()
            self._cancels[task_id] = ev
            t = threading.Thread(target=self._run, args=(task_id, ev), name=f"ghost-agent-{task_id}", daemon=True)
            self._threads[task_id] = t
            t.start()

    def cancel(self, task_id: int) -> Optional[Dict[str, Any]]:
        task = self.storage.get_ghost_task(task_id)
        if task is None:
            raise FileNotFoundError(f"GHOST AGENT task #{task_id} not found.")
        if task["status"] in ("completed", "failed", "cancelled"):
            return task
        with self._lock:
            ev = self._cancels.get(task_id)
            if ev is not None:
                ev.set()
        updated = self.storage.update_ghost_task(
            task_id, status="cancelled", current_step="Megszakítva felhasználói kérésre.",
            completed_at=utc_now_iso(), error="Megszakítva felhasználói kérésre.",
        )
        self.hub.emit("ascension_chat.ghost.cancelled", {"task_id": task_id})
        return updated

    def _add_step(self, task_id: int, steps: List[Dict[str, Any]], name: str, detail: str = "", status: str = "completed") -> List[Dict[str, Any]]:
        steps.append({"step": name, "status": status, "detail": detail[:600], "at": utc_now_iso()})
        self.storage.update_ghost_task(task_id, steps=steps, current_step=name)
        return steps

    def _parse_sim_vars(self, goal: str) -> Optional[List[Dict[str, Any]]]:
        # Supports: "min=10, likely=20, max=40" or "min=10 likely=20 max=40"
        m = re.search(r"min\s*=\s*(-?[\d.,]+).*?likely\s*=\s*(-?[\d.,]+).*?max\s*=\s*(-?[\d.,]+)", goal, re.IGNORECASE)
        if m:
            def f(s: str) -> float:
                return float(s.replace(" ", "").replace(",", "."))
            try:
                return [{"name": "Becsült érték", "min": f(m.group(1)), "likely": f(m.group(2)), "max": f(m.group(3))}]
            except ValueError:
                return None
        return None

    def _run(self, task_id: int, cancel: threading.Event) -> None:
        task = self.storage.get_ghost_task(task_id)
        if task is None:
            return
        started = time.perf_counter()
        steps: List[Dict[str, Any]] = []
        conversation_id = task.get("conversation_id")
        goal = task["goal"]
        kind = task["kind"] if task.get("kind") not in (None, "", "auto") else self.plan_kind(goal)
        metadata = dict(task.get("metadata") or {})

        def cancelled() -> bool:
            if cancel.is_set():
                return True
            current = self.storage.get_ghost_task(task_id)
            return bool(current is None or current.get("status") == "cancelled")

        try:
            self.storage.update_ghost_task(task_id, status="running", kind=kind, started_at=utc_now_iso(), error=None)
            self.hub.emit("ascension_chat.ghost.started", {"task_id": task_id, "kind": kind, "conversation_id": conversation_id})
            self._add_step(task_id, steps, "Terv készítése", f"Feladat típusa: {kind}. Engedélyezett eszközök: ORACLE, Knowledge Vault, Shadow Memory, projekt-scan, szimulátor.")
            if cancelled():
                return
            result = ""

            if kind == "oracle_research":
                self._add_step(task_id, steps, "ORACLE konzultáció", "Knowledge Vault és Shadow Memory bizonyítékok lekérése, majd szintézis.")
                res = self.oracle.consult(
                    goal, self.select_provider,
                    provider_id=metadata.get("provider"), model=metadata.get("model"),
                )
                result = res["answer"]
                self._add_step(
                    task_id, steps, "Bizonyítékok összesítése",
                    f"{res.get('vault_hits', 0)} Vault találat, {res.get('memory_hits', 0)} Memory emlék, "
                    f"forrás: {res.get('provider')}/{res.get('model')}.",
                )
            elif kind == "vault_search":
                self._add_step(task_id, steps, "Knowledge Vault keresés", f"Kérdés: {goal[:180]}")
                hits = self.hub.retrieve_vault(goal, limit=8)
                if not hits:
                    result = (
                        f"### GHOST AGENT — Knowledge Vault keresés\n\n**Cél:** {goal}\n\n"
                        "A Knowledge Vaultban nem találtam kapcsolódó bejegyzést ehhez a célhoz. "
                        "Bővítsd a Vaultot releváns tudással, vagy fogalmazz pontosabb kulcsszavakat."
                    )
                else:
                    lines = [f"### GHOST AGENT — Knowledge Vault találatok", "", f"**Cél:** {goal}", ""]
                    for h in hits:
                        lines.append(
                            f"- **[{h['ref']} · {str(h.get('verification_status', 'unverified')).upper()} · "
                            f"{h.get('category')}] {h['title']}** — {h['content'][:280]}"
                        )
                    result = "\n".join(lines)
            elif kind == "memory_recall":
                self._add_step(task_id, steps, "Shadow Memory visszakeresés", f"Kérdés: {goal[:180]}")
                hits = self.hub.retrieve_memory(goal, limit=8)
                if not hits:
                    result = (
                        f"### GHOST AGENT — Shadow Memory\n\n**Cél:** {goal}\n\n"
                        "Nincs jóváhagyott, visszakereshető emlék ehhez a célhoz. A Shadow Memory csak explicit "
                        "jóváhagyott és privacy-szűrt bejegyzéseket ad vissza."
                    )
                else:
                    lines = ["### GHOST AGENT — Shadow Memory találatok", "", f"**Cél:** {goal}", ""]
                    for h in hits:
                        lines.append(
                            f"- **[{h['ref']} · {str(h.get('scope', 'user')).upper()} · {h.get('category')}] "
                            f"{h['title']}** — {h['content'][:280]}"
                        )
                    result = "\n".join(lines)
            elif kind == "project_scan":
                self._add_step(task_id, steps, "Projekt strukturális scan", "Code Intelligence read-only scan (kód nem fut, fájl nem módosul).")
                deps = self.hub.deps()
                ci = deps.get("code_intelligence")
                if ci is None:
                    result = "### GHOST AGENT — projekt scan\n\nA Code Intelligence modul jelenleg nem aktív."
                else:
                    scan = ci.scan_project()
                    by_lang = {k: v for k, v in (scan.get("by_language") or {}).items() if v}
                    lang_txt = ", ".join(f"{k}: {v}" for k, v in sorted(by_lang.items(), key=lambda kv: -kv[1])[:8]) or "nincs adat"
                    lines = [
                        "### GHOST AGENT — projekt scan (read-only)", "",
                        f"**Cél:** {goal}", "",
                        f"- **Fájlok:** {scan.get('file_count', 0)} · **Sorok:** {scan.get('total_lines', 0):,} · "
                        f"**Méret:** {scan.get('total_bytes', 0) / 1024.0:.1f} KB",
                        f"- **Nyelvek:** {lang_txt}",
                        f"- **Fő könyvtárak:** {', '.join((scan.get('top_directories') or [])[:12]) or '—'}",
                        f"- **Kódvégrehajtás:** {scan.get('code_execution', 'disabled')}", "",
                        "**Legnagyobb fájlok:**",
                    ]
                    for item in (scan.get("largest_files") or [])[:6]:
                        lines.append(f"- `{item.get('path')}` — {item.get('lines', 0)} sor")
                    de = deps.get("dark_evolution")
                    if de is not None:
                        try:
                            latest = de.latest_scan()
                            scan_obj = (latest or {}).get("scan")
                            if scan_obj:
                                sm = scan_obj.get("summary") or {}
                                lines += [
                                    "", "**Legutóbbi Dark Evolution scan:** "
                                    f"#{scan_obj.get('scan_id')} · {sm.get('findings_total', sm.get('findings', '?'))} finding · "
                                    f"{sm.get('files_scanned', '?')} fájl (read-only)",
                                ]
                        except Exception:
                            pass
                    result = "\n".join(lines)
            elif kind == "simulation":
                self._add_step(task_id, steps, "Szimulációs paraméterek előkészítése", "Változók beolvasása a feladatból.")
                variables = metadata.get("variables")
                if not variables:
                    variables = self._parse_sim_vars(goal)
                if not variables:
                    variables = [{"name": "Becsült erőforrás", "min": 10.0, "likely": 20.0, "max": 40.0}]
                    self._add_step(task_id, steps, "Alapértelmezett szcenárió", "Nem voltak megadva változók, ezért 10 / 20 / 40 háromszög-eloszlást használok.")
                iterations = int(metadata.get("iterations") or 2000)
                sim = self.simulator.run(goal, variables, iterations=iterations, target=metadata.get("target"), seed=metadata.get("seed"))
                self.storage.create_simulation(
                    scenario=sim["scenario"], iterations=sim["iterations"], input_data={"variables": sim["variables_input"], "target": sim.get("target")},
                    result_data=sim, summary=sim["summary"], conversation_id=conversation_id, created_by=task.get("created_by", "ghost_agent"),
                )
                self._add_step(task_id, steps, "Monte Carlo szimuláció", f"{sim['iterations']} iteráció, seed={sim['seed']}, átlag={sim['totals']['mean']}.")
                result = sim["summary"]
            elif kind == "chat_summary":
                self._add_step(task_id, steps, "Beszélgetés kivonatolása", "A beszélgetés üzeneteinek áttekintése.")
                if not conversation_id:
                    result = "### GHOST AGENT — beszélgetés összefoglaló\n\nNincs megadott beszélgetés, ezért nincs mit összefoglalni."
                else:
                    msgs = self.storage.list_messages(conversation_id)
                    user_msgs = [m for m in msgs if m["role"] == "user" and m.get("content")]
                    asst_msgs = [m for m in msgs if m["role"] == "assistant" and m.get("content")]
                    lines = [
                        "### GHOST AGENT — beszélgetés összefoglaló", "",
                        f"- **Üzenetek:** {len(msgs)} ({len(user_msgs)} felhasználói, {len(asst_msgs)} asszisztens)",
                        f"- **Létrehozva:** {msgs[0]['created_at'] if msgs else '—'}",
                    ]
                    if user_msgs:
                        lines += ["", "**Fő felhasználói kérdések / témák:**"]
                        for m in user_msgs[-8:]:
                            lines.append(f"- {str(m['content']).replace(chr(10), ' ')[:200]}")
                    if asst_msgs:
                        last = asst_msgs[-1]
                        lines += ["", f"**Legutóbbi asszisztens válasz eleje:** {str(last['content']).replace(chr(10), ' ')[:320]}"]
                    lines += ["", "_Ez egy determinisztikus, kivonatoló összefoglaló; külső LLM-mel részletesebb szintézis készíthető._"]
                    result = "\n".join(lines)
            else:
                raise ValueError(f"Ismeretlen GHOST AGENT feladattípus: {kind}")

            if cancelled():
                return
            self._add_step(task_id, steps, "Eredmény ellenőrzése és mentése", "Az eredmény chat-üzenetként rögzítése.")
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            message = None
            if conversation_id and not cancelled():
                footer = (
                    f"\n\n---\n_GHOST AGENT · task #{task_id} · típus: `{kind}` · "
                    f"futásidő: {latency_ms:.0f} ms · csak engedélyezett read-only eszközök_"
                )
                message = self.post_assistant_message(
                    conversation_id,
                    result + footer,
                    provider="ghost_agent",
                    model=kind,
                    latency_ms=latency_ms,
                    metadata={"source": "ghost_agent", "ghost_task_id": task_id, "ghost_kind": kind, "steps": steps},
                )
            if cancelled():
                return
            self.storage.update_ghost_task(
                task_id, status="completed", completed_at=utc_now_iso(), result=result,
                steps=steps, current_step="Kész", error=None,
                message_id=message["message_id"] if message else None,
            )
            self.hub.emit("ascension_chat.ghost.completed", {"task_id": task_id, "kind": kind, "conversation_id": conversation_id})
        except Exception as exc:
            if cancel.is_set():
                return
            self.hub.log("ERROR", f"GHOST AGENT task #{task_id} failed", error=exc)
            self._add_step(task_id, steps, "Hiba", str(exc)[:300], status="failed")
            self.storage.update_ghost_task(
                task_id, status="failed", completed_at=utc_now_iso(), steps=steps,
                error=f"{type(exc).__name__}: {exc}"[:600], current_step="Hiba",
            )
            try:
                if conversation_id:
                    self.post_assistant_message(
                        conversation_id,
                        f"### GHOST AGENT — a feladat nem sikerült\n\n**Cél:** {goal}\n\n**Hiba:** {exc}\n\n"
                        "A feladat naplózva; próbáld újra, vagy válassz másik eszközt.",
                        provider="ghost_agent", model=kind, latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                        metadata={"source": "ghost_agent", "ghost_task_id": task_id, "ghost_kind": kind, "error": True},
                    )
            except Exception:
                pass
            self.hub.emit("ascension_chat.ghost.failed", {"task_id": task_id, "kind": kind, "error": str(exc)[:300]})
        finally:
            with self._lock:
                self._cancels.pop(task_id, None)
                self._threads.pop(task_id, None)

    def wait(self, task_id: int, timeout: float = 10.0) -> None:
        """Testing helper: wait for a running task to finish."""
        with self._lock:
            t = self._threads.get(task_id)
        if t is not None:
            t.join(timeout=timeout)

    def shutdown(self, timeout: float = 2.0) -> None:
        """Signal all running background tasks to stop and join their threads briefly."""
        with self._lock:
            events = list(self._cancels.values())
            threads = list(self._threads.values())
        for ev in events:
            ev.set()
        for t in threads:
            try:
                t.join(timeout=timeout)
            except RuntimeError:
                continue
