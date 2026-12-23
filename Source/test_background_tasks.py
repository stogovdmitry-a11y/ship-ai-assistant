from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import threading
import unittest
from unittest.mock import patch

from copilot_bridge import Copilot, serve
from background_tasks import BackgroundTasks, simple_rule


def batch(tick, actual, projected=1000, purpose="mine", ship_id="101ULL"):
    def wire(kind, *fields):
        return f"X4COPILOT|v2|{kind}|{tick}|" + "|".join(str(field).encode().hex() for field in fields) + "\n"

    ship = wire("MINER_SHIP", ship_id, "Магнетар", "ABC-123", "sector", purpose, "Magnetar", "false")
    fields = [ship_id, "solid", "Твёрдые", 1000, projected]
    if actual is not None:
        fields.append(actual)
    hold = wire("MINER_HOLD", *fields)
    return (f"X4COPILOT|v2|MINER_BEGIN|{tick}|2|2\n" + ship + hold +
            f"X4COPILOT|v2|MINER_END|{tick}\n").encode("utf-8")


def player_state(tick, balance, sector="Аргон Прайм"):
    return f"X4COPILOT|v2|STATE|{tick}|{int(balance * 100)}|{sector}|Элита|XYZ-123|100|100\n".encode("utf-8")


def fleet(tick, ships, total=None):
    emitted = len(ships)
    total = emitted if total is None else total
    rows = [f"X4COPILOT|v2|SHIP|{tick}|{code}|{name}|Аргон Прайм|Тип|{hull}|{shield}\n" for code, name, hull, shield in ships]
    return (f"X4COPILOT|v2|FLEET_BEGIN|{tick}|{total}|{emitted}\n" + "".join(rows) + f"X4COPILOT|v2|FLEET_END|{tick}\n").encode("utf-8")


def model_call(name, arguments):
    return {"status": "completed", "output": [{"type": "function_call", "name": name,
            "call_id": "call_1", "status": "completed", "arguments": json.dumps(arguments, ensure_ascii=False)}]}


def encoded_line(kind, tick, *values):
    return (f"X4COPILOT|v2|{kind}|{tick}|" + "|".join(str(value).encode("utf-8").hex() for value in values) + "\n").encode("utf-8")


def market(tick, price, side="station_sell"):
    header = f"X4COPILOT|v2|MARKET_BEGIN|{tick}|1|1|1|53686970|414243|536563746f72\n".encode()
    row = encoded_line("MARKET_OFFER", tick, "offer", "station-id", "Электростанция", "ABC-123", "Сектор", "station",
                       side, "energycells", "Энергоячейки", price, 100, 1, "container", 1, 16, 10, 1, 0, 0)
    return header + row + f"X4COPILOT|v2|MARKET_END|{tick}\n".encode()


def news(tick, owner):
    header = f"X4COPILOT|v2|NEWS_BEGIN|{tick}|1|1|{1000 + tick}|\n".encode()
    sector = encoded_line("NEWS_SECTOR", tick, "100ULL", "Альфа", owner, owner, "false")
    return header + sector + f"X4COPILOT|v2|NEWS_END|{tick}\n".encode()


class BackgroundTasksTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "x4.log"
        self.monitor = BackgroundTasks(self.path)

    def append(self, data):
        with self.path.open("ab") as file:
            file.write(data)
        self.monitor.poll()

    def test_station_stock_requires_all_wares_in_same_storage_and_persists(self):
        checkpoint = self.path.with_suffix(".json")
        self.monitor = BackgroundTasks(self.path, storage=checkpoint)
        rule = {"dataset": "station_stock", "title": "HQ supplies", "station_code": "ABC-123",
                "storage": "station", "repeat": False, "requirements": [
                    {"ware_id": "energycells", "ware": "Energy cells", "minimum": 1600},
                    {"ware_id": "advancedelectronics", "ware": "Advanced electronics", "minimum": 2000},
                ]}
        self.monitor.execute("create_background_tasks", {"tasks": [rule]})

        def stock(tick, energy, electronics, *, other_electronics=2000, truncated=False):
            rows = []
            for storage, values in (("station", (energy, electronics)), ("build_storage", (1600, other_electronics))):
                rows.append(encoded_line("STATION_STOCK_CONTAINER", tick, "100ULL", "HQ", "ABC-123", "Sector", "true", storage))
                for ware, name, amount in zip(("energycells", "advancedelectronics"), ("Energy cells", "Advanced electronics"), values):
                    rows.append(encoded_line("STATION_STOCK_WARE", tick, "100ULL", storage, ware, name, amount))
            count = len(rows)
            return (f"X4COPILOT|v2|STATION_STOCK_BEGIN|{tick}|{count + int(truncated)}|{count}\n".encode()
                    + b"".join(rows) + f"X4COPILOT|v2|STATION_STOCK_END|{tick}\n".encode())

        self.append(stock(15, 1600, 1999))
        self.assertFalse(self.monitor.pending)
        self.append(stock(30, 1599, 2000))
        self.assertFalse(self.monitor.pending)
        self.append(stock(45, 1600, 2000, truncated=True))
        self.assertFalse(self.monitor.pending)
        self.monitor = BackgroundTasks(self.path, storage=checkpoint)
        self.assertEqual(len(self.monitor.tasks), 1)
        self.append(stock(60, 1700, 2000))
        self.assertEqual(len(self.monitor.pending), 1)
        self.assertIn("1 700", self.monitor.pending[0].text)
        self.assertIn("2 000", self.monitor.pending[0].text)
        self.assertIn("HQ", self.monitor.pending[0].text)
        self.assertFalse(self.monitor.tasks)
        self.append(stock(75, 1700, 2000))
        self.assertEqual(len(self.monitor.pending), 1)

    def test_only_new_actual_full_batches_trigger_once_per_loading_cycle(self):
        self.path.write_bytes(batch(15, 1000))
        self.monitor.command("Сообщи мне, когда у любого шахтёра заполнится трюм")
        self.monitor.poll()
        self.assertFalse(self.monitor.pending)
        self.append(batch(30, None))  # Older protocol: reserved cargo only.
        self.append(batch(45, 50, 1000))
        self.assertFalse(self.monitor.pending)
        self.append(batch(60, 1000, 0))  # Cargo can be reserved for sale.
        self.assertIn("100%", self.monitor.pending.popleft().text)
        self.append(batch(75, 1000))
        self.assertFalse(self.monitor.pending)
        self.append(batch(90, 100))
        self.append(batch(105, 1000))
        self.assertIn("Магнетар", self.monitor.pending.popleft().text)

    def test_threshold_commands_and_stop(self):
        self.assertIsNone(self.monitor.command("Сколько у меня шахтёров?"))
        self.assertIn("90%", self.monitor.command("Следи за шахтёрами и предупреждай при заполнении на 90%"))
        self.assertIn("95%", self.monitor.command("Сообщи когда трюм шахтёра заполнится на девяносто пять процентов"))
        self.assertIn("от 1 до 100", self.monitor.command("/наблюдение 200"))
        self.append(batch(15, 949))
        self.assertFalse(self.monitor.pending)
        self.append(batch(30, 950))
        self.assertIn("95%", self.monitor.command("Покажи активные задачи наблюдения"))
        self.assertEqual(len(self.monitor.pending), 1)
        self.monitor.command("Перестань следить за шахтёрами")
        self.append(batch(45, 1000))
        self.assertFalse(self.monitor.pending)
        self.assertIn("нет", self.monitor.command("/наблюдение"))

    def test_balance_is_one_shot_and_independent_of_repeating_miners(self):
        self.path.write_bytes(player_state(5, 6000000))
        self.monitor.command("/баланс 5000000")
        self.monitor.command("/наблюдение 90")
        self.monitor.poll()
        self.assertFalse(self.monitor.pending)
        self.append(player_state(10, 4999999))
        self.append(batch(15, 900))
        self.assertIn("90%", self.monitor.pending.popleft().text)
        self.append(player_state(20, 5000000))
        self.assertIn("5 000 000 кр.", self.monitor.pending.popleft().text)
        self.assertEqual(len(self.monitor.tasks), 1)
        self.append(player_state(25, 6000000))
        self.assertFalse(self.monitor.pending)
        self.append(batch(30, 200))
        self.append(batch(45, 950))
        self.assertIn("95%", self.monitor.pending.popleft().text)

    def test_filtered_fleet_alerts_and_truncated_snapshot_does_not_rearm(self):
        rule = simple_rule("Корпус Эскорта", "fleet", "hull_percent", 50, repeat=True, operator="lt")
        rule["filters"] = [{"field": "ship_id", "operator": "eq", "value": "ABC-123"}]
        self.monitor.create([rule])
        self.append(fleet(30, [("ABC-123", "Эскорт", 60, 20), ("BBB-123", "Другой", 30, 30)]))
        self.assertFalse(self.monitor.pending)
        self.append(fleet(60, [("ABC-123", "Эскорт", 40, 20)]))
        self.assertIn("Эскорт", self.monitor.pending.popleft().text)
        self.append(fleet(90, [("BBB-123", "Другой", 30, 30)], total=2))
        self.append(fleet(120, [("ABC-123", "Эскорт", 30, 20)]))
        self.assertFalse(self.monitor.pending)
        self.append(fleet(150, [("ABC-123", "Эскорт", 80, 20)]))
        self.append(fleet(180, [("ABC-123", "Эскорт", 49, 20)]))
        self.assertIn("49%", self.monitor.pending.popleft().text)

    def test_counts_only_use_complete_observations_and_change_has_baseline(self):
        count = simple_rule("Два корабля с повреждениями", "fleet", "", 2)
        count.update(aggregate="count", filters=[{"field": "hull_percent", "operator": "lt", "value": 50}])
        sector = simple_rule("Смена сектора", "player", "sector", None, repeat=True, operator="changed")
        self.monitor.create([count, sector])
        self.append(fleet(30, [("ABC-123", "Первый", 40, 20), ("BBB-123", "Второй", 30, 20)], total=3))
        self.assertFalse(self.monitor.pending)
        self.append(player_state(35, 100, "Аргон Прайм"))
        self.assertFalse(self.monitor.pending)
        self.append(player_state(40, 100, "Хатиква"))
        self.assertIn("Хатиква", self.monitor.pending.popleft().text)
        self.append(fleet(60, [("ABC-123", "Первый", 40, 20), ("BBB-123", "Второй", 30, 20)]))
        self.assertIn("Количество — 2", self.monitor.pending.popleft().text)
        self.assertEqual(len(self.monitor.tasks), 1)

    def test_real_and_game_timer_and_cancellation(self):
        now = [0]
        self.monitor = BackgroundTasks(self.path, clock=lambda: now[0])
        self.monitor.create([simple_rule("Проверить торговлю", "timer", "elapsed_seconds", 20, repeat=True),
                             simple_rule("Игровое время", "game_timer", "elapsed_seconds", 10)])
        self.append(player_state(100, 0))
        now[0] = 20
        self.monitor.poll()
        self.assertIn("Проверить торговлю", self.monitor.pending.popleft().text)
        self.assertFalse(self.monitor.pending)
        self.append(player_state(110, 0))
        self.assertIn("Игровое время", self.monitor.pending.popleft().text)
        now[0] = 40
        self.monitor.poll()
        self.assertEqual(len(self.monitor.pending), 1)
        self.monitor.command("/задачи стоп 1")
        self.assertFalse(self.monitor.tasks)
        self.assertFalse(self.monitor.pending)

    def test_generic_trade_and_diplomacy_rules(self):
        cheap = simple_rule("Дешёвые энергоячейки", "market", "price_credits", 10, operator="le")
        cheap["filters"] = [{"field": "ware_id", "operator": "eq", "value": "energycells"},
                            {"field": "side", "operator": "eq", "value": "station_sell"}]
        conquest = simple_rule("Смена владельца сектора", "news_events", "", None, repeat=True, operator="exists")
        conquest["filters"] = [{"field": "type", "operator": "eq", "value": "sector_owner_changed"}]
        self.monitor.create([cheap, conquest])
        self.append(market(15, 20))
        self.append(market(30, 8, side="station_buy"))
        self.append(news(30, "Аргон"))
        self.assertFalse(self.monitor.pending)
        self.append(market(45, 10))
        self.assertIn("Энергоячейки, Электростанция", self.monitor.pending.popleft().text)
        self.append(news(60, "Телади"))
        alert = self.monitor.pending.popleft().text
        self.assertIn("Альфа", alert)
        self.assertIn("Телади", alert)
        self.append(news(75, "Телади"))
        self.assertFalse(self.monitor.pending)

    def test_trade_failure_alerts_use_native_failure_events_not_ship_movement(self):
        self.path.write_bytes(b"X4COPILOT|v2|TRADE_FAILURE|5|ADE-168|buy|offer_unavailable|ABC-123|175|Ware|Station|Trader\n")
        buy = simple_rule("Покупка сорвалась", "trade_failures", "", None, repeat=True, operator="exists")
        buy["filters"] = [{"field": "ship_id", "operator": "eq", "value": "ADE-168"},
                          {"field": "side", "operator": "eq", "value": "buy"}]
        sell = {**buy, "title": "Продажа сорвалась", "filters": [buy["filters"][0],
                {"field": "side", "operator": "eq", "value": "sell"}]}
        self.monitor.create([buy, sell])
        self.append(fleet(10, [("ADE-168", "Trader", 100, 100)]))
        self.append(b"X4COPILOT|v2|FLEET_BEGIN|15|1|1\nX4COPILOT|v2|SHIP|15|ADE-168|Trader|Other sector|Transport|100|100\nX4COPILOT|v2|FLEET_END|15\n")
        self.append(b"X4COPILOT|v2|TRADE_SUCCESS|16|ADE-168|buy|ABC-123\n")
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|17|OTHER|buy|offer_unavailable|ABC-123|175|Ware|Station|Other\n")
        self.assertFalse(self.monitor.pending)
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|18|ADE-168|buy|offer_unavailable|ABC-123|175|Ware|Station|Trader\n")
        alert = self.monitor.pending.popleft()
        self.assertEqual(alert.task_id, 1)
        self.assertIn("не смог купить", alert.text)
        self.assertIn("Station", alert.text)
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|19|ADE-168|sell|price_limit|ABC-123|250|Ware|Station|Trader\n")
        alert = self.monitor.pending.popleft()
        self.assertEqual(alert.task_id, 2)
        self.assertIn("не смог продать", alert.text)
        self.assertIn("минимальной цены 250", alert.text)
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|20|ADE-168|sell|offer_unavailable|ABC-123|250|Ware|Station|Trader\n")
        self.assertIn("Нет подходящего спроса", self.monitor.pending.popleft().text)
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|21|ADE-168|buy|price_limit|unavailable|100|Ware|unavailable|Trader\n")
        self.assertIn("максимальной цены 100", self.monitor.pending.popleft().text)
        self.assertFalse(self.monitor.pending)

    def test_trade_retries_are_grouped_until_the_failure_has_been_quiet(self):
        storage = self.path.with_suffix(".tasks.json")
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.monitor.create([simple_rule("Сорванная сделка", "trade_failures", "", None, repeat=True, operator="exists")])

        def failure(tick, ship="ADE-168", price=230):
            return f"X4COPILOT|v2|TRADE_FAILURE|{tick}|{ship}|sell|price_limit|MBD-126|{price}|Ware|Station|Trader\n".encode()

        self.append(failure(100))
        self.assertIn("ADE-168", self.monitor.take_notification().text)
        for tick in range(106, 250, 6):
            self.append(failure(tick))
        self.assertFalse(self.monitor.pending)
        self.append(failure(250, ship="OTHER"))
        self.assertIn("OTHER", self.monitor.take_notification().text)
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.append(failure(256))
        self.assertFalse(self.monitor.pending)
        self.append(failure(260, price=240))
        self.assertIn("240", self.monitor.take_notification().text)
        self.append(failure(320))
        self.assertIn("ADE-168", self.monitor.take_notification().text)
        self.assertFalse(self.monitor.pending)

    def test_restore_collapses_legacy_trade_backlog_and_keeps_retry_latch(self):
        storage = self.path.with_suffix(".tasks.json")
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.monitor.create([simple_rule("Сорванная сделка", "trade_failures", "", None, repeat=True, operator="exists")])
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|100|ADE-168|sell|price_limit|MBD-126|230|Ware|Station|Trader\n")
        saved = json.loads(storage.read_text(encoding="utf-8"))
        saved["tasks"][0]["previous"] = []
        saved["tasks"][0]["above"] = [[100, "ADE-168", "sell", "price_limit", "MBD-126", "Ware"]]
        saved["pending"] *= 12
        storage.write_text(json.dumps(saved), encoding="utf-8")

        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.assertEqual(len(self.monitor.pending), 1)
        self.monitor.take_notification()
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|106|ADE-168|sell|price_limit|MBD-126|230|Ware|Station|Trader\n")
        self.assertFalse(self.monitor.pending)
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|170|ADE-168|sell|price_limit|MBD-126|230|Ware|Station|Trader\n")
        self.assertEqual(len(self.monitor.pending), 1)

    def test_exploration_completion_only_for_requested_ship_and_sector(self):
        self.path.write_bytes(b"X4COPILOT|v2|EXPLORE_COMPLETE|5|EXP-123|Alpha|Scout\n")
        rule = simple_rule("Завершение разведки", "exploration_completed", "", None, operator="exists")
        rule["filters"] = [{"field": "ship_id", "operator": "eq", "value": "EXP-123"},
                           {"field": "sector", "operator": "eq", "value": "Alpha"}]
        self.monitor.create([rule])
        self.append(fleet(10, [("EXP-123", "Scout", 100, 100)]))
        self.append(b"X4COPILOT|v2|EXPLORE_COMPLETE|11|OTHER|Alpha|Other\n")
        self.append(b"X4COPILOT|v2|EXPLORE_COMPLETE|12|EXP-123|Beta|Scout\n")
        self.append(b"X4COPILOT|v2|EXPLORE_CANCELLED|13|EXP-123|Alpha|Scout\n")
        self.assertFalse(self.monitor.pending)
        self.append(b"X4COPILOT|v2|EXPLORE_COMPLETE|14|EXP-123|Alpha|Scout\n")
        alert = self.monitor.pending.popleft().text
        self.assertIn("Scout", alert)
        self.assertIn("Alpha", alert)
        self.assertIn("завершил", alert)
        self.assertFalse(self.monitor.tasks)

    def test_persistent_rules_pending_alerts_and_threshold_latch(self):
        storage = self.path.with_suffix(".tasks.json")
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.monitor.create([simple_rule("Шахтёры", "miners", "cargo_percent", 100, repeat=True),
                             simple_rule("Баланс", "player", "balance_credits", 100),
                             simple_rule("Отменяемый таймер", "timer", "elapsed_seconds", 900)])
        self.append(batch(15, 1000))
        self.append(player_state(20, 100))
        self.monitor.cancel([3])
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.assertEqual(list(self.monitor.tasks), [1])
        self.assertEqual(self.monitor.next_id, 4)
        self.assertEqual([item.task_id for item in self.monitor.pending], [1, 2])
        self.assertIn("100%", self.monitor.take_notification().text)
        self.assertIn("Баланс", self.monitor.take_notification().text)
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.append(batch(30, 1000))
        self.assertFalse(self.monitor.pending)
        self.append(batch(45, 50))
        self.append(batch(60, 1000))
        self.assertEqual(self.monitor.take_notification().task_id, 1)
        self.monitor.cancel([1])
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.assertFalse(self.monitor.tasks)
        self.assertFalse(self.monitor.pending)

    def test_resume_from_checkpoint_reads_only_new_events_and_finishes_partial_batch(self):
        storage = self.path.with_suffix(".tasks.json")
        self.monitor = BackgroundTasks(self.path, storage=storage)
        rule = simple_rule("Сорванная сделка", "trade_failures", "", None, repeat=True, operator="exists")
        self.monitor.create([rule, simple_rule("Шахтёры", "miners", "cargo_percent", 100, repeat=True)])
        self.append(b"X4COPILOT|v2|TRADE_FAILURE|10|ADE-168|buy|offer_unavailable|ABC-123|175|Ware|Station|Trader\n")
        self.monitor.take_notification()
        partial = batch(15, 1000)
        self.append(partial[:-4])
        with self.path.open("ab") as file:
            file.write(partial[-4:])
            file.write(b"X4COPILOT|v2|TRADE_FAILURE|20|ADE-168|sell|price_limit|ABC-123|175|Ware|Station|Trader\n")
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.monitor.poll()
        self.assertEqual([item.task_id for item in self.monitor.pending], [2, 1])
        self.assertIn("не смог продать", self.monitor.pending[-1].text)

    def test_timers_resume_after_offline_time_and_game_log_replacement(self):
        storage = self.path.with_suffix(".tasks.json")
        monotonic, wall = [0], [10000]
        self.monitor = BackgroundTasks(self.path, clock=lambda: monotonic[0], wall_clock=lambda: wall[0], storage=storage)
        self.monitor.create([simple_rule("Реальный таймер", "timer", "elapsed_seconds", 60),
                             simple_rule("Игровой таймер", "game_timer", "elapsed_seconds", 20)])
        self.append(player_state(100, 0))
        self.append(player_state(110, 0))
        monotonic[0], wall[0] = 2, 10065
        self.path.write_bytes(player_state(105, 0))
        self.monitor = BackgroundTasks(self.path, clock=lambda: monotonic[0], wall_clock=lambda: wall[0], storage=storage)
        self.monitor.poll()
        self.assertIn("Реальный таймер", self.monitor.take_notification().text)
        self.assertFalse(self.monitor.pending)
        self.append(player_state(115, 0))
        self.assertIn("Игровой таймер", self.monitor.take_notification().text)
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.assertFalse(self.monitor.tasks)

    def test_log_rewrite_rearms_only_after_threshold_falls(self):
        storage = self.path.with_suffix(".tasks.json")
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.monitor.command("/наблюдение 100")
        self.append(batch(100, 1000))
        self.monitor.take_notification()
        self.path.write_bytes(batch(110, 1000) + batch(120, 1000))
        self.monitor = BackgroundTasks(self.path, storage=storage)
        self.monitor.poll()
        self.assertFalse(self.monitor.pending)
        self.append(batch(130, 1))
        self.append(batch(140, 1000))
        self.assertEqual(len(self.monitor.pending), 1)

    def test_invalid_checkpoint_is_preserved_and_reported(self):
        storage = self.path.with_suffix(".tasks.json")
        storage.write_text("{invalid json", encoding="utf-8")
        self.monitor = BackgroundTasks(self.path, storage=storage)
        response = self.monitor.command("/баланс 100")
        self.assertIn("Не удалось восстановить", response)
        self.assertEqual(storage.read_text(encoding="utf-8"), "{invalid json")

    @patch("copilot_bridge.VoiceSession")
    def test_bridge_restores_and_acknowledges_saved_notification(self, voice_cls):
        storage = self.path.with_suffix(".tasks.json")
        bot = Copilot(self.path, tasks_storage=storage)
        bot.answer("/наблюдение 100")
        self.path.write_bytes(batch(15, 1000))
        bot.background_tasks.poll()
        self.assertEqual(len(bot.background_tasks.pending), 1)
        restored = Copilot(self.path, tasks_storage=storage)
        voice_cls.return_value.busy = False
        restored.poll_notifications()
        voice_cls.return_value.speak.assert_called_once()
        second = Copilot(self.path, tasks_storage=storage)
        second.poll_notifications()
        voice_cls.return_value.speak.assert_called_once()
        self.assertEqual(list(second.background_tasks.tasks), [1])

    def test_same_timer_duration_with_different_reminders_creates_independent_tasks(self):
        now = [0]
        self.monitor = BackgroundTasks(self.path, clock=lambda: now[0])
        first = simple_rule("Проверить торговлю", "timer", "elapsed_seconds", 60)
        second = simple_rule("Купить корабль", "timer", "elapsed_seconds", 60)
        self.monitor.create([first, second])
        self.assertEqual(len(self.monitor.tasks), 2)
        self.monitor.create([first])
        self.assertEqual(len(self.monitor.tasks), 2)
        now[0] = 60
        self.monitor.poll()
        self.assertEqual(len(self.monitor.pending), 2)

    def test_tool_timer_uses_dedicated_seconds_schema(self):
        balance = simple_rule("Баланс", "player", "balance_credits", 5000000)
        timer = {"title": "Проверить торговлю", "dataset": "timer", "delay_seconds": 1200, "repeat": False}
        answer = self.monitor.execute("create_background_tasks", {"tasks": [balance, timer]})
        self.assertIn("#1", answer)
        self.assertIn("#2", answer)
        self.assertEqual(self.monitor.tasks[2].rule["value"], 1200)

    def test_english_task_confirmations_are_localized(self):
        rule = simple_rule("Balance reaches 1000 credits", "player", "balance_credits", 1000)
        answer = self.monitor.execute("create_background_tasks", {"tasks": [rule], "language": "en"})
        self.assertIn("Task #1 created: Balance reaches 1000 credits", answer)
        self.assertIn("I will notify you once.", answer)
        self.assertIn("already active", self.monitor.execute("create_background_tasks", {"tasks": [rule], "language": "en"}))
        self.assertIn("Balance reaches 1000 credits", self.monitor.execute("list_background_tasks", {"language": "en"}))
        self.assertEqual(self.monitor.execute("cancel_background_tasks", {"ids": [1], "all": False, "language": "en"}), "Stopped tasks #1.")
        self.assertEqual(self.monitor.execute("list_background_tasks", {"language": "en"}), "No active background tasks.")
        timer = {"title": "Check trade", "dataset": "game_timer", "delay_seconds": 1200, "repeat": False}
        self.assertIn("1200 s, game time", self.monitor.execute("create_background_tasks", {"tasks": [timer], "language": "en"}))

    def test_invalid_multi_rule_call_is_atomic(self):
        valid = simple_rule("Баланс", "player", "balance_credits", 1000)
        invalid = simple_rule("Нет такого поля", "player", "enemy_attacker", 1)
        with self.assertRaises(ValueError):
            self.monitor.create([valid, invalid])
        self.assertFalse(self.monitor.tasks)
        with self.assertRaises(ValueError):
            self.monitor.create([simple_rule("Баланс", "player", "balance_credits", "миллион")])
        self.assertFalse(self.monitor.tasks)

    @patch("copilot_bridge.request.urlopen")
    def test_natural_language_tool_call_commits_only_completed_response(self, api):
        bot = Copilot(self.path, "test-key")
        rule = simple_rule("Накопить пять миллионов", "player", "balance_credits", 5000000)
        result = model_call("create_background_tasks", {"tasks": [rule]})
        event = json.dumps({"type": "response.completed", "response": result}, ensure_ascii=False)
        api.return_value = io.BytesIO(f"data: {event}\n\n".encode("utf-8"))
        question = "Дай знать голосом, когда накопится пять миллионов кредитов"
        reply = bot.process(f"Q3|9|{question.encode().hex()}".encode())
        self.assertTrue(reply.startswith(b"A|9|"))
        self.assertIn("5 000 000 кр.", bytes.fromhex(reply.decode().split("|")[2]).decode())
        payload = json.loads(api.call_args.args[0].data)
        self.assertEqual(payload["tools"][0]["name"], "create_background_tasks")
        self.assertIn("player.balance_credits", payload["instructions"])
        self.assertEqual(len(bot.background_tasks.tasks), 1)
        self.path.write_bytes(player_state(5, 5000000))
        bot.background_tasks.poll()
        self.assertEqual(len(bot.background_tasks.pending), 1)
        api.assert_called_once()
        incomplete = {**result, "status": "incomplete"}
        with self.assertRaises(RuntimeError):
            bot.complete_answer(question, incomplete)
        self.assertFalse(bot.background_tasks.tasks)

    def test_partial_log_errors_and_save_rewind_do_not_invent_transitions(self):
        self.monitor.command("/наблюдение 100")
        data = batch(100, 1000)
        self.append(data[:-4])
        self.assertFalse(self.monitor.pending)
        self.append(data[-4:])
        self.assertEqual(len(self.monitor.pending), 1)
        self.monitor.pending.clear()
        self.append(b"X4COPILOT|v2|MINER_ERROR|110|6572726f72\n")
        self.append(batch(120, 1000))
        self.assertFalse(self.monitor.pending)
        self.append(batch(130, 1000, purpose="trade", ship_id="102ULL"))
        self.assertFalse(self.monitor.pending)
        self.append(batch(30, 1000))
        self.assertEqual(len(self.monitor.pending), 1)

    @patch("copilot_bridge.VoiceSession")
    @patch("copilot_bridge.request.urlopen")
    def test_bridge_command_and_background_voice_without_api_or_pipe(self, api, voice_cls):
        bot = Copilot(self.path, "test-key")
        question = "Сообщи, когда трюм шахтёра заполнится"
        reply = bot.process(f"Q3|1|{question.encode().hex()}".encode())
        self.assertTrue(reply.startswith(b"A|1|"))
        self.path.write_bytes(batch(15, 1000))
        voice = voice_cls.return_value
        voice.busy = True
        bot.poll_notifications()
        voice.speak.assert_not_called()
        voice.busy = False
        bot.poll_notifications()
        voice.speak.assert_called_once()
        self.assertIn("Магнетар", voice.speak.call_args.args[0])
        self.assertTrue(voice.speak.call_args.kwargs["local_only"])
        bot.poll_notifications()
        self.assertEqual(voice.speak.call_count, 1)
        api.assert_not_called()

    @patch("copilot_bridge.VoiceSession")
    @patch("copilot_bridge.serve_pipe")
    def test_idle_pipe_server_still_checks_fresh_cargo(self, pipe_server, voice_cls):
        bot = Copilot(self.path)
        bot.answer("/наблюдение 100")
        played = threading.Event()
        voice = voice_cls.return_value
        voice.busy = False
        voice.speak.side_effect = lambda *args, **kwargs: played.set()

        def idle_server(*args, **kwargs):
            self.path.write_bytes(batch(15, 1000))
            self.assertTrue(played.wait(3), "No alert while the chat server was idle")

        pipe_server.side_effect = idle_server
        serve(bot)
        voice.speak.assert_called_once()


if __name__ == "__main__":
    unittest.main()
