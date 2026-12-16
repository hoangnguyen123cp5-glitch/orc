import copy
import os
from pathlib import Path
import re
import tomllib


ROOT = Path(__file__).resolve().parent.parent
TOOLS = Path(os.environ.get("OCRPDF_TOOLS") or ROOT / "tools")
PROFILES = ROOT / "profiles"
JOBS = ROOT / "jobs"
DEFAULT_PROFILE = "vie-quality"
MODES = ("auto", "force", "text-only")
ENGINES = ("tesseract", "math", "claude", "claude-code")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
FORMATS = ("txt", "md", "json")

DEFAULTS = {
    "ocr": {"engine": "tesseract", "mode": "auto", "lang": "vie", "dpi": 300, "models": "tessdata",
            "formula_precision": "int8", "vision_model": "claude-opus-5-5", "vision_effort": "medium",
            "claude_cli": ""},
    "cleanup": {"strip_headers": True, "fix_spacing": True, "join_lines": True},
    "llm": {"enabled": False, "endpoint": "http://127.0.0.1:11434/v1/chat/completions", "model": ""},
    "export": {"formats": ["txt", "md", "json"]},
}


def profile_names():
    return sorted(path.stem for path in PROFILES.glob("*.toml"))


def load_profile(name):
    path = Path(name) if name.endswith(".toml") else PROFILES / f"{name}.toml"
    if not path.is_file():
        raise ValueError(f"Profile not found: {path}. Available: {', '.join(profile_names())}")
    with path.open("rb") as file:
        data = tomllib.load(file)
    settings = copy.deepcopy(DEFAULTS)
    for section, values in data.items():
        if section not in settings or not isinstance(values, dict):
            raise ValueError(f"Unknown profile section [{section}] in {path}")
        unknown = set(values) - set(settings[section])
        if unknown:
            raise ValueError(f"Unknown key(s) {', '.join(sorted(unknown))} in [{section}] of {path}")
        settings[section].update(values)
    return settings


def tessdata_dir(ocr):
    models = Path(ocr["models"])
    return models if models.is_absolute() else TOOLS / models


def validate(settings):
    ocr = settings["ocr"]
    if ocr["engine"] not in ENGINES:
        raise ValueError(f"OCR engine must be one of: {', '.join(ENGINES)}")
    if ocr["formula_precision"] not in ("int8", "fp32"):
        raise ValueError("formula_precision must be int8 or fp32.")
    if ocr["engine"] in ("claude", "claude-code") and ocr["vision_effort"] not in EFFORTS:
        raise ValueError(f"vision_effort must be one of: {', '.join(EFFORTS)}")
    if ocr["mode"] not in MODES:
        raise ValueError(f"OCR mode must be one of: {', '.join(MODES)}")
    if not isinstance(ocr["dpi"], int) or not 72 <= ocr["dpi"] <= 600:
        raise ValueError("DPI must be between 72 and 600.")
    if not re.fullmatch(r"[a-zA-Z0-9_]+(?:\+[a-zA-Z0-9_]+)*", ocr["lang"]):
        raise ValueError("Invalid language code. Use e.g. vie or vie+eng.")
    formats = settings["export"]["formats"]
    if not formats or set(formats) - set(FORMATS):
        raise ValueError(f"Export formats must be chosen from: {', '.join(FORMATS)}")
    llm = settings["llm"]
    if llm["enabled"] and not (llm["endpoint"] and llm["model"]):
        raise ValueError("LLM correction needs both an endpoint and a model ID.")
