"""Offline synthesis in the languages of installed Windows speech voices."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import threading
import wave
from xml.sax.saxutils import escape


# The Windows voice API identifies voices using BCP 47 tags. The speech
# services may use ISO 639-3 codes for some languages.
LANGUAGE_ALIASES = {
    "rus": "ru", "eng": "en", "deu": "de", "fra": "fr", "spa": "es",
    "ita": "it", "por": "pt", "ces": "cs", "pol": "pl", "ukr": "uk",
    "bul": "bg", "tur": "tr", "jpn": "ja", "kor": "ko", "zho": "zh",
    "cmn": "zh", "yue": "zh-hk",
}


def normalize_language(language: str) -> str:
    language = language.lower().replace("_", "-")
    return LANGUAGE_ALIASES.get(language, language)


def detect_language(text: str) -> str:
    """Use a local classifier when transcription supplied no language."""
    try:
        import langid
    except ImportError:
        raise RuntimeError("Run InstallVoice.bat or InstallLocalVoice.bat to install multilingual voice support.") from None
    language, _ = langid.classify(text)
    return normalize_language(language)


# The script is constant. Voice data and SSML are supplied as UTF-8 JSON, so
# neither generated answers nor recognized language codes are executable code.
WINDOWS_SYNTHESIS = r'''
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime] | Out-Null
$primary = $request.language.Split('-')[0]
$voices = @([Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object { $_.Language.Split('-')[0] -eq $primary })
if ($voices.Count -eq 0) { [Console]::WriteLine('VOICE_MISSING'); exit 2 }
$voice = $voices | Sort-Object -Property @{Expression={ $_.Language -ne $request.language }}, @{Expression={ $_.Gender.ToString() -ne $request.gender }} | Select-Object -First 1
$synth = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::new()
$stream = $null
$memory = $null
try {
    $synth.Voice = $voice
    $ssml = '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="' + $voice.Language + '"><prosody rate="' + $request.rate + '">' + $request.text + '</prosody></speak>'
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
    $task = $method.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke($null, @($synth.SynthesizeSsmlToStreamAsync($ssml)))
    $task.GetAwaiter().GetResult() | Out-Null
    $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result)
    $memory = [System.IO.MemoryStream]::new()
    $stream.CopyTo($memory)
    [Console]::WriteLine([Convert]::ToBase64String($memory.ToArray()))
} finally {
    if ($stream) { $stream.Dispose() }
    if ($memory) { $memory.Dispose() }
    $synth.Dispose()
}
'''


def synthesize_windows(text: str, language: str, speaker: str, rate: str, canceled: threading.Event) -> bytes:
    language = normalize_language(language)
    if canceled.is_set():
        raise RuntimeError("Speech canceled.")
    request = json.dumps({
        "language": language,
        "gender": "Male" if speaker in ("aidar", "eugene") else "Female",
        "rate": rate,
        "text": escape(text),
    }, ensure_ascii=False).encode("utf-8")
    try:
        process = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_SYNTHESIS],
            input=request, capture_output=True, timeout=70,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if process.returncode == 2 and process.stdout.strip() == b"VOICE_MISSING":
            raise RuntimeError(f"No installed Windows speech voice for {language}. Install its speech language pack or select cloud TTS in Settings.bat.")
        if process.returncode:
            raise RuntimeError(f"Windows speech synthesis failed for {language}.")
        if canceled.is_set():
            raise RuntimeError("Speech canceled.")
        wav = base64.b64decode(process.stdout.strip(), validate=True)
        with wave.open(io.BytesIO(wav), "rb") as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2 or not audio.getnframes():
                raise ValueError("Invalid PCM audio")
        return wav
    except (OSError, ValueError, EOFError, wave.Error, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Windows speech synthesis failed for {language}.") from exc
