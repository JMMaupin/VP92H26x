"""Fenêtre principale : file d'attente, aperçu, réglages et conversion."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, BRAND, WINDOW_TITLE
from .converter import (
    BACKEND_LABELS,
    CODEC_LABELS,
    GPU_BACKENDS,
    PRESETS,
    ConversionJob,
    ConversionWorker,
    ConvertSettings,
    build_output_path,
    detect_hw_encoders,
    resolve_encoder,
)
from .ffmpeg_tools import (
    VideoInfo,
    download_ffmpeg,
    ffmpeg_path,
    probe,
    tools_available,
)
from .preview import VideoPreview

ASSETS = Path(__file__).resolve().parent.parent / "assets"

VIDEO_EXTS = {
    ".webm", ".mkv", ".mp4", ".mov", ".avi", ".m4v",
    ".ogv", ".ogg", ".flv", ".wmv", ".ts", ".mpg", ".mpeg", ".gif",
}

PATH_ROLE = Qt.ItemDataRole.UserRole

COL_FILE, COL_SOURCE, COL_STATUS = 0, 1, 2


# --------------------------------------------------------------------------- #
# Workers auxiliaires
# --------------------------------------------------------------------------- #
class ProbeWorker(QThread):
    """Sonde une liste de fichiers en arrière-plan."""

    probed = Signal(str, object, str)  # path, VideoInfo|None, message d'erreur

    def __init__(self, paths: list[str]) -> None:
        super().__init__()
        self._paths = paths

    def run(self) -> None:
        for path in self._paths:
            try:
                info = probe(path)
                self.probed.emit(path, info, "")
            except Exception as exc:  # noqa: BLE001
                self.probed.emit(path, None, str(exc))


class DownloadWorker(QThread):
    """Télécharge ffmpeg en arrière-plan (pour le bandeau d'installation)."""

    progress = Signal(str, float)
    done = Signal(bool)

    def run(self) -> None:
        ok = download_ffmpeg(lambda msg, frac: self.progress.emit(msg, frac))
        self.done.emit(ok)


class EncoderDetector(QThread):
    """Détecte les encodeurs GPU utilisables (en arrière-plan)."""

    detected = Signal(list)

    def run(self) -> None:
        self.detected.emit(detect_hw_encoders())


# --------------------------------------------------------------------------- #
# Fenêtre principale
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        icon_file = ASSETS / "icon.ico"
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))
        self.resize(1160, 740)
        self.setMinimumSize(940, 600)
        self.setAcceptDrops(True)

        self._paths: set[str] = set()
        self._infos: dict[str, VideoInfo] = {}
        self._probe_workers: set[ProbeWorker] = set()
        self._conv: Optional[ConversionWorker] = None
        self._download: Optional[DownloadWorker] = None
        self._detector: Optional[EncoderDetector] = None
        self._hw_encoders: list[str] = []
        self._job_rows: list[int] = []
        self._job_percent: list[float] = []

        self._build_ui()
        self._update_actions()
        if not tools_available():
            self._show_ffmpeg_banner()
        else:
            self._start_encoder_detection()

    # ------------------------------------------------------------------ #
    # Construction de l'UI
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(14)

        outer.addLayout(self._build_header())

        # Bandeau ffmpeg (masqué par défaut).
        self.banner = self._build_banner()
        self.banner.hide()
        outer.addWidget(self.banner)

        # Zone centrale : file d'attente | aperçu.
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(14)
        splitter.addWidget(self._build_queue_panel())
        splitter.addWidget(self._build_preview_panel())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([540, 500])
        outer.addWidget(splitter, 1)

        outer.addWidget(self._build_settings_panel())
        outer.addLayout(self._build_footer())

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        logo = QLabel()
        icon_png = ASSETS / "icon.png"
        if icon_png.exists():
            logo.setPixmap(
                QPixmap(str(icon_png)).scaled(
                    40, 40,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(QLabel(APP_NAME, objectName="appTitle"))
        titles.addWidget(QLabel(
            "Conversion par lot · résolution et fps d'origine conservés",
            objectName="appSubtitle",
        ))
        brand = QLabel(BRAND, objectName="brandLabel")
        brand.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        header.addWidget(logo)
        header.addSpacing(10)
        header.addLayout(titles)
        header.addStretch(1)
        header.addWidget(brand)
        return header

    def _build_banner(self) -> QFrame:
        banner = QFrame(objectName="banner")
        lay = QHBoxLayout(banner)
        lay.setContentsMargins(14, 10, 14, 10)
        self.banner_label = QLabel("ffmpeg est requis pour convertir et prévisualiser.")
        self.banner_progress = QProgressBar()
        self.banner_progress.setRange(0, 100)
        self.banner_progress.setFixedWidth(160)
        self.banner_progress.hide()
        self.banner_btn = QPushButton("Télécharger ffmpeg")
        self.banner_btn.setObjectName("primary")
        self.banner_btn.clicked.connect(self._start_download)
        lay.addWidget(self.banner_label, 1)
        lay.addWidget(self.banner_progress)
        lay.addWidget(self.banner_btn)
        return banner

    def _build_queue_panel(self) -> QFrame:
        panel = QFrame(objectName="panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("File d'attente", objectName="sectionLabel"))
        toolbar.addStretch(1)
        self.add_btn = QPushButton("＋ Ajouter")
        self.add_btn.clicked.connect(self._choose_files)
        self.remove_btn = QPushButton("Retirer")
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton("Vider")
        self.clear_btn.clicked.connect(self._clear_all)
        for b in (self.add_btn, self.remove_btn, self.clear_btn):
            toolbar.addWidget(b)
        lay.addLayout(toolbar)

        self.queue = QTableWidget(0, 3)
        self.queue.setHorizontalHeaderLabels(["Fichier", "Source", "État"])
        self.queue.verticalHeader().setVisible(False)
        self.queue.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.queue.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue.setShowGrid(False)
        self.queue.setAlternatingRowColors(False)
        header = self.queue.horizontalHeader()
        header.setSectionResizeMode(COL_FILE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_SOURCE, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(80)
        self.queue.setColumnWidth(COL_STATUS, 128)
        self.queue.itemSelectionChanged.connect(self._on_selection_changed)
        lay.addWidget(self.queue, 1)

        self.empty_hint = QLabel(
            "Glissez-déposez vos vidéos ici, ou « Ajouter ».",
            objectName="appSubtitle",
        )
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.empty_hint)
        return panel

    def _build_preview_panel(self) -> QFrame:
        panel = QFrame(objectName="previewPanel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        lay.addWidget(QLabel("Aperçu", objectName="sectionLabel"))
        self.preview = VideoPreview()
        lay.addWidget(self.preview, 1)
        return panel

    def _field(self, label: str, widget: QWidget) -> QWidget:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(5)
        v.addWidget(QLabel(label, objectName="sectionLabel"))
        v.addWidget(widget)
        return box

    def _build_settings_panel(self) -> QFrame:
        panel = QFrame(objectName="panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        lay.addWidget(QLabel("Paramètres de conversion", objectName="sectionLabel"))

        # Ligne de champs.
        self.crf_spin = QSpinBox()
        self.crf_spin.setRange(0, 51)
        self.crf_spin.setValue(21)
        self.crf_spin.setToolTip(
            "Qualité H.264 (CRF). Plus bas = meilleure qualité et fichier plus gros.\n"
            "18 ≈ visuellement sans perte · 21 standard · 28 compressé."
        )

        self.preset_combo = QComboBox()
        self.preset_combo.addItems(PRESETS)
        self.preset_combo.setCurrentText("medium")
        self.preset_combo.setToolTip(
            "Vitesse d'encodage. Plus lent = fichier mieux compressé à qualité égale."
        )

        self.format_combo = QComboBox()
        for codec, label in CODEC_LABELS.items():
            self.format_combo.addItem(label, codec)
        self.format_combo.setToolTip(
            "H.264 : compatibilité maximale.\n"
            "H.265 (HEVC) : ~30–50 % plus petit à qualité égale, mais plus lent en "
            "CPU et un peu moins universel à la lecture."
        )
        self.format_combo.currentIndexChanged.connect(self._populate_backends)

        self.encoder_combo = QComboBox()
        self.encoder_combo.setMinimumWidth(180)
        self.encoder_combo.setToolTip(
            "GPU (NVENC / Quick Sync) = beaucoup plus rapide, fichier parfois un peu "
            "plus gros à qualité égale.\nCPU = compression maximale, plus lent.\n"
            "Détection du GPU en cours au démarrage…"
        )
        self._populate_backends()

        self.audio_combo = QComboBox()
        self.audio_combo.addItem("AAC (ré-encoder)", "aac")
        self.audio_combo.addItem("Copier la piste", "copy")
        self.audio_combo.addItem("Sans audio", "none")
        self.audio_combo.currentIndexChanged.connect(self._on_audio_changed)

        self.bitrate_combo = QComboBox()
        self.bitrate_combo.addItems(["96k", "128k", "192k", "256k", "320k"])
        self.bitrate_combo.setCurrentText("192k")

        self.container_combo = QComboBox()
        self.container_combo.addItem("MP4", "mp4")
        self.container_combo.addItem("MKV", "mkv")

        fields = QHBoxLayout()
        fields.setSpacing(14)
        fields.addWidget(self._field("Format", self.format_combo))
        fields.addWidget(self._field("Encodeur", self.encoder_combo))
        fields.addWidget(self._field("Qualité (CRF)", self.crf_spin))
        fields.addWidget(self._field("Préréglage", self.preset_combo))
        fields.addWidget(self._field("Audio", self.audio_combo))
        fields.addWidget(self._field("Débit audio", self.bitrate_combo))
        fields.addWidget(self._field("Conteneur", self.container_combo))
        fields.addStretch(1)
        lay.addLayout(fields)

        # Ligne dossier de sortie.
        out_row = QHBoxLayout()
        out_row.setSpacing(10)
        out_row.addWidget(QLabel("Dossier de sortie", objectName="sectionLabel"))
        self.output_edit = QLineEdit()
        self.output_edit.setReadOnly(True)
        self.output_edit.setPlaceholderText("À côté des fichiers d'origine")
        self.browse_btn = QPushButton("Parcourir…")
        self.browse_btn.clicked.connect(self._choose_output_dir)
        self.reset_out_btn = QPushButton("Réinitialiser")
        self.reset_out_btn.setObjectName("link")
        self.reset_out_btn.clicked.connect(lambda: self.output_edit.clear())
        out_row.addWidget(self.output_edit, 1)
        out_row.addWidget(self.browse_btn)
        out_row.addWidget(self.reset_out_btn)
        lay.addLayout(out_row)
        return panel

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(12)

        self.overall = QProgressBar(objectName="overall")
        self.overall.setRange(0, 100)
        self.overall.setValue(0)
        self.overall.setTextVisible(False)
        self.overall.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )

        self.status_label = QLabel("Prêt")
        self.status_label.setObjectName("appSubtitle")

        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.clicked.connect(self._cancel_conversion)
        self.cancel_btn.hide()

        self.convert_btn = QPushButton("Convertir")
        self.convert_btn.setObjectName("primary")
        self.convert_btn.clicked.connect(self._start_conversion)

        footer.addWidget(self.overall, 1)
        footer.addWidget(self.status_label)
        footer.addWidget(self.cancel_btn)
        footer.addWidget(self.convert_btn)
        return footer

    # ------------------------------------------------------------------ #
    # Bandeau ffmpeg
    # ------------------------------------------------------------------ #
    def _show_ffmpeg_banner(self) -> None:
        self.banner.show()
        self.convert_btn.setEnabled(False)

    def _start_download(self) -> None:
        if self._download is not None:
            return
        self.banner_btn.setEnabled(False)
        self.banner_progress.show()
        self.banner_progress.setRange(0, 0)  # indéterminé au départ
        worker = DownloadWorker()
        worker.progress.connect(self._on_download_progress)
        worker.done.connect(self._on_download_done)
        self._download = worker
        worker.start()

    def _on_download_progress(self, msg: str, frac: float) -> None:
        self.banner_label.setText(msg)
        if frac >= 0:
            self.banner_progress.setRange(0, 100)
            self.banner_progress.setValue(int(frac * 100))
        else:
            self.banner_progress.setRange(0, 0)

    def _on_download_done(self, ok: bool) -> None:
        self._download = None
        if ok:
            self.banner.hide()
            self._update_actions()
            self.status_label.setText("ffmpeg installé. Prêt.")
            self._start_encoder_detection()
            # Recharge l'aperçu de la sélection courante si possible.
            self._on_selection_changed()
        else:
            self.banner_btn.setEnabled(True)
            self.banner_progress.hide()
            self.banner_label.setText(
                "Échec du téléchargement. Vérifiez la connexion ou installez "
                "ffmpeg manuellement dans le dossier bin/."
            )

    # ------------------------------------------------------------------ #
    # Détection des encodeurs GPU
    # ------------------------------------------------------------------ #
    def _start_encoder_detection(self) -> None:
        if self._detector is not None:
            return
        self.encoder_combo.setEnabled(False)
        detector = EncoderDetector()
        detector.detected.connect(self._on_encoders_detected)
        detector.finished.connect(lambda: setattr(self, "_detector", None))
        self._detector = detector
        detector.start()

    def _on_encoders_detected(self, hw: list) -> None:
        self._hw_encoders = list(hw)
        self._populate_backends()

        # Liste des backends GPU disponibles (tous formats confondus).
        backends = [
            BACKEND_LABELS[b].replace("GPU — ", "")
            for b in GPU_BACKENDS
            if any(e.endswith("_" + b) for e in self._hw_encoders)
        ]
        if backends:
            self.status_label.setText("Encodeur GPU détecté : " + ", ".join(backends))

    def _populate_backends(self, *_) -> None:
        """(Re)remplit le combo Encodeur selon le format et les GPU détectés."""
        if not hasattr(self, "encoder_combo"):
            return
        codec = self.format_combo.currentData() or "h264"
        previous = self.encoder_combo.currentData()
        self.encoder_combo.blockSignals(True)
        self.encoder_combo.clear()
        self.encoder_combo.addItem(BACKEND_LABELS["auto"], "auto")
        for backend in GPU_BACKENDS:
            if f"{codec}_{backend}" in self._hw_encoders:
                self.encoder_combo.addItem(BACKEND_LABELS[backend], backend)
        self.encoder_combo.addItem(BACKEND_LABELS["cpu"], "cpu")
        index = self.encoder_combo.findData(previous)
        self.encoder_combo.setCurrentIndex(index if index >= 0 else 0)
        self.encoder_combo.blockSignals(False)
        self.encoder_combo.setEnabled(self._conv is None)

    # ------------------------------------------------------------------ #
    # Ajout / suppression de fichiers
    # ------------------------------------------------------------------ #
    def _choose_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXTS))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Choisir des vidéos", "",
            f"Vidéos ({patterns});;Tous les fichiers (*.*)",
        )
        if files:
            self.add_files(files)

    def add_files(self, paths: list[str]) -> None:
        new_paths: list[str] = []
        for path in paths:
            p = os.path.abspath(path)
            if not os.path.isfile(p):
                continue
            if os.path.splitext(p)[1].lower() not in VIDEO_EXTS:
                continue
            if p in self._paths:
                continue
            self._paths.add(p)
            new_paths.append(p)
            self._append_row(p)

        if not new_paths:
            return
        self._update_empty_hint()
        self._update_actions()

        if tools_available():
            worker = ProbeWorker(new_paths)
            worker.probed.connect(self._on_probed)
            worker.finished.connect(lambda w=worker: self._probe_workers.discard(w))
            self._probe_workers.add(worker)
            worker.start()

    def _append_row(self, path: str) -> None:
        row = self.queue.rowCount()
        self.queue.insertRow(row)

        file_item = QTableWidgetItem(os.path.basename(path))
        file_item.setData(PATH_ROLE, path)
        file_item.setToolTip(path)
        self.queue.setItem(row, COL_FILE, file_item)

        source_item = QTableWidgetItem("Analyse…" if tools_available() else "—")
        source_item.setForeground(Qt.GlobalColor.gray)
        self.queue.setItem(row, COL_SOURCE, source_item)

        status_item = QTableWidgetItem("En attente")
        status_item.setForeground(Qt.GlobalColor.gray)
        self.queue.setItem(row, COL_STATUS, status_item)

    def _row_for_path(self, path: str) -> int:
        for row in range(self.queue.rowCount()):
            item = self.queue.item(row, COL_FILE)
            if item and item.data(PATH_ROLE) == path:
                return row
        return -1

    def _on_probed(self, path: str, info: object, error: str) -> None:
        row = self._row_for_path(path)
        if row < 0:
            return
        source_item = self.queue.item(row, COL_SOURCE)
        if info is None:
            self._infos.pop(path, None)
            source_item.setText("Illisible")
            self._set_status(row, "✗ Erreur", "#ff7a90")
            self.queue.item(row, COL_FILE).setToolTip(f"{path}\n\n{error}")
        else:
            self._infos[path] = info  # type: ignore[assignment]
            source_item.setText(info.summary)  # type: ignore[union-attr]
            source_item.setForeground(Qt.GlobalColor.lightGray)
            # Si la ligne est sélectionnée, alimente l'aperçu.
            if row == self.queue.currentRow():
                self.preview.set_source(info)  # type: ignore[arg-type]
        self._update_actions()

    def _remove_selected(self) -> None:
        rows = sorted({i.row() for i in self.queue.selectedItems()}, reverse=True)
        for row in rows:
            item = self.queue.item(row, COL_FILE)
            if item:
                path = item.data(PATH_ROLE)
                self._paths.discard(path)
                self._infos.pop(path, None)
            self.queue.removeRow(row)
        self.preview.set_source(None)
        self._update_empty_hint()
        self._update_actions()

    def _clear_all(self) -> None:
        self.queue.setRowCount(0)
        self._paths.clear()
        self._infos.clear()
        self.preview.set_source(None)
        self._update_empty_hint()
        self._update_actions()

    def _update_empty_hint(self) -> None:
        self.empty_hint.setVisible(self.queue.rowCount() == 0)

    # ------------------------------------------------------------------ #
    # Aperçu / réglages
    # ------------------------------------------------------------------ #
    def _on_selection_changed(self) -> None:
        row = self.queue.currentRow()
        if row < 0:
            self.preview.set_source(None)
            return
        item = self.queue.item(row, COL_FILE)
        if not item:
            return
        path = item.data(PATH_ROLE)
        info = self._infos.get(path)
        self.preview.set_source(info)
        if info is None:
            self.preview.surface.clear(
                "Analyse en cours…" if tools_available()
                else "ffmpeg requis pour l'aperçu"
            )

    def _on_audio_changed(self) -> None:
        self.bitrate_combo.setEnabled(self.audio_combo.currentData() == "aac")

    def _choose_output_dir(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Dossier de sortie")
        if directory:
            self.output_edit.setText(directory)

    def _gather_settings(self) -> ConvertSettings:
        encoder = resolve_encoder(
            self.format_combo.currentData() or "h264",
            self.encoder_combo.currentData() or "auto",
            self._hw_encoders,
        )
        return ConvertSettings(
            crf=self.crf_spin.value(),
            preset=self.preset_combo.currentText(),
            encoder=encoder,
            audio_mode=self.audio_combo.currentData(),
            audio_bitrate=self.bitrate_combo.currentText(),
            container=self.container_combo.currentData(),
            output_dir=self.output_edit.text().strip() or None,
            overwrite=False,
        )

    # ------------------------------------------------------------------ #
    # Conversion
    # ------------------------------------------------------------------ #
    def _start_conversion(self) -> None:
        if self._conv is not None:
            return
        settings = self._gather_settings()

        jobs: list[ConversionJob] = []
        self._job_rows = []
        for row in range(self.queue.rowCount()):
            path = self.queue.item(row, COL_FILE).data(PATH_ROLE)
            info = self._infos.get(path)
            if info is None:
                continue
            out = build_output_path(path, settings)
            jobs.append(ConversionJob(info=info, output_path=out))
            self._job_rows.append(row)

        if not jobs:
            QMessageBox.information(
                self, "Rien à convertir",
                "Ajoutez au moins une vidéo lisible à la file d'attente.",
            )
            return

        self._job_percent = [0.0] * len(jobs)
        for row in self._job_rows:
            self._set_row_progress(row)

        worker = ConversionWorker(jobs, settings)
        worker.job_started.connect(self._on_job_started)
        worker.job_progress.connect(self._on_job_progress)
        worker.job_finished.connect(self._on_job_finished)
        worker.all_finished.connect(self._on_all_finished)
        self._conv = worker
        self._set_converting(True)
        worker.start()

    def _set_converting(self, running: bool) -> None:
        self.convert_btn.setVisible(not running)
        self.cancel_btn.setVisible(running)
        for w in (
            self.add_btn, self.remove_btn, self.clear_btn,
            self.format_combo, self.crf_spin, self.preset_combo,
            self.encoder_combo, self.audio_combo, self.bitrate_combo,
            self.container_combo, self.browse_btn, self.reset_out_btn,
        ):
            w.setEnabled(not running)
        if running:
            self.overall.setValue(0)
        self._update_actions()

    def _on_job_started(self, index: int, name: str) -> None:
        total = len(self._job_rows)
        self.status_label.setText(f"Conversion {index + 1}/{total} · {name}")
        row = self._job_rows[index]
        self._set_row_progress(row)

    def _on_job_progress(self, index: int, percent: float) -> None:
        self._job_percent[index] = percent
        row = self._job_rows[index]
        bar = self.queue.cellWidget(row, COL_STATUS)
        if isinstance(bar, QProgressBar):
            bar.setValue(int(percent))
        if self._job_percent:
            self.overall.setValue(
                int(sum(self._job_percent) / len(self._job_percent))
            )

    def _on_job_finished(self, index: int, success: bool, message: str) -> None:
        self._job_percent[index] = 100.0
        row = self._job_rows[index]
        self.queue.removeCellWidget(row, COL_STATUS)
        if success:
            self._set_status(row, "✓ Terminé", "#56d364")
        else:
            self._set_status(row, "✗ Échec", "#ff7a90")
            self.queue.item(row, COL_STATUS).setToolTip(message)

    def _on_all_finished(self, ok: int, failed: int, cancelled: bool) -> None:
        self._conv = None
        self._set_converting(False)
        # Retire les barres de progression restantes (jobs non atteints).
        for row in self._job_rows:
            if isinstance(self.queue.cellWidget(row, COL_STATUS), QProgressBar):
                self.queue.removeCellWidget(row, COL_STATUS)
                self._set_status(row, "Annulé", "#9aa1ad")
        if cancelled:
            self.status_label.setText(f"Annulé · {ok} réussi(s), {failed} échec(s)")
        else:
            self.overall.setValue(100)
            msg = f"Terminé · {ok} réussi(s)"
            if failed:
                msg += f", {failed} échec(s)"
            self.status_label.setText(msg)

    def _cancel_conversion(self) -> None:
        if self._conv is not None:
            self.status_label.setText("Annulation…")
            self.cancel_btn.setEnabled(False)
            self._conv.cancel()

    # ------------------------------------------------------------------ #
    # Helpers de statut / ligne
    # ------------------------------------------------------------------ #
    def _set_status(self, row: int, text: str, color: str) -> None:
        self.queue.removeCellWidget(row, COL_STATUS)
        item = QTableWidgetItem(text)
        item.setForeground(QColor(color))
        self.queue.setItem(row, COL_STATUS, item)

    def _set_row_progress(self, row: int) -> None:
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(True)
        bar.setFormat("%p%")
        bar.setFixedHeight(16)
        self.queue.setCellWidget(row, COL_STATUS, bar)

    def _update_actions(self) -> None:
        has_ready = any(p in self._infos for p in self._paths)
        can_convert = (
            self._conv is None and has_ready and tools_available()
        )
        self.convert_btn.setEnabled(can_convert)
        self.remove_btn.setEnabled(
            self._conv is None and self.queue.rowCount() > 0
        )
        self.clear_btn.setEnabled(
            self._conv is None and self.queue.rowCount() > 0
        )

    # ------------------------------------------------------------------ #
    # Glisser-déposer
    # ------------------------------------------------------------------ #
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add_files(paths)

    # ------------------------------------------------------------------ #
    # Fermeture
    # ------------------------------------------------------------------ #
    def closeEvent(self, event) -> None:  # noqa: N802
        if self._conv is not None:
            reply = QMessageBox.question(
                self, "Conversion en cours",
                "Une conversion est en cours. Quitter et l'annuler ?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._conv.cancel()
            self._conv.wait(3000)
        self.preview.stop()
        for worker in list(self._probe_workers):
            worker.wait(500)
        if self._detector is not None:
            self._detector.wait(2000)
        event.accept()
