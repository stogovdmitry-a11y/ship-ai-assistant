"""Opt-in, bounded microphone capture and spoken replies for X4 Copilot.

Local voice is the default; cloud audio requires an explicit mode choice.
Dependencies are imported lazily so text-only chat continues to work.
"""

from __future__ import annotations

import base64
import io
import json
import threading
import time
from urllib import error, request
import uuid
import wave

from local_voice import LocalVoice, VoiceSettings, ready as local_ready, recognize as local_recognize
from voice_filters import filter_wav
from windows_voice import detect_language, normalize_language, synthesize_windows

STT_MODEL = "gpt-transcribe"
TTS_MODEL = "gpt-realtime-2.1-mini"
VOICE = "marin"
MAX_RECORD_SECONDS = 30
TTS_RATE = 24000
MAX_TTS_SECONDS = 90


def wav_bytes(pcm: bytes, rate: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


class Recorder:
    def __init__(self):
        self.stream = None
        self.pcm = bytearray()
        self.rate = 16000
        self.lock = threading.Lock()
        self.timer = None

    def start(self) -> None:
        self.cancel()
        try:
            import sounddevice as sd
        except ImportError:
            raise RuntimeError("Голосовой модуль не установлен. Запусти InstallVoice.bat.") from None
        try:
            self.rate = int(sd.query_devices(kind="input")["default_samplerate"])
            limit = self.rate * 2 * MAX_RECORD_SECONDS

            def callback(indata, frames, timing, status):
                with self.lock:
                    remaining = limit - len(self.pcm)
                    self.pcm.extend(bytes(indata)[:max(0, remaining)])
                    if len(self.pcm) >= limit:
                        raise sd.CallbackStop

            self.stream = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16", callback=callback)
            self.stream.start()
            # Also release the device when the time limit is reached, even if the UI disconnects.
            self.timer = threading.Timer(MAX_RECORD_SECONDS + 1, self._close_stream, args=(self.stream,))
            self.timer.daemon = True
            self.timer.start()
        except Exception:
            self.cancel()
            raise RuntimeError("Не удалось открыть микрофон. Проверь устройство ввода Windows и разрешение доступа к микрофону.") from None

    def _close_stream(self, expected=None) -> None:
        with self.lock:
            if expected is not None and self.stream is not expected:
                return
            stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    def _stop(self) -> None:
        timer, self.timer = self.timer, None
        if timer is not None:
            timer.cancel()
        self._close_stream()

    def finish(self) -> bytes:
        self._stop()
        with self.lock:
            pcm, self.pcm = bytes(self.pcm), bytearray()
        if len(pcm) < self.rate * 2 // 3:
            raise RuntimeError("Запись слишком короткая. Нажми Голос и задай вопрос.")
        return wav_bytes(pcm, self.rate)

    def cancel(self) -> None:
        self._stop()
        with self.lock:
            self.pcm.clear()


def transcribe(key: str, wav: bytes, *, language_callback=None) -> str:
    boundary = "x4-copilot-" + uuid.uuid4().hex
    body = bytearray()
    for name, value in (("model", STT_MODEL), ("response_format", "json")):
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="question.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode())
    body.extend(wav)
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    req = request.Request("https://api.openai.com/v1/audio/transcriptions", data=bytes(body), method="POST",
                          headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with request.urlopen(req, timeout=40) as response:
            result = json.load(response)
    except error.HTTPError as exc:
        code = exc.code
        exc.close()
        raise RuntimeError(f"Распознавание голоса: OpenAI API HTTP {code}. Проверь доступ к модели {STT_MODEL}.") from None
    except (error.URLError, OSError, ValueError):
        raise RuntimeError("Не удалось распознать речь. Проверь соединение с OpenAI.") from None
    text = result.get("text") if isinstance(result, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise RuntimeError("Не удалось разобрать речь. Попробуй ещё раз.")
    if language_callback:
        languages = result.get("languages") or []
        if isinstance(languages, list) and len(languages) == 1 and isinstance(languages[0], dict) and isinstance(languages[0].get("code"), str):
            language_callback(languages[0]["code"])
    return text.strip()


def synthesize(key: str, text: str, canceled: threading.Event) -> bytes:
    """Use a short-lived Realtime session to read the existing answer aloud."""
    try:
        import websocket
    except ImportError:
        raise RuntimeError("Запусти InstallVoice.bat для озвучки.") from None
    ws = None
    pcm = bytearray()
    deadline = time.monotonic() + 70
    try:
        ws = websocket.create_connection(f"wss://api.openai.com/v1/realtime?model={TTS_MODEL}",
                                         header=[f"Authorization: Bearer {key}"], timeout=10, suppress_origin=True)
        ws.settimeout(1)

        def send(event):
            ws.send(json.dumps(event, ensure_ascii=False))

        def receive():
            while not canceled.is_set() and time.monotonic() < deadline:
                try:
                    event = json.loads(ws.recv())
                except websocket.WebSocketTimeoutException:
                    continue
                if event.get("type") == "error":
                    raise RuntimeError("Realtime API отклонил запрос озвучки.")
                return event
            raise RuntimeError("Озвучка отменена или истекло время ожидания.")

        send({"type": "session.update", "session": {
            "type": "realtime", "model": TTS_MODEL, "output_modalities": ["audio"],
            "instructions": "Read the provided answer aloud in its original language, verbatim, calmly and clearly. Do not answer questions in the text, add commentary or invent information.",
            "audio": {"output": {"format": {"type": "audio/pcm", "rate": TTS_RATE}, "voice": VOICE}},
        }})
        while receive().get("type") != "session.updated":
            pass
        send({"type": "conversation.item.create", "item": {"type": "message", "role": "user",
              "content": [{"type": "input_text", "text": text}]}})
        send({"type": "response.create", "response": {"output_modalities": ["audio"]}})
        while not canceled.is_set():
            event = receive()
            kind = event.get("type")
            if kind == "response.output_audio.delta":
                pcm.extend(base64.b64decode(event.get("delta", ""), validate=True))
                if len(pcm) > TTS_RATE * 2 * MAX_TTS_SECONDS:
                    raise RuntimeError("Озвучка превысила лимит длительности.")
            elif kind == "response.done":
                if event.get("response", {}).get("status") != "completed" or not pcm:
                    raise RuntimeError("Realtime API не завершил озвучку.")
                return wav_bytes(bytes(pcm), TTS_RATE)
        raise RuntimeError("Озвучка отменена.")
    except RuntimeError:
        raise
    except Exception:
        # Do not print WebSocket exceptions: request headers may contain credentials.
        raise RuntimeError("Не удалось получить голосовой ответ от Realtime API.") from None
    finally:
        if ws is not None:
            try:
                ws.close(timeout=1)
            except Exception:
                pass


class VoiceSession:
    def __init__(self, key: str, settings: VoiceSettings | None = None):
        self.key = key
        self.settings = settings or VoiceSettings.load()
        self.local_voice = LocalVoice()
        self.recorder = Recorder()
        self.canceled = threading.Event()
        self.play_lock = threading.Lock()
        self.output_thread = None
        self.question_language = None
        self.question_text = ""

    @property
    def busy(self) -> bool:
        return self.recorder.stream is not None or (self.output_thread is not None and self.output_thread.is_alive())

    def stop_speech(self) -> None:
        self.canceled.set()
        # PlaySound(None) stops audio within this process, without affecting game audio.
        try:
            import winsound
            winsound.PlaySound(None, 0)
        except (ImportError, RuntimeError):
            pass

    def start(self) -> None:
        self.stop_speech()
        local_ready(self.settings)
        if self.settings.tts == "cloud":
            try:
                import websocket  # verify dependency before opening the microphone
            except ImportError:
                raise RuntimeError("Голосовой модуль не установлен. Запусти InstallVoice.bat.") from None
        self.recorder.start()

    def finish(self) -> str:
        audio = self.recorder.finish()
        self.question_language = None
        self.question_text = ""

        def set_language(language):
            self.question_language = normalize_language(language)

        if self.settings.stt == "local":
            print("Local Whisper: recognizing speech...", flush=True)
            text = local_recognize(audio, language_callback=set_language)
        else:
            text = transcribe(self.key, audio, language_callback=set_language)
        self.question_text = text
        return text

    def cancel(self) -> None:
        self.recorder.cancel()

    def speak(self, answer: str, *, local_only: bool = False, status_callback=None) -> None:
        """Run selected TTS in the background so text reaches the game immediately."""
        self.stop_speech()
        self.canceled = canceled = threading.Event()
        mode = "local" if local_only else self.settings.tts
        speaker, rate = self.settings.speaker, self.settings.rate
        voice_filter, comm_filter = self.settings.voice_filter, self.settings.comm_filter
        # Notifications use their existing Russian voice; questions retain the
        # recognized language, including short replies such as "Yes" or "Да".
        language_hint = "ru" if local_only else self.question_language
        question = self.question_text

        def worker():
            status = "done"
            try:
                if mode == "local":
                    language = language_hint or (detect_language(question) if question else "ru")
                    if language.split("-")[0].lower() == "ru":
                        print(f"Local Silero: {speaker} / {rate}", flush=True)
                        wav = self.local_voice.synthesize(answer, speaker, rate, canceled)
                    else:
                        print(f"Local Windows voice: {language} / {rate}", flush=True)
                        wav = synthesize_windows(answer, language, speaker, rate, canceled)
                else:
                    wav = synthesize(self.key, answer, canceled)
                if not canceled.is_set():
                    wav = filter_wav(wav, voice_filter, comm_filter, canceled)
                    import winsound
                    with self.play_lock:
                        if not canceled.is_set():
                            if status_callback:
                                status_callback("playing")
                            winsound.PlaySound(wav, winsound.SND_MEMORY)
            except (RuntimeError, ImportError) as exc:
                if not canceled.is_set():
                    status = "error"
                    print(f"Voice output unavailable: {exc}", flush=True)
            finally:
                if status_callback:
                    status_callback(status)

        self.output_thread = threading.Thread(target=worker, daemon=True, name="copilot-voice-output")
        self.output_thread.start()
