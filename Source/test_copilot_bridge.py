import json
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from copilot_bridge import (Copilot, ReplyTransport, PIPE_LIMIT, api_error_detail, ask_api_key,
                            fit_legacy_reply, game_text, pack_reply, pack_voice_reply, unpack_question, valid_api_key,
                            partial_answer, stream_events, wait_for_game_exit)
from request_context import select_context, MAX_REQUEST_BYTES, fit_payload
from conversation_context import request_history, followup_query
from copilot_credentials import CredentialStoreError, load_key, save_key, delete_key
from copilot_memory import LocalMemory, NOTE_LIMIT, SLOTS


class BridgeTests(unittest.TestCase):
    @patch("win32event.WaitForSingleObject", side_effect=[258, 0])
    @patch("copilot_bridge.open_game_process")
    def test_wait_for_game_exit_allows_late_start(self, open_game, wait_process):
        game = Mock()
        open_game.side_effect = [None, game]
        server_done = Mock()
        server_done.is_set.return_value = False

        self.assertTrue(wait_for_game_exit(server_done))
        self.assertEqual(open_game.call_count, 2)
        self.assertEqual(wait_process.call_count, 2)
        game.Close.assert_called_once()

    @patch("copilot_bridge.snapshot", return_value={})
    def test_web_search_is_optional_and_bounded(self, _):
        bot = Copilot(Path("log"), "not-a-real-key")
        payload = json.loads(bot.answer_request("Как работает дипломатия?").data)
        self.assertIn({"type": "web_search", "search_context_size": "low"}, payload["tools"])
        self.assertEqual(payload["max_tool_calls"], 1)
        self.assertTrue(any(tool["type"] == "function" for tool in payload["tools"]))
        result = {"status": "completed", "output": [
            {"type": "web_search_call", "status": "completed"},
            {"type": "message", "content": [{"type": "output_text", "text": "Ответ о дипломатии."}]}]}
        self.assertEqual(bot.complete_answer("Как работает дипломатия?", result), "Ответ о дипломатии.")

    @staticmethod
    def sse(deltas, final=None, terminal="response.completed"):
        events = [{"type": "response.output_text.delta", "delta": delta} for delta in deltas]
        if final is not None:
            events.append({"type": terminal, "response": {"status": "completed", "output": [
                {"type": "message", "content": [{"type": "output_text", "text": final}]}]}})
        return io.BytesIO(b"".join(b"event: message\r\ndata: " + json.dumps(event).encode() + b"\r\n\r\n" for event in events))

    def collect_packet(self, bot, packet):
        if not packet.startswith(b"P|"):
            self.assertLessEqual(len(packet), PIPE_LIMIT)
            return packet
        _, identifier, _, total, part = packet.split(b"|", 4)
        parts = [part]
        self.assertLessEqual(len(packet), PIPE_LIMIT)
        for index in range(2, int(total) + 1):
            packet = bot.process(b"F|" + identifier + b"|" + str(index).encode())
            self.assertLessEqual(len(packet), PIPE_LIMIT)
            parts.append(packet.split(b"|", 4)[4])
        return b"".join(parts)

    def test_partial_structured_answer_never_exposes_memory_or_broken_unicode(self):
        original = 'Скажи "да".\nСектор A — Б 🚀.'
        wire = json.dumps({"answer": original, "memory_updates": [{"value": "secret memory"}]})
        for i in range(len(wire) + 1):
            prefix = partial_answer(wire[:i], True)
            self.assertTrue(original.startswith(prefix), repr(prefix))
            prefix.encode("utf-8")
        self.assertEqual(partial_answer(wire, True), original)

    @patch("copilot_bridge.STREAM_INTERVAL", 0)
    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={})
    def test_streamed_memory_reply_arrives_before_final_and_updates_once(self, _, urlopen):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "memory.json"
            mem = LocalMemory(path)
            answer = "Лети к станции. " + "Дальше " * 100 + "Готово."
            structured = json.dumps({"answer": answer, "memory_updates": [{"slot": "fleet", "value": "Купить майнер"}]}, ensure_ascii=False)
            deltas = [structured[:25], structured[25:100], structured[100:650], structured[650:]]
            urlopen.return_value = self.sse(deltas, structured)
            bot = Copilot(Path("log"), "not-a-real-key", memory=mem)
            packet = self.collect_packet(bot, bot.process(b"Q3|9|6869"))
            previews = []
            while packet.startswith(b"S|9|"):
                self.assertFalse(path.exists())
                previews.append(bytes.fromhex(packet.decode().split("|")[2]).decode())
                packet = self.collect_packet(bot, bot.process(b"N|9|"))
            self.assertGreaterEqual(len(previews), 2)
            self.assertTrue(all(answer.startswith(p) for p in previews))
            self.assertEqual(packet, pack_reply("9", answer))
            self.assertEqual(LocalMemory(path).notes["fleet"], "Купить майнер")
            self.assertEqual(len(LocalMemory(path).history), 2)
            urlopen.assert_called_once()
            self.assertTrue(json.loads(urlopen.call_args.args[0].data)["stream"])

    @patch("copilot_bridge.STREAM_INTERVAL", 0)
    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={})
    def test_disconnected_stream_keeps_memory_unchanged(self, _, urlopen):
        with TemporaryDirectory() as folder:
            mem = LocalMemory(Path(folder) / "memory.json")
            urlopen.return_value = self.sse(['{"answer": "Первая часть '])
            bot = Copilot(Path("log"), "not-a-real-key", memory=mem)
            self.assertTrue(bot.process(b"Q3|1|6869").startswith(b"S|1|"))
            self.assertTrue(bot.process(b"N|1|").startswith(b"E|1|"))
            self.assertEqual(mem.history, [])
            self.assertIsNone(bot.stream)

    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={})
    def test_connection_reset_retries_once_before_response(self, _, urlopen):
        answer = "Всё готово."
        urlopen.side_effect = [URLError(ConnectionResetError(10054, "reset")), self.sse([answer], answer)]
        bot = Copilot(Path("log"), "not-a-real-key")
        packet = bot.process(b"Q4|1|6869")
        while packet.startswith(b"S|1|"):
            packet = bot.process(b"N|1|")
        self.assertEqual(packet, pack_reply("1", answer))
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(urlopen.call_args_list[0].args[0].data, urlopen.call_args_list[1].args[0].data)
        self.assertEqual(len(bot.history), 2)

    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={})
    def test_repeated_reset_reports_transport_reason(self, _, urlopen):
        urlopen.side_effect = URLError(ConnectionResetError(10054, "reset"))
        bot = Copilot(Path("log"), "not-a-real-key")
        packet = bot.process(b"Q4|1|6869")
        self.assertTrue(packet.startswith(b"E|1|"))
        self.assertIn("10054", bytes.fromhex(packet.decode().split("|")[2]).decode())
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(len(bot.history), 0)

    @patch("copilot_bridge.snapshot")
    def test_recipe_request_keeps_mission_and_links_but_drops_unrelated_telemetry(self, snapshot):
        snapshot.return_value = {
            "player": {"game_time_seconds": 10},
            "missions": {"items": [{"active": True, "objective": "Раздобыть: Изысканные блюда (0 / 1)"}]},
            "inventory_catalog": {"items": [
                {"ware_id": "inv_meal", "name": "Изысканные блюда", "sources": [], "recipe": [
                    {"ware_id": "inv_spice", "name": "Специи", "required_amount": 3}
                ]},
            ]},
            "market": {"items": [{"container_type": "station", "station": "Станция", "container_id": "12",
                                   "station_code": "ABC-123"}]},
            "mining": {"items": []},
            "shipyard": {"items": []},
        }
        bot = Copilot(Path("log"), "not-a-real-key")
        req = bot.answer_request("Посмотри текущую миссию и дай компоненты для крафта блюда", stream=True)
        telemetry = json.loads(json.loads(req.data)["input"][-1]["content"])["telemetry"]
        self.assertIn("missions", telemetry)
        self.assertEqual(telemetry["inventory_search"]["active_mission_items"][0]["recipe"][0]["required_amount"], 3)
        self.assertNotIn("market", telemetry)
        self.assertNotIn("mining", telemetry)
        self.assertNotIn("shipyard", telemetry)
        self.assertIn("Станция", bot.link_targets)
        self.assertIn("Изысканные блюда".encode(), req.data)
        compound, _ = select_context({"inventory_search": telemetry["inventory_search"], "news": {}},
                                     "Объясни текущую миссию и рецепт, а также новости", set())
        self.assertIn("news", compound)
        self.assertIn("inventory_search", compound)

        req = bot.answer_request("Посмотри каких ингридиентов мне не хватает для Изысканного Брюда", stream=True)
        telemetry = json.loads(json.loads(req.data)["input"][-1]["content"])["telemetry"]
        self.assertLessEqual(len(req.data), MAX_REQUEST_BYTES)
        self.assertEqual(telemetry["inventory_search"]["matches"][0]["recipe"][0]["required_amount"], 3)
        self.assertNotIn("mining", telemetry)

    def test_request_budget_keeps_complete_recipes_and_core_fleet(self):
        recipe = [{"name": f"Ингредиент {n}", "required_amount": n, "owned_amount": 0} for n in range(1, 21)]
        fleet = [{"ship_id": f"ABC-{n}", "name": f"Шахтёр {n}"} for n in range(3)]
        context = {
            "inventory_search": {"matches": [{"name": "Блюдо", "recipe": recipe}], "current_stock": [{"name": "А" * 1000}] * 100},
            "fleet": {"items": fleet},
            "mining": {"requested_wares": ["ore"], "recommended_locations": [{"sector": "Б" * 300}] * 50},
        }
        payload = {"instructions": "I" * 32000, "input": [{"role": "user", "content": ""}]}
        body = fit_payload(payload, {"question": "Какие ингредиенты и шахтёры?", "telemetry": context, "background_tasks": {}}, [])
        self.assertLessEqual(len(body), MAX_REQUEST_BYTES)
        result = json.loads(json.loads(body)["input"][-1]["content"])
        self.assertEqual(result["telemetry"]["inventory_search"]["matches"][0]["recipe"], recipe)
        self.assertEqual(result["telemetry"]["fleet"]["items"], fleet)
        self.assertEqual(result["telemetry"]["mining"]["requested_wares"], ["ore"])
        self.assertIn("inventory_search.current_stock", result["telemetry_scope"]["limited_lists"])

    def test_request_budget_preserves_active_missions_when_other_lists_are_exhausted(self):
        active = {"active": True, "name": "Праведная Империя Паранид", "objective": "Поговорить: Улманчассат",
                  "description": "A" * 1000, "faction": "paranid"}
        inactive = {"active": False, "name": "Другой контракт", "description": "B" * 700}
        context = {
            "guidance": {"has_active_mission": True, "mission_type": "fight"},
            "missions": {"items": [inactive, inactive, active], "total_count": 3},
            "news": {"large_metadata": "C" * 900},
        }
        payload = {"input": [{"role": "user", "content": ""}]}
        body = fit_payload(payload, {"question": "Какая активная миссия?", "telemetry": context,
                                     "background_tasks": {}}, [], limit=1900)
        self.assertLessEqual(len(body), 1900)
        result = json.loads(json.loads(body)["input"][-1]["content"])
        self.assertEqual(result["telemetry"]["missions"]["items"], [active])
        self.assertEqual(result["telemetry_scope"]["limited_lists"]["missions.items"], {"included": 1, "total": 3})
        self.assertIn("news", result["telemetry_scope"]["omitted_sections"])
        self.assertEqual(context["missions"]["items"], [inactive, inactive, active])

    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot")
    def test_confirmed_stock_uses_short_local_reply_and_remembers_item(self, snapshot, urlopen):
        def station(identifier, name, code, tick, traders):
            return {"station_id": identifier, "station": name, "station_code": code, "sector": "Аргон Прайм",
                    "game_time_seconds": tick, "trader_count": len(traders), "failed_count": 0,
                    "items": [{"trader_id": str(i), "trader": trader, "trader_type": "trader", "ware_id": "inv_steak",
                               "ware": "Стейк аргну", "amount": amount, "observed_price_credits": None}
                              for i, (trader, amount) in enumerate(traders)]}
        current = station("12", "Фабрика", "ABC-123", 100, [("Торговец А", 4)])
        old = station("13", "Док", "DEF-456", 50, [("Торговец Б", 2), ("Торговец В", 1)])
        snapshot.return_value = {"player": {"game_time_seconds": 105},
                                 "inventory_catalog": {"items": [{"ware_id": "inv_steak", "name": "Стейк аргну", "sources": []}]},
                                 "npc_inventory": {"current": current, "last_seen_stations": [current, old]}}
        bot = Copilot(Path("log"), "not-a-real-key")
        question = "Где найти Стейк аргну?"
        packet = self.collect_packet(bot, bot.process(b"Q4|1|" + question.encode().hex().encode()))
        fields = packet.decode().split("|")
        self.assertEqual(fields[0], "L")
        expected = ("Аргон Прайм - Фабрика (ABC-123)\n- Торговец А - 4 шт.\n\nПоследнее наблюдение:\n"
                    "Аргон Прайм - Док (DEF-456)\n- Торговец Б - 2 шт.\n- Торговец В - 1 шт.")
        self.assertEqual(bytes.fromhex(fields[3]).decode(), expected)
        self.assertEqual(bot.history[-1]["content"], expected)
        urlopen.assert_not_called()
        payload = json.loads(bot.answer_request("А сколько у него?", stream=True).data)
        telemetry = json.loads(payload["input"][-1]["content"])["telemetry"]
        self.assertEqual(telemetry["inventory_search"]["matches"][0]["ware_id"], "inv_steak")
        self.assertEqual(payload["input"][-3]["content"], question)
        self.assertEqual(payload["input"][-2]["content"], expected)
        english = bot.local_answer("Where can I find Стейк аргну?")
        self.assertIn("4 units", english)
        self.assertIn("Last observation:", english)
        urlopen.assert_not_called()

    def test_session_memory_keeps_older_exchanges_without_more_request_messages(self):
        with TemporaryDirectory() as folder:
            mem = LocalMemory(Path(folder) / "memory.json")
            bot = Copilot(Path("log"), "not-a-real-key", memory=mem)
            bot.remember_answer("Где достать Карбоновый фильтр?", "На торговой станции.", [])
            for i in range(8):
                bot.remember_answer(f"Вопрос {i}", f"Ответ {i}", [])
            self.assertEqual(len(bot.history), 18)
            self.assertEqual(len(LocalMemory(mem.path).history), 8)
            selected = request_history("Где Карбоновый фильтр?", bot.history)
            self.assertLessEqual(len(selected), 8)
            self.assertEqual(selected[0]["content"], "Где достать Карбоновый фильтр?")
            self.assertEqual(selected[-1]["content"], "Ответ 7")

    def test_followup_chain_resolves_previous_item_but_new_name_wins(self):
        from chat_links import collect_targets
        catalog = [{"ware_id": "inv_steak", "name": "Стейк аргну"}, {"ware_id": "inv_spice", "name": "Редкие специи"}]
        targets = collect_targets({"inventory_catalog": {"items": catalog}})
        messages = [{"role": role, "content": text} for role, text in [
            ("user", "Где купить Стейк аргну?"), ("assistant", "У торговца А."),
            ("user", "А сколько у него?"), ("assistant", "4 шт."),
        ]]
        analysis, reference = followup_query("А где он?", messages, targets, catalog)
        self.assertIn("Стейк аргну", analysis)
        self.assertEqual(reference[0]["content"], messages[0]["content"])
        self.assertEqual(followup_query("А где найти Редкие специи?", messages, targets, catalog)[0],
                         "А где найти Редкие специи?")

    @patch("copilot_bridge.STREAM_INTERVAL", 0)
    @patch("copilot_bridge.VoiceSession")
    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={})
    def test_voice_stream_transcript_before_answer_and_speech_only_once(self, _, urlopen, voice_cls):
        voice = voice_cls.return_value
        voice.finish.return_value = "Где я?"
        answer = "Ты в секторе Аргон."
        urlopen.return_value = self.sse(["Ты в ", "секторе Аргон."], answer)
        bot = Copilot(Path("log"), "not-a-real-key")
        self.assertTrue(bot.process(b"B|1|").startswith(b"R|1|"))
        self.assertTrue(bot.process(b"V3|2|").startswith(b"T|2|"))
        urlopen.assert_not_called()
        voice.speak.assert_not_called()
        packet = bot.process(b"N|2|")
        while packet.startswith(b"S|2|"):
            voice.speak.assert_not_called()
            packet = bot.process(b"N|2|")
        self.assertEqual(packet, pack_voice_reply("2", "Где я?", answer))
        voice.speak.assert_called_once_with(answer)
        voice.finish.assert_called_once()
        urlopen.assert_called_once()

    @patch("copilot_bridge.STREAM_INTERVAL", 0)
    @patch("copilot_bridge.VoiceSession")
    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={"ware_link_catalog": {"items": [
        {"ware_id": "microchips", "name": "Микрочипы"}
    ]}})
    def test_linked_stream_text_and_voice(self, _, urlopen, voice_cls):
        answer = "В энциклопедии найди Микрочипы."
        voice = voice_cls.return_value
        voice.finish.return_value = "Что это?"
        bot = Copilot(Path("log"), "not-a-real-key")
        for request_packet in (b"Q4|1|6869", b"V4|2|"):
            urlopen.return_value = self.sse(["В энциклопедии ", "найди Микрочипы."], answer)
            packet = self.collect_packet(bot, bot.process(request_packet))
            while packet.startswith((b"S|", b"T|")):
                packet = self.collect_packet(bot, bot.process(b"N|" + request_packet.split(b"|")[1] + b"|"))
            fields = packet.decode().split("|")
            self.assertEqual(fields[0], "L")
            self.assertEqual(bytes.fromhex(fields[3]).decode(), answer)
            self.assertIn("ware,", bytes.fromhex(fields[4]).decode())
            self.assertNotIn("ware_link_catalog", json.loads(json.loads(urlopen.call_args.args[0].data)["input"][-1]["content"])["telemetry"])
        voice.speak.assert_called_once_with(answer)

    def test_legacy_replies_never_exceed_actual_winpipe_buffer(self):
        for packet in (pack_reply("123456789012", "Ж" * 1200),
                       pack_voice_reply("123456789012", "Я" * 400, "Ж" * 1200)):
            safe = fit_legacy_reply(packet)
            self.assertLessEqual(len(safe), PIPE_LIMIT)
            for encoded in safe.decode().split("|")[2:]:
                self.assertIsInstance(bytes.fromhex(encoded).decode("utf-8"), str)
            self.assertTrue(bytes.fromhex(safe.decode().split("|")[-1]).decode().endswith("..."))

    @patch("copilot_bridge.Copilot.answer", return_value="Ж" * 900)
    def test_chunked_text_reply_is_lossless_without_repeating_request(self, answer):
        bot = Copilot(Path("log"), "not-a-real-key")
        first = bot.process(b"Q2|9|6869")
        chunks = []
        header = first.split(b"|", 4)
        self.assertEqual(header[:3], [b"P", b"9", b"1"])
        total = int(header[3]); chunks.append(header[4])
        for index in range(2, total + 1):
            packet = bot.process(f"F|9|{index}".encode())
            self.assertLessEqual(len(packet), PIPE_LIMIT)
            parts = packet.split(b"|", 4)
            self.assertEqual(parts[:4], [b"P", b"9", str(index).encode(), str(total).encode()])
            chunks.append(parts[4])
        self.assertEqual(b"".join(chunks), pack_reply("9", "Ж" * 900))
        answer.assert_called_once_with("hi")

    @patch("copilot_bridge.VoiceSession")
    @patch("copilot_bridge.Copilot.answer", return_value="Ж" * 900)
    def test_chunked_voice_reply_does_not_repeat_recognition_or_speech(self, answer, voice_cls):
        voice = voice_cls.return_value
        voice.finish.return_value = "Я" * 130
        bot = Copilot(Path("log"), "not-a-real-key")
        bot.process(b"B|1|")
        first = bot.process(b"V2|2|").split(b"|", 4)
        total = int(first[3]); parts = [first[4]]
        for i in range(2, total + 1):
            parts.append(bot.process(f"F|2|{i}".encode()).split(b"|", 4)[4])
        self.assertEqual(b"".join(parts), pack_voice_reply("2", "Я" * 130, "Ж" * 900))
        voice.finish.assert_called_once(); answer.assert_called_once(); voice.speak.assert_called_once()
        voice.stop_speech.assert_not_called()

    def test_chunk_cache_rejects_unknown_request(self):
        transport = ReplyTransport()
        transport.wrap(pack_reply("4", "Ж" * 1200), True)
        self.assertTrue(transport.fetch("5", 2).startswith(b"E|5|"))
        self.assertTrue(transport.fetch("4", 999).startswith(b"E|4|"))

    @patch.dict(os.environ, {}, clear=True)
    @patch("copilot_bridge.prompt_api_key")
    @patch("copilot_bridge.save_key")
    @patch("copilot_bridge.load_key", return_value="sk-test-123456789012345")
    def test_saved_key_skips_prompt(self, load, save, prompt):
        self.assertEqual(ask_api_key(), "sk-test-123456789012345")
        load.assert_called_once()
        save.assert_not_called()
        prompt.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch("copilot_bridge.prompt_api_key", return_value="sk-test-123456789012345")
    @patch("copilot_bridge.save_key")
    @patch("copilot_bridge.load_key", return_value=None)
    def test_first_run_prompts_and_saves(self, load, save, prompt):
        self.assertEqual(ask_api_key(), "sk-test-123456789012345")
        prompt.assert_called_once_with(save=True)
        save.assert_called_once_with("sk-test-123456789012345")

    @patch.dict(os.environ, {}, clear=True)
    @patch("copilot_bridge.prompt_api_key", return_value="sk-test-123456789012345")
    @patch("copilot_bridge.save_key")
    @patch("copilot_bridge.load_key")
    def test_temporary_key_does_not_touch_store(self, load, save, prompt):
        self.assertEqual(ask_api_key(session_only=True), "sk-test-123456789012345")
        prompt.assert_called_once_with(save=False)
        load.assert_not_called()
        save.assert_not_called()

    @patch.dict(os.environ, {"OPENAI_API_KEY": "sk-test-123456789012345"}, clear=True)
    @patch("copilot_bridge.prompt_api_key")
    @patch("copilot_bridge.load_key")
    def test_environment_key_has_priority(self, load, prompt):
        self.assertEqual(ask_api_key(), "sk-test-123456789012345")
        load.assert_not_called()
        prompt.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch("copilot_bridge.prompt_api_key", return_value="sk-test-123456789012345")
    @patch("copilot_bridge.save_key", side_effect=CredentialStoreError("failed"))
    @patch("copilot_bridge.load_key", side_effect=CredentialStoreError("failed"))
    def test_unavailable_store_allows_session_key(self, load, save, prompt):
        self.assertEqual(ask_api_key(), "sk-test-123456789012345")

    @patch("win32cred.CredWrite")
    @patch("win32cred.CredRead")
    @patch("win32cred.CredDelete")
    def test_win32_credential_format(self, delete, read, write):
        import win32cred
        key = "sk-test-123456789012345"
        read.return_value = {"CredentialBlob": key.encode("utf-16-le")}
        save_key(key, target="X4 Copilot/Test")
        self.assertEqual(write.call_args.args[0]["CredentialBlob"], key)
        self.assertEqual(write.call_args.args[0]["Persist"], win32cred.CRED_PERSIST_LOCAL_MACHINE)
        self.assertEqual(load_key(target="X4 Copilot/Test"), key)
        self.assertTrue(delete_key(target="X4 Copilot/Test"))
        delete.assert_called_once_with("X4 Copilot/Test", win32cred.CRED_TYPE_GENERIC, 0)

    def test_game_text_plain_punctuation(self):
        original = 'Это **«Друг Федерации»** — поговори с Meera Cente.\n• **Цель**: «Чёрное солнце IV»…'
        expected = 'Это "Друг Федерации" - поговори с Meera Cente.\n- Цель: "Чёрное солнце IV"...'
        self.assertEqual(game_text(original), expected)
        self.assertEqual(bytes.fromhex(pack_reply("1", original).decode().split("|")[2]).decode(), expected)

    def test_wire_cyrillic(self):
        question = "Где моя миссия?"
        self.assertEqual(unpack_question(f"Q|7|{question.encode().hex()}".encode()), ("7", question))
        self.assertEqual(bytes.fromhex(pack_reply("7", question).decode().split("|")[2]).decode(), question)

    def test_invalid_request(self):
        for raw in (b"Q|id|61", b"Q|1|zz", b"Q|1|", b"other"):
            with self.assertRaises((ValueError, UnicodeError)):
                unpack_question(raw)

    def test_api_key_validation(self):
        self.assertFalse(valid_api_key("\x16"))
        self.assertFalse(valid_api_key("s"))
        self.assertFalse(valid_api_key("sk-too-short"))
        self.assertTrue(valid_api_key("sk-proj-1234567890_TestOnly"))

    def test_api_error_detail_redacts_key(self):
        body = json.dumps({"error": {"message": "Bad request using sk-example_secret", "code": "invalid_request"}}).encode()
        exc = HTTPError("https://api.openai.com/v1/responses", 400, "Bad Request", {}, io.BytesIO(body))
        detail = api_error_detail(exc, "sk-example_secret")
        self.assertIn("invalid_request", detail)
        self.assertIn("Bad request", detail)
        self.assertNotIn("sk-example_secret", detail)

    @patch("copilot_bridge.snapshot", return_value={"player": {"sector": "Аргон", "balance_credits": 25}})
    def test_mock_context(self, _):
        result = Copilot(Path("log")).process(b"Q|1|6869").decode().split("|")
        self.assertEqual(result[:2], ["A", "1"])
        self.assertIn("Аргон", bytes.fromhex(result[2]).decode())

    @patch("copilot_bridge.compact_stock_answer", return_value=None)
    @patch("copilot_bridge.snapshot", return_value={})
    def test_english_question_uses_language_adaptive_model(self, snapshot, compact):
        bot = Copilot(Path("log"), "not-a-real-key")
        question = "Where can I buy antimatter cells?"
        self.assertIsNone(bot.local_answer(question))
        self.assertEqual(compact.call_args.kwargs["language"], "en")
        payload = json.loads(bot.answer_request(question).data)
        self.assertIn("на языке последнего вопроса", payload["instructions"])
        self.assertNotIn("Отвечай по-русски", payload["instructions"])
        self.assertIn(question, payload["input"][-1]["content"])

    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={"player": {"sector": "Аргон"},
                                                    "mission_offers": {"items": [{"name": "Доставка"}]}})
    def test_openai_request_is_mocked(self, _, urlopen):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self): return json.dumps({"output": [{"type": "message", "content": [{"type": "output_text", "text": "Ответ"}]}]}).encode()
        urlopen.return_value = FakeResponse()
        bot = Copilot(Path("log"), "not-a-real-key")
        self.assertEqual(bot.answer("Где я?"), "Ответ")
        req = urlopen.call_args.args[0]
        body = json.loads(req.data)
        self.assertFalse(body["store"])
        self.assertIn("Аргон", body["input"][-1]["content"])
        self.assertEqual(json.loads(body["input"][-1]["content"])["telemetry"]["mission_offers"]["items"][0]["name"],
                         "Доставка")
        self.assertEqual(len(bot.history), 2)

    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={"player": {"sector": "Аргон"}})
    def test_persistent_memory_roundtrip(self, _, urlopen):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self):
                content = {"answer": "План принят.", "memory_updates": [{"slot": "fleet", "value": "Купить три майнера"}]}
                return json.dumps({"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(content)}]}]}).encode()
        with TemporaryDirectory() as folder:
            p = Path(folder) / "memory.json"
            urlopen.return_value = FakeResponse()
            first = Copilot(Path("log"), "not-a-real-key", memory=LocalMemory(p))
            self.assertEqual(first.answer("Хочу купить три майнера"), "План принят.")
            self.assertEqual(urlopen.call_count, 1)
            second = Copilot(Path("log"), "not-a-real-key", memory=LocalMemory(p))
            self.assertEqual(len(second.history), 2)
            self.assertEqual(second.memory.notes["fleet"], "Купить три майнера")
            self.assertEqual(second.answer("Напомни мой план"), "План принят.")
            body = json.loads(urlopen.call_args.args[0].data)
            self.assertEqual(body["text"]["format"]["type"], "json_schema")
            self.assertEqual(body["input"][0]["content"], "Хочу купить три майнера")
            self.assertEqual(json.loads(body["input"][-1]["content"])["memory"]["notes"]["fleet"], "Купить три майнера")
            self.assertNotIn("not-a-real-key", p.read_text(encoding="utf-8"))
            self.assertEqual(urlopen.call_count, 2)

    @patch("copilot_bridge.request.urlopen")
    def test_local_memory_commands_are_free(self, urlopen):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "memory.json"
            bot = Copilot(Path("log"), "not-a-real-key", memory=LocalMemory(p))
            self.assertIn("Запомнил", bot.answer("/запомни Играю мирным торговцем"))
            self.assertIn("Играю мирным торговцем", bot.answer("/память"))
            self.assertEqual(LocalMemory(p).manual, ["Играю мирным торговцем"])
            self.assertIn("очищена", bot.answer("/память очистить"))
            self.assertEqual(LocalMemory(p).manual, [])
            self.assertEqual(len(bot.history), 0)
            urlopen.assert_not_called()

    def test_memory_is_bounded_and_preserves_unchanged_sections(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "memory.json"
            mem = LocalMemory(p)
            mem.remember("Вопрос", "Ответ", [{"slot": "goals", "value": "Строить станцию"}])
            for i in range(10):
                mem.remember(f"Вопрос {i}", "Ответ" * 500, [{"slot": "fleet", "value": "а" * 2000}, {"slot": "unknown", "value": "что угодно"}])
            loaded = LocalMemory(p)
            self.assertEqual(len(loaded.history), 8)
            self.assertEqual(len(loaded.history[-1]["content"]), 1200)
            self.assertEqual(loaded.notes["goals"], "Строить станцию")
            self.assertEqual(len(loaded.notes["fleet"]), NOTE_LIMIT)
            self.assertTrue(set(loaded.notes).issubset(SLOTS))

    @patch("copilot_bridge.request.urlopen")
    @patch("copilot_bridge.snapshot", return_value={})
    def test_incomplete_response_does_not_change_memory(self, _, urlopen):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self):
                return json.dumps({"status": "incomplete", "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"answer":"часть'}]}]}).encode()
        with TemporaryDirectory() as folder:
            p = Path(folder) / "memory.json"
            mem = LocalMemory(p)
            mem.add_manual("Сохранить заметку")
            original = p.read_bytes()
            urlopen.return_value = FakeResponse()
            bot = Copilot(Path("log"), "not-a-real-key", memory=mem)
            with self.assertRaises(RuntimeError):
                bot.answer("Вопрос")
            self.assertEqual(p.read_bytes(), original)

    def test_corrupt_memory_is_not_overwritten(self):
        with TemporaryDirectory() as folder:
            p = Path(folder) / "memory.json"
            p.write_text("invalid JSON", encoding="utf-8")
            with self.assertRaises(ValueError):
                LocalMemory(p)
            self.assertEqual(p.read_text(encoding="utf-8"), "invalid JSON")


if __name__ == "__main__":
    unittest.main()
