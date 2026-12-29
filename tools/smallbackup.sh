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
# ---- the build tools of AirPlay 2 are not needed any more once it is built (about 500 MB): only when nothing else would go with them
drop_tools() {
  local L N OK='-dev(:|$)|^(gcc|g\+\+|cpp|binutils|libtool|autoconf|automake|autotools-dev|build-essential|make|dpkg-dev|patch|m4|xxd|git|git-man|liberror-perl|pkgconf|pkgconf-bin|pkg-config|libplist-utils|libc-dev-bin|linux-libc-dev|libstdc\+\+-[0-9]+-dev|libgprofng|gir1|libglib2.0-dev-bin|bzip2)'
  [ -x "$MNT/usr/local/bin/shairport-sync-ap2" ] || return 0
  L=$(chroot "$MNT" dpkg-query -W -f '${Package} ${Status}\n' 2>/dev/null | awk '/ installed$/{print $1}' | grep -E -- '-dev$|^(build-essential|autoconf|automake|libtool|gcc|g\+\+|cpp|gcc-[0-9]+|g\+\+-[0-9]+|cpp-[0-9]+|gcc-[0-9]+-aarch64-linux-gnu|g\+\+-[0-9]+-aarch64-linux-gnu|cpp-[0-9]+-aarch64-linux-gnu|gcc-aarch64-linux-gnu|g\+\+-aarch64-linux-gnu|cpp-aarch64-linux-gnu)$')
  [ -n "$L" ] || return 0
  N=$(chroot "$MNT" apt-get -s purge $L 2>/dev/null | awk '/^(Purg|Remv) /{print $2}')
  [ -n "$N" ] || return 0
  if printf '%s\n' "$N" | grep -qvE -- "$OK"; then echo "build tools stay, others would go too: $(printf '%s\n' "$N" | grep -vE -- "$OK" | head -5 | tr '\n' ' ')"; return 0; fi
  printf '#!/bin/sh\nexit 101\n' > "$MNT/usr/sbin/policy-rc.d"; chmod 755 "$MNT/usr/sbin/policy-rc.d"
  DEBIAN_FRONTEND=noninteractive chroot "$MNT" dpkg --purge $N >/dev/null 2>&1 || echo "some build tools stayed"
  rm -f "$MNT/usr/sbin/policy-rc.d"
  chroot "$MNT" /usr/local/bin/shairport-sync-ap2 -V >/dev/null 2>&1 || fail "AirPlay 2 does not start any more without the build tools"
}
# ---- deleted files stay readable in the empty parts of an image: overwrite those, on both partitions, and start with an empty journal
wipe_free() {
  local B="$MNT/boot/firmware" P="${LOOP}p$RNUM"
  sync
  dd if=/dev/zero of="$B/zero.tmp" bs=1M status=none 2>/dev/null; sync; rm -f "$B/zero.tmp"
  dd if=/dev/zero of="$MNT/zero.tmp" bs=4M status=none 2>/dev/null; sync; rm -f "$MNT/zero.tmp"; sync
  umount "$B" && umount "$MNT" || fail "the image is still in use"
  tune2fs -O ^has_journal "$P" >/dev/null 2>&1 && tune2fs -j "$P" >/dev/null 2>&1 || fail "the journal could not be renewed"
  e2fsck -fy "$P" >/dev/null 2>&1; [ $? -le 1 ] || fail "the system partition has errors"
  mount "$P" "$MNT" && mount "${LOOP}p1" "$B" || fail "mount failed"
  fstrim "$MNT" 2>/dev/null; fstrim "$B" 2>/dev/null; true
}
# ---- the last look: are passwords or sign-ins of this player anywhere in the finished image, byte by byte?
raw_check() {
  local F=/run/oneos-secrets.txt n
  ( umask 077; python3 "$(dirname "$0")/cleanimage.py" / secrets > "$F" ) || fail "the last check could not run"
  n=$(grep -c . "$F"); echo "raw check: $n secrets looked for"
  sync; blockdev --flushbufs "$LOOP" 2>/dev/null
  if [ "$n" -gt 0 ] && LC_ALL=C grep -z -a -q -F -f "$F" "$IMG"; then rm -f "$F"; fail "a password or sign-in is still in the image"; fi
  rm -f "$F"
}
NOWIFI=0; NOLIB=0; CLEAN=0
for a in "$@"; do case "$a" in nowifi) NOWIFI=1;; nolibrary) NOLIB=1;; clean) CLEAN=1; NOWIFI=1; NOLIB=1;; esac; done
EXTRA=()
# what a clean image never needs is not even copied (deleted files could be brought back from the empty parts of the image)
[ $CLEAN = 1 ] && CEX=(--exclude=/home/* --exclude=/root/* --exclude=/opt/uwaudio.prev --exclude=/opt/uwaudio/shazam --exclude=/var/log/*
  --exclude=/var/lib/bluetooth/* --exclude=/var/lib/uwaudio/home/* --exclude=/var/lib/uwaudio/addons --exclude=/var/lib/uwaudio/update
  --exclude=/var/lib/uwaudio/cd --exclude=/var/lib/uwaudio/vinylrec --exclude=/var/lib/uwaudio/shazam --exclude=/var/lib/uwaudio/*session.json
  --exclude=/etc/NetworkManager/system-connections/* --exclude=/etc/uwaudio/*.cred --exclude=/etc/uwaudio/config.json.bak --exclude=/var/lib/cloud/*
  --exclude=/var/lib/uwaudio/wifi-known.json --exclude=/etc/ssh/ssh_host_* --exclude=/etc/shadow- --exclude=/var/lib/samba/private/*) || CEX=()
[ $NOLIB = 1 ] && EXTRA=(--exclude=/var/lib/uwaudio/music/* --exclude=/var/lib/uwaudio/thumbs/* --exclude=/var/lib/uwaudio/mpd/* --exclude=/var/lib/uwaudio/playlists/* --exclude=/var/lib/uwaudio/art/*)

rm -f "$OUT"/OneOS-small.img "$OUT"/OneOS-small.img.gz "$OUT"/OneOS-small.img.xz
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
  --exclude=/var/lib/uwaudio/backup/* --exclude=/var/cache/apt/archives/*.deb --exclude=/var/swap "${EXTRA[@]}" "${CEX[@]}" \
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
  # "clean" image: nothing personal, no settings of the maker. The player starts like a new one (setup on the screen, own location).
  python3 "$(dirname "$0")/cleanimage.py" "$MNT" || fail "the image could not be cleaned"
  rm -f "$MNT"/etc/systemd/system/multi-user.target.wants/ssh.service "$MNT"/etc/systemd/system/sshd.service \
        "$MNT"/etc/systemd/system/sockets.target.wants/ssh.socket "$MNT"/etc/systemd/system/multi-user.target.wants/sshd.service 2>/dev/null
  find "$MNT/var/log" -type f \( -name '*.log' -o -name '*.gz' -o -name '*.1' -o -name 'wtmp*' -o -name 'btmp*' -o -name 'lastlog' \) -delete 2>/dev/null
  # every card gets its own identity: new SSH host keys and machine id on the first start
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
NOTE=ready
if [ $CLEAN = 1 ]; then
  NOTE=$(python3 "$(dirname "$0")/cleanimage.py" "$MNT" check) || fail "still in the image: $NOTE"
  NOTE=$(printf '%s' "$NOTE" | tr -d '"\\')
fi
if [ $CLEAN = 1 ]; then                                        # look once more – a sign-in must never leave with a clean image
  [ -z "$(ls -d "$MNT"/var/lib/uwaudio/addons "$MNT"/var/lib/uwaudio/*-session.json 2>/dev/null)" ] || fail "an add-on or its sign-in is still in the image"
  for J in /var/lib/uwaudio/*-session.json /var/lib/uwaudio/addons/*/data/*session*.json; do
    [ -f "$J" ] || continue
    TK=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("refresh_token") or "")' "$J" 2>/dev/null)
    [ ${#TK} -ge 16 ] || continue
    F=$(printf '%s\n' "$TK" | grep -rlIF -f - "$MNT/etc" "$MNT/var/lib/uwaudio" "$MNT/root" "$MNT/home" "$MNT/opt" 2>/dev/null | head -2 | tr '\n' ' ')
    [ -z "$F" ] || fail "a sign-in is still in the image"
  done
  st running "Removing what is not needed"
  drop_tools
  st running "Overwriting the empty parts"
  wipe_free
  st running "Last check"
  raw_check
fi
sync
cleanup; LOOP=""
st running "Compressing"
if [ $CLEAN = 1 ]; then xz -T2 -4 "$IMG" && SIZE=$(stat -c %s "$IMG.xz"); else gzip -1 "$IMG" && SIZE=$(stat -c %s "$IMG.gz"); fi || fail "compress failed"
printf '{"state":"done","msg":"%s","bytes":%s,"t":%s}\n' "$NOTE" "$SIZE" "$(date +%s)" > "$OUT/status.json"
