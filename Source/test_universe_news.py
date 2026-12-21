import unittest

from universe_news import build_snapshot, changes_between, summarize_news, time_window
from watch import TelemetryReader


def hx(value):
    return str(value).encode("utf-8").hex()


def row(kind, tick, *fields):
    return "X4COPILOT|v2|" + kind + "|" + str(tick) + (
        "|" + "|".join(fields) if fields else "") + "\n"


def feed(reader, tick, relationship, owner, operation_status=None, outcome="", extra_faction=False):
    factions = [["argon", "Аргон", "ARG", "true", "15"], ["teladi", "Телади", "TEL", "true", "10"]]
    relations = [["argon", "teladi", relationship], ["teladi", "argon", relationship]]
    sectors = [["100ULL", "Сектор | Альфа", owner, owner, "false"]]
    operations = []
    if extra_faction:
        factions.append(["split", "Сплиты", "ZYA", "true", "-10"])
        relations.append(["split", "argon", "hostile"])
    if operation_status:
        operations.append(["42ULL", operation_status, "event_test", "Переговоры", "Кратко", "Описание",
                           "argon", "Аргон", "teladi", "Телади", "1010", "120",
                           "option_peace", "Мир", outcome, "Согласие" if outcome else "",
                           "Итог" if outcome else "", "Заключено соглашение" if outcome else ""])
    groups = [("NEWS_FACTION", factions), ("NEWS_RELATION", relations), ("NEWS_SECTOR", sectors),
              ("NEWS_OPERATION", operations)]
    count = str(sum(len(records) for _, records in groups))
    reader.ingest(row("NEWS_BEGIN", tick, count, count, str(1000 + tick), ""))
    for kind, records in groups:
        for record in records:
            reader.ingest(row(kind, tick, *map(hx, record)))
    return reader.ingest(row("NEWS_END", tick))


class UniverseNewsTests(unittest.TestCase):
    def test_baseline_and_changes(self):
        reader = TelemetryReader()
        self.assertTrue(feed(reader, 15, "neutral", "argon", "active"))
        start = reader.context["news"]
        self.assertEqual(start["history"], [])
        self.assertEqual(start["first_observed_game_time_seconds"], 15)
        operation = start["operations"][0]
        self.assertEqual(operation["start_game_time_seconds"], 10)
        self.assertEqual(operation["estimated_end_game_time_seconds"], 130)
        self.assertTrue(feed(reader, 135, "hostile", "teladi", "archived", "option_peace", True))
        current = reader.context["news"]
        self.assertEqual(len(current["history"]), 3)
        conflict = next(event for event in current["history"] if event["type"] == "hostility_began")
        self.assertTrue(conflict["mutual"])
        self.assertEqual(conflict["old_relation"], "neutral")
        self.assertEqual(conflict["observed_game_time_seconds"], 135)
        conquest = next(event for event in current["history"] if event["type"] == "sector_owner_changed")
        self.assertEqual(conquest["sector"], "Сектор | Альфа")
        self.assertEqual(conquest["new_owner_id"], "teladi")
        diplomatic = next(event for event in current["history"] if event["type"] == "diplomacy_event_result")
        self.assertEqual(diplomatic["outcome_conclusion"], "Заключено соглашение")
        # A newly discovered hostile relationship is not an observed new war.
        self.assertFalse(any(event.get("faction_id") == "split" for event in current["history"]))
        summary = summarize_news(current, {"game_time_seconds": 140}, "Новости за последний час")
        self.assertEqual(summary["changes_in_window"], 3)
        self.assertEqual(summary["observation_coverage_game_seconds"], 125)
        self.assertEqual(summary["requested_window_game_seconds"], 3600)
        self.assertEqual(len(summary["recent_archived_diplomacy_events"]), 1)
        self.assertEqual(len(summary["current_hostilities"]), 2)

    def test_incomplete_and_error_do_not_create_changes(self):
        reader = TelemetryReader()
        feed(reader, 15, "neutral", "argon")
        reader.ingest(row("NEWS_BEGIN", 30, "2", "2", "1030", ""))
        self.assertFalse(reader.ingest(row("NEWS_END", 30)))
        self.assertEqual(reader.context["news"]["game_time_seconds"], 15)
        reader.ingest(row("NEWS_ERROR", 30, hx("failure")))
        self.assertEqual(reader.context["news_error"]["error"], "failure")
        feed(reader, 45, "neutral", "argon")
        self.assertIsNone(reader.context["news_error"])
        self.assertEqual(reader.context["news"]["history"], [])

    def test_quiet_news_still_contains_named_political_overview(self):
        reader = TelemetryReader()
        feed(reader, 15, "enemy", "argon")
        feed(reader, 75, "enemy", "argon")
        summary = summarize_news(reader.context["news"], {"game_time_seconds": 80, "sector": "Сектор | Альфа"},
                                 "Какие последние новости за час?")
        self.assertEqual(summary["changes_in_window"], 0)
        self.assertEqual(summary["observation_coverage_game_seconds"], 65)
        self.assertFalse(summary["requested_period_fully_observed"])
        overview = summary["political_overview"]
        self.assertEqual(overview["hostile_or_enemy_pair_count"], 1)
        self.assertEqual(overview["regional_faction_situations"][0]["faction"], "Аргон")
        self.assertEqual(overview["regional_faction_situations"][0]["political_opponents"][0]["faction"],
                         "Телади")

    def test_reloaded_earlier_save_resets_observations(self):
        reader = TelemetryReader()
        feed(reader, 100, "neutral", "argon")
        feed(reader, 150, "enemy", "teladi")
        self.assertEqual(len(reader.context["news"]["history"]), 2)
        feed(reader, 90, "neutral", "argon")
        self.assertEqual(reader.context["news"]["history"], [])
        self.assertEqual(reader.context["news"]["first_observed_game_time_seconds"], 90)

    def test_directional_relation_and_time_window(self):
        before = build_snapshot(15, 15, "", [
            {"type": "relation", "from": "a", "to": "b", "range": "neutral"},
            {"type": "relation", "from": "b", "to": "a", "range": "friend"},
        ])
        after = build_snapshot(30, 30, "", [
            {"type": "relation", "from": "a", "to": "b", "range": "enemy"},
            {"type": "relation", "from": "b", "to": "a", "range": "friend"},
        ])
        events = changes_between(before, after)
        self.assertEqual(len(events), 1)
        self.assertFalse(events[0]["mutual"])
        self.assertEqual(events[0]["type"], "hostility_began")
        self.assertEqual(time_window("Что было за последние 20 минут?"), 1200)
        self.assertEqual(time_window("Новости за 2 часа"), 7200)
        self.assertEqual(time_window("Новости за день"), 86400)
        self.assertIsNone(time_window("События с начала сессии"))


if __name__ == "__main__":
    unittest.main()
