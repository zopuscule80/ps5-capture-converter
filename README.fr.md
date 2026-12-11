# PS5 Capture Converter — 2.1 Community Edition

Convertisseur et outil de découpage gratuit et non officiel pour les captures WebM PS5 / PS5 Pro sous Windows 11. Le but : éviter de convertir une heure de gameplay lorsqu'on n'a besoin que de trente secondes.

[English documentation](README.md) · [Versions](https://github.com/zopuscule80/ps5-capture-converter/releases)

## Installation

Décompresser les sources ou récupérer l'EXE lorsqu'une compilation est disponible. Installer FFmpeg avec `Installer_FFmpeg.cmd` (ou placer ffmpeg.exe et ffprobe.exe dans `bin/` ; ffplay est facultatif). Pour lancer les sources, installer Python 3.12 avec Tcl/Tk (`Installer_Python.cmd`) et ouvrir `Lancer.cmd`. Pour compiler un EXE autonome vis-à-vis de Python, utiliser `Compiler_EXE.cmd`. FFmpeg reste une dépendance séparée. L'EXE n'est pas signé.

## Utilisation

Ajouter les fichiers WebM, sélectionner un ou plusieurs extraits IN/OUT dans le mini-éditeur, choisir le format, la qualité et l'accélération, puis lancer la conversion. Les originaux ne sont jamais modifiés. Le dossier `Converted` est utilisé par défaut. L'interface est anglaise par défaut ; le sélecteur en haut à droite permet de passer en français et mémorise ce choix.

| Profil | Usage |
|---|---|
| Resolve — Remux sans perte | VP9 + Opus copiés, aucun réencodage ; vérifier la compatibilité dans Resolve |
| Resolve — VP9 + AAC | Vidéo originale, conversion audio uniquement |
| Compact | H.264 SDR ou HEVC Main10 HDR ; Premiere / Resolve, fichiers de poids variable |
| ProRes 422 LT | Montage plus fluide, fichiers volumineux |
| ProRes 422 | Débit supérieur au LT, fichiers plus lourds |

Le remux découpé est approximatif (images clés) ; pour des limites précises, utiliser Compact ou ProRes. Le HDR et la profondeur sont contrôlés, mais la conservation des métadonnées additionnelles et l'interprétation de la plage de niveaux dans le logiciel de montage ne sont pas garanties. L'aperçu du mini-éditeur est fixe et non colorimétrique en HDR ; la lecture sonore utilise FFplay dans une fenêtre externe. Les extraits sont conservés pendant la session.

Le mode Auto teste les encodeurs NVIDIA/Intel/AMD pour le SDR et Main10, puis utilise le CPU si nécessaire. **Intel Quick Sync est à valider sur matériel ; AMD AMF est expérimental.** Le décodage matériel est testé à la conversion. Le journal indique les tentatives et replis. Le mode Custom expose les réglages avancés. Deux conversions parallèles par défaut. La LED pulse sur un cycle de 3,2 secondes : blanc en attente, orange pendant la conversion, bleu lorsque toutes les tâches réussissent (avertissements non bloquants possibles), blanc après vidage ou échec/annulation. Aucun compte, aucune télémétrie, fonctionnement local.

## Tests et contribution

`python -m unittest discover -s tests -v` : tests des commandes et conversions synthétiques. Le support Windows/GPU et la compatibilité des logiciels de montage nécessitent des tests réels. Pour signaler un problème, fournir modèle GPU, pilote, version FFmpeg, caractéristiques du média et journal anonymisé. Les traductions sont dans `i18n.py`.

Projet indépendant de Sony Interactive Entertainment et des autres marques citées. Code sous licence MIT ; FFmpeg et PyInstaller gardent leurs propres licences. Développé avec l'aide de ChatGPT, conçu et testé par zopuscule80.
