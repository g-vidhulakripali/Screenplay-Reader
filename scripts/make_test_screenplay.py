"""Regenerate the synthetic test screenplay:  python scripts/make_test_screenplay.py [out.pdf]"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.synthetic_screenplay import build_pdf  # noqa: E402

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "assets" / "sample_screenplay.pdf")
    build_pdf(out)
    print(f"Wrote {out}")
