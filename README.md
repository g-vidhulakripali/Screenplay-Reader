# Screenplay Reader

An offline desktop app that reads your screenplay PDFs aloud like an audio drama:

- every character gets their own voice;
- a narrator reads the action lines;
- the original PDF highlights the sentence and the word being spoken.

Everything runs on your computer. There are no accounts, no cloud services and no paid APIs, and nothing needs the internet after the one-time model download.

![Reader tab](docs/screenshot_reader.png)

## Features

- **The original PDF stays on screen** with zoom, page navigation and continuous scrolling. The view follows playback automatically.
- **Sentence and word highlighting** comes from real engine timings, not estimates. Both bundled engines provide per-word timestamps; see [Word synchronisation](#word-synchronisation).
- **Screenplay understanding.** The app recognises:
  - character cues, including extensions such as `(V.O.)` and `(CONT'D)`;
  - dialogue and parentheticals;
  - action, scene headings, transitions and camera directions;
  - title pages.

  It removes page numbers, repeated headers and footers, `(MORE)`/`(CONT'D)` markers and scene numbers. Sentences broken by a page break are joined back together.
- **Rules that adapt to the layout.** The parser learns each PDF's own margins and line spacing. It falls back to text rules when a PDF has no indentation at all.
- **Script Inspector.** Every block the parser found is listed, including text it decided not to read, with a confidence score. You can correct a block's type or speaker, and corrections are saved per screenplay.
- **Character voices.** Female, male and gender-neutral (blended) voices are available. Voices are cast from how the script describes each character: gender from pronouns, the introduction ("a human boy", "his left eye") and the name itself ("UNKNOWN FEMALE", "DRAGON QUEEN"); age from "(40s)", "14", "elderly", "a young boy". A man never gets a female voice (or the reverse), and the closest age comes next. Hover a name to see why; a "?" marks characters the script never describes. Gender ("any" is allowed) and Age can be changed in the cast list, which re-picks and plays a matching voice. Voices you choose yourself are never replaced.
  - Per character you can set the voice, speed, pitch and default emotion.
  - You can rename or merge characters that were detected incorrectly.
  - The narrator has its own voice.
- **Voice Lab.** Hear the same sentence in several voices one after another. Then apply a voice to one character, the narrator or everyone.
- **Live switching.** You can change a character's voice, the narrator, the speed, an emotion or the whole speech engine *while it is reading*. The current sentence finishes and reading continues with the new settings: nothing restarts, and no sentence is skipped or repeated.
- **Emotion.** The app uses explicit screenplay directions first (`(whispering)`, `JOHN (ANGRILY)`). Optional local inference fills in where the script gives none, and you can override any sentence. Limits are stated honestly: see [docs/EMOTION.md](docs/EMOTION.md).
- **Two local engines.**
  - **Kokoro-82M** gives natural neural voices and runs well on a CPU.
  - **Windows SAPI** is built in and needs no download. Use it on weak PCs.
- **Light on resources.**
  - Models load only when they are first needed.
  - Audio is generated sentence by sentence with look-ahead, and you can listen while later sentences are still being generated.
  - Generated audio is cached and reused.
  - PDF pages are rendered only when visible.
  - The optional Performance tab shows RAM, CPU, GPU, the speech model, generation status and cache usage.
- **Picks up where you left off.** Reopening a screenplay restores your position, voices and corrections.

## Requirements

| | Minimum | Recommended |
|---|---|---|
| OS | Windows 10/11 (64-bit) | – |
| Python | 3.10 – 3.12 (Kokoro does not support 3.13 yet) | 3.11 |
| RAM | 4 GB (Windows SAPI engine) | 8 GB (Kokoro uses about 1.2–1.5 GB) |
| Disk | about 2.5 GB (PyTorch CPU, models, dependencies) | – |
| GPU | not needed | used automatically if a CUDA build of PyTorch is installed |

## Installation (Windows)

1. Install Python 3.11 from python.org and tick "Add python.exe to PATH".
2. Open the project folder and double-click **`setup.bat`**, or run it in a terminal:

   ```powershell
   .\setup.bat
   ```

   The script creates `.venv`, installs the CPU build of PyTorch and the requirements, downloads the Kokoro model and voices (about 330 MB) and the spaCy English model, and generates the sample screenplay. This is the only step that needs internet access.

<details><summary>Manual installation</summary>

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\setup_models.py
```

To check what is installed:

```powershell
.venv\Scripts\python scripts\setup_models.py --check
```

</details>

## Running

Double-click **`run.bat`**, or open a screenplay directly:

```powershell
.venv\Scripts\python run.py assets\sample_screenplay.pdf
```

Then:

1. **Open PDF…** (Ctrl+O). The page appears at once while the structure is analysed in the background.
2. The **Cast & Voices** screen opens. It lists the narrator and every character found, with their voices. Pick a voice for each one; the speaker button plays a sample. Each voice list is grouped female / male / gender-neutral and sorted from younger- to older-sounding. Ages are estimated from each voice's measured pitch, and Kokoro has no child voices. Each voice also shows a measured *liveliness*: **lively**, *expressive* or *calm*, from how much its intonation moves. Narration in a calm voice gets sleepy over long action passages. **Lively narrator** picks an animated narrator voice for you, and new screenplays default to one. Then press **Start reading**.
3. Play, pause, speed and volume are in the bar at the bottom, under the PDF. The PDF highlights the sentence and the spoken word and scrolls with the reading. The Reader tab shows who is speaking and a fixed cast list, where the current speaker is highlighted. Use **Hide panel** (Ctrl+B) to give the PDF the full width.
4. **Click any word** in the PDF to jump to its sentence.
5. Close the app whenever you like. Next time it resumes where you stopped.

### Keyboard shortcuts

| Key | Action |
|---|---|
| Space | Play / pause |
| ← / → | Previous / next sentence |
| R | Repeat sentence |
| Ctrl+. | Stop |
| Ctrl+O | Open |
| Ctrl+L | Voice Lab |
| Ctrl+B | Show / hide the right-hand panel |
| Ctrl+C / Esc | Copy selected PDF text / clear selection |
| F1 | Show all keyboard shortcuts |
| Ctrl+I | Script Inspector |
| Ctrl + / Ctrl − / Ctrl+0 | Zoom in / zoom out / fit width |

### Settings

- **Speech engine:** Kokoro or Windows SAPI. Switching works during playback.
- **What is read aloud:** scene headings (on by default), parentheticals, title page. Scene headings are read as location and time only ("INT. LIVING ROOM – NIGHT" → "Living room. Night."). Tick *Also say INT. / EXT.* to hear "Interior"/"Exterior" too.
- **Emotion:** turn inference on or off, and turn emotional delivery on or off.
- **Highlighting:** word highlight, follow playback, and the pause between sentences.
- **Performance:**
  - low-resource mode, which switches to SAPI, generates one sentence ahead and turns inference off;
  - how many sentences to generate ahead;
  - pre-generating the whole script;
  - cache size and clearing the cache;
  - OCR mode.

## Sound design and dramatic delivery

- **Sound effects at the spoken word.** BOOM, BANG, KNOCK, THUNDER, CRASH, CREAK, footsteps, sirens, a phone that rings, a horn that sounds… in action lines. ALL-CAPS sound words always count; lower-case ones only when unambiguous or in context. The effects are synthesised locally. To use your own recordings, put WAVs named `boom.wav`, `knock.wav`, `thunder.wav`… in `%LOCALAPPDATA%\ScreenplayReader\sounds`.
- **Background ambience and mood music** are **off by default**, because under the voices they make the reading harder to follow. You can turn them on, quietly, in Settings → *Sound design*. Ambience is chosen from each scene's heading and action (storm, rain, sea, wind, city, night, room). Mood music is chosen from the scene's emotions.
- **Word emphasis.** Underlined, italic, bold and ALL-CAPS words in the script are stressed: the engine's own stress markup is used, plus a short pause before the word and extra loudness on it. Word timing stays exact.
- **Expressiveness** (Subtle / Normal / Dramatic, default Dramatic) scales emotions and pauses. In Dramatic mode the narrator infers a mood from action lines and short punchy lines are slowed. Pauses are longer at scene and speaker changes.

All of this can be switched off or turned down under Settings → *Emotion* and *Sound design*.

## Optional online voices (free, no account)

Settings → Speech engine → **Microsoft Edge voices (online, free)** adds 47 English neural voices, including two child voices (Ana, US and Maisie, UK), with exact word timing. It uses the free `edge-tts` package, so there's no API key or sign-up.

Before switching, note what this means:

- **The text of each sentence is sent to Microsoft**, and reading needs internet while new sentences are generated. Audio already generated is cached.
- It's an unofficial use of Edge's *Read Aloud* service, not a documented commercial API, so it may stop working at any time.
- Microsoft blocks SSML emotion styles on this service, so emotions use pace, pitch, loudness and emphasis, as with Kokoro.

The app asks for your consent the first time you switch. Kokoro remains the private, offline default. I checked the alternatives: Google's Gemini TTS has real emotion control but its free tier is only about 10 requests a day, and ElevenLabs and similar services need an account with small free quotas.

## Copying text from the PDF

- **Select:** drag across the text in the PDF (it turns blue), or double-click to select a line.
- **Copy:** press **Ctrl+C** or right-click → Copy. Line breaks are kept as they appear on the page.
- **More options:** right-click also offers *Copy all text on this page*, *Select all on this page* and *Read from here*. **Esc** clears the selection.
- **Jump:** a plain click still jumps to that sentence.

## Word synchronisation

Each spoken word keeps its link to the PDF:

**PDF page + coordinates → spoken text → character range → audio start/end time.**

- **Kokoro.** Uses the per-token timestamps that come from the model's own duration predictor, which is the timing of the audio it actually produced.
- **Windows SAPI.** Uses word-boundary events with exact byte offsets in the rendered audio stream.

On the bundled test screenplay, 100% of words get engine timing with both engines. If an engine ever drops a word, that word's time is interpolated and marked *estimated*. The Reader tab always shows the share of engine-timed words, e.g. "Word sync: engine timestamps for 100% of words". An engine without any timing falls back to sentence-level highlighting, and the app says so rather than faking word positions.

## Emotion: honest limits

Neither engine has an emotion control. Emotions are approximated with the speaking rate, pitch, loudness and punctuation-driven intonation; the punctuation effect works only with Kokoro.

- Whispering is rendered as quiet speech, not a real whisper.
- Shouting is louder and higher, but not a shouted voice.
- Sarcasm is not supported.

The UI labels each emotion as approximated or unsupported. Measurements and details are in [docs/EMOTION.md](docs/EMOTION.md).

## Scanned PDFs (optional OCR)

Text-based PDFs work out of the box. For scanned PDFs:

1. Install the free **Tesseract OCR** for Windows (UB Mannheim build), including English data.
2. Reopen the PDF.

The app finds Tesseract in its default install location, or via `TESSDATA_PREFIX`, and runs OCR offline. OCR text can contain errors, so check the Script Inspector. Without Tesseract, the app tells you the PDF is scanned instead of failing silently.

## Error handling

| Situation | Behaviour |
|---|---|
| Not a PDF, or a corrupt or empty PDF | Message dialog |
| Password-protected PDF | Password prompt |
| Scanned PDF | OCR if available, otherwise an explanation |
| Unusual formatting | Low-confidence blocks are flagged in the Inspector and can be corrected |
| Missing model files | The app falls back to the other engine and tells you to run `setup_models.py` |
| Missing voice | Another voice with the same presentation is assigned |
| Synthesis failure | Playback pauses with the error; the app does not crash |
| Unexpected exceptions | Logged to `%LOCALAPPDATA%\ScreenplayReader\screenplay_reader.log` |

## Tests

```powershell
.venv\Scripts\python -m pytest
```

There are 81 tests (about 45 s). They cover:

- PDF errors: invalid, encrypted and scanned files;
- word coordinates, and page-number, header and footer removal;
- character detection, dialogue and action extraction, technical-direction filtering;
- scene headings, explicit emotions, page-break continuation, the flush-left layout fallback, user overrides;
- voice assignment, cache keys and eviction, persistence;
- alignment;
- controller behaviour with fakes: play, pause, resume, replay, navigation, word sync, live voice and engine switching without restart or duplicates, cache reuse, failure handling;
- **the real Kokoro and SAPI engines**, real Qt audio playback;
- **full end-to-end sessions through the real window with all network access blocked**, including close and reopen.

Engine tests skip themselves if an engine isn't installed.

## Project layout

```
screenplay_reader/
  app/                entry point, paths, ReadingController (playback state machine)
  ui/                 main window, PDF view, panels, Voice Lab, theme
  pdf_engine/         PyMuPDF loading/rendering, word extraction, header/footer detection, OCR
  screenplay_parser/  layout-aware classifier, sentence segmenter, overrides
  character_manager/  voice profiles and assignment
  emotion_engine/     direction → emotion, inference, delivery parameters
  speech_engine/      engine interface, Kokoro + SAPI adapters, registry, generation service
  synchronisation/    word ↔ timing alignment
  audio_player/       Qt Multimedia wrapper
  storage/            SQLite settings/state, audio cache
scripts/              setup_models.py, make_test_screenplay.py, measure_expressiveness.py
tests/                pytest suite + synthetic screenplay generator
assets/               sample_screenplay.pdf, icon
docs/                 ARCHITECTURE.md, EMOTION.md
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design, and [LICENSES.md](LICENSES.md) for model and library licences.

## Known limitations

- **Kokoro's first start is slow.** Importing PyTorch takes about 15–30 s, then each sentence is generated at roughly 0.3× real time on a modern CPU. The model starts loading in the background as soon as a PDF is opened.
- **Windows SAPI** voices sound robotic. Its rate changes in coarse steps, and it has only the voices installed in Windows.
- **Dual dialogue** (two speakers side by side) is read one column after the other, not simultaneously. Very unconventional layouts may need corrections in the Inspector.
- **All-caps words** in action lines are read as words (`BANG!` → "Bang!"). Known acronyms (FBI, TV…) are kept, but unknown ones may be read as words.
- **English only.** The bundled voices and pronunciation rules are English (US and UK).
- **Kokoro pitch** comes from resampling, which also shifts timbre, so the range is limited to 0.8–1.25×.
- **Changing a setting mid-sentence** applies from the next sentence; press R to hear the current sentence again with the new setting.
