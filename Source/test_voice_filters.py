import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave

import numpy as np

from copilot_voice import VoiceSession, wav_bytes
from local_voice import VoiceSettings, preview_menu
from voice_filters import COMM_FILTERS, DEFAULT_VOICE_FILTER, VOICE_FILTERS, filter_wav


RATE = 24000


def tone():
    t = np.arange(RATE) / RATE
    return wav_bytes((np.sin(2 * np.pi * 440 * t) * 8000).astype("<i2").tobytes(), RATE)


def read_pcm(wav):
    with wave.open(io.BytesIO(wav), "rb") as source:
        assert source.getframerate() == RATE and source.getnchannels() == 1 and source.getsampwidth() == 2
        return np.frombuffer(source.readframes(source.getnframes()), dtype="<i2")


class VoiceFilterTests(unittest.TestCase):
    def test_existing_settings_default_to_betty_and_persist_choices(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice.json"
            path.write_text(json.dumps({"speaker": "xenia", "rate": "slow"}), encoding="utf-8")
            settings = VoiceSettings.load(path)
            self.assertEqual((settings.voice_filter, settings.comm_filter), (DEFAULT_VOICE_FILTER, "Normal"))
            self.assertEqual((settings.speaker, settings.rate), ("xenia", "slow"))
            settings.voice_filter = "Race_Boron"
            settings.comm_filter = "Comm_NPC"
            settings.save()
            settings = VoiceSettings.load(path)
            self.assertEqual((settings.voice_filter, settings.comm_filter), ("Race_Boron", "Comm_NPC"))
            settings.command("/темп fast")
            self.assertEqual(VoiceSettings.load(path).voice_filter, "Race_Boron")

    def test_all_filter_combinations_preserve_pcm_and_are_bounded(self):
        raw = tone()
        for voice in VOICE_FILTERS:
            for comm in COMM_FILTERS:
                with self.subTest(voice=voice, comm=comm):
                    processed = filter_wav(raw, voice, comm)
                    samples = read_pcm(processed)
                    expected = RATE * 3 if voice == "Special_StationAnnouncement" else RATE
                    self.assertEqual(len(samples), expected)
                    self.assertLessEqual(np.max(np.abs(samples.astype(float))), 32767 * 0.951)
                    self.assertGreater(np.max(np.abs(samples)), 0)
                    if voice in ("Normal", "Race_Argon", "Race_Split") and comm == "Normal":
                        self.assertEqual(processed, raw)
                    else:
                        self.assertNotEqual(processed, raw)

    def test_race_pitch_directions(self):
        for voice, expected_frequency in (("Race_Paranid", 440 / 1.3), ("Race_Boron", 440 / 0.8)):
            samples = read_pcm(filter_wav(tone(), voice))
            frequency = np.argmax(np.abs(np.fft.rfft(samples * np.hanning(len(samples)))))
            self.assertAlmostEqual(frequency, expected_frequency, delta=3)

    def test_preview_uses_selected_filters_and_saves(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice.json"
            settings = VoiceSettings.load(path)
            raw = tone()
            with patch("local_voice.VoiceSettings.load", return_value=settings), \
                 patch("local_voice.LocalVoice.synthesize", return_value=raw) as synthesize, \
                 patch("winsound.PlaySound") as play, \
                 patch("builtins.input", side_effect=["f", "4", "c", "2", "p", "s"]):
                preview_menu()
            synthesize.assert_called_once()
            self.assertEqual(play.call_count, 3)
            saved = VoiceSettings.load(path)
            self.assertEqual((saved.voice_filter, saved.comm_filter), ("Race_Boron", "Comm_Standard"))
            self.assertEqual(play.call_args.args[0], filter_wav(raw, saved.voice_filter, saved.comm_filter))

    def test_cloud_and_local_alert_use_the_same_selected_filter(self):
        raw = tone()
        settings = VoiceSettings(tts="cloud", voice_filter="Race_Teladi", comm_filter="Comm_Standard")
        expected = filter_wav(raw, settings.voice_filter, settings.comm_filter)
        voice = VoiceSession("not-a-real-key", settings)
        with patch("copilot_voice.synthesize", return_value=raw) as cloud, \
             patch.object(voice.local_voice, "synthesize", return_value=raw) as local, \
             patch("winsound.PlaySound") as play:
            voice.speak("Ответ")
            voice.output_thread.join(timeout=3)
            self.assertEqual(play.call_args.args[0], expected)
            voice.speak("Оповещение", local_only=True)
            voice.output_thread.join(timeout=3)
            self.assertEqual(play.call_args.args[0], expected)
            cloud.assert_called_once()
            local.assert_called_once()

    def test_silence_and_cancellation(self):
        silent = wav_bytes(b"\x00\x00" * RATE, RATE)
        self.assertEqual(filter_wav(silent), silent)
        canceled = threading.Event()
        canceled.set()
        with self.assertRaises(RuntimeError):
            filter_wav(tone(), canceled=canceled)
