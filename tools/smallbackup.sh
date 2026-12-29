#!/bin/bash
# One Audio Player small backup: copies the running system into a compact image (used space + some room),
# with the same partition IDs so it boots as-is, and grows itself to fill a bigger card on first boot.
# Output: /var/lib/uwaudio/backup/OneOS-small.img.gz   Progress: /var/lib/uwaudio/backup/status.json
set -u
OUT=/var/lib/uwaudio/backup
IMG=$OUT/OneOS-small.img
MNT=/mnt/oneos-backup
LOOP=""
mkdir -p "$OUT"
exec > >(tee -a "$OUT/backup.log") 2>&1      # what happened, for the error message if it stops
echo "=== $(date) smallbackup $*"
STEP="start"
trap 'rc=$?; if grep -q "\"running\"" "$OUT/status.json" 2>/dev/null; then st error "stopped (exit $rc) during: $STEP -- $(tail -n 4 "$OUT/backup.log" | grep -v "^===" | tr -d "\"\\\\" | tr "\n" " " | cut -c1-300)"; cleanup; fi' EXIT
st() { STEP="$2"; printf '{"state":"%s","msg":"%s","t":%s}\n' "$1" "$2" "$(date +%s)" > "$OUT/status.json.tmp" && mv "$OUT/status.json.tmp" "$OUT/status.json"; }
fail() { st error "$1"; cleanup; exit 1; }
cleanup() {
  mountpoint -q "$MNT/boot/firmware" && umount "$MNT/boot/firmware"
  mountpoint -q "$MNT" && umount "$MNT"
  [ -n "$LOOP" ] && losetup -d "$LOOP" 2>/dev/null
  true
}
trap 'fail "stopped"' INT TERM
# ---- Wi-Fi: remove every trace, then check that nothing is left (saved networks can hide in more places than NetworkManager)
wifi_purge() {
  local B="$MNT/boot/firmware"
  mkdir -p "$B"; mountpoint -q "$B" || mount "${LOOP}p1" "$B" 2>/dev/null
  # first-boot files written by the Raspberry Pi Imager / cloud-init (they hold the Wi-Fi name and password)
  rm -f "$B"/wpa_supplicant.conf "$B"/custom.toml "$B"/firstrun.sh "$B"/wifi.txt 2>/dev/null
  [ -f "$B/network-config" ] && printf 'network:\n  version: 2\n' > "$B/network-config"
  # netplan keeps the password in plain text (Raspberry Pi OS based on Debian 13)
  for f in "$MNT"/etc/netplan/*.yaml "$MNT"/run/netplan/*.yaml "$MNT"/etc/cloud/cloud.cfg.d/*; do
    [ -f "$f" ] && grep -qiE 'wifis:|psk|password' "$f" && rm -f "$f"
  done
  grep -rlIE '^psk=|^wpa-psk|[[:space:]]psk=' "$MNT/etc/NetworkManager" "$MNT/etc/wpa_supplicant" "$MNT/var/lib/NetworkManager" 2>/dev/null | xargs -r rm -f
  # cloud-init keeps its own copy of the first-boot network settings (Wi-Fi name + password) and a cache of them
  if [ -d "$MNT/var/lib/cloud" ]; then
    find "$MNT/var/lib/cloud" \( -name 'network-config*' -o -name 'obj.pkl' -o -name '*sensitive*' -o -name 'combined-cloud-config.json' \) -type f -delete 2>/dev/null
    grep -rlIiE '"?(wifis|access-points|password|psk)"?[[:space:]]*[:=]' "$MNT/var/lib/cloud" 2>/dev/null | xargs -r rm -f
  fi
  rm -f "$MNT"/etc/cloud/cloud.cfg.d/*network* 2>/dev/null
}
wifi_verify() {
  # passwords are searched everywhere that is personal; network names only where Wi-Fi settings live (a short name like "home" is everywhere)
  local B="$MNT/boot/firmware"
  local pw=() ids=() name type s f hits="" wide="$MNT/etc $MNT/var/lib $MNT/root $MNT/home $MNT/opt $MNT/usr/local $B"
  local near="$MNT/etc/NetworkManager $MNT/etc/netplan $MNT/etc/wpa_supplicant $MNT/etc/cloud $MNT/var/lib/NetworkManager $MNT/var/lib/cloud $B"
  if command -v nmcli >/dev/null 2>&1; then
    while IFS=: read -r name type; do
      { [ "$type" = "802-11-wireless" ] || [ "$type" = "wifi" ]; } && [ "$name" != "uw-setup" ] || continue
      ids+=("$(nmcli -g 802-11-wireless.ssid connection show "$name" 2>/dev/null)")
      pw+=("$(nmcli -s -g 802-11-wireless-security.psk connection show "$name" 2>/dev/null)")
    done < <(nmcli -t -f NAME,TYPE connection show 2>/dev/null)
  fi
  for f in /etc/netplan/*.yaml /boot/firmware/network-config /etc/wpa_supplicant/wpa_supplicant.conf; do
    [ -f "$f" ] || continue
    while read -r s; do pw+=("$s"); done < <(grep -oiE '(password|psk): *"?[^" ]+' "$f" 2>/dev/null | sed -E 's/^[^:]*: *"?//')
    while read -r s; do ids+=("$s"); done < <(grep -oiE 'ssid: *"?[^" ]+' "$f" 2>/dev/null | sed -E 's/^[^:]*: *"?//')
  done
  for s in "${pw[@]}"; do
    [ ${#s} -ge 8 ] && [ "$s" != "setup1234" ] || continue
    f=$(grep -rlIF -e "$s" $wide 2>/dev/null | head -3 | tr '\n' ' ' | tr -cd 'A-Za-z0-9_./ -'); [ -n "$f" ] && hits="$hits $f"
  done
  for s in "${ids[@]}"; do
    [ ${#s} -ge 2 ] || continue
    f=$(grep -rlIF -e "$s" $near 2>/dev/null | head -3 | tr '\n' ' ' | tr -cd 'A-Za-z0-9_./ -'); [ -n "$f" ] && hits="$hits $f"
  done
  [ -z "$hits" ] || fail "the Wi-Fi name or password is still in: $hits"
}
NOWIFI=0; NOLIB=0; CLEAN=0
for a in "$@"; do case "$a" in nowifi) NOWIFI=1;; nolibrary) NOLIB=1;; clean) CLEAN=1; NOWIFI=1; NOLIB=1;; esac; done
EXTRA=()
[ $NOLIB = 1 ] && EXTRA=(--exclude=/var/lib/uwaudio/music/* --exclude=/var/lib/uwaudio/mpd/* --exclude=/var/lib/uwaudio/playlists/* --exclude=/var/lib/uwaudio/art/*)

rm -f "$OUT"/OneOS-small.img "$OUT"/OneOS-small.img.gz
st running "Measuring the system"
ROOTDEV=$(findmnt -no SOURCE /)
BOOTDEV=$(findmnt -no SOURCE /boot/firmware)
DISK=/dev/$(lsblk -no PKNAME "$ROOTDEV" | head -1)
[ -b "$DISK" ] && [ -b "$BOOTDEV" ] || fail "could not find the system card"
RNUM=$(cat /sys/class/block/$(basename "$ROOTDEV")/partition)
RSTART=$(cat /sys/class/block/$(basename "$ROOTDEV")/start)          # sectors
USED=$(df -B1 --output=used / | tail -1 | tr -d ' ')
LIBDIRS=""; [ $NOLIB = 1 ] && LIBDIRS="/var/lib/uwaudio/music /var/lib/uwaudio/mpd /var/lib/uwaudio/art"
EXCL=$(du -sb --one-file-system /var/lib/uwaudio/backup /var/cache/apt/archives /var/swap $LIBDIRS 2>/dev/null | awk '{s+=$1} END {print s+0}')
ROOTBYTES=$(( (USED - EXCL) * 13 / 10 + 1024*1024*1024 ))           # +30 % and 1 GB headroom
ROOTSECT=$(( (ROOTBYTES / 512 + 8191) / 8192 * 8192 ))
TOTAL=$(( (RSTART + ROOTSECT + 2048) * 512 ))
AVAIL=$(df -B1 --output=avail "$OUT" | tail -1 | tr -d ' ')
[ "$AVAIL" -gt $(( TOTAL + TOTAL / 2 )) ] || fail "not enough free space on the card"

st running "Preparing the image ($(( TOTAL / 1024 / 1024 )) MB)"
truncate -s "$TOTAL" "$IMG" || fail "could not create the image"
# same partition table and disk ID (so PARTUUIDs in fstab / cmdline.txt still match), root partition shrunk
sfdisk -d "$DISK" | grep -v -e '^last-lba' -e '^first-lba' -e '^device:' | \
  awk -v n="${DISK}p${RNUM}" -v n2="${DISK}${RNUM}" -v sz="$ROOTSECT" '
    / : start=/ { if ($1 == n || $1 == n2) sub(/size= *[0-9]+/, "size=" sz); sub(/^[^:]*: */, "") } { print }' \
  > "$OUT/table.txt"
sfdisk --no-reread -q "$IMG" < "$OUT/table.txt" >/dev/null 2>&1 || fail "could not write the partition table"
LOOP=$(losetup -fP --show "$IMG") || fail "no loop device"
sleep 1
st running "Copying the boot partition"
dd if="$BOOTDEV" of="${LOOP}p1" bs=4M status=none conv=fsync || fail "boot copy failed"
st running "Creating the system partition"
LABEL=$(lsblk -no LABEL "$ROOTDEV" | head -1); LABEL=${LABEL:-rootfs}
mkfs.ext4 -q -F -L "$LABEL" "${LOOP}p${RNUM}" || fail "mkfs failed"
mkdir -p "$MNT"
mount "${LOOP}p${RNUM}" "$MNT" || fail "mount failed"
st running "Copying the system (a few minutes)"
rsync -aHAXx --numeric-ids \
  --exclude=/proc/* --exclude=/sys/* --exclude=/dev/* --exclude=/run/* --exclude=/tmp/* \
  --exclude=/mnt/* --exclude=/media/* --exclude=/lost+found \
  --exclude=/var/lib/uwaudio/backup/* --exclude=/var/cache/apt/archives/*.deb --exclude=/var/swap "${EXTRA[@]}" \
  / "$MNT"/ || [ $? -eq 24 ] || fail "copy failed"
# grow to the whole card on the first start after restoring
cat > "$MNT/usr/local/sbin/oneos-grow" <<'EOF'
#!/bin/bash
R=$(findmnt -no SOURCE /); D=/dev/$(lsblk -no PKNAME "$R" | head -1); N=$(cat /sys/class/block/$(basename "$R")/partition)
echo ", +" | sfdisk --no-reread -N "$N" "$D" && partx -u "$D"; resize2fs "$R"
systemctl disable oneos-grow.service; rm -f /etc/systemd/system/oneos-grow.service /usr/local/sbin/oneos-grow
EOF
chmod 755 "$MNT/usr/local/sbin/oneos-grow"
cat > "$MNT/etc/systemd/system/oneos-grow.service" <<'EOF'
[Unit]
Description=Grow the system partition to fill the card (first start after restore)
After=local-fs.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/oneos-grow
[Install]
WantedBy=multi-user.target
EOF
mkdir -p "$MNT/etc/systemd/system/multi-user.target.wants"
ln -sf /etc/systemd/system/oneos-grow.service "$MNT/etc/systemd/system/multi-user.target.wants/oneos-grow.service"
rm -f "$MNT/var/lib/uwaudio/stations.seeding"
if [ $NOLIB = 1 ]; then
  # no music library: no own music, no network shares and their passwords, no album covers or play history
  sed -i '/ cifs /d' "$MNT/etc/fstab"
  rm -f "$MNT"/etc/uwaudio/*.cred
  for d in "$MNT"/mnt/nas-*; do [ -d "$d" ] && rmdir "$d" 2>/dev/null; done
  chown mpd:audio "$MNT/var/lib/uwaudio/mpd" "$MNT/var/lib/uwaudio/music" 2>/dev/null || true
fi
if [ $NOWIFI = 1 ]; then
  # leave out saved Wi-Fi networks and their passwords; the player starts its Wi-Fi setup instead
  rm -f "$MNT"/etc/NetworkManager/system-connections/*
  for f in "$MNT"/etc/NetworkManager/system-connections/.[!.]*; do rm -f "$f"; done
  [ -f "$MNT/etc/wpa_supplicant/wpa_supplicant.conf" ] && \
    printf 'ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev\nupdate_config=1\n' > "$MNT/etc/wpa_supplicant/wpa_supplicant.conf"
  wifi_purge
  # keep a Wi-Fi country in the boot settings. Without it the Pi's Wi-Fi chip starts in "world" mode
  # on the first start (many channels off): it could not join some routers or open the setup hotspot.
  CB="$MNT/boot/firmware/cmdline.txt"
  if [ -f "$CB" ] && ! grep -q "cfg80211.ieee80211_regdom=" "$CB"; then
    CC=$(iw reg get 2>/dev/null | sed -n 's/^country \([A-Z][A-Z]\):.*/\1/p' | grep -v '^00$' | head -1)
    sed -i "1 s/\$/ cfg80211.ieee80211_regdom=${CC:-DE}/" "$CB"
  fi
  rm -f "$MNT/var/lib/uwaudio/regdom-reboot" "$MNT/var/lib/uwaudio/wifi-log.txt"
  rm -f "$MNT"/var/lib/uwaudio/wifi-known.json "$MNT"/var/lib/uwaudio/wifi-known.json.tmp   # the player's own list of known networks
fi
if [ $CLEAN = 1 ]; then
  # "clean" image: nothing personal. The player starts like a new one (Wi-Fi setup, own location).
  python3 - "$MNT/etc/uwaudio/config.json" <<'PY' || true
import json, sys
p = sys.argv[1]
try:
    c = json.load(open(p))
except Exception:
    c = {}
c["setup_done"] = False
c.pop("share_password", None)
c.pop("update_password", None)                          # the owner's own update password
c.pop("spotify", None)
c["wizard_done"] = False                                 # first start: the setup wizard
c["weather"] = {"enabled": True, "city": "auto", "latitude": None, "longitude": None}
c["music_folders"] = []
# a new player starts in the standard look: black background, gold icons, dark theme
d = c.setdefault("display", {})
d.update({"bg": "black", "ih_style": "colour", "theme": "dark", "ambient": True})   # new default icons
json.dump(c, open(p, "w"), indent=2, ensure_ascii=False)
PY
  # the second copy of the settings, the version before the last update, and the password of the maker's account:
  # every account is locked (nobody signs in on a player; for SSH set an own password first)
  rm -f "$MNT"/etc/uwaudio/config.json.bak "$MNT"/etc/uwaudio/maker; touch "$MNT/etc/uwaudio/release"
  rm -rf "$MNT/opt/uwaudio.prev" "$MNT/var/lib/uwaudio/update"
  sed -i -E 's/^([^:]+):[^:]*[$][^:]*:/\1:!:/' "$MNT/etc/shadow" "$MNT/etc/shadow-" 2>/dev/null
  grep -qE "^[^:]+:[^:]*[$]" "$MNT/etc/shadow" && fail "a password is still in the image"
  rm -f "$MNT/etc/uwaudio/brightness_saved.json" "$MNT/var/lib/uwaudio/location.json"
  rm -f "$MNT/var/lib/uwaudio/mpd/mpd.state"            # no queue / last song of the maker (its cover tinted the background)
  # nothing of the maker's own: Samba password hashes (re-made with the default at the first start),
  # left-over install files in the home folders, saved covers, and SSH switched off (the account password is the maker's)
  rm -f "$MNT"/var/lib/samba/private/passdb.tdb "$MNT"/var/lib/samba/private/secrets.tdb 2>/dev/null
  rm -rf "$MNT"/home/*/uwaudio* "$MNT"/home/*/.cache "$MNT"/root/.cache "$MNT"/var/lib/uwaudio/art/* 2>/dev/null
  rm -f "$MNT"/var/lib/uwaudio/*.log "$MNT"/var/lib/uwaudio/radio-log.txt "$MNT"/var/log/uwaudio-update.log 2>/dev/null
  rm -f "$MNT"/etc/systemd/system/multi-user.target.wants/ssh.service "$MNT"/etc/systemd/system/sshd.service \
        "$MNT"/etc/systemd/system/sockets.target.wants/ssh.socket "$MNT"/etc/systemd/system/multi-user.target.wants/sshd.service 2>/dev/null
  rm -rf "$MNT"/var/lib/uwaudio/go-librespot/* "$MNT"/var/lib/uwaudio/go-librespot/.[!.]* 2>/dev/null   # old Spotify login
  # add-ons with their sign-ins (also ones left by an older version), and a record that was recorded but not saved
  rm -rf "$MNT"/var/lib/uwaudio/addons "$MNT"/var/lib/uwaudio/*-session.json "$MNT"/var/lib/uwaudio/*-venv "$MNT"/var/lib/uwaudio/vinylrec "$MNT"/var/lib/uwaudio/cd 2>/dev/null
  rm -rf "$MNT"/var/lib/bluetooth/* 2>/dev/null                                                         # paired phones / TVs
  rm -rf "$MNT"/var/lib/NetworkManager/*.lease "$MNT"/var/lib/NetworkManager/seen-bssids "$MNT"/var/lib/NetworkManager/timestamps 2>/dev/null
  rm -f "$MNT"/root/.ssh/authorized_keys "$MNT"/home/*/.ssh/authorized_keys "$MNT"/home/*/.ssh/known_hosts "$MNT"/root/.ssh/known_hosts
  rm -f "$MNT"/root/.bash_history "$MNT"/home/*/.bash_history "$MNT"/root/.viminfo "$MNT"/home/*/.viminfo "$MNT"/home/*/.lesshst
  rm -rf "$MNT"/var/log/journal/* "$MNT"/tmp/* "$MNT"/var/tmp/* 2>/dev/null
  find "$MNT/var/log" -type f \( -name '*.log' -o -name '*.gz' -o -name '*.1' -o -name 'wtmp*' -o -name 'btmp*' -o -name 'lastlog' \) -delete 2>/dev/null
  # every card gets its own identity: new SSH host keys and machine id on the first start
  rm -f "$MNT"/etc/ssh/ssh_host_*
  : > "$MNT/etc/machine-id"
  cat > "$MNT/etc/systemd/system/oneos-firstboot.service" <<'EOF'
[Unit]
Description=One Audio Player first start: new SSH host keys
Before=ssh.service sshd.service
ConditionPathExists=!/etc/ssh/ssh_host_ed25519_key
[Service]
Type=oneshot
ExecStart=/usr/bin/ssh-keygen -A
[Install]
WantedBy=multi-user.target
EOF
  ln -sf /etc/systemd/system/oneos-firstboot.service "$MNT/etc/systemd/system/multi-user.target.wants/oneos-firstboot.service"
fi
[ $NOWIFI = 1 ] && wifi_verify
if [ $CLEAN = 1 ]; then                                        # look once more – a sign-in must never leave with a clean image
  [ -z "$(ls -d "$MNT"/var/lib/uwaudio/addons "$MNT"/var/lib/uwaudio/*-session.json 2>/dev/null)" ] || fail "an add-on or its sign-in is still in the image"
  for J in /var/lib/uwaudio/*-session.json /var/lib/uwaudio/addons/*/data/*session*.json; do
    [ -f "$J" ] || continue
    TK=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("refresh_token") or "")' "$J" 2>/dev/null)
    [ ${#TK} -ge 16 ] || continue
    F=$(printf '%s\n' "$TK" | grep -rlIF -f - "$MNT/etc" "$MNT/var/lib/uwaudio" "$MNT/root" "$MNT/home" "$MNT/opt" 2>/dev/null | head -2 | tr '\n' ' ')
    [ -z "$F" ] || fail "a sign-in is still in the image"
  done
fi
sync
cleanup; LOOP=""
st running "Compressing"
gzip -1 "$IMG" || fail "compress failed"
SIZE=$(stat -c %s "$IMG.gz")
printf '{"state":"done","msg":"ready","bytes":%s,"t":%s}\n' "$SIZE" "$(date +%s)" > "$OUT/status.json"
