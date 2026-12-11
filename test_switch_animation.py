import sys,unittest,tkinter as tk
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'engine'))
from animated_switch import AnimatedSwitch

class SwitchTests(unittest.TestCase):
    def test_motion_reverses_without_snapping(self):
        control=object.__new__(AnimatedSwitch)
        control.position=0.;control.velocity=0.;control.target=1.
        control.advance(.016)
        self.assertTrue(0<control.position<.2)
        for _ in range(5):control.advance(.016)
        halfway=control.position
        self.assertTrue(.2<halfway<.95)
        control.target=0.
        self.assertEqual(control.position,halfway)
        for _ in range(40):control.advance(.016)
        self.assertLess(abs(control.position),.001)

    def test_native_raster_and_single_release_activation(self):
        root=tk.Tk();root.withdraw();calls=[]
        try:
            control=AnimatedSwitch(root,False,lambda:calls.append(True))
            self.assertEqual(control.image.width(),44)
            self.assertEqual(control.image.get(0,0),(15,15,15))
            self.assertNotEqual(control.image.get(2,12),control.image.get(0,0))
            from types import SimpleNamespace
            event=SimpleNamespace(x=20,y=12)
            control.press(event);self.assertEqual(calls,[])
            control.release(event);self.assertEqual(calls,[True])
            control.release(event);self.assertEqual(calls,[True])
            control.press(event);control.release(SimpleNamespace(x=100,y=12))
            self.assertEqual(calls,[True])
        finally:root.destroy()

if __name__=='__main__':unittest.main()
