# SRT to TXT Cleaner v3

Công cụ desktop (Python + Tkinter) và CLI giúp làm sạch phụ đề `.srt` (bao gồm phụ đề OCR chữ trôi/slideshow tiếng Nhật, tiếng Anh) và xuất ra văn bản `.txt` liền mạch hoặc ngắt câu thông minh, hỗ trợ đối chiếu OCR + STT và tinh chỉnh bằng Local LLM.

## Tính năng chính
1. **3 chế độ xử lý:**
   - **Classic:** Chuyển đổi `.srt` thông thường sang `.txt`.
   - **OCR Chữ trôi / Slideshow (`ocr_scroll`):** Lọc tiêu đề dính/boilerplate, loại bỏ UI card/endcard, lọc frame chuyển cảnh rách chữ, ghép chồng lấn theo cửa sổ trượt + bỏ phiếu đồng thuận, sửa lỗi hình tự OCR (`一`/`ー`, `二`/`ニ`, `べ`/`ベ`, `ぺ`/`ペ`, `力`/`カ`, `〇〇さん`), sửa số thứ tự mục (`【口コミN】`), và đánh dấu `[GAP_OCR_TRUNCATED]` nếu nghi ngờ thiếu đoạn.
   - **Đối chiếu OCR + STT (`fusion`):** Ghép cặp file OCR và STT theo tên gốc, căn chỉnh và xử lý các đoạn xung đột/thiếu chữ.
2. **Local LLM (tùy chọn):**
   - Hỗ trợ **Ollama** và **OpenAI-compatible** (ví dụ LM Studio, LU tại `http://127.0.0.1:8129/v1` kèm API Key).
   - Menu dropdown **Tải DS Model** trực tiếp từ URL + API Key.
   - 2 nhánh prompt riêng (**Anh / Nhật**) với chế độ `auto` tự nhận diện.
3. **3 định dạng xuất:**
   - `sentence_newlines`: Xuống dòng theo câu, không chẻ ngoặc thoại `「...」`, tự tách dòng cho nhãn `【口コミN】`.
   - `seamless`: Nối liền mạch thành 1 đoạn.
   - `keep_lines`: Giữ nguyên từng dòng.

## Yêu cầu hệ thống & Khởi chạy
- **Python 3.10+** (chỉ dùng thư viện chuẩn: `tkinter`, `urllib`, `json`, `re`, `difflib`, `unicodedata`, `dataclasses`).
- **Chạy bằng GUI:** Nhấp đúp file `run_app.bat` hoặc chạy:
  ```bash
  python srt_cleaner_gui_v3.py
  ```
- **Chạy bằng CLI:**
  ```bash
  python pipeline.py --mode ocr_scroll --input "duong_dan/file.srt" --output "duong_dan/out.txt" --format sentence_newlines
  ```
  Với chế độ `fusion` + Local LLM:
  ```bash
  python pipeline.py --mode fusion --input "ocr.srt" --stt "stt.srt" --output "out.txt" --llm --llm-provider openai_compat --llm-url "http://127.0.0.1:8129/v1" --llm-api-key "YOUR_KEY" --llm-model "MODEL_NAME" --llm-lang auto
  ```
