import argparse
import logging
import os
from pathlib import Path
import re
import sys

from . import pipeline
from .config import DEFAULT_PROFILE, EFFORTS, ENGINES, FORMATS, JOBS, MODES, load_profile, profile_names, validate
from .job import Job
from .stages import correct, evaluate, export, ingest


log = logging.getLogger("ocrpdf")


def select_pages(spec, total):
    if not spec:
        return list(range(1, total + 1))
    selected = set()
    for part in spec.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part.strip())
        if not match:
            raise ValueError("Use page numbers and ranges, for example 2,8-12,115.")
        start = int(match[1])
        stop = int(match[2] or start)
        if not 1 <= start <= stop <= total:
            raise ValueError(f"Page range {part!r} must be within 1-{total}.")
        selected.update(range(start, stop + 1))
    return sorted(selected)


def attach_log_file(job):
    job.log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(job.log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)


def formats(value):
    names = [name.strip().lower().lstrip(".") for name in value.split(",") if name.strip()]
    if not names or set(names) - set(FORMATS):
        raise argparse.ArgumentTypeError(f"choose from {', '.join(FORMATS)}")
    return names


def cmd_run(args):
    settings = load_profile(args.profile)
    for key in ("engine", "mode", "lang", "dpi", "vision_model", "vision_effort"):
        if getattr(args, key) is not None:
            settings["ocr"][key] = getattr(args, key)
    if args.llm_endpoint:
        settings["llm"]["endpoint"] = args.llm_endpoint
    if args.llm_model:
        settings["llm"].update(enabled=True, model=args.llm_model)
    if args.no_llm:
        settings["llm"]["enabled"] = False
    if args.formats:
        settings["export"]["formats"] = args.formats
    validate(settings)
    if settings["llm"]["enabled"]:
        correct.check_endpoint(settings["llm"]["endpoint"], args.llm_allow_remote)  # before touching saved results
    if args.out and args.out.resolve() == args.pdf.resolve():
        raise ValueError("The output must be different from the source PDF.")
    job = ingest.open_job(args.pdf, args.jobs_dir, settings, log, fresh=args.fresh)
    attach_log_file(job)
    pipeline.run(job, select_pages(args.pages, job.total), args.workers, log, args.llm_allow_remote, args.out)


def cmd_resume(args):
    job = Job(args.job)
    attach_log_file(job)
    ingest.check_source(job)
    log.info(f"Resuming job: {job.dir}")
    pipeline.run(job, select_pages(args.pages, job.total), args.workers, log, args.llm_allow_remote, args.out)


def cmd_export(args):
    job = Job(args.job)
    attach_log_file(job)
    export.run(job, log, formats=args.formats, out=args.out)


def cmd_eval(args):
    job = Job(args.job)
    attach_log_file(job)
    evaluate.run(job, args.reference, log)


def cmd_list(args):
    jobs = sorted(path.parent for path in args.jobs_dir.glob("*/job.json"))
    if not jobs:
        print(f"No jobs in {args.jobs_dir}")
    for directory in jobs:
        job = Job(directory)
        llm = job.settings["llm"]
        print(f"{directory.name}  {len(job.processed_pages())}/{job.total} pages  "
              f"ocr={job.settings['ocr']['mode']}/{job.settings['ocr']['dpi']}dpi  "
              f"llm={llm['model'] if llm['enabled'] else 'off'}  {job.source.name}")


def main():
    parser = argparse.ArgumentParser(prog="ocr", description="OCR pipeline for scanned PDFs (Vietnamese by default).")
    commands = parser.add_subparsers(dest="command", required=True)
    default_workers = max(1, (os.cpu_count() or 2) - 1)

    def add_common(command):
        command.add_argument("--pages", help="1-based pages and ranges, e.g. 2,8-12,115 (default: all)")
        command.add_argument("--workers", type=int, default=default_workers,
                             help=f"Parallel OCR processes / API requests (default: {default_workers})")
        command.add_argument("--llm-allow-remote", action="store_true", help="Allow sending OCR text to a remote HTTPS endpoint")
        command.add_argument("--out", type=Path, help="Also write the result here (.txt, .md or .json)")

    run = commands.add_parser("run", help="Process a PDF (resumes automatically if it was processed before)")
    run.add_argument("pdf", type=Path)
    run.add_argument("--profile", default=DEFAULT_PROFILE, help=f"{', '.join(profile_names())} or a .toml path")
    run.add_argument("--engine", choices=ENGINES, help="tesseract (local) or claude (vision API, reads formulas)")
    run.add_argument("--mode", choices=MODES, help="auto: use the text layer when present; force: always OCR")
    run.add_argument("--lang", help="Document language: vie, eng or vie+eng")
    run.add_argument("--vision-model", help="Claude model ID for --engine claude")
    run.add_argument("--vision-effort", choices=EFFORTS, help="Reasoning effort for --engine claude")
    run.add_argument("--dpi", type=int, help="Render resolution for OCR")
    run.add_argument("--llm-endpoint", help="Chat Completions URL. Bearer key: OCR_LLM_API_KEY")
    run.add_argument("--llm-model", help="Enable LLM correction with this model ID")
    run.add_argument("--no-llm", action="store_true", help="Disable LLM correction from the profile")
    run.add_argument("--formats", type=formats, help="Comma-separated: txt,md,json")
    run.add_argument("--jobs-dir", type=Path, default=JOBS)
    run.add_argument("--fresh", action="store_true", help="Discard any previous results for this PDF")
    add_common(run)
    run.set_defaults(handler=cmd_run)

    resume = commands.add_parser("resume", help="Continue an interrupted job with its saved settings")
    resume.add_argument("job", type=Path)
    add_common(resume)
    resume.set_defaults(handler=cmd_resume)

    export_cmd = commands.add_parser("export", help="Rebuild output files from saved pages")
    export_cmd.add_argument("job", type=Path)
    export_cmd.add_argument("--formats", type=formats)
    export_cmd.add_argument("--out", type=Path)
    export_cmd.set_defaults(handler=cmd_export)

    eval_cmd = commands.add_parser("eval", help="Character error rate against a hand-typed reference")
    eval_cmd.add_argument("job", type=Path)
    eval_cmd.add_argument("--reference", type=Path, required=True)
    eval_cmd.set_defaults(handler=cmd_eval)

    list_cmd = commands.add_parser("list", help="Show saved jobs")
    list_cmd.add_argument("--jobs-dir", type=Path, default=JOBS)
    list_cmd.set_defaults(handler=cmd_list)

    args = parser.parse_args()
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(console)
    log.setLevel(logging.INFO)
    if getattr(args, "workers", 1) < 1:
        parser.error("--workers must be at least 1.")
    try:
        args.handler(args)
    except (OSError, RuntimeError, ValueError) as error:
        log.error(f"OCR error: {error}")
        sys.exit(1)
