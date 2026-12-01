"""One-time setup: download everything the reader needs to run fully offline.

Usage (from the project root, inside the virtual environment):

    python scripts/setup_models.py            # download Kokoro + English G2P data
    python scripts/setup_models.py --check    # only report what is installed

Downloads (≈ 360 MB in total):
* Kokoro-82M v1.0 weights + config  (Apache-2.0)      -> models/kokoro/
* Kokoro English voice packs        (Apache-2.0)      -> models/kokoro/voices/
* spaCy ``en_core_web_sm`` pipeline (MIT)             -> site-packages (used by misaki G2P)

After this script succeeds the application never touches the network.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from screenplay_reader.app.paths import models_dir  # noqa: E402

REPO_ID = "hexgrad/Kokoro-82M"
MODEL_FILES = ["config.json", "kokoro-v1_0.pth"]
ENGLISH_VOICES = [
    "af_heart", "af_alloy", "af_aoede", "af_bella", "af_jessica", "af_kore", "af_nicole", "af_nova",
    "af_river", "af_sarah", "af_sky", "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam",
    "am_michael", "am_onyx", "am_puck", "am_santa", "bf_alice", "bf_emma", "bf_isabella", "bf_lily",
    "bm_daniel", "bm_fable", "bm_george", "bm_lewis",
]
SPACY_MODEL = "en_core_web_sm"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def kokoro_dir() -> Path:
    return models_dir() / "kokoro"


def check() -> dict:
    kd = kokoro_dir()
    status = {
        "kokoro_model": all((kd / f).is_file() for f in MODEL_FILES),
        "kokoro_voices": sum((kd / "voices" / f"{v}.pt").is_file() for v in ENGLISH_VOICES),
        "spacy_model": False,
        "espeak_fallback": False,
    }
    try:
        import spacy.util
        status["spacy_model"] = bool(spacy.util.is_package(SPACY_MODEL))
    except Exception:
        pass
    try:
        import espeakng_loader  # noqa: F401
        status["espeak_fallback"] = True
    except Exception:
        pass
    return status


def download_kokoro() -> None:
    from huggingface_hub import hf_hub_download
    kd = kokoro_dir()
    kd.mkdir(parents=True, exist_ok=True)
    for f in MODEL_FILES:
        if not (kd / f).is_file():
            print(f"  downloading {f} ...", flush=True)
        hf_hub_download(repo_id=REPO_ID, filename=f, local_dir=str(kd))
    for v in ENGLISH_VOICES:
        if not (kd / "voices" / f"{v}.pt").is_file():
            print(f"  downloading voice {v} ...", flush=True)
        hf_hub_download(repo_id=REPO_ID, filename=f"voices/{v}.pt", local_dir=str(kd))
    manifest = {
        "repo_id": REPO_ID,
        "license": "Apache-2.0",
        "files": {str(p.relative_to(kd)).replace("\\", "/"): sha256(p)
                  for p in sorted(kd.rglob("*")) if p.is_file() and p.suffix in (".pth", ".pt", ".json")
                  and p.name != "MANIFEST.json"},
    }
    (kd / "MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def install_spacy_model() -> None:
    import spacy.util
    if spacy.util.is_package(SPACY_MODEL):
        return
    print(f"  installing spaCy model {SPACY_MODEL} ...", flush=True)
    subprocess.check_call([sys.executable, "-m", "spacy", "download", SPACY_MODEL])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only report installation status")
    args = ap.parse_args()
    if not args.check:
        print("Setting up offline speech models (one-time, needs internet) ...")
        try:
            download_kokoro()
            install_spacy_model()
        except Exception as exc:  # pragma: no cover - network dependent
            print(f"\nSetup failed: {exc}\nCheck your internet connection and re-run this script.")
            return 1
    status = check()
    print(json.dumps(status, indent=2))
    ok = status["kokoro_model"] and status["kokoro_voices"] == len(ENGLISH_VOICES) and status["spacy_model"]
    print("\nAll models are installed. The app now works offline." if ok else
          "\nSome components are missing. Run without --check to download them.")
    if os.name == "nt":
        print("Windows SAPI voices are also available as a zero-download fallback engine.")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
