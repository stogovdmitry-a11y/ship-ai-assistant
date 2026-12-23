import base64
import io
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from copilot_bridge import Copilot
from copilot_voice import STT_MODEL, TTS_MODEL, Recorder, VoiceSession, synthesize, transcribe, wav_bytes
from local_voice import VoiceSettings


class VoiceTests(unittest.TestCase):
    @patch("copilot_bridge.Copilot.answer", return_value="Ответ")
    @patch("copilot_bridge.VoiceSession")
    def test_only_voice_asks_are_spoken(self, voice_cls, answer):
        voice = voice_cls.return_value
        voice.finish.return_value = "Где моя миссия?"
        bot = Copilot(Path("log"), "not-a-real-key")
        self.assertEqual(bot.process(b"Q|1|6869").split(b"|")[0], b"A")
        voice_cls.assert_not_called()
        self.assertEqual(bot.process(b"B|2|"), b"R|2|")
        voice.start.assert_called_once()
        kind, identifier, q, a = bot.process(b"V|3|").decode().split("|")
        self.assertEqual((kind, identifier), ("V", "3"))
        self.assertEqual(bytes.fromhex(q).decode(), "Где моя миссия?")
        self.assertEqual(bytes.fromhex(a).decode(), "Ответ")
        voice.speak.assert_called_once_with("Ответ")
        bot.process(b"Q|4|6869")
        self.assertEqual(voice.speak.call_count, 1)
        self.assertEqual(bot.process(b"C|5|"), b"C|5|")
        voice.cancel.assert_called()

    def test_mock_mode_never_accesses_microphone(self):
        bot = Copilot(Path("log"))
        self.assertTrue(bot.process(b"B|1|").startswith(b"E|1|"))
        self.assertIsNone(bot.voice)

    @patch("copilot_voice.request.urlopen")
    def test_transcription_sends_multipart_wav(self, urlopen):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'{"text":"hello","languages":[{"code":"en"}]}'
        urlopen.return_value = response
        audio = wav_bytes(b"\x00\x00" * 16000, 16000)
        languages = []
        self.assertEqual(transcribe("not-a-real-key", audio, language_callback=languages.append), "hello")
        self.assertEqual(languages, ["en"])
        req = urlopen.call_args.args[0]
        self.assertIn(STT_MODEL.encode(), req.data)
        self.assertIn(audio, req.data)
        self.assertNotIn(b'languages[]', req.data)
        self.assertIn("multipart/form-data", req.get_header("Content-type"))

    def test_realtime_voice_reads_answer_only(self):
        pcm = b"\x00\x00" * 100
        events = [
            {"type": "session.created"}, {"type": "session.updated"},
            {"type": "response.output_audio.delta", "delta": base64.b64encode(pcm).decode()},
            {"type": "response.done", "response": {"status": "completed"}},
        ]
        ws = Mock()
        ws.recv.side_effect = [json.dumps(e) for e in events]
        fake = SimpleNamespace(create_connection=Mock(return_value=ws), WebSocketTimeoutException=TimeoutError)
        with patch.dict(sys.modules, {"websocket": fake}):
            audio = synthesize("not-a-real-key", "Ответ Copilot", threading.Event())
        with wave.open(io.BytesIO(audio), "rb") as wav:
            self.assertEqual(wav.getframerate(), 24000)
            self.assertEqual(wav.readframes(100), pcm)
        self.assertIn(TTS_MODEL, fake.create_connection.call_args.args[0])
        sent = [json.loads(c.args[0]) for c in ws.send.call_args_list]
        self.assertEqual(sent[1]["item"]["content"][0]["text"], "Ответ Copilot")
        self.assertEqual(sent[2]["response"]["output_modalities"], ["audio"])
        ws.close.assert_called_once()

    def test_recorder_canceled_audio_is_discarded(self):
        recorder = Recorder()
        recorder.pcm.extend(b"\x00\x00" * 1000)
        recorder.cancel()
        self.assertFalse(recorder.pcm)
        with self.assertRaises(RuntimeError):
            recorder.finish()

    @patch("copilot_voice.threading.Thread")
    @patch("winsound.PlaySound")
    def test_voice_output_reports_actual_playback_and_errors(self, play, thread):
        thread.side_effect = lambda **kwargs: Mock(start=kwargs["target"])
        voice = VoiceSession("not-a-real-key", VoiceSettings())
        voice.local_voice = Mock()
        voice.local_voice.synthesize.return_value = wav_bytes(b"\x00\x20" * 2400, 24000)
        status = Mock()
        voice.speak("Ответ", status_callback=status)
        self.assertEqual([call.args[0] for call in status.call_args_list], ["playing", "done"])
        self.assertNotEqual(play.call_args.args[0], voice.local_voice.synthesize.return_value)
        status.reset_mock()
        voice.local_voice.synthesize.side_effect = RuntimeError("synthesis failed")
        voice.speak("Ответ", status_callback=status)
        status.assert_called_once_with("error")

    @patch("copilot_voice.local_recognize")
    @patch("copilot_voice.synthesize_windows")
    @patch("copilot_voice.synthesize")
    @patch("copilot_voice.threading.Thread")
    @patch("winsound.PlaySound")
    def test_english_speech_uses_local_windows_voice(self, play, thread, cloud, windows_speech, local):
        thread.side_effect = lambda **kwargs: Mock(start=kwargs["target"])
        voice = VoiceSession("not-a-real-key", VoiceSettings())
        voice.recorder = Mock()
        voice.recorder.finish.return_value = b"wav"
        voice.local_voice = Mock()
        voice.local_voice.synthesize.return_value = wav_bytes(b"\x00\x20" * 2400, 24000)
        windows_speech.return_value = wav_bytes(b"\x00\x20" * 2400, 24000)

        def recognize_english(audio, *, language_callback):
            language_callback("en")
            return "What is the status of my ship?"

        local.side_effect = recognize_english
        self.assertEqual(voice.finish(), "What is the status of my ship?")
        voice.speak("Ready.")
        self.assertEqual(windows_speech.call_args.args[:4], ("Ready.", "en", "eugene", "medium"))
        voice.local_voice.synthesize.assert_not_called()
        cloud.assert_not_called()
        # An unrelated background alert keeps its existing Russian voice.
        voice.speak("Трюм заполнен.", local_only=True)
        voice.local_voice.synthesize.assert_called_once()
        cloud.assert_not_called()
        # A missing local voice reports an error instead of using paid speech.
        windows_speech.side_effect = RuntimeError("No installed voice")
        feedback = Mock()
        voice.speak("Ready.", status_callback=feedback)
        feedback.assert_called_once_with("error")
        cloud.assert_not_called()

        def recognize_russian(audio, *, language_callback):
            language_callback("ru")
            return "Где мой корабль?"

        local.side_effect = recognize_russian
        self.assertEqual(voice.finish(), "Где мой корабль?")
        voice.speak("Готово.")
        self.assertEqual(voice.local_voice.synthesize.call_args.args[0], "Готово.")
        cloud.assert_not_called()

    @patch("copilot_bridge.VoiceSession")
    def test_voice_stream_sends_status_for_its_request_id(self, voice_cls):
        bot = Copilot(Path("log"), "not-a-real-key")
        bot.ui_feedback = Mock()
        voice = voice_cls.return_value
        voice.finish.return_value = "Вопрос"

        def answer(_question):
            yield "Ответ"
            return "Ответ"

        with patch.object(bot, "stream_answer", side_effect=answer):
            self.assertTrue(bot.process(b"V4|17|").startswith(b"T|17|"))
            self.assertTrue(bot.process(b"N|17|").startswith(b"S|17|"))
            bot.process(b"N|17|")
        callback = voice.speak.call_args.kwargs["status_callback"]
        callback("playing")
        callback("done")
        self.assertEqual([call.args[0] for call in bot.ui_feedback.call_args_list],
                         [b"VOICE_STATUS|17|playing", b"VOICE_STATUS|17|done"])

    @patch("copilot_bridge.VoiceSession")
    @patch("copilot_bridge.Copilot.answer")
    def test_failed_recognition_does_not_send_text_request(self, answer, voice_cls):
        voice_cls.return_value.finish.side_effect = RuntimeError("no speech")
        bot = Copilot(Path("log"), "not-a-real-key")
        bot.process(b"B|1|")
        self.assertTrue(bot.process(b"V|2|").startswith(b"E|2|"))
        answer.assert_not_called()
        voice_cls.return_value.speak.assert_not_called()


if __name__ == "__main__":
    unittest.main()
