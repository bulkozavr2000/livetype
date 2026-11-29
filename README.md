<div align="center">

<img src="assets/logo-256.png" width="112" alt="LiveType logo">

# LiveType

**Offline voice typing for Windows that types while you speak.**
Words appear in any app as you talk, straight from a streaming speech model, and they are never rewritten.

[![Download for Windows](https://img.shields.io/badge/Download-Windows%20installer-6D5DFC?logo=windows&logoColor=white)](https://github.com/bulkozavr2000/livetype/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-2BB5FF)](LICENSE)
![Offline](https://img.shields.io/badge/works-100%25%20offline-1f9d55)
![Language](https://img.shields.io/badge/speech-Russian%20%7C%20English-555)

[Русская версия →](README.ru.md)

<img src="docs/demo.gif" width="760" alt="LiveType demo: words are typed into a text field while the user speaks, then the text is corrected">

</div>

## Why LiveType

Most dictation tools make you wait: you speak, stop, and only then the text is pasted. LiveType works like
live dictation in modern chat apps, but **in every Windows app** and **without the cloud**:

- **Types as you speak** — [GigaAM-v4](https://huggingface.co/ai-sage/GigaAM-v4) (Sber, MIT) listens in streaming mode and every word it settles goes straight into the field (Telegram, browser, Word, Notepad, Obsidian, VS Code…), with punctuation and capital letters; on screen there is only a small capsule.
- **Three live modes** — the model looks 0.16, 0.32 or 0.64 s ahead: faster text or fewer errors (0.64 s by default).
- **Keeps your edits** — fix a word by hand mid-dictation: new words still go right after the dictated text (not to the end of the document) and your cursor goes back where you left it.
- **Private by design** — speech recognition runs on your CPU. No account, no internet after the first start, no audio leaves the PC.
- **Optional AI cleanup** — a small local language model removes filler words, fixes grammar and follows your own rules.
- **Free and open source** (MIT).

## Download & install

1. Download **LiveType-Setup-x.y.z.exe** from [Releases](https://github.com/bulkozavr2000/livetype/releases/latest) and run it.
   Windows may show "Windows protected your PC" (the installer is not code-signed): click **More info → Run anyway**.
2. On first start LiveType downloads the speech model once (~250 MB). After that it works fully offline.
3. Click into any text field, press **Ctrl+Alt+D** and speak. Press it again to finish. **Esc** cancels.

Requirements: Windows 10/11 (x64), a microphone, ~1.5 GB of disk space. No GPU needed — a 4-core laptop CPU is enough.

## Using it

| | |
|---|---|
| **Hotkey** | Ctrl+Alt+D by default; any key or combo, including a single key like Right Alt |
| **Dictation mode** | *Start–stop* (press to start, press to finish) or *Hold* (speak while holding the key) |
| **Recognition** | *Russian* (GigaAM-v4: Russian and English) or *Multilingual* (GigaAM Multilingual-v2: 21 languages, downloaded when chosen) |
| **Live typing** | on/off — off means the text is inserted once at the end |
| **Mode** | how far the model looks ahead while you speak: *Fast* 0.16 s, *Medium* 0.32 s, *Accurate* 0.64 s |
| **Text processing** | local AI cleanup: *Light* (563 MB) or *Accurate* (2.5 GB) model, presets: no fillers, lowercase start, final period, shorter, plus your own rules |
| **History** | your last 200 dictations, stored only on this computer (`%APPDATA%\LiveType\history.jsonl`); click to copy |

<p align="center"><img src="docs/panel.png" width="340" alt="LiveType control panel"></p>

## How it works

```
microphone ─► GigaAM-v4 in streaming mode (0.1 s packets, looks 0.16 / 0.32 / 0.64 s ahead)
                 │  every piece of text it settles
                 ▼
             typed into the focused field at once (SendInput / UI Automation), never rewritten
stop ─► the rest of the audio goes to the model, the last words are typed
     ─► text processing on: a local language model fixes the text by meaning, in place, before "done"
```

- **Speech recognition:** [GigaAM-v4](https://huggingface.co/ai-sage/GigaAM-v4) RNN-T (Sber, MIT), the official streaming ONNX export with 8-bit weights (weight-only, so it keeps the full model's accuracy), run by `livetype/gigaam_stream.py` on onnxruntime + NumPy (no PyTorch): the same features, encoder state and greedy RNN-T search as the model's own code, checked word for word against its official streaming output. The model writes punctuation, capital letters and digits itself. Recognition runs on a thread of its own; when it falls behind it takes the waiting audio in one bigger step (the text does not depend on the step size), so the delay never grows.
- **Quality** on 24 test dictations (word errors, clean microphone / laptop microphone in a room): 0.64 s mode 4.9% / 15.1% (the previous version, with its final check: 5.5% / 15.7%), 0.32 s 6.1% / 18.3%, 0.16 s 5.6% / 19.7%. On a 4-core laptop CPU (Ryzen 5 7520U) the 0.64 s mode needs about 40% of real time and the 0.32 s mode about 80%; the 0.16 s mode needs a faster CPU to keep its short delay.
- **Live typing off:** the model listens the same way with its 0.64 s mode and the text is inserted once at stop.
- **Typing into any app:** keyboard emulation (works with any layout). Windows UI Automation finds *your* dictated text in the field, so new words land right after it even if you clicked elsewhere.
- **Hotkey:** a tiny separate listener process (low-level keyboard hook), so the keyboard never lags while recognition runs.
- **Text processing:** [llama.cpp](https://github.com/ggml-org/llama.cpp) server with Qwen models (Apache-2.0). It is part of the stop step: the dictated text is already in the field, the model's version replaces it in place before "done" (pressing the hotkey meanwhile stops it and starts a new dictation). Answers that differ too much from what you said are discarded.
- **Desktop UI:** Electron; the recording capsule, sounds and panel layout are adapted from the MIT-licensed Type / OpenWhispr apps.

## Languages

Russian and English (GigaAM-v4). The engine also takes GigaAM Multilingual-v2 (21 languages, the same streaming format); it is about 3.3 times larger, too slow to stream in real time on a 4-core laptop, so it is not offered yet.

## FAQ

**Is there an offline dictation app for Windows that types in real time?** Yes — LiveType types words into the active app while you speak and needs no internet after the first start.

**Does it work in Telegram, browsers, Word, Obsidian, VS Code?** Yes, it types into any focused text field. Smart placement after your edits needs UI Automation, which browsers, Electron apps, Office, WPF/WinForms and Qt apps provide; elsewhere the corrected text goes to the clipboard.

**How is it different from Windows voice typing (Win+H) or cloud dictation apps?** Recognition is local and private, and the text appears while you speak, within about a second, already final.

**Which speech model is used?** GigaAM-v4 by Sber (MIT) in streaming mode.

**Does it need a GPU?** No. Everything runs on the CPU.

**Is it free?** Yes, MIT-licensed, no account, no telemetry.

## Build from source

```powershell
# engine (Python 3.12)
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest tests -q
# desktop shell (Node 22+)
cd ui; npm install; npm start          # npm run mock — UI with a simulated engine
# installer -> build\release\LiveType-Setup-<version>.exe
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Python .venv\Scripts\python.exe
```

Data (models, logs, the optional LLM runtime) lives in `%LOCALAPPDATA%\LiveType`; to keep it elsewhere set `LIVETYPE_HOME`
or write the folder path into `%APPDATA%\LiveType\home.txt`. Settings: `%APPDATA%\LiveType\config.json`.

End-to-end tests type into real windows: `tests/e2e_uia.py` (dictation into the middle of a document + user edits, WPF and Edge), `tests/e2e_ui.py` (installed app), `tests/e2e_hold.py` (Right Alt hold mode).

## Credits & license

MIT © LiveType contributors. Adapted parts come from [Type / GigaType2](https://gigatype.app) and [OpenWhispr](https://github.com/OpenWhispr/openwhispr) (MIT); models and libraries are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). LiveType is not affiliated with Type, OpenWhispr or Sber.
