"""One-time installation from the official model and binary sources."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib import request
import zipfile

from local_voice import (LocalVoice, MODELS, SILERO_FILE, WHISPER_DIR, WHISPER_MODEL,
                         VoiceSettings, recognize, whisper_exe)

SILERO_URL = "https://models.silero.ai/models/tts/ru/v5_6_ru.pt"
WHISPER_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin"
WHISPER_SHA256 = "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b"
WHISPER_ZIP = "https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.3/whisper-bin-x64.zip"


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url: str, dest: Path, expected: str | None = None) -> None:
    if dest.is_file() and (sha256(dest) == expected if expected else zipfile.is_zipfile(dest)):
        print(f"Already present: {dest.name}", flush=True)
        return
    print(f"Downloading {dest.name} ...", flush=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        req = request.Request(url, headers={"User-Agent": "X4-Copilot-local-voice/0.4"})
        with request.urlopen(req, timeout=120) as response:
            total = int(response.headers.get("Content-Length", 0))
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
                tmp = Path(out.name)
                done, shown = 0, 0
                while True:
                    block = response.read(1024 * 1024)
                    if not block:
                        break
                    out.write(block)
                    done += len(block)
                    if done - shown >= 20 * 1024 * 1024:
                        print(f"  {done // (1024*1024)} MB" + (f" / {total // (1024*1024)} MB" if total else ""), flush=True)
                        shown = done
                if total and done != total:
                    raise RuntimeError("Incomplete download")
        if expected and sha256(tmp) != expected:
            raise RuntimeError("Model SHA256 mismatch")
        if not expected and not zipfile.is_zipfile(tmp):
            raise RuntimeError("Invalid model or ZIP archive")
        os.replace(tmp, dest)
        print(f"Downloaded: {dest.name}", flush=True)
    finally:
        if tmp and tmp.exists():
            tmp.unlink()


def extract_whisper(archive: Path) -> None:
    WHISPER_DIR.mkdir(parents=True, exist_ok=True)
    root = WHISPER_DIR.resolve()
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            if not (root / item.filename).resolve().is_relative_to(root):
                raise RuntimeError("Unsafe path in Whisper archive")
        z.extractall(root)


def main() -> None:
    print("X4 Ship AI Assistant: local voice installation. CPU models; no OpenAI request.", flush=True)
    print("The first install downloads several hundred MB and requires free disk space.", flush=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "numpy", "sounddevice", "websocket-client", "cmudict", "langid"], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "torch", "--index-url", "https://download.pytorch.org/whl/cpu"], check=True)
    download(SILERO_URL, SILERO_FILE)
    download(WHISPER_URL, WHISPER_MODEL, WHISPER_SHA256)
    if whisper_exe() is None:
        archive = MODELS / "whisper-bin-x64-v1.8.3.zip"
        download(WHISPER_ZIP, archive)
        extract_whisper(archive)
    if whisper_exe() is None:
        raise RuntimeError("whisper-cli.exe not found in the release archive")
    print("Local voice self-test (no microphone, no API)...", flush=True)
    engine = LocalVoice()
    wav = engine.synthesize("Проверка голосового модуля. Бортовой компьютер на связи.", "eugene", "medium", threading.Event())
    transcript = recognize(wav)
    print("Whisper recognized:", transcript, flush=True)
    settings = VoiceSettings.load()
    settings.stt = settings.tts = "local"
    settings.save()
    print("Local voice is ready. Run Settings.bat to hear and choose a voice.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, zipfile.BadZipFile) as exc:
        print(f"Installation failed: {exc}", flush=True)
        sys.exit(1)
