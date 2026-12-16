"""Stage 1: validate the PDF and open (or create) its job folder."""
import shutil

import pymupdf

from ..job import KINDS, Job, now, sha256_file, slug


def _fingerprint(settings, stage):
    if stage == "llm":
        return {key: settings["llm"][key] for key in ("endpoint", "model")}
    return settings[stage]


def _invalidate(job, settings, log):
    # Settings that change a stage make its results and every later stage's results stale.
    # OCR results are expensive, so they are only discarded on an explicit --fresh.
    old_ocr, new_ocr = job.settings["ocr"], settings["ocr"]
    if old_ocr != new_ocr and job.processed_pages():
        changes = ", ".join(f"{key} {old_ocr.get(key)} -> {new_ocr[key]}" for key in new_ocr if old_ocr.get(key) != new_ocr[key])
        raise ValueError(f"This PDF already has {len(job.processed_pages())} OCR page(s) made with other settings "
                         f"({changes}). Add --fresh to redo them, or use `ocr resume {job.dir}` to keep the old settings.")
    for index, stage in enumerate(("ocr", "cleanup", "llm")):
        if _fingerprint(job.settings, stage) != _fingerprint(settings, stage):
            job.clear(KINDS[index:])
            log.info(f"Settings for '{stage}' changed: cleared saved {', '.join(KINDS[index:])} pages.")
            break


def open_job(pdf, jobs_root, settings, log, fresh=False):
    pdf = pdf.resolve()
    with pymupdf.open(pdf) as document:
        if not document.is_pdf or document.needs_pass:
            raise ValueError("Input must be an unlocked PDF.")
        total = len(document)
    digest = sha256_file(pdf)
    directory = jobs_root / f"{slug(pdf.stem)}_{digest[:8]}"
    if fresh and (directory / "job.json").is_file():
        shutil.rmtree(directory)
        log.info(f"Removed previous job: {directory}")
    if (directory / "job.json").is_file():
        job = Job(directory)
        log.info(f"Resuming job: {directory}")
        _invalidate(job, settings, log)
        job.state.update(source=str(pdf), settings=settings)
        job.save()
        return job
    log.info(f"New job: {directory}")
    return Job.create(directory, {
        "source": str(pdf), "sha256": digest, "pages": total,
        "created": now(), "updated": now(), "settings": settings, "stages": {},
    })


def check_source(job):
    if not job.source.is_file():
        raise ValueError(f"Source PDF not found: {job.source}. Run `ocr run <pdf>` with its new location.")
    if sha256_file(job.source) != job.state["sha256"]:
        raise ValueError(f"Source PDF has changed since this job was created: {job.source}")
