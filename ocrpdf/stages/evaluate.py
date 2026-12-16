"""Optional: character error rate (CER) of each stage against a hand-typed reference -> output/eval.json

The reference uses the same page markers as the exports: "## Trang N/..." or "--- Trang N/... ---".
"""
import json
import re
import unicodedata

from ..job import KINDS, write_atomic


PAGE_MARKER = re.compile(r"^(?:## Trang|--- Trang) (\d+)(?:/\d+)?(?: ---)?[ \t]*$", re.M)


def parse_reference(text):
    parts = PAGE_MARKER.split(text)
    return {int(number): body.strip().removeprefix("```\n").removesuffix("\n```")
            for number, body in zip(parts[1::2], parts[2::2])}


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        next_row = [i]
        for j, y in enumerate(b, 1):
            next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = next_row
    return row[-1]


def run(job, reference, log):
    gold_pages = parse_reference(reference.read_text(encoding="utf-8-sig"))
    if not gold_pages:
        raise ValueError(f"No page markers found in {reference}")
    results = []
    for number, gold in sorted(gold_pages.items()):
        gold = normalize(gold)
        row = {"page": number}
        for kind in KINDS:
            text = job.read_page(number, kind)
            if text is not None:
                row[kind] = round(distance(gold, normalize(text)) / max(1, len(gold)), 4)
        results.append(row)
        log.info(f"page {number}: " + ("  ".join(f"{kind} CER {row[kind]:.2%}" for kind in KINDS if kind in row)
                                       or "not processed"))
    path = job.output_dir / "eval.json"
    write_atomic(path, json.dumps({"reference": str(reference.resolve()), "pages": results}, indent=2))
    log.info(f"Evaluation: {path}")
