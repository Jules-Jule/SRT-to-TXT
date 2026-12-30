# Báo cáo Bàn giao & Handoff Code — SRT to TXT Cleaner v3

## 1. Cấu trúc mã nguồn (`D:\Tools\SRT to TXT v2`)
| File | Vai trò |
|---|---|
| `srt_cleaner_gui_v3.py` | Giao diện Tkinter (`SrtCleanerApp`): chọn chế độ, định dạng, checkbox bỏ title card đầu video, cấu hình Local LLM (Provider, URL, API Key, dropdown Model, Prompt `auto`/`ja`/`en`), tiến trình & log. |
| `pipeline.py` | Điều phối 3 pipeline (`process_classic`, `process_ocr_scroll`, `process_fusion`), ghép cặp OCR/STT (`pair_ocr_stt_files`), nối dòng CJK thông minh (`smart_join_lines`), ngắt câu (`SENTENCE_BREAK_RE`, `SECTION_HEADER_INLINE_RE`) và CLI (`argparse`). |
| `ocr_cleaner.py` | Lõi làm sạch phụ đề OCR chữ trôi: chuẩn hóa hình tự (`normalize_ocr_shapes`), lọc sticky/boilerplate/UI card, lọc frame rách chữ (`_is_degraded_transition_block`), nhận diện intro title card (`_is_intro_title_block`), ghép chồng lấn DP (`_align_tail_and_block`), sửa số thứ tự mục (`_repair_section_numbers`), phát hiện thiếu đoạn (`_looks_incomplete_sentence`). |
| `srt_parser.py` | Đọc và parse file `.srt` thành danh sách `SubtitleBlock`. |
| `stt_ocr_aligner.py` | Căn chỉnh kết quả OCR với STT và trích xuất `UnresolvedSpan` cho chế độ `fusion`. |
| `llm_refiner.py` | Client gọi Local LLM (`Ollama` & `OpenAI-compat` có hỗ trợ `Authorization: Bearer <api_key>` và URL `/v1`), lấy danh sách model (`fetch_models`), tự nhận diện ngôn ngữ (`detect_span_language`), 2 nhánh prompt Anh/Nhật, lọc `<think>...</think>` và guardrail chống lặp context. |
| `run_app.bat` | Script khởi chạy nhanh GUI trên Windows. |

## 2. Các bản vá & kiểm thử đã hoàn tất
1. **Sửa lỗi hình tự OCR (`ocr_cleaner.py`):**
   - Đưa `BE_HIRAGANA_RE` / `PE_HIRAGANA_RE` lên trước `ICHI_TO_PROLONGED_RE_*`.
   - Thêm `KANJI_COUNTERS`, `NI_KATAKANA_TO_KANJI_RE`, `ICHI_AFTER_PROLONGED_RE`, `MARU_ANON_RE` (`OOさん` → `〇〇さん`) và loại trừ lượng từ trong `NI_KANJI_RE` (giữ nguyên `イケメン二人`).
2. **Bảo toàn block đầu & lọc frame rách (`ocr_cleaner.py`):**
   - Sửa `_is_degraded_transition_block` chỉ xóa khi có dấu hiệu rách chữ thực sự (`broken_gaps >= 1` hoặc `damaged_lines >= 1`) và đếm `broken_gaps` trên từng dòng riêng lẻ.
   - Thêm `_is_intro_title_block` + `drop_intro_title` để bỏ title card đầu video mà không tạo `[GAP_OCR_TRUNCATED]` giả.
3. **Tuyển tập nhiều mục & ngắt câu (`ocr_cleaner.py`, `pipeline.py`):**
   - Chuẩn hóa nhãn `【口コミN】` sớm và khóa so khớp trong `_align_tail_and_block` để tránh gộp nhầm `口コミ①` với `口コミ②`.
   - Sửa `_repair_section_numbers` xử lý được lỗi rớt chữ số liên tiếp (`10 → 1 → 2 → 13` thành `10 → 11 → 12 → 13`).
   - Bỏ dấu phẩy `、` / `,` khỏi `SENTENCE_END_PUNCT` để bắt đúng `[GAP_OCR_TRUNCATED]` khi câu bị cắt cụt sau dấu phẩy; tách riêng `【口コミN】` xuống dòng mới ở chế độ `sentence_newlines`.
4. **Local LLM đa ngôn ngữ & OpenAI-compat (`llm_refiner.py`, `srt_cleaner_gui_v3.py`, `pipeline.py`):**
   - Hỗ trợ `api_key`, chuẩn hóa URL `/v1`, dropdown chọn model động theo URL + API Key, và 2 nhánh prompt `ja` / `en` / `auto`.

**Kết quả test thực tế:**
- Bộ `d:\NGUỒN\LOVE @馴れ初め物語へようこそ`: **500/500** file `.srt` chạy thành công.
- Bộ `d:\NGUỒN\REVIEW @カオリちゃんシニアの口コミ`: **348/348** file `.srt` chạy thành công; file `001 - 【衝撃】...` giữ đủ **30/30** mục `【口コミ1】` → `【口コミ30】`.

## 3. Gợi ý nâng cấp tiếp theo cho AI/Dev tiếp nhận
- Viết bộ unit test tự động (`pytest` / `unittest`) cho `ocr_cleaner.py` và `pipeline.py`.
- Xử lý possessive quantifier hoặc lookbehind cho trường hợp `「...！」と` trong `SENTENCE_BREAK_RE` nếu cần tránh tách dòng trước `」`.
- Đóng gói `.exe` mới bằng PyInstaller trỏ tới `srt_cleaner_gui_v3.py` nếu cần phân phối không cần cài Python.
