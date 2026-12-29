# One Audio Player

A music player for the Raspberry Pi with a touch screen: your own music, radio, CD and streaming from the phone in one
simple screen.

### ⬇ [Download the SD card image](https://github.com/diyprojects3d-spec/one-audio-player/releases/download/v0.8.16/OneAudioPlayer-0.8.16.img.xz) (about 1 GB) · [How to install](#installing-with-the-sd-card-image-easiest)

I designed it for my own audio streamers. The 3D-print plans for them are on Cults3D under **DIYprojects3D**:
https://cults3d.com/en/users/diyprojects3d

Coming soon: the plans for the new **ultrawide player**. The software was originally designed for this streamer, but it is
optimized for the others too, down to a small 5" screen (800 × 480).

You can make it your own in many ways: player looks, VU meters, spectrum, clock, icon styles, equalizer, LED strip and
more. And more interesting things are on the way!

**Status: 0.8 – early version.** It is in daily use on several players, but there will be mistakes. Please report them (see below).

## What it can do

- **My music** from the player itself, USB sticks and disks, and network shares; FLAC, WAV, ALAC, DSD, MP3, AAC …
- **Radio**: search by country or name and build your own list, song titles and covers
- **AirPlay 2** (independent receiver), **Bluetooth**, **UPnP / OpenHome** for apps such as mConnect or BubbleUPnP
- **CD**: play and copy your own CDs with a USB drive
- **Records**: play a turntable through a USB input, and record it for your own use
- Several player looks, VU meters, spectrum, a clock and weather screen, an LED strip in the colours of the cover
- Equalizer, bit-perfect output, many DAC boards
- Runs on screens from 800 × 480 to 1600 × 600 and more, and in the browser of any phone or computer at home
- 21 languages (some newer texts are still in English)

## What you need

- Raspberry Pi 5 (recommended) or Pi 4, with the official power supply (Pi 5: 5 V / 5 A)
- microSD card or USB SSD, 16 GB or more
- a DAC board, USB DAC or HDMI for the sound
- a touch screen (or none: then use it from the phone)

## Installing with the SD card image (easiest)

1. Download [OneAudioPlayer-0.8.16.img.xz](https://github.com/diyprojects3d-spec/one-audio-player/releases/download/v0.8.16/OneAudioPlayer-0.8.16.img.xz)
   (about 1 GB). Newer versions come by themselves: the player updates itself, or tap **Settings → System & updates → Check now**.
2. In Raspberry Pi Imager choose **Use custom** and pick the file. Do not apply any OS settings.
3. Write it to a microSD card (16 GB or more), put the card in the player and switch it on.
4. Follow the steps on the screen: language, Wi-Fi, name, sound card, town.

Made and tested on a Raspberry Pi 5. For safety the image has no user account for signing in over SSH.

## Installing by hand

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

I look forward to your feedback and ideas: **diyprojects3d@gmail.com**. For a problem, please add the version
(Settings → System & updates).
If you like the player, you can support the work on it: https://ko-fi.com/diyprojects3d

## Licence

Free for **personal, non-commercial use**. Please do not sell it, or devices with it installed. No warranty. See
[LICENSE.txt](LICENSE.txt). The open-source programs it uses keep their own licences.

AirPlay is a trademark of Apple Inc. This project is not certified or endorsed by Apple. All other names belong to their owners.
