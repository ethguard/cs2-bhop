import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'engine'))
from toggle_toasts import ToastState, LABELS

class ToastTests(unittest.TestCase):
    def test_only_changes_notify(self):
        values = {key: False for key in LABELS}
        state = ToastState(values)
        state.observe(values, 0)
        self.assertIsNone(state.message)
        values['edgejump_enabled'] = True
        state.observe(values, 1)
        self.assertEqual(state.message, 'Edge jump enabled')
        state.observe(values, 2)
        self.assertEqual(state.started, 1)
        values['edgejump_enabled'] = False
        state.observe(values, 3)
        self.assertEqual(state.message, 'Edge jump disabled')

    def test_fades_and_expires(self):
        values = {key: False for key in LABELS}
        state = ToastState(values)
        values['enabled'] = True
        state.observe(values, 0)
        self.assertEqual(state.opacity(0), 0)
        self.assertGreater(state.opacity(.1), state.opacity(.01))
        self.assertEqual(state.opacity(.5), 1)
        self.assertLess(state.opacity(2.1), state.opacity(1.9))
        self.assertEqual(state.opacity(2.3), 0)
        state.observe(values, 3)
        self.assertEqual(state.opacity(3), 0)

    def test_rapid_toggle_replaces_old_popup(self):
        values = {key: True for key in LABELS}
        state = ToastState(values)
        values['speed_overlay'] = False
        state.observe(values, 1)
        values['speed_overlay'] = True
        state.observe(values, 1.1)
        self.assertEqual(state.message, 'Speed indicator enabled')
        self.assertEqual(state.started, 1.1)

if __name__ == '__main__':
    unittest.main()
