#!/usr/bin/env bash
# Makes the Pi broadcast its own Wi-Fi network whenever no known network
# (such as your home Wi-Fi) is in range, so phones can reach the upload page
# anywhere at http://10.42.0.1:8000
#
#     ./setup-hotspot.sh "network name" "password"
#
# The password needs at least 8 characters. Running it again replaces the
# earlier settings. Needs Raspberry Pi OS Bookworm or newer (NetworkManager).

set -euo pipefail

if [ "$#" -ne 2 ]; then
    echo "Usage: $0 \"network name\" \"password\"" >&2
    exit 1
fi
SSID="$1"
PASSWORD="$2"
if [ "${#PASSWORD}" -lt 8 ]; then
    echo "The password needs at least 8 characters." >&2
    exit 1
fi

NAME=ornament-hotspot
if nmcli -t -f NAME connection show | grep -qx "$NAME"; then
    sudo nmcli connection delete "$NAME" > /dev/null
fi

# Notes on the settings:
#   autoconnect-priority -10  known Wi-Fi networks win; the hotspot is the fallback
#   pmf disable               phones fail to join the Pi's hotspot without this
#   ipv4.method shared        the Pi hands out addresses and becomes 10.42.0.1
sudo nmcli connection add type wifi ifname wlan0 con-name "$NAME" \
    ssid "$SSID" mode ap 802-11-wireless.band bg \
    ipv4.method shared \
    wifi-sec.key-mgmt wpa-psk wifi-sec.proto rsn \
    wifi-sec.pairwise ccmp wifi-sec.group ccmp wifi-sec.pmf disable \
    wifi-sec.psk "$PASSWORD" \
    connection.autoconnect yes connection.autoconnect-priority -10

echo
echo "Saved. The hotspot starts by itself when no known Wi-Fi is in range."
echo "To start it now (this drops your SSH session):"
echo "    sudo nmcli connection up $NAME"
echo "To go back to your usual Wi-Fi, reboot the Pi."
