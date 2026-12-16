"""Stage 2, engine "math": local OCR for pages with formulas, no network needed.

1. Pix2Text MFD 1.5 (YOLO, ONNX) finds formula boxes: inline ("embedding") or display ("isolated").
2. Pix2Text MFR 1.5 (TrOCR, ONNX) reads each box as LaTeX.
3. Formula boxes are painted white and Tesseract reads the remaining text (vie / eng / vie+eng).
4. Words and inline formulas are merged line by line; display formulas become $$...$$ lines.

Models live in tools\\models (MIT on Hugging Face; the MFD export metadata names Ultralytics' AGPL-3.0).
"""
import re

import numpy as np
import onnxruntime as ort
import pymupdf
from tokenizers import Tokenizer

from ..config import TOOLS


MODELS = TOOLS / "models"
MFD_SIZE = 768
MFD_SCORE = 0.35
MFD_IOU = 0.45
MFR_SIZE = 384
MFR_BATCH = 8
MAX_TOKENS = 512
BOS, EOS = 1, 2
RENDER_DPI = 300


class FormulaModels:
    def __init__(self, threads, precision):
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        suffix = ".int8" if precision == "int8" else ""  # int8: dynamic quantization, ~1.6x faster on CPU
        paths = (MODELS / "pix2text-mfd-1.5" / "pix2text-mfd-1.5.onnx",
                 MODELS / "pix2text-mfr-1.5" / f"encoder_model{suffix}.onnx",
                 MODELS / "pix2text-mfr-1.5" / f"decoder_model{suffix}.onnx")
        for path in paths:
            if not path.is_file():
                raise ValueError(f"Missing formula model: {path}")
        self.detector, self.encoder, self.decoder = (
            ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"]) for path in paths)
        self.tokenizer = Tokenizer.from_file(str(MODELS / "pix2text-mfr-1.5" / "tokenizer.json"))

    def detect(self, page):
        """Formula boxes in page coordinates: [(rect, "inline" | "display")]."""
        zoom = MFD_SIZE / max(page.rect.width, page.rect.height)
        image = _pixels(page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False))
        height, width = image.shape[:2]
        padded = np.full((-(-height // 32) * 32, -(-width // 32) * 32, 3), 114, np.uint8)
        padded[:height, :width] = image
        tensor = padded.transpose(2, 0, 1)[None].astype(np.float32) / 255
        output = self.detector.run(None, {"images": tensor})[0][0].T  # (boxes, 4 + classes)
        scores = output[:, 4:].max(1)
        keep = scores >= MFD_SCORE
        output, scores = output[keep], scores[keep]
        kinds = output[:, 4:].argmax(1)
        centre_x, centre_y, box_w, box_h = output[:, :4].T
        boxes = np.stack([centre_x - box_w / 2, centre_y - box_h / 2, centre_x + box_w / 2, centre_y + box_h / 2], 1) / zoom
        found = []
        for index in _nms(boxes, scores):
            rect = pymupdf.Rect(*boxes[index]) & page.rect
            if not rect.is_empty:
                found.append((rect, "display" if kinds[index] == 1 else "inline"))
        return found

    def recognize(self, page, rects):
        """LaTeX for each rect, read in batches."""
        latex = []
        for start in range(0, len(rects), MFR_BATCH):
            batch = np.stack([self._crop(page, rect) for rect in rects[start:start + MFR_BATCH]])
            hidden = self.encoder.run(None, {"pixel_values": batch})[0]
            latex += self._decode(hidden)
        return latex

    def _crop(self, page, rect):
        zoom = RENDER_DPI / 72
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=rect + (-2, -2, 2, 2),
                                 colorspace=pymupdf.csRGB, alpha=False)
        image = _resize(_pixels(pixmap), MFR_SIZE, MFR_SIZE).astype(np.float32) / 255
        return ((image - 0.5) / 0.5).transpose(2, 0, 1)

    def _decode(self, hidden):
        # Greedy decoding; the exported decoder has no KV cache, so finished rows leave the batch.
        sequences = [[BOS] for _ in hidden]
        active = list(range(len(hidden)))
        for _ in range(MAX_TOKENS):
            ids = np.array([sequences[index] for index in active], np.int64)
            logits = self.decoder.run(None, {"input_ids": ids, "encoder_hidden_states": hidden[active]})[0][:, -1]
            for index, token in zip(active, logits.argmax(1).tolist()):
                sequences[index].append(token)
            active = [index for index in active if sequences[index][-1] != EOS]
            if not active:
                break
        return [normalize_latex(self.tokenizer.decode([t for t in row[1:] if t != EOS], skip_special_tokens=True))
                for row in sequences]


TEXT_COMMAND = re.compile(r"(\\(?:operatorname|mathrm|text|mathbf|mathit)\s?\*? {.*?})")
FUNCTIONS = "sin|cos|tan|cot|sec|csc|arcsin|arccos|arctan|sinh|cosh|tanh|log|ln|lg|exp|lim|max|min|sup|inf|det|deg|arg|dim|ker|gcd"


def normalize_latex(latex):
    """Drop the spaces the tokenizer puts between tokens ("1 3 5" -> "135"), as pix2tex's post_process does."""
    names = [command.replace(" ", "") for command in TEXT_COMMAND.findall(latex)]
    latex = TEXT_COMMAND.sub(lambda _: names.pop(0), latex)
    letter, other = r"[a-zA-Z]", r"[\W_^\d]"
    while True:
        previous = latex
        latex = re.sub(rf"(?!\\ )({other})\s+?({other})", r"\1\2", latex)
        latex = re.sub(rf"(?!\\ )({other})\s+?({letter})", r"\1\2", latex)
        latex = re.sub(rf"({letter})\s+?({other})", r"\1\2", latex)
        if latex == previous:
            break
    latex = re.sub(rf"\\operatorname\*?{{({FUNCTIONS})}}", r"\\\1 ", latex).replace(" }", "}")
    return latex.strip()


def _pixels(pixmap):
    return np.frombuffer(pixmap.samples, np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)[:, :, :3]


def _resize(image, width, height):
    # Bilinear resize, enough for the 384x384 MFR input (the model's own processor ignores aspect ratio).
    rows = np.linspace(0, image.shape[0] - 1, height)
    cols = np.linspace(0, image.shape[1] - 1, width)
    top, left = np.floor(rows).astype(int), np.floor(cols).astype(int)
    bottom, right = np.minimum(top + 1, image.shape[0] - 1), np.minimum(left + 1, image.shape[1] - 1)
    dy, dx = (rows - top)[:, None, None], (cols - left)[None, :, None]
    image = image.astype(np.float32)
    upper = image[top][:, left] * (1 - dx) + image[top][:, right] * dx
    lower = image[bottom][:, left] * (1 - dx) + image[bottom][:, right] * dx
    return upper * (1 - dy) + lower * dy


def _nms(boxes, scores):
    order, keep = scores.argsort()[::-1], []
    while order.size:
        best, order = order[0], order[1:]
        keep.append(best)
        x0 = np.maximum(boxes[best, 0], boxes[order, 0])
        y0 = np.maximum(boxes[best, 1], boxes[order, 1])
        x1 = np.minimum(boxes[best, 2], boxes[order, 2])
        y1 = np.minimum(boxes[best, 3], boxes[order, 3])
        overlap = np.clip(x1 - x0, 0, None) * np.clip(y1 - y0, 0, None)
        area = lambda b: (b[..., 2] - b[..., 0]) * (b[..., 3] - b[..., 1])
        order = order[overlap / (area(boxes[best]) + area(boxes[order]) - overlap + 1e-6) < MFD_IOU]
    return keep


def _text_words(document, number, formulas, ocr, tessdata):
    """Tesseract words of the page with formula boxes painted out: [(rect, word, block, line)]."""
    scratch = pymupdf.open()
    scratch.insert_pdf(document, from_page=number - 1, to_page=number - 1)
    page = scratch[0]
    for rect, _ in formulas:
        page.draw_rect(rect + (-1.5, -1.5, 1.5, 1.5), color=None, fill=(1, 1, 1), overlay=True)
    text_page = page.get_textpage_ocr(language=ocr["lang"], dpi=ocr["dpi"], full=True, tessdata=tessdata)
    words = [(pymupdf.Rect(w[:4]), w[4], w[5], w[6]) for w in page.get_text("words", textpage=text_page)]
    scratch.close()
    # Leftover edges of a painted-out formula come back as lone ".", ":" or "!"; drop them.
    near_formula = lambda rect: any((rect + (-3, -3, 3, 3)).intersects(formula) for formula, _ in formulas)
    return [word for word in words if any(char.isalnum() for char in word[1]) or not near_formula(word[0])]


def _inline(latex):
    # Sentence punctuation the model reads into the box belongs after it: "$x=1.$" -> "$x=1$."
    match = re.fullmatch(r"(.*?)\s*(\\[,;!]\s*)*([.,;:])?", latex)
    body, punctuation = match[1], match[3] or ""
    return f"${body}${punctuation}" if body else ""


def _assemble(words, formulas, latex):
    """Markdown lines, top to bottom: words and inline formulas that overlap vertically form one line,
    ordered left to right; display formulas get a $$...$$ line of their own."""
    items = [(rect, word) for rect, word, _, _ in words]
    displays = []
    for (rect, kind), tex in zip(formulas, latex):
        if tex and kind == "display":
            displays.append((rect, f"$${tex}$$"))
        elif tex and _inline(tex):
            items.append((rect, _inline(tex)))
    lines = []  # [top, bottom, [(rect, text)]]
    for rect, text in sorted(items, key=lambda item: (item[0].y0 + item[0].y1) / 2):
        centre = (rect.y0 + rect.y1) / 2
        line = next((line for line in reversed(lines) if line[0] <= centre <= line[1]), None)
        if line is None:
            lines.append([rect.y0, rect.y1, [(rect, text)]])
        else:
            line[2].append((rect, text))
            if text.startswith("$"):  # a tall formula must not swallow the lines above and below
                continue
            line[0], line[1] = min(line[0], rect.y0), max(line[1], rect.y1)
    rows = [(line[0], sorted(line[2], key=lambda item: item[0].x0), False) for line in lines]
    rows += [(rect.y0, [(rect, text)], True) for rect, text in displays]
    if not rows:
        return ""
    rows.sort(key=lambda row: row[0])
    lefts = sorted(row[1][0][0].x0 for row in rows if not row[2]) or [0]
    margin = lefts[len(lefts) // 5]
    char_width = np.median([r.width / max(1, len(t)) for _, row, _ in rows for r, t in row if not t.startswith("$")] or [5])
    output = []
    for _, row, display in rows:
        text = " ".join(text for _, text in row)
        if display:
            output += ["", text, ""]
        else:
            output.append(("    " if row[0][0].x0 - margin > 1.5 * char_width else "") + text)
    return "\n".join(output).strip("\n")


_models = None


def recognize_page(document, number, ocr, tessdata, threads):
    global _models
    if _models is None:
        _models = FormulaModels(threads, ocr["formula_precision"])
    page = document[number - 1]
    formulas = _models.detect(page)
    latex = _models.recognize(page, [rect for rect, _ in formulas])
    words = _text_words(document, number, formulas, ocr, tessdata)
    return _assemble(words, formulas, latex), sum(1 for tex in latex if tex)
