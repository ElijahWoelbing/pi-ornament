#!/usr/bin/env python3
"""Show the images in a folder on a GC9A01 round display (240x240, SPI),
with a falling-snow overlay that can be triggered on demand.

Drop images into IMAGE_DIR and they join the rotation automatically.
Remove them and they drop out. With one image it just stays on screen.

Trigger the snow:
    python3 slideshow.py --snow              start with a burst of snow
    sudo systemctl kill -s USR1 slideshow    while running as a service
    pkill -USR1 -f slideshow.py              while running by hand
With an ADXL345 accelerometer on I2C, moving or shaking the ornament
triggers the snow too. To see live readings and tune the sensitivity:
    python3 slideshow.py --accel-test

Needs: python3-pil python3-numpy python3-spidev python3-gpiozero python3-smbus2
"""

import math
import random
import signal
import sys
import time
from pathlib import Path

import numpy as np
import spidev
from smbus2 import SMBus
from gpiozero import DigitalOutputDevice
from PIL import Image, ImageOps

# ---- Settings -------------------------------------------------------------
IMAGE_DIR = Path.home() / "screen-images"
SECONDS_PER_IMAGE = 10
ROTATE_DEGREES = 0          # 0, 90, 180 or 270, to match how the screen is mounted

SNOW_SECONDS = 8            # how long new flakes keep appearing after a trigger
SNOW_MAX_FLAKES = 60        # more = heavier snowfall
SNOW_FPS = 20               # upper limit; a Pi Zero may manage less

SHAKE_THRESHOLD_G = 0.30    # movement needed to start the snow; lower = more sensitive
ACCEL_I2C_BUS = 1
ACCEL_ADDRESS = 0x53        # ADXL345 (0x1D if its SDO pin is tied high)

PIN_DC = 25                 # GPIO numbers (BCM), not physical pin numbers
PIN_RST = 27
PIN_BACKLIGHT = 18          # set to None if BL is wired straight to 3.3V

SPI_BUS, SPI_DEVICE = 0, 0  # CE0
SPI_HZ = 24_000_000         # lower this (e.g. 8_000_000) if the picture glitches

# Memory access control. If the picture is mirrored, try 0x08.
# If red and blue are swapped, flip the 0x08 bit (0x48 -> 0x40).
MADCTL = 0x48
# ---------------------------------------------------------------------------

SIZE = 240
EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp"}
PIXEL = np.dtype(">u2")     # one RGB565 pixel, in the byte order the panel wants

# Standard GC9A01 power-up sequence: (command, data bytes)
INIT_SEQUENCE = [
    (0xEF, []), (0xEB, [0x14]), (0xFE, []), (0xEF, []), (0xEB, [0x14]),
    (0x84, [0x40]), (0x85, [0xFF]), (0x86, [0xFF]), (0x87, [0xFF]),
    (0x88, [0x0A]), (0x89, [0x21]), (0x8A, [0x00]), (0x8B, [0x80]),
    (0x8C, [0x01]), (0x8D, [0x01]), (0x8E, [0xFF]), (0x8F, [0xFF]),
    (0xB6, [0x00, 0x00]),
    (0x36, [MADCTL]),
    (0x3A, [0x05]),                       # 16 bits per pixel (RGB565)
    (0x90, [0x08, 0x08, 0x08, 0x08]),
    (0xBD, [0x06]), (0xBC, [0x00]),
    (0xFF, [0x60, 0x01, 0x04]),
    (0xC3, [0x13]), (0xC4, [0x13]), (0xC9, [0x22]), (0xBE, [0x11]),
    (0xE1, [0x10, 0x0E]),
    (0xDF, [0x21, 0x0C, 0x02]),
    (0xF0, [0x45, 0x09, 0x08, 0x08, 0x26, 0x2A]),
    (0xF1, [0x43, 0x70, 0x72, 0x36, 0x37, 0x6F]),
    (0xF2, [0x45, 0x09, 0x08, 0x08, 0x26, 0x2A]),
    (0xF3, [0x43, 0x70, 0x72, 0x36, 0x37, 0x6F]),
    (0xED, [0x1B, 0x0B]), (0xAE, [0x77]), (0xCD, [0x63]),
    (0x70, [0x07, 0x07, 0x04, 0x0E, 0x0F, 0x09, 0x07, 0x08, 0x03]),
    (0xE8, [0x34]),
    (0x62, [0x18, 0x0D, 0x71, 0xED, 0x70, 0x70, 0x18, 0x0F, 0x71, 0xEF, 0x70, 0x70]),
    (0x63, [0x18, 0x11, 0x71, 0xF1, 0x70, 0x70, 0x18, 0x13, 0x71, 0xF3, 0x70, 0x70]),
    (0x64, [0x28, 0x29, 0xF1, 0x01, 0xF1, 0x00, 0x07]),
    (0x66, [0x3C, 0x00, 0xCD, 0x67, 0x45, 0x45, 0x10, 0x00, 0x00, 0x00]),
    (0x67, [0x00, 0x3C, 0x00, 0x00, 0x00, 0x01, 0x54, 0x10, 0x32, 0x98]),
    (0x74, [0x10, 0x85, 0x80, 0x00, 0x00, 0x4E, 0x00]),
    (0x98, [0x3E, 0x07]),
    (0x35, []),                           # tearing effect line on
    (0x21, []),                           # display inversion on (normal for this panel)
]


# ---- Display --------------------------------------------------------------

class GC9A01:
    def __init__(self):
        self.dc = DigitalOutputDevice(PIN_DC)
        self.rst = DigitalOutputDevice(PIN_RST, initial_value=True)
        self.backlight = (
            DigitalOutputDevice(PIN_BACKLIGHT) if PIN_BACKLIGHT is not None else None
        )
        self.spi = spidev.SpiDev()
        self.spi.open(SPI_BUS, SPI_DEVICE)
        self.spi.max_speed_hz = SPI_HZ
        self.spi.mode = 0
        self._init_panel()

    def _command(self, cmd, data=()):
        self.dc.off()
        self.spi.writebytes2(bytes([cmd]))
        if len(data):
            self.dc.on()
            self.spi.writebytes2(bytes(data))

    def _init_panel(self):
        self.rst.off()
        time.sleep(0.05)
        self.rst.on()
        time.sleep(0.15)
        for cmd, data in INIT_SEQUENCE:
            self._command(cmd, data)
        self._command(0x11)               # sleep out
        time.sleep(0.12)
        self._command(0x29)               # display on
        time.sleep(0.02)
        self.show(blank_frame())
        if self.backlight:
            self.backlight.on()

    def show(self, frame):
        """Push a frame (240x240 array of RGB565 pixels, upright) to the screen."""
        if ROTATE_DEGREES:
            frame = np.rot90(frame, ROTATE_DEGREES // 90)
        end = SIZE - 1
        self._command(0x2A, [0, 0, 0, end])   # column range
        self._command(0x2B, [0, 0, 0, end])   # row range
        self._command(0x2C, frame.tobytes())  # pixel data

    def close(self):
        try:
            self.show(blank_frame())
            if self.backlight:
                self.backlight.off()
        finally:
            self.spi.close()


# ---- Images ---------------------------------------------------------------

def blank_frame():
    return np.zeros((SIZE, SIZE), dtype=PIXEL)


def to_frame(image):
    """Convert a PIL image to a 240x240 array of RGB565 pixels."""
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return (((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)).astype(PIXEL)


def load_frame(path):
    """Open an image and crop/scale it to fill the 240x240 screen."""
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)   # honour phone-camera orientation
        img = img.convert("RGB")
        img = ImageOps.fit(img, (SIZE, SIZE), Image.LANCZOS)
    return to_frame(img)


def list_images():
    return sorted(
        (p for p in IMAGE_DIR.iterdir()
         if p.is_file() and p.suffix.lower() in EXTENSIONS
         and not p.name.startswith(".")),
        key=lambda p: p.name.lower(),
    )


def next_image(images, last_name):
    """The image after last_name alphabetically, wrapping to the start."""
    for p in images:
        if last_name is None or p.name.lower() > last_name.lower():
            return p
    return images[0]


# ---- Snow -----------------------------------------------------------------

def _disc(radius):
    """Boolean mask of a filled circle."""
    r = radius
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return x * x + y * y <= r * r + r * 0.6


# Three flake sizes. Small ones are dimmer and slower, so they read as
# further away: (radius, RGB565 colour, min speed, max speed) in pixels/second.
FLAKE_KINDS = [
    (1, 0xC69A, 22, 38),    # small, pale blue-grey
    (2, 0xE75D, 38, 58),    # medium, near white
    (3, 0xFFFF, 58, 85),    # large, white
]
FLAKE_WEIGHTS = [5, 3, 1]   # mostly small flakes, a few big ones
FLAKE_MASKS = {r: _disc(r) for r, *_ in FLAKE_KINDS}


class Snow:
    """Falling snowflakes drawn over whatever frame is on screen."""

    def __init__(self):
        self.flakes = []
        self.until = 0.0        # keep spawning new flakes until this time
        self.clock = 0.0

    def trigger(self, seconds=SNOW_SECONDS):
        """Start snowing (or keep snowing) for the given time.

        This is the hook for the accelerometer: call it whenever a shake
        is detected. Calling it again while snowing just extends the fall.
        """
        self.until = time.monotonic() + seconds

    @property
    def active(self):
        return bool(self.flakes) or time.monotonic() < self.until

    def _spawn(self):
        radius, colour, slow, fast = random.choices(FLAKE_KINDS, FLAKE_WEIGHTS)[0]
        self.flakes.append({
            "x": random.uniform(0, SIZE),
            "y": -radius - random.uniform(0, 20),
            "r": radius,
            "colour": colour,
            "speed": random.uniform(slow, fast),
            "sway": random.uniform(4, 14),          # side-to-side pixels/second
            "sway_rate": random.uniform(0.8, 2.2),
            "phase": random.uniform(0, math.tau),
        })

    def step(self, dt):
        """Move every flake on by dt seconds."""
        self.clock += dt
        # Ease new flakes in a few at a time so they don't arrive as a line
        if time.monotonic() < self.until:
            for _ in range(2):
                if len(self.flakes) < SNOW_MAX_FLAKES and random.random() < 0.5:
                    self._spawn()
        for f in self.flakes:
            f["y"] += f["speed"] * dt
            f["x"] += math.sin(f["phase"] + self.clock * f["sway_rate"]) * f["sway"] * dt
        # Flakes that fall off the bottom are dropped; once the trigger time
        # has passed nothing replaces them, so the snow thins out and stops.
        self.flakes = [f for f in self.flakes if f["y"] - f["r"] < SIZE]

    def draw(self, base):
        """Return a copy of the base frame with the flakes painted on."""
        frame = base.copy()
        for f in self.flakes:
            r = f["r"]
            x0, y0 = int(f["x"]) - r, int(f["y"]) - r
            xa, xb = max(x0, 0), min(x0 + 2 * r + 1, SIZE)
            ya, yb = max(y0, 0), min(y0 + 2 * r + 1, SIZE)
            if xa >= xb or ya >= yb:
                continue                              # off screen
            mask = FLAKE_MASKS[r][ya - y0:yb - y0, xa - x0:xb - x0]
            frame[ya:yb, xa:xb][mask] = f["colour"]
        return frame


# ---- Accelerometer --------------------------------------------------------

class ADXL345:
    """Reads acceleration over I2C and reports how much it just changed."""

    G_PER_COUNT = 0.0039    # full-resolution mode: 3.9 mg per count

    def __init__(self):
        self.bus = SMBus(ACCEL_I2C_BUS)
        device_id = self.bus.read_byte_data(ACCEL_ADDRESS, 0x00)
        if device_id != 0xE5:
            raise OSError(f"unexpected device id 0x{device_id:02X} (wanted 0xE5)")
        self.bus.write_byte_data(ACCEL_ADDRESS, 0x2C, 0x0A)   # 100 samples/second
        self.bus.write_byte_data(ACCEL_ADDRESS, 0x31, 0x0A)   # full resolution, +/-8 g
        self.bus.write_byte_data(ACCEL_ADDRESS, 0x2D, 0x08)   # start measuring
        self.previous = None

    def read(self):
        """Current acceleration as (x, y, z) in g. At rest, about 1 g points down."""
        raw = bytes(self.bus.read_i2c_block_data(ACCEL_ADDRESS, 0x32, 6))
        return tuple(
            int.from_bytes(raw[i:i + 2], "little", signed=True) * self.G_PER_COUNT
            for i in (0, 2, 4)
        )

    def movement(self):
        """How far the reading moved since the last call, in g.

        Gravity cancels out because it is the same in both readings, so a
        still ornament gives roughly 0 whichever way it is hanging.
        """
        now = self.read()
        before, self.previous = self.previous, now
        if before is None:
            return 0.0
        return math.dist(now, before)

    def close(self):
        self.bus.close()


def open_accelerometer():
    """The accelerometer, or None if it isn't connected."""
    try:
        return ADXL345()
    except Exception as exc:
        print(f"No accelerometer, carrying on without it: {exc}",
              file=sys.stderr, flush=True)
        return None


def accel_test():
    """Print live readings so the shake threshold can be tuned."""
    accel = ADXL345()
    print(f"Snow starts when movement goes over {SHAKE_THRESHOLD_G:.2f} g. Ctrl+C to quit.")
    try:
        while True:
            moved = accel.movement()
            x, y, z = accel.previous
            flag = "  <-- SNOW" if moved > SHAKE_THRESHOLD_G else ""
            print(f"x {x:+.2f}  y {y:+.2f}  z {z:+.2f}   movement {moved:.2f} g{flag}")
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        accel.close()


# ---- Main loop ------------------------------------------------------------

def main():
    if "--accel-test" in sys.argv:
        return accel_test()

    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    display = GC9A01()
    snow = Snow()
    accel = open_accelerometer()

    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGUSR1, lambda *_: snow.trigger())
    if "--snow" in sys.argv:
        snow.trigger()

    print(f"Watching {IMAGE_DIR}", flush=True)
    base = blank_frame()   # the current picture, without snow
    shown = "blank"        # (name, mtime) of the current picture, or "blank"
    last_name = None       # name of the image most recently shown
    needs_draw = False     # the picture changed and hasn't been pushed yet
    was_snowing = False
    next_check = 0.0       # when to look at the folder again
    last_tick = time.monotonic()

    try:
        while True:
            now = time.monotonic()

            # --- Time to pick the next picture? ---
            if now >= next_check:
                images = list_images()
                if not images:
                    if shown != "blank":
                        base, shown, needs_draw = blank_frame(), "blank", True
                    last_name = None
                    next_check = now + 2
                else:
                    path = next_image(images, last_name)
                    last_name = path.name
                    try:
                        key = (path.name, path.stat().st_mtime)
                        if key != shown:       # skip reload if nothing changed
                            base, shown, needs_draw = load_frame(path), key, True
                            print(f"Showing {path.name}", flush=True)
                        # With a single image, re-check often so a newly
                        # added second image shows up promptly.
                        next_check = now + (SECONDS_PER_IMAGE if len(images) > 1 else 2)
                    except Exception as exc:   # half-copied or broken file: skip it
                        print(f"Skipping {path.name}: {exc}", file=sys.stderr, flush=True)
                        next_check = now + 1

            # --- Shaken? ---
            if accel:
                try:
                    if accel.movement() > SHAKE_THRESHOLD_G:
                        snow.trigger()
                except OSError:
                    pass                       # one bad read; try again next pass

            # --- Draw ---
            if snow.active:
                snow.step(min(now - last_tick, 0.25))
                display.show(snow.draw(base))
                was_snowing, needs_draw = True, False
                pause = 1 / SNOW_FPS - (time.monotonic() - now)
            else:
                if needs_draw or was_snowing:  # new picture, or wipe the last flakes
                    display.show(base)
                was_snowing, needs_draw = False, False
                pause = 0.05                   # idle: keep watching for a shake

            last_tick = now
            if pause > 0:
                time.sleep(pause)
    finally:
        display.close()
        if accel:
            accel.close()


if __name__ == "__main__":
    main()
