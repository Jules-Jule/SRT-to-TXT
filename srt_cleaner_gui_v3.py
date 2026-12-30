from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import List, Tuple

from llm_refiner import LlmConfig, LocalLlmClient
from pipeline import (
    pair_ocr_stt_files,
    process_classic,
    process_fusion,
    process_ocr_scroll,
)


class SrtCleanerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("SRT to TXT Cleaner v3 (OCR + STT + Local LLM)")
        self.root.geometry("800x620")

        self.ocr_files: List[str] = []
        self.stt_files: List[str] = []
        self.output_dir: str = ""

        self._build_ui()

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=14)
        main.pack(fill="both", expand=True)

        # --- Mode & Format ---
        cfg_frame = ttk.LabelFrame(main, text="1. Chế độ xử lý & Định dạng", padding=10)
        cfg_frame.pack(fill="x", pady=(0, 10))

        self.mode_var = tk.StringVar(value="ocr_scroll")
        ttk.Label(cfg_frame, text="Chế độ:").grid(row=0, column=0, sticky="w")
        ttk.Radiobutton(cfg_frame, text="Classic (SRT thường)", variable=self.mode_var, value="classic", command=self._on_mode_change).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Radiobutton(cfg_frame, text="OCR Chữ trôi / Slideshow", variable=self.mode_var, value="ocr_scroll", command=self._on_mode_change).grid(row=0, column=2, sticky="w", padx=6)
        ttk.Radiobutton(cfg_frame, text="Đối chiếu OCR + STT", variable=self.mode_var, value="fusion", command=self._on_mode_change).grid(row=0, column=3, sticky="w", padx=6)

        self.format_var = tk.StringVar(value="sentence_newlines")
        ttk.Label(cfg_frame, text="Xuất văn bản:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Radiobutton(cfg_frame, text="Liền mạch (1 đoạn)", variable=self.format_var, value="seamless").grid(row=1, column=1, sticky="w", padx=6, pady=(8, 0))
        ttk.Radiobutton(cfg_frame, text="Xuống dòng theo câu", variable=self.format_var, value="sentence_newlines").grid(row=1, column=2, sticky="w", padx=6, pady=(8, 0))
        ttk.Radiobutton(cfg_frame, text="Giữ nguyên dòng", variable=self.format_var, value="keep_lines").grid(row=1, column=3, sticky="w", padx=6, pady=(8, 0))

        self.drop_intro_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            cfg_frame,
            text="Bỏ title card đầu video (nếu có)",
            variable=self.drop_intro_var,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # --- File Selection ---
        file_frame = ttk.LabelFrame(main, text="2. Chọn file đầu vào & thư mục lưu", padding=10)
        file_frame.pack(fill="x", pady=(0, 10))

        self.btn_ocr = ttk.Button(file_frame, text="Chọn các file .srt (hoặc OCR .srt)", command=self._pick_ocr_files)
        self.btn_ocr.grid(row=0, column=0, sticky="w")
        self.lbl_ocr = ttk.Label(file_frame, text="Chưa chọn file nào")
        self.lbl_ocr.grid(row=0, column=1, sticky="w", padx=10)

        self.btn_stt = ttk.Button(file_frame, text="Chọn các file STT .srt", command=self._pick_stt_files, state="disabled")
        self.btn_stt.grid(row=1, column=0, sticky="w", pady=6)
        self.lbl_stt = ttk.Label(file_frame, text="Chỉ dùng khi chọn chế độ Đối chiếu OCR + STT")
        self.lbl_stt.grid(row=1, column=1, sticky="w", padx=10, pady=6)

        ttk.Button(file_frame, text="Chọn thư mục lưu (.txt)", command=self._pick_output_dir).grid(row=2, column=0, sticky="w")
        self.lbl_out = ttk.Label(file_frame, text="Chưa chọn thư mục đầu ra")
        self.lbl_out.grid(row=2, column=1, sticky="w", padx=10)

        # --- Local LLM ---
        llm_frame = ttk.LabelFrame(main, text="3. Local LLM (chỉ gọi cho đoạn lỗi/xung đột khó)", padding=10)
        llm_frame.pack(fill="x", pady=(0, 10))

        self.llm_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(llm_frame, text="Bật Local LLM", variable=self.llm_enabled).grid(row=0, column=0, sticky="w")

        self.llm_provider = tk.StringVar(value="ollama")
        cmb_provider = ttk.Combobox(llm_frame, textvariable=self.llm_provider, values=["ollama", "openai_compat"], width=14, state="readonly")
        cmb_provider.grid(row=0, column=1, padx=6)
        cmb_provider.bind("<<ComboboxSelected>>", self._on_provider_change)

        ttk.Label(llm_frame, text="URL:").grid(row=0, column=2, sticky="e")
        self.llm_url = tk.StringVar(value="http://localhost:11434")
        ttk.Entry(llm_frame, textvariable=self.llm_url, width=26).grid(row=0, column=3, padx=4, sticky="we")

        ttk.Label(llm_frame, text="API Key:").grid(row=0, column=4, sticky="e", padx=(6, 0))
        self.llm_api_key = tk.StringVar(value="")
        ttk.Entry(llm_frame, textvariable=self.llm_api_key, width=20, show="*").grid(row=0, column=5, padx=4, sticky="we")

        ttk.Label(llm_frame, text="Model:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.llm_model = tk.StringVar(value="qwen2.5:7b")
        self.cmb_model = ttk.Combobox(
            llm_frame,
            textvariable=self.llm_model,
            values=["qwen2.5:7b"],
            width=32,
            state="normal",
        )
        self.cmb_model.grid(row=1, column=1, columnspan=3, sticky="we", padx=6, pady=(6, 0))

        self.btn_fetch_models = ttk.Button(llm_frame, text="Tải DS Model", command=self._fetch_models)
        self.btn_fetch_models.grid(row=1, column=4, padx=4, pady=(6, 0), sticky="w")
        ttk.Button(llm_frame, text="Test LLM", command=self._test_llm).grid(row=1, column=5, padx=(4, 0), pady=(6, 0), sticky="w")

        ttk.Label(llm_frame, text="Prompt:").grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.llm_lang = tk.StringVar(value="auto")
        ttk.Combobox(
            llm_frame,
            textvariable=self.llm_lang,
            values=["auto", "ja", "en"],
            width=10,
            state="readonly",
        ).grid(row=2, column=1, sticky="w", padx=6, pady=(6, 0))
        ttk.Label(
            llm_frame,
            text="auto: tự nhận diện | ja: prompt tiếng Nhật | en: prompt tiếng Anh",
        ).grid(row=2, column=2, columnspan=4, sticky="w", pady=(6, 0))

        # --- Run & Progress ---
        run_frame = ttk.Frame(main)
        run_frame.pack(fill="x", pady=(0, 8))

        self.btn_run = ttk.Button(run_frame, text="Bắt đầu xử lý", command=self._start_processing)
        self.btn_run.pack(side="left")

        self.progress = ttk.Progressbar(run_frame, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0))

        # --- Log ---
        self.log_box = scrolledtext.ScrolledText(main, height=13, state="disabled", font=("Consolas", 9))
        self.log_box.pack(fill="both", expand=True)

    def _log(self, msg: str) -> None:
        def _append() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(0, _append)

    def _on_mode_change(self) -> None:
        is_fusion = self.mode_var.get() == "fusion"
        self.btn_stt.configure(state="normal" if is_fusion else "disabled")

    def _pick_ocr_files(self) -> None:
        paths = filedialog.askopenfilenames(filetypes=[("Subtitle files", "*.srt")])
        if paths:
            self.ocr_files = list(paths)
            self.lbl_ocr.configure(text=f"Đã chọn {len(self.ocr_files)} file")

    def _pick_stt_files(self) -> None:
        paths = filedialog.askopenfilenames(filetypes=[("Subtitle files", "*.srt")])
        if paths:
            self.stt_files = list(paths)
            self.lbl_stt.configure(text=f"Đã chọn {len(self.stt_files)} file STT")

    def _pick_output_dir(self) -> None:
        d = filedialog.askdirectory(title="Chọn thư mục lưu file đầu ra")
        if d:
            self.output_dir = d
            self.lbl_out.configure(text=d)

    def _on_provider_change(self, _event: object = None) -> None:
        prov = self.llm_provider.get()
        cur_url = self.llm_url.get().strip()
        if prov == "openai_compat" and cur_url == "http://localhost:11434":
            self.llm_url.set("http://127.0.0.1:8129/v1")
        elif prov == "ollama" and cur_url == "http://127.0.0.1:8129/v1":
            self.llm_url.set("http://localhost:11434")

    def _build_llm_config(self, enabled: bool) -> LlmConfig:
        return LlmConfig(
            enabled=enabled,
            provider=self.llm_provider.get(),
            base_url=self.llm_url.get().strip(),
            model=self.llm_model.get().strip(),
            api_key=self.llm_api_key.get().strip(),
            language=self.llm_lang.get(),
        )

    def _fetch_models(self) -> None:
        cfg = self._build_llm_config(enabled=True)
        self.btn_fetch_models.configure(state="disabled")

        def _run() -> None:
            ok, models, msg = LocalLlmClient(cfg).fetch_models()

            def _update() -> None:
                self.btn_fetch_models.configure(state="normal")
                if ok:
                    if models:
                        self.cmb_model["values"] = models
                        if self.llm_model.get().strip() not in models:
                            self.llm_model.set(models[0])
                    self._log(f"🔄 {msg}")
                else:
                    messagebox.showerror("Tải DS Model", msg)

            self.root.after(0, _update)

        threading.Thread(target=_run, daemon=True).start()

    def _test_llm(self) -> None:
        cfg = self._build_llm_config(enabled=True)

        def _run() -> None:
            ok, models, msg = LocalLlmClient(cfg).fetch_models()

            def _update() -> None:
                if ok:
                    if models:
                        self.cmb_model["values"] = models
                        if self.llm_model.get().strip() not in models:
                            self.llm_model.set(models[0])
                    preview = ", ".join(models[:5]) or "(chưa có model)"
                    messagebox.showinfo("LLM Connection", f"{msg}\nModels: {preview}")
                else:
                    messagebox.showerror("LLM Connection", msg)

            self.root.after(0, _update)

        threading.Thread(target=_run, daemon=True).start()

    def _start_processing(self) -> None:
        if not self.ocr_files:
            messagebox.showwarning("Thiếu dữ liệu", "Vui lòng chọn ít nhất 1 file .srt")
            return
        if not self.output_dir:
            messagebox.showwarning("Thiếu thư mục", "Vui lòng chọn thư mục lưu đầu ra")
            return

        mode = self.mode_var.get()
        if mode == "fusion" and not self.stt_files:
            messagebox.showwarning("Thiếu file STT", "Chế độ Đối chiếu cần chọn thêm các file STT .srt")
            return

        self.btn_run.configure(state="disabled")
        self.progress["value"] = 0
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        mode = self.mode_var.get()
        fmt = self.format_var.get()
        llm_cfg = self._build_llm_config(enabled=self.llm_enabled.get())

        success = 0
        failed: List[Tuple[str, str]] = []

        try:
            if mode == "fusion":
                pairs, unmatched = pair_ocr_stt_files(self.ocr_files, self.stt_files)
                # Nếu chỉ chọn đúng 1 OCR và 1 STT nhưng khác tên hoàn toàn -> cho ghép cặp trực tiếp
                if not pairs and len(self.ocr_files) == 1 and len(self.stt_files) == 1:
                    pairs = [(self.ocr_files[0], self.stt_files[0])]
                    unmatched = []

                for u in unmatched:
                    self._log(f"⚠️ Không tìm thấy STT khớp tên cho: {os.path.basename(u)}")

                total = max(1, len(pairs))
                for idx, (ocr_p, stt_p) in enumerate(pairs, 1):
                    try:
                        base = os.path.splitext(os.path.basename(ocr_p))[0]
                        out_p = os.path.join(self.output_dir, f"{base}.txt")
                        rep = process_fusion(ocr_p, stt_p, out_p, fmt, llm_config=llm_cfg)
                        self._log(
                            f"✅ [Fusion] {base}.txt | headers={len(rep.removed_headers)} | "
                            f"spans={rep.unresolved_count} | llm={rep.llm_resolved_count}"
                        )
                        success += 1
                    except Exception as exc:
                        failed.append((ocr_p, str(exc)))
                        self._log(f"❌ Lỗi {os.path.basename(ocr_p)}: {exc}")
                    self.root.after(0, lambda v=(idx / total) * 100: self.progress.configure(value=v))
            else:
                total = max(1, len(self.ocr_files))
                for idx, path in enumerate(self.ocr_files, 1):
                    try:
                        base = os.path.splitext(os.path.basename(path))[0]
                        out_p = os.path.join(self.output_dir, f"{base}.txt")
                        if mode == "classic":
                            process_classic(path, out_p, fmt)
                            self._log(f"✅ [Classic] {base}.txt")
                        else:
                            rep = process_ocr_scroll(
                                path,
                                out_p,
                                fmt,
                                mark_gaps=True,
                                drop_intro_title=self.drop_intro_var.get(),
                            )
                            self._log(
                                f"✅ [OCR Scroll] {base}.txt | headers_removed={len(rep.removed_headers)} | "
                                f"gaps={rep.gap_count}"
                            )
                        success += 1
                    except Exception as exc:
                        failed.append((path, str(exc)))
                        self._log(f"❌ Lỗi {os.path.basename(path)}: {exc}")
                    self.root.after(0, lambda v=(idx / total) * 100: self.progress.configure(value=v))
        finally:
            self.root.after(0, lambda: self.btn_run.configure(state="normal"))
            summary = f"Hoàn tất: {success} thành công, {len(failed)} thất bại."
            self.root.after(0, lambda: messagebox.showinfo("Kết quả", summary))


if __name__ == "__main__":
    root = tk.Tk()
    app = SrtCleanerApp(root)
    root.mainloop()