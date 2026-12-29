"""10-band equalizer for every source (own music, radio, AirPlay, Bluetooth).

The players write to "uwout"; with the equalizer on that is an ALSA loopback (resampled to 96 kHz by ALSA), CamillaDSP reads it,
runs ten peaking filters in 64-bit floating point and plays to the DAC. A pre-gain, worked out from the
real combined response of the filters, keeps every boost below 0 dBFS, so nothing clips.
Off = the players go straight to the DAC again, untouched (bit-perfect as before)."""
import base64, json, math, os, socket, threading, time
import system as S

BANDS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
Q = 1.41                                  # one octave per band
RATE = 96000
CAMILLA = "/usr/local/bin/camilladsp"
DATA = os.environ.get("UW_DATA", "/var/lib/uwaudio")
CONF = os.path.join(DATA, "dsp.yml")
INSTALL_ST = os.path.join(DATA, "dsp-install.json")
PRESETS = {
    "flat":   [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "bass":   [5, 4.5, 3.5, 1.5, 0, 0, 0, 0, 0, 0],
    "vocal":  [-2, -1.5, -1, 0, 1.5, 2.5, 3, 2, 0, -1],
    "treble": [0, 0, 0, 0, 0, 0, 1, 2.5, 4, 5],
    "loud":   [5, 4, 2.5, 0.5, -0.5, -1, 0, 1.5, 3, 3.5],     # quiet listening: fuller lows and highs
}
_lock = threading.Lock()


def cfg():
    c = dict(S.CFG.get("eq") or {})
    c.setdefault("enabled", False)
    c.setdefault("preset", "flat")
    c["balance"] = max(-6.0, min(6.0, round(float(c.get("balance") or 0) * 2) / 2))
    c["subsonic"] = bool(c.get("subsonic", False))
    c["limiter"] = bool(c.get("limiter", False))
    c["loudness"] = max(0, min(3, int(c.get("loudness") or 0)))       # 0 off, 1 gentle, 2 medium, 3 strong
    c["bass"] = max(-10, min(10, int(round(float(c.get("bass") or 0)))))      # tone controls, like an amplifier
    c["treble"] = max(-10, min(10, int(round(float(c.get("treble") or 0)))))
    c["tone_auto"] = bool(c.get("tone_auto", False))
    c["stereo"] = max(0, min(3, int(c.get("stereo") or 0)))                  # Stereo Boost 0 off, 1 light, 2 strong
    b = c.get("bands") or PRESETS["flat"]
    c["bands"] = [max(-12.0, min(12.0, round(float(x) * 2) / 2)) for x in (list(b) + [0] * 10)[:10]]
    return c


def installed():
    return S.DEMO or os.path.exists(CAMILLA)


def active():
    """The players are routed through the equalizer."""
    return bool(cfg()["enabled"]) and installed() and not S.DEMO


# ---------------------------------------------------------------- filter maths (RBJ peaking EQ)
def _peaking(f0, gain, fs=None, q=Q):
    fs = fs or S.dsp_rate()
    A = 10 ** (gain / 40)
    w = 2 * math.pi * f0 / fs
    al = math.sin(w) / (2 * q)
    b = [1 + al * A, -2 * math.cos(w), 1 - al * A]
    a = [1 + al / A, -2 * math.cos(w), 1 - al / A]
    return b, a


def _shelf(kind, f0, gain, fs=None, q=0.707):
    """RBJ low/high shelf – the same filter CamillaDSP builds for "Lowshelf"/"Highshelf" with this q."""
    fs = fs or S.dsp_rate()
    A = 10 ** (gain / 40)
    w = 2 * math.pi * f0 / fs
    c, al = math.cos(w), math.sin(w) / (2 * q)
    r = 2 * math.sqrt(A) * al
    if kind == "low":
        b = [A * ((A + 1) - (A - 1) * c + r), 2 * A * ((A - 1) - (A + 1) * c), A * ((A + 1) - (A - 1) * c - r)]
        a = [(A + 1) + (A - 1) * c + r, -2 * ((A - 1) + (A + 1) * c), (A + 1) + (A - 1) * c - r]
    else:
        b = [A * ((A + 1) + (A - 1) * c + r), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - r)]
        a = [(A + 1) - (A - 1) * c + r, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - r]
    return b, a


# ---------------------------------------------------------------- tone controls
TONE_BASS_F, TONE_TREB_F = 200, 4000      # wider, like the knobs of an amplifier (was 100 Hz / 10 kHz)
TONE_Q = 0.6


def vol_headroom(vol):
    """how far below full scale the volume already keeps the music (MPD's software volume curve).
    A boost fits into that room without turning the whole sound down – like on a real amplifier."""
    try:
        v = max(0, min(100, int(vol)))
    except (TypeError, ValueError):
        return 0.0
    if v <= 0:
        return 60.0
    g = (math.exp(v / 25.0) - 1) / (math.exp(4) - 1)
    return max(0.0, -20 * math.log10(g))


# ---------------------------------------------------------------- Stereo Boost
# The music is split into what both speakers share (mid: voice, bass, kick) and what differs between them
# (side: room, reverb, instruments spread out). The side part is raised – the stage gets wider and deeper –
# but only above ~200 Hz, so the bass stays centred and solid. A gentle lift around 3 kHz on the mid part
# brings voices and instruments forward, as if sitting closer to the speakers.
SB = {1: (3.0, 1.5), 2: (6.0, 2.5), 3: (2.0, 2.0)}       # level: (side boost dB, presence dB)
SB_LOW, SB_PRES, SB_PRES_Q = 200, 3000, 0.8
# level 3 "3D": crosstalk cancellation. Each ear also hears the far speaker, a moment later and duller
# (the head is in the way) – that ties the sound to the boxes. A late, dull, opposite copy is sent from each speaker
# to cancel it, again and again (recursive). Done on the side part only, so voices in the middle keep their tone.
# The delay is the extra way to the far ear: ~0.2 ms for speakers ~2 m apart, listened to from 2–3 m.
XTC_G, XTC_D_MS, XTC_HP, XTC_LP, XTC_N = 0.65, 0.20, 200, 3500, 2048


def _biq(kind, f0, fs, q=0.707):
    w = 2 * math.pi * f0 / fs
    al, c = math.sin(w) / (2 * q), math.cos(w)
    b = [(1 + c) / 2, -(1 + c), (1 + c) / 2] if kind == "hp" else [(1 - c) / 2, 1 - c, (1 - c) / 2]
    a0 = 1 + al
    return [x / a0 for x in b], [1.0, -2 * c / a0, (1 - al) / a0]


_XTC = {}


def xtc_ir(fs=None):
    """Impulse response of the side filter 1 / (1 − g·shadow·delay), worked out sample by sample."""
    fs = fs or S.dsp_rate()
    if fs in _XTC:
        return _XTC[fs]
    d = max(1, round(XTC_D_MS * fs / 1000))
    fl = [_biq("hp", XTC_HP, fs), _biq("lp", XTC_LP, fs)]
    st = [[0.0] * 4 for _ in fl]
    y = [0.0] * XTC_N
    for i in range(XTC_N):
        v = y[i - d] if i >= d else 0.0
        for k, (b, a) in enumerate(fl):
            x1, x2, y1, y2 = st[k]
            o = b[0] * v + b[1] * x1 + b[2] * x2 - a[1] * y1 - a[2] * y2
            st[k] = [v, x1, o, y1]
            v = o
        y[i] = (1.0 if i == 0 else 0.0) + XTC_G * v
    _XTC[fs] = [round(x, 9) for x in y]
    return _XTC[fs]


def _xtc_max_db(fs=None):
    fs = fs or S.dsp_rate()
    h, best = xtc_ir(fs), 0.0
    for i in range(200):
        f = 100 * (200 ** (i / 199))                 # 100 Hz … 20 kHz
        w = 2 * math.pi * f / fs
        re = sum(x * math.cos(w * n) for n, x in enumerate(h[:400]))
        im = sum(x * math.sin(w * n) for n, x in enumerate(h[:400]))
        best = max(best, math.hypot(re, im))
    return 20 * math.log10(best)


def sb_peak(level):
    """How much louder a peak can get: a sound only on one side grows by (1+k)/2, plus the presence lift."""
    if not level:
        return 0.0
    side, pres = SB[level]
    if level == 3:
        side += _xtc_max_db()
    k = 10 ** (side / 20)
    return max(side, 20 * math.log10((1 + k) / 2) + pres)     # opposite-phase parts grow by the full side boost


# ---------------------------------------------------------------- loudness
LOUD_MAX = {1: 4.0, 2: 7.0, 3: 10.0}        # bass boost at low volume, dB
LOUD_BASS_F, LOUD_TREB_F = 100, 10000
LOUD = {"vol": None, "get": None, "room": None}


def loud_gain(level, vol):
    """Like the loudness button of an old receiver: full boost at low volume, fading out towards high volume
    (ear sensitivity – Fletcher–Munson). Returns (bass dB, treble dB)."""
    if not level or vol is None or vol < 0:
        return 0.0, 0.0
    k = max(0.0, min(1.0, (80 - vol) / 60))          # 20 % or less: full, 80 % or more: none
    bass = round(LOUD_MAX[level] * k * 2) / 2
    return bass, round(bass * 0.4 * 2) / 2


def _mag_db(f, filters, fs=None):
    fs = fs or S.dsp_rate()
    w = 2 * math.pi * f / fs
    z1, z2 = complex(math.cos(-w), math.sin(-w)), complex(math.cos(-2 * w), math.sin(-2 * w))
    h = 1
    for b, a in filters:
        h *= (b[0] + b[1] * z1 + b[2] * z2) / (a[0] + a[1] * z1 + a[2] * z2)
    return 20 * math.log10(max(abs(h), 1e-9))


def preamp(bands, loud=(0.0, 0.0), tone=(0, 0)):
    """Minus the highest point of the combined curve (plus a small margin): no boost can clip."""
    fl = [_peaking(f, g) for f, g in zip(BANDS, bands) if abs(g) > 0.01]
    if tone[0]:
        fl.append(_shelf("low", TONE_BASS_F, tone[0], q=TONE_Q))
    if tone[1]:
        fl.append(_shelf("high", TONE_TREB_F, tone[1], q=TONE_Q))
    if loud[0] > 0:
        fl.append(_shelf("low", LOUD_BASS_F, loud[0]))
    if loud[1] > 0:
        fl.append(_shelf("high", LOUD_TREB_F, loud[1]))
    if not fl:
        return 0.0
    peak = max(_mag_db(20 * (1000 ** (i / 300)), fl) for i in range(301))       # 20 Hz … 20 kHz
    return -round(max(0.0, peak) + (0.3 if peak > 0 else 0), 1)


def camilla_conf(bands, card, balance=0.0, subsonic=False, limiter=False, loud=(0.0, 0.0), tone=(0, 0), room=0.0, stereo=0):
    full = round(preamp(bands, loud, tone) - sb_peak(stereo) - (0.3 if stereo else 0), 1)
    pre = min(0.0, round(full + room, 1))          # use the room the volume leaves before turning down
    if pre > full:
        limiter = True                             # …with a soft limiter just below 0 dBFS as a safety net
    filters = {"preamp": {"type": "Gain", "parameters": {"gain": pre, "inverted": False}}}
    names = ["preamp"]
    if tone[0]:
        filters["toneb"] = {"type": "Biquad", "parameters": {"type": "Lowshelf", "freq": TONE_BASS_F, "q": TONE_Q, "gain": tone[0]}}
        names.append("toneb")
    if tone[1]:
        filters["tonet"] = {"type": "Biquad", "parameters": {"type": "Highshelf", "freq": TONE_TREB_F, "q": TONE_Q, "gain": tone[1]}}
        names.append("tonet")
    if loud[0] > 0:
        filters["loudb"] = {"type": "Biquad", "parameters": {"type": "Lowshelf", "freq": LOUD_BASS_F, "q": 0.707, "gain": loud[0]}}
        names.append("loudb")
    if loud[1] > 0:
        filters["loudt"] = {"type": "Biquad", "parameters": {"type": "Highshelf", "freq": LOUD_TREB_F, "q": 0.707, "gain": loud[1]}}
        names.append("loudt")
    if subsonic:                                   # 4th order high-pass at 20 Hz: protects speakers from inaudible rumble
        for n in ("sub1", "sub2"):
            filters[n] = {"type": "Biquad", "parameters": {"type": "Highpass", "freq": 20, "q": 0.707}}
            names.append(n)
    for f, g in zip(BANDS, bands):
        if abs(g) > 0.01:
            n = f"eq{f}"
            filters[n] = {"type": "Biquad", "parameters": {"type": "Peaking", "freq": f, "q": Q, "gain": g}}
            names.append(n)
    pipeline = [{"type": "Filter", "channels": [0, 1], "names": names}]
    mixers = {}
    if stereo:                                     # Stereo Boost – into mid/side, shape, back to left/right
        side, pres = SB[stereo]
        h = -6.0206                                # ×0.5
        mixers["to_ms"] = {"channels": {"in": 2, "out": 2}, "mapping": [
            {"dest": 0, "sources": [{"channel": 0, "gain": h, "inverted": False}, {"channel": 1, "gain": h, "inverted": False}]},
            {"dest": 1, "sources": [{"channel": 0, "gain": h, "inverted": False}, {"channel": 1, "gain": h, "inverted": True}]}]}
        mixers["from_ms"] = {"channels": {"in": 2, "out": 2}, "mapping": [
            {"dest": 0, "sources": [{"channel": 0, "gain": 0, "inverted": False}, {"channel": 1, "gain": 0, "inverted": False}]},
            {"dest": 1, "sources": [{"channel": 0, "gain": 0, "inverted": False}, {"channel": 1, "gain": 0, "inverted": True}]}]}
        filters["sb_side"] = {"type": "Gain", "parameters": {"gain": side, "inverted": False}}
        filters["sb_low"] = {"type": "Biquad", "parameters": {"type": "Lowshelf", "freq": SB_LOW, "q": 0.707, "gain": -side}}
        filters["sb_pres"] = {"type": "Biquad", "parameters": {"type": "Peaking", "freq": SB_PRES, "q": SB_PRES_Q, "gain": pres}}
        sn = ["sb_side", "sb_low"]
        if stereo == 3:
            filters["sb_xtc"] = {"type": "Conv", "parameters": {"type": "Values", "values": xtc_ir()}}
            sn.append("sb_xtc")
        pipeline += [{"type": "Mixer", "name": "to_ms"},
                     {"type": "Filter", "channels": [1], "names": sn},
                     {"type": "Filter", "channels": [0], "names": ["sb_pres"]},
                     {"type": "Mixer", "name": "from_ms"}]
    if balance:                                    # only the louder side is turned down: balance can never clip
        ch = 0 if balance > 0 else 1               # + = towards the right speaker
        filters["bal"] = {"type": "Gain", "parameters": {"gain": -abs(balance), "inverted": False}}
        pipeline.append({"type": "Filter", "channels": [ch], "names": ["bal"]})
    if limiter:                                    # last in the chain: soft limiter just below 0 dBFS
        filters["lim"] = {"type": "Limiter", "parameters": {"clip_limit": -0.5, "soft_clip": True}}
        pipeline.append({"type": "Filter", "channels": [0, 1], "names": ["lim"]})
    return {
        "devices": {
            "samplerate": S.dsp_rate(), "chunksize": 1024, "enable_rate_adjust": True,
            "capture": {"type": "Alsa", "channels": 2, "device": "hw:Loopback,1,0", "format": "S32LE"},
            "playback": {"type": "Alsa", "channels": 2, "device": card, "format": "S32LE"},
        },
        "filters": filters,
        **({"mixers": mixers} if mixers else {}),
        "pipeline": pipeline,
    }


# ---------------------------------------------------------------- talking to the running CamillaDSP
def _ws_send(obj, timeout=3):
    """Minimal websocket client (one text message, one reply) for CamillaDSP's control port."""
    s = socket.create_connection(("127.0.0.1", 1234), timeout=timeout)
    try:
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:1234\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = s.recv(1024)
            if not d:
                raise OSError("no handshake")
            buf += d
        data = json.dumps(obj).encode()
        hdr = bytearray([0x81])
        n = len(data)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + n.to_bytes(2, "big")
        else:
            hdr += bytes([0x80 | 127]) + n.to_bytes(8, "big")
        mask = os.urandom(4)
        s.sendall(bytes(hdr) + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(data)))
        s.recv(4096)
    finally:
        s.close()


def _service(cmd):
    return S.run("systemctl", cmd, "uwaudio-dsp", timeout=20)


def apply(live=True):
    """Write the filter set; when CamillaDSP runs, swap it in on the fly (no gap in the music)."""
    c = cfg()
    if S.DEMO:
        return
    card, _ = S.alsa_device()
    vol = LOUD["get"]() if LOUD["get"] else None
    LOUD["vol"] = vol
    LOUD["room"] = round(min(vol_headroom(vol), 30.0)) if vol is not None else 0.0
    conf = camilla_conf(c["bands"], card, c["balance"], c["subsonic"], c["limiter"], loud_gain(c["loudness"], vol), (c["bass"], c["treble"]), LOUD["room"], c["stereo"])
    os.makedirs(DATA, exist_ok=True)
    tmp = f"{CONF}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w") as f:
        json.dump(conf, f, indent=1)                 # JSON is valid YAML
    os.replace(tmp, CONF)
    if live:
        try:
            _ws_send({"SetConfigJson": json.dumps(conf)})
        except OSError:
            pass


def _mpd_state():
    import sources as SRC
    try:
        with SRC.mpd() as m:
            st = m.dict("status")
            cur = m.dict("currentsong")
        return {"state": st.get("state"), "song": st.get("song"), "elapsed": float(st.get("elapsed") or 0),
                "stream": cur.get("file", "").startswith(("http://", "https://"))}
    except Exception:
        return {}


def _mpd_quiet(SRC):
    """While the turntable plays: MPD comes back from its restart paused and without its outputs (MPD would
    otherwise resume a paused radio by itself, and the player would jump to the radio)."""
    for _ in range(40):
        try:
            with SRC.mpd() as m:
                if m.dict("status").get("state") == "play":
                    m.cmd("pause", 1)
                for i in SRC._alsa_outputs(m):
                    m.cmd("disableoutput", i)
            SRC.MPD_OFF["on"] = True
            return
        except Exception:                      # noqa: BLE001
            time.sleep(0.25)


def _mpd_resume(was):
    """MPD was restarted: play on where it was (same track, same second; a radio simply starts again)."""
    import sources as SRC
    if was.get("state") != "play" or was.get("song") is None:
        return
    for _ in range(40):
        try:
            with SRC.mpd() as m:
                m.cmd("play", int(was["song"]))
                if not was.get("stream") and was.get("elapsed", 0) > 1:
                    m.cmd("seekcur", round(was["elapsed"], 1))
            return
        except Exception:
            time.sleep(0.25)


_route_lock = threading.Lock()


def route(on):
    """one change of the sound path at a time. Switching the equalizer on while the status page was being
    asked for started a second, overlapping change: MPD was restarted twice, the second one no longer knew the
    turntable was playing and resumed the paused album – the player jumped to the music and the EQ stayed off."""
    _busy["on"] = True
    try:
        with _route_lock:
            _route(on)
    finally:
        _busy["on"] = False


def _route(on):
    """Send the sound through the equalizer (on) or straight to the DAC (off). MPD reads the ALSA settings only
    when it starts, so it is restarted and then plays on from the same point (a gap of about a second)."""
    if S.DEMO:
        return
    import sources as SRC
    if not _routed_names():
        S.write_player_configs()               # first time: every player gets "uwout"
    if on:
        apply(live=False)
        S.run("modprobe", "snd-aloop")
    was = _mpd_state()
    L = getattr(SRC, "LINE", None)
    line_on = bool(L and getattr(L, "kind", None) and not L.paused) or getattr(SRC, "ACTIVE", {}).get("src") == "line"
    if line_on and not getattr(L, "kind", None):
        line_on = False                        # the turntable is chosen but its player is not running: nothing to restart
    phono = getattr(SRC, "ACTIVE", {}).get("src") == "line"
    S.run("systemctl", "stop", "mpd")          # lets go of the DAC / the loopback
    if line_on:
        L.stop(quiet=True)                     # the turntable lets go too – else CamillaDSP finds the DAC busy
    S.write_uwout(on)
    _service("restart" if on else "stop")      # CamillaDSP takes the DAC (on) or lets it go (off)
    if on:
        time.sleep(0.4)
    S.run("systemctl", "start", "mpd")
    if line_on or phono:
        _mpd_quiet(SRC)                        # a paused radio / album must not start playing by itself
    else:
        _mpd_resume(was)
    # a phone / app streaming right now gets its new path too (a short gap, the stream goes on)
    st = getattr(SRC, "STATE", {}) or {}
    if st.get("state") == "play":
        unit = {"bluetooth": "bluealsa-aplay", "airplay": "shairport-sync"}.get(st.get("source"))
        if unit:
            S.run("systemctl", "restart", unit)
    # the turntable / AUX input keeps its player open – start it again on the new path, or it went silent
    try:
        if line_on:
            kind = L.kind
            L.resume = True                    # the same record goes on: keep its title and cover
            L.start(kind)
    except Exception as e:                     # noqa: BLE001
        print("eq route: line-in restart failed:", e, flush=True)
    # the other players read the new path the next time they start a stream; restart the idle ones now
    for unit, key in (("shairport-sync", "airplay"), ("bluealsa-aplay", "bluetooth")):
        if st.get("source") != key and (S.CFG.get("services") or {}).get(key, True):
            S.run("systemctl", "restart", unit)


# ---------------------------------------------------------------- install (first time only)
def install_state():
    try:
        return json.load(open(INSTALL_ST))
    except (OSError, ValueError):
        return {}


def start_install():
    if S.DEMO or install_state().get("state") == "running":
        return
    with open(INSTALL_ST, "w") as f:
        json.dump({"state": "running", "t": int(time.time())}, f)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "dspsetup.sh")
    S.run("systemd-run", "--no-block", "--collect", f"--unit=uwaudio-dspsetup-{int(time.time())}", "/bin/bash", script, DATA, timeout=15)


def status():
    c = cfg()
    st = install_state()
    if st.get("state") == "running" and time.time() - st.get("t", 0) > 900:
        st = {"state": "error", "msg": "the installation took too long"}
    if c["enabled"] and installed() and st.get("state") != "done" and not S.DEMO:
        st = {"state": "done"}
    # finished installing while the equalizer was switched on: route the players through it now
    if c["enabled"] and installed() and not S.DEMO and not _busy["on"] and not _route_lock.locked() and not _routed():
        _busy["on"] = True
        threading.Thread(target=_route_once, daemon=True).start()
    return {"enabled": c["enabled"], "preset": c["preset"], "bands": c["bands"], "freqs": BANDS,
            "preamp": round(preamp(c["bands"], (0.0, 0.0), (c["bass"], c["treble"])) - sb_peak(c["stereo"]) - (0.3 if c["stereo"] else 0), 1), "bass": c["bass"], "treble": c["treble"], "balance": c["balance"], "subsonic": c["subsonic"], "limiter": c["limiter"], "loudness": c["loudness"], "stereo": c["stereo"], "loud_now": list(loud_gain(c["loudness"], LOUD["vol"])), "installed": installed(), "install": st,
            "presets": PRESETS}


_busy = {"on": False}


def _route_once():
    route(True)


def _routed_names():
    try:
        return 'device "uwout"' in open("/etc/mpd.conf").read()
    except OSError:
        return False


def _routed():
    """The equalizer is in the sound path right now."""
    try:
        return _routed_names() and "hw:Loopback,0,0" in open("/etc/asound.conf").read()
    except OSError:
        return False


def save(patch):
    with _lock:
        c = cfg()
        was = c["enabled"]
        if "preset" in patch and patch["preset"] in PRESETS:
            c["preset"] = patch["preset"]
            c["bands"] = list(PRESETS[patch["preset"]])
        if "bands" in patch:
            c["bands"] = [max(-12.0, min(12.0, round(float(x) * 2) / 2)) for x in (list(patch["bands"]) + [0] * 10)[:10]]
            c["preset"] = patch.get("preset") or next((k for k, v in PRESETS.items() if v == c["bands"]), "custom")
        if "balance" in patch:
            c["balance"] = max(-6.0, min(6.0, round(float(patch["balance"]) * 2) / 2))
        for k in ("subsonic", "limiter"):
            if k in patch:
                c[k] = bool(patch[k])
        if "stereo" in patch:                            # Stereo Boost runs in the sound processor too
            c["stereo"] = max(0, min(3, int(patch["stereo"] or 0)))
            if c["stereo"] and "enabled" not in patch:
                patch["enabled"] = True
        if "loudness" in patch:
            c["loudness"] = max(0, min(3, int(patch["loudness"] or 0)))
            if c["loudness"] and "enabled" not in patch:
                patch["enabled"] = True                  # loudness runs in the equalizer
        # bass / treble. Turning one away from 0 switches the sound processor on by itself; when both are
        # back at 0 (and nothing else of the equalizer is in use) it switches off again: untouched, bit-perfect sound
        if "bass" in patch or "treble" in patch:
            for k in ("bass", "treble"):
                if k in patch:
                    c[k] = max(-10, min(10, int(round(float(patch[k] or 0)))))
            if "enabled" not in patch:
                if (c["bass"] or c["treble"]) and not c["enabled"]:
                    patch["enabled"] = True
                    c["tone_auto"] = True
                elif not (c["bass"] or c["treble"]) and c["enabled"] and c["tone_auto"]:
                    if not any(abs(x) > 0.01 for x in c["bands"]) and not c["loudness"] and not c["balance"] and not c["subsonic"] and not c["limiter"] and not c["stereo"]:
                        patch["enabled"] = False
                    c["tone_auto"] = False
        if "enabled" in patch:
            c["enabled"] = bool(patch["enabled"])
            if "bass" not in patch and "treble" not in patch:
                c["tone_auto"] = False               # switched by hand: stays as the user set it
        S.update_config({"eq": c})
        if c["enabled"] and not installed():
            start_install()
        elif c["enabled"] != was:
            _busy["on"] = True                   # the status asked for right after must not start a second change
            threading.Thread(target=route, args=(c["enabled"],), daemon=True).start()
        elif c["enabled"]:
            threading.Thread(target=apply, daemon=True).start()
    return status()


def boot():
    """At start-up: equalizer on -> make sure CamillaDSP runs with the saved curve; off -> make sure it does not hold the DAC."""
    if S.DEMO or not installed():
        return
    if active():
        apply(live=False)
        S.run("modprobe", "snd-aloop")
        S.write_uwout(True)
        _service("start")
    else:
        S.write_uwout(False)
        _service("stop")


def loud_watch(get_volume):
    """follow the volume – when loudness is on, re-shape the curve (live, no gap) as the volume changes."""
    LOUD["get"] = get_volume
    last = 0.0
    while True:
        time.sleep(.4)
        try:
            c = cfg()
            boost = c["bass"] > 0 or c["treble"] > 0 or any(x > 0 for x in c["bands"]) or c["stereo"] > 0
            if not ((c["loudness"] or boost) and active()):
                continue
            v = get_volume()
            if v is None or v < 0:
                continue
            old = LOUD["vol"]
            room_changed = boost and round(min(vol_headroom(v), 30.0)) != LOUD.get("room")
            if old is None or room_changed or loud_gain(c["loudness"], v) != loud_gain(c["loudness"], old):
                if time.time() - last > .25:
                    last = time.time()
                    with _lock:
                        apply()
        except Exception:
            pass
