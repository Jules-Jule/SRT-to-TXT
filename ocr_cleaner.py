from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple

from srt_parser import SubtitleBlock

KATAKANA = r"\u30A1-\u30F6\u30FC"
HIRAGANA = r"\u3041-\u3096"
KANJI = r"\u4E00-\u9FFF"
SENTENCE_END_PUNCT = set("。！？!?」』…wW")
MARU_ANON_RE = re.compile(r"(?<![A-Za-z0-9])[O〇0]{2}(?=さん|君|ちゃん|氏|円)")

BOILERPLATE_LINE_PATTERNS = [
    re.compile(r"^チャンネル登録.*$"),
    re.compile(r"^高評価.*$"),
    re.compile(r"^\d{1,2}時配信中.*$"),
    re.compile(r"^毎日投稿$"),
    re.compile(r"^アフタートーク$"),
    re.compile(r"^LOVE$", re.IGNORECASE),
]

SECTION_RE = re.compile(r"^[【\[]?\s*[口ロ]コミ\s*([0-9０-９①-⑳㉑-㉚]+)\s*[】\]]?$")
CIRCLED_MAP: Dict[str, int] = {chr(0x2460 + i): i + 1 for i in range(20)}
CIRCLED_MAP.update({chr(0x3251 + i): 21 + i for i in range(10)})

KANJI_COUNTERS = "人度回番歳才時日月年軒匹枚本冊台個文字倍分つ名種色重割万千百十円"

# Dấu trường âm 'ー' đứng NGAY TRƯỚC Kanji nhưng phía trước KHÔNG phải Katakana -> chắc chắn là Kanji '一'
# (vd: ー部 -> 一部, ー人 -> 一人; vẫn giữ nguyên サッカー部 vì trước 'ー' là Katakana 'カ')
ICHI_AFTER_PROLONGED_RE = re.compile(rf"(?<![{KATAKANA}])ー(?=[{KANJI}])")

# Các từ ghép Katakana/khẩu ngữ hay bị nhầm 'ー' thành Kanji '一'
ICHI_TO_PROLONGED_RE_1 = re.compile(rf"(?<=[{KATAKANA}])一(?=[{KATAKANA}])")
ICHI_TO_PROLONGED_RE_2 = re.compile(rf"(?<=[{KATAKANA}])一(?=[^{KANJI}]|$)")
ICHI_TO_PROLONGED_RE_3 = re.compile(rf"(?<=[{HIRAGANA}{KATAKANA}])一(?=[！？、。]|とか|って|$)")

# Katakana 'ニ' đứng trước lượng từ Kanji và phía trước không phải Katakana -> Kanji '二' (vd: ニ人 -> 二人)
NI_KATAKANA_TO_KANJI_RE = re.compile(rf"(?<![{KATAKANA}])ニ(?=[{KANJI_COUNTERS}])")

# Nhầm Kanji 力 / 二 / 口 / Hiragana べ/ぺ trong từ Katakana
KA_KANJI_RE = re.compile(rf"(?<=[{KATAKANA}])力|力(?=[{KATAKANA}])")
# Kanji '二' cạnh Katakana -> Katakana 'ニ', NHƯNG loại trừ trường hợp theo sau là lượng từ (vd: イケメン二人)
NI_KANJI_RE = re.compile(
    rf"(?<=[{KATAKANA}])二(?![{KANJI_COUNTERS}])|二(?=[{KATAKANA}])"
)
BE_HIRAGANA_RE = re.compile(rf"(?<=[{KATAKANA}])べ|べ(?=一?[{KATAKANA}])")
PE_HIRAGANA_RE = re.compile(rf"(?<=[{KATAKANA}])ぺ|ぺ(?=一?[{KATAKANA}])")

VOICED_CHARS = set("がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ")


@dataclass
class LineRecord:
    variants: List[str] = field(default_factory=list)
    start_ms: int = 0
    end_ms: int = 0
    is_section_header: bool = False
    gap_after: bool = False

    def best_text(self) -> str:
        if not self.variants:
            return ""
        counts = Counter(self.variants)
        # Sắp xếp theo: (tần suất giảm dần, ít khoảng trắng lạ ở giữa, số dấu dakuten, xuất hiện sau)
        last_pos: Dict[str, int] = {}
        for idx, v in enumerate(self.variants):
            last_pos[v] = idx

        def score(text: str) -> Tuple[int, int, int, int]:
            weird_spaces = -len(re.findall(rf"(?<=[{HIRAGANA}{KATAKANA}{KANJI}])\s+(?=[{HIRAGANA}{KATAKANA}{KANJI}])", text))
            voiced = sum(1 for ch in text if ch in VOICED_CHARS)
            return (counts[text], weird_spaces, voiced, last_pos[text])

        return max(counts.keys(), key=score)


@dataclass
class OcrCleanResult:
    records: List[LineRecord]
    removed_headers: List[str]
    gap_indices: List[int]  # index trong records mà ngay sau đó bị nghi thiếu nội dung

    def to_lines(self, mark_gaps: bool = False) -> List[str]:
        out: List[str] = []
        for idx, rec in enumerate(self.records):
            txt = rec.best_text()
            if not txt:
                continue
            out.append(txt)
            if mark_gaps and rec.gap_after:
                out.append("[GAP_OCR_TRUNCATED]")
        return out

    def to_text(self, joiner: str = " ", mark_gaps: bool = False) -> str:
        return joiner.join(self.to_lines(mark_gaps=mark_gaps))


def _normalize_fullwidth_ascii(text: str) -> str:
    chars: List[str] = []
    for ch in text:
        code = ord(ch)
        if 0xFF21 <= code <= 0xFF3A or 0xFF41 <= code <= 0xFF5A or 0xFF10 <= code <= 0xFF19:
            chars.append(unicodedata.normalize("NFKC", ch))
        else:
            chars.append(ch)
    return "".join(chars)


def normalize_ocr_shapes(text: str) -> str:
    text = _normalize_fullwidth_ascii(text.strip())
    text = text.replace("ロコミ", "口コミ")
    text = text.replace("口一ン", "ローン").replace("口ーン", "ローン")
    text = text.replace("プ口", "プロ")
    text = text.replace("じいちゃんはあちゃん", "じいちゃんばあちゃん")
    text = MARU_ANON_RE.sub("〇〇", text)
    text = BE_HIRAGANA_RE.sub("ベ", text)
    text = PE_HIRAGANA_RE.sub("ペ", text)
    text = ICHI_AFTER_PROLONGED_RE.sub("一", text)
    text = NI_KATAKANA_TO_KANJI_RE.sub("二", text)
    text = ICHI_TO_PROLONGED_RE_1.sub("ー", text)
    text = ICHI_TO_PROLONGED_RE_2.sub("ー", text)
    text = ICHI_TO_PROLONGED_RE_3.sub("ー", text)
    text = KA_KANJI_RE.sub("カ", text)
    text = NI_KANJI_RE.sub("ニ", text)
    return text


def _parse_section_number(token: str) -> Optional[int]:
    token = unicodedata.normalize("NFKC", token)
    if token.isdigit():
        return int(token)
    if len(token) == 1 and token in CIRCLED_MAP:
        return CIRCLED_MAP[token]
    return None


def _line_similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _detect_sticky_lines(norm_blocks: List[List[str]]) -> set[str]:
    """Phát hiện dòng tiêu đề cố định hoặc boilerplate xuất hiện lặp lại phi liên tục."""
    total_blocks = len(norm_blocks)
    if total_blocks < 4:
        return set()

    appearances: Dict[str, List[int]] = {}
    for b_idx, lines in enumerate(norm_blocks):
        for ln in set(lines):
            if any(p.match(ln) for p in BOILERPLATE_LINE_PATTERNS):
                appearances.setdefault(ln, []).append(b_idx)
                continue
            if SECTION_RE.match(ln):
                continue
            appearances.setdefault(ln, []).append(b_idx)

    sticky: set[str] = set()
    for ln, idxs in appearances.items():
        if any(p.match(ln) for p in BOILERPLATE_LINE_PATTERNS):
            sticky.add(ln)
            continue
        # Đếm số cụm xuất hiện rời rạc (runs)
        runs = 1
        for i in range(1, len(idxs)):
            if idxs[i] - idxs[i - 1] > 2:
                runs += 1
        ratio = len(idxs) / total_blocks
        # Một câu chuyện bình thường chỉ xuất hiện trong 1 cụm liên tục;
        # Tiêu đề dính sẽ biến mất rồi xuất hiện lại nhiều cụm (>=3) hoặc chiếm >=45% tổng block
        if runs >= 3 or (total_blocks >= 8 and ratio >= 0.45 and len(ln) <= 40):
            sticky.add(ln)

    return sticky


def _is_degraded_transition_block(curr: List[str], neighbor: List[str]) -> bool:
    """Chỉ coi là frame lỗi chuyển cảnh khi bản thân các dòng khớp bị rách/cụt chữ,
    KHÔNG xóa các block chữ trôi lành lặn chỉ vì có ít dòng hơn block kế tiếp."""
    if not curr or not neighbor or len(curr) > len(neighbor) + 1:
        return False

    curr_text = "".join(curr)
    neigh_text = "".join(neighbor)
    if len(curr_text) >= len(neigh_text) * 0.92:
        return False

    broken_gaps = sum(
        len(re.findall(rf"[{HIRAGANA}{KATAKANA}{KANJI}]\s+[{HIRAGANA}{KATAKANA}{KANJI}]", ln))
        for ln in curr
    )

    matched_lines = 0
    damaged_lines = 0
    for c_ln in curr:
        best_sim = 0.0
        best_n_len = 0
        for n_ln in neighbor:
            s = _line_similarity(c_ln, n_ln)
            if s > best_sim:
                best_sim = s
                best_n_len = len(n_ln)
        if best_sim >= 0.55 and len(c_ln) <= best_n_len:
            matched_lines += 1
            # Dòng thực sự bị rách/mất ký tự so với dòng tương ứng ở block lân cận
            if best_sim < 0.92 and len(c_ln) < best_n_len * 0.90:
                damaged_lines += 1

    # Phải có ít nhất 1 dấu hiệu rách chữ bên trong dòng (broken_gaps hoặc damaged_lines)
    return matched_lines >= max(1, len(curr) - 1) and (broken_gaps >= 1 or damaged_lines >= 1)


def _drop_recurring_ui_cards(blocks_lines: List[List[str]]) -> List[bool]:
    """Đánh dấu True cho các block là card giao diện/thumbnail lặp lại ở nhiều vị trí xa nhau."""
    n = len(blocks_lines)
    keep = [True] * n
    joined = ["\n".join(lines) for lines in blocks_lines]

    for i in range(n):
        if not joined[i] or len(joined[i]) > 80:
            continue
        # Bỏ qua nếu là section header đơn thuần
        if all(SECTION_RE.match(ln) for ln in blocks_lines[i]):
            continue
        for j in range(i + 8, n):
            if not joined[j]:
                continue
            if _line_similarity(joined[i], joined[j]) >= 0.85:
                # Lặp lại nguyên block ngắn ở vị trí cách xa >= 8 block -> UI card / endcard
                if "。" not in joined[i]:
                    keep[i] = False
                    keep[j] = False
    return keep


def _canonicalize_section_line(line: str) -> Optional[str]:
    m = SECTION_RE.match(line.strip())
    if not m:
        return None
    num = _parse_section_number(m.group(1))
    return f"【口コミ{num}】" if num is not None else None


def _align_tail_and_block(tail: List[str], block_lines: List[str], threshold: float = 0.72) -> List[Tuple[int, int]]:
    """DP alignment đơn giản tìm cặp (tail_idx, block_idx) khớp nhau theo thứ tự tăng dần."""
    m, n = len(tail), len(block_lines)
    if m == 0 or n == 0:
        return []

    dp = [[0.0] * (n + 1) for _ in range(m + 1)]
    back = [[0] * (n + 1) for _ in range(m + 1)]

    for i in range(1, m + 1):
        for j in range(1, n + 1):
            best = dp[i - 1][j]
            b_dir = 1
            if dp[i][j - 1] > best:
                best = dp[i][j - 1]
                b_dir = 2

            t_line, b_line = tail[i - 1], block_lines[j - 1]
            t_sec = SECTION_RE.match(t_line)
            b_sec = SECTION_RE.match(b_line)
            if t_sec or b_sec:
                # Tiêu đề mục CHỈ khớp khi giống hệt nhau (cùng số mục)
                sim = 1.0 if (t_sec and b_sec and t_line == b_line) else 0.0
            else:
                sim = _line_similarity(t_line, b_line)

            if sim >= threshold:
                cand = dp[i - 1][j - 1] + sim
                if cand > best:
                    best = cand
                    b_dir = 3
            dp[i][j] = best
            back[i][j] = b_dir

    pairs: List[Tuple[int, int]] = []
    i, j = m, n
    while i > 0 and j > 0:
        d = back[i][j]
        if d == 3:
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif d == 1:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    return pairs


def _looks_incomplete_sentence(text: str) -> bool:
    s = text.strip()
    if not s:
        return False
    if SECTION_RE.match(s):
        return False
    return s[-1] not in SENTENCE_END_PUNCT


def _repair_section_numbers(records: List[LineRecord]) -> None:
    """Sửa lỗi OCR rớt chữ số trong đánh số mục (kể cả rớt liên tiếp: 10 -> 1 -> 2 -> 13 => 11, 12)."""
    sec_indices: List[Tuple[int, int]] = []
    for i, rec in enumerate(records):
        txt = rec.best_text()
        m = SECTION_RE.match(txt)
        if m:
            num = _parse_section_number(m.group(1))
            if num is not None:
                sec_indices.append((i, num))
                rec.is_section_header = True
                rec.variants = [f"【口コミ{num}】"]

    for pos in range(1, len(sec_indices)):
        rec_idx, curr_num = sec_indices[pos]
        prev_num = sec_indices[pos - 1][1]
        expected = prev_num + 1
        if curr_num < prev_num and str(expected).endswith(str(curr_num)):
            # Chỉ sửa khi phía sau còn mục lớn hơn hoặc bằng expected (hoặc chính là mục cuối kế tiếp)
            has_higher_after = any(n >= expected for _, n in sec_indices[pos + 1 :])
            if has_higher_after or pos == len(sec_indices) - 1:
                sec_indices[pos] = (rec_idx, expected)
                records[rec_idx].variants = [f"【口コミ{expected}】"]


def _is_intro_title_block(blocks: List[SubtitleBlock], filtered_blocks: List[List[str]]) -> bool:
    if len(blocks) < 2 or not filtered_blocks[0] or not filtered_blocks[1]:
        return False
    b0, b1 = blocks[0], blocks[1]
    # Nằm ở đầu video (<= 5s), sau đó có khoảng nghỉ chuyển cảnh >= 3s
    if b0.start_ms > 5000 or (b1.start_ms - b0.end_ms) < 3000:
        return False
    # Không trùng dòng nào với block mở đầu câu chuyện
    has_overlap = any(
        _line_similarity(l0, l1) >= 0.72
        for l0 in filtered_blocks[0]
        for l1 in filtered_blocks[1]
    )
    if has_overlap:
        return False
    txt0 = "".join(filtered_blocks[0])
    return ("【" in txt0 and "】" in txt0) or txt0.endswith("…") or len(txt0) <= 90


def clean_ocr_blocks(blocks: List[SubtitleBlock], drop_intro_title: bool = True) -> OcrCleanResult:
    if not blocks:
        return OcrCleanResult(records=[], removed_headers=[], gap_indices=[])

    # 1. Chuẩn hóa hình tự cho từng dòng của tất cả các block
    norm_blocks: List[List[str]] = []
    for blk in blocks:
        b_lines: List[str] = []
        for ln in blk.lines:
            norm_ln = normalize_ocr_shapes(ln)
            if not norm_ln:
                continue
            canon_sec = _canonicalize_section_line(norm_ln)
            b_lines.append(canon_sec if canon_sec is not None else norm_ln)
        norm_blocks.append(b_lines)

    # 2. Lọc tiêu đề lặp & boilerplate
    sticky_set = _detect_sticky_lines(norm_blocks)
    filtered_blocks: List[List[str]] = []
    for lines in norm_blocks:
        kept = [ln for ln in lines if ln not in sticky_set and not any(p.match(ln) for p in BOILERPLATE_LINE_PATTERNS)]
        filtered_blocks.append(kept)

    # 3. Loại bỏ các block UI/endcard lặp lại xa nhau
    keep_flags = _drop_recurring_ui_cards(filtered_blocks)

    intro_is_title = _is_intro_title_block(blocks, filtered_blocks)
    if intro_is_title and drop_intro_title:
        keep_flags[0] = False

    # 4. Loại bỏ frame quá độ bị rách chữ
    for i in range(len(filtered_blocks)):
        if not keep_flags[i] or not filtered_blocks[i]:
            continue
        prev_lines = filtered_blocks[i - 1] if i > 0 and keep_flags[i - 1] else []
        next_lines = filtered_blocks[i + 1] if i + 1 < len(filtered_blocks) and keep_flags[i + 1] else []
        if _is_degraded_transition_block(filtered_blocks[i], prev_lines) or _is_degraded_transition_block(filtered_blocks[i], next_lines):
            keep_flags[i] = False

    # 5. Ghép chồng lấn (sliding-window) + bỏ phiếu đồng thuận
    records: List[LineRecord] = []
    last_kept_b_idx = -1
    for b_idx, lines in enumerate(filtered_blocks):
        if not keep_flags[b_idx] or not lines:
            continue

        blk = blocks[b_idx]
        if not records:
            for ln in lines:
                records.append(LineRecord(variants=[ln], start_ms=blk.start_ms, end_ms=blk.end_ms))
            last_kept_b_idx = b_idx
            continue

        window_size = min(len(records), len(lines) + 8)
        tail_start = len(records) - window_size
        tail_texts = [r.best_text() for r in records[tail_start:]]

        matches = _align_tail_and_block(tail_texts, lines)
        if matches:
            for t_rel, b_rel in matches:
                rec = records[tail_start + t_rel]
                rec.variants.append(lines[b_rel])
                rec.end_ms = max(rec.end_ms, blk.end_ms)
            last_matched_b = max(b_rel for _, b_rel in matches)
            for ln in lines[last_matched_b + 1 :]:
                records.append(LineRecord(variants=[ln], start_ms=blk.start_ms, end_ms=blk.end_ms))
        else:
            # Fallback kiểm tra trùng lặp cấp ký tự ở biên (trường hợp đổi xuống dòng)
            tail_joined = "".join(tail_texts[-4:])
            curr_joined = "".join(lines)
            trimmed_lines = list(lines)
            if tail_joined and curr_joined:
                sm = SequenceMatcher(None, tail_joined[-80:], curr_joined[:80], autojunk=False)
                match = sm.find_longest_match(0, min(80, len(tail_joined)), 0, min(80, len(curr_joined)))
                if match.size >= 8 and match.b <= 3 and match.a + match.size >= len(tail_joined[-80:]) - 3:
                    # Cắt phần prefix bị trùng
                    cut_chars = match.b + match.size
                    acc = 0
                    new_trimmed: List[str] = []
                    for ln in lines:
                        if acc + len(ln) <= cut_chars:
                            acc += len(ln)
                        elif acc < cut_chars:
                            rem = ln[cut_chars - acc :]
                            if rem:
                                new_trimmed.append(rem)
                            acc = cut_chars
                        else:
                            new_trimmed.append(ln)
                    trimmed_lines = new_trimmed
                else:
                    # Kiểm tra xem đoạn trước có bị cắt cụt giữa câu không (bỏ qua nếu là intro title card)
                    last_rec = records[-1]
                    if not (intro_is_title and last_kept_b_idx == 0) and _looks_incomplete_sentence(last_rec.best_text()):
                        last_rec.gap_after = True

            for ln in trimmed_lines:
                records.append(LineRecord(variants=[ln], start_ms=blk.start_ms, end_ms=blk.end_ms))

        last_kept_b_idx = b_idx

    # 6. Sửa số thứ tự mục (vd 口コミ1 -> 口コミ11)
    _repair_section_numbers(records)

    gap_indices = [i for i, r in enumerate(records) if r.gap_after]
    return OcrCleanResult(
        records=records,
        removed_headers=sorted(sticky_set),
        gap_indices=gap_indices,
    )