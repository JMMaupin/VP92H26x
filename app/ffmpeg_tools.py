"""Localisation, sondage (ffprobe) et téléchargement portable de ffmpeg.

Tout est conçu pour fonctionner sans installation système : on cherche d'abord
un ffmpeg embarqué dans le dossier ``bin/`` de l'application, puis dans le PATH,
puis dans les emplacements d'installation courants. Si rien n'est trouvé, on peut
télécharger une build statique dans ``bin/``.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

# Racine de l'app (dossier parent du package) et dossier bin embarqué.
APP_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = APP_DIR / "bin"

# Build statique Windows (ffmpeg + ffprobe, support libx264 et décodage VP9).
FFMPEG_WIN_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

IS_WINDOWS = os.name == "nt"


def _exe(name: str) -> str:
    return name + (".exe" if IS_WINDOWS else "")


def no_window_kwargs() -> dict:
    """kwargs subprocess pour ne pas faire apparaître de console sous Windows."""
    if IS_WINDOWS:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        return {
            "startupinfo": startupinfo,
            "creationflags": subprocess.CREATE_NO_WINDOW,
        }
    return {}


def _common_locations(name: str) -> list[Path]:
    """Emplacements d'installation *dédiés* à ffmpeg (winget / choco / manuel).

    On reste volontairement conservateur : on ne fait PAS de recherche large dans
    « Program Files », car de nombreux logiciels (SolidWorks, Topaz, navigateurs…)
    embarquent un ffmpeg partiel sans encodeur libx264. On ne retient que les
    installations ffmpeg autonomes.
    """
    exe = _exe(name)
    found: list[Path] = []
    if not IS_WINDOWS:
        return found

    local = os.environ.get("LOCALAPPDATA", "")
    roots: list[Path] = []
    if local:
        # winget installe Gyan.FFmpeg ici.
        roots.append(Path(local) / "Microsoft" / "WinGet" / "Packages")
    roots.append(Path("C:/ffmpeg"))
    roots.append(Path(os.environ.get("ProgramData", "C:/ProgramData")) / "chocolatey" / "bin")

    for root in roots:
        if not root.exists():
            continue
        try:
            direct = root / exe
            if direct.exists():
                found.append(direct)
            # Sous-dossiers bin/ uniquement (build ffmpeg classique).
            for cand in root.glob(f"*/**/bin/{exe}"):
                # On exige que ffmpeg ET ffprobe cohabitent (paire cohérente).
                if (cand.parent / _exe("ffprobe")).exists() and \
                   (cand.parent / _exe("ffmpeg")).exists():
                    found.append(cand)
        except OSError:
            continue
    return found


def find_tool(name: str) -> Optional[str]:
    """Retourne le chemin de l'exécutable ``name`` (ffmpeg/ffprobe) ou None."""
    # 1. Build embarquée dans bin/.
    bundled = BIN_DIR / _exe(name)
    if bundled.exists():
        return str(bundled)
    # 2. PATH.
    on_path = shutil.which(name)
    if on_path:
        return on_path
    # 3. Emplacements courants.
    for cand in _common_locations(name):
        if cand.exists():
            return str(cand)
    return None


def ffmpeg_path() -> Optional[str]:
    return find_tool("ffmpeg")


def ffprobe_path() -> Optional[str]:
    return find_tool("ffprobe")


def tools_available() -> bool:
    return bool(ffmpeg_path() and ffprobe_path())


# --------------------------------------------------------------------------- #
# Sondage des métadonnées
# --------------------------------------------------------------------------- #
@dataclass
class VideoInfo:
    path: str
    width: int = 0
    height: int = 0
    fps: float = 0.0
    duration: float = 0.0  # secondes
    vcodec: str = ""
    acodec: Optional[str] = None
    size_bytes: int = 0

    @property
    def has_audio(self) -> bool:
        return self.acodec is not None

    @property
    def resolution(self) -> str:
        if self.width and self.height:
            return f"{self.width}×{self.height}"
        return "?"

    @property
    def fps_text(self) -> str:
        if self.fps <= 0:
            return "?"
        # Affichage propre : entier si rond, sinon une décimale.
        if abs(self.fps - round(self.fps)) < 0.02:
            return f"{round(self.fps)} fps"
        return f"{self.fps:.2f} fps"

    @property
    def duration_text(self) -> str:
        return format_time(self.duration)

    @property
    def summary(self) -> str:
        codec = (self.vcodec or "?").upper()
        return f"{codec} · {self.resolution} · {self.fps_text} · {self.duration_text}"


def _parse_fraction(value: str) -> float:
    if not value:
        return 0.0
    if "/" in value:
        num, _, den = value.partition("/")
        try:
            den_f = float(den)
            return float(num) / den_f if den_f else 0.0
        except ValueError:
            return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def probe(path: str) -> VideoInfo:
    """Sonde un fichier vidéo avec ffprobe et retourne ses métadonnées."""
    info = VideoInfo(path=path)
    try:
        info.size_bytes = os.path.getsize(path)
    except OSError:
        pass

    exe = ffprobe_path()
    if not exe:
        raise RuntimeError("ffprobe introuvable.")

    cmd = [
        exe, "-v", "error",
        "-print_format", "json",
        "-show_format", "-show_streams",
        path,
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, **no_window_kwargs()
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "Échec du sondage ffprobe.")

    data = json.loads(proc.stdout or "{}")

    fmt = data.get("format", {})
    info.duration = _parse_fraction(fmt.get("duration", "0"))

    for stream in data.get("streams", []):
        kind = stream.get("codec_type")
        if kind == "video" and not info.vcodec:
            info.vcodec = stream.get("codec_name", "")
            info.width = int(stream.get("width") or 0)
            info.height = int(stream.get("height") or 0)
            fps = _parse_fraction(stream.get("avg_frame_rate", "0"))
            if fps <= 0:
                fps = _parse_fraction(stream.get("r_frame_rate", "0"))
            info.fps = fps
            if info.duration <= 0:
                info.duration = _parse_fraction(stream.get("duration", "0"))
        elif kind == "audio" and info.acodec is None:
            info.acodec = stream.get("codec_name", "")

    return info


def format_time(seconds: float) -> str:
    """Formate une durée en H:MM:SS ou MM:SS."""
    if seconds is None or seconds < 0 or seconds != seconds:  # NaN-safe
        seconds = 0
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


# --------------------------------------------------------------------------- #
# Téléchargement d'une build portable
# --------------------------------------------------------------------------- #
def download_ffmpeg(progress: Optional[Callable[[str, float], None]] = None) -> bool:
    """Télécharge une build statique de ffmpeg dans ``bin/``.

    ``progress`` est appelé avec (message, fraction 0..1). fraction < 0 = indéfini.
    Retourne True si ffmpeg ET ffprobe sont disponibles à la fin.
    """
    def report(msg: str, frac: float = -1.0) -> None:
        if progress:
            progress(msg, frac)

    if not IS_WINDOWS:
        report("Téléchargement automatique disponible sous Windows uniquement.", -1)
        return tools_available()

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    report("Connexion au serveur ffmpeg…", -1)

    try:
        req = urllib.request.Request(
            FFMPEG_WIN_URL, headers={"User-Agent": "VP92H264/1.0"}
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length", 0))
            buffer = io.BytesIO()
            downloaded = 0
            chunk_size = 256 * 1024
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                buffer.write(chunk)
                downloaded += len(chunk)
                if total:
                    frac = downloaded / total
                    mb = downloaded / (1024 * 1024)
                    tot_mb = total / (1024 * 1024)
                    report(f"Téléchargement… {mb:.0f} / {tot_mb:.0f} Mo", frac)
                else:
                    report(f"Téléchargement… {downloaded / (1024 * 1024):.0f} Mo", -1)
    except Exception as exc:  # noqa: BLE001 - on remonte un message lisible
        report(f"Échec du téléchargement : {exc}", -1)
        return False

    report("Extraction…", -1)
    try:
        buffer.seek(0)
        with zipfile.ZipFile(buffer) as zf:
            members = zf.namelist()
            for tool in ("ffmpeg.exe", "ffprobe.exe"):
                match = next(
                    (m for m in members if m.replace("\\", "/").endswith(f"/bin/{tool}")),
                    None,
                )
                if match is None:
                    match = next((m for m in members if m.endswith(tool)), None)
                if match is None:
                    report(f"{tool} introuvable dans l'archive.", -1)
                    return False
                with zf.open(match) as src, open(BIN_DIR / tool, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    except Exception as exc:  # noqa: BLE001
        report(f"Échec de l'extraction : {exc}", -1)
        return False

    ok = tools_available()
    report("ffmpeg prêt." if ok else "Installation incomplète.", 1.0 if ok else -1)
    return ok


if __name__ == "__main__":
    # Permet : python -m app.ffmpeg_tools  -> télécharge ffmpeg avec progression CLI.
    def _cli(msg: str, frac: float) -> None:
        bar = f" [{frac * 100:5.1f}%]" if frac >= 0 else ""
        print(f"{msg}{bar}")

    if tools_available():
        print(f"ffmpeg : {ffmpeg_path()}")
        print(f"ffprobe: {ffprobe_path()}")
    else:
        ok = download_ffmpeg(_cli)
        sys.exit(0 if ok else 1)
