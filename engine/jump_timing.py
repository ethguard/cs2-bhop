"""Transition-based jump commands; avoid manufacturing a press every poll."""


class JumpTiming:
    HOLD_SECONDS = .016
    RETRY_SECONDS = .050

    def __init__(self):
        self.reset()

    def reset(self):
        self.pressed = False
        self.air_released = False
        self.previous_ground = None
        self.last_press = float('-inf')

    def step(self, on_ground, now):
        landed = on_ground and self.previous_ground is False
        self.previous_ground = on_ground
        if not on_ground:
            if self.pressed or not self.air_released:
                self.pressed = False
                self.air_released = True
                return 256, 65537
            return None
        self.air_released = False
        if self.pressed:
            if now - self.last_press >= self.HOLD_SECONDS:
                self.pressed = False
                return 256, 65537
            return None
        if landed or now - self.last_press >= self.RETRY_SECONDS:
            self.pressed = True
            self.last_press = now
            return 65537, 0
        return None
