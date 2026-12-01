# Third-party licences and redistribution notes

Screenplay Reader's own source code is in this repository. The components it uses are listed below. **Read this before redistributing a packaged build.**

| Component | Used for | Licence | Redistribution notes |
|---|---|---|---|
| **Kokoro-82M** weights and voice packs (hexgrad/Kokoro-82M) | Neural speech | Apache-2.0 | Weights may be redistributed with attribution and the licence text. `setup_models.py` downloads them; they are not committed (`models/` is git-ignored, about 330 MB). |
| `kokoro` Python package | Model inference | Apache-2.0 | – |
| `misaki` G2P | English text → phonemes | Apache-2.0 | – |
| spaCy + `en_core_web_sm` | Tokenisation for misaki | MIT | – |
| espeak-ng (via `espeakng_loader`) | Fallback pronunciation for out-of-dictionary words | **GPL-3.0** | Shipping espeak-ng inside a closed-source bundle triggers GPL obligations. Running it from the installed Python package is fine for personal use. |
| PyTorch (CPU) | Runs Kokoro | BSD-3-Clause | – |
| transformers (ALBERT module) | Part of Kokoro's text encoder | Apache-2.0 | – |
| **PyMuPDF / MuPDF** | PDF rendering and text coordinates | **AGPL-3.0** (or commercial licence from Artifex) | Distributing the app, or offering it over a network, requires AGPL compliance (source availability) unless you buy a commercial MuPDF licence. |
| PySide6 / Qt 6 (incl. Qt Multimedia, FFmpeg backend) | UI and audio playback | LGPL-3.0 | Dynamic linking (as pip installs it) satisfies the LGPL. Keep the Qt libraries replaceable. |
| Windows SAPI 5 voices | Lightweight fallback engine | Part of Microsoft Windows | Not redistributed; uses voices already installed on the PC. |
| comtypes | SAPI COM access | MIT | – |
| numpy | Audio arrays | BSD-3-Clause | – |
| psutil | Performance panel | BSD-3-Clause | – |
| nvidia-ml-py (optional) | GPU usage | BSD-3-Clause | – |
| Tesseract OCR (optional, installed by the user) | Scanned PDFs | Apache-2.0 | Not bundled. |

## Test data

`assets/sample_screenplay.pdf` ("The Lighthouse Keeper") is an original synthetic screenplay written for this project by `tests/synthetic_screenplay.py`. It contains no third-party copyrighted material.

## Privacy

Screenplay content never leaves the computer.

- At runtime the app sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, and loads models only from local paths.
- The end-to-end test runs a full reading session with Python network access blocked.
- The SQLite database stores only settings, your corrections, voice choices, reading position and the cache index. It does not store screenplay text; cached audio is stored as WAV files.
