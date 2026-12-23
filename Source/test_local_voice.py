import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import wave

from copilot_bridge import Copilot
from copilot_voice import VoiceSession, wav_bytes
from local_voice import VoiceSettings, mono_16k, recognize, speech_chunks
from speech_pronunciation import russian_speech_text, spoken_number_text


class LocalVoiceTests(unittest.TestCase):
    def test_english_game_names_are_speakable_in_russian(self):
        original = "Поговори с Meera Cente на Elite Vanguard в Black Hole Sun IV. Корабль NMD-734."
        spoken = russian_speech_text(original)
        self.assertIn("Мира Сенте", spoken)
        self.assertIn("Элит Вэнгард", spoken)
        self.assertIn("Блэк Хоул Сан четыре", spoken)
        self.assertIn("эн эм ди-734", spoken)
        self.assertNotRegex(spoken, r"[A-Za-z]")
        self.assertIn("Meera Cente", original)

    @patch("speech_pronunciation.dictionary", return_value={})
    def test_unknown_english_name_has_offline_fallback(self, dictionary):
        self.assertNotRegex(russian_speech_text("Корабль Starbringer из Yilxen."), r"[A-Za-z]")

    def test_numeric_alerts_are_spelled_out_for_silero(self):
        cases = {
            "Трюм заполнен на 95%.": "Трюм заполнен на девяносто пять процентов.",
            "Трюм заполнен на 100 процентов.": "Трюм заполнен на сто процентов.",
            "Баланс — 1 000 000 кр.": "Баланс — один миллион кредитов.",
            "Баланс 1000000 кредитов.": "Баланс один миллион кредитов.",
            "1%, 22%, 11%.": "один процент, двадцать два процента, одиннадцать процентов.",
            "1,5 кр.": "одна целая пять десятых кредита.",
            "0,05%": "ноль целых пять сотых процента",
            "2 минуты, 21 секунда": "две минуты, двадцать одна секунда",
            "ABC-007": "ABC ноль ноль семь",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(spoken_number_text(original), expected)

    def test_voice_settings_default_to_no_paid_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "voice.json"
            settings = VoiceSettings.load(path)
            self.assertEqual((settings.stt, settings.tts), ("local", "local"))
            self.assertEqual(settings.speaker, "eugene")
            self.assertIn("xenia", settings.command("/голос xenia"))
            self.assertIn("slow", settings.command("/темп slow"))
            loaded = VoiceSettings.load(path)
            self.assertEqual((loaded.speaker, loaded.rate), ("xenia", "slow"))
            self.assertEqual((loaded.stt, loaded.tts), ("local", "local"))

    @patch("copilot_bridge.request.urlopen")
    def test_voice_settings_commands_are_free(self, urlopen):
        with tempfile.TemporaryDirectory() as folder:
            settings = VoiceSettings(path=Path(folder) / "voice.json")
            bot = Copilot(Path("log"), "not-a-real-key", voice_settings=settings)
            self.assertIn("baya", bot.answer("/голос baya"))
            self.assertIn("cloud", bot.answer("/речь stt cloud"))
            self.assertEqual((settings.stt, settings.tts), ("cloud", "local"))
            bot.answer("/речь local")
            self.assertEqual((settings.stt, settings.tts), ("local", "local"))
            urlopen.assert_not_called()

    @patch("copilot_voice.local_recognize", return_value="Локальный вопрос")
    @patch("copilot_voice.transcribe")
    def test_local_recognition_never_calls_cloud(self, cloud, local):
        voice = VoiceSession("not-a-real-key", VoiceSettings())
        voice.recorder = Mock()
        voice.recorder.finish.return_value = b"wav"

        def transcribe_local(audio, *, language_callback):
            language_callback("ru")
            return "Локальный вопрос"

        local.side_effect = transcribe_local
        self.assertEqual(voice.finish(), "Локальный вопрос")
        self.assertEqual(local.call_args.args, (b"wav",))
        self.assertTrue(callable(local.call_args.kwargs["language_callback"]))
        self.assertEqual(voice.question_language, "ru")
        cloud.assert_not_called()

    @patch("copilot_voice.local_recognize", side_effect=RuntimeError("local failure"))
    @patch("copilot_voice.transcribe")
    def test_local_failure_does_not_fall_back_to_cloud(self, cloud, local):
        voice = VoiceSession("not-a-real-key", VoiceSettings())
        voice.recorder = Mock()
        voice.recorder.finish.return_value = b"wav"
        with self.assertRaises(RuntimeError):
            voice.finish()
        cloud.assert_not_called()

    @patch("copilot_voice.synthesize")
    @patch("winsound.PlaySound")
    @patch("copilot_voice.threading.Thread")
    def test_local_output_uses_selected_voice_only(self, thread, play, cloud):
        thread.side_effect = lambda **kwargs: Mock(start=kwargs["target"])
        voice = VoiceSession("not-a-real-key", VoiceSettings(speaker="xenia", rate="slow"))
        voice.local_voice = Mock()
        voice.local_voice.synthesize.return_value = wav_bytes(b"\x00\x20" * 2400, 24000)
        voice.speak("Ответ")
        args = voice.local_voice.synthesize.call_args.args
        self.assertEqual(args[:3], ("Ответ", "xenia", "slow"))
        self.assertNotEqual(play.call_args.args[0], voice.local_voice.synthesize.return_value)
        cloud.assert_not_called()

    def test_whisper_resampling(self):
        audio = wav_bytes(b"\x00\x00" * 48000, 48000)
        with wave.open(io.BytesIO(mono_16k(audio)), "rb") as w:
            self.assertEqual(w.getframerate(), 16000)
            self.assertEqual(w.getnframes(), 16000)

    def test_whisper_temp_files_are_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "whisper-cli.exe"; exe.touch()
            model = Path(folder) / "ggml-small.bin"; model.touch()
            paths = []
            def fake_run(args, **kwargs):
                path = Path(args[args.index("-f") + 1]); paths.append(path)
                self.assertTrue(path.is_file())
                with wave.open(str(path), "rb") as w:
                    self.assertEqual(w.getframerate(), 16000)
                Path(args[args.index("-of") + 1] + ".txt").write_text("Тестовый вопрос", encoding="utf-8")
                self.assertIn("-ng", args)
                self.assertEqual(args[args.index("-l") + 1], "auto")
                return Mock(returncode=0, stderr=b"whisper_full_with_state: auto-detected language: ru (p = 0.99)")
            with patch("local_voice.whisper_exe", return_value=exe), patch("local_voice.WHISPER_MODEL", model), patch("local_voice.subprocess.run", side_effect=fake_run):
                detected = []
                self.assertEqual(recognize(wav_bytes(b"\x00\x00" * 16000, 16000), language_callback=detected.append), "Тестовый вопрос")
                self.assertEqual(detected, ["ru"])
            self.assertFalse(paths[0].exists())
            self.assertFalse(paths[0].parent.exists())

    def test_speech_chunks_preserve_words(self):
        text = " ".join(["Проверка голоса."] * 100)
        chunks = speech_chunks(text)
        self.assertEqual(" ".join(chunks), text)
        self.assertTrue(all(len(c) <= 330 for c in chunks))


if __name__ == "__main__":
    unittest.main()
