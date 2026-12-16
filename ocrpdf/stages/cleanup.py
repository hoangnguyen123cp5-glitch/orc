"""Stage 3: tidy raw OCR -> pages/NNNN.clean.txt

Unicode NFC, split words Tesseract glued together ("cổđại" -> "cổ đại"), drop page numbers,
running headers/footers and noise-only lines, and optionally rejoin wrapped lines into
paragraphs. Re-run on every page each time, because running headers are detected across
the whole document.
"""
from collections import Counter
import re
import unicodedata


EDGE_LINES = 2
PAGE_NUMBER = re.compile(r"[\W_]*\d{1,4}[\W_]*")
LIST_START = re.compile(r"(?:[-–—•+*]\s|\d{1,3}(?:\.\d{1,3})*[.)]\s|[a-zđA-ZĐ][.)]\s|[IVXLC]{1,6}[.)-]\s"
                        r"|Chương\b|CHƯƠNG\b|Ví dụ\b|Định lý\b|Định nghĩa\b|Bài\b|Hình\b|Bảng\b)")

TONE_MARKS = {"̀", "́", "̃", "̉", "̣"}
SYLLABLE = re.compile(
    r"(?:ngh|ng|gh|gi|kh|nh|ph|qu|th|tr|ch|[bcdđghklmnprstvx])?"
    r"(?:oai|oay|oeo|uây|uôi|uya|uyê|uyu|ươi|ươu|iêu|yêu"
    r"|ai|ao|au|ay|âu|ây|eo|êu|ia|iê|yê|iu|oa|oă|oe|oi|ôi|ơi|ua|uâ|ue|uê|ui|uô|uơ|uy|ưa|ưi|ươ|ưu"
    r"|[aăâeêioôơuưy])"
    r"(?:ch|ng|nh|[cmnpt])?"
)
FINALS = ("ng", "nh", "ch", "c", "m", "n", "p", "t")
VOWEL_WORDS = {"ý", "ấy", "ở", "ích", "ít", "ông", "ơn", "ước", "ưu", "ứng", "ảnh", "ổn", "ăn", "ấn", "án",
               "ác", "âm", "ẩn", "ánh", "ổ", "ủy", "ủng", "ẩm", "ảo", "ẩu"}


def _toneless(word):
    return unicodedata.normalize("NFC", "".join(
        char for char in unicodedata.normalize("NFD", word.lower()) if char not in TONE_MARKS))


def _has_tone(char):
    return any(mark in TONE_MARKS for mark in unicodedata.normalize("NFD", char))


def _is_syllable(word):
    base = _toneless(word)
    if SYLLABLE.fullmatch(base) is None:
        return False
    # Syllables ending in a stop (c, ch, p, t) only take the sắc or nặng tone: "các", never "cảc".
    marks = set(unicodedata.normalize("NFD", word)) & TONE_MARKS
    return not (base.endswith(("c", "ch", "p", "t")) and marks - {"́", "̣"})


def _split_glued(word):
    # Tesseract drops the space after a toned syllable, so cut right after the toned vowel
    # ("cổđại"), or after its final consonant when a common vowel-initial word follows ("hàmý").
    for index in range(1, len(word)):
        if not _has_tone(word[index - 1]):
            continue
        cuts = [(index + len(final), True) for final in FINALS if word[index:index + len(final)].lower() == final]
        for cut, needs_vowel_word in cuts + [(index, False)]:
            left, rest = word[:cut], word[cut:]
            if not rest or not _is_syllable(left):
                continue
            parts = [rest] if _is_syllable(rest) else _split_glued(rest)
            if parts and (not needs_vowel_word or parts[0].lower() in VOWEL_WORDS):
                return [left, *parts]
    return None


def _repair(word):
    if _is_syllable(word):
        return word
    for index in range(1, len(word)):
        if word[index - 1].islower() and _has_tone(word[index - 1]) and word[index].isupper():
            return _repair(word[:index]) + " " + _repair(word[index:])  # "thếkỷXV"
    parts = _split_glued(word)
    return " ".join(parts) if parts else word


def fix_spacing(line):
    return re.sub(r"[^\W\d_]+", lambda match: _repair(match[0]), line)


def _lines(text):
    # Keep the leading spaces: Tesseract's layout indent marks where paragraphs start.
    return [re.sub(r"(?<=\S)\s+", " ", unicodedata.normalize("NFC", line)).rstrip() for line in text.splitlines()]


def _indent(line):
    return len(line) - len(line.lstrip())


def _edges(lines):
    filled = [index for index, line in enumerate(lines) if line]
    return sorted(set(filled[:EDGE_LINES] + filled[-EDGE_LINES:]))


def _key(line):
    return re.sub(r"[\W\d_]+", "", line.lower())


def running_lines(pages):
    counts = Counter()
    for lines in pages.values():
        counts.update({_key(lines[index]) for index in _edges(lines)})
    threshold = max(3, 0.03 * len(pages))
    return {key for key, count in counts.items() if len(key) >= 4 and count >= threshold}


def join_lines(lines):
    filled = [line for line in lines if line]
    if len(filled) < 5:
        return "\n".join(line.strip() for line in filled)
    width = sorted(len(line.strip()) for line in filled)[int(len(filled) * 0.8)]
    margin = Counter(map(_indent, filled)).most_common(1)[0][0]
    paragraphs, previous = [], ""
    for line in lines:
        text = line.strip()
        if not text:
            pass
        elif (paragraphs and previous and len(previous) >= 0.75 * width and _indent(line) <= margin + 1
              and not LIST_START.match(text) and not previous.isupper() and not text.isupper()
              and not text.startswith("$$") and not previous.startswith("$$")):
            paragraphs[-1] += ("" if re.search(r"\w-$", previous) else " ") + text
        else:
            paragraphs.append(text)
        previous = text
    return "\n\n".join(paragraphs)


def clean_page(lines, running, options):
    lines = list(lines)
    if options["strip_headers"]:
        for index in _edges(lines):
            if PAGE_NUMBER.fullmatch(lines[index].strip()) or _key(lines[index]) in running:
                lines[index] = ""
    # Specks and scan borders come out as lines like "z ˆ + x": no word of two or more characters.
    # Lines holding formulas from the "math" engine ($...$, $$...$$) are always kept.
    lines = [line if "$" in line or re.search(r"\w\w", line) else "" for line in lines]
    if options["fix_spacing"]:
        lines = [fix_spacing(line) for line in lines]
    if options["join_lines"]:
        return join_lines(lines)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(line.strip() for line in lines)).strip()


def run(job, log):
    options = job.settings["cleanup"]
    numbers = job.processed_pages()
    # Vision output is already clean Markdown + LaTeX; line rules would break $$ blocks and tables.
    vision = {number for number in numbers if job.read_meta(number).get("source") == "vision"}
    pages = {number: _lines(job.read_page(number, "raw")) for number in numbers if number not in vision}
    running = running_lines(pages) if options["strip_headers"] else set()
    changed = 0
    for number in numbers:
        if number in vision:
            text = unicodedata.normalize("NFC", job.read_page(number, "raw"))
        else:
            text = clean_page(pages[number], running, options)
        if job.read_page(number, "clean") != text:
            job.write_page(number, "clean", text)
            changed += 1
    log.info(f"Cleanup: {len(numbers)} page(s), {changed} updated, {len(running)} running header/footer pattern(s) removed.")
    job.mark("cleanup", pages=len(numbers), running_headers=sorted(running))
