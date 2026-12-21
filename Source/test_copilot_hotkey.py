import unittest

from copilot_hotkey import HideShortcut, VoiceShortcut, LLKHF_EXTENDED, VK_RETURN, VK_ADD, KEY_DOWN, KEY_UP


class HideShortcutTests(unittest.TestCase):
    def setUp(self):
        self.shortcut = HideShortcut()
        self.triggers = 0

    def trigger(self):
        self.triggers += 1

    def press(self, *, vk=VK_RETURN, flags=LLKHF_EXTENDED, message=KEY_DOWN[0],
              ctrl=True, x4=True, connected=True):
        return self.shortcut.handle(vk, flags, message, modifiers=lambda: ctrl,
                                    foreground=lambda: x4, connected=lambda: connected, trigger=self.trigger)

    def test_only_ctrl_numpad_enter_in_x4(self):
        self.assertFalse(self.press(flags=0))  # Regular Enter is distinct.
        self.assertFalse(self.press(vk=65))
        self.assertFalse(self.press(ctrl=False))
        self.assertFalse(self.press(x4=False))
        self.assertFalse(self.press(connected=False))
        self.assertEqual(self.triggers, 0)
        self.assertTrue(self.press())
        self.assertEqual(self.triggers, 1)

    def test_repeat_and_release_are_consumed_once(self):
        self.assertTrue(self.press())
        self.assertTrue(self.press())
        self.assertEqual(self.triggers, 1)
        self.assertFalse(self.press(flags=0, message=KEY_UP[0]))
        self.assertTrue(self.press(message=KEY_UP[0], ctrl=False))
        self.assertFalse(self.press(message=KEY_UP[0]))
        self.assertTrue(self.press())
        self.assertEqual(self.triggers, 2)


class VoiceShortcutTests(unittest.TestCase):
    def setUp(self):
        self.shortcut = VoiceShortcut()
        self.commands = []

    def press(self, *, vk=VK_ADD, message=KEY_DOWN[0], unmodified=True, x4=True, connected=True):
        return self.shortcut.handle(vk, message, modifiers=lambda: unmodified,
                                    foreground=lambda: x4, connected=lambda: connected,
                                    trigger=self.commands.append)

    def test_only_plain_numpad_plus_in_connected_x4(self):
        self.assertFalse(self.press(vk=0xBB))  # Regular plus/equal key.
        self.assertFalse(self.press(unmodified=False))
        self.assertFalse(self.press(x4=False))
        self.assertFalse(self.press(connected=False))
        self.assertEqual(self.commands, [])
        self.assertTrue(self.press())
        self.assertTrue(self.press())
        self.assertTrue(self.press(message=KEY_UP[0], x4=False))
        self.assertFalse(self.press(message=KEY_UP[0]))
        self.assertEqual(self.commands, [b"VOICE_DOWN", b"VOICE_UP"])

    def test_release_during_disconnect_resets_held_key(self):
        self.assertTrue(self.press())
        self.assertTrue(self.press(message=KEY_UP[0], connected=False))
        self.assertTrue(self.press())
        self.assertTrue(self.press(message=KEY_UP[0]))
        self.assertEqual(self.commands, [b"VOICE_DOWN", b"VOICE_DOWN", b"VOICE_UP"])


if __name__ == "__main__":
    unittest.main()
