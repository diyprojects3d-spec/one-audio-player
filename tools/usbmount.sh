#!/bin/sh
# Mount / unmount one USB partition read-only under the music folder, then rescan.
# Called by uwaudio-usb@<sdXN>.service (started by udev when a stick is plugged in).
ACT=$1; K=$2
DEV=/dev/$K
DIR=/var/lib/uwaudio/music/usb-$K
rescan() { /usr/bin/systemd-run --no-block --collect --on-active=${1:-3} /usr/bin/mpc -q update >/dev/null 2>&1 || true; }
if [ "$ACT" = stop ]; then
  # the stick is gone: take its songs out of the queue (stops playback if one of them is playing)
  if mpc -f '%file%' current 2>/dev/null | grep -q "^usb-$K/"; then mpc -q stop 2>/dev/null; fi
  mpc -f '%position% %file%' playlist 2>/dev/null | awk -v p="usb-$K/" 'index($2, p) == 1 {print $1}' | sort -rn | while read -r n; do mpc -q del "$n"; done
  umount -l "$DIR" 2>/dev/null
  rmdir "$DIR" 2>/dev/null
  rescan 1
  exit 0
fi
# skip tiny partitions (boot helpers like RUFUS_BOOT, EFI)
SEC=$(cat /sys/class/block/$K/size 2>/dev/null || echo 0)
[ "$SEC" -lt 131072 ] && exit 0
TYPE=$(blkid -o value -s TYPE "$DEV")
mkdir -p "$DIR"
mountpoint -q "$DIR" && umount -l "$DIR"
case "$TYPE" in
  ntfs)       mount -t ntfs3 -o ro,umask=022 "$DEV" "$DIR" 2>/dev/null || mount -t ntfs-3g -o ro,umask=022 "$DEV" "$DIR" ;;
  vfat|exfat) mount -t "$TYPE" -o ro,umask=022 "$DEV" "$DIR" ;;
  "")         rmdir "$DIR"; exit 0 ;;
  *)          mount -o ro "$DEV" "$DIR" ;;
esac
RC=$?
[ $RC = 0 ] || { rmdir "$DIR" 2>/dev/null; echo "could not mount $DEV ($TYPE)"; exit 0; }
rescan
