from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from llm_refiner import LlmConfig, refine_unresolved_spans
from ocr_cleaner import clean_ocr_blocks
from srt_parser import parse_srt
from stt_ocr_aligner import AlignmentResult, align_ocr_and_stt


@dataclass
class ProcessReport:
    input_path: str
    output_path: str
    mode: str
    removed_headers: List[str]
    gap_count: int
    unresolved_count: int
    llm_resolved_count: int


CJK_OR_FULL_PUNCT_RE = re.compile(
    r"[\u3040-\u30FF\u4E00-\u9FFF\uFF00-\uFFEF。、！？「」『』（）【】…]"
)
SENTENCE_BREAK_RE = re.compile(
    r"([。！？!?]+[」』）)】]*)(?!(?:と|って|とか|など|なんて|[、,]))\s*"
)
SECTION_HEADER_INLINE_RE = re.compile(r"\s*(【口コミ\d+】)\s*")


def smart_join_lines(lines: List[str]) -> str:
    """Nối các dòng sao cho không chèn dấu cách thừa giữa ký tự CJK/tiếng Nhật."""
    acc = ""
    for raw in lines:
        ln = raw.strip()
        if not ln:
            continue
        if ln == "[GAP_OCR_TRUNCATED]":
            acc = f"{acc}\n{ln}\n" if acc else f"{ln}\n"
            continue
        if not acc:
            acc = ln
            continue
        if acc.endswith("\n"):
            acc += ln
        elif acc.endswith("】") or ln.startswith("【"):
            acc += " " + ln
        elif CJK_OR_FULL_PUNCT_RE.match(acc[-1]) or CJK_OR_FULL_PUNCT_RE.match(ln[0]):
            acc += ln
        else:
            acc += " " + ln
    return acc.strip()


def format_output_text(lines: List[str], format_mode: str) -> str:
    if format_mode == "keep_lines":
        return "\n".join(lines)
    joined = smart_join_lines(lines)
    if format_mode == "sentence_newlines":
        text = SENTENCE_BREAK_RE.sub(r"\1\n", joined)
        text = SECTION_HEADER_INLINE_RE.sub(r"\n\1\n", text)
        # Dọn khoảng trắng thừa ngay đầu/cuối mỗi dòng sau khi tách
        return "\n".join(part.strip() for part in text.splitlines() if part.strip())
    return joined


def process_classic(srt_path: str, output_path: str, format_mode: str = "seamless") -> ProcessReport:
    blocks = parse_srt(srt_path)
    lines = [ln for blk in blocks for ln in blk.lines]
    text = format_output_text(lines, format_mode)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(text)
    return ProcessReport(srt_path, output_path, "classic", [], 0, 0, 0)


def process_ocr_scroll(
    srt_path: str,
    output_path: str,
    format_mode: str = "seamless",
    mark_gaps: bool = True,
    drop_intro_title: bool = True,
) -> ProcessReport:
    blocks = parse_srt(srt_path)
    cleaned = clean_ocr_blocks(blocks, drop_intro_title=drop_intro_title)
    lines = cleaned.to_lines(mark_gaps=mark_gaps)
    text = format_output_text(lines, format_mode)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(text)
    return ProcessReport(
        input_path=srt_path,
        output_path=output_path,
        mode="ocr_scroll",
        removed_headers=cleaned.removed_headers,
        gap_count=len(cleaned.gap_indices),
        unresolved_count=0,
        llm_resolved_count=0,
    )


def process_fusion(
    ocr_srt_path: str,
    stt_srt_path: str,
    output_path: str,
    format_mode: str = "seamless",
    llm_config: Optional[LlmConfig] = None,
    save_report: bool = True,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> ProcessReport:
    ocr_blocks = parse_srt(ocr_srt_path)
    stt_blocks = parse_srt(stt_srt_path)

    cleaned_ocr = clean_ocr_blocks(ocr_blocks)
    aligned: AlignmentResult = align_ocr_and_stt(cleaned_ocr, stt_blocks)

    if llm_config and llm_config.enabled and aligned.unresolved_spans:
        refine_unresolved_spans(aligned.unresolved_spans, llm_config, progress_cb=progress_cb)

    final_text = aligned.render_text(joiner="\n" if format_mode == "keep_lines" else " ")
    if format_mode == "sentence_newlines":
        final_text = SENTENCE_BREAK_RE.sub(r"\1\n", final_text)
        final_text = "\n".join(part.strip() for part in final_text.splitlines() if part.strip())

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(final_text)

    if save_report:
        report_path = os.path.splitext(output_path)[0] + ".fusion_report.txt"
        with open(report_path, "w", encoding="utf-8") as rf:
            rf.write(f"OCR: {ocr_srt_path}\nSTT: {stt_srt_path}\n")
            rf.write(f"Removed sticky headers ({len(cleaned_ocr.removed_headers)}):\n")
            for h in cleaned_ocr.removed_headers:
                rf.write(f"  - {h}\n")
            rf.write(f"\nUnresolved/Repaired Spans ({len(aligned.unresolved_spans)}):\n")
            for sp in aligned.unresolved_spans:
                rf.write(
                    f"[{sp.span_id}] {sp.kind} ({sp.source_used})\n"
                    f"  OCR: {sp.ocr_text}\n"
                    f"  STT: {sp.stt_text}\n"
                    f"  OUT: {sp.resolved_text}\n\n"
                )

    llm_count = sum(1 for s in aligned.unresolved_spans if s.source_used == "LOCAL_LLM")
    return ProcessReport(
        input_path=ocr_srt_path,
        output_path=output_path,
        mode="fusion",
        removed_headers=cleaned_ocr.removed_headers,
        gap_count=len(cleaned_ocr.gap_indices),
        unresolved_count=len(aligned.unresolved_spans),
        llm_resolved_count=llm_count,
    )


def pair_ocr_stt_files(ocr_paths: List[str], stt_paths: List[str]) -> Tuple[List[Tuple[str, str]], List[str]]:
    """Tự ghép cặp file OCR và STT theo tên gốc (bỏ hậu tố .ocr / .stt / .ja / .whisper)."""
    def stem_key(p: str) -> str:
        name = os.path.splitext(os.path.basename(p))[0]
        name = re.sub(r"(\.ocr|\.stt|\.whisper|\.ja|\.en|\.vi)+$", "", name, flags=re.IGNORECASE)
        return name.lower()

    stt_map: Dict[str, str] = {stem_key(p): p for p in stt_paths}
    pairs: List[Tuple[str, str]] = []
    unmatched: List[str] = []

    for ocr_p in ocr_paths:
        k = stem_key(ocr_p)
        if k in stt_map:
            pairs.append((ocr_p, stt_map[k]))
        else:
            unmatched.append(ocr_p)
    return pairs, unmatched


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SRT to TXT v3 CLI")
    parser.add_argument("--mode", choices=["classic", "ocr_scroll", "fusion"], default="ocr_scroll")
    parser.add_argument("--input", required=True, help="Đường dẫn file .srt (hoặc OCR .srt)")
    parser.add_argument("--stt", help="Đường dẫn STT .srt (cho mode fusion)")
    parser.add_argument("--output", required=True, help="Đường dẫn file .txt đầu ra")
    parser.add_argument("--format", choices=["seamless", "keep_lines", "sentence_newlines"], default="sentence_newlines")
    parser.add_argument("--llm", action="store_true", help="Bật Local LLM")
    parser.add_argument("--llm-provider", choices=["ollama", "openai_compat"], default="ollama")
    parser.add_argument("--llm-url", default="http://localhost:11434")
    parser.add_argument("--llm-api-key", default="")
    parser.add_argument("--llm-model", default="qwen2.5:7b")
    parser.add_argument("--llm-lang", choices=["auto", "ja", "en"], default="auto")
    args = parser.parse_args()

    if args.mode == "classic":
        rep = process_classic(args.input, args.output, args.format)
    elif args.mode == "ocr_scroll":
        rep = process_ocr_scroll(args.input, args.output, args.format, mark_gaps=True)
    else:
        if not args.stt:
            raise SystemExit("Mode fusion cần tham số --stt")
        cfg = LlmConfig(
            enabled=args.llm,
            provider=args.llm_provider,
            base_url=args.llm_url,
            model=args.llm_model,
            api_key=args.llm_api_key,
            language=args.llm_lang,
        )
        rep = process_fusion(args.input, args.stt, args.output, args.format, llm_config=cfg)

    print(f"Done: {rep.output_path} | headers_removed={len(rep.removed_headers)} | gaps={rep.gap_count} | spans={rep.unresolved_count} | llm={rep.llm_resolved_count}")