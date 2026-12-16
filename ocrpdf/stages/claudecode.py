"""Stage 2, engine "claude-code": like engine "claude", but through the Claude Code CLI (`claude -p`),
so it runs on the user's Claude subscription (e.g. Max) instead of an API key.

Each page is rendered to images\\NNNN.png in the job folder; the CLI gets our transcription prompt as
its whole system prompt and only the Read tool, limited to that folder.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

import pymupdf

from .vision import MAX_EDGE, SYSTEM_PROMPT, _language


def find_cli(configured):
    if configured:
        return configured
    found = shutil.which("claude")
    if found:
        return found
    # The VS Code extension ships its own copy.
    extensions = Path.home() / ".vscode" / "extensions"
    copies = sorted(extensions.glob("anthropic.claude-code-*/resources/native-binary/claude.exe"),
                    key=lambda path: path.stat().st_mtime)
    if copies:
        return str(copies[-1])
    raise ValueError("Claude Code CLI not found: install it, or set claude_cli in the profile.")


def _render(page, dpi, path):
    zoom = min(dpi / 72, MAX_EDGE / max(page.rect.width, page.rect.height))
    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY).save(path)


def _transcribe(cli, ocr, number, image):
    started = time.perf_counter()
    command = [cli, "-p", f"Transcribe the scanned page image at {image}. Use the Read tool to view it, "
                          "then output only the Markdown of the page.",
               "--system-prompt", SYSTEM_PROMPT.format(language=_language(ocr["lang"])),
               "--tools", "Read", "--allowedTools", "Read", "--add-dir", str(image.parent),
               "--strict-mcp-config", "--no-session-persistence", "--output-format", "json",
               "--model", ocr["vision_model"], "--effort", ocr["vision_effort"]]
    process = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=900,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        reply = json.loads(process.stdout)
    except json.JSONDecodeError:
        raise ValueError((process.stderr or process.stdout or f"exit code {process.returncode}").strip()[:300]) from None
    if reply.get("is_error") or reply.get("subtype") != "success":
        raise ValueError(str(reply.get("result") or reply.get("subtype"))[:300])
    usage = reply.get("usage", {})
    text = reply["result"].strip()
    return text, {"page": number, "source": "vision", "engine": "claude-code", "lang": ocr["lang"],
                  "model": ocr["vision_model"], "output_tokens": usage.get("output_tokens", 0),
                  "chars": len(text), "seconds": round(time.perf_counter() - started, 2)}


def run(job, todo, workers, log):
    ocr = job.settings["ocr"]
    cli = find_cli(ocr["claude_cli"])
    images = job.dir / "images"
    images.mkdir(exist_ok=True)
    workers = min(workers, 2)  # stay well inside the subscription's rate limits
    log.info(f"Claude Code OCR: {len(todo)} page(s) with {ocr['vision_model']} (effort {ocr['vision_effort']}) "
             f"via {cli}, {workers} at a time")
    failed, done = [], 0
    with pymupdf.open(job.source) as document, ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(todo), workers * 2):
            chunk = todo[start:start + workers * 2]
            futures = []
            for number in chunk:
                image = images / f"{number:04d}.png"
                if not image.is_file():
                    _render(document[number - 1], ocr["dpi"], image)
                futures.append(pool.submit(_transcribe, cli, ocr, number, image))
            for number, future in zip(chunk, futures):
                done += 1
                try:
                    text, meta = future.result()
                except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                    log.warning(f"Claude Code failed on page {number}: {error}")
                    failed.append(number)
                    continue
                job.write_page(number, "raw", text)
                job.write_meta(number, meta)
                log.info(f"Claude Code {done}/{len(todo)} (page {number}, {meta['output_tokens']} output tokens, {meta['seconds']}s)")
    if failed:
        log.warning(f"Claude Code failed on page(s) {', '.join(map(str, failed))} "
                    "(often a usage limit: wait, then run `ocr resume`).")
