"""Aperçu vidéo basé sur le décodage ffmpeg en images brutes (RGB), avec son.

On n'utilise pas QMediaPlayer : sous Windows, la lecture VP9/WebM dépend de codecs
système souvent absents. À la place, ffmpeg décode la vidéo en frames RGB24 que
l'on peint nous-mêmes — fiable pour n'importe quel codec source.

Le **son** est décodé par un second flux ffmpeg en PCM, envoyé à un ``QAudioSink``.
L'**horloge audio sert de référence** : les frames vidéo sont affichées au moment
indiqué par la position de lecture audio, ce qui garde l'image et le son en phase.
Si la source n'a pas d'audio, la vidéo est cadencée par ffmpeg (``-re``).
"""

from __future__ import annotations

import subprocess
import threading
import time
from typing import Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .ffmpeg_tools import VideoInfo, ffmpeg_path, format_time, no_window_kwargs

# Taille max de décodage de l'aperçu (l'affichage est ensuite mis à l'échelle).
PREVIEW_MAX_W = 720
PREVIEW_MAX_H = 480


def _even(n: int) -> int:
    n = int(n)
    return max(2, n - (n % 2))


def _preview_size(info: VideoInfo) -> tuple[int, int]:
    w, h = info.width, info.height
    if w <= 0 or h <= 0:
        return PREVIEW_MAX_W, _even(PREVIEW_MAX_W * 9 / 16)
    scale = min(PREVIEW_MAX_W / w, PREVIEW_MAX_H / h, 1.0)
    return _even(w * scale), _even(h * scale)


def _read_exact(stream, n: int) -> Optional[bytes]:
    """Lit exactement ``n`` octets (None si EOF avant)."""
    chunks = bytearray()
    while len(chunks) < n:
        chunk = stream.read(n - len(chunks))
        if not chunk:
            return None
        chunks += chunk
    return bytes(chunks)


class _Clock:
    """Horloge partagée (microsecondes), alimentée par le flux audio."""

    __slots__ = ("us",)

    def __init__(self) -> None:
        self.us = 0.0

    @property
    def seconds(self) -> float:
        return self.us / 1_000_000.0


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #
def _make_audio_format() -> tuple[Optional[object], Optional[QAudioFormat]]:
    """Choisit un périphérique et un format audio supportés."""
    device = QMediaDevices.defaultAudioOutput()
    if device.isNull():
        return None, None
    fmt = QAudioFormat()
    fmt.setSampleRate(48000)
    fmt.setChannelCount(2)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    if not device.isFormatSupported(fmt):
        fmt = device.preferredFormat()
    return device, fmt


def _pcm_format_name(fmt: QAudioFormat) -> str:
    """Nom du format PCM ffmpeg correspondant au format du sink."""
    sf = fmt.sampleFormat()
    return {
        QAudioFormat.SampleFormat.UInt8: "u8",
        QAudioFormat.SampleFormat.Int16: "s16le",
        QAudioFormat.SampleFormat.Int32: "s32le",
        QAudioFormat.SampleFormat.Float: "f32le",
    }.get(sf, "s16le")


class _AudioStream:
    """Décode l'audio (ffmpeg -> PCM) et le joue via QAudioSink (mode push).

    Vit dans le thread GUI (un QTimer pousse les données vers le sink). Un thread
    secondaire lit le PCM depuis ffmpeg dans un tampon. ``clock`` reflète la
    position de lecture (microsecondes) et sert de référence à la vidéo.
    """

    def __init__(self, path: str, start: float, muted: bool) -> None:
        self.clock = _Clock()
        self._path = path
        self._start = max(0.0, start)
        self._muted = muted
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._eof = False
        self._stop = False
        self._proc: Optional[subprocess.Popen] = None
        self._reader: Optional[threading.Thread] = None
        self._io = None
        self._sink: Optional[QAudioSink] = None
        self._device, self._fmt = _make_audio_format()
        self._timer = QTimer()
        self._timer.setInterval(8)
        self._timer.timeout.connect(self._pump)

    def start(self) -> bool:
        if self._device is None or self._fmt is None:
            return False
        exe = ffmpeg_path()
        if not exe:
            return False

        cmd = [exe, "-hide_banner", "-loglevel", "error"]
        if self._start > 0:
            cmd += ["-ss", f"{self._start:.3f}"]
        cmd += [
            "-i", self._path, "-vn",
            "-f", _pcm_format_name(self._fmt),
            "-ar", str(self._fmt.sampleRate()),
            "-ac", str(self._fmt.channelCount()),
            "pipe:1",
        ]
        try:
            self._proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                bufsize=0, **no_window_kwargs(),
            )
        except Exception:  # noqa: BLE001
            return False

        self._sink = QAudioSink(self._device, self._fmt)
        self._sink.setVolume(0.0 if self._muted else 1.0)
        self._io = self._sink.start()  # mode push : on écrit dans ce QIODevice
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._timer.start()
        return True

    def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        out = self._proc.stdout
        while not self._stop:
            data = out.read(16384)
            if not data:
                break
            with self._lock:
                self._buf += data
        with self._lock:
            self._eof = True

    def _pump(self) -> None:
        if self._sink is None or self._io is None:
            return
        self.clock.us = float(self._sink.processedUSecs())
        free = self._sink.bytesFree()
        if free <= 0:
            return
        with self._lock:
            n = min(free, len(self._buf))
            chunk = bytes(self._buf[:n]) if n else b""
            if n:
                del self._buf[:n]
            done = self._eof and not self._buf
        if chunk:
            self._io.write(chunk)
        if done:
            self._timer.stop()

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        if self._sink is not None:
            self._sink.setVolume(0.0 if muted else 1.0)

    def stop(self) -> None:
        self._stop = True
        self._timer.stop()
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except Exception:  # noqa: BLE001
                pass
        if self._reader is not None:
            self._reader.join(timeout=1.0)
        if self._sink is not None:
            try:
                self._sink.stop()
            except Exception:  # noqa: BLE001
                pass
        self._sink = None
        self._io = None
        self._proc = None


# --------------------------------------------------------------------------- #
# Décodage vidéo
# --------------------------------------------------------------------------- #
class _DecodeWorker(QThread):
    """Décode des frames via ffmpeg et les émet en QImage.

    * Lecture avec audio : ``clock`` fournit la position audio ; chaque frame est
      affichée quand l'horloge atteint son horodatage (synchronisation A/V).
    * Lecture sans audio : ``-re`` cadence ffmpeg à la vitesse native.
    * Image unique (``single_frame``) : décode une seule frame à ``start_sec``.
    """

    frame_ready = Signal(QImage)
    position = Signal(float)        # position absolue en secondes
    ended = Signal(bool)            # True si fin naturelle (EOF), False si arrêt

    def __init__(
        self,
        video_path: str,
        start_sec: float,
        fps: float,
        out_w: int,
        out_h: int,
        realtime: bool,
        single_frame: bool,
        clock: Optional[_Clock] = None,
    ) -> None:
        super().__init__()
        self._path = video_path
        self._start = max(0.0, start_sec)
        self._fps = fps if fps and fps > 0 else 25.0
        self._w = out_w
        self._h = out_h
        self._realtime = realtime
        self._single = single_frame
        self._clock = clock
        self._stop = False
        self._proc: Optional[subprocess.Popen] = None

    def stop(self) -> None:
        self._stop = True
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass

    def run(self) -> None:
        exe = ffmpeg_path()
        if not exe:
            self.ended.emit(False)
            return

        cmd = [exe, "-hide_banner", "-loglevel", "error"]
        if self._start > 0:
            cmd += ["-ss", f"{self._start:.3f}"]
        # -re seulement si la cadence n'est pas pilotée par l'horloge audio.
        if self._realtime and self._clock is None:
            cmd += ["-re"]
        cmd += ["-i", self._path, "-an", "-vf", f"scale={self._w}:{self._h}"]
        if self._single:
            cmd += ["-frames:v", "1"]
        cmd += ["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]

        try:
            self._proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                bufsize=0, **no_window_kwargs(),
            )
        except Exception:  # noqa: BLE001
            self.ended.emit(False)
            return

        frame_bytes = self._w * self._h * 3
        frame_index = 0
        natural = True
        frame_period = 1.0 / self._fps
        assert self._proc.stdout is not None
        while not self._stop:
            data = _read_exact(self._proc.stdout, frame_bytes)
            if data is None:
                break
            image = QImage(
                data, self._w, self._h, self._w * 3, QImage.Format.Format_RGB888
            ).copy()

            if not self._single and self._clock is not None:
                # Cadence sur l'horloge audio, avec garde-fou si l'audio cale.
                target = frame_index * frame_period
                deadline = time.monotonic() + frame_period + 0.25
                while (not self._stop and self._clock.seconds < target
                       and time.monotonic() < deadline):
                    self.msleep(2)

            self.frame_ready.emit(image)
            if not self._single:
                self.position.emit(self._start + frame_index * frame_period)
            frame_index += 1
            if self._single:
                break

        if self._stop:
            natural = False
        try:
            if self._proc.poll() is None:
                self._proc.terminate()
            self._proc.wait(timeout=2)
        except Exception:  # noqa: BLE001
            try:
                self._proc.kill()
            except Exception:  # noqa: BLE001
                pass
        self.ended.emit(natural)


class _Surface(QWidget):
    """Surface noire qui peint la dernière frame en conservant le ratio."""

    def __init__(self) -> None:
        super().__init__()
        self._image: Optional[QImage] = None
        self._placeholder = "Sélectionnez une vidéo pour l'aperçu"
        self.setMinimumSize(320, 200)

    def set_image(self, image: QImage) -> None:
        self._image = image
        self.update()

    def clear(self, text: str = "Sélectionnez une vidéo pour l'aperçu") -> None:
        self._image = None
        self._placeholder = text
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt signature)
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0b0c0f"))
        if self._image and not self._image.isNull():
            scaled = self._image.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawImage(x, y, scaled)
        else:
            painter.setPen(QColor("#6b7280"))
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder
            )


class VideoPreview(QWidget):
    """Widget d'aperçu : surface + lecture/pause + curseur + temps + son."""

    SLIDER_RANGE = 1000

    def __init__(self) -> None:
        super().__init__()
        self._info: Optional[VideoInfo] = None
        self._pw = PREVIEW_MAX_W
        self._ph = PREVIEW_MAX_H
        self._playing = False
        self._position = 0.0
        self._scrubbing = False
        self._resume_after_scrub = False
        self._muted = False
        self._worker: Optional[_DecodeWorker] = None
        self._audio: Optional[_AudioStream] = None

        self.surface = _Surface()

        self.play_btn = QPushButton("▶")
        self.play_btn.setObjectName("playButton")
        self.play_btn.setFixedSize(40, 40)
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.clicked.connect(self.toggle)
        self.play_btn.setEnabled(False)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, self.SLIDER_RANGE)
        self.slider.setEnabled(False)
        self.slider.sliderPressed.connect(self._on_slider_pressed)
        self.slider.sliderMoved.connect(self._on_slider_moved)
        self.slider.sliderReleased.connect(self._on_slider_released)

        self.time_label = QLabel("00:00 / 00:00")
        self.time_label.setObjectName("timeLabel")

        self.mute_btn = QPushButton("🔊")
        self.mute_btn.setObjectName("iconButton")
        self.mute_btn.setFixedSize(34, 34)
        self.mute_btn.setCheckable(True)
        self.mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mute_btn.setToolTip("Couper le son")
        self.mute_btn.setEnabled(False)
        self.mute_btn.clicked.connect(self._toggle_mute)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(10)
        controls.addWidget(self.play_btn)
        controls.addWidget(self.slider, 1)
        controls.addWidget(self.time_label)
        controls.addWidget(self.mute_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.surface, 1)
        layout.addLayout(controls)

        # Aperçu d'image différé pendant le scrub (évite de relancer ffmpeg
        # à chaque pixel de déplacement du curseur).
        self._scrub_timer = QTimer(self)
        self._scrub_timer.setSingleShot(True)
        self._scrub_timer.setInterval(60)
        self._scrub_timer.timeout.connect(self._do_scrub_frame)
        self._scrub_target = 0.0

    # --------------------------------------------------------------------- #
    # API publique
    # --------------------------------------------------------------------- #
    def set_source(self, info: Optional[VideoInfo]) -> None:
        """Charge une vidéo (ou None pour vider l'aperçu)."""
        self._stop_worker()
        self._stop_audio()
        self._playing = False
        self._position = 0.0
        self._info = info
        self.play_btn.setText("▶")

        if info is None or info.duration <= 0 or not ffmpeg_path():
            self.play_btn.setEnabled(False)
            self.slider.setEnabled(False)
            self.mute_btn.setEnabled(False)
            self._set_slider_value(0)
            self.time_label.setText("00:00 / 00:00")
            self.surface.clear()
            return

        self._pw, self._ph = _preview_size(info)
        self.play_btn.setEnabled(True)
        self.slider.setEnabled(True)
        self.mute_btn.setEnabled(bool(info.has_audio))
        self.mute_btn.setToolTip(
            "Couper le son" if info.has_audio else "Vidéo sans piste audio"
        )
        self._set_slider_value(0)
        self.time_label.setText(f"00:00 / {format_time(info.duration)}")
        # Affiche la première image, à l'arrêt.
        self._start_worker(0.0, realtime=False, single_frame=True)

    def stop(self) -> None:
        """Stoppe toute lecture/décodage (à l'arrêt de l'app, par ex.)."""
        self._scrub_timer.stop()
        self._stop_worker()
        self._stop_audio()
        self._playing = False
        self.play_btn.setText("▶")

    def toggle(self) -> None:
        if not self._info:
            return
        if self._playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        if not self._info or self._info.duration <= 0:
            return
        # Si on est à la fin, on repart du début.
        if self._position >= self._info.duration - 0.05:
            self._position = 0.0
        self._playing = True
        self.play_btn.setText("⏸")
        clock = self._start_audio(self._position)
        self._start_worker(
            self._position, realtime=True, single_frame=False, clock=clock
        )

    def pause(self) -> None:
        self._playing = False
        self.play_btn.setText("▶")
        self._stop_worker()
        self._stop_audio()

    # --------------------------------------------------------------------- #
    # Gestion des flux (vidéo + audio)
    # --------------------------------------------------------------------- #
    def _start_worker(
        self, start: float, realtime: bool, single_frame: bool,
        clock: Optional[_Clock] = None,
    ) -> None:
        if not self._info:
            return
        self._stop_worker()
        worker = _DecodeWorker(
            self._info.path, start, self._info.fps,
            self._pw, self._ph, realtime, single_frame, clock,
        )
        worker.frame_ready.connect(self.surface.set_image)
        worker.position.connect(self._on_position)
        worker.ended.connect(self._on_ended)
        self._worker = worker
        worker.start()

    def _stop_worker(self) -> None:
        worker = self._worker
        if worker is not None:
            self._worker = None
            try:
                worker.frame_ready.disconnect(self.surface.set_image)
                worker.position.disconnect(self._on_position)
                worker.ended.disconnect(self._on_ended)
            except (RuntimeError, TypeError):
                pass
            worker.stop()
            worker.wait(1500)

    def _start_audio(self, start: float) -> Optional[_Clock]:
        self._stop_audio()
        if not self._info or not self._info.has_audio or not ffmpeg_path():
            return None
        stream = _AudioStream(self._info.path, start, self._muted)
        if stream.start():
            self._audio = stream
            return stream.clock
        return None

    def _stop_audio(self) -> None:
        if self._audio is not None:
            self._audio.stop()
            self._audio = None

    def _toggle_mute(self) -> None:
        self._muted = self.mute_btn.isChecked()
        self.mute_btn.setText("🔇" if self._muted else "🔊")
        self.mute_btn.setToolTip("Activer le son" if self._muted else "Couper le son")
        if self._audio is not None:
            self._audio.set_muted(self._muted)

    # --------------------------------------------------------------------- #
    # Signaux du worker
    # --------------------------------------------------------------------- #
    def _on_position(self, seconds: float) -> None:
        if self._scrubbing or not self._info:
            return
        self._position = min(seconds, self._info.duration)
        self._sync_slider_to_position()

    def _on_ended(self, natural: bool) -> None:
        # Fin naturelle d'une lecture = on a atteint la fin du fichier.
        if natural and self._playing and self._info:
            self._playing = False
            self.play_btn.setText("▶")
            self._position = self._info.duration
            self._sync_slider_to_position()
            self._stop_audio()

    # --------------------------------------------------------------------- #
    # Curseur (slider)
    # --------------------------------------------------------------------- #
    def _on_slider_pressed(self) -> None:
        if not self._info:
            return
        self._scrubbing = True
        self._resume_after_scrub = self._playing
        if self._playing:
            # On stoppe la lecture (vidéo + audio) sans changer l'état "lecture".
            self._stop_worker()
            self._stop_audio()

    def _on_slider_moved(self, value: int) -> None:
        if not self._info:
            return
        sec = value / self.SLIDER_RANGE * self._info.duration
        self.time_label.setText(
            f"{format_time(sec)} / {format_time(self._info.duration)}"
        )
        self._scrub_target = sec
        self._scrub_timer.start()

    def _on_slider_released(self) -> None:
        if not self._info:
            self._scrubbing = False
            return
        self._scrub_timer.stop()
        sec = self.slider.value() / self.SLIDER_RANGE * self._info.duration
        self._position = sec
        self._scrubbing = False
        if self._resume_after_scrub:
            self.play()
        else:
            self._start_worker(sec, realtime=False, single_frame=True)
        self.time_label.setText(
            f"{format_time(sec)} / {format_time(self._info.duration)}"
        )

    def _do_scrub_frame(self) -> None:
        if self._info and self._scrubbing:
            self._start_worker(self._scrub_target, realtime=False, single_frame=True)

    # --------------------------------------------------------------------- #
    # Helpers slider/temps
    # --------------------------------------------------------------------- #
    def _set_slider_value(self, value: int) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)

    def _sync_slider_to_position(self) -> None:
        if not self._info or self._info.duration <= 0:
            return
        value = int(self._position / self._info.duration * self.SLIDER_RANGE)
        self._set_slider_value(max(0, min(self.SLIDER_RANGE, value)))
        self.time_label.setText(
            f"{format_time(self._position)} / {format_time(self._info.duration)}"
        )
