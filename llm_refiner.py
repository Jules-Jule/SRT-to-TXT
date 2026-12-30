from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from stt_ocr_aligner import UnresolvedSpan

THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
JA_KANA_RE = re.compile(r"[\u3040-\u30FF]")
CJK_CHAR_RE = re.compile(r"[\u4E00-\u9FFF]")

JA_PREFIX_RE = re.compile(r"^(?:中央部分の復元|復元結果|出力|回答|修正後)\s*[:：]\s*")
EN_PREFIX_RE = re.compile(
    r"^(?:Restored middle span|Restored span|Output|Result|Answer)\s*:\s*",
    re.IGNORECASE,
)


@dataclass
class LlmConfig:
    enabled: bool = False
    provider: str = "ollama"  # "ollama" | "openai_compat"
    base_url: str = "http://localhost:11434"
    model: str = "shisa-v2.1-unphi4-14b.i1-Q4_K_M"
    api_key: str = ""
    language: str = "auto"  # "auto" | "ja" | "en"
    timeout_sec: int = 30
    temperature: float = 0.1


def detect_span_language(span: UnresolvedSpan) -> str:
    sample = f"{span.left_context}{span.ocr_text}{span.stt_text}{span.right_context}"
    if not sample.strip():
        return "en"
    kana_count = len(JA_KANA_RE.findall(sample))
    if kana_count >= 2:
        return "ja"
    cjk_count = len(CJK_CHAR_RE.findall(sample))
    non_space = len(re.sub(r"\s+", "", sample))
    if non_space > 0 and (kana_count + cjk_count) / non_space >= 0.25:
        return "ja"
    return "en"


def _build_ja_prompts(span: UnresolvedSpan) -> Tuple[str, str]:
    system_prompt = (
        "あなたは日本語字幕の復元エンジンです。"
        "前後の文脈（左文脈・右文脈）に自然につながるように、"
        "OCR候補と音声認識（STT）候補から欠損・競合している「中央部分」だけを正確に復元してください。\n"
        "厳守ルール:\n"
        "1. OCRの漢字・句読点・カギ括弧「」が正しい場合はそれを活かし、誤認識（濁点の欠落・形似誤字・脱字）はSTTの音と文脈で補うこと。\n"
        "2. OCRが空（STT_ONLY_GAP）の場合は、STTのテキストに適切な漢字・同音異義語・句読点を補って前後に自然につなぐこと。\n"
        "3. 復元した「中央部分」のテキストのみを1行で出力すること。左文脈・右文脈を繰り返したり、説明や注釈を一切書かないこと。"
    )
    user_prompt = (
        f"種別: {span.kind}\n"
        f"左文脈: {span.left_context}\n"
        f"OCR候補: {span.ocr_text or '(なし)'}\n"
        f"STT候補: {span.stt_text or '(なし)'}\n"
        f"右文脈: {span.right_context}\n\n"
        "中央部分の復元:"
    )
    return system_prompt, user_prompt


def _build_en_prompts(span: UnresolvedSpan) -> Tuple[str, str]:
    system_prompt = (
        "You are a precise English subtitle restoration engine. "
        "Reconstruct ONLY the missing or conflicted middle span so that it connects naturally "
        "between the Left context and Right context, using the OCR and STT candidates.\n"
        "Strict rules:\n"
        "1. Preserve accurate punctuation, capitalization, apostrophes, and dialogue quotes from OCR, "
        "while fixing visual OCR glitches (e.g., l/I/1, rn/m, broken spaces, dropped letters) using STT and context.\n"
        "2. Fix STT errors (homophones like their/there/they're, misheard proper nouns, missing punctuation) using OCR and context.\n"
        "3. If OCR is empty (STT_ONLY_GAP), restore proper capitalization, punctuation, and spelling for the STT segment.\n"
        "4. Output ONLY the restored middle span on a single line. Do NOT repeat Left context or Right context, and do NOT add explanations."
    )
    user_prompt = (
        f"Kind: {span.kind}\n"
        f"Left context: {span.left_context}\n"
        f"OCR candidate: {span.ocr_text or '(empty)'}\n"
        f"STT candidate: {span.stt_text or '(empty)'}\n"
        f"Right context: {span.right_context}\n\n"
        "Restored middle span:"
    )
    return system_prompt, user_prompt


def _clean_llm_output(raw: str, lang: str) -> str:
    text = THINK_BLOCK_RE.sub("", raw)
    if "</think>" in text:
        text = text.split("</think>", 1)[-1]
    text = text.strip().strip("`").strip()
    if lang == "ja":
        text = JA_PREFIX_RE.sub("", text)
    else:
        text = EN_PREFIX_RE.sub("", text)
    return text.strip()


class LocalLlmClient:
    def __init__(self, config: LlmConfig) -> None:
        self.config = config

    def _build_headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        key = self.config.api_key.strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _openai_url(self, endpoint: str) -> str:
        base = self.config.base_url.rstrip("/")
        if base.endswith("/v1"):
            return f"{base}{endpoint}"
        return f"{base}/v1{endpoint}"

    def fetch_models(self) -> Tuple[bool, List[str], str]:
        try:
            headers = self._build_headers()
            if self.config.provider == "ollama":
                url = self.config.base_url.rstrip("/") + "/api/tags"
                req = urllib.request.Request(url, headers=headers, method="GET")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
                    msg = f"Kết nối Ollama OK. Tìm thấy {len(models)} model."
                    return True, models, msg
            else:
                url = self._openai_url("/models")
                req = urllib.request.Request(url, headers=headers, method="GET")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
                    msg = f"Kết nối OpenAI-compat OK. Tìm thấy {len(models)} model."
                    return True, models, msg
        except Exception as exc:
            return False, [], f"Không kết nối được Local LLM: {exc}"

    def test_connection(self) -> Tuple[bool, str]:
        ok, models, msg = self.fetch_models()
        if ok:
            preview = ", ".join(models[:5]) or "(chưa có model)"
            return True, f"{msg}\nModels: {preview}"
        return False, msg

    def _chat(self, system_prompt: str, user_prompt: str) -> str:
        if self.config.provider == "ollama":
            url = self.config.base_url.rstrip("/") + "/api/chat"
            payload = {
                "model": self.config.model,
                "stream": False,
                "options": {"temperature": self.config.temperature},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            data = self._post_json(url, payload)
            return data["message"]["content"].strip()
        else:
            url = self._openai_url("/chat/completions")
            payload = {
                "model": self.config.model,
                "temperature": self.config.temperature,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            data = self._post_json(url, payload)
            return data["choices"][0]["message"]["content"].strip()

    def _post_json(self, url: str, payload: dict) -> dict:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers=self._build_headers(),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.config.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def resolve_span(self, span: UnresolvedSpan) -> str:
        lang = self.config.language
        if lang not in ("ja", "en"):
            lang = detect_span_language(span)

        if lang == "ja":
            system_prompt, user_prompt = _build_ja_prompts(span)
        else:
            system_prompt, user_prompt = _build_en_prompts(span)

        try:
            raw_out = self._chat(system_prompt, user_prompt)
            out = _clean_llm_output(raw_out, lang)
            if not out:
                return span.resolved_text

            # Guardrail chống LLM lặp lại cả context hoặc bịa quá dài
            base_len = max(len(span.ocr_text), len(span.stt_text), 4)
            if len(out) > base_len * 2.5 + 25:
                return span.resolved_text

            ctx_tail = span.left_context[-15:] if lang == "ja" else span.left_context[-25:]
            if ctx_tail and len(ctx_tail) >= 12 and out.startswith(ctx_tail):
                return span.resolved_text

            return out
        except Exception:
            return span.resolved_text


def refine_unresolved_spans(
    spans: List[UnresolvedSpan],
    config: LlmConfig,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> None:
    if not config.enabled or not spans:
        return

    client = LocalLlmClient(config)
    total = len(spans)
    for i, sp in enumerate(spans):
        resolved = client.resolve_span(sp)
        if resolved != sp.resolved_text:
            sp.resolved_text = resolved
            sp.source_used = "LOCAL_LLM"
        if progress_cb:
            progress_cb(i + 1, total)
