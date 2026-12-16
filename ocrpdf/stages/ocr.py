"""Stage 2: read each page's text layer, or OCR it with Tesseract -> pages/NNNN.raw.txt + NNNN.json

For formulas: engine = "math" reads them locally (stages/mathocr.py); engine = "claude" hands
every page image to stages/vision.py instead.
"""
from concurrent.futures import ProcessPoolExecutor
import os
import time

import pymupdf

from ..config import tessdata_dir


MIN_TEXT_LAYER = 20  # shorter text layers are treated as missing (typical of scans)
NOISE_WARNING = 0.08
PLAIN = set(" \n\t.,;:!?()[]{}\"'“”‘’-–—/%…*+=<>&§°")

_document = None


def _open(source):
    global _document
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    _document = pymupdf.open(source)


def _recognize(task):
    number, ocr, tessdata, threads = task
    started = time.perf_counter()
    page = _document[number - 1]
    text = "" if ocr["mode"] == "force" else page.get_text(sort=True).strip()
    meta = {"page": number, "source": "text"}
    if len(text) < MIN_TEXT_LAYER and ocr["mode"] != "text-only" and ocr["engine"] == "math":
        from . import mathocr  # numpy + onnxruntime from tools\site-packages
        text, formulas = mathocr.recognize_page(_document, number, ocr, tessdata, threads)
        meta.update(source="math", lang=ocr["lang"], dpi=ocr["dpi"], formulas=formulas)
    elif len(text) < MIN_TEXT_LAYER and ocr["mode"] != "text-only":
        text_page = page.get_textpage_ocr(language=ocr["lang"], dpi=ocr["dpi"], full=True, tessdata=tessdata)
        text = page.get_text(textpage=text_page, sort=True).strip()
        meta.update(source="ocr", lang=ocr["lang"], dpi=ocr["dpi"])
    noise = sum(not (char.isalnum() or char in PLAIN) for char in text)
    meta.update(chars=len(text), noise=round(noise / max(1, len(text)), 3),
                seconds=round(time.perf_counter() - started, 2))
    if not text:
        meta["source"] = "empty"
    return number, text, meta


def run(job, pages, workers, log):
    ocr = job.settings["ocr"]
    todo = [number for number in pages if not job.page_file(number, "raw").is_file()]
    if len(todo) < len(pages):
        log.info(f"OCR: {len(pages) - len(todo)} page(s) already done, skipped.")
    if not todo:
        return
    if ocr["engine"] in ("claude", "claude-code"):
        if ocr["engine"] == "claude":
            from . import vision as engine  # needs the anthropic SDK (tools\site-packages)
        else:
            from . import claudecode as engine  # runs on the Claude subscription via the CLI
        engine.run(job, todo, workers, log)
        job.mark("ocr", pages=len(job.processed_pages()))
        return
    tessdata = tessdata_dir(ocr)
    if ocr["mode"] != "text-only":
        for language in ocr["lang"].split("+"):
            if not (tessdata / f"{language}.traineddata").is_file():
                raise ValueError(f"Missing model: {tessdata / f'{language}.traineddata'}")
    workers = max(1, min(workers, len(todo)))
    threads = max(1, (os.cpu_count() or 2) // workers)  # ONNX threads per worker (engine "math")
    tasks = [(number, ocr, str(tessdata.resolve()), threads) for number in todo]
    log.info(f"OCR: {len(todo)} page(s), mode={ocr['mode']}, lang={ocr['lang']}, dpi={ocr['dpi']}, workers={workers}")
    pool = ProcessPoolExecutor(workers, initializer=_open, initargs=(str(job.source),)) if workers > 1 else None
    try:
        if pool:
            results = pool.map(_recognize, tasks)
        else:
            _open(str(job.source))
            results = map(_recognize, tasks)
        noisy = []
        for index, (number, text, meta) in enumerate(results, start=1):
            job.write_page(number, "raw", text)
            job.write_meta(number, meta)
            if meta["noise"] > NOISE_WARNING:
                noisy.append(number)
            log.info(f"OCR {index}/{len(todo)} (page {number}, {meta['source']}, {meta['seconds']}s)")
    finally:
        if pool:
            pool.shutdown(cancel_futures=True)
        elif _document is not None:
            _document.close()
    if noisy:
        log.warning(f"OCR: page(s) with many unusual characters, worth checking: {', '.join(map(str, noisy))}")
    job.mark("ocr", pages=len(job.processed_pages()))
