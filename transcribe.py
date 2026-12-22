"""
General-Purpose Media Transcription Script using faster-whisper.
Works with any audio/video file (mp4, mov, mp3, m4a, wav, mkv, etc.)

Workflow:
1. Drop media file(s) into the `input/` folder.
2. (Optional) Add custom vocabulary/proper names to `vocabulary.txt` (e.g., AcmeCorp).
3. Run: python transcribe.py
4. The video and all transcription files will be organized together in `output/<Timestamp> <Media_Name>/`.

Outputs generated per video:
- Markdown (.md) - Formatted transcript with timestamps and metadata
- Readable Text (_readable.txt) - Clean text without timestamps for easy reading
- Timestamp Text (_transcript.txt) - Clean text with timestamps
- Subtitled Video (_subtitled.mp4) - Video with hardcoded/burned-in subtitles (automatic for audio)
- SRT (.srt) - Subtitles for YouTube, VLC, Premiere, etc.
- WebVTT (.vtt) - Subtitles for web players
- JSON (.json) - Full segment data with word probabilities and timings
"""

import sys
import os
import re
import time
import json
import shutil
import argparse
import platform
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

# Ensure unbuffered utf-8 output when running attached to a console
if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
os.environ["MKL_DISABLE_FAST_MM"] = "1"

from faster_whisper import WhisperModel
from tqdm import tqdm


def is_frozen() -> bool:
    """Return True when running from a PyInstaller standalone bundle."""
    return bool(getattr(sys, "frozen", False))


def get_base_dir() -> Path:
    """Return the script directory (or bundled resource directory when frozen)."""
    if is_frozen() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def get_user_documents_dir() -> Path:
    """Return the OS user Documents directory (Windows, macOS, Linux/Fedora)."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5 (Documents; respects OneDrive / folder redirection)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    elif platform.system() == "Linux":
        xdg_config = (
            Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
            / "user-dirs.dirs"
        )
        if xdg_config.exists():
            try:
                for line in xdg_config.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("XDG_DOCUMENTS_DIR="):
                        val = line.split("=", 1)[1].strip().strip('"')
                        val = val.replace("$HOME", str(Path.home()))
                        return Path(val)
            except Exception:
                pass
    docs = Path.home() / "Documents"
    return docs if docs.exists() else Path.home()


def get_gui_output_dir() -> Path:
    """Return the desktop app's output directory (<Documents>/Transcripts)."""
    return get_user_documents_dir() / "Transcripts"


def get_default_output_dir() -> Path:
    """Return the default output directory (Documents/Transcripts when packaged, output/ for CLI)."""
    if is_frozen():
        return get_gui_output_dir()
    return Path(__file__).resolve().parent / "output"


def get_default_vocab_file() -> Path:
    """Return the vocabulary.txt path, preferring user folder when packaged."""
    if is_frozen():
        user_vocab = get_default_output_dir() / "vocabulary.txt"
        if user_vocab.exists():
            return user_vocab
        return get_base_dir() / "vocabulary.txt"
    return Path(__file__).resolve().parent / "vocabulary.txt"


BASE_DIR = get_base_dir()
DEFAULT_INPUT_DIR = Path(__file__).resolve().parent / "input"
DEFAULT_OUTPUT_DIR = get_default_output_dir()
DEFAULT_VOCAB_FILE = get_default_vocab_file()


@dataclass
class TranscriptionResult:
    """Structured result returned by transcribe_media_detailed."""
    target_dir: Path
    readable_file: Path
    readable_text: str
    subtitled_video: Optional[Path] = None
    duration_seconds: float = 0.0
    elapsed_seconds: float = 0.0
    cancelled: bool = False

SUPPORTED_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv", ".wmv", ".m4v",
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".wma", ".opus"
}

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".wma", ".opus"
}


def get_ffmpeg_exe() -> Optional[str]:
    """Find a usable ffmpeg executable from PATH or imageio_ffmpeg."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    return None


def create_subtitled_video(
    media_path: Path,
    srt_path: Path,
    target_dir: Path,
    is_audio: bool = True
) -> Path:
    """
    Renders hardcoded/burned-in subtitles onto video.
    For audio files, generates a clean 720p dark background video.
    For video files, burns subtitles onto the original video track.
    Outputs: <stem>_subtitled.mp4 in target_dir.
    """
    ffmpeg = get_ffmpeg_exe()
    if not ffmpeg:
        print("Notice: FFmpeg not found. Skipping subtitled video generation.", file=sys.stderr)
        return None

    out_file = target_dir / f"{media_path.stem}_subtitled.mp4"
    media_name = media_path.name
    tmp_srt_name = "_subs_tmp.srt"
    tmp_srt_path = target_dir / tmp_srt_name

    print(f"\nGenerating subtitled video: {out_file.name}...")
    t0 = time.time()

    sys_name = platform.system()
    if sys_name == "Windows":
        font_name = "Segoe UI"
    elif sys_name == "Darwin":
        font_name = "Helvetica Neue"
    else:
        font_name = "DejaVu Sans"

    style_opts = (
        f"FontSize=22,FontName={font_name},"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=1.5,Shadow=0,"
        "MarginV=50,MarginL=50,MarginR=50,Alignment=2"
    )

    if is_audio:
        cmd = [
            ffmpeg, "-y",
            "-f", "lavfi", "-i", "color=c=0x141414:s=1280x720:r=15",
            "-i", media_name,
            "-vf", f"subtitles={tmp_srt_name}:force_style='{style_opts}'",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            out_file.name
        ]
    else:
        cmd = [
            ffmpeg, "-y",
            "-i", media_name,
            "-vf", f"subtitles={tmp_srt_name}:force_style='{style_opts}'",
            "-c:v", "libx264", "-preset", "veryfast",
            "-c:a", "aac", "-b:a", "192k",
            out_file.name
        ]

    try:
        shutil.copy2(str(srt_path), str(tmp_srt_path))
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        res = subprocess.run(
            cmd,
            cwd=str(target_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags
        )
        if res.returncode == 0 and out_file.exists():
            elapsed = time.time() - t0
            print(f"Subtitled video created ({elapsed:.1f}s): {out_file.name}")
            return out_file
        else:
            print(f"Warning: Failed to create subtitled video: {res.stderr[-400:]}", file=sys.stderr)
            return None
    except Exception as e:
        print(f"Warning: Error creating subtitled video: {e}", file=sys.stderr)
        return None
    finally:
        try:
            tmp_srt_path.unlink(missing_ok=True)
        except Exception:
            pass


def generate_videos_for_existing(folder_path: Path = None):
    """
    Generate _subtitled.mp4 for existing output folders that have
    media and .srt files but are missing the subtitled video.
    """
    targets = []
    if folder_path and str(folder_path).lower() != "all":
        p = Path(folder_path).resolve()
        if p.is_dir():
            targets.append(p)
        elif p.is_file():
            targets.append(p.parent)
    else:
        if DEFAULT_OUTPUT_DIR.exists():
            targets = sorted([d for d in DEFAULT_OUTPUT_DIR.iterdir() if d.is_dir()], key=lambda d: d.name.lower())

    if not targets:
        print("No output folders found to check.")
        return

    count = 0
    for folder in targets:
        # Check if already has subtitled video
        existing_sub = list(folder.glob("*_subtitled.mp4"))
        if existing_sub:
            print(f"Skipping '{folder.name}': subtitled video already exists.")
            continue

        # Look for srt file
        srt_files = list(folder.glob("*.srt"))
        if not srt_files:
            continue
        srt_file = srt_files[0]

        # Look for media file (video or audio)
        media_files = [
            f for f in folder.iterdir()
            if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS and not f.name.endswith("_subtitled.mp4")
        ]
        if not media_files:
            continue

        media_file = media_files[0]
        is_audio = media_file.suffix.lower() in AUDIO_EXTENSIONS
        print(f"\nProcessing existing output: {folder.name} ({media_file.name})")
        out = create_subtitled_video(
            media_path=media_file,
            srt_path=srt_file,
            target_dir=folder,
            is_audio=is_audio
        )
        if out:
            count += 1

    print(f"\nCompleted! Generated {count} subtitled video(s).")


def normalize_folder_name(name: str) -> str:
    """Sanitize name for Windows/cross-platform directory creation."""
    # Remove illegal characters: \ / : * ? " < > |
    sanitized = re.sub(r'[\\/*?:"<>|]', "", name).strip().rstrip(".")
    return sanitized if sanitized else "transcript_output"


def format_timestamp(seconds: float, srt: bool = False) -> str:
    """Format seconds into HH:MM:SS,mmm (SRT) or HH:MM:SS.mmm (VTT)."""
    millis = int(round((seconds - int(seconds)) * 1000))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    delimiter = "," if srt else "."
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{delimiter}{millis:03d}"


def get_input_files(input_dir: Path) -> list:
    """Find all supported media files in the input folder."""
    if not input_dir.exists():
        return []
    files = [
        f for f in input_dir.iterdir()
        if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return sorted(files, key=lambda f: f.name.lower())


def load_vocabulary(vocab_file: Path) -> list:
    """Load vocabulary / hotwords from a text file, ignoring empty lines and comments."""
    if not vocab_file.exists():
        return []
    terms = []
    try:
        content = vocab_file.read_text(encoding="utf-8")
        for line in content.splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                terms.append(line)
    except Exception as e:
        print(f"Warning: Could not read vocabulary file '{vocab_file}': {e}", file=sys.stderr)
    return terms


def build_seeding(vocab_terms: list, user_prompt: str = None, user_hotwords: str = None):
    """
    Constructs the initial_prompt and hotwords for faster-whisper.
    Combines vocabulary.txt terms with any explicit user CLI prompts.
    """
    prompt_parts = []
    if user_prompt:
        prompt_parts.append(user_prompt.strip())

    if vocab_terms:
        # Prompting with a glossary/sentence structure biases Whisper's language model decoder
        terms_joined = ", ".join(vocab_terms)
        prompt_parts.append(f"Glossary / Proper Names: {terms_joined}.")

    initial_prompt = " ".join(prompt_parts) if prompt_parts else None

    # Hotwords: words/phrases to boost during beam search in ctranslate2
    hotwords_list = []
    if vocab_terms:
        hotwords_list.extend(vocab_terms)
    if user_hotwords:
        hotwords_list.extend(user_hotwords.split())

    # De-duplicate while preserving order
    unique_hotwords = list(dict.fromkeys(hotwords_list))
    hotwords = " ".join(unique_hotwords) if unique_hotwords else None

    return initial_prompt, hotwords


def transcribe_media_detailed(
    media_path: Path,
    output_dir: str = None,
    output_root: Optional[Path] = None,
    model_size: str = "small.en",
    device: str = "cpu",
    compute_type: str = "int8",
    num_threads: int = 4,
    prompt: str = None,
    hotwords: str = None,
    beam_size: int = None,
    keep_input: bool = False,
    create_video: bool = True,
    readable_only: bool = False,
    use_timestamp: bool = True,
    model_instance: WhisperModel = None,
    progress_callback: Optional[Callable[[str, float], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    show_progress_bar: bool = True,
    copy_media: bool = True
) -> Optional[TranscriptionResult]:
    """
    Transcribes a media file and organises transcripts into output/<timestamp> <media_name>/.
    Returns a TranscriptionResult with paths, readable text, and timing details.
    """
    def emit_progress(message: str, fraction: float = -1.0):
        if progress_callback is not None:
            progress_callback(message, fraction)

    media_path = Path(media_path).resolve()
    if not media_path.exists():
        print(f"Error: File '{media_path}' does not exist.", file=sys.stderr)
        return None

    base_stem = media_path.stem

    # Dedicated folder for this media file
    if output_dir:
        target_dir = Path(output_dir).resolve()
    else:
        clean_stem = normalize_folder_name(base_stem)
        if use_timestamp:
            ts = time.strftime("%Y-%m-%d %H-%M-%S")
            folder_name = f"{ts} {clean_stem}"
        else:
            folder_name = clean_stem
        root_dir = Path(output_root).resolve() if output_root else get_default_output_dir()
        target_dir = root_dir / folder_name

    target_dir.mkdir(parents=True, exist_ok=True)

    # When hotwords or prompts are active, beam_size=5 allows beam search to explore
    # and pick the boosted tokens over default greedy decoding.
    if beam_size is None:
        beam_size = 5 if (prompt or hotwords) else 1

    print(f"\n{'=' * 65}")
    print(f"Processing: {media_path.name}")
    print(f"Destination: {target_dir}")
    print(f"Model: {model_size} | Device: {device} ({compute_type}) | Threads: {num_threads} | Beam: {beam_size}")
    if prompt:
        print(f"Initial Prompt: {prompt}")
    if hotwords:
        print(f"Hotwords: {hotwords}")
    print(f"{'=' * 65}")

    t0 = time.time()

    # Load or reuse model
    if model_instance is None:
        emit_progress("Preparing speech model (first run may download ~460 MB)…", -1.0)
        print("Loading Whisper model...")
        model = WhisperModel(
            model_size,
            device=device,
            compute_type=compute_type,
            cpu_threads=num_threads
        )
        print(f"Model ready ({time.time() - t0:.2f}s). Decoding audio...")
    else:
        model = model_instance

    if cancel_event is not None and cancel_event.is_set():
        return TranscriptionResult(
            target_dir=target_dir,
            readable_file=target_dir / f"{base_stem}_readable.txt",
            readable_text="",
            cancelled=True
        )

    emit_progress(f"Analysing {media_path.name}…", -1.0)

    # Transcription decoding
    segments_generator, info = model.transcribe(
        str(media_path),
        beam_size=beam_size,
        vad_filter=True,
        initial_prompt=prompt,
        hotwords=hotwords
    )

    total_duration = info.duration or 0.0
    print(f"Detected Language: {info.language} (confidence: {info.language_probability:.1%})")
    print(f"Media Duration: {int(total_duration // 60)}m {int(total_duration % 60)}s ({total_duration:.1f}s)")
    print("-" * 65)

    segments_data = []
    srt_lines = []
    vtt_lines = ["WEBVTT\n\n"]
    txt_with_timestamps = []
    clean_paragraphs = []
    md_blocks = [
        f"# Transcript: {media_path.name}\n\n",
        f"- **Date Processed:** {time.strftime('%Y-%m-%d %H:%M')}\n",
        f"- **Duration:** {int(total_duration // 60)}m {int(total_duration % 60)}s\n",
        f"- **Model:** `{model_size}`\n",
        f"- **Language:** {info.language}\n"
    ]
    if prompt or hotwords:
        md_blocks.append(f"- **Vocabulary Seed:** `{prompt or hotwords}`\n")
    md_blocks.append("\n---\n\n")

    # Destination paths in dedicated subfolder
    md_file = target_dir / f"{base_stem}_transcript.md"
    txt_file = target_dir / f"{base_stem}_transcript.txt"
    clean_file = target_dir / f"{base_stem}_readable.txt"
    srt_file = target_dir / f"{base_stem}.srt"
    vtt_file = target_dir / f"{base_stem}.vtt"
    json_file = target_dir / f"{base_stem}_transcript.json"

    def flush_files(is_final: bool = False):
        clean_file.write_text("\n\n".join(clean_paragraphs), encoding="utf-8")
        if readable_only:
            return
        status_suffix = "" if is_final else "\n\n*(Transcription in progress...)*\n"
        md_file.write_text("".join(md_blocks) + status_suffix, encoding="utf-8")
        txt_file.write_text("\n\n".join(txt_with_timestamps), encoding="utf-8")
        srt_file.write_text("\n".join(srt_lines), encoding="utf-8")
        vtt_file.write_text("\n".join(vtt_lines), encoding="utf-8")
        json_file.write_text(json.dumps({
            "file": media_path.name,
            "duration_seconds": total_duration,
            "model": model_size,
            "prompt": prompt,
            "hotwords": hotwords,
            "complete": is_final,
            "segments": segments_data
        }, indent=2), encoding="utf-8")

    seg_idx = 1
    last_processed_sec = 0.0
    last_flush_sec = 0.0
    cancelled = False

    emit_progress(f"Transcribing {media_path.name}…", 0.0)
    disable_tqdm = (not show_progress_bar) or (sys.stderr is None)

    with tqdm(total=round(total_duration, 1), unit="s", desc="Transcribing", dynamic_ncols=True, disable=disable_tqdm) as pbar:
        for seg in segments_generator:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break

            text = seg.text.strip()
            if not text:
                continue

            start_str = format_timestamp(seg.start)
            end_str = format_timestamp(seg.end)
            srt_start = format_timestamp(seg.start, srt=True)
            srt_end = format_timestamp(seg.end, srt=True)

            srt_lines.append(f"{seg_idx}\n{srt_start} --> {srt_end}\n{text}\n")
            vtt_lines.append(f"{seg_idx}\n{start_str} --> {end_str}\n{text}\n")
            md_blocks.append(f"**`[{start_str[:8]}]`** {text}\n\n")
            txt_with_timestamps.append(f"[{start_str[:8]}] {text}")
            clean_paragraphs.append(text)

            segments_data.append({
                "id": seg_idx,
                "start": round(seg.start, 2),
                "end": round(seg.end, 2),
                "text": text,
                "avg_logprob": round(seg.avg_logprob, 3),
                "no_speech_prob": round(seg.no_speech_prob, 3)
            })

            # Progress bar update
            advance = max(0.0, seg.end - last_processed_sec)
            pbar.update(round(advance, 1))
            last_processed_sec = seg.end

            if total_duration > 0:
                frac = min(0.99, max(0.0, seg.end / total_duration))
                emit_progress(f"Transcribing {media_path.name}… ({int(frac * 100)}%)", frac)

            # Flush to disk every 60s of audio so user can inspect live partial results
            if seg.end - last_flush_sec >= 60.0:
                flush_files(is_final=False)
                last_flush_sec = seg.end

            seg_idx += 1

    if cancelled:
        if clean_paragraphs:
            flush_files(is_final=False)
        return TranscriptionResult(
            target_dir=target_dir,
            readable_file=clean_file,
            readable_text="\n\n".join(clean_paragraphs),
            duration_seconds=total_duration,
            elapsed_seconds=time.time() - t0,
            cancelled=True
        )

    # Final write to disk
    flush_files(is_final=True)

    # Organise source media file into output directory
    destination_media = target_dir / media_path.name
    media_rel_msg = ""
    if copy_media or create_video:
        try:
            if media_path.resolve() != destination_media.resolve():
                is_in_default_input = (media_path.parent.resolve() == DEFAULT_INPUT_DIR.resolve())
                if is_in_default_input and not keep_input:
                    shutil.move(str(media_path), str(destination_media))
                    media_rel_msg = f"  - Video File: Moved to {target_dir.name}/{media_path.name}"
                else:
                    shutil.copy2(str(media_path), str(destination_media))
                    media_rel_msg = f"  - Video File: Copied to {target_dir.name}/{media_path.name}"
            else:
                media_rel_msg = f"  - Video File: Already in {target_dir.name}/"
        except Exception as e:
            print(f"Warning: Could not bundle media file into {target_dir}: {e}", file=sys.stderr)

    # Generate subtitled video if requested / applicable
    video_file = None
    if create_video and srt_file.exists() and destination_media.exists():
        emit_progress(f"Creating subtitled video for {media_path.name}…", -1.0)
        is_audio = media_path.suffix.lower() in AUDIO_EXTENSIONS
        video_file = create_subtitled_video(
            media_path=destination_media,
            srt_path=srt_file,
            target_dir=target_dir,
            is_audio=is_audio
        )

    elapsed = time.time() - t0
    emit_progress(f"Finished {media_path.name}", 1.0)
    print("-" * 65)
    print(f"Done! Finished in {elapsed:.1f}s ({elapsed/60:.2f}m).")
    print(f"All files organized in: output/{target_dir.name}/")
    if media_rel_msg:
        print(media_rel_msg)
    if video_file:
        print(f"  - Subtitled:  {video_file.name}")
    print(f"  - Clean Text: {clean_file.name}")
    if not readable_only:
        print(f"  - Markdown:   {md_file.name}")
        print(f"  - Timestamps: {txt_file.name}")
        print(f"  - Subtitles:  {srt_file.name} / {vtt_file.name}")
        print(f"  - JSON:       {json_file.name}")
    print("-" * 65)

    return TranscriptionResult(
        target_dir=target_dir,
        readable_file=clean_file,
        readable_text="\n\n".join(clean_paragraphs),
        subtitled_video=video_file,
        duration_seconds=total_duration,
        elapsed_seconds=elapsed,
        cancelled=False
    )


def transcribe_media(
    media_path: Path,
    output_dir: str = None,
    model_size: str = "small.en",
    device: str = "cpu",
    compute_type: str = "int8",
    num_threads: int = 4,
    prompt: str = None,
    hotwords: str = None,
    beam_size: int = None,
    keep_input: bool = False,
    create_video: bool = True,
    readable_only: bool = False,
    use_timestamp: bool = True,
    model_instance: WhisperModel = None
) -> Optional[Path]:
    """
    Transcribes a media file and organises the source video and transcripts
    into output/<timestamp> <media_name>/.
    """
    result = transcribe_media_detailed(
        media_path=media_path,
        output_dir=output_dir,
        model_size=model_size,
        device=device,
        compute_type=compute_type,
        num_threads=num_threads,
        prompt=prompt,
        hotwords=hotwords,
        beam_size=beam_size,
        keep_input=keep_input,
        create_video=create_video,
        readable_only=readable_only,
        use_timestamp=use_timestamp,
        model_instance=model_instance,
    )
    return result.target_dir if result is not None else None


def main():
    parser = argparse.ArgumentParser(
        description="Transcribe video/audio files with Whisper and organize output."
    )
    parser.add_argument(
        "file",
        nargs="?",
        default=None,
        help="Optional: Path to specific video or audio file. If omitted, all files in 'input/' are processed."
    )
    parser.add_argument(
        "--outdir", "--output-dir",
        default=None,
        help="Custom output folder path (default: output/<media_name>/)"
    )
    parser.add_argument(
        "--model",
        default="small.en",
        help="Whisper model size: tiny.en, base.en, small.en, medium.en, large-v3 (default: small.en)"
    )
    parser.add_argument(
        "--device",
        default="cpu",
        choices=["cpu", "cuda", "auto"],
        help="Processing device: cpu or cuda (default: cpu)"
    )
    parser.add_argument(
        "--compute-type",
        default="int8",
        help="Compute type: int8, float16, float32 (default: int8)"
    )
    parser.add_argument(
        "--prompt",
        default=None,
        help="Optional context prompt or vocabulary hints"
    )
    parser.add_argument(
        "--hotwords",
        default=None,
        help="Specific hotwords to boost during beam search (e.g., 'AcmeCorp Kubernetes')"
    )
    parser.add_argument(
        "--vocab-file",
        default=str(DEFAULT_VOCAB_FILE),
        help="Path to vocabulary file with custom words/names (default: vocabulary.txt)"
    )
    parser.add_argument(
        "--no-vocab",
        action="store_true",
        help="Disable automatic loading of vocabulary.txt"
    )
    parser.add_argument(
        "--beam-size",
        type=int,
        default=None,
        help="Beam size for decoding (default: 5 if vocabulary/prompt used, else 1)"
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=4,
        help="CPU threads to use (default: 4)"
    )
    parser.add_argument(
        "--keep-input",
        action="store_true",
        help="Keep a copy in the input folder instead of moving the completed file to output"
    )
    parser.add_argument(
        "--no-video",
        action="store_true",
        help="Disable automatic generation of subtitled video"
    )
    parser.add_argument(
        "--readable-only",
        action="store_true",
        help="Only output the _readable.txt file (skips .md, _transcript.txt, .srt, .vtt, .json, and subtitled video)"
    )
    parser.add_argument(
        "--no-timestamp",
        action="store_true",
        help="Do not prefix output folder with YYYY-MM-DD HH-MM-SS timestamp"
    )
    parser.add_argument(
        "--generate-video",
        nargs="?",
        const="all",
        default=None,
        metavar="FOLDER",
        help="Generate missing _subtitled.mp4 for existing output folder(s) without re-transcribing"
    )

    args = parser.parse_args()

    # Generate subtitled videos for existing output folders if requested
    if args.generate_video is not None:
        generate_videos_for_existing(args.generate_video)
        return

    # Ensure input and output folders exist
    DEFAULT_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Load custom vocabulary from file if enabled
    vocab_terms = []
    if not args.no_vocab:
        vocab_path = Path(args.vocab_file)
        if vocab_path.exists():
            vocab_terms = load_vocabulary(vocab_path)

    initial_prompt, hotwords = build_seeding(
        vocab_terms=vocab_terms,
        user_prompt=args.prompt,
        user_hotwords=args.hotwords
    )

    if vocab_terms:
        print(f"🔤 [Vocabulary] Loaded {len(vocab_terms)} term(s) from {Path(args.vocab_file).name}: {', '.join(vocab_terms)}")

    # Mode 1: A specific file was supplied
    if args.file:
        file_path = Path(args.file)
        if not file_path.exists():
            print(f"Error: File '{args.file}' was not found.", file=sys.stderr)
            sys.exit(1)
        transcribe_media(
            file_path,
            output_dir=args.outdir,
            model_size=args.model,
            device=args.device,
            compute_type=args.compute_type,
            num_threads=args.threads,
            prompt=initial_prompt,
            hotwords=hotwords,
            beam_size=args.beam_size,
            keep_input=args.keep_input,
            create_video=not args.no_video and not args.readable_only,
            readable_only=args.readable_only,
            use_timestamp=not args.no_timestamp
        )
        return

    # Mode 2: Batch process all files in the input directory
    files_to_process = get_input_files(DEFAULT_INPUT_DIR)

    if not files_to_process:
        print("\n" + "=" * 65)
        print("VideoTranscribe - Fast Local Transcription")
        print("=" * 65)
        print(f"The 'input/' folder is currently empty:\n  {DEFAULT_INPUT_DIR}\n")
        print("Quick Guide:")
        print("  1. Copy or move your video/audio files into the 'input/' folder.")
        print(f"     Supported formats: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
        print("  2. (Optional) Put uncommon words/names (like 'AcmeCorp') into vocabulary.txt")
        print("  3. Run:")
        print("     python transcribe.py\n")
        print("  4. Your video and transcript files will be organized together in:")
        print("     output/<Timestamp> <video_name>/\n")
        print("Or transcribe a single file directly:")
        print('  python transcribe.py "path/to/video.mp4"')
        print("=" * 65 + "\n")
        return

    print("\n" + "=" * 65)
    print("VideoTranscribe - Batch Queue")
    print(f"Found {len(files_to_process)} media file(s) in 'input/':")
    for idx, f in enumerate(files_to_process, 1):
        print(f"  [{idx}] {f.name}")
    if vocab_terms:
        print(f"Vocabulary Seed Active: {', '.join(vocab_terms)}")
    print("=" * 65)

    # Preload model once for batch processing to save loading time
    print(f"\nInitializing model '{args.model}'...")
    shared_model = WhisperModel(
        args.model,
        device=args.device,
        compute_type=args.compute_type,
        cpu_threads=args.threads
    )
    print("Model initialized. Starting transcription queue...\n")

    successful = 0
    failed = 0

    for idx, media_file in enumerate(files_to_process, 1):
        print(f"\n>>> [{idx}/{len(files_to_process)}] Starting: {media_file.name}")
        try:
            transcribe_media(
                media_file,
                output_dir=args.outdir,
                model_size=args.model,
                device=args.device,
                compute_type=args.compute_type,
                num_threads=args.threads,
                prompt=initial_prompt,
                hotwords=hotwords,
                beam_size=args.beam_size,
                keep_input=args.keep_input,
                create_video=not args.no_video and not args.readable_only,
                readable_only=args.readable_only,
                use_timestamp=not args.no_timestamp,
                model_instance=shared_model
            )
            successful += 1
        except Exception as err:
            failed += 1
            print(f"Error processing '{media_file.name}': {err}", file=sys.stderr)

    print("\n" + "=" * 65)
    print(f"Batch Complete: {successful} succeeded, {failed} failed.")
    print(f"All outputs saved to: {DEFAULT_OUTPUT_DIR}")
    print("=" * 65 + "\n")


if __name__ == "__main__":
    main()
