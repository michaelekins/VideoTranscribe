# VideoTranscribe

A fast, clean, local audio and video transcription tool powered by [faster-whisper](https://github.com/SYSTRAN/faster-whisper).

Organizes your source video and all transcription formats (.md, .txt, .srt, .vtt, .json) neatly into a dedicated folder per video.

---

## 📁 Directory Structure

```text
VideoTranscribe/
├── input/                      <-- 📥 Put videos or audio files here to process
│   └── (Drop your .mp4, .mov, etc.)
│
├── output/                     <-- 📤 Processed output (one folder per video)
│   ├── 2026-11-08 14-30-00 Team Standup/
│   │   ├── Team Standup.mp4                  # Source video
│   │   ├── Team Standup_subtitled.mp4        # Video with burned-in subtitles
│   │   ├── Team Standup_transcript.md        # Markdown with timestamps & info
│   │   ├── Team Standup_readable.txt         # Clean text without timestamps
│   │   ├── Team Standup_transcript.txt       # Plain text with timestamps
│   │   ├── Team Standup.srt                  # Subtitle file (VLC, YouTube, Premiere)
│   │   ├── Team Standup.vtt                  # WebVTT subtitle file
│   │   └── Team Standup_transcript.json      # Detailed segment & confidence data
│   └── 2026-11-08 14-35-12 Product Demo/
│       ├── Product Demo.mov
│       └── ...
│
├── vocabulary.txt              # 🔤 Add rare names/terms here to seed Whisper (e.g. AcmeCorp)
├── transcribe.py               # Main transcription script
├── requirements.txt            # Python dependencies
└── README.md
```

---

## 🖥️ Desktop App (Windows, macOS & Linux / Fedora)

For non-technical users, VideoTranscribe includes a simple drag-and-drop desktop app (`gui.py`) with zero command-line setup:

1. **Download** the standalone app for your OS from the repository's **Releases** page (built automatically via GitHub Actions):
   - **Windows:** Unzip `VideoTranscribe-Windows.zip` and double-click `VideoTranscribe.exe`.
   - **macOS (Apple Silicon):** Unzip `VideoTranscribe-macOS-AppleSilicon.zip` and drag `VideoTranscribe.app` into **Applications**. *(First launch only: if macOS shows an unverified developer prompt, open **System Settings → Privacy & Security → Open Anyway**.)*
   - **Linux / Fedora:** Extract `VideoTranscribe-Linux.tar.gz` and run `./VideoTranscribe/VideoTranscribe`.
2. **Drop** any video or audio file onto the window (or click to browse).
3. Click **Copy Transcript** or **Show Saved Files**.
   - **Text transcript only** (fast readable-text mode) is selected by default.
   - Switch to **Text + subtitled video** when you want the full bundle + subtitled `.mp4` — your choice is remembered automatically.
   - Transcripts are saved to your `Documents/Transcripts/` folder (Windows, macOS, and Linux).

### Running the Desktop App from Source
```bash
pip install -r requirements-gui.txt
python gui.py
```

### Triggering Standalone Builds
Pushes to `main` automatically build and publish a rolling `latest` release for Windows, macOS, and Linux. You can also push a version tag (e.g. `git tag v1.0.0 && git push --tags`) for a versioned release, or trigger **Build Standalone Desktop Apps** manually from the **Actions** tab on GitHub.

---

## 🚀 Quick Start (CLI Batch Mode)

The simplest way to process any number of videos:

1. **Place your video or audio files** into the `input/` folder.
   - Supported formats: `.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`, `.mp3`, `.wav`, `.m4a`, etc.
2. *(Optional)* Add any uncommon words, brand names, or person names (like `AcmeCorp`) into **`vocabulary.txt`**.
3. **Run the script**:
   ```bash
   python transcribe.py
   ```
   *(On Windows you can also run `run.bat` for full output or `run_no_video.bat` to skip burned-in video generation.)*
4. **Done!** The script transcribes each file, moves the source video into `output/<Timestamp> <Video Name>/`, and bundles it alongside all transcript files.

---

## 🔤 Seeding Whisper with Custom Words (e.g., "AcmeCorp")

Whisper's language model defaults to common dictionary words when speech sounds ambiguous (for example, mishearing "AcmeCorp" as "acme core").

You can fix this easily in three ways:

### 1. Using `vocabulary.txt` (Recommended & Persistent)
Open [vocabulary.txt](vocabulary.txt) and list any words, names, or acronyms (one per line):
```text
AcmeCorp
Kubernetes
PostgreSQL
GraphQL
```
When you run `python transcribe.py`, it automatically detects this file, seeds the Whisper prompt, and activates hotword beam-search boosting for those exact terms.

### 2. Passing `--prompt` or `--hotwords` on the Command Line
```bash
python transcribe.py --prompt "AcmeCorp, architecture review, Kubernetes deployment"
```

### 3. Using a Larger Model for High Vocabulary Fidelity
The default `small.en` is fast, but larger models adhere much more strictly to custom vocabulary:
```bash
python transcribe.py --model medium.en
```

---

## 🎯 Direct Single-File Mode

You can also transcribe a specific file anywhere on your computer:

```bash
python transcribe.py "input/Interview.mp4"
```

Or from any custom path:

```bash
python transcribe.py "C:\path\to\any_video.mov"
```

---

## 📄 Output Formats Generated

For every video processed, a dedicated folder in `output/` is created containing:

| File | Purpose |
| :--- | :--- |
| **`Original Video/Audio`** | The media file itself, stored directly with its transcripts. |
| **`_subtitled.mp4`** | Video with burned-in subtitles (automatic for both video and audio files; playable anywhere). |
| **`_transcript.md`** | Formatted Markdown transcript with metadata header and timestamped dialogue. |
| **`_readable.txt`** | Continuous, clean paragraphs without timestamps (ideal for reading, summarizing, or LLMs). |
| **`_transcript.txt`** | Text with `[HH:MM:SS]` line-by-line timestamps. |
| **`.srt`** | Standard SubRip subtitle file for video players (VLC, QuickTime) and video editors (Premiere, Resolve). |
| **`.vtt`** | WebVTT subtitle file for web video players (`<video>` tags). |
| **`_transcript.json`** | Complete JSON export with segment timing, average log probabilities, and no-speech confidence. |

---

## ⚙️ Advanced Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--model <size>` | `small.en` | Whisper model to use (`tiny.en`, `base.en`, `small.en`, `medium.en`, `large-v3`). |
| `--vocab-file <path>`| `vocabulary.txt` | Custom vocabulary file path. |
| `--no-vocab` | *False* | Disable automatic loading of `vocabulary.txt`. |
| `--prompt "<text>"` | *None* | Optional context or dictionary of custom names/technical terms. |
| `--hotwords "<words>"`| *None* | Specific hotwords to boost during beam search. |
| `--beam-size <num>` | `5` (if seeded) / `1` | Beam search width for decoding. |
| `--keep-input` | *False* | Keeps a copy of the video in `input/` instead of moving it to `output/`. |
| `--no-video` | *False* | Disable automatic generation of burned-in subtitled video. |
| `--readable-only` | *False* | Only output `_readable.txt` (skips `.md`, `_transcript.txt`, `.srt`, `.vtt`, `.json`, and subtitled video). |
| `--no-timestamp` | *False* | Do not prefix output folder with `YYYY-MM-DD HH-MM-SS` timestamp. |
| `--generate-video [path]`| *None* | Generate missing `_subtitled.mp4` for existing output folder(s) without re-transcribing. |
| `--threads <num>` | `4` | Number of CPU threads to use for transcription. |
| `--outdir <path>` | `output/` | Custom destination folder instead of the default `output/<name>/`. |
| `--device <device>`| `cpu` | Hardware to run on (`cpu` or `cuda`). |

---

## 📦 Installation & Setup

If setting up on a new machine or environment:

```bash
pip install -r requirements.txt
```
