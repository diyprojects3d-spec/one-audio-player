#!/bin/bash
# Equalizer: installs CamillaDSP (one small program) and the ALSA loopback it listens on. Runs once, in the background.
DATA=${1:-/var/lib/uwaudio}
ST=$DATA/dsp-install.json
exec >>$DATA/dsp-install.log 2>&1
echo "== $(date)"
st() { printf '{"state":"%s","msg":"%s","t":%s}\n' "$1" "$2" "$(date +%s)" > $ST; }
VER=v3.0.1
ARCH=$(uname -m)
case "$ARCH" in aarch64) A=aarch64;; armv7l) A=armv7;; x86_64) A=amd64;; *) st error "unsupported system $ARCH"; exit 1;; esac
st running "Downloading the equalizer"
TMP=$(mktemp -d)
if ! curl -fsSL --retry 3 -o $TMP/c.tgz "https://github.com/HEnquist/camilladsp/releases/download/$VER/camilladsp-linux-$A.tar.gz"; then
  st error "download failed (no internet?)"; rm -rf $TMP; exit 1
fi
tar -xzf $TMP/c.tgz -C $TMP && install -m 755 $TMP/camilladsp /usr/local/bin/camilladsp.new && mv /usr/local/bin/camilladsp.new /usr/local/bin/camilladsp
rm -rf $TMP
/usr/local/bin/camilladsp --version || { st error "the equalizer program does not start"; rm -f /usr/local/bin/camilladsp; exit 1; }
st running "Installing the resampler"
export DEBIAN_FRONTEND=noninteractive
dpkg -s libasound2-plugins >/dev/null 2>&1 || apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends libasound2-plugins >/dev/null 2>&1 || true
# the loopback sound card the players write to (fixed number, so the DAC keeps its place)
echo "snd-aloop" > /etc/modules-load.d/uwaudio-aloop.conf
echo "options snd-aloop index=7 id=Loopback pcm_substreams=2" > /etc/modprobe.d/uwaudio-aloop.conf
modprobe snd-aloop index=7 id=Loopback pcm_substreams=2 || true
cat > /etc/systemd/system/uwaudio-dsp.service <<'U'
[Unit]
Description=One Audio Player equalizer (CamillaDSP)
After=sound.target
[Service]
ExecStart=/usr/local/bin/camilladsp -p 1234 -a 127.0.0.1 -l warn /var/lib/uwaudio/dsp.yml
Restart=always
RestartSec=2
Nice=-10
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
systemctl disable uwaudio-dsp >/dev/null 2>&1 || true   # started by the player only while the equalizer is on
st done "ready"
echo "done"
