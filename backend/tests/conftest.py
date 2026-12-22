import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "samples"))


@pytest.fixture(scope="session")
def samples(tmp_path_factory) -> dict[str, Path]:
    """Freshly generated sample documents (+ the Chrome-printed report.pdf from samples/files)."""
    from make_samples import build_all

    out = tmp_path_factory.mktemp("samples")
    paths = build_all(out)
    pdf = ROOT / "samples" / "files" / "report.pdf"
    if pdf.exists():
        shutil.copy(pdf, out / "report.pdf")
        paths["pdf"] = out / "report.pdf"
    return paths


@pytest.fixture(scope="session")
def md():
    from app.conv import build_markitdown

    return build_markitdown()
