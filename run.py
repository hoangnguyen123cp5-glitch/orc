import sys
from pathlib import Path

# The portable Python (tools\python) ignores the script folder, so add it explicitly,
# plus tools\site-packages (the anthropic SDK for the "claude" engine).
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "tools" / "site-packages"))

from ocrpdf.cli import main  # noqa: E402


if __name__ == "__main__":
    main()
