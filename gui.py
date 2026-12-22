"""
VideoTranscribe Desktop UI (PySide6 / Qt 6).

A calm, privacy-first desktop app (Windows, macOS, Linux/Fedora) for
non-technical users:
- Explicit local-only privacy framing (files never leave the device)
- Drag and drop one or more video/audio files or folders (or click to browse)
- Plain-English segmented output selector (remembered across sessions)
- Collapsible drop zone once a transcript is ready so text gets room to breathe
- Live progress bar with subtle cancellation, one-click copy, and folder access
"""

import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import threading
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QPointF, QRectF, QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from faster_whisper import WhisperModel

from transcribe import (
    SUPPORTED_EXTENSIONS,
    TranscriptionResult,
    build_seeding,
    get_default_vocab_file,
    get_gui_output_dir,
    load_vocabulary,
    transcribe_media_detailed,
)

APP_NAME = "VideoTranscribe"
SETTINGS_ORG = "VideoTranscribe"
SETTINGS_APP = "VideoTranscribe"
SETTING_SUBTITLED_VIDEO = "create_subtitled_video"
LOG_FILENAME = "videotranscribe.log"

logger = logging.getLogger("videotranscribe.gui")


def configure_logging() -> Optional[Path]:
    """Configure a rotating debug log in <Documents>/Transcripts/videotranscribe.log."""
    try:
        log_dir = get_gui_output_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / LOG_FILENAME
        handler = RotatingFileHandler(
            log_path,
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        )
        root_logger = logging.getLogger("videotranscribe")
        root_logger.setLevel(logging.INFO)
        if not root_logger.handlers:
            root_logger.addHandler(handler)
        return log_path
    except Exception:
        return None

# ---------------------------------------------------------------------------
# Design Tokens (Deep Pine & Warm Stone — Valid Qt QSS Only)
#   surface.canvas:   #F7F7F5 (warm paper backdrop)
#   surface.elevated: #FFFFFF (cards)
#   surface.well:     #F2F4F2 (recessed tracks, transcript well)
#   surface.anchor:   #F2F6F3 (idle drop-zone tint)
#   border.subtle:    #E2E6E2
#   border.default:   #CBD4CE
#   border.strong:    #8FA396
#   text.primary:     #0F1A14
#   text.body:        #1F2E26
#   text.secondary:   #52635A
#   text.muted:       #6E7F76
#   accent.primary:   #1B4332 (Deep Pine)
#   accent.hover:     #255742
#   accent.pressed:   #122E22
# ---------------------------------------------------------------------------
STYLESHEET = """
QMainWindow, QWidget#root {
    background-color: #F7F7F5;
    color: #0F1A14;
}

QLabel#title {
    font-size: 22px;
    font-weight: 700;
    color: #0F1A14;
}

QLabel#subtitle {
    font-size: 13px;
    color: #52635A;
}

/* Privacy Pill — neutral-ink status contract */
QFrame#privacyBadge {
    background-color: #ECFDF5;
    border: 1px solid #A7F3D0;
    border-radius: 13px;
}

QLabel#privacyDot {
    background-color: #059669;
    border-radius: 4px;
}

QLabel#privacyText {
    font-size: 12px;
    font-weight: 600;
    color: #0F1A14;
}

/* Drop Zone — focal anchor when idle, compact bar when results exist */
QFrame#dropZone {
    background-color: #F2F6F3;
    border: 1.5px dashed #A3B8AB;
    border-radius: 16px;
}

QFrame#dropZone:hover {
    background-color: #EBF2EE;
    border-color: #1B4332;
}

QFrame#dropZone[dragActive="true"] {
    background-color: #E3EEE8;
    border: 2px dashed #1B4332;
}

QFrame#dropZone[compact="true"] {
    background-color: #FFFFFF;
    border: 1px dashed #CBD4CE;
    border-radius: 12px;
}

QFrame#dropZone[compact="true"]:hover {
    background-color: #F2F6F3;
    border-color: #1B4332;
}

QFrame#dropZone:disabled {
    background-color: #F3F4F3;
    border-color: #DCE1DD;
}

QLabel#dropPrimary {
    font-size: 15px;
    font-weight: 700;
    color: #0F1A14;
}

QLabel#dropSecondary {
    font-size: 12px;
    color: #52635A;
}

QLabel#dropCompactLabel {
    font-size: 13px;
    font-weight: 600;
    color: #1F2E26;
}

QLabel#dropCompactHint {
    font-size: 12px;
    color: #6E7F76;
}

/* Elevated Cards (16px outer radius) */
QFrame#optionCard, QFrame#progressCard, QFrame#resultCard {
    background-color: #FFFFFF;
    border: 1px solid #E2E6E2;
    border-radius: 16px;
}

QLabel#sectionKicker {
    font-size: 11px;
    font-weight: 700;
    color: #6E7F76;
    letter-spacing: 0.6px;
}

/* Segmented Output Selector (concentric: 12px track -> 8px pill) */
QFrame#segmentTrack {
    background-color: #F2F4F2;
    border: 1px solid #E2E6E2;
    border-radius: 12px;
}

QPushButton#segmentBtn {
    background-color: transparent;
    color: #52635A;
    border: none;
    border-radius: 8px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#segmentBtn:hover {
    color: #0F1A14;
    background-color: #E7ECE8;
}

QPushButton#segmentBtn:checked {
    background-color: #1B4332;
    color: #FFFFFF;
}

QPushButton#segmentBtn:checked:hover {
    background-color: #255742;
}

QPushButton#segmentBtn:disabled {
    color: #94A39B;
}

QPushButton#segmentBtn:checked:disabled {
    background-color: #7D9589;
    color: #FFFFFF;
}

QLabel#modeHint {
    font-size: 12px;
    color: #52635A;
}

/* Notice / Error Banner — neutral-ink status contract (no red-on-pink text) */
QFrame#noticeBanner {
    background-color: #FFF1F2;
    border: 1px solid #FECDD3;
    border-radius: 12px;
}

QLabel#noticeDot {
    background-color: #E11D48;
    border-radius: 4px;
}

QLabel#noticeText {
    font-size: 13px;
    font-weight: 500;
    color: #0F1A14;
}

QLabel#statusLabel {
    font-size: 13px;
    font-weight: 700;
    color: #0F1A14;
}

QProgressBar {
    border: none;
    border-radius: 5px;
    background-color: #E5EBE7;
    height: 10px;
}

QProgressBar::chunk {
    background-color: #1B4332;
    border-radius: 5px;
}

/* Transcript Well (concentric 10px inner radius) */
QPlainTextEdit#transcriptPreview {
    background-color: #F7F8F7;
    border: 1px solid #E2E6E2;
    border-radius: 10px;
    padding: 12px;
    font-size: 13px;
    color: #1F2E26;
    selection-background-color: #CFE3D8;
    selection-color: #0F1A14;
}

/* Primary CTA */
QPushButton#primaryBtn {
    background-color: #1B4332;
    color: #FFFFFF;
    border: 1px solid #1B4332;
    border-radius: 10px;
    padding: 9px 18px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#primaryBtn:hover {
    background-color: #255742;
    border-color: #255742;
}

QPushButton#primaryBtn:pressed {
    background-color: #122E22;
}

QPushButton#primaryBtn:disabled {
    background-color: #9AA9A1;
    border-color: #9AA9A1;
}

/* Secondary Outline CTA */
QPushButton#secondaryBtn {
    background-color: #FFFFFF;
    color: #0F1A14;
    border: 1px solid #CBD4CE;
    border-radius: 10px;
    padding: 9px 18px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#secondaryBtn:hover {
    background-color: #F2F6F3;
    border-color: #8FA396;
}

QPushButton#secondaryBtn:pressed {
    background-color: #E7EEE9;
}

/* Destructive-Subtle Cancel Button (neutral at rest, rose tint on hover) */
QPushButton#cancelBtn {
    background-color: #FFFFFF;
    color: #52635A;
    border: 1px solid #CBD4CE;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#cancelBtn:hover {
    background-color: #FFF1F2;
    border-color: #FECDD3;
    color: #0F1A14;
}

QPushButton#cancelBtn:pressed {
    background-color: #FFE4E6;
}

QPushButton#cancelBtn:disabled {
    color: #94A39B;
    border-color: #E2E6E2;
}

/* Footer */
QLabel#footerHint {
    font-size: 11px;
    color: #6E7F76;
}

QPushButton#footerLinkBtn {
    background-color: transparent;
    color: #1B4332;
    border: none;
    padding: 0px 2px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#footerLinkBtn:hover {
    color: #255742;
    text-decoration: underline;
}
"""


def collect_media_paths(paths: List[Path]) -> List[Path]:
    """Expand dropped files/folders into a sorted list of supported media files."""
    media: List[Path] = []
    seen = set()

    for raw in paths:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            if p.suffix.lower() in SUPPORTED_EXTENSIONS:
                resolved = p.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    media.append(resolved)
        elif p.is_dir():
            for child in sorted(p.iterdir(), key=lambda x: x.name.lower()):
                if child.is_file() and child.suffix.lower() in SUPPORTED_EXTENSIONS:
                    resolved = child.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        media.append(resolved)

    return media


class DropIconBadge(QWidget):
    """Crisp vector upload/tray badge painted via QPainter (zero SVG/emoji dependencies)."""

    def __init__(self, size: int = 44, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())

        # Rounded tinted badge background
        bg_color = QColor("#DFECE4") if self.isEnabled() else QColor("#E8ECE9")
        icon_color = QColor("#1B4332") if self.isEnabled() else QColor("#8B9B92")

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg_color)
        radius = 12.0 if w >= 40 else 8.0
        painter.drawRoundedRect(QRectF(0, 0, w, h), radius, radius)

        # Lucide-style "arrow down into tray" stroke
        pen = QPen(icon_color, 1.8 if w >= 40 else 1.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        cx = w / 2.0
        scale = w / 44.0

        # Vertical shaft
        painter.drawLine(
            QPointF(cx, 13.5 * scale),
            QPointF(cx, 25.0 * scale),
        )

        # Downward arrowhead
        arrow = QPainterPath()
        arrow.moveTo(cx - 4.5 * scale, 21.0 * scale)
        arrow.lineTo(cx, 25.5 * scale)
        arrow.lineTo(cx + 4.5 * scale, 21.0 * scale)
        painter.drawPath(arrow)

        # Bottom tray
        tray = QPainterPath()
        tray.moveTo(14.0 * scale, 26.5 * scale)
        tray.lineTo(14.0 * scale, 29.0 * scale)
        tray.quadTo(14.0 * scale, 30.5 * scale, 15.5 * scale, 30.5 * scale)
        tray.lineTo(28.5 * scale, 30.5 * scale)
        tray.quadTo(30.0 * scale, 30.5 * scale, 30.0 * scale, 29.0 * scale)
        tray.lineTo(30.0 * scale, 26.5 * scale)
        painter.drawPath(tray)


class DropZone(QFrame):
    """Clickable drag-and-drop card that collapses into a sleek bar once results appear."""

    files_dropped = Signal(list)
    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("dragActive", False)
        self.setProperty("compact", False)

        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(0)

        # Expanded idle view
        self._full_widget = QWidget()
        full_layout = QVBoxLayout(self._full_widget)
        full_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        full_layout.setSpacing(8)
        full_layout.setContentsMargins(24, 28, 24, 28)

        self._full_icon = DropIconBadge(size=44)
        icon_row = QHBoxLayout()
        icon_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_row.addWidget(self._full_icon)

        primary = QLabel("Drop recordings here to transcribe privately")
        primary.setObjectName("dropPrimary")
        primary.setAlignment(Qt.AlignmentFlag.AlignCenter)

        secondary = QLabel(
            "Or click to browse files & folders  ·  MP4, MOV, MKV, MP3, WAV, M4A"
        )
        secondary.setObjectName("dropSecondary")
        secondary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        secondary.setWordWrap(True)

        full_layout.addLayout(icon_row)
        full_layout.addSpacing(2)
        full_layout.addWidget(primary)
        full_layout.addWidget(secondary)

        # Compact strip view (shown once a transcript is on screen)
        self._compact_widget = QWidget()
        compact_layout = QHBoxLayout(self._compact_widget)
        compact_layout.setContentsMargins(14, 10, 16, 10)
        compact_layout.setSpacing(12)

        self._compact_icon = DropIconBadge(size=32)
        compact_label = QLabel("Drop another recording or click to browse")
        compact_label.setObjectName("dropCompactLabel")
        compact_hint = QLabel("Files & folders")
        compact_hint.setObjectName("dropCompactHint")

        compact_layout.addWidget(self._compact_icon)
        compact_layout.addWidget(compact_label)
        compact_layout.addStretch(1)
        compact_layout.addWidget(compact_hint)
        self._compact_widget.setVisible(False)

        self._outer.addWidget(self._full_widget)
        self._outer.addWidget(self._compact_widget)
        self.setMinimumHeight(168)

    def set_compact(self, compact: bool):
        self.setProperty("compact", compact)
        self._full_widget.setVisible(not compact)
        self._compact_widget.setVisible(compact)
        if compact:
            self.setMinimumHeight(54)
            self.setMaximumHeight(60)
        else:
            self.setMaximumHeight(16777215)
            self.setMinimumHeight(168)
        self.style().unpolish(self)
        self.style().polish(self)

    def _set_drag_active(self, active: bool):
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent):
        self._set_drag_active(False)
        urls = event.mimeData().urls()
        local_paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if local_paths:
            self.files_dropped.emit(local_paths)
        event.acceptProposedAction()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class TranscriptionWorker(QThread):
    """Background worker that transcribes one or more media files without freezing the UI."""

    progress = Signal(str, float)  # (status_message, fraction 0..1 or -1 for indeterminate)
    finished_batch = Signal(list, bool)  # (List[TranscriptionResult], was_cancelled)
    failed = Signal(str)

    def __init__(
        self,
        files: List[Path],
        create_video: bool,
        model_instance: Optional[WhisperModel] = None,
        model_size: str = "small.en",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.files = files
        self.create_video = create_video
        self.model_instance = model_instance
        self.model_size = model_size
        self.cancel_event = threading.Event()
        self.loaded_model: Optional[WhisperModel] = model_instance

    def request_cancel(self):
        self.cancel_event.set()

    def run(self):
        try:
            logger.info(
                "Starting transcription batch (%d file(s), create_video=%s, model=%s)",
                len(self.files),
                self.create_video,
                self.model_size,
            )
            vocab_file = get_default_vocab_file()
            vocab_terms = load_vocabulary(vocab_file) if vocab_file.exists() else []
            initial_prompt, hotwords = build_seeding(vocab_terms=vocab_terms)

            if self.loaded_model is None:
                self.progress.emit(
                    "One-time setup: downloading the offline speech engine (~460 MB). "
                    "Your recordings are never uploaded.",
                    -1.0,
                )
                cpu_threads = min(8, max(2, (os.cpu_count() or 4) // 2))
                self.loaded_model = WhisperModel(
                    self.model_size,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=cpu_threads,
                )

            results: List[TranscriptionResult] = []
            total = len(self.files)

            for idx, media_file in enumerate(self.files, 1):
                if self.cancel_event.is_set():
                    break

                prefix = f"[{idx}/{total}] " if total > 1 else ""

                def on_progress(msg: str, frac: float, p=prefix):
                    self.progress.emit(f"{p}{msg}", frac)

                res = transcribe_media_detailed(
                    media_path=media_file,
                    output_root=get_gui_output_dir(),
                    model_size=self.model_size,
                    prompt=initial_prompt,
                    hotwords=hotwords,
                    keep_input=True,
                    create_video=self.create_video,
                    readable_only=not self.create_video,
                    use_timestamp=True,
                    model_instance=self.loaded_model,
                    progress_callback=on_progress,
                    cancel_event=self.cancel_event,
                    show_progress_bar=False,
                    copy_media=self.create_video,
                )
                if res is not None:
                    results.append(res)
                    if res.cancelled:
                        break

            logger.info("Finished transcription batch (results=%d, cancelled=%s)", len(results), self.cancel_event.is_set())
            self.finished_batch.emit(results, self.cancel_event.is_set())
        except Exception as exc:
            logger.exception("Transcription failed")
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    """Main desktop window for VideoTranscribe."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(640, 540)
        self.resize(720, 620)
        self.setAcceptDrops(True)

        self.settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
        self.worker: Optional[TranscriptionWorker] = None
        self.cached_model: Optional[WhisperModel] = None
        self.last_output_dir: Optional[Path] = None
        self.last_transcript_text: str = ""

        self._build_ui()
        self._load_settings()

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)

        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(28, 24, 28, 20)
        main_layout.setSpacing(16)

        # Header with explicit privacy badge
        header_layout = QVBoxLayout()
        header_layout.setSpacing(6)

        title_row = QHBoxLayout()
        title_row.setSpacing(12)

        title = QLabel(APP_NAME)
        title.setObjectName("title")

        privacy_badge = QFrame()
        privacy_badge.setObjectName("privacyBadge")
        privacy_layout = QHBoxLayout(privacy_badge)
        privacy_layout.setContentsMargins(10, 4, 12, 4)
        privacy_layout.setSpacing(7)

        privacy_dot = QLabel()
        privacy_dot.setObjectName("privacyDot")
        privacy_dot.setFixedSize(8, 8)

        privacy_text = QLabel("Private · Stays on this device")
        privacy_text.setObjectName("privacyText")

        privacy_layout.addWidget(privacy_dot)
        privacy_layout.addWidget(privacy_text)

        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(privacy_badge)

        subtitle = QLabel(
            "Turn recordings into clean text. Your files never leave this computer — "
            "no uploads, no cloud, no account."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)

        header_layout.addLayout(title_row)
        header_layout.addWidget(subtitle)
        main_layout.addLayout(header_layout)

        # Drop Zone
        self.drop_zone = DropZone()
        self.drop_zone.files_dropped.connect(self._handle_dropped_paths)
        self.drop_zone.clicked.connect(self._browse_files)
        main_layout.addWidget(self.drop_zone)

        # Output Mode Card (segmented toggle + plain-English explanation)
        option_card = QFrame()
        option_card.setObjectName("optionCard")
        option_layout = QVBoxLayout(option_card)
        option_layout.setContentsMargins(16, 14, 16, 14)
        option_layout.setSpacing(8)

        kicker = QLabel("OUTPUT")
        kicker.setObjectName("sectionKicker")

        segment_track = QFrame()
        segment_track.setObjectName("segmentTrack")
        track_layout = QHBoxLayout(segment_track)
        track_layout.setContentsMargins(4, 4, 4, 4)
        track_layout.setSpacing(4)

        self.text_only_btn = QPushButton("Text transcript only")
        self.text_only_btn.setObjectName("segmentBtn")
        self.text_only_btn.setCheckable(True)
        self.text_only_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.with_video_btn = QPushButton("Text + subtitled video")
        self.with_video_btn.setObjectName("segmentBtn")
        self.with_video_btn.setCheckable(True)
        self.with_video_btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.text_only_btn, 0)
        self.mode_group.addButton(self.with_video_btn, 1)
        self.mode_group.idToggled.connect(self._on_mode_changed)

        track_layout.addWidget(self.text_only_btn, 1)
        track_layout.addWidget(self.with_video_btn, 1)

        self.mode_hint = QLabel()
        self.mode_hint.setObjectName("modeHint")
        self.mode_hint.setWordWrap(True)

        option_layout.addWidget(kicker)
        option_layout.addWidget(segment_track)
        option_layout.addWidget(self.mode_hint)
        main_layout.addWidget(option_card)

        # Inline Notice / Error Banner (neutral-ink contract, hidden by default)
        self.notice_banner = QFrame()
        self.notice_banner.setObjectName("noticeBanner")
        self.notice_banner.setVisible(False)
        notice_layout = QHBoxLayout(self.notice_banner)
        notice_layout.setContentsMargins(14, 10, 14, 10)
        notice_layout.setSpacing(10)

        notice_dot = QLabel()
        notice_dot.setObjectName("noticeDot")
        notice_dot.setFixedSize(8, 8)

        self.notice_text = QLabel()
        self.notice_text.setObjectName("noticeText")
        self.notice_text.setWordWrap(True)

        notice_layout.addWidget(notice_dot, 0, Qt.AlignmentFlag.AlignTop)
        notice_layout.addWidget(self.notice_text, 1)
        main_layout.addWidget(self.notice_banner)

        # Progress Card (hidden when idle)
        self.progress_card = QFrame()
        self.progress_card.setObjectName("progressCard")
        self.progress_card.setVisible(False)
        progress_layout = QVBoxLayout(self.progress_card)
        progress_layout.setContentsMargins(16, 14, 16, 14)
        progress_layout.setSpacing(10)

        top_progress_row = QHBoxLayout()
        top_progress_row.setSpacing(12)
        self.status_label = QLabel("Starting…")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setWordWrap(True)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("cancelBtn")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.clicked.connect(self._cancel_transcription)

        top_progress_row.addWidget(self.status_label, 1)
        top_progress_row.addWidget(self.cancel_btn)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)  # Indeterminate initially
        self.progress_bar.setTextVisible(False)

        progress_layout.addLayout(top_progress_row)
        progress_layout.addWidget(self.progress_bar)
        main_layout.addWidget(self.progress_card)

        # Result Card (hidden until first transcript completes)
        self.result_card = QFrame()
        self.result_card.setObjectName("resultCard")
        self.result_card.setVisible(False)
        self.result_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        result_layout = QVBoxLayout(self.result_card)
        result_layout.setContentsMargins(16, 16, 16, 16)
        result_layout.setSpacing(12)

        self.result_header = QLabel("Transcript ready")
        self.result_header.setObjectName("statusLabel")
        result_layout.addWidget(self.result_header)

        self.preview_box = QPlainTextEdit()
        self.preview_box.setObjectName("transcriptPreview")
        self.preview_box.setReadOnly(True)
        self.preview_box.setMinimumHeight(160)
        result_layout.addWidget(self.preview_box, 1)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(10)

        self.copy_btn = QPushButton("Copy Transcript")
        self.copy_btn.setObjectName("primaryBtn")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self._copy_text)

        self.open_folder_btn = QPushButton("Show Saved Files")
        self.open_folder_btn.setObjectName("secondaryBtn")
        self.open_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_folder_btn.clicked.connect(self._open_output_folder)

        actions_row.addWidget(self.copy_btn)
        actions_row.addWidget(self.open_folder_btn)
        actions_row.addStretch(1)
        result_layout.addLayout(actions_row)

        main_layout.addWidget(self.result_card, 1)

        # Push footer to the bottom when idle
        self._idle_spacer = QWidget()
        self._idle_spacer.setSizePolicy(
            QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding
        )
        main_layout.addWidget(self._idle_spacer)

        # Footer reinforcing local storage + quick folder link
        footer_row = QHBoxLayout()
        footer_row.setSpacing(8)
        output_root = get_gui_output_dir()
        footer = QLabel(f"Saved locally on this device · {output_root}")
        footer.setObjectName("footerHint")
        footer.setWordWrap(True)

        open_root_link = QPushButton("Open folder")
        open_root_link.setObjectName("footerLinkBtn")
        open_root_link.setCursor(Qt.CursorShape.PointingHandCursor)
        open_root_link.clicked.connect(self._open_output_folder)

        footer_row.addWidget(footer, 1)
        footer_row.addWidget(open_root_link, 0, Qt.AlignmentFlag.AlignRight)
        main_layout.addLayout(footer_row)

    def _create_video_enabled(self) -> bool:
        return self.with_video_btn.isChecked()

    def _load_settings(self):
        saved = bool(self.settings.value(SETTING_SUBTITLED_VIDEO, False, type=bool))
        if saved:
            self.with_video_btn.setChecked(True)
        else:
            self.text_only_btn.setChecked(True)
        self._update_mode_hint(saved)

    def _on_mode_changed(self, button_id: int, checked: bool):
        if not checked:
            return
        create_video = button_id == 1
        self.settings.setValue(SETTING_SUBTITLED_VIDEO, create_video)
        self._update_mode_hint(create_video)

    def _update_mode_hint(self, create_video: bool):
        if create_video:
            self.mode_hint.setText(
                "Takes longer. Saves the text transcript plus a new video copy with captions on screen."
            )
        else:
            self.mode_hint.setText(
                "Fastest. Saves clean, readable text you can copy straight into notes or documents."
            )

    def _show_notice(self, message: str):
        self.notice_text.setText(message)
        self.notice_banner.setVisible(True)

    def _clear_notice(self):
        self.notice_text.clear()
        self.notice_banner.setVisible(False)

    def _browse_files(self):
        if self.worker is not None and self.worker.isRunning():
            return
        exts = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_EXTENSIONS))
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Choose video or audio files",
            str(Path.home()),
            f"Media Files ({exts});;All Files (*)",
        )
        if files:
            self._handle_dropped_paths([Path(f) for f in files])

    def _handle_dropped_paths(self, paths: List[Path]):
        if self.worker is not None and self.worker.isRunning():
            self._show_notice(
                "A transcription is already running. Wait for it to finish or cancel it first."
            )
            return

        media_files = collect_media_paths(paths)
        if not media_files:
            self._show_notice(
                "No supported video or audio files found. Try MP4, MOV, MKV, MP3, WAV, or M4A."
            )
            return

        self._clear_notice()
        self._start_transcription(media_files)

    def _start_transcription(self, files: List[Path]):
        create_video = self._create_video_enabled()

        self.drop_zone.setEnabled(False)
        self.text_only_btn.setEnabled(False)
        self.with_video_btn.setEnabled(False)
        self.progress_card.setVisible(True)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setText("Cancel")
        self.progress_bar.setRange(0, 0)
        self.status_label.setText(f"Transcribing {files[0].name}…")

        self.worker = TranscriptionWorker(
            files=files,
            create_video=create_video,
            model_instance=self.cached_model,
            parent=self,
        )
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_batch.connect(self._on_finished)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_progress(self, message: str, fraction: float):
        self.status_label.setText(message)
        if fraction < 0:
            if self.progress_bar.maximum() != 0:
                self.progress_bar.setRange(0, 0)
        else:
            if self.progress_bar.maximum() != 100:
                self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int(round(fraction * 100)))

    def _cancel_transcription(self):
        if self.worker is not None and self.worker.isRunning():
            self.cancel_btn.setEnabled(False)
            self.cancel_btn.setText("Cancelling…")
            self.status_label.setText("Cancelling transcription…")
            self.worker.request_cancel()

    def _on_finished(self, results: List[TranscriptionResult], was_cancelled: bool):
        if self.worker is not None and self.worker.loaded_model is not None:
            self.cached_model = self.worker.loaded_model

        self._reset_running_state()

        if was_cancelled:
            self._show_notice("Transcription was cancelled.")
            if not results or not any(r.readable_text for r in results):
                return

        if not results:
            self._show_notice("No transcript was produced.")
            return

        if len(results) == 1:
            res = results[0]
            self.last_output_dir = res.target_dir
            self.last_transcript_text = res.readable_text
            mins, secs = divmod(int(res.duration_seconds), 60)
            dur_str = f"{mins}m {secs}s" if mins else f"{secs}s"
            summary = f"Transcript ready · {dur_str} processed locally in {res.elapsed_seconds:.0f}s"
            if res.subtitled_video:
                summary += " (with subtitled video)"
            self.result_header.setText(summary)
        else:
            self.last_output_dir = get_gui_output_dir()
            sections = []
            for r in results:
                if r.readable_text:
                    sections.append(f"=== {r.target_dir.name} ===\n\n{r.readable_text}")
            self.last_transcript_text = "\n\n\n".join(sections)
            self.result_header.setText(
                f"Transcripts ready · {len(results)} files processed locally"
            )

        self.preview_box.setPlainText(
            self.last_transcript_text or "(No speech was detected in this file.)"
        )
        self.copy_btn.setEnabled(bool(self.last_transcript_text))
        self.copy_btn.setText("Copy Transcript")

        # Collapse the drop zone so the transcript preview takes centre stage
        self.drop_zone.set_compact(True)
        self._idle_spacer.setVisible(False)
        self.result_card.setVisible(True)

    def _on_failed(self, error_message: str):
        self._reset_running_state()
        self._show_notice(
            f"Something went wrong while transcribing: {error_message} "
            f"(details saved to {LOG_FILENAME})"
        )

    def _reset_running_state(self):
        self.progress_card.setVisible(False)
        self.drop_zone.setEnabled(True)
        self.text_only_btn.setEnabled(True)
        self.with_video_btn.setEnabled(True)

    def _copy_text(self):
        if not self.last_transcript_text:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.last_transcript_text)
            self.copy_btn.setText("Copied")
            QTimer.singleShot(2000, lambda: self.copy_btn.setText("Copy Transcript"))

    def _open_output_folder(self):
        folder = self.last_output_dir or get_gui_output_dir()
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        local_paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if local_paths:
            self._handle_dropped_paths(local_paths)
        event.acceptProposedAction()

    def closeEvent(self, event):
        if self.worker is not None and self.worker.isRunning():
            self.worker.request_cancel()
            self.worker.wait(5000)
        super().closeEvent(event)


def main():
    log_path = configure_logging()
    logger.info(
        "Launching %s (Python %s, platform=%s, log=%s)",
        APP_NAME,
        sys.version.split()[0],
        sys.platform,
        log_path,
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(SETTINGS_ORG)

    font = QFont()
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()