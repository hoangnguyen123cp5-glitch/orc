# ocr-pdf

OCR sách scan tiếng Việt từ PDF sang txt / md / json. Chạy hoàn toàn trên máy (Python portable + Tesseract trong `tools\`).

## Cách dùng

```bat
ocr run "D:\sach\abc.pdf"                       :: OCR cả cuốn, profile vie-quality
ocr run "D:\sach\abc.pdf" --pages 1-20 --profile vie-fast   :: chạy thử nhanh 20 trang
ocr run "D:\sach\abc.pdf" --mode force          :: bỏ qua lớp chữ có sẵn, luôn OCR từ ảnh
ocr run "D:\sach\abc.pdf" --out "D:\sach\abc.md"   :: ngoài thư mục job, ghi thêm 1 bản ra đây
ocr resume jobs\abc_1a2b3c4d                    :: chạy tiếp job bị dừng
ocr export jobs\abc_1a2b3c4d --formats md       :: xuất lại, không OCR lại
ocr eval   jobs\abc_1a2b3c4d --reference ref.txt   :: chấm CER so với bản gõ tay
ocr list                                        :: xem các job
```

Hoặc mở `OCR-PDF.exe` để dùng giao diện (sửa `gui\OcrGui.cs` thì chạy `build.cmd` để build lại). Chạy lại `ocr run` với cùng một PDF sẽ tự tiếp tục: các trang đã OCR được bỏ qua.

## Pipeline

```
PDF ─► 1. ingest ─► 2. ocr ─► 3. cleanup ─► 4. correct (LLM, tùy chọn) ─► 5. export
                     raw        clean          llm                          output\
```

| Bước | Module | Đầu vào → đầu ra |
|---|---|---|
| 1. ingest | `stages/ingest.py` | kiểm tra PDF, tính SHA-256, tạo/mở job → `job.json` |
| 2. ocr | `stages/ocr.py`, `stages/vision.py` | mỗi trang: lớp chữ có sẵn, Tesseract (song song), hoặc Claude vision (Markdown + LaTeX) → `NNNN.raw.txt`, `NNNN.json` |
| 3. cleanup | `stages/cleanup.py` | NFC, tách chữ dính (`cổđại` → `cổ đại`), bỏ số trang / header lặp / dòng rác, nối dòng thành đoạn → `NNNN.clean.txt` |
| 4. correct | `stages/correct.py` | gửi từng trang tới API kiểu OpenAI (mặc định Ollama trên máy) → `NNNN.llm.txt` |
| 5. export | `stages/export.py` | ghép bản tốt nhất của từng trang (llm > clean > raw) → `output\document.*` |
| eval | `stages/evaluate.py` | CER của raw / clean / llm so với bản chuẩn → `output\eval.json` |

## Dữ liệu lưu ở đâu

Mỗi PDF là một job, tên thư mục = tên file + 8 ký tự đầu của SHA-256 (cùng nội dung PDF → cùng job, dù đổi tên/chỗ để):

```
jobs\abc_1a2b3c4d\
  job.json            nguồn, sha256, số trang, cấu hình đã dùng, trạng thái từng bước
  pages\
    0001.raw.txt      kết quả OCR thô
    0001.clean.txt    sau cleanup
    0001.llm.txt      sau LLM (nếu bật)
    0001.json         nguồn (text/ocr/empty), dpi, lang, số ký tự, tỉ lệ ký tự lạ, thời gian
  output\
    document.txt  document.md  document.json  [eval.json]
  logs\run.log
```

- Kết quả từng trang được ghi ngay khi xong, nên dừng giữa chừng không mất gì.
- Đổi cấu hình cleanup/LLM: các bước sau tự chạy lại. Đổi cấu hình OCR (dpi, lang, mode, models) trên job đã có trang: lệnh dừng lại và yêu cầu `--fresh`, để không vô tình xóa kết quả OCR.
- `document.json` có đủ metadata từng trang, tiện cho bước xử lý tiếp (tạo TeX, tìm kiếm, …).

## Cấu hình (profiles\*.toml)

| Profile | Dùng cho | Engine |
|---|---|---|
| `vie-quality` (mặc định) | sách scan tiếng Việt, 300 DPI | Tesseract, trên máy |
| `vie-fast` | chạy thử nhanh, 200 DPI | Tesseract, trên máy |
| `eng-quality` | sách scan tiếng Anh | Tesseract, trên máy |
| `math-local` | tài liệu có công thức, không cần mạng / API key | Pix2Text MFD + MFR (ONNX) + Tesseract, trên máy |
| `math-claude` | tài liệu có công thức (luận án, giáo trình kỹ thuật), tiếng Việt và/hoặc Anh | Claude vision, qua API |

Tạo profile mới bằng cách copy một file rồi sửa; dùng `--profile ten-profile` hoặc `--profile D:\path\x.toml`. Các tham số dòng lệnh `--engine --mode --lang --dpi --vision-model --vision-effort --llm-model --formats` ghi đè profile. `--lang` nhận `vie`, `eng` hoặc `vie+eng`.

## Tài liệu có công thức, chạy trên máy (engine `math`)

```bat
ocr run "D:\luan-an.pdf" --profile math-local --pages 1-5
ocr run "D:\luan-an.pdf" --profile math-local --lang eng        :: tài liệu tiếng Anh (vie+eng nếu lẫn cả hai)
```

Mỗi trang đi qua 4 bước (`stages/mathocr.py`):

1. **Phát hiện công thức**: Pix2Text MFD 1.5 (YOLO11m, ONNX) tìm khung công thức, phân biệt công thức trong dòng / đứng riêng.
2. **Đọc công thức**: Pix2Text MFR 1.5 (TrOCR, ONNX) đọc từng khung ra LaTeX, rồi chuẩn hóa khoảng trắng như pix2tex (`1 3 5` → `135`, `\operatorname{sin}` → `\sin`).
3. **Đọc chữ**: tô trắng các khung công thức, Tesseract (vie / eng / vie+eng) đọc phần còn lại.
4. **Ghép**: chữ và công thức trong dòng cùng độ cao thành một dòng, xếp trái → phải; công thức đứng riêng thành dòng `$$...$$`. Sau đó cleanup như bình thường (tách chữ dính, bỏ header, nối đoạn), không đụng vào phần `$...$`.

Ghi chú:

- Model ở `tools\models` (~200 MB). `formula_precision = "int8"` (mặc định, bản lượng tử hóa, nhanh hơn ~1,7 lần) hoặc `"fp32"`; thử trên 35 công thức, 29 cho kết quả giống hệt nhau, phần còn lại không bên nào hơn hẳn.
- Tốc độ trên máy này (Pentium 4415Y, không có AVX): khoảng 3-4 giây cho mỗi công thức + ~10 giây Tesseract. Trang 35 công thức ≈ 1,5-2 phút; trang luận án thường ít công thức hơn. Nên chạy qua đêm, dừng lúc nào cũng được (`ocr resume`).
- Chất lượng kém hơn Claude: công thức nhiều tầng, ma trận, chữ viết tay dễ sai; bố cục nhiều cột có thể bị trộn dòng. Kiểm tra bằng cách mở `document.md` trong trình xem Markdown có hỗ trợ LaTeX (VS Code, Typora, Obsidian).
- Giấy phép: model Pix2Text ghi MIT trên Hugging Face, nhưng metadata của file MFD ghi AGPL-3.0 (Ultralytics). Dùng cá nhân không sao; nếu phân phối lại thì cần xem kỹ.

## Tài liệu có công thức, bằng gói Claude Pro/Max (engine `claude-code`)

Giống engine `claude` nhưng gọi Claude Code (`claude -p`) đang đăng nhập, nên tính vào hạn mức gói Pro/Max thay vì cần API key. Tự tìm `claude` trong PATH hoặc bản đi kèm extension VS Code (đặt `claude_cli` trong profile nếu ở chỗ khác).

```bat
ocr run "D:\luan-an.pdf" --profile math-max --pages 1-5
ocr run "D:\luan-an.pdf" --profile math-max                     :: cả cuốn
```

- Mỗi trang ~10-20 giây, chạy 2 trang cùng lúc; ảnh trang lưu ở `jobs\<job>\images\`.
- Claude Code chỉ được dùng công cụ Read, trong thư mục ảnh đó; prompt hệ thống được thay hẳn bằng prompt chép trang.
- Hết hạn mức giữa chừng thì các trang lỗi được ghi log; đợi rồi chạy `ocr resume`.

## Tài liệu có công thức, qua API (engine `claude`)

Tesseract không đọc được công thức. Engine `claude` gửi ảnh từng trang lên Anthropic API và nhận lại Markdown: công thức dạng LaTeX (`$...$`, `$$...$$` kèm `\tag{số}`), bảng dạng Markdown, hình thay bằng `[Hình: chú thích]`, giữ nguyên tiếng Việt / tiếng Anh như bản gốc.

```bat
set ANTHROPIC_API_KEY=sk-ant-...
ocr run "D:\luan-an.pdf" --profile math-claude --pages 1-5      :: thử 5 trang trước
ocr run "D:\luan-an.pdf" --profile math-claude                  :: cả cuốn, tự bỏ qua trang đã xong
ocr run "D:\luan-an.pdf" --profile math-claude --lang eng       :: tài liệu chỉ có tiếng Anh
```

- **Dữ liệu rời khỏi máy:** ảnh trang được gửi lên Anthropic. Chỉ dùng với tài liệu được phép chia sẻ.
- **Chi phí** (model mặc định `claude-opus-5-5`, $4 / $20 cho mỗi 1 triệu token vào / ra): khoảng 3-5 nghìn token vào và 1-3 nghìn token ra mỗi trang (tùy mật độ chữ/công thức) → cỡ $0,03-0,08 / trang. Tổng token thực tế in ở cuối mỗi lần chạy và lưu trong `pages\NNNN.json`.
- Rẻ hơn: `--vision-effort low`, hoặc `--vision-model claude-sonnet-5-5` ($2 / $10).
- Nếu model từ chối một trang vì lý do an toàn, API tự chạy lại trang đó trên model dự phòng (`fallbacks: "default"`).
- Trang lỗi (mạng, giới hạn tốc độ…) được bỏ qua và ghi log; `ocr resume` sẽ thử lại riêng các trang đó.
- Bước cleanup không đụng vào trang do Claude đọc (chỉ chuẩn hóa Unicode), vì các luật theo dòng sẽ làm hỏng khối `$$` và bảng.
- SDK `anthropic` nằm trong `tools\site-packages` (cài cho Python 3.12 portable).

## LLM (tùy chọn)

1. Chạy `ollama-local.cmd` (model lưu ở `tools\ollama-models`), tải model: `tools\ollama-cpu\ollama.exe pull <model>`.
2. `ocr run abc.pdf --llm-model <model>`

API từ xa cần HTTPS và cờ `--llm-allow-remote`; key đặt trong biến môi trường `OCR_LLM_API_KEY`. Trang nào LLM lỗi thì export dùng bản clean, `ocr resume` sẽ thử lại.
