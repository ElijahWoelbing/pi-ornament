# Pi Ornament

A Christmas ornament with a round screen. It cycles through photos, and when
you move or shake it, snow falls over the picture. Photos are added from a
phone through a small web page the ornament serves itself.

Built on a Raspberry Pi Zero W with a GC9A01 round display and an ADXL345
accelerometer.

## What's here

| File | What it does |
|---|---|
| `slideshow.py` | Drives the display: photo rotation, snow animation, shake detection |
| `upload.py` | Web page for adding and removing photos from a phone |
| `install.sh` | Installs dependencies and sets both scripts to run on boot |
| `setup-hotspot.sh` | Makes the Pi broadcast its own Wi-Fi when away from home |

## Hardware

- Raspberry Pi Zero W
- GC9A01 round LCD, 240x240, SPI
- GY-291 breakout (ADXL345 accelerometer), I2C

### Display wiring (SPI)

| GC9A01 pin | Pi physical pin | GPIO |
|---|---|---|
| VCC | 1 | 3.3V |
| GND | 6 | GND |
| SCL / SCK | 23 | GPIO11 (SCLK) |
| SDA / MOSI | 19 | GPIO10 (MOSI) |
| CS | 24 | GPIO8 (CE0) |
| DC | 22 | GPIO25 |
| RST | 13 | GPIO27 |
| BL | 12 | GPIO18 |

The display's SDA/SCL labels are SPI data and clock, not I2C.

### Accelerometer wiring (I2C)

| GY-291 pin | Pi physical pin | GPIO |
|---|---|---|
| VCC | 17 | 3.3V |
| GND | 9 | GND |
| SDA | 3 | GPIO2 (SDA) |
| SCL | 5 | GPIO3 (SCL) |

INT1 and INT2 are not used. The accelerometer should show up at address `53`
in `i2cdetect -y 1`.

## Install

On the Pi (Raspberry Pi OS Bookworm or newer):

```bash
git clone <this repo's URL> ~/pi-ornament
cd ~/pi-ornament
./install.sh
sudo reboot
```

After the reboot the screen starts on its own. It stays black until there is
at least one photo.

## Adding photos

With your phone on the same Wi-Fi as the Pi, open `http://<pi-hostname>.local:8000`
(or the Pi's IP address with `:8000`). Tap **Add photos** and pick from your
camera roll. Each photo is cropped to a circle from its centre.

Photos are stored in `~/screen-images` on the Pi. You can also copy files
there directly:

```bash
scp photo.jpg <user>@<pi-hostname>.local:~/screen-images/
```

There is no password on the upload page: anyone on the same network can add
or remove photos.

## Snow

Shaking or moving the ornament starts the snow. New flakes appear for 8
seconds, then the remaining ones finish falling. Shaking again extends it.

To trigger it without the accelerometer:

```bash
sudo systemctl kill -s USR1 slideshow
```

## Taking it somewhere else

`setup-hotspot.sh` makes the ornament broadcast its own Wi-Fi network
whenever it can't find one it knows, so it works at someone else's house
without their Wi-Fi password.

```bash
./setup-hotspot.sh "Ornament" "your-password-here"
```

Away from home, the network appears about a minute after power-on. Join it
from a phone and open `http://10.42.0.1:8000`. Phones have no internet while
joined, and the Pi Zero handles only a few phones at a time.

At home it rejoins your usual Wi-Fi on boot. If the hotspot ever starts at
home, reboot the Pi.

## Settings

All settings are at the top of each script. After changing one:

```bash
sudo systemctl restart slideshow
```

| Setting | File | Default | What it changes |
|---|---|---|---|
| `SECONDS_PER_IMAGE` | `slideshow.py` | 10 | Time each photo stays up |
| `ROTATE_DEGREES` | `slideshow.py` | 0 | Screen orientation (0, 90, 180, 270) |
| `SNOW_SECONDS` | `slideshow.py` | 8 | How long new flakes keep appearing |
| `SNOW_MAX_FLAKES` | `slideshow.py` | 60 | How heavy the snowfall is |
| `SHAKE_THRESHOLD_G` | `slideshow.py` | 0.30 | Movement needed to start snow; lower is more sensitive |
| `SPI_HZ` | `slideshow.py` | 24,000,000 | Display speed; lower it if the picture glitches |
| `MADCTL` | `slideshow.py` | 0x48 | Use 0x08 if mirrored, 0x40 if red and blue are swapped |
| `PORT` | `upload.py` | 8000 | Port for the upload page |

To tune the shake sensitivity, watch live readings while you move the
ornament:

```bash
python3 slideshow.py --accel-test
```

## Troubleshooting

Check the logs first:

```bash
journalctl -u slideshow -u ornament-upload -n 30 --no-pager
```

- **Black screen, log shows only `Watching ...`:** there are no photos in
  `~/screen-images`.
- **Black screen, log shows `Showing ...`:** wiring. Check DC and RST are on
  physical pins 22 and 13 (GPIO25 and GPIO27), and that nothing is loose.
- **No backlight glow at all:** check VCC, GND, and the BL wire.
- **Noisy or torn picture:** lower `SPI_HZ` to `8_000_000`.
- **Snow never starts on a shake:** run `i2cdetect -y 1` and look for `53`,
  then try `--accel-test` and lower `SHAKE_THRESHOLD_G`.
- **Phone can't open the upload page:** make sure the phone is on the same
  network as the Pi, and try the IP address instead of the `.local` name.
