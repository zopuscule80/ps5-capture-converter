# PS5 Capture Converter — 2.1 Community Edition

A free, unofficial Windows 11 tool for converting and trimming PlayStation 5 / PS5 Pro WebM recordings for Adobe Premiere Pro and DaVinci Resolve. Designed to avoid unnecessary recompression. **Don't convert an hour of gameplay when you only need 30 seconds.**

[Documentation française](README.fr.md) · [Releases](https://github.com/zopuscule80/ps5-capture-converter/releases) · [Report a bug](https://github.com/zopuscule80/ps5-capture-converter/issues)

## Features

- Lossless VP9/Opus remux, or copy VP9 and convert only audio to AAC.
- Compact MP4: H.264 for 8-bit SDR; HEVC Main10 for HDR/10-bit sources, with AAC audio.
- ProRes 422 LT or 422 with PCM audio for easier timeline navigation.
- Automatic detection of NVIDIA NVENC, Intel Quick Sync and AMD AMF, including separate 8-bit and Main10 encoding probes; CPU fallback. **Intel is preview; AMD is experimental.** Actual decode support is tested during conversion; the startup scan tests encoding only.
- Up to four parallel jobs; clip editor with multiple IN/OUT ranges, visual timeline, still preview, and optional external playback through FFplay.
- English by default, French available, language remembered; tooltips, simple quality levels and optional Custom settings.
- Console-inspired dark interface with a gently pulsing white/orange/blue status strip. No login, telemetry or network access during conversion. Originals are never modified.

## Install on Windows

1. Download the Windows executable from a release once a build is available, or obtain the source ZIP from this repository and extract it.
2. Install FFmpeg (including `ffprobe`; `ffplay` optional) via `Installer_FFmpeg.cmd`, or download an appropriate Windows build from [ffmpeg.org](https://ffmpeg.org/download.html). Place the executables in `bin/` beside the application, or put them on PATH. Use a build with your GPU encoder included and install the GPU vendor driver.
3. Launch `PS5CaptureConverter.exe` if available. For source use, install Python 3.12 with Tcl/Tk via `Installer_Python.cmd`, then run `Lancer.cmd` or `python converter.py`.
4. Add files, optionally trim ranges, choose output profile, quality and hardware, then start conversion. An empty destination creates a `Converted` folder beside each source.

The executable is unsigned; verify the SHA-256 checksum against the release. FFmpeg is installed separately, not bundled. Python is not required for the compiled application.

## Pick the right profile

| Profile | Video/audio | Intended use | Trade-off |
|---|---|---|---|
| Resolve lossless remux | VP9 / Opus MP4 | Compatible Resolve versions | No recompression; fastest, verify import and HDR interpretation |
| Resolve VP9 + AAC | VP9 / AAC MP4 | Compatible Resolve versions with AAC | Video copied; audio re-encoded |
| Compact (default) | H.264 SDR or HEVC Main10 / AAC MP4 | Premiere / Resolve | Recompression; compactness varies with content and quality |
| ProRes 422 LT | ProRes / PCM MOV | Editing intermediate | Easier timeline navigation, larger files |
| ProRes 422 | ProRes / PCM MOV | Editing intermediate | Higher bitrate than LT |

Compatibility depends on editor version, OS, edition, drivers and source. Test a short clip first, especially in Premiere. HDR color tags and depth are checked; additional mastering-display / content-light metadata is not guaranteed. ProRes may use limited range, and some editors interpret its range differently. The preview is not a color-accurate HDR monitor.

For **exact trimming**, choose Compact or ProRes. Remux trimming begins at a preceding keyframe where available and boundaries/sync may differ. The app warns before export. I/O mark boundaries; arrow keys seek; Space starts/stops external playback. Clip ranges are session-only. The main status strip pulses from 10% to 100% over 3.2 seconds, white when idle, orange while working, blue when all jobs finish successfully (including non-fatal warnings). Clearing the list returns it to white. Errors/cancellation return it to white with explicit status text.

## Hardware and quality

Auto tries supported GPU encoders with NVIDIA, Intel, then AMD priority, then CPU. Manual GPU modes still fall back to CPU if required. The log shows the actual attempted encoder. NVIDIA supports a CUDA-resident path; AMD/Intel attempt D3D11VA decode before CPU decode. Parallelism is 2 by default; measure throughput with 1–4 jobs on your system. Maximum/High/Balanced/Compact levels map to different vendor-specific quality controls; Custom exposes speed/quality. They are not equivalent across vendors.

## Build and tests

`Compiler_EXE.cmd` creates an unsigned one-file Windows EXE via PyInstaller. GitHub Actions also defines a Windows build and an optional manually triggered prerelease. Run `python -m unittest discover -s tests -v` to test command construction and synthetic SDR/HDR conversion (FFmpeg required for integration tests). Hardware validation and Windows GUI/import tests are separate from synthetic tests.

## Community

Please include Windows version, GPU model/driver, FFmpeg version, source codec/color metadata and the relevant log excerpt when reporting issues. Remove personal paths and other private details. Contributions and translations are welcome (`i18n.py`).

Designed and tested by **zopuscule80**, with software development assisted by OpenAI's ChatGPT. MIT licensed application code; FFmpeg and PyInstaller have their own licenses. This independent project is not affiliated with Sony Interactive Entertainment, Adobe, Blackmagic Design, NVIDIA, AMD or Intel. Product names identify compatibility only.
