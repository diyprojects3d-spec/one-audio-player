#!/bin/bash
# Music share (SMB): installs Samba and publishes $DATA/music/local-music. Runs on its own, after the update, so a slow download never blocks it.
DATA=${1:-/var/lib/uwaudio}
mkdir -p $DATA
exec >>$DATA/share-install.log 2>&1
echo "== $(date)"
NEW=0
if ! command -v smbd >/dev/null; then
  NEW=1
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o Acquire::ForceIPv4=true -o Acquire::Retries=3 update >/dev/null 2>&1 || true
  apt-get -o Acquire::ForceIPv4=true -o Acquire::Retries=3 install -y --no-install-recommends samba >/dev/null 2>&1 \
    || echo "!! Could not install samba – the music share stays off. Run the update again later."
fi
command -v wsdd >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends wsdd >/dev/null 2>&1 || true
mkdir -p $DATA/music/local-music && chmod 2775 $DATA/music/local-music && chown -R mpd:audio $DATA/music/local-music 2>/dev/null || true
if command -v smbd >/dev/null; then
  id music >/dev/null 2>&1 || useradd -M -s /usr/sbin/nologin music
  cat > /etc/samba/smb.conf <<EOF
[global]
   workgroup = WORKGROUP
   server string = One Audio Player
   server role = standalone server
   server min protocol = SMB2
   map to guest = Never
   load printers = no
   printing = bsd
   printcap name = /dev/null
   disable spoolss = yes
   log file = /var/log/samba/log.%m
   max log size = 200

[Music]
   comment = One Audio Player music
   path = $DATA/music/local-music
   read only = no
   browseable = yes
   guest ok = no
   valid users = music
   force user = mpd
   force group = audio
   create mask = 0664
   directory mask = 0775
EOF
  # only the very first time – an update must not put the standard password back or switch the sharing on again
  pdbedit -L 2>/dev/null | grep -q '^music:' || printf 'music\nmusic\n' | smbpasswd -a -s music >/dev/null 2>&1 || true
  mkdir -p /etc/avahi/services
  cat > /etc/avahi/services/uwaudio-smb.service <<EOF
<?xml version="1.0" standalone='no'?><!DOCTYPE service-group SYSTEM "avahi-service.dtd">
<service-group><name replace-wildcards="yes">%h</name><service><type>_smb._tcp</type><port>445</port></service></service-group>
EOF
  testparm -s  || true
  if [ $NEW = 1 ]; then
    systemctl enable --now smbd nmbd || true
    systemctl enable --now wsdd >/dev/null 2>&1 || true
  else
    systemctl try-restart smbd nmbd >/dev/null 2>&1 || true
  fi
  systemctl restart avahi-daemon >/dev/null 2>&1 || true
fi

