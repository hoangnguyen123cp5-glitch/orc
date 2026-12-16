from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unicodedata


# Per-page results, in pipeline order: pages/0001.raw.txt -> 0001.clean.txt -> 0001.llm.txt
KINDS = ("raw", "clean", "llm")


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                     dir=path.parent, prefix=".", suffix=".tmp") as file:
        file.write(text)
    Path(file.name).replace(path)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def text_hash(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def slug(name):
    name = name.replace("đ", "d").replace("Đ", "D")
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:40].strip("-") or "document"


def now():
    return datetime.now().isoformat(timespec="seconds")


class Job:
    def __init__(self, directory):
        self.dir = Path(directory)
        manifest = self.dir / "job.json"
        if not manifest.is_file():
            raise ValueError(f"Not a job folder (missing job.json): {self.dir}")
        self.state = json.loads(manifest.read_text(encoding="utf-8"))

    @classmethod
    def create(cls, directory, state):
        write_atomic(Path(directory) / "job.json", json.dumps(state, ensure_ascii=False, indent=2))
        return cls(directory)

    @property
    def settings(self):
        return self.state["settings"]

    @property
    def source(self):
        return Path(self.state["source"])

    @property
    def total(self):
        return self.state["pages"]

    @property
    def pages_dir(self):
        return self.dir / "pages"

    @property
    def output_dir(self):
        return self.dir / "output"

    @property
    def log_path(self):
        return self.dir / "logs" / "run.log"

    def save(self):
        self.state["updated"] = now()
        write_atomic(self.dir / "job.json", json.dumps(self.state, ensure_ascii=False, indent=2))

    def mark(self, stage, **info):
        self.state.setdefault("stages", {})[stage] = {"finished": now(), **info}
        self.save()

    def page_file(self, number, kind):
        return self.pages_dir / f"{number:04d}.{kind}.txt"

    def read_page(self, number, kind):
        path = self.page_file(number, kind)
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def write_page(self, number, kind, text):
        write_atomic(self.page_file(number, kind), text)

    def read_meta(self, number):
        path = self.pages_dir / f"{number:04d}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def write_meta(self, number, meta):
        write_atomic(self.pages_dir / f"{number:04d}.json", json.dumps(meta, ensure_ascii=False, indent=2))

    def processed_pages(self):
        return sorted(int(path.name[:4]) for path in self.pages_dir.glob("*.raw.txt"))

    def clear(self, kinds):
        for kind in kinds:
            for path in self.pages_dir.glob(f"*.{kind}.txt"):
                path.unlink()
