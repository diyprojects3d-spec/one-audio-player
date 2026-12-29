#!/bin/bash
# AirPlay 2: builds Shairport Sync with AirPlay 2 and its timing helper NQPTP from the open-source
# code on GitHub (github.com/mikebrady). Runs once, in the background (about 10–15 minutes on a Pi 5).
# The packaged AirPlay 1 player (/usr/bin/shairport-sync) stays untouched and works until this is ready.
DATA=${1:-/var/lib/uwaudio}
ST=$DATA/ap2-install.json
exec >>$DATA/ap2-install.log 2>&1
echo "== $(date)"
st() { printf '{"state":"%s","msg":"%s","t":%s}\n' "$1" "$2" "$(date +%s)" > $ST; }
fail() { st error "$1"; rm -rf "$TMP"; exit 1; }
export DEBIAN_FRONTEND=noninteractive
# exactly these two versions – tried on a player, and they fit together. (Newest of the day could break it for everybody.)
SPS=a3d52b80aa6aad8f51626781fc584bf2823d8d2d       # shairport-sync 5.9
NQPTP=ab8fb67483411640fd7f1e193889482f2421c37c     # nqptp 1.2.9
get() { git init -q "$TMP/$1" && git -C "$TMP/$1" fetch -q --depth 1 "https://github.com/mikebrady/$1.git" "$2" && git -C "$TMP/$1" checkout -q FETCH_HEAD; }
TMP=$(mktemp -d)
J=4; [ "$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)" -lt 1500 ] && J=2     # 1 GB: two at a time, the player needs the memory too

st running "Installing the build tools (1/4)"
apt-get -o Acquire::ForceIPv4=true update || fail "no internet connection"
apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends build-essential git autoconf automake libtool pkg-config \
  libpopt-dev libconfig-dev libasound2-dev avahi-daemon libavahi-client-dev libssl-dev libsoxr-dev \
  libplist-dev libplist-utils libsodium-dev libavutil-dev libavcodec-dev libavformat-dev libswresample-dev uuid-dev libgcrypt20-dev xxd \
  libglib2.0-dev || fail "the build tools could not be installed"

st running "Building the AirPlay 2 timing helper (2/4)"
get nqptp $NQPTP || fail "download failed (GitHub)"
cd $TMP/nqptp && autoreconf -fi && ./configure --with-systemd-startup && make -j$J && make install || fail "the timing helper did not build"
[ -x /usr/local/bin/nqptp ] || fail "the timing helper is missing after the build"

st running "Building the AirPlay 2 player (3/4)"
get shairport-sync $SPS || fail "download failed (GitHub)"
cd $TMP/shairport-sync && autoreconf -fi && \
  { ./configure --sysconfdir=/etc --with-alsa --with-soxr --with-avahi --with-ssl=openssl --with-airplay-2 \
              --with-metadata --with-dbus-interface --with-mpris-interface || { tail -n 40 config.log; fail "the AirPlay 2 player could not be configured (see the log)"; }; } && \
  { make -j$J || fail "the AirPlay 2 player did not compile (see the log)"; }
install -m 755 shairport-sync /usr/local/bin/shairport-sync-ap2.new && mv /usr/local/bin/shairport-sync-ap2.new /usr/local/bin/shairport-sync-ap2
/usr/local/bin/shairport-sync-ap2 -V || fail "the AirPlay 2 player does not start"
/usr/local/bin/shairport-sync-ap2 -V > $DATA/ap2-version.txt 2>&1

st running "Finishing (4/4)"
systemctl daemon-reload
systemctl disable nqptp >/dev/null 2>&1 || true     # the player switches it on together with AirPlay 2
cd / && rm -rf $TMP
st done "ready"
echo "== done $(date)"
