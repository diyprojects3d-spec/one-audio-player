#!/bin/bash
# Installs the player on a fresh Raspberry Pi OS Lite (64-bit, Bookworm or newer).
#   sudo bash install.sh            full install
#   sudo bash install.sh --update   update the app only (keeps settings, stations and music)
set -e
[ "$(id -u)" = 0 ] || { echo "Run with sudo: sudo bash install.sh"; exit 1; }
SRC="$(cd "$(dirname "$0")" && pwd)"
APP=/opt/uwaudio
ETC=/etc/uwaudio
DATA=/var/lib/uwaudio
UPDATE=0; [ "$1" = "--update" ] && UPDATE=1
say() { echo -e "\n\033[1m== $*\033[0m"; }
BOOT=/boot/firmware; [ -d $BOOT ] || BOOT=/boot

# ------------------------------------------------------------------ packages
if [ $UPDATE = 0 ]; then
  say "Installing packages (this takes a few minutes)"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  BROWSER=chromium; apt-cache show chromium >/dev/null 2>&1 || BROWSER=chromium-browser
  PKGS="mpd mpc shairport-sync bluez bluez-tools qrencode network-manager cage wlopm wlr-randr $BROWSER python3-pil
        ddcutil i2c-tools plymouth cifs-utils avahi-daemon alsa-utils fonts-inter fonts-dejavu-core curl ca-certificates"
  apt-cache show nqptp >/dev/null 2>&1 && PKGS="$PKGS nqptp"
  apt-cache show bluez-alsa-utils >/dev/null 2>&1 && PKGS="$PKGS bluez-alsa-utils"
  apt-get install -y --no-install-recommends $PKGS
fi

# ------------------------------------------------------------------ app files
say "Copying the app"
UPD=$DATA/update
if [ $UPDATE = 1 ] && [ -f $APP/server/app.py ] && command -v rsync >/dev/null; then
  # the version before stays as a way back (see oneos-guard below)
  mkdir -p $APP.prev $UPD
  if rsync -a --delete --exclude bin --exclude shazam $APP/ $APP.prev/; then
    cat "$SRC/VERSION" > $UPD/version; echo 0 > $UPD/pending; : > $UPD/copying; sync
  fi
fi
# the maker's own players (updated from a version before 0.8.5) may give out a copy of their card; all others may not
if [ $UPDATE = 0 ]; then mkdir -p $ETC; : > $ETC/release; elif [ ! -e $ETC/release ]; then : > $ETC/maker; fi
id uwaudio >/dev/null 2>&1 || useradd -r -m -d $DATA/home -s /usr/sbin/nologin -G audio,video,render,input,tty uwaudio
mkdir -p $APP $ETC $DATA/music $DATA/logos
rsync -a --delete --exclude ".git" --exclude bin --exclude shazam "$SRC"/ $APP/ 2>/dev/null || { rm -rf $APP.new; cp -a "$SRC" $APP.new; rm -rf $APP; mv $APP.new $APP; }
chmod 755 $APP/install.sh
if [ -e $UPD/copying ]; then sync; rm -f $UPD/copying; fi
cat > /usr/local/sbin/oneos-guard <<'EOF'
#!/bin/sh
# Runs before every start of the player. After an update that was cut off, or when the new version does not start,
# the version before comes back; that version is then not installed by itself again.
A=/opt/uwaudio; D=/var/lib/uwaudio/update
back() {
  [ -f $A.prev/server/app.py ] || return
  rsync -a --checksum --delete --exclude bin --exclude shazam $A.prev/ $A/ && sync && rm -f $D/pending $D/copying
  echo "oneos-guard: $1 - the version before is back"
}
[ -e $D/copying ] && { back "the update was cut off"; exit 0; }
[ -e $D/pending ] || exit 0
N=$(( $(cat $D/pending 2>/dev/null || echo 0) + 1 )); echo $N > $D/pending
[ $N -gt 4 ] && { cat $D/version >> $D/failed; back "the new version does not start"; }
exit 0
EOF
chmod 755 /usr/local/sbin/oneos-guard
chown -R uwaudio:uwaudio $DATA/home 2>/dev/null || true
chown mpd:audio $DATA/music 2>/dev/null || true

# ------------------------------------------------------------------ Spotify Connect: removed
# the unofficial receiver is taken off for good: service, program and its saved login
systemctl disable --now uwaudio-spotify >/dev/null 2>&1 || true
rm -f /etc/systemd/system/uwaudio-spotify.service $APP/bin/go-librespot 2>/dev/null || true
rm -rf $DATA/go-librespot 2>/dev/null || true

# ------------------------------------------------------------------ MPD
say "Setting up the music player (MPD)"
mkdir -p $DATA/mpd $DATA/playlists
for f in mpd.db mpd.state mpd.sticker; do [ -s $DATA/$f ] && mv -f $DATA/$f $DATA/mpd/$f; rm -f $DATA/$f; done
chown -R mpd:audio $DATA/mpd $DATA/playlists
cat > /etc/mpd.conf <<EOF
music_directory     "$DATA/music"
playlist_directory  "$DATA/playlists"
db_file             "$DATA/mpd/mpd.db"
state_file          "$DATA/mpd/mpd.state"
sticker_file        "$DATA/mpd/mpd.sticker"
auto_update        "yes"
user                "mpd"
bind_to_address     "127.0.0.1"
port                "6600"
auto_update         "yes"
follow_outside_symlinks "yes"
follow_inside_symlinks  "yes"
restore_paused      "yes"
replaygain          "off"
filesystem_charset  "UTF-8"
input {
    plugin "curl"
}
EOF
systemctl reset-failed mpd mpd.socket 2>/dev/null || true

# ------------------------------------------------------------------ Tidal / Qobuz: UPnP-OpenHome renderer (upmpdcli)
if ! command -v upmpdcli >/dev/null; then
  say "Adding the Tidal / Qobuz player (upmpdcli)"
  export DEBIAN_FRONTEND=noninteractive
  if ! apt-cache show upmpdcli >/dev/null 2>&1; then
    # not in Raspberry Pi OS / Debian 13: use the upmpdcli author's own repository
    CN=$(. /etc/os-release; echo "${VERSION_CODENAME:-trixie}")
    curl -fsSL -m 60 -o /usr/share/keyrings/lesbonscomptes.gpg https://www.lesbonscomptes.com/pages/lesbonscomptes.gpg || true
    curl -fsSL -m 60 -o /etc/apt/sources.list.d/upmpdcli.sources "https://www.lesbonscomptes.com/upmpdcli/pages/upmpdcli-r${CN}.sources" || true
    apt-get -o Acquire::ForceIPv4=true -o Acquire::Retries=3 update >/dev/null 2>&1 || true
  fi
  apt-get -o Acquire::ForceIPv4=true -o Acquire::Retries=3 install -y --no-install-recommends upmpdcli >/dev/null 2>&1 \
    || echo "!! Could not install upmpdcli – the Tidal / Qobuz player stays off. Run the update again later."
fi
if command -v upmpdcli >/dev/null; then
  mkdir -p /etc/systemd/system/upmpdcli.service.d
  printf '[Unit]\nAfter=mpd.service network-online.target\nWants=network-online.target\n[Service]\nRestart=on-failure\nRestartSec=3\n' \
    > /etc/systemd/system/upmpdcli.service.d/uwaudio.conf
fi


# ------------------------------------------------------------------ File sharing: copy music from a laptop (SMB, like Moode)
mkdir -p $DATA/music/local-music && chmod 2775 $DATA/music/local-music && chown -R mpd:audio $DATA/music/local-music 2>/dev/null || true
chmod +x $APP/tools/sharesetup.sh 2>/dev/null || true
# its own job, after the update: downloading Samba can take minutes and must never hold up or break the update
systemd-run --no-block --collect --unit=uwaudio-share-$(date +%s) /bin/bash $APP/tools/sharesetup.sh $DATA >/dev/null 2>&1 || true

# ------------------------------------------------------------------ USB sticks: mount read-only into the music folder
command -v rsync >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends rsync >/dev/null 2>&1 || true
command -v ntfs-3g >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ntfs-3g exfatprogs >/dev/null 2>&1 || true
# udev only starts a service; the service mounts once the device is ready (mounting from udev itself deadlocks at boot)
cat > /etc/udev/rules.d/90-uwaudio-usb.rules <<EOF
ACTION=="add", SUBSYSTEMS=="usb", SUBSYSTEM=="block", ENV{DEVTYPE}=="partition", ENV{ID_FS_USAGE}=="filesystem", TAG+="systemd", ENV{SYSTEMD_WANTS}+="uwaudio-usb@%k.service"
ACTION=="add", SUBSYSTEMS=="usb", SUBSYSTEM=="block", ENV{DEVTYPE}=="disk", ENV{ID_FS_USAGE}=="filesystem", TAG+="systemd", ENV{SYSTEMD_WANTS}+="uwaudio-usb@%k.service"
EOF
cat > /etc/systemd/system/uwaudio-usb@.service <<EOF
[Unit]
Description=Music from USB stick %i
BindsTo=dev-%i.device
After=dev-%i.device mpd.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$APP/tools/usbmount.sh start %i
ExecStop=$APP/tools/usbmount.sh stop %i
EOF
# leave sticks that are mounted by our service alone; remove leftovers of the old automount way
systemctl stop 'var-lib-uwaudio-music-usb*.automount' >/dev/null 2>&1 || true
for d in $DATA/music/usb-*; do
  [ -d "$d" ] || continue
  systemctl is-active -q "uwaudio-usb@${d##*/usb-}.service" && continue
  umount -l "$d" 2>/dev/null || true; rmdir "$d" 2>/dev/null || true
done
systemctl daemon-reload
udevadm control --reload-rules || true
udevadm trigger --action=add --subsystem-match=block --property-match=ID_BUS=usb >/dev/null 2>&1 || true
# a stick that is plugged in but not mounted (e.g. after an older update): mount it again
for u in $(systemctl list-units --plain --no-legend 'uwaudio-usb@*' 2>/dev/null | awk '{print $1}'); do
  k=${u#uwaudio-usb@}; k=${k%.service}
  mountpoint -q $DATA/music/usb-$k || systemctl restart "$u" || true
done

# ------------------------------------------------------------------ Bluetooth (pair without a PIN)
if [ $UPDATE = 0 ]; then
  say "Bluetooth"
  sed -i 's/^#\?\s*Class\s*=.*/Class = 0x200414/; s/^#\?\s*DiscoverableTimeout\s*=.*/DiscoverableTimeout = 0/; s/^#\?\s*PairableTimeout\s*=.*/PairableTimeout = 0/' /etc/bluetooth/main.conf || true
  mkdir -p /etc/systemd/system/bluealsa.service.d
  printf '[Service]\nExecStart=\nExecStart=/usr/bin/bluealsa -S -p a2dp-sink\n' > /etc/systemd/system/bluealsa.service.d/uwaudio.conf
fi

# ------------------------------------------------------------------ services
say "Services"
# invisible pointer: cage loads the theme called "default" from XCURSOR_PATH
python3 $APP/splash/nocursor.py /usr/share/uwaudio-cursor/default >/dev/null || true
cat > /etc/systemd/system/uwaudio.service <<EOF
[Unit]
Description=Player web app and API
After=network.target mpd.service
Wants=mpd.service
StartLimitIntervalSec=0
[Service]
Environment=PYTHONUNBUFFERED=1
ExecStartPre=-/usr/local/sbin/oneos-guard
ExecStart=/usr/bin/python3 $APP/server/app.py
ExecStopPost=-/usr/bin/python3 $APP/tools/ledoff.py
Restart=always
RestartSec=2
TimeoutStopSec=4
KillMode=mixed
[Install]
WantedBy=multi-user.target
EOF
# kiosk: the app full screen on the attached display (Wayland, no desktop)
cat > /etc/pam.d/uwaudio-kiosk <<EOF
auth     required pam_unix.so nullok
account  required pam_unix.so
session  required pam_unix.so
session  required pam_systemd.so
EOF
BROWSER_BIN=$(command -v chromium || command -v chromium-browser || echo chromium)
cat > /etc/systemd/system/uwaudio-kiosk.service <<EOF
[Unit]
Description=Player on the attached screen
After=systemd-user-sessions.service uwaudio.service
Wants=uwaudio.service
Conflicts=getty@tty1.service
[Service]
User=uwaudio
PAMName=uwaudio-kiosk
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
StandardInput=tty-fail
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty1
UtmpMode=user
ExecStartPre=-+/bin/systemctl stop uwaudio-ledboot.service
ExecStartPre=-+/usr/bin/plymouth quit --retain-splash
# Chromium refuses to start if its profile lock names another host name (after renaming the device)
ExecStartPre=-/bin/sh -c "rm -f $DATA/home/chromium/Singleton*"
Environment=XCURSOR_THEME=default XCURSOR_SIZE=24 XCURSOR_PATH=/usr/share/uwaudio-cursor
ExecStart=/usr/bin/cage -d -s -- $BROWSER_BIN --kiosk --ozone-platform=wayland --noerrdialogs --disable-infobars --no-first-run \
  --disable-features=Translate,TranslateUI --check-for-update-interval=31536000 --overscroll-history-navigation=0 --disable-pinch \
  --autoplay-policy=no-user-gesture-required --password-store=basic --user-data-dir=$DATA/home/chromium http://localhost/?kiosk
Restart=always
RestartSec=3
TimeoutStopSec=4
[Install]
WantedBy=graphical.target
EOF
# LED strip boot animation (the light gliding under the wordmark), from early boot until the screen app starts
cat > /etc/systemd/system/uwaudio-ledboot.service <<EOF
[Unit]
Description=LED strip boot animation
DefaultDependencies=no
After=local-fs.target systemd-modules-load.service
Before=uwaudio.service uwaudio-kiosk.service
[Service]
Type=simple
ExecStart=/usr/bin/python3 $APP/tools/ledboot.py
TimeoutStopSec=3
[Install]
WantedBy=sysinit.target
EOF
systemctl daemon-reload
systemctl enable uwaudio-ledboot.service >/dev/null 2>&1 || true
systemctl disable --now getty@tty1 2>/dev/null || true
systemctl mask plymouth-quit.service plymouth-quit-wait.service 2>/dev/null || true
systemctl set-default graphical.target >/dev/null
for s in mpd uwaudio uwaudio-kiosk shairport-sync bluetooth; do systemctl enable $s >/dev/null 2>&1 || true; done
# AirPlay 2 belongs to it from the start (without internet the player does it later by itself)
if [ $UPDATE = 0 ] && [ ! -x /usr/local/bin/shairport-sync-ap2 ]; then
  say "Building AirPlay 2 (10-15 minutes)"
  bash "$APP/tools/ap2setup.sh" "$DATA" || echo "AirPlay 2 is not ready yet - the player tries again by itself."
fi
command -v upmpdcli >/dev/null && systemctl enable upmpdcli >/dev/null 2>&1 || true
cat > /etc/systemd/system/uwaudio-btagent.service <<EOF
[Unit]
Description=Bluetooth pairing without a PIN
After=bluetooth.service
Requires=bluetooth.service
[Service]
ExecStartPre=/bin/sleep 3
ExecStartPre=-/usr/bin/bluetoothctl power on
ExecStartPre=-/usr/bin/bluetoothctl discoverable on
ExecStartPre=-/usr/bin/bluetoothctl pairable on
ExecStart=/usr/bin/bt-agent -c NoInputNoOutput
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable uwaudio-btagent bluealsa bluealsa-aplay >/dev/null 2>&1 || true
systemctl enable nqptp >/dev/null 2>&1 || true

# ------------------------------------------------------------------ boot screen, quiet boot, I²C for brightness
say "Boot screen"
T=/usr/share/plymouth/themes/uwaudio
mkdir -p $T
NEWSUM=$(cat $APP/splash/make.py $APP/splash/uwaudio.script | md5sum)
if [ "$NEWSUM" != "$(cat $T/.sum 2>/dev/null)" ]; then
  rm -f $T/*.png
  cp $APP/splash/uwaudio.plymouth $APP/splash/uwaudio.script $T/
  python3 $APP/splash/make.py $T || true
  plymouth-set-default-theme uwaudio 2>/dev/null || ln -sf $T/uwaudio.plymouth /etc/alternatives/default.plymouth
  mkdir -p /var/lib/uwaudio
  if update-initramfs -u >/tmp/uwaudio-initramfs.log 2>&1; then
    echo "$NEWSUM" > $T/.sum
    python3 -c "import json,time; json.dump({'state':'ok','t':time.time()}, open('/var/lib/uwaudio/splash-status.json','w'))"
  else
    # leave .sum alone (or missing) so the NEXT update tries this again instead of silently staying stuck
    rm -f $T/.sum
    python3 -c "
import json, time
log = open('/tmp/uwaudio-initramfs.log').read()[-800:]
json.dump({'state': 'error', 't': time.time(), 'log': log}, open('/var/lib/uwaudio/splash-status.json', 'w'))
"
  fi
fi
# switch off quickly: no service may hold up a shutdown for more than a few seconds
mkdir -p /etc/systemd/system.conf.d
printf '[Manager]\nDefaultTimeoutStopSec=8s\n' > /etc/systemd/system.conf.d/10-uwaudio-fast-stop.conf
systemctl daemon-reload

# ------------------------------------------------------------------ GPIO 15 always on (drives the LED MOSFET)
python3 - "$BOOT/config.txt" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
a, b = "# >>> oneos-gpio >>>", "# <<< oneos-gpio <<<"
if a not in s:   # first time: on; later the Ambient light page decides
    s = s.rstrip("\n") + "\n\n" + a + "\n[all]\ngpio=15=op,dh\n" + b + "\n"
    open(p, "w").write(s)
PY
grep -q "gpio=15=op,dh" "$BOOT/config.txt" && command -v pinctrl >/dev/null && pinctrl set 15 op dh 2>/dev/null || true
# OLED display: the I2C device files must exist so the player can look for a screen on 0x3C / 0x3D
python3 -c "import numpy" 2>/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3-numpy >/dev/null 2>&1 || true
echo i2c-dev > /etc/modules-load.d/oneos-i2c.conf
modprobe i2c-dev 2>/dev/null || true

if [ $UPDATE = 0 ]; then
  [ -f $BOOT/cmdline.txt.uwbak ] || cp $BOOT/cmdline.txt $BOOT/cmdline.txt.uwbak
  [ -f $BOOT/config.txt.uwbak ] || cp $BOOT/config.txt $BOOT/config.txt.uwbak
  python3 - "$BOOT/cmdline.txt" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read().strip().split()
s = [x for x in s if not x.startswith(("console=tty", "quiet", "splash", "plymouth.", "logo.", "vt.global_cursor_default", "loglevel="))]
s += ["console=tty3", "quiet", "splash", "plymouth.ignore-serial-consoles", "logo.nologo", "vt.global_cursor_default=0", "loglevel=3"]
open(p, "w").write(" ".join(s) + "\n")
PY
  grep -q "^disable_splash=1" $BOOT/config.txt || echo "disable_splash=1" >> $BOOT/config.txt
  grep -q "^dtparam=i2c_arm=on" $BOOT/config.txt || echo "dtparam=i2c_arm=on" >> $BOOT/config.txt
  grep -q "^i2c-dev" /etc/modules || echo "i2c-dev" >> /etc/modules
  update-initramfs -u >/dev/null 2>&1 || true
  # Wi-Fi must not be blocked for the setup hotspot
  rfkill unblock wifi 2>/dev/null || true
  if iw reg get 2>/dev/null | grep -q "country 00"; then raspi-config nonint do_wifi_country "${WIFI_COUNTRY:-DE}" 2>/dev/null || true; fi
fi

# ------------------------------------------------------------------ write audio configs for the detected DAC, start
say "Starting"
# first-start wizard: a brand new install gets it; a player that already has a configuration does not
if [ -f $ETC/config.json ]; then
  python3 - $ETC/config.json <<'PY' || true
import json, sys
p = sys.argv[1]
try:
    c = json.load(open(p))
except Exception:
    c = {}
if "wizard_done" not in c:
    c["wizard_done"] = True
    json.dump(c, open(p, "w"), indent=2, ensure_ascii=False)
PY
else
  echo '{"wizard_done": false}' > $ETC/config.json
fi
cd $APP/server && python3 -c "
import system as s
if s.CFG.get('device_name') in ('UW-9.3', 'UW Audio'):
    s.set_device_name('One Audio Player')
s.save_config(); s.write_player_configs()" || true
systemctl restart uwaudio
[ $UPDATE = 1 ] && systemctl restart uwaudio-kiosk 2>/dev/null || true
echo "$(cat $APP/VERSION)" > $ETC/installed-version
say "Done. Version $(cat $APP/VERSION)."
[ $UPDATE = 0 ] && echo "Restart the Raspberry Pi now:  sudo reboot"
exit 0
