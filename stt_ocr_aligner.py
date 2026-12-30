from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import List, Optional, Tuple

from ocr_cleaner import LineRecord, OcrCleanResult, SECTION_RE, normalize_ocr_shapes
from srt_parser import SubtitleBlock

STRIP_FOR_ALIGN_RE = re.compile(r"[\s。、．，,.！？!?「」『』（）()【】\[\]・…\-ー]+")
PUNCT_ONLY_RE = re.compile(r"[。、！？「」『』…]+")


@dataclass
class UnresolvedSpan:
    span_id: int
    kind: str  # "CONFLICT" | "STT_ONLY_GAP"
    ocr_text: str
    stt_text: str
    left_context: str
    right_context: str
    resolved_text: str = ""
    source_used: str = ""


@dataclass
class FusionSegment:
    text: str
    kind: str  # "OCR_CLEAN" | "OCR_AUTO_FIXED" | "STT_GAP" | "CONFLICT"
    span_id: Optional[int] = None


@dataclass
class AlignmentResult:
    segments: List[FusionSegment]
    unresolved_spans: List[UnresolvedSpan]

    def render_text(self, joiner: str = " ") -> str:
        parts: List[str] = []
        span_map = {s.span_id: s for s in self.unresolved_spans}
        for seg in self.segments:
            if seg.span_id is not None and seg.span_id in span_map:
                sp = span_map[seg.span_id]
                txt = sp.resolved_text or sp.stt_text or sp.ocr_text
                if txt:
                    parts.append(txt)
            elif seg.text:
                parts.append(seg.text)
        return joiner.join(parts)


def _norm_for_align(text: str) -> str:
    text = normalize_ocr_shapes(text)
    return STRIP_FOR_ALIGN_RE.sub("", text)


def _build_stream(items: List[str]) -> Tuple[str, List[Tuple[int, int]]]:
    """Tạo chuỗi phẳng để so khớp kèm bản đồ (item_idx, orig_char_idx) cho mỗi ký tự chuẩn hóa."""
    chars: List[str] = []
    mapping: List[Tuple[int, int]] = []
    for item_idx, text in enumerate(items):
        norm_text = normalize_ocr_shapes(text)
        for char_idx, ch in enumerate(norm_text):
            if STRIP_FOR_ALIGN_RE.match(ch):
                continue
            chars.append(ch)
            mapping.append((item_idx, char_idx))
    return "".join(chars), mapping


def _slice_original(items: List[str], mapping: List[Tuple[int, int]], start_pos: int, end_pos: int) -> str:
    if start_pos >= end_pos or not mapping:
        return ""
    start_pos = max(0, start_pos)
    end_pos = min(len(mapping), end_pos)
    if start_pos >= end_pos:
        return ""

    first_item, first_char = mapping[start_pos]
    last_item, last_char = mapping[end_pos - 1]

    if first_item == last_item:
        return items[first_item][first_char : last_char + 1]

    chunks = [items[first_item][first_char:]]
    for idx in range(first_item + 1, last_item):
        chunks.append(items[idx])
    chunks.append(items[last_item][: last_char + 1])
    return "".join(chunks)


def _expand_trailing_punct(items: List[str], mapping: List[Tuple[int, int]], end_pos: int) -> str:
    """Giữ lại dấu câu (。, 」, ！...) nằm ngay sau ký tự kết thúc của một span OCR."""
    if end_pos <= 0 or end_pos > len(mapping):
        return ""
    item_idx, char_idx = mapping[end_pos - 1]
    tail = items[item_idx][char_idx + 1 :]
    m = re.match(r"^[。、！？!?「」『』）)…]+", tail)
    return m.group(0) if m else ""


def _expand_leading_punct(items: List[str], mapping: List[Tuple[int, int]], start_pos: int) -> str:
    if start_pos < 0 or start_pos >= len(mapping):
        return ""
    item_idx, char_idx = mapping[start_pos]
    head = items[item_idx][:char_idx]
    m = re.search(r"[「『（(【]+$", head)
    return m.group(0) if m else ""


def align_ocr_and_stt(
    ocr_result: OcrCleanResult,
    stt_blocks: List[SubtitleBlock],
) -> AlignmentResult:
    ocr_items = [r.best_text() for r in ocr_result.records if r.best_text()]
    stt_items = [normalize_ocr_shapes(" ".join(b.lines)) for b in stt_blocks if b.lines]

    if not ocr_items:
        spans = [
            UnresolvedSpan(
                span_id=0,
                kind="STT_ONLY_GAP",
                ocr_text="",
                stt_text=" ".join(stt_items),
                left_context="",
                right_context="",
                resolved_text=" ".join(stt_items),
                source_used="STT",
            )
        ]
        return AlignmentResult(
            segments=[FusionSegment(text=" ".join(stt_items), kind="STT_GAP", span_id=0)],
            unresolved_spans=spans,
        )

    if not stt_items:
        return AlignmentResult(
            segments=[FusionSegment(text=t, kind="OCR_CLEAN") for t in ocr_items],
            unresolved_spans=[],
        )

    ocr_stream, ocr_map = _build_stream(ocr_items)
    stt_stream, stt_map = _build_stream(stt_items)

    sm = SequenceMatcher(None, ocr_stream, stt_stream, autojunk=False)
    opcodes = sm.get_opcodes()

    segments: List[FusionSegment] = []
    unresolved: List[UnresolvedSpan] = []
    next_span_id = 0

    for idx, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        ocr_frag = _slice_original(ocr_items, ocr_map, i1, i2)
        stt_frag = _slice_original(stt_items, stt_map, j1, j2)

        if tag == "equal":
            lead_p = _expand_leading_punct(ocr_items, ocr_map, i1) if idx == 0 else ""
            trail_p = _expand_trailing_punct(ocr_items, ocr_map, i2)
            text = f"{lead_p}{ocr_frag}{trail_p}"
            segments.append(FusionSegment(text=text, kind="OCR_CLEAN"))

        elif tag == "delete":
            # Chỉ có trong OCR, không có trong STT
            clean_o = ocr_frag.strip()
            if not clean_o:
                continue
            trail_p = _expand_trailing_punct(ocr_items, ocr_map, i2)
            full_o = f"{clean_o}{trail_p}"
            # Nếu là tiêu đề mục hoặc câu hoàn chỉnh có dấu câu -> giữ nguyên OCR
            if SECTION_RE.match(clean_o) or len(clean_o) >= 6 or PUNCT_ONLY_RE.search(full_o):
                segments.append(FusionSegment(text=full_o, kind="OCR_CLEAN"))
            # Ngược lại (mảnh rác OCR <= 5 ký tự không dấu câu mà STT không đọc) -> bỏ qua

        elif tag == "insert":
            # Bị thiếu trong OCR, có trong STT -> STT_ONLY_GAP
            clean_s = stt_frag.strip()
            if len(clean_s) < 2:
                continue
            left_ctx = "".join(seg.text for seg in segments[-3:])[-120:]
            right_preview = _slice_original(ocr_items, ocr_map, i2, min(len(ocr_stream), i2 + 80))
            sp = UnresolvedSpan(
                span_id=next_span_id,
                kind="STT_ONLY_GAP",
                ocr_text="",
                stt_text=clean_s,
                left_context=left_ctx,
                right_context=right_preview,
                resolved_text=clean_s,
                source_used="STT_FALLBACK",
            )
            unresolved.append(sp)
            segments.append(FusionSegment(text=clean_s, kind="STT_GAP", span_id=next_span_id))
            next_span_id += 1

        elif tag == "replace":
            trail_p = _expand_trailing_punct(ocr_items, ocr_map, i2)
            full_o = f"{ocr_frag}{trail_p}"
            clean_o_norm = _norm_for_align(full_o)
            clean_s_norm = _norm_for_align(stt_frag)

            if clean_o_norm == clean_s_norm:
                segments.append(FusionSegment(text=full_o, kind="OCR_AUTO_FIXED"))
                continue

            # Nếu đoạn replace chỉ rất ngắn (1-2 ký tự) và OCR có dấu câu rõ -> ưu tiên giữ OCR nếu không bị mất chữ lớn
            sim = SequenceMatcher(None, clean_o_norm, clean_s_norm).ratio()
            if len(clean_o_norm) <= 2 and len(clean_s_norm) <= 2 and sim >= 0.5:
                segments.append(FusionSegment(text=full_o, kind="OCR_CLEAN"))
                continue

            left_ctx = "".join(seg.text for seg in segments[-3:])[-120:]
            right_preview = _slice_original(ocr_items, ocr_map, i2, min(len(ocr_stream), i2 + 80))
            # Mặc định fallback: nếu STT dài hơn nhiều (OCR bị rách/mất chữ), tạm lấy STT; ngược lại tạm giữ OCR
            default_pick = stt_frag if len(clean_s_norm) > len(clean_o_norm) * 1.4 else full_o
            sp = UnresolvedSpan(
                span_id=next_span_id,
                kind="CONFLICT",
                ocr_text=full_o,
                stt_text=stt_frag,
                left_context=left_ctx,
                right_context=right_preview,
                resolved_text=default_pick,
                source_used="RULE_FALLBACK",
            )
            unresolved.append(sp)
            segments.append(FusionSegment(text=default_pick, kind="CONFLICT", span_id=next_span_id))
            next_span_id += 1

    return AlignmentResult(segments=segments, unresolved_spans=unresolved)