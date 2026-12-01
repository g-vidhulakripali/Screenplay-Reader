# Architecture

```
            ┌──────────────── ui/ (PySide6) ────────────────┐
            │ MainWindow · PdfView · ReaderPanel · Characters│
            │ Inspector · Settings · Performance · VoiceLab  │
            └───────┬───────────────────────────┬────────────┘
                    │ signals                   │ user corrections
          ┌─────────▼─────────┐        ┌────────▼──────────┐
          │ app/controller.py │        │ screenplay_parser │◄── pdf_engine (PyMuPDF)
          │ ReadingController │        │  classify/segment │
          └──┬──────┬──────┬──┘        └────────┬──────────┘
             │      │      │                    │ Script (blocks, segments, words+coords)
   AudioPlayer│      │      │CharacterManager    │
 (audio_player)      │      │ (character_manager)│
                     │      │                    │
        ┌────────────▼──────▼────┐      emotion_engine (directions, inference, delivery)
        │ speech_engine/service  │──► synchronisation (text ranges ⇄ engine timings)
        │ GenerationService      │──► storage (SQLite settings/state, WAV cache)
        │  └ EngineRegistry ─────┼──► KokoroEngine | SapiEngine | (your engine)
        └────────────────────────┘
```

## Packages and responsibilities

| Package | Responsibility | Must not know about |
|---|---|---|
| `pdf_engine/` | Open, validate and render PDFs; extract words with coordinates; group them into lines; detect page furniture; optional OCR | screenplays, speech |
| `screenplay_parser/` | Classify lines into blocks (scene heading, action, character, parenthetical, dialogue, transition, camera, title, furniture); apply user overrides; split blocks into sentences (*segments*), each holding `SpokenWord(word, say)` | TTS engines, audio |
| `emotion_engine/` | Map directions to emotions, run rule-based inference, map emotions to delivery parameters | engines, UI |
| `character_manager/` | Per-character voice profiles, one voice per engine; automatic distinct assignment; rename and merge | parsing rules |
| `speech_engine/` | `SpeechEngine` interface, adapters (Kokoro, SAPI), registry, background `GenerationService`, post-processing | screenplay structure |
| `synchronisation/` | Build request text with per-word character ranges; align engine timings to words; interpolate and flag estimated words | engines' internals |
| `audio_player/` | Play, pause, resume, stop and seek one WAV by streaming raw PCM to the sound device (`QAudioSink`). `QMediaPlayer` is avoided because its FFmpeg backend can deadlock in `stop()` on Windows during quick Next/Previous presses | everything else |
| `storage/` | SQLite (settings, per-document state, cache index) and the content-addressed WAV cache | — |
| `app/` | Entry point, paths, `ReadingController` (playback state machine) | widgets |
| `ui/` | Widgets only. All decisions are delegated to the controller, parser and managers | — |

The parser never imports the speech engine, and the audio player has no screenplay logic. The controller depends on interfaces only, which is why it is unit-tested with a fake engine and a fake player (`tests/fakes.py`).

## Processing pipeline

1. **Load.** `PdfDocument` checks for invalid, encrypted or empty files and raises typed errors that the UI shows as messages.
2. **Extract.** A worker thread runs `get_text("words")` page by page and reports progress. Fragments on the same baseline are merged, but margin scene numbers are kept separate. Every word gets a global index and a line id. If the PDF looks scanned and Tesseract is installed, OCR runs here.
3. **Furniture.** The parser looks for:
   - page-number patterns in the top and bottom zones, or as the first or last line of a page;
   - normalised lines (digits replaced by `#`) that repeat in the header or footer zone on at least 30% of pages;
   - `(MORE)` and `CONTINUED` markers;
   - lone symbols such as revision asterisks;
   - number-only lines sharing a row with a heading (scene numbers).
4. **Layout learning.** The action margin is the leftmost frequent x-position. The line pitch is the smallest frequent baseline gap, and a paragraph break is a gap of more than 1.5 × pitch. The parser also checks whether indentation carries meaning at all.
5. **Classification.** A two-pass state machine:
   - Pass 1 collects all-caps short lines that are immediately followed by speech as cue candidates. With indentation, the cue must sit further right than the speech; the median cue offset rejects all-caps dialogue lines.
   - Pass 2 walks the lines with a speech state (cue → parenthetical/dialogue until a paragraph break).
   - Scene headings, transitions and camera lines are matched by vocabulary. Anything else is action.
   - Low-confidence decisions are flagged for the Script Inspector.
6. **Overrides.** User corrections are applied: block type, block speaker, renames and merges, and per-sentence emotion. They are stored per file fingerprint (SHA-1).
7. **Segmentation.**
   - Sentences are split with abbreviation and ellipsis handling. Sentences longer than 40 words are cut at clause punctuation.
   - Dialogue and action that are interrupted by a page break (`(MORE)` / `(CONT'D)`) are joined back into one sentence, so a single sentence can span two pages.
   - Camera *moves* (`CAMERA PANS …`, `PAN TO …`) drop the whole sentence. Shot *prefixes* (`CLOSE ON the lantern.`) silence only the prefix.
   - Spoken forms are adjusted: all-caps names become title case, acronyms are kept, dashes become pauses, scene-heading prefixes (`INT.`, `EXT.`, `I/E`…) and scene numbers are silent unless *Also say INT. / EXT.* is enabled, and inline `(beat)` is silent.
8. **Audio generation.** See the next section.
9. **Playback and synchronisation.** See the section after that.

## Audio generation

`GenerationService` owns one worker thread. Jobs are prioritised in this order: the current sentence, voice previews, the look-ahead (N sentences), and optional background pre-generation of the whole script.

- **Cache key.** A job's key is `sha256(cache format, engine, engine version, voice, speed, pitch, gain, per-word spoken forms)`. Audio made with other settings can never match, which is required when switching voices or engines.
- **One model at a time.** Activating a different engine unloads the previous one first.
- **Per job:**
  1. synthesise;
  2. normalise loudness, apply the emotion gain and the soft limiter (`postprocess.py`);
  3. align timings to words;
  4. write the WAV and store the timings in SQLite (with LRU eviction to the cache limit).

## Synchronisation (word highlighting)

Mapping chain: **PDF word (page, rect) → `say` → char range in request text → engine timing → (start_ms, end_ms)**.

- **Kokoro.** Uses the per-token `start_ts` / `end_ts` that `KPipeline.join_timestamps` derives from the model's own predicted phoneme durations, so the timing describes the audio that was actually generated. Tokens are located in the request text with a normalised forward search.
- **SAPI.** Uses `Word` events carrying `StreamPosition`, an exact byte offset in the rendered stream (delivered via a Win32 message pump), and `CharacterPosition`.
- **Gaps.** A spoken word that receives no timing is interpolated between its neighbours and marked `estimated`. The Reader shows the share of engine-timed words, which is 100% on the test screenplay for both engines.
- **No timing.** An engine without timing gets sentence-level highlighting only. The controller never emits a word index in that case (this is tested).
- **During playback.** The controller polls the player position every 25 ms and emits `word_changed`. The UI draws the sentence (one rectangle per line) and the current word on the PDF and scrolls to keep it visible.

## Live switching and continuity

Changing a voice, the engine, speed, emotion or reading rules calls `controller.invalidate()`, which does the following:

- The sentence that is playing **continues untouched**. The index and position are unchanged.
- Queued look-ahead jobs for the old settings are cancelled. Ready audio whose key no longer matches is discarded, and results that arrive late for old keys are ignored (`_expected` map).
- The next sentence is requested with the new settings. If it is not ready when the current one ends, the controller enters the `buffering` state and resumes automatically. This is the "pause at the sentence boundary and resume" fallback.
- Re-parsing after a correction keeps the reading position by anchoring on the global index of the current sentence's first word.

## Threads

| Thread | Work |
|---|---|
| UI thread | Widgets, controller, Qt Multimedia, rendering of visible pages |
| `ExtractThread` (QThread) | PDF text extraction / OCR |
| `tts-worker` | All model loading and synthesis. Results are delivered to the UI thread through queued Qt signals |

## Adding a speech engine

1. Subclass `SpeechEngine`. Implement `availability()`, `list_voices()` and `synthesize()`, and optionally `load()`, `unload()` and `capabilities`.
2. Return `char_timings` or `token_timings` if the engine has them. Never fabricate them.
3. Register a factory in `speech_engine/registry.py`. It then appears in Settings, and every character gets a voice for it automatically.
