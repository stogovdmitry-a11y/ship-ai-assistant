"""Offline multilingual speech recognition and Russian synthesis for X4 Copilot.

Models are installed explicitly by InstallLocalVoice.bat, never fetched while playing.
Only Whisper's short-lived input/output files touch disk; no recordings are retained.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import wave
from xml.sax.saxutils import escape
from speech_pronunciation import russian_speech_text, spoken_number_text
from voice_filters import (COMM_FILTERS, DEFAULT_COMM_FILTER, DEFAULT_VOICE_FILTER,
                           VOICE_FILTERS, filter_wav)


ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "VoiceModels"
SETTINGS_FILE = ROOT / "Config" / "voice.json"
SILERO_FILE = MODELS / "v5_6_ru.pt"
WHISPER_MODEL = MODELS / "ggml-small.bin"
WHISPER_DIR = MODELS / "whisper"
SPEAKERS = ("aidar", "eugene", "baya", "kseniya", "xenia")
RATES = ("x-slow", "slow", "medium", "fast", "x-fast")
SAMPLE_RATE = 24000
THREADS = 4
INSTALL_MESSAGE = "Локальный голос ещё не установлен. Запусти InstallLocalVoice.bat."


@dataclass
class VoiceSettings:
    path: Path = SETTINGS_FILE
    stt: str = "local"
    tts: str = "local"
    speaker: str = "eugene"
    rate: str = "medium"
    voice_filter: str = DEFAULT_VOICE_FILTER
    comm_filter: str = DEFAULT_COMM_FILTER

    @classmethod
    def load(cls, path: Path = SETTINGS_FILE) -> VoiceSettings:
        value = cls(path=path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Invalid settings")
            for name in ("stt", "tts"):
                if data.get(name) in ("local", "cloud"):
                    setattr(value, name, data[name])
            if data.get("speaker") in SPEAKERS:
                value.speaker = data["speaker"]
            if data.get("rate") in RATES:
                value.rate = data["rate"]
            if data.get("voice_filter") in tuple(VOICE_FILTERS):
                value.voice_filter = data["voice_filter"]
            if data.get("comm_filter") in tuple(COMM_FILTERS):
                value.comm_filter = data["comm_filter"]
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            print("Voice settings could not be read. Using offline defaults.", flush=True)
        return value

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"stt": self.stt, "tts": self.tts, "speaker": self.speaker, "rate": self.rate,
                "voice_filter": self.voice_filter, "comm_filter": self.comm_filter}
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as out:
                tmp = Path(out.name)
                json.dump(data, out, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        finally:
            if tmp and tmp.exists():
                tmp.unlink()

    def command(self, question: str) -> str | None:
        parts = question.strip().lower().split()
        if not parts or parts[0] not in ("/голос", "/темп", "/речь"):
            return None
        command = parts[0]
        old = self.speaker, self.rate, self.stt, self.tts
        if command == "/голос":
            if len(parts) == 1:
                return f"Голос: {self.speaker}. Мужские: aidar, eugene. Женские: baya, kseniya, xenia. Пример: /голос xenia."
            if len(parts) != 2 or parts[1] not in SPEAKERS:
                return "Выбери один из голосов: " + ", ".join(SPEAKERS)
            self.speaker = parts[1]
            reply = "Выбран локальный голос: " + self.speaker
        elif command == "/темп":
            if len(parts) == 1 or len(parts) != 2 or parts[1] not in RATES:
                return "Темп: " + self.rate + ". Варианты: " + ", ".join(RATES) + ". Пример: /темп slow."
            self.rate = parts[1]
            reply = "Темп речи: " + self.rate
        else:
            if len(parts) == 1:
                return f"Распознавание: {self.stt}; озвучка: {self.tts}. /речь local - бесплатно локально; /речь cloud - платные голосовые API. Режимы не переключаются автоматически."
            if len(parts) == 2 and parts[1] in ("local", "cloud"):
                self.stt = self.tts = parts[1]
            elif len(parts) == 3 and parts[1] in ("stt", "tts") and parts[2] in ("local", "cloud"):
                setattr(self, parts[1], parts[2])
            else:
                return "Используй /речь local, /речь cloud, /речь stt local или /речь tts local."
            reply = f"Распознавание: {self.stt}; озвучка: {self.tts}." + (" Облачные голосовые операции оплачиваются." if "cloud" in (self.stt, self.tts) else " Голос обрабатывается локально.")
        try:
            self.save()
        except OSError:
            self.speaker, self.rate, self.stt, self.tts = old
            return "Не удалось сохранить настройки голоса."
        return reply


def whisper_exe() -> Path | None:
    return next(WHISPER_DIR.rglob("whisper-cli.exe"), None) if WHISPER_DIR.is_dir() else None


def ready(settings: VoiceSettings) -> None:
    if settings.stt == "local" and (not WHISPER_MODEL.is_file() or whisper_exe() is None):
        raise RuntimeError(INSTALL_MESSAGE)
    if settings.tts == "local":
        if not SILERO_FILE.is_file():
            raise RuntimeError(INSTALL_MESSAGE)
        try:
            import importlib.util
            if importlib.util.find_spec("torch") is None:
                raise RuntimeError(INSTALL_MESSAGE)
        except (ImportError, ValueError):
            raise RuntimeError(INSTALL_MESSAGE) from None


def mono_16k(wav: bytes) -> bytes:
    import numpy as np
    with wave.open(io.BytesIO(wav), "rb") as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2:
            raise ValueError("Expected mono PCM16")
        rate = source.getframerate()
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")
    if rate != 16000 and len(samples):
        count = round(len(samples) * 16000 / rate)
        positions = np.arange(count, dtype=np.float64) * rate / 16000
        samples = np.interp(positions, np.arange(len(samples)), samples).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(samples.tobytes())
    return out.getvalue()


def recognize(wav: bytes, *, language_callback=None) -> str:
    exe = whisper_exe()
    if exe is None or not WHISPER_MODEL.is_file():
        raise RuntimeError(INSTALL_MESSAGE)
    try:
        with tempfile.TemporaryDirectory(prefix="x4voice-") as temp:
            folder = Path(temp)
            audio, output = folder / "question.wav", folder / "transcript"
            audio.write_bytes(mono_16k(wav))
            result = subprocess.run([str(exe), "-m", str(WHISPER_MODEL), "-f", str(audio), "-l", "auto", "-t", str(THREADS),
                                     "-ng", "-nt", "-otxt", "-of", str(output)], cwd=exe.parent, capture_output=True,
                                    timeout=50, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode != 0:
                raise RuntimeError("Whisper не смог распознать запись. Запусти InstallLocalVoice.bat для проверки установки.")
            text = output.with_suffix(".txt").read_text(encoding="utf-8-sig").strip()
            if language_callback and result.stderr:
                match = re.search(rb"auto-detected language:\s*([a-z-]+)", result.stderr)
                if match:
                    language_callback(match.group(1).decode("ascii"))
    except (OSError, ValueError, ImportError, subprocess.TimeoutExpired):
        raise RuntimeError("Ошибка локального распознавания. Проверь установку моделей и микрофон.") from None
    if not text or not any(char.isalnum() for char in text):
        raise RuntimeError("Не удалось разобрать речь. Попробуй ещё раз.")
    return " ".join(text.split())


def speech_chunks(text: str, limit: int = 330) -> list[str]:
    """Split long answers at word boundaries, favoring sentence endings."""
    words = text.split()
    chunks, current = [], ""
    for word in words:
        if current and len(current) + len(word) + 1 > limit:
            chunks.append(current)
            current = ""
        current = (current + " " + word).strip()
        if len(current) >= 150 and current.endswith((".", "!", "?")):
            chunks.append(current)
            current = ""
    if current:
        chunks.append(current)
    return chunks


class LocalVoice:
    def __init__(self):
        self.model = None
        self.lock = threading.Lock()

    def load(self):
        if not SILERO_FILE.is_file():
            raise RuntimeError(INSTALL_MESSAGE)
        try:
            import torch
            if self.model is None:
                torch.set_num_threads(THREADS)
                self.model = torch.package.PackageImporter(str(SILERO_FILE)).load_pickle("tts_models", "model")
                self.model.to(torch.device("cpu"))
            return self.model
        except Exception as exc:
            raise RuntimeError(f"Не удалось загрузить локальную модель Silero ({type(exc).__name__}). Проверь InstallLocalVoice.bat.") from None

    def synthesize(self, text: str, speaker: str, rate: str, canceled: threading.Event) -> bytes:
        if speaker not in SPEAKERS or rate not in RATES:
            raise RuntimeError("Неверные настройки голоса.")
        try:
            import numpy as np
            import torch
            pcm = bytearray()
            with self.lock:
                model = self.load()
                with torch.inference_mode():
                    for chunk in speech_chunks(russian_speech_text(spoken_number_text(text))):
                        if canceled.is_set():
                            raise RuntimeError("Озвучка отменена.")
                        # SSML is used only for the selected rate; player/AI text is escaped.
                        if rate == "medium":
                            audio = model.apply_tts(text=chunk, speaker=speaker, sample_rate=SAMPLE_RATE)
                        else:
                            ssml = f'<speak><prosody rate="{rate}">{escape(chunk)}</prosody></speak>'
                            audio = model.apply_tts(ssml_text=ssml, speaker=speaker, sample_rate=SAMPLE_RATE)
                        pcm.extend((np.clip(audio.detach().cpu().numpy(), -1.0, 1.0) * 32767).astype("<i2").tobytes())
                        pcm.extend(b"\x00\x00" * (SAMPLE_RATE // 10))
                        if len(pcm) > SAMPLE_RATE * 2 * 120:
                            raise RuntimeError("Локальная озвучка слишком длинная.")
            if not pcm:
                raise RuntimeError("Silero не сгенерировал звук.")
            out = io.BytesIO()
            with wave.open(out, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE)
                w.writeframes(pcm)
            return out.getvalue()
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Ошибка локальной озвучки Silero ({type(exc).__name__}).") from None


def preview_menu() -> None:
    import winsound
    settings = VoiceSettings.load()
    engine = LocalVoice()
    example = "Бортовой компьютер на связи. Готов помочь тебе с текущей миссией и управлением флотом."
    preview_audio = None
    preview_voice = None
    while True:
        print(f"\nТекущий голос: {settings.speaker} | Темп: {settings.rate}", flush=True)
        print(f"Распознавание: {settings.stt} | Озвучка: {settings.tts}")
        print(f"Фильтр X4: {VOICE_FILTERS[settings.voice_filter]} | Радиосвязь: {COMM_FILTERS[settings.comm_filter]}")
        for i, speaker in enumerate(SPEAKERS, 1):
            print(f"{i}. {speaker}")
        print("F. Фильтр голоса X4\nC. Фильтр радиосвязи X4\nP. Прослушать текущий голос (локально)\n"
              "T. Изменить темп\nR. Режим распознавания\nO. Режим озвучки\nS. Сохранить настройки и выйти\nQ. Выйти без сохранения")
        choice = input("Выбери голос для прослушивания или настройку: ").strip().lower()
        if choice == "q":
            return
        if choice == "s":
            settings.save()
            print("Настройки голоса сохранены. Перезапусти мост, если он уже работает.")
            return
        if choice in ("r", "o"):
            field = "stt" if choice == "r" else "tts"
            mode = input("Режим (local — бесплатно, cloud — платные голосовые API): ").strip().lower()
            if mode in ("local", "cloud"):
                setattr(settings, field, mode)
            continue
        if choice in ("f", "c"):
            field, filters = ("voice_filter", VOICE_FILTERS) if choice == "f" else ("comm_filter", COMM_FILTERS)
            options = tuple(filters)
            for index, name in enumerate(options, 1):
                selected = " (выбран)" if name == getattr(settings, field) else ""
                print(f"{index}. {filters[name]}{selected}")
            number = input("Выбери фильтр для прослушивания, Enter — отмена: ").strip()
            if not number.isdecimal() or not 1 <= int(number) <= len(options):
                continue
            setattr(settings, field, options[int(number) - 1])
        elif choice == "t":
            print("Темп: " + ", ".join(RATES))
            rate = input("Темп: ").strip().lower()
            if rate in RATES:
                settings.rate = rate
        elif choice.isdigit() and 1 <= int(choice) <= len(SPEAKERS):
            settings.speaker = SPEAKERS[int(choice) - 1]
        elif choice != "p":
            continue
        try:
            current_voice = (settings.speaker, settings.rate)
            if preview_audio is None or preview_voice != current_voice:
                preview_audio = engine.synthesize(example, *current_voice, threading.Event())
                preview_voice = current_voice
            wav = filter_wav(preview_audio, settings.voice_filter, settings.comm_filter)
            winsound.PlaySound(wav, winsound.SND_MEMORY)
        except (RuntimeError, ImportError) as exc:
            print(exc)


if __name__ == "__main__":
    preview_menu()
