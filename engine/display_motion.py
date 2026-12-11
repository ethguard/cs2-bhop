"""Frame-rate independent presentation and GIF timing; no game access."""
import math
from pathlib import Path


def overlay_position(origin, viewport, overlay, percent):
    """Place the entire overlay inside the game client, including edge anchors."""
    return tuple(int(start + max(0, available-size) * max(0, min(100, fraction)) / 100)
                 for start, available, size, fraction in zip(origin, viewport, overlay, percent))


class SpeedMotion:
    def __init__(self, response=.075):
        self.response = response
        self.value = None
        self.last_time = None

    def step(self, target, now):
        if target is None or not math.isfinite(target) or target < 0:
            self.value = self.last_time = None
            return None
        if self.value is None or self.last_time is None:
            self.value = float(target)
        else:
            dt = max(0, now - self.last_time)
            # Exponential approach has the same response at 30, 60 or 144 Hz.
            self.value += (target - self.value) * -math.expm1(-dt / self.response)
            if abs(target - self.value) < .05:
                self.value = float(target)
        self.last_time = now
        return self.value


def gif_delays(path):
    """Read frame durations from GIF blocks, skipping compressed image data."""
    data = Path(path).read_bytes()
    if data[:6] not in (b'GIF87a', b'GIF89a') or len(data) < 13:
        raise ValueError('Invalid GIF header')
    pos = 13 + (3 * 2 ** ((data[10] & 7) + 1) if data[10] & 128 else 0)
    delays = []
    delay = 100

    def skip_blocks(index):
        while index < len(data):
            size = data[index]
            index += 1
            if not size:
                return index
            index += size
            if index > len(data):
                raise ValueError('Truncated GIF block')
        raise ValueError('Unterminated GIF block')

    while pos < len(data):
        marker = data[pos]
        pos += 1
        if marker == 0x3b:
            return delays
        if marker == 0x21:
            if pos >= len(data):
                break
            label = data[pos]
            pos += 1
            if label == 0xf9:
                if pos + 6 > len(data) or data[pos] != 4:
                    raise ValueError('Invalid GIF control block')
                delay = max(20, int.from_bytes(data[pos + 2:pos + 4], 'little') * 10)
            pos = skip_blocks(pos)
        elif marker == 0x2c:
            if pos + 9 > len(data):
                break
            packed = data[pos + 8]
            pos += 9
            if packed & 128:
                pos += 3 * 2 ** ((packed & 7) + 1)
            pos += 1  # LZW minimum code size
            pos = skip_blocks(pos)
            delays.append(delay)
            delay = 100
        else:
            raise ValueError('Unknown GIF block')
    raise ValueError('Truncated GIF')


class GifTimeline:
    def __init__(self, delays):
        if not delays or any(d <= 0 for d in delays):
            raise ValueError('Frame delays must be positive')
        self.delays = tuple(delays)
        self.duration = sum(delays)

    def frame_at(self, seconds):
        elapsed = max(0, seconds) * 1000 % self.duration
        for i, duration in enumerate(self.delays):
            if elapsed < duration:
                return i
            elapsed -= duration
        return 0
