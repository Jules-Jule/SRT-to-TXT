from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

TIMESTAMP_RE = re.compile(
    r"^\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{3})(?:.*)?$"
)
ASS_TAG_RE = re.compile(r"\{\\[^}]*\}")
HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")

ENCODINGS = ("utf-8-sig", "utf-8", "utf-16", "cp932", "shift_jis", "cp1252", "latin-1")


@dataclass
class SubtitleBlock:
    index: int
    start_ms: int
    end_ms: int
    lines: List[str]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def parse_timestamp_ms(ts: str) -> int:
    ts = ts.strip().replace(".", ",")
    hms, ms_str = ts.split(",")
    h, m, s = (int(x) for x in hms.split(":"))
    return ((h * 3600) + (m * 60) + s) * 1000 + int(ms_str)


def format_timestamp_srt(ms: int) -> str:
    ms = max(0, ms)
    h = ms // 3600000
    ms %= 3600000
    m = ms // 60000
    ms %= 60000
    s = ms // 1000
    rem = ms % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def read_text_with_fallback(path: str) -> str:
    last_err: Optional[Exception] = None
    for enc in ENCODINGS:
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError as exc:
            last_err = exc
    raise UnicodeDecodeError(
        "unknown", b"", 0, 1, f"Không đọc được encoding file {path}: {last_err}"
    )


def strip_markup(line: str) -> str:
    line = ASS_TAG_RE.sub("", line)
    line = HTML_TAG_RE.sub("", line)
    return line.strip()


def parse_srt(path: str) -> List[SubtitleBlock]:
    content = read_text_with_fallback(path)
    raw_blocks = re.split(r"\r?\n\s*\r?\n", content.strip())
    blocks: List[SubtitleBlock] = []
    auto_idx = 1

    for raw in raw_blocks:
        raw_lines = [ln.rstrip("\r") for ln in raw.splitlines() if ln.strip() != ""]
        if not raw_lines:
            continue

        ts_line_idx = -1
        ts_match = None
        for i, ln in enumerate(raw_lines[:3]):
            m = TIMESTAMP_RE.match(ln)
            if m:
                ts_line_idx = i
                ts_match = m
                break

        if ts_match is None:
            # Bỏ qua block rác không có timestamp
            continue

        idx = auto_idx
        if ts_line_idx > 0 and raw_lines[0].strip().isdigit():
            idx = int(raw_lines[0].strip())
        auto_idx += 1

        start_ms = parse_timestamp_ms(ts_match.group(1))
        end_ms = parse_timestamp_ms(ts_match.group(2))

        cleaned_lines: List[str] = []
        for ln in raw_lines[ts_line_idx + 1 :]:
            cleaned = strip_markup(ln)
            if cleaned:
                cleaned_lines.append(cleaned)

        if cleaned_lines:
            blocks.append(
                SubtitleBlock(
                    index=idx,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    lines=cleaned_lines,
                )
            )

    return blocks