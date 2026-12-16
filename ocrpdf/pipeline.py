"""ingest -> ocr -> cleanup -> correct (optional) -> export

Every stage reads and writes files in the job folder, so an interrupted run resumes
where it stopped and any later stage can be re-run without redoing the earlier ones.
"""
from .stages import cleanup, correct, export, ocr


def run(job, pages, workers, log, allow_remote=False, out=None):
    llm = job.settings["llm"]
    if llm["enabled"]:
        correct.check_endpoint(llm["endpoint"], allow_remote)  # fail before spending time on OCR
    ocr.run(job, pages, workers, log)
    cleanup.run(job, log)
    if llm["enabled"]:
        correct.run(job, pages, allow_remote, log)
    return export.run(job, log, out=out)
