# One Audio Player

A music player for the Raspberry Pi with a touch screen: your own music, radio, CD and streaming from the phone in one
simple screen. Made as a hobby by DIYprojects3D, to go with 3D-printed hi-fi housings.

**Status: 0.8 – early version.** It is in daily use on several players, but there will be mistakes. Please report them (see below).

## What it can do

- **My music** from the player itself, USB sticks and disks, and network shares; FLAC, WAV, ALAC, DSD, MP3, AAC …
- **Radio**: a list to start with, search by country or name, song titles and covers
- **AirPlay 2** (independent receiver), **Bluetooth**, **UPnP / OpenHome** for apps such as mConnect or BubbleUPnP
- **CD**: play and copy your own CDs with a USB drive
- **Records**: play a turntable through a USB input, and record it for your own use
- Several player looks, VU meters, spectrum, a clock and weather screen, an LED strip in the colours of the cover
- Equalizer, bit-perfect output, many DAC boards
- Runs on screens from 800 × 480 to 1600 × 600 and more, and in the browser of any phone or computer at home
- 23 languages (some newer texts are still in English)

## What you need

- Raspberry Pi 5 (recommended) or Pi 4, with the official power supply (Pi 5: 5 V / 5 A)
- microSD card or USB SSD, 16 GB or more
- a DAC board, USB DAC or HDMI for the sound
- a touch screen (or none: then use it from the phone)

## Installing

1. Write **Raspberry Pi OS Lite (64-bit)** to the card with Raspberry Pi Imager. In its settings, set a user name and
   password, your Wi-Fi, and switch SSH on.
2. Start the Pi, sign in with SSH and run:

   ```
   sudo apt-get update && sudo apt-get install -y git
   git clone --depth 1 https://github.com/diyprojects3d-spec/one-audio-player.git
   cd one-audio-player
   sudo bash install.sh
   sudo reboot
   ```

   This takes about 20 to 30 minutes, because AirPlay 2 is built on the player.
3. Follow the steps on the screen, or open `http://<address of the player>` on your phone.

Use a system of its own for the player: the installer changes the start screen, the sound settings and several services.

## Updates

The player looks for a new version once a day and installs it at night when no music plays. You can switch this off, or
install by hand, in **Settings → System & updates**. Music and settings stay. Only packages signed by the author are
installed, and if a new version does not start, the one before comes back by itself.

## Good to know

- The player is made for your **home network**. Do not make it reachable from the internet: whoever can open its page can use it.
- The music share on the network starts with user `music`, password `music`. Please change it in **Settings → Music folders**.
- CD copying and recording are only for your own discs and records and for private use. Copy protection is not
  circumvented. Please follow the law of your country.

## Problems, ideas, support

Write to **diyprojects3d@gmail.com** and add the version (Settings → System & updates).
If you like the player, you can support the work on it: https://ko-fi.com/diyprojects3d

## Licence

Free for **personal, non-commercial use**. Please do not sell it, or devices with it installed. No warranty. See
[LICENSE.txt](LICENSE.txt). The open-source programs it uses keep their own licences.

AirPlay is a trademark of Apple Inc. This project is not certified or endorsed by Apple. All other names belong to their owners.
