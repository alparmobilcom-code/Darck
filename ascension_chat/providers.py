"""
DARCK ASCENSION CHAT — Provider-Independent AI Adapters (Phase 11)

Supports:
- DARCK Local Synth (offline deterministic Hungarian assistant, no network)
- OpenAI-compatible APIs (OpenAI, OpenRouter, Ollama, any compatible gateway)
- Anthropic Messages API
- Google Gemini Generative Language API

API keys are resolved at call time from the environment variable named in the
provider config and are never persisted, logged, or returned to the browser.
Every adapter streams incremental text deltas through a uniform generator API.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Iterator, List, Optional

from .models import ProviderConfig


class ProviderError(Exception):
    """Safe, user-facing provider error (never contains credentials)."""

    def __init__(self, message: str, code: str = "provider_error", status: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


@dataclass
class ProviderDelta:
    """A streamed text fragment with optional token usage."""

    text: str = ""
    usage: Optional[Dict[str, int]] = None


def api_key_for(provider: ProviderConfig) -> str:
    """Resolve an API key from the provider's configured environment variable.

    For OpenRouter, accepts either ``DNC_OPENROUTER_API_KEY`` (DARCK convention)
    or ``OPENROUTER_API_KEY`` (bare convention) — either one marks the provider
    as configured.
    """
    if not provider.api_key_env:
        return ""
    key = os.environ.get(provider.api_key_env, "").strip()
    if not key and provider.api_key_env == "OPENROUTER_API_KEY":
        key = os.environ.get("DNC_OPENROUTER_API_KEY", "").strip()
    if not key and provider.api_key_env == "DNC_OPENROUTER_API_KEY":
        key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    return key


def provider_configured(provider: ProviderConfig) -> bool:
    if not provider.enabled:
        return False
    if not provider.requires_api_key:
        return True
    return bool(api_key_for(provider))


def provider_public_status(provider: ProviderConfig) -> Dict[str, Any]:
    configured = provider_configured(provider)
    return {
        "id": provider.id,
        "label": provider.label,
        "kind": provider.kind,
        "enabled": provider.enabled,
        "configured": configured,
        "requires_api_key": provider.requires_api_key,
        "api_key_env": provider.api_key_env,
        "base_url": provider.base_url,
        "models": list(provider.models),
        "default_model": provider.default_model,
        "supports_vision": provider.supports_vision,
        "supports_streaming": provider.supports_streaming,
        "note": provider.note,
        "credential_status": (
            "not_required" if not provider.requires_api_key
            else ("env_var_set" if configured else "missing_env_var")
        ),
    }


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "\n".join(p for p in parts if p)
    return str(content or "")


def _last_user_text(messages: List[Dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") == "user":
            return _content_text(msg.get("content", "")).strip()
    return ""


def _history_texts(messages: List[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    for msg in messages:
        if msg.get("role") in ("user", "assistant"):
            out.append(_content_text(msg.get("content", "")))
    return out


def _sanitize_error_text(raw: str, limit: int = 320) -> str:
    """Collapse whitespace and strip anything that looks like a bearer token or key."""
    text = " ".join(str(raw or "").split())
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+", r"\1***", text)
    text = re.sub(r"(?i)(key=)[A-Za-z0-9._\-]+", r"\1***", text)
    text = re.sub(r"(?i)(sk-|AIza)[A-Za-z0-9_\-]{8,}", "***", text)
    return text[:limit]


def _http_error_message(status: int, raw_body: str) -> ProviderError:
    detail = ""
    try:
        parsed = json.loads(raw_body)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("code") or "")
            elif err:
                detail = str(err)
            detail = detail or str(parsed.get("message") or parsed.get("detail") or "")
    except (ValueError, TypeError):
        detail = raw_body
    detail = _sanitize_error_text(detail)
    if status in (401, 403):
        msg = "A provider elutasította a hitelesítést (hibás vagy hiányzó API-kulcs, illetve jogosultság)."
        code = "auth_error"
    elif status == 404:
        msg = "A provider végpont vagy a kért modell nem található."
        code = "not_found"
    elif status == 429:
        msg = "A provider átmeneti kvótát / sebességkorlátot jelzett (429). Próbáld újra később."
        code = "rate_limited"
    elif 500 <= status <= 599:
        msg = "A provider belső hibát jelzett. Próbáld újra később vagy válassz másik modellt."
        code = "provider_unavailable"
    else:
        msg = f"A provider hibával válaszolt (HTTP {status})."
        code = "http_error"
    if detail:
        msg = f"{msg} Részlet: {detail}"
    return ProviderError(msg, code=code, status=status)


class BaseProvider:
    id = "base"

    def __init__(self, config: ProviderConfig, timeout_s: float = 90.0) -> None:
        self.config = config
        self.timeout_s = float(timeout_s)

    def stream(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        system_prompt: str = "",
        options: Optional[Dict[str, Any]] = None,
        cancel_event: Optional[Any] = None,
    ) -> Iterator[ProviderDelta]:
        raise NotImplementedError

    def _cancelled(self, cancel_event: Optional[Any]) -> bool:
        return bool(cancel_event is not None and cancel_event.is_set())

    def _headers(self) -> Dict[str, str]:
        return {}


# ======================================================================
# Local deterministic offline provider
# ======================================================================

_HU_STOPWORDS = {
    "a", "az", "és", "meg", "hogy", "nem", "is", "egy", "van", "vannak", "mint", "de", "ha",
    "akkor", "ezt", "azt", "ez", "az", "mit", "mi", "hogyan", "miért", "mikor", "hol", "ki",
    "nekem", "neked", "kérem", "kérlek", "tudsz", "segíts", "valami", "ezt", "arra", "ebben",
    "abban", "csak", "már", "még", "lesz", "lenne", "kell", "lehet", "nagyon", "jó", "rossz",
    "the", "a", "an", "and", "or", "to", "of", "in", "for", "with", "on", "is", "are",
}


def _sentences(text: str, limit: int = 4) -> List[str]:
    clean = " ".join(str(text or "").split())
    if not clean:
        return []
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", clean) if p.strip()]
    return parts[:limit]


def _clip(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    if len(text) <= n:
        return text
    return text[: max(0, n - 1)].rstrip() + "…"


def _topic(text: str, max_words: int = 7) -> str:
    words = re.findall(r"[0-9A-Za-zÁÉÍÓÖŐÚÜŰáéíóöőúüű_\-]+", text.lower())
    picked: List[str] = []
    for w in words:
        if w in _HU_STOPWORDS or len(w) < 2:
            continue
        if w not in picked:
            picked.append(w)
        if len(picked) >= max_words:
            break
    return " ".join(picked) if picked else _clip(text, 60)


class LocalSynthProvider(BaseProvider):
    """Offline, deterministic Hungarian assistant. Not a neural LLM and says so honestly."""

    id = "local"

    def _transcript(self, messages: List[Dict[str, Any]]) -> str:
        lines: List[str] = []
        for msg in messages:
            role = msg.get("role")
            if role in ("user", "assistant"):
                txt = _content_text(msg.get("content", "")).strip()
                if txt:
                    label = "Felhasználó" if role == "user" else "Asszisztens"
                    lines.append(f"{label}: {txt}")
        return "\n".join(lines)

    def _evidence_block(self, hits: List[Dict[str, Any]], prefix: str, kind: str) -> List[str]:
        lines: List[str] = []
        for h in hits[:5]:
            if kind == "vault":
                hid = f"KV-{h.get('knowledge_id', h.get('item_id', '?'))}"
                status = str(h.get("verification_status", "unverified"))
                conf = h.get("confidence")
                label = f"{status.upper()}" + (f" · confidence {float(conf):.2f}" if isinstance(conf, (int, float)) else "")
                lines.append(f"- **[{hid} · {label}] {h.get('title', 'Névtelen tudás')}** — {_clip(h.get('content', ''), 240)}")
            else:
                hid = f"SM-{h.get('memory_id', '?')}"
                lines.append(
                    f"- **[{hid} · {str(h.get('scope', 'user')).upper()} · {h.get('category', 'note')}] "
                    f"{h.get('title', 'Névtelen emlék')}** — {_clip(h.get('content', ''), 240)}"
                )
        return lines

    def _attachment_block(self, attachments: List[Dict[str, Any]]) -> List[str]:
        lines: List[str] = []
        for att in attachments[:6]:
            name = att.get("filename", "melléklet")
            kind = att.get("kind", "file")
            size_kb = float(att.get("size_bytes") or 0) / 1024.0
            if kind == "image":
                summary = att.get("summary") or "Képfájl (helyi metaadat-elemzés)."
                lines.append(f"- **{name}** (kép, {size_kb:.1f} KB): {summary}")
            else:
                text = str(att.get("extracted_text") or "").strip()
                snips = _sentences(text, limit=2)
                if snips:
                    lines.append(f"- **{name}** ({kind}, {size_kb:.1f} KB): {_clip(' '.join(snips), 260)}")
                else:
                    lines.append(f"- **{name}** ({kind}, {size_kb:.1f} KB): {att.get('summary') or 'Nincs kinyerhető szöveges tartalom.'}")
        return lines

    def _compose(self, messages: List[Dict[str, Any]], system_prompt: str, options: Dict[str, Any]) -> str:
        ctx = options.get("context") or {}
        mode = str(ctx.get("mode") or "chat")
        last_raw = _last_user_text(messages)
        query = str(ctx.get("command_query") or last_raw).strip()
        low = query.lower()
        hits_v: List[Dict[str, Any]] = list(ctx.get("vault_hits") or [])
        hits_m: List[Dict[str, Any]] = list(ctx.get("memory_hits") or [])
        attachments: List[Dict[str, Any]] = list(ctx.get("attachments") or [])
        topic = _topic(query)
        history = _history_texts(messages)
        has_prev = len(history) >= 3

        if not query and attachments:
            query = "A mellékelt fájlok elemzése."
            topic = "melléklet elemzés"
        if not query:
            return (
                "### Üdv a DARCK ASCENSION CHAT-ben\n\n"
                "Írj be egy kérdést, tölts fel fájlt vagy képet, vagy használj egy parancsot "
                "(`/oracle`, `/ghost`, `/sim`). Az offline **DARCK Local Synth** válaszol, amíg külső "
                "modell nincs beállítva.\n\n"
                "_Offline determinisztikus válasz — ez nem neurális LLM._"
            )

        # Small talk / meta questions ------------------------------------------------
        greet_words = ("szia", "helló", "hello", "hi", "jó napot", "üdv", "üdvözlöm", "sziasztok")
        if any(low == g or low.startswith(g + " ") or low.startswith(g + ",") or low.startswith(g + "!") for g in greet_words):
            return (
                "### Szia! Itt a DARCK ASCENSION CHAT\n\n"
                "Élő, helyi beszélgetési felület vagyok a DARCK NEURAL CORE rendszerben. Jelenleg az "
                "offline **DARCK Local Synth** motor válaszol, mert külső AI-providerhez nincs beállított API-kulcs.\n\n"
                "**Amit most is tudok:**\n"
                "- beszélgetések mentése, keresése, átnevezése és törlése,\n"
                "- fájl- és képfeltöltés elemzése (szövegkinyerés, képi metaadatok),\n"
                "- Knowledge Vault és Shadow Memory kontextus használata,\n"
                "- `/oracle` konzultáció, `/ghost` háttérfeladat és `/sim` szcenáriószimuláció,\n"
                "- Markdown és kódblokkok streamelt megjelenítése.\n\n"
                "Kérdezz bátran, vagy nyisd meg az **Intelligence Panel** eszközeit.\n\n"
                "_Offline determinisztikus válasz — ez nem neurális LLM. Külső modellhez állíts be API-kulcsot a backend környezetében._"
            )
        if any(w in low for w in ("köszönöm", "köszi", "thanks", "thank you")):
            return (
                "### Szívesen!\n\n"
                "Ha tovább szeretnéd vinni a gondolatmenetet, csak írd be a következő kérdést, vagy használd "
                "a bal oldali előzményeket. Az **Újragenerálás** gombbal ugyanarra a kérdésre kérhetsz másik választ.\n\n"
                "_Offline determinisztikus válasz — DARCK Local Synth._"
            )
        if any(w in low for w in ("mit tudsz", "funkcióid", "képességeid", "hogyan használ", "mire vagy képes", "súgó", "help")):
            return (
                "### DARCK ASCENSION CHAT — képességek\n\n"
                "**Beszélgetés:** új chat, előzmények visszatöltése, átnevezés, törlés, keresés, üzenet újragenerálása, "
                "streamelt válasz megszakítása.\n\n"
                "**Bemenetek:** szöveg, fájl (txt, md, csv, json, kód, pdf, docx) és kép (png, jpg, gif, webp, bmp). "
                "A feltöltött szövegek kinyert tartalma a modell kontextusába kerül; a képeket Vision Intelligence "
                "elemzi metaadatokkal, vision-képes külső modell esetén tartalommal is.\n\n"
                "**Integrációk:**\n"
                "- **ORACLE ENGINE** — `/oracle <kérdés>` vagy az Intelligence Panel Oracle kártyája\n"
                "- **GHOST AGENT** — `/ghost <cél>` vagy a Ghost kártya; háttérben dolgozik, az eredményt a chatbe írja\n"
                "- **SIMULATION ENGINE** — `/sim <forgatókönyv> | min=10, likely=20, max=40` vagy a szimulátor kártya\n"
                "- **KNOWLEDGE VAULT** — releváns tudás keresése és válasz mentése a Vaultba\n"
                "- **SHADOW MEMORY** — jóváhagyott emlékek visszakeresése és mentése\n"
                "- **Hangvezérlés** — mikrofon (Web Speech Recognition) és felolvasás (Speech Synthesis)\n\n"
                "**Parancsok:** `/oracle`, `/ghost`, `/sim`.\n\n"
                "```text\n"
                "Példa: /oracle Milyen szabályok védik a Dark Evolution módosításait?\n"
                "Példa: /ghost Készíts összefoglalót a projekt állapotáról\n"
                "Példa: /sim Projekt átfutás | min=8, likely=14, max=24\n"
                "```\n\n"
                "_Offline determinisztikus válasz — DARCK Local Synth. Külső modell (OpenAI, OpenRouter, Ollama, Anthropic, Gemini) API-kulccsal kapcsolható._"
            )

        is_oracle = mode == "oracle" or bool(ctx.get("is_oracle"))
        code_request = any(w in low for w in ("kód", "python", "javascript", "függvény", "function", "script", "html", "css", "sql", "kódblokk", "markdown"))
        summary_request = any(w in low for w in ("foglald össze", "összefoglal", "összegzés", "summary"))
        plan_request = any(w in low for w in ("terv", "javasolj", "hogyan", "lépés", "stratégia", "ajánl"))

        out: List[str] = []

        if is_oracle:
            out.append("### ORACLE ENGINE — konzultáció")
            out.append("")
            out.append(f"**Kérdés:** {_clip(query, 400)}")
            out.append("")
            out.append("#### Releváns tudás (Knowledge Vault)")
            if hits_v:
                out.extend(self._evidence_block(hits_v, "KV", "vault"))
            else:
                out.append("- Nincs találat a Knowledge Vaultban erre a kérdésre.")
            out.append("")
            out.append("#### Jóváhagyott emlékek (Shadow Memory)")
            if hits_m:
                out.extend(self._evidence_block(hits_m, "SM", "memory"))
            else:
                out.append("- Nincs jóváhagyott, visszakereshető emlék ehhez a kérdéshez.")
            out.append("")
            out.append("#### Szintézis")
            if hits_v or hits_m:
                top_v = hits_v[0] if hits_v else None
                top_m = hits_m[0] if hits_m else None
                if top_v:
                    out.append(f"- A Vault legfontosabb találata: **{top_v.get('title', 'Névtelen')}** "
                               f"({str(top_v.get('verification_status', 'unverified')).upper()}) — {_clip(top_v.get('content', ''), 300)}")
                if top_m:
                    out.append(f"- A Shadow Memory legfontosabb emléke: **{top_m.get('title', 'Névtelen')}** — {_clip(top_m.get('content', ''), 300)}")
                out.append("- A fenti források együtt adják a válasz bizonyítékbázisát; az ellentmondásokat és a "
                           "bizonytalanságokat érdemes külön ellenőrizni.")
            else:
                out.append("A tudásbázisban és a jóváhagyott emlékek között nem találtam közvetlenül kapcsolódó bejegyzést. "
                           "Az alábbi általános keret segít a kérdés strukturálásában:")
            out.append("")
            out.append("#### Javasolt következő lépések")
            out.append(f"1. Pontosítsd a kérdés fókuszát és a kívánt döntési kritériumokat ({topic}).")
            out.append("2. Ellenőrizd az érintett források frissességét és hitelesítési státuszát (VERIFIED vs. unverified).")
            out.append("3. Ha van külső, vision- vagy webes kontextus, kapcsold be a megfelelő modellt vagy eszközt.")
            out.append("4. A megbízható következtetést mentheted a Knowledge Vaultba vagy Shadow Memoryba.")
            out.append("")
            out.append("#### Bizonytalanságok")
            out.append("- Az offline Oracle szintézis a visszakeresett szövegrészekből dolgozik, nem végez önálló "
                       "valóságtartalom-ellenőrzést. Külső LLM-mel a szintézis részletesebb lehet.")
            out.append("")
            out.append("_Offline determinisztikus ORACLE válasz — DARCK Local Synth._")
            return "\n".join(out)

        # Regular chat --------------------------------------------------------------
        if has_prev and low in ("folytasd", "és még", "tovább", "folytasd kérlek"):
            out.append("### Folytatás")
            out.append("")
            prev_assistant = next((t for r, t in zip(reversed(history[::2]), [])), "")
            out.append(
                "Az előző válaszhoz kapcsolódva: a beszélgetés témája továbbra is **"
                + topic_from_history(history)
                + "**. Az offline Local Synth nem tud valódi generatív folytatást előállítani, ezért "
                "érdemes konkrét következő kérdést feltenni (pl. egy részletre rákérdezni), vagy külső "
                "LLM-providerhez API-kulcsot beállítani."
            )
            out.append("")
            if attachments:
                out.append("#### Mellékletek")
                out.extend(self._attachment_block(attachments))
                out.append("")
            out.append("_Offline determinisztikus válasz — DARCK Local Synth._")
            return "\n".join(out)

        out.append("### Válasz")
        out.append("")
        out.append(f"**Kérés:** {_clip(query, 360)}")
        out.append("")

        # Context: vault, memory, attachments
        if hits_v or hits_m:
            out.append("#### Figyelembe vett kontextus")
            if hits_v:
                out.append("**Knowledge Vault találatok:**")
                out.extend(self._evidence_block(hits_v, "KV", "vault"))
            if hits_m:
                out.append("**Shadow Memory emlékek:**")
                out.extend(self._evidence_block(hits_m, "SM", "memory"))
            out.append("")
        if attachments:
            out.append("#### Mellékletek elemzése")
            out.extend(self._attachment_block(attachments))
            text_atts = [a for a in attachments if str(a.get("extracted_text") or "").strip()]
            if text_atts:
                out.append("")
                out.append("**Kulcsmondatok a feltöltött szövegekből:**")
                for att in text_atts[:3]:
                    snips = _sentences(str(att.get("extracted_text") or ""), limit=3)
                    for s in snips:
                        out.append(f"- {_clip(s, 300)}")
            img_atts = [a for a in attachments if a.get("kind") == "image"]
            if img_atts:
                out.append("")
                out.append("A képek tartalmi felismeréséhez vision-képes külső modell szükséges; a helyi "
                           "Vision Intelligence a fájl metaadatait (formátum, méret, felbontás, átlátszóság) "
                           "elemezte. A részletes leírás a melléklet **Vision elemzés** gombjával kérhető.")
            out.append("")

        if summary_request and attachments:
            out.append("#### Összefoglaló")
            first_lines = []
            for att in attachments[:4]:
                text = str(att.get("extracted_text") or "")
                snips = _sentences(text, limit=2)
                first_lines.append(
                    f"- **{att.get('filename', 'melléklet')}**: "
                    + (_clip(" ".join(snips), 280) if snips else (att.get("summary") or "nincs szöveges tartalom"))
                )
            out.extend(first_lines or ["- A mellékletek nem tartalmaznak kinyerhető szöveget."])
            out.append("")

        if code_request:
            out.append("#### Kód példa")
            out.append("")
            out.append("Az offline Local Synth nem tudja a kérésedhez szabott teljes implementációt legenerálni, "
                       "de egy biztonságos, futtatható mintát mutatok a kért témában:")
            out.append("")
            snippet_topic = _clip(query.replace("```", ""), 70)
            out.append("```python")
            out.append("# DARCK Local Synth minta — külső LLM nélkül, determinisztikusan")
            out.append("def valasz_szintézis(kerdes: str, forrasok: list[str]) -> str:")
            out.append("    \"\"\"Rövid, forrásokra támaszkodó összegzés (nem LLM).\"\"\"")
            out.append("    alap = kerdes.strip() or \"nincs kérdés\"")
            out.append("    if not forrasok:")
            out.append("        return f\"Kérdés: {alap} — nincs elérhető forrás.\"")
            out.append("    pontok = \"\\n\".join(f\"- {src[:160]}\" for src in forrasok[:3])")
            out.append("    return f\"Kérdés: {alap}\\nForrások:\\n{pontok}\"")
            out.append("")
            out.append(f"print(valasz_szintézis({snippet_topic!r}, [\"Knowledge Vault\", \"Shadow Memory\"]))")
            out.append("```")
            out.append("")
            out.append("```text")
            out.append("Kimenet: a kérdés és az első három forrás rövid kivonata.")
            out.append("```")
            out.append("")

        # General structured guidance
        out.append("#### Összegzés és javaslat")
        if hits_v or hits_m:
            out.append(f"A **{topic}** témában a rendelkezésre álló kontextus alapján a fenti források a mérvadók. "
                       "A válasz ezekre a rögzített ismeretekre épül; a Vaultban nem Verified jelöléssel szereplő "
                       "állításokat érdemes ellenőrizni.")
        else:
            out.append(f"A **{topic}** témában a kérés rögzítve. Belső tudásbázis-találat nem volt, ezért az alábbi "
                       "általános, determinisztikus keretet adom:")
        out.append("")
        if plan_request or not (code_request or summary_request):
            out.append("1. **Cél tisztázása** — írd le a kívánt eredményt, a határidőt és a siker kritériumát.")
            out.append("2. **Kontextus gyűjtése** — tölts fel forrást, vagy keress a Knowledge Vaultban / Shadow Memoryban.")
            out.append("3. **Végrehajtás** — bontsd kisebb lépésekre; kódnál készíts tesztet a módosítás előtt.")
            out.append("4. **Ellenőrzés** — dokumentáld az eredményt, és szükség esetén mentsd a Vaultba.")
        else:
            out.append("- A feltöltött mellékletek és a visszakeresett kontextus alapján érdemes a legfontosabb "
                       "állításokat ellenőrizni és a végkövetkeztetést rögzíteni.")
        out.append("")
        out.append("#### Miért ezt látod?")
        out.append("Ez az **offline DARCK Local Synth** determinisztikus válasza. Neurális LLM-mel részletesebb, "
                   "szabadabb választ kapsz: állíts be API-kulcsot a backend környezetében "
                   "(`OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY` vagy `GEMINI_API_KEY`), "
                   "és válaszd ki a megfelelő modellt a felső sávban. Helyi LLM-hez az Ollama szolgáltatás "
                   "használható kulcs nélkül.")
        out.append("")
        out.append("_Offline determinisztikus válasz — DARCK Local Synth._")
        return "\n".join(out)

    def stream(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        system_prompt: str = "",
        options: Optional[Dict[str, Any]] = None,
        cancel_event: Optional[Any] = None,
    ) -> Iterator[ProviderDelta]:
        options = options or {}
        text = self._compose(messages, system_prompt, options)
        # Simple token estimate for display purposes (explicitly marked estimated).
        approx_tokens = max(1, int(len(text) / 3.4))
        chunk_size = int(options.get("chunk_chars") or 18)
        delay_ms = int(options.get("chunk_delay_ms") if options.get("chunk_delay_ms") is not None else 12)
        pos = 0
        sent_any = False
        n = len(text)
        while pos < n:
            if self._cancelled(cancel_event):
                break
            end = min(n, pos + chunk_size)
            # Prefer to break at a whitespace boundary near the chunk end.
            if end < n:
                ws = text.rfind(" ", pos + max(1, chunk_size // 2), min(n, end + 8))
                if ws > pos:
                    end = ws + 1
            piece = text[pos:end]
            pos = end
            sent_any = True
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
            yield ProviderDelta(text=piece)
        usage = {"prompt_tokens_est": max(1, int(len(_last_user_text(messages)) / 3.4)), "completion_tokens_est": approx_tokens}
        yield ProviderDelta(text="", usage=usage)


def topic_from_history(history: List[str]) -> str:
    for txt in reversed(history):
        if len(txt.split()) > 2:
            return _topic(txt)
    return "a korábbi beszélgetés"


# ======================================================================
# OpenAI-compatible provider
# ======================================================================

def _openai_content(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[Dict[str, Any]] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                parts.append({"type": "text", "text": str(item.get("text", ""))})
            elif item.get("type") == "image":
                mime = item.get("mime") or "image/png"
                data_b64 = item.get("data") or ""
                parts.append({
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{data_b64}"},
                })
        return parts or ""
    return str(content or "")


class OpenAICompatibleProvider(BaseProvider):
    id = "openai_compatible"

    def stream(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        system_prompt: str = "",
        options: Optional[Dict[str, Any]] = None,
        cancel_event: Optional[Any] = None,
    ) -> Iterator[ProviderDelta]:
        options = options or {}
        base_url = str(self.config.base_url or "").rstrip("/")
        url = f"{base_url}/chat/completions"
        key = api_key_for(self.config)
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
            "User-Agent": "DARCK-Ascension-Chat/1.0",
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"
        for hk, hv in (self.config.extra_headers or {}).items():
            headers[str(hk)] = str(hv)
        payload: Dict[str, Any] = {
            "model": model,
            "stream": True,
            "temperature": float(options.get("temperature", 0.7)),
            "max_tokens": int(options.get("max_tokens", 1800)),
            "messages": [],
        }
        sys_parts: List[Dict[str, Any]] = []
        if system_prompt:
            sys_parts.append({"type": "text", "text": system_prompt})
        for img in options.get("system_images") or []:
            sys_parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{img.get('mime', 'image/png')};base64,{img.get('data', '')}"},
            })
        if sys_parts:
            # System messages with vision parts are accepted by modern OpenAI-compatible models.
            payload["messages"].append({"role": "system", "content": sys_parts if len(sys_parts) > 1 else system_prompt})
        for msg in messages:
            payload["messages"].append({"role": msg.get("role", "user"), "content": _openai_content(msg.get("content", ""))})

        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout_s)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(6000).decode("utf-8", errors="replace")
            except Exception:
                body = ""
            raise _http_error_message(int(exc.code), body) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ProviderError(
                f"A(z) {self.config.label} provider nem érhető el ({_sanitize_error_text(str(reason), 160)}). "
                "Ellenőrizd a hálózatot, a base_url-t és azt, hogy a szolgáltatás fut-e.",
                code="network_error",
            ) from None

        with resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/event-stream" not in ctype:
                raw = resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
                try:
                    data = json.loads(raw)
                except ValueError:
                    raise ProviderError("A provider érvénytelen (nem JSON) választ adott.", code="invalid_response") from None
                if isinstance(data, dict) and data.get("error"):
                    err = data["error"]
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise ProviderError(f"A provider hibát jelzett: {_sanitize_error_text(str(msg))}", code="provider_error")
                choices = data.get("choices") or []
                if choices:
                    content = (choices[0].get("message") or {}).get("content") or ""
                    if isinstance(content, list):
                        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
                    usage_raw = data.get("usage") or {}
                    usage = {
                        "prompt_tokens": int(usage_raw.get("prompt_tokens") or 0),
                        "completion_tokens": int(usage_raw.get("completion_tokens") or 0),
                        "total_tokens": int(usage_raw.get("total_tokens") or 0),
                    } if usage_raw else None
                    yield ProviderDelta(text=str(content), usage=usage)
                return

            usage_obj: Optional[Dict[str, int]] = None
            while True:
                if self._cancelled(cancel_event):
                    return
                line_bytes = resp.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    obj = json.loads(data_str)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("error"):
                    err = obj["error"]
                    msg = err.get("message") if isinstance(err, dict) else str(err)
                    raise ProviderError(f"A provider stream hibát jelzett: {_sanitize_error_text(str(msg))}", code="provider_error")
                u = obj.get("usage") if isinstance(obj, dict) else None
                if isinstance(u, dict) and u:
                    usage_obj = {
                        "prompt_tokens": int(u.get("prompt_tokens") or 0),
                        "completion_tokens": int(u.get("completion_tokens") or 0),
                        "total_tokens": int(u.get("total_tokens") or 0),
                    }
                for choice in (obj.get("choices") or []):
                    delta = choice.get("delta") or {}
                    content = delta.get("content")
                    if content is None:
                        content = (choice.get("message") or {}).get("content")
                    if isinstance(content, list):
                        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
                    if content:
                        yield ProviderDelta(text=str(content))
            if usage_obj:
                yield ProviderDelta(text="", usage=usage_obj)


# ======================================================================
# Anthropic provider
# ======================================================================

def _anthropic_content(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        blocks: List[Dict[str, Any]] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                blocks.append({"type": "text", "text": str(item.get("text", ""))})
            elif item.get("type") == "image":
                blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": item.get("mime") or "image/png",
                        "data": item.get("data") or "",
                    },
                })
        return blocks or ""
    return str(content or "")


class AnthropicProvider(BaseProvider):
    id = "anthropic"

    def stream(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        system_prompt: str = "",
        options: Optional[Dict[str, Any]] = None,
        cancel_event: Optional[Any] = None,
    ) -> Iterator[ProviderDelta]:
        options = options or {}
        url = f"{str(self.config.base_url).rstrip('/')}/messages"
        key = api_key_for(self.config)
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "User-Agent": "DARCK-Ascension-Chat/1.0",
        }
        for hk, hv in (self.config.extra_headers or {}).items():
            headers[str(hk)] = str(hv)

        # Anthropic expects alternating user/assistant turns and no system role in messages.
        a_msgs: List[Dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role")
            if role == "system":
                continue
            a_role = "assistant" if role == "assistant" else "user"
            content = _anthropic_content(msg.get("content", ""))
            if a_msgs and a_msgs[-1]["role"] == a_role:
                prev = a_msgs[-1]["content"]
                if isinstance(prev, str) and isinstance(content, str):
                    a_msgs[-1]["content"] = prev + "\n\n" + content
                elif isinstance(prev, list) and isinstance(content, list):
                    prev.extend(content)
                else:
                    a_msgs[-1]["content"] = _anthropic_content(
                        ([{"type": "text", "text": prev}] if isinstance(prev, str) else prev)
                        + ([{"type": "text", "text": content}] if isinstance(content, str) else content)
                    )
            else:
                a_msgs.append({"role": a_role, "content": content})
        if not a_msgs:
            a_msgs = [{"role": "user", "content": " "}]

        payload: Dict[str, Any] = {
            "model": model,
            "max_tokens": int(options.get("max_tokens", 1800)),
            "temperature": float(options.get("temperature", 0.7)),
            "stream": True,
            "messages": a_msgs,
        }
        if system_prompt:
            payload["system"] = system_prompt
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout_s)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(6000).decode("utf-8", errors="replace")
            except Exception:
                body = ""
            raise _http_error_message(int(exc.code), body) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ProviderError(
                f"A(z) {self.config.label} provider nem érhető el ({_sanitize_error_text(str(reason), 160)}).",
                code="network_error",
            ) from None

        with resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "text/event-stream" not in ctype:
                raw = resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
                try:
                    data = json.loads(raw)
                except ValueError:
                    raise ProviderError("Az Anthropic érvénytelen (nem JSON) választ adott.", code="invalid_response") from None
                if data.get("type") == "error":
                    err = data.get("error") or {}
                    raise ProviderError(f"Anthropic hiba: {_sanitize_error_text(str(err.get('message', err)))}", code="provider_error")
                text = "".join(str(b.get("text", "")) for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")
                usage_raw = data.get("usage") or {}
                usage = {
                    "prompt_tokens": int(usage_raw.get("input_tokens") or 0),
                    "completion_tokens": int(usage_raw.get("output_tokens") or 0),
                    "total_tokens": int(usage_raw.get("input_tokens") or 0) + int(usage_raw.get("output_tokens") or 0),
                } if usage_raw else None
                yield ProviderDelta(text=text, usage=usage)
                return

            prompt_tokens = 0
            completion_tokens = 0
            while True:
                if self._cancelled(cancel_event):
                    return
                line_b = resp.readline()
                if not line_b:
                    break
                line = line_b.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str:
                    continue
                try:
                    obj = json.loads(data_str)
                except ValueError:
                    continue
                etype = obj.get("type")
                if etype == "message_start":
                    u = (obj.get("message") or {}).get("usage") or {}
                    prompt_tokens = int(u.get("input_tokens") or 0)
                elif etype == "content_block_delta":
                    delta = obj.get("delta") or {}
                    if delta.get("type") == "text_delta" and delta.get("text"):
                        yield ProviderDelta(text=str(delta["text"]))
                elif etype == "message_delta":
                    u = obj.get("usage") or {}
                    if u.get("output_tokens") is not None:
                        completion_tokens = int(u.get("output_tokens") or 0)
                elif etype == "error":
                    err = obj.get("error") or {}
                    raise ProviderError(f"Anthropic stream hiba: {_sanitize_error_text(str(err.get('message', err)))}", code="provider_error")
                elif etype == "message_stop":
                    break
            if prompt_tokens or completion_tokens:
                yield ProviderDelta(text="", usage={
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                })


# ======================================================================
# Google Gemini provider
# ======================================================================

def _gemini_parts(content: Any) -> List[Dict[str, Any]]:
    if isinstance(content, str):
        return [{"text": content}]
    if isinstance(content, list):
        parts: List[Dict[str, Any]] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                parts.append({"text": str(item.get("text", ""))})
            elif item.get("type") == "image":
                parts.append({
                    "inline_data": {
                        "mime_type": item.get("mime") or "image/png",
                        "data": item.get("data") or "",
                    }
                })
        return parts or [{"text": ""}]
    return [{"text": str(content or "")}]


class GeminiProvider(BaseProvider):
    id = "gemini"

    def stream(
        self,
        messages: List[Dict[str, Any]],
        model: str,
        system_prompt: str = "",
        options: Optional[Dict[str, Any]] = None,
        cancel_event: Optional[Any] = None,
    ) -> Iterator[ProviderDelta]:
        options = options or {}
        key = api_key_for(self.config)
        base = str(self.config.base_url).rstrip("/")
        url = f"{base}/models/{model}:streamGenerateContent?alt=sse"
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
            "x-goog-api-key": key,
            "User-Agent": "DARCK-Ascension-Chat/1.0",
        }
        for hk, hv in (self.config.extra_headers or {}).items():
            headers[str(hk)] = str(hv)
        contents: List[Dict[str, Any]] = []
        for msg in messages:
            role = msg.get("role")
            if role == "system":
                continue
            g_role = "model" if role == "assistant" else "user"
            parts = _gemini_parts(msg.get("content", ""))
            if contents and contents[-1]["role"] == g_role:
                contents[-1]["parts"].extend(parts)
            else:
                contents.append({"role": g_role, "parts": parts})
        if not contents:
            contents = [{"role": "user", "parts": [{"text": " "}]}]
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": float(options.get("temperature", 0.7)),
                "maxOutputTokens": int(options.get("max_tokens", 1800)),
            },
        }
        if system_prompt:
            payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            resp = urllib.request.urlopen(req, timeout=self.timeout_s)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(6000).decode("utf-8", errors="replace")
            except Exception:
                body = ""
            raise _http_error_message(int(exc.code), body) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ProviderError(
                f"A(z) {self.config.label} provider nem érhető el ({_sanitize_error_text(str(reason), 160)}).",
                code="network_error",
            ) from None

        def _emit_from_obj(obj: Dict[str, Any]) -> Optional[ProviderDelta]:
            if not isinstance(obj, dict):
                return None
            if obj.get("error"):
                err = obj["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                raise ProviderError(f"Gemini hiba: {_sanitize_error_text(str(msg))}", code="provider_error")
            feedback = obj.get("promptFeedback") or {}
            if feedback.get("blockReason"):
                raise ProviderError(
                    f"A Gemini biztonsági szűrője blokkolta a kérést ({feedback.get('blockReason')}).",
                    code="content_blocked",
                )
            text_parts: List[str] = []
            for cand in obj.get("candidates") or []:
                for part in ((cand.get("content") or {}).get("parts") or []):
                    if isinstance(part, dict) and part.get("text"):
                        text_parts.append(str(part["text"]))
            usage_raw = obj.get("usageMetadata") or {}
            usage = None
            if usage_raw:
                usage = {
                    "prompt_tokens": int(usage_raw.get("promptTokenCount") or 0),
                    "completion_tokens": int(usage_raw.get("candidatesTokenCount") or 0),
                    "total_tokens": int(usage_raw.get("totalTokenCount") or 0),
                }
            if text_parts or usage:
                return ProviderDelta(text="".join(text_parts), usage=usage)
            return None

        with resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw_all = ""
            if "text/event-stream" not in ctype:
                raw_all = resp.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
                try:
                    data = json.loads(raw_all)
                except ValueError:
                    raise ProviderError("A Gemini érvénytelen (nem JSON) választ adott.", code="invalid_response") from None
                items = data if isinstance(data, list) else [data]
                for obj in items:
                    delta = _emit_from_obj(obj)
                    if delta:
                        yield delta
                return

            while True:
                if self._cancelled(cancel_event):
                    return
                line_b = resp.readline()
                if not line_b:
                    break
                line = line_b.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if not data_str or data_str == "[DONE]":
                    continue
                try:
                    obj = json.loads(data_str)
                except ValueError:
                    continue
                delta = _emit_from_obj(obj)
                if delta:
                    yield delta


def build_provider(config: ProviderConfig, timeout_s: float = 90.0) -> BaseProvider:
    if config.kind == "local":
        return LocalSynthProvider(config, timeout_s)
    if config.kind == "openai_compatible":
        return OpenAICompatibleProvider(config, timeout_s)
    if config.kind == "anthropic":
        return AnthropicProvider(config, timeout_s)
    if config.kind == "gemini":
        return GeminiProvider(config, timeout_s)
    raise ProviderError(f"Nem támogatott provider típus: {config.kind}", code="unsupported_provider")
