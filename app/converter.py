"""Conversion VP9 -> H.264 via ffmpeg, dans un thread, avec progression.

La conversion **respecte la résolution et la cadence (fps) d'origine** : aucun
filtre de redimensionnement ni de changement de fps n'est appliqué. Seul le codec
vidéo est ré-encodé en H.264 (libx264), et l'audio est géré selon les réglages.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal

from .ffmpeg_tools import VideoInfo, ffmpeg_path, no_window_kwargs

PRESETS = [
    "ultrafast", "superfast", "veryfast", "faster", "fast",
    "medium", "slow", "slower", "veryslow",
]
AUDIO_MODES = ("aac", "copy", "none")
CONTAINERS = ("mp4", "mkv")

# Formats de sortie (codec vidéo) et leurs libellés.
CODECS = ("h264", "hevc")
CODEC_LABELS = {"h264": "H.264", "hevc": "H.265 (HEVC)"}

# Backends d'encodage : CPU (logiciel) + GPU (matériel), par préférence.
GPU_BACKENDS = ("nvenc", "qsv", "amf")
BACKEND_LABELS = {
    "auto": "Automatique (GPU si dispo)",
    "nvenc": "GPU — NVIDIA NVENC",
    "qsv": "GPU — Intel Quick Sync",
    "amf": "GPU — AMD AMF",
    "cpu": "CPU (logiciel)",
}

# Encodeurs matériels candidats (tous formats) testés à la détection.
HW_CANDIDATES = (
    "h264_nvenc", "h264_qsv", "h264_amf",
    "hevc_nvenc", "hevc_qsv", "hevc_amf",
)


def cpu_encoder(codec: str) -> str:
    return "libx265" if codec == "hevc" else "libx264"


def is_hevc(encoder: str) -> bool:
    return encoder == "libx265" or encoder.startswith("hevc_")


@dataclass
class ConvertSettings:
    crf: int = 21               # qualité (plus bas = meilleure qualité/plus gros)
    preset: str = "medium"      # compromis vitesse/compression
    encoder: str = "auto"       # 'auto' | 'libx264' | 'h264_nvenc' | 'h264_qsv' | 'h264_amf'
    audio_mode: str = "aac"     # 'aac' (ré-encode) | 'copy' | 'none'
    audio_bitrate: str = "192k"
    container: str = "mp4"      # 'mp4' | 'mkv'
    output_dir: Optional[str] = None  # None = à côté du fichier source
    overwrite: bool = False     # écraser si la cible existe déjà


@dataclass
class ConversionJob:
    info: VideoInfo
    output_path: str

    @property
    def input_path(self) -> str:
        return self.info.path


def build_output_path(input_path: str, settings: ConvertSettings) -> str:
    """Calcule un chemin de sortie sûr (jamais d'écrasement de la source)."""
    src = Path(input_path)
    out_dir = Path(settings.output_dir) if settings.output_dir else src.parent
    ext = "." + settings.container
    candidate = out_dir / (src.stem + ext)

    # Ne jamais écrire par-dessus la source (même nom + même extension).
    if candidate.resolve() == src.resolve():
        candidate = out_dir / (src.stem + "_h264" + ext)

    if settings.overwrite:
        return str(candidate)

    # Sinon, on évite d'écraser un fichier existant : suffixe incrémental.
    if not candidate.exists():
        return str(candidate)
    i = 1
    while True:
        alt = out_dir / f"{src.stem} ({i}){ext}"
        if not alt.exists() and alt.resolve() != src.resolve():
            return str(alt)
        i += 1


# --------------------------------------------------------------------------- #
# Encodeurs : mapping qualité/préréglage par moteur (CPU/GPU)
# --------------------------------------------------------------------------- #
def _nvenc_preset(preset: str) -> str:
    return {
        "ultrafast": "p1", "superfast": "p1", "veryfast": "p2", "faster": "p3",
        "fast": "p4", "medium": "p4", "slow": "p5", "slower": "p6", "veryslow": "p7",
    }.get(preset, "p4")


def _qsv_preset(preset: str) -> str:
    # QSV accepte veryfast..veryslow ; on rabat les plus rapides.
    return "veryfast" if preset in ("ultrafast", "superfast") else preset


def _amf_quality(preset: str) -> str:
    if preset in ("ultrafast", "superfast", "veryfast", "faster", "fast"):
        return "speed"
    if preset in ("slow", "slower", "veryslow"):
        return "quality"
    return "balanced"


def _video_args(settings: ConvertSettings) -> list[str]:
    """Arguments vidéo ffmpeg selon l'encodeur. Résolution/fps jamais modifiés.

    Gère H.264 et H.265 (HEVC), en CPU (libx264/libx265) ou GPU
    (NVENC / Quick Sync / AMF) — le suffixe de l'encodeur détermine le moteur.
    """
    crf = str(settings.crf)
    enc = settings.encoder
    if enc.endswith("_nvenc"):  # NVIDIA (GPU) — h264_nvenc / hevc_nvenc
        return ["-c:v", enc, "-preset", _nvenc_preset(settings.preset),
                "-tune", "hq", "-rc", "vbr", "-cq", crf, "-b:v", "0",
                "-pix_fmt", "yuv420p"]
    if enc.endswith("_qsv"):    # Intel Quick Sync (GPU)
        return ["-c:v", enc, "-preset", _qsv_preset(settings.preset),
                "-global_quality", crf]
    if enc.endswith("_amf"):    # AMD (GPU)
        args = ["-c:v", enc, "-quality", _amf_quality(settings.preset),
                "-rc", "cqp", "-qp_i", crf, "-qp_p", crf]
        if enc == "h264_amf":   # B-frames QP : H.264 uniquement
            args += ["-qp_b", crf]
        return args + ["-pix_fmt", "yuv420p"]
    # CPU logiciel : libx264 / libx265 (compression maximale).
    cpu = enc if enc in ("libx264", "libx265") else "libx264"
    return ["-c:v", cpu, "-crf", crf, "-preset", settings.preset,
            "-pix_fmt", "yuv420p"]


def resolve_encoder(codec: str, backend: str, available_hw: list[str]) -> str:
    """Résout (format, backend) vers un encodeur ffmpeg concret.

    ``codec`` : 'h264' | 'hevc' ; ``backend`` : 'auto' | 'nvenc' | 'qsv' |
    'amf' | 'cpu'. 'auto' choisit le meilleur GPU dispo, sinon le CPU.
    """
    if backend == "cpu":
        return cpu_encoder(codec)
    if backend == "auto":
        for b in GPU_BACKENDS:
            enc = f"{codec}_{b}"
            if enc in available_hw:
                return enc
        return cpu_encoder(codec)
    return f"{codec}_{backend}"


def _compiled_encoders() -> set[str]:
    """Encodeurs matériels compilés dans ce ffmpeg (rapide, sans test GPU)."""
    exe = ffmpeg_path()
    if not exe:
        return set()
    try:
        out = subprocess.run(
            [exe, "-hide_banner", "-encoders"],
            capture_output=True, text=True, **no_window_kwargs(),
        )
    except Exception:  # noqa: BLE001
        return set()
    return {name for name in HW_CANDIDATES if name in out.stdout}


def test_encoder(name: str) -> bool:
    """Teste réellement un encodeur (court encodage de synthèse)."""
    exe = ffmpeg_path()
    if not exe:
        return False
    # 320x240 : au-dessus de la taille minimale des encodeurs matériels (NVENC
    # rejette les très petites résolutions).
    cmd = [exe, "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10:duration=0.3",
           "-c:v", name, "-f", "null", "-"]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=25, **no_window_kwargs())
        return res.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def detect_hw_encoders() -> list[str]:
    """Liste des encodeurs GPU réellement utilisables sur cette machine."""
    compiled = _compiled_encoders()
    return [name for name in HW_CANDIDATES if name in compiled and test_encoder(name)]


def build_command(job: ConversionJob, settings: ConvertSettings) -> list[str]:
    """Construit la ligne de commande ffmpeg pour un job."""
    exe = ffmpeg_path() or "ffmpeg"
    cmd = [
        exe, "-hide_banner", "-loglevel", "error", "-y",
        "-i", job.input_path,
    ]
    # Vidéo : H.264 (CPU ou GPU selon l'encodeur), résolution et fps inchangés.
    cmd += _video_args(settings)

    if settings.audio_mode == "none":
        cmd += ["-an"]
    elif settings.audio_mode == "copy":
        cmd += ["-c:a", "copy"]
    else:  # aac
        cmd += ["-c:a", "aac", "-b:a", settings.audio_bitrate]

    if settings.container == "mp4":
        cmd += ["-movflags", "+faststart"]
        if is_hevc(settings.encoder):
            # Tag HEVC pour la compatibilité des lecteurs (QuickTime, etc.).
            cmd += ["-tag:v", "hvc1"]

    # Progression lisible sur stdout.
    cmd += ["-progress", "pipe:1", "-nostats", job.output_path]
    return cmd


def _parse_out_time(line: str) -> Optional[float]:
    """Extrait les secondes d'une ligne ``out_time=HH:MM:SS.micro``."""
    value = line.split("=", 1)[1].strip()
    if not value or value == "N/A":
        return None
    try:
        h, m, s = value.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except ValueError:
        return None


class ConversionWorker(QThread):
    """Convertit une liste de jobs séquentiellement, avec progression."""

    job_started = Signal(int, str)            # index, nom de fichier
    job_progress = Signal(int, float)         # index, pourcentage 0..100
    job_finished = Signal(int, bool, str)     # index, succès, message
    all_finished = Signal(int, int, bool)     # ok, échecs, annulé

    def __init__(self, jobs: list[ConversionJob], settings: ConvertSettings) -> None:
        super().__init__()
        self._jobs = jobs
        self._settings = settings
        self._cancel = False
        self._proc: Optional[subprocess.Popen] = None

    def cancel(self) -> None:
        self._cancel = True
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass

    def run(self) -> None:
        ok = 0
        failed = 0

        for index, job in enumerate(self._jobs):
            if self._cancel:
                break
            self.job_started.emit(index, os.path.basename(job.input_path))
            success, message = self._run_job(index, job)
            if self._cancel and not success:
                # Annulation pendant ce job : on nettoie la sortie partielle.
                self._cleanup_partial(job.output_path)
                break
            if success:
                ok += 1
            else:
                failed += 1
            self.job_finished.emit(index, success, message)

        self.all_finished.emit(ok, failed, self._cancel)

    def _run_job(self, index: int, job: ConversionJob) -> tuple[bool, str]:
        cmd = build_command(job, self._settings)
        duration = job.info.duration if job.info.duration > 0 else 0.0

        try:
            os.makedirs(os.path.dirname(job.output_path) or ".", exist_ok=True)
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                **no_window_kwargs(),
            )
        except Exception as exc:  # noqa: BLE001
            return False, f"Lancement de ffmpeg impossible : {exc}"

        assert self._proc.stdout is not None
        for line in self._proc.stdout:
            if self._cancel:
                break
            line = line.strip()
            if line.startswith("out_time="):
                seconds = _parse_out_time(line)
                if seconds is not None and duration > 0:
                    percent = max(0.0, min(100.0, seconds / duration * 100.0))
                    self.job_progress.emit(index, percent)
            elif line == "progress=end":
                self.job_progress.emit(index, 100.0)

        self._proc.wait()
        return_code = self._proc.returncode
        stderr_text = ""
        try:
            if self._proc.stderr is not None:
                stderr_text = self._proc.stderr.read().strip()
        except Exception:  # noqa: BLE001
            pass
        self._proc = None

        if self._cancel:
            return False, "Annulé."
        if return_code == 0:
            return True, "Terminé."
        # Message d'erreur concis (dernière ligne pertinente de ffmpeg).
        last = stderr_text.splitlines()[-1] if stderr_text else ""
        return False, last or f"ffmpeg a échoué (code {return_code})."

    @staticmethod
    def _cleanup_partial(path: str) -> None:
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass
