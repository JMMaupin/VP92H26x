# VP9 → H.26x

Convertisseur de vidéos **VP9 vers H.264 ou H.265 (HEVC)** par lot, avec interface
épurée (PySide6). Chaque vidéo est ré-encodée **en conservant sa résolution et sa
cadence (fps) d'origine** — des fichiers de tailles et formats différents peuvent
donc être convertis ensemble sans réglage individuel.

![icône](assets/icon.png)

## Fonctions

- **File d'attente par lot** : ajout par bouton ou **glisser-déposer** d'un ou
  plusieurs fichiers. Chaque vidéo affiche codec, résolution, fps et durée.
- **Aperçu intégré** des fichiers d'entrée : **lecture / pause**, **curseur**
  de navigation et **son** (bouton muet). L'aperçu décode via ffmpeg, donc le VP9
  s'affiche même sans codec VP9 installé sous Windows.
- **Format de sortie** : **H.264** (compatibilité maximale) ou **H.265 / HEVC**
  (~30–50 % plus petit à qualité égale). Tag `hvc1` ajouté automatiquement pour le
  HEVC en MP4.
- **Accélération GPU** : détection automatique au démarrage des encodeurs
  matériels (**NVIDIA NVENC**, **Intel Quick Sync**, **AMD AMF**) — pour H.264
  comme pour H.265. Le mode *Automatique* encode sur GPU si possible (beaucoup
  plus rapide), avec repli sur le CPU (x264/x265). Seuls les encodeurs réellement
  utilisables sur la machine sont proposés.
- **Paramètres essentiels** : format, encodeur, qualité (CRF), préréglage de
  vitesse, gestion de l'audio (AAC / copie / aucun + débit), conteneur (MP4 / MKV)
  et dossier de sortie.
- **ffmpeg portable** : aucune installation système requise. Au premier
  lancement, si ffmpeg est absent, un bouton le télécharge dans `bin/`.

## Démarrage

```bash
pip install -r requirements.txt
python main.py
```

Sous Windows, double-cliquez sur **`run.bat`** (lance sans console).

> ffmpeg/ffprobe sont recherchés dans cet ordre : dossier `bin/` de
> l'application → `PATH` → installations ffmpeg dédiées (winget/Chocolatey).
> S'ils sont absents, l'application propose de télécharger une build portable.

## Réglages de conversion

| Réglage | Rôle |
| --- | --- |
| **Format** | `H.264` (compatibilité maximale) ou `H.265 (HEVC)` (~30–50 % plus petit à qualité égale, lecture un peu moins universelle). |
| **Encodeur** | `Automatique` (GPU si dispo, sinon CPU), `NVIDIA NVENC`, `Intel Quick Sync`, `AMD AMF` ou `CPU`. GPU = beaucoup plus rapide ; CPU = compression maximale. La liste s'adapte au format et ne propose que les encodeurs utilisables. |
| **Qualité (CRF)** | 0–51. Plus bas = meilleure qualité, fichier plus gros. 18 ≈ visuellement sans perte · 21 standard · 28 compressé. Adapté automatiquement à chaque encodeur (CQ pour NVENC, global\_quality pour QSV…). |
| **Préréglage** | Compromis vitesse/compression (`ultrafast` … `veryslow`). |
| **Audio** | `AAC` (ré-encode, recommandé pour MP4), `Copier` (conserve la piste — préférer MKV) ou `Sans audio`. |
| **Conteneur** | `MP4` (compatibilité maximale, `+faststart`) ou `MKV`. |
| **Dossier de sortie** | Vide = à côté des fichiers d'origine. La source n'est jamais écrasée. |

## Structure

```text
VP92H264/
├─ main.py                 Point d'entrée
├─ run.bat                 Lanceur Windows
├─ requirements.txt
├─ app/
│  ├─ ffmpeg_tools.py      Localisation, sondage (ffprobe), téléchargement
│  ├─ preview.py           Aperçu (décodage ffmpeg en frames, play/curseur/son)
│  ├─ converter.py         Conversion par lot (thread + progression)
│  ├─ main_window.py       Interface (file, réglages, orchestration)
│  └─ style.py             Thème sombre
├─ assets/
│  ├─ make_icon.py         Génération de l'icône
│  ├─ icon.png / icon.ico
└─ bin/                    ffmpeg.exe / ffprobe.exe (portable)
```

## Notes

- L'aperçu a le **son** : l'audio est décodé par ffmpeg vers un `QAudioSink`, et
  l'image est cadencée sur l'horloge audio (synchronisation A/V). Bouton 🔊 pour
  couper/activer le son. Une vidéo sans piste audio se lit normalement (sans son).
- La conversion `Copier la piste` audio peut échouer en MP4 si l'audio source
  est Opus/Vorbis (typique du WebM) ; utilisez `AAC` ou le conteneur `MKV`.
- **GPU vs CPU** : à qualité visée égale, un encodeur GPU est beaucoup plus
  rapide mais produit un fichier un peu plus gros que `x264`. Le décodage VP9
  reste sur le CPU ; c'est l'encodage H.264 (le plus coûteux) qui est déporté sur
  le GPU. La détection ne propose que les encodeurs matériels réellement
  fonctionnels sur la machine.
