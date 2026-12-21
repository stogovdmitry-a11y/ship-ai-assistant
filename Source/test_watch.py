import unittest
from watch import TelemetryReader


def log(body):
    return '[Scripts] 65.00 X4COPILOT|' + body + '\n'


def hx(s):
    return s.encode('utf-8').hex()


class BridgeTests(unittest.TestCase):
    def test_v1(self):
        r = TelemetryReader()
        self.assertTrue(r.ingest(log('v1|6497.372|20986300|Черное солнце IV|Элита Агрессор')))
        self.assertEqual(r.context['player']['balance_credits'], 209863)
        self.assertIsNone(r.context['player']['hull_percent'])

    def test_state_and_guidance(self):
        r = TelemetryReader()
        self.assertTrue(r.ingest(log('v2|STATE|10.5|250050|Argon Prime|Ship|AAA-123|85.5|90')))
        self.assertEqual(r.context['player']['hull_percent'], 85.5)
        self.assertEqual(r.context['player']['balance_credits'], 2500.5)
        r.ingest(log('v2|GUIDANCE|10.5|true|missiontype.test|Gate'))
        self.assertTrue(r.context['guidance']['has_active_mission'])

    def test_unavailable_fields(self):
        r = TelemetryReader()
        r.ingest(log('v2|STATE|10|0|unavailable|unavailable|unavailable|unavailable|unavailable'))
        self.assertIsNone(r.context['player']['ship_name'])
        self.assertIsNone(r.context['player']['shield_percent'])

    def test_fleet_atomic_update(self):
        r = TelemetryReader()
        r.ingest(log('v2|FLEET_BEGIN|30|2|2'))
        r.ingest(log('v2|SHIP|30|AAA-123|Ship 1|Argon Prime|Miner|100|100'))
        self.assertFalse(r.ingest(log('v2|FLEET_END|30')))
        self.assertIsNone(r.context['fleet'])
        r.ingest(log('v2|FLEET_BEGIN|60|1|1'))
        r.ingest(log('v2|SHIP|60|BBB-123|Ship 2|Argon Prime|Miner|100|50'))
        self.assertTrue(r.ingest(log('v2|FLEET_END|60')))
        self.assertEqual(r.context['fleet']['items'][0]['ship_id'], 'BBB-123')

    def test_mission_unicode_and_delimiters(self):
        r = TelemetryReader()
        mission = ['100', 'Задание | 1', 'Строка 1\nСтрока 2', 'Лети туда', 'easy', 'argon', '5000', '5 000 Cr', '', '', '', '']
        r.ingest(log('v2|MISSION_BEGIN|30|1|1'))
        r.ingest(log('v2|MISSION|30|1|' + '|'.join(map(hx, mission))))
        self.assertTrue(r.ingest(log('v2|MISSION_END|30')))
        item = r.context['missions']['items'][0]
        self.assertEqual(item['description'], mission[2])
        self.assertTrue(item['active'])
        self.assertEqual(item['name'], mission[1])

    def test_empty_batch_and_error(self):
        r = TelemetryReader()
        r.ingest(log('v2|MISSION_BEGIN|30|0|0'))
        self.assertTrue(r.ingest(log('v2|MISSION_END|30')))
        self.assertEqual(r.context['missions']['items'], [])
        r.ingest(log('v2|MISSION_ERROR|45|' + hx('test error')))
        self.assertEqual(r.context['mission_error']['error'], 'test error')

    def test_mission_offers_are_separate_and_replaced(self):
        r = TelemetryReader()
        offer = ['9007199254740993ULL', 'Груз | доставка', 'Описание\nмиссии', '2', 'Лёгкая',
                 'argon', 'Аргон', '1234500', '', '12 345 кр.', 'other', 'delivery',
                 'Доставка', '180', '', 'Станция', 'Аргон Прайм']
        r.ingest(log('v2|MISSION_BEGIN|30|0|0'))
        r.ingest(log('v2|MISSION_END|30'))
        r.ingest(log('v2|MISSION_OFFER_BEGIN|30|1|1'))
        r.ingest(log('v2|MISSION_OFFER|30|' + '|'.join(map(hx, offer))))
        self.assertIsNone(r.context['mission_offers'])
        self.assertTrue(r.ingest(log('v2|MISSION_OFFER_END|30')))
        item = r.context['mission_offers']['items'][0]
        self.assertEqual(item['id'], offer[0])
        self.assertEqual(item['name'], offer[1])
        self.assertEqual(item['description'], offer[2])
        self.assertEqual(item['reward_display'], offer[9])
        self.assertEqual(item['offer_duration_seconds'], 180)
        self.assertEqual(item['source_sector'], offer[-1])
        self.assertEqual(r.context['missions']['items'], [])
        r.ingest(log('v2|MISSION_OFFER_BEGIN|45|0|0'))
        self.assertTrue(r.ingest(log('v2|MISSION_OFFER_END|45')))
        self.assertEqual(r.context['mission_offers']['items'], [])
        self.assertTrue(r.ingest(log('v2|MISSION_OFFER_ERROR|60|' + hx('read failed'))))
        self.assertIsNone(r.context['mission_offers'])
        self.assertEqual(r.context['mission_offer_error']['error'], 'read failed')
        self.assertIsNone(r.context['mission_error'])
        r.ingest(log('v2|MISSION_OFFER_BEGIN|75|0|0'))
        r.ingest(log('v2|MISSION_OFFER_END|75'))
        self.assertIsNone(r.context['mission_offer_error'])

    def test_mission_offers_support_more_than_100_entries(self):
        r = TelemetryReader()
        r.ingest(log('v2|MISSION_OFFER_BEGIN|30|101|101'))
        for i in range(101):
            fields = [str(i)] + [''] * 16
            r.ingest(log('v2|MISSION_OFFER|30|' + '|'.join(map(hx, fields))))
        self.assertTrue(r.ingest(log('v2|MISSION_OFFER_END|30')))
        self.assertEqual(r.context['mission_offers']['returned_count'], 101)
        self.assertFalse(r.context['mission_offers']['truncated'])


if __name__ == '__main__':
    unittest.main()
