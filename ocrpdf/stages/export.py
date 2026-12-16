"""Stage 5: assemble the best text of every processed page -> output/document.{txt,md,json}"""
import json
from pathlib import Path

from ..config import FORMATS
from ..job import text_hash, write_atomic


def page_text(job, number):
    if job.settings["llm"]["enabled"]:
        clean = job.read_page(number, "clean")
        llm = job.read_page(number, "llm")
        if clean is not None and llm is not None and job.read_meta(number).get("llm_input") == text_hash(clean):
            return llm, "llm"
    for kind in ("clean", "raw"):
        text = job.read_page(number, kind)
        if text is not None:
            return text, kind


def render(fmt, job, pages):
    total = job.total
    if fmt == "txt":
        return "".join(f"--- Trang {number}/{total} ---\n\n{text}\n\n" for number, text, _ in pages)
    if fmt == "md":
        return "".join(f"## Trang {number}/{total}\n\n{text}\n\n" for number, text, _ in pages)
    return json.dumps({
        "source": job.state["source"], "sha256": job.state["sha256"], "pages_total": total,
        "settings": job.settings,
        "pages": [{**job.read_meta(number), "page": number, "stage": stage, "text": text} for number, text, stage in pages],
    }, ensure_ascii=False, indent=2)


def run(job, log, formats=None, out=None):
    pages = [(number, *page_text(job, number)) for number in job.processed_pages()]
    written = []
    for fmt in formats or job.settings["export"]["formats"]:
        path = job.output_dir / f"document.{fmt}"
        write_atomic(path, render(fmt, job, pages))
        written.append(path)
    if out:
        out = Path(out)
        fmt = out.suffix.lower().lstrip(".")
        if fmt not in FORMATS:
            raise ValueError(f"--out must end in one of: {', '.join('.' + name for name in FORMATS)}")
        write_atomic(out, render(fmt, job, pages))
        written.append(out.resolve())
    stages = sorted({stage for _, _, stage in pages})
    log.info(f"Export: {len(pages)} page(s) from {'/'.join(stages) or '-'} text")
    for path in written:
        log.info(f"  {path}")
    job.mark("export", files=[str(path) for path in written])
    return written
