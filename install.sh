#!/usr/bin/env bash
# Sets up a Raspberry Pi to run the ornament: installs dependencies, enables
# SPI and I2C, and installs two services that start on boot.
#
# Run from inside the project folder, as your normal user (not with sudo):
#     ./install.sh
#
# The services run the scripts from this folder, so after a `git pull` you
# only need:  sudo systemctl restart slideshow ornament-upload

set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, without sudo. It asks for sudo when needed." >&2
    exit 1
fi

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_AS="$(id -un)"

echo "==> Installing packages"
sudo apt update
sudo apt install -y python3-pil python3-numpy python3-spidev python3-gpiozero \
    python3-smbus2 i2c-tools dnsmasq-base

echo "==> Enabling SPI (display) and I2C (accelerometer)"
sudo raspi-config nonint do_spi 0
sudo raspi-config nonint do_i2c 0

echo "==> Creating the photo folder"
mkdir -p "$HOME/screen-images"

echo "==> Installing services"
sudo tee /etc/systemd/system/slideshow.service > /dev/null <<EOF
[Unit]
Description=Ornament display (slideshow and snow)

[Service]
User=$RUN_AS
ExecStart=/usr/bin/python3 $DIR/slideshow.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/ornament-upload.service > /dev/null <<EOF
[Unit]
Description=Ornament photo upload page
After=network-online.target

[Service]
User=$RUN_AS
ExecStart=/usr/bin/python3 $DIR/upload.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable slideshow ornament-upload
sudo systemctl restart slideshow ornament-upload

echo
echo "Done. Add photos at http://$(hostname).local:8000"
echo "If the screen stays black, reboot once so SPI and I2C come up, then see the README."
