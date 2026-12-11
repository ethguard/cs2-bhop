import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'engine'))
from speed_style import SpeedTint

class SpeedTests(unittest.TestCase):
    def test_acceleration_deceleration_and_rest(self):
        tint=SpeedTint();tint.observe(250,0);self.assertEqual(tint.step(0),0xffffff)
        tint.observe(260,.05)
        for i in range(1,12):color=tint.step(.05+i*.01)
        self.assertGreater((color>>8)&255,(color>>16)&255)
        tint.observe(240,.2)
        for i in range(1,16):color=tint.step(.2+i*.01)
        self.assertGreater((color>>16)&255,(color>>8)&255)
        for i in range(100):color=tint.step(.5+i*.02)
        self.assertEqual(color,0xffffff)

    def test_jitter_and_duplicate_samples_do_not_flash(self):
        tint=SpeedTint();tint.observe(250,0);tint.observe(250.4,.05)
        self.assertEqual(tint.step(.05),0xffffff)
        tint.observe(1000,.05)
        self.assertEqual(tint.step(.06),0xffffff)
        tint.observe(float('nan'),.1)
        self.assertEqual(tint.step(.1),0xffffff)

if __name__=='__main__':unittest.main()
