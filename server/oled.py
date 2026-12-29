"""Small OLED screen (2.42" / 1.3" / 0.96", 128×64, I2C) beside the touch screen.

Shows what plays (title, artist, time, quality) with a spectrum or VU animation, the volume while the knob
turns, and its own screensaver (clock, date, weather) that wanders a little so the OLED does not burn in.

Hardware: SSD1309 / SSD1306 / SH1106 on I2C-1 (SDA GPIO 2 = pin 3, SCL GPIO 3 = pin 5), address 0x3C or 0x3D.
The bus is shared with a DAC HAT (DAC2 HD …): only the two OLED addresses are ever touched, never a scan.
The spectrum comes from an extra MPD "fifo" output (own music, radio, Tidal/Qobuz); other sources get a
gentle made-up animation."""
import array, fcntl, math, os, random, threading, time
import system as S
import sources as SRC

try:
    import numpy as _np                               # much faster spectrum when it is there
except ImportError:
    _np = None

W, H = 128, 64
I2C_DEV = "/dev/i2c-1"
I2C_SLAVE = 0x0703
ADDRS = (0x3C, 0x3D)
MARK_A, MARK_B = "# >>> oneos-oled >>>", "# <<< oneos-oled <<<"
BAUD = "dtparam=i2c_arm_baudrate=400000"
VIS_A, VIS_B = "# >>> uwaudio vis >>>", "# <<< uwaudio vis <<<"
HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "..", "web", "fonts")

DEFAULTS = {"enabled": None, "type": "auto", "rotate": False, "brightness": 60, "anim": "spectrum",
            "layout": "classic", "saver_style": "clock_weather", "delay": 0.4,
            "album": True, "time": "both", "quality": True, "scroll": "normal",
            "saver": True, "saver_date": True, "saver_weather": True, "shift": True,
            "night": "off", "night_from": "23:00", "night_to": "07:00"}
_st = {"demo_until": 0, "demo": None, "found": None, "addr": None, "err": "", "saver": False, "test_until": 0, "frame": None, "last_vol": None,
       "vol_t": 0, "last_play": time.time()}
_weather_fn = [lambda: None]


def _qname(st):
    """HI-RES, or what the file is (FLAC, WAV …); CD only for a real disc."""
    first = (st.get("fmt") or "").split("·")[0].strip()[:10]
    if st.get("q") == "cd":
        return {"M4A": "ALAC", "AIF": "AIFF"}.get(first, first if first.isalpha() else "FLAC")
    return {"hires": "HI-RES", "disc": "CD"}.get(st.get("q"), "") or first


def cfg():
    c = S.CFG.setdefault("oled", {})
    for k, v in DEFAULTS.items():
        c.setdefault(k, v)
    return c


# ---------------------------------------------------------------- I2C driver
class Panel:
    def __init__(self):
        self.fd, self.kind, self.addr, self.sent = None, None, None, [None] * 8
        self.contrast, self.on = None, None

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
        self.fd, self.sent, self.contrast, self.on = None, [None] * 8, None, None

    def _cmd(self, *b):
        os.write(self.fd, bytes((0x00,) + b))

    def open(self, addr, kind, rotate):
        self.close()
        self.fd = os.open(I2C_DEV, os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, addr)
        self.addr, self.kind = addr, kind
        seg, com = (0xA0, 0xC0) if rotate else (0xA1, 0xC8)
        self._cmd(0xAE, 0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40)
        if kind != "sh1106":
            self._cmd(0x8D, 0x14, 0x20, 0x00)          # charge pump (SSD1306; ignored by SSD1309), horizontal mode
        else:
            self._cmd(0xAD, 0x8B)                      # SH1106 DC-DC on
        self._cmd(seg, com, 0xDA, 0x12, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6, 0x2E)
        self.rotate = rotate

    def power(self, on):
        if self.on != on:
            self._cmd(0xAF if on else 0xAE)
            self.on = on

    def set_contrast(self, v):
        if self.contrast != v:
            self._cmd(0x81, max(0, min(255, v)))
            self.contrast = v

    def show(self, pages):
        changed = [p for p in range(8) if pages[p] != self.sent[p]]
        if not changed:
            return
        if self.kind == "sh1106":
            for p in changed:                          # SH1106 only knows page addressing
                self._cmd(0xB0 + p, 0x02, 0x10)
                os.write(self.fd, b"\x40" + pages[p])
        else:
            # one window from the first to the last changed page, sent in a single I2C transfer
            a, b = changed[0], changed[-1]
            self._cmd(0x21, 0, 127, 0x22, a, b)
            os.write(self.fd, b"\x40" + b"".join(pages[a:b + 1]))
        for p in changed:
            self.sent[p] = pages[p]


def _probe():
    """Is an OLED answering on 0x3C / 0x3D? A harmless NOP write, nothing else on the bus is touched."""
    if S.DEMO:
        return None
    if not os.path.exists(I2C_DEV):
        S.run("modprobe", "i2c-dev")
        time.sleep(.3)
    if not os.path.exists(I2C_DEV):
        return None
    for a in ADDRS:
        fd = None
        try:
            fd = os.open(I2C_DEV, os.O_RDWR)
            fcntl.ioctl(fd, I2C_SLAVE, a)
            os.write(fd, b"\x00\xE3")
            return a
        except OSError:
            pass
        finally:
            if fd is not None:
                os.close(fd)
    return None


def _pages(im):
    """1-bit 128×64 image → 8 pages of 128 bytes (bit 0 = top row of the page). Done by PIL, not in Python loops."""
    from PIL import Image
    r = Image.Transpose.ROTATE_270
    return [im.crop((0, p * 8, W, p * 8 + 8)).transpose(r).tobytes() for p in range(8)]


# ---------------------------------------------------------------- spectrum from MPD
class Vis:
    RATE = 22050
    N = 512

    def __init__(self):
        self.buf = array.array("h", bytes(self.N * 4))
        self.t = 0
        import collections
        self.hist = collections.deque()
        self.path = os.path.join(SRC.DATA, "mpd", "vis.fifo")
        # 16 bands, log-spaced 50 Hz … 10 kHz, as FFT bin ranges (each at least one bin wide)
        hz = self.RATE / self.N
        edges, last = [], 1
        for i in range(17):
            k = max(last + (1 if i else 0), round(50 * (10000 / 50) ** (i / 16) / hz))
            edges.append(k); last = k
        self.edges = edges
        self.win = [0.5 - 0.5 * math.cos(2 * math.pi * i / (self.N - 1)) for i in range(self.N)]
        self.npwin = _np.array(self.win, dtype=_np.float32) if _np else None
        n, bits = self.N, self.N.bit_length() - 1
        self.rev = [int(format(i, f"0{bits}b")[::-1], 2) for i in range(n)]
        self.tw = [complex(math.cos(-2 * math.pi * k / n), math.sin(-2 * math.pi * k / n)) for k in range(n // 2)]
        threading.Thread(target=self._read, daemon=True, name="oled-vis").start()
        threading.Thread(target=self._read_tap, daemon=True, name="oled-vis-tap").start()
        threading.Thread(target=self._read_bt, daemon=True, name="oled-vis-bt").start()

    def _read(self):
        while True:
            try:
                if not os.path.exists(self.path):
                    time.sleep(3); continue
                fd = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
                need = self.N * 4
                pend = b""
                while True:
                    try:
                        chunk = os.read(fd, 8192)
                    except BlockingIOError:
                        time.sleep(.02); continue
                    if not chunk:
                        time.sleep(.05); continue
                    pend = (pend + chunk)[-need:]
                    if len(pend) == need:
                        now = time.time()
                        self.hist.append((now, pend))
                        while self.hist and now - self.hist[0][0] > 1.5:
                            self.hist.popleft()
                        self.t = self.t_fifo = now
            except OSError:
                time.sleep(3)

    def _push(self, pend, t=None):
        now = time.time()
        self.hist.append((now if t is None else t, pend))
        while self.hist and now - self.hist[0][0] > 1.5:
            self.hist.popleft()
        self.t = now

    @staticmethod
    def _hw_params():
        """Format of the stream that is playing right now: the DAC's (or with the equalizer the loopback's)
        open playback stream, as the kernel reports it. -> (format, channels, rate) or None"""
        import glob
        for f in sorted(glob.glob("/proc/asound/card*/pcm*p/sub*/hw_params")):
            try:
                txt = open(f).read()
            except OSError:
                continue
            if txt.startswith("closed"):
                continue
            kv = dict((l.split(":", 1)[0].strip(), l.split(":", 1)[1].strip()) for l in txt.splitlines() if ":" in l)
            try:
                return kv.get("format", ""), int(kv.get("channels", "2")), int(kv.get("rate", "44100").split()[0])
            except ValueError:
                continue
        return None

    def _read_tap(self):
        """the copy of every player's sound (tools/vistap.py) arrives here over UDP in the format the
        player sends (16/24/32 bit, any rate); it is turned into the 22 kHz / 16 bit stereo the spectrum works with."""
        import socket
        if not _np:
            return
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sk.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            sk.bind(("127.0.0.1", 5599))
        except OSError:
            return
        need = self.N * 4
        pend, fmt, fmt_t = b"", None, 0.0
        while True:
            try:
                data, addr = sk.recvfrom(65536)
                now = time.time()
                if now - fmt_t > 1.0 or fmt is None:
                    fmt, fmt_t = self._hw_params(), now
                if not fmt:
                    continue
                f, ch, rate = fmt
                b = _np.frombuffer(data, dtype=_np.uint8)
                if f == "S16_LE":
                    x = b[: len(b) // 2 * 2].view("<i2").astype(_np.int32)
                elif f in ("S32_LE", "S24_LE"):
                    x = b[: len(b) // 4 * 4].view("<i4")
                    x = ((x << 8 >> 8) / 256.0) if f == "S24_LE" else x / 65536.0     # keep the fine detail (float)
                elif f == "S24_3LE":
                    t = b[: len(b) // 3 * 3].reshape(-1, 3).astype(_np.int32)
                    x = (((t[:, 0] | (t[:, 1] << 8) | (t[:, 2] << 16)) << 8 >> 8)) / 256.0
                else:
                    continue                                      # DSD and other odd formats: no spectrum
                ch = max(1, ch)
                x = x[: len(x) // ch * ch].reshape(-1, ch)
                # more than one player can have the tap open at once (AirPlay 2 keeps a second stream that
                # only plays silence, a paused player…) – their packets came in between the music's and the
                # spectrum kept dropping to nothing. Pure silence from one sender is ignored while another sends sound.
                rms = float(_np.sqrt(_np.mean(_np.square(x[::4].astype(_np.float64))))) if len(x) else 0.0
                # the tap hears the sound after the volume – at a low software volume (an amplifier HAT turned
                # down to a few %) the music is only a few steps above zero. Keep a slow measure of how loud it is and
                # lift it to a normal level for the spectrum, so the bars no longer depend on the volume setting
                rr = getattr(self, "tap_rms", 0.0)
                rr = rms if rms > rr else rr * .997
                self.tap_rms = rr
                loud = len(x) and rms > max(.4, rr * .02)      # silence relative to the music (dither pieces included)
                act = getattr(self, "tap_act", None)
                if act is None:
                    act = self.tap_act = {}
                if loud:
                    act[addr] = now
                elif any(now - t < 2.0 for t in act.values()):
                    # AirPlay 2 also puts pieces of pure digital silence into the stream it writes (filling
                    # its buffer; you don't hear them) – inside music they are skipped, so the bars don't drop to
                    # nothing; a real pause or the end of a song still shows after two seconds
                    continue
                if len(act) > 8:
                    for a in [a for a, t in act.items() if now - t > 5]:
                        act.pop(a, None)
                # AirPlay 2 hands over its sound in bursts (about a second at once, then nothing): give every
                # piece the time it will really play at (one after the other at the stream's own rate), so the
                # spectrum moves smoothly instead of standing still and then jumping
                dur = len(x) / float(rate or 44100)
                tc = getattr(self, "tap_clock", 0.0)
                tc = now + dur if tc < now or tc - now > 2.5 else tc + dur
                self.tap_clock = tc
                x = x[:, :2] if ch >= 2 else _np.repeat(x, 2, axis=1)
                g = max(1.0, min(2000.0, 3000.0 / rr)) if rr > 1.0 else 1.0   # bring the music to about -20 dB (not the hiss of silence)
                self.tap_gain_db = 20 * math.log10(g)
                x = x * g
                step = max(1, round(rate / self.RATE))
                if step > 1:
                    x = x[: len(x) // step * step].reshape(-1, step, 2).mean(axis=1)
                pcm = _np.clip(x, -32768, 32767).astype("<i2").tobytes()
                self.ring = (getattr(self, "ring", b"") + pcm)[-(2205 * 4):]     # the newest 0.1 s, for the needles
                pend = (pend + pcm)[-need:]
                # while MPD's own copy (before the volume) is coming, the tap's copy (after the software
                # volume) must not be mixed in – at low volume it pulled the VU needles down to nothing
                if len(pend) == need and time.time() - getattr(self, "t_fifo", 0) > .5 and not self.bt_fresh():
                    self._push(pend, tc - dur)
            except Exception:
                time.sleep(.01)

    def _read_bt(self):
        """Bluetooth – tools/bttap (loaded into bluealsa-aplay) sends a copy of the sound here, with its format and
        how long it takes until it is heard. Cut into pieces of 23 ms, each filed under the time it really plays."""
        import socket
        import struct
        if not _np:
            return
        sk = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        try:
            sk.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            sk.bind("\0uwaudio-bttap")
        except OSError as e:
            print("bluetooth tap:", e)
            return
        n, pend, rr = self.N, _np.zeros((0, 2), _np.float32), 0.0
        while True:
            try:
                d = sk.recv(65536)
                now = time.time()
                if len(d) < 24 or d[:4] != b"UWB1":
                    continue
                fmt, ch, rate, delay = struct.unpack("<iIIi", d[4:20])
                kind = {2: ("<i2", 1.0), 6: ("<i4", 0), 10: ("<i4", 1 / 65536.0)}.get(fmt)      # S16 / S24 / S32 LE
                if not kind or not 1 <= ch <= 8 or not 8000 <= rate <= 192000:
                    continue
                x = _np.frombuffer(d[20:20 + (len(d) - 20) // 4 * 4], dtype=kind[0])
                x = ((x << 8 >> 8) / 256.0) if fmt == 6 else x * kind[1]
                x = x[: len(x) // ch * ch].reshape(-1, ch).astype(_np.float32)
                x = x[:, :2] if ch >= 2 else _np.repeat(x, 2, axis=1)
                if now - getattr(self, "t_bt", 0) > .5:
                    pend = pend[:0]
                self.t_bt = now
                rms = float(_np.sqrt(_np.mean(_np.square(x)))) if len(x) else 0.0
                rr = rms if rms > rr else rr * .997
                step = max(1, round(rate / self.RATE))
                x = x[: len(x) // step * step].reshape(-1, step, 2).mean(axis=1)
                pend = _np.concatenate((pend, x))
                end = now + max(0, min(delay, rate * 2)) / rate - float((S.CFG.get("clock") or {}).get("vu_delay", .3))
                g = max(1.0, min(2000.0, 3000.0 / rr)) if rr > 1.0 else 1.0      # quiet phones: brought up to a normal level
                self.bt_gain_db = 20 * math.log10(g)
                k = len(pend) // n
                left = len(pend) - k * n
                for i in range(k):
                    pcm = _np.clip(pend[i * n:(i + 1) * n] * g, -32768, 32767).astype("<i2").tobytes()
                    self._push(pcm, end - (left + (k - 1 - i) * n) * step / rate)
                pend = pend[k * n:]
            except Exception:
                time.sleep(.01)

    def bt_fresh(self, sec=.7):
        return time.time() - getattr(self, "t_bt", 0) < sec

    def levels_bt(self, delay):
        """Loudness (dB) of what Bluetooth plays now: the last 0.1 s, like a real meter."""
        want = time.time() - delay
        p = [x for t, x in list(self.hist) if t <= want][-4:]
        if not _np or not p:
            return self.levels()
        st = _np.frombuffer(b"".join(p), dtype="<i2").astype(_np.float64).reshape(-1, 2)
        e = (st * st).mean(axis=0)
        f = lambda v: round(20 * math.log10(math.sqrt(v) / 32768 + 1e-7) - getattr(self, "bt_gain_db", 0.0), 1)
        return f(e[0]), f(e[1])

    def fresh(self):
        # also while sound that came in a burst is still "playing" (paced by tap_clock)
        now = time.time()
        return now - self.t < .5 or getattr(self, "tap_clock", 0.0) > now - .3

    def pick(self, delay):
        """The audio that is coming out of the speakers now: MPD hands it to the fifo a little before
        the DAC plays it (the sound card's buffer), so look back by that much."""
        want = time.time() - delay
        best = None
        for t, data in self.hist:
            if t <= want:
                best = data
            else:
                break
        if best is None and self.hist:
            best = self.hist[0][1]
        if best:
            self.buf = array.array("h", best)

    def _fft(self, x):
        n = self.N
        a = [complex(x[self.rev[i]], 0) for i in range(n)]
        size = 2
        while size <= n:
            half, step = size // 2, n // size
            tw = self.tw[::step][:half]
            for start in range(0, n, size):
                for k in range(half):
                    i, j = start + k, start + k + half
                    t = a[j] * tw[k]
                    a[j] = a[i] - t
                    a[i] = a[i] + t
            size *= 2
        return a

    def spectrum(self):
        return [max(0.0, min(1.0, (db + 20) / 52)) for db in self.spectrum_db()]

    def spectrum_db(self):
        """The 16 bands as plain dB numbers (not squeezed into 0…1): the big-screen spectrum scales them itself."""
        b, w = self.buf, self.win
        if _np:
            st = _np.frombuffer(b.tobytes(), dtype="<i2").astype(_np.float32).reshape(-1, 2)
            X = _np.fft.rfft(st.mean(axis=1) * self.npwin / 32768)
        else:
            mono = [(b[2 * i] + b[2 * i + 1]) * .5 * w[i] / 32768 for i in range(self.N)]
            X = self._fft(mono)
        out = []
        for i in range(16):
            lo, hi = self.edges[i], self.edges[i + 1]
            p = sum(abs(X[k]) ** 2 for k in range(lo, hi)) / (hi - lo)
            out.append(10 * math.log10(p + 1e-9) + i * 1.2)      # music is quieter up high: lift the treble a little
        return out

    def levels_tap(self):
        """AirPlay / Bluetooth (the tap): loudness of the newest 0.1 s that arrived. Their sound comes in bursts,
        so a single 23 ms piece picked by time gave jumpy readings; a 0.1 s average reads like a real VU meter."""
        rb = getattr(self, "ring", b"")
        if not _np or len(rb) < 400 or getattr(self, "tap_clock", 0.0) - time.time() > .25:
            return self.levels()          # a burst arrived ahead of time – measure the piece playing now
        st = _np.frombuffer(rb, dtype="<i2").astype(_np.float64).reshape(-1, 2)
        e = (st * st).mean(axis=0)
        gdb = getattr(self, "tap_gain_db", 0.0)
        f = lambda v: round(20 * math.log10(math.sqrt(v) / 32768 + 1e-7) - gdb, 1)
        return f(e[0]), f(e[1])

    def levels(self):
        """Loudness of the left and right channel right now, in dB below full scale (RMS)."""
        l = r = 0.0
        b = self.buf
        n = len(b) // 2
        for i in range(0, n * 2, 2):
            l += b[i] * b[i]
            r += b[i + 1] * b[i + 1]
        gdb = 0.0 if time.time() - getattr(self, "t_fifo", 0) < .5 else getattr(self, "tap_gain_db", 0.0)
        f = lambda e: round(20 * math.log10(math.sqrt(e / max(1, n)) / 32768 + 1e-7) - gdb, 1)   # the real level again
        return f(l), f(r)

    def wave(self, points=128):
        """A steady picture of the waveform for the oscilloscope: starts at a rising zero crossing, left and right as -127…127."""
        b, n = self.buf, self.N
        start = 0
        for i in range(0, n // 3):                       # trigger on the mono signal
            a, c = b[2 * i] + b[2 * i + 1], b[2 * i + 2] + b[2 * i + 3]
            if a < 0 <= c:
                start = i; break
        span = n - start if n - start < 2 * points else 2 * points
        step = max(1, span // points)
        l, r = [], []
        for k in range(points):
            j = min(n - 1, start + k * step)
            l.append(max(-127, min(127, b[2 * j] // 256))); r.append(max(-127, min(127, b[2 * j + 1] // 256)))
        return l, r

    def vu(self):
        l = r = 0.0
        for i in range(0, self.N * 2, 4):
            l += self.buf[i] * self.buf[i]
            r += self.buf[i + 1] * self.buf[i + 1]
        n = self.N / 2
        f = lambda e: max(0.0, min(1.0, (20 * math.log10(math.sqrt(e / n) / 32768 + 1e-6) + 48) / 48))
        return f(l), f(r)


_VIS = [None]


def get_vis():
    """The one reader of MPD's sound for the OLED spectrum and the VU meters on the big screen."""
    if _VIS[0] is None:
        _VIS[0] = Vis()
    return _VIS[0]


def want_vis():
    if S.vis_tap_on():
        return False                     # the tap hands over every player's sound: MPD's own copy is not needed
    # always on. It used to follow the player look / VU / OLED settings, and every change added or removed
    # MPD's extra output – MPD restarted and the music (radio) went silent, e.g. when swiping past the spectrum look
    return True


def sync_vis():
    """The extra MPD output exists exactly when something shows the music (OLED or VU meters)."""
    mpd_output(want_vis())


def mpd_output(on):
    """Add / remove the MPD fifo output the spectrum is read from (MPD restarts, playback pauses a moment)."""
    if S.DEMO:
        return
    path = os.path.join(SRC.DATA, "mpd", "vis.fifo")
    try:
        txt = open("/etc/mpd.conf", encoding="utf-8").read()
    except OSError:
        return
    has = VIS_A in txt
    if has == on:
        return
    body = (f'audio_output {{\n    type "fifo"\n    name "oled"\n    path "{path}"\n    format "22050:16:2"\n'
            f'    mixer_type "none"\n}}\n') if on else ""
    if on:
        S._write_between("/etc/mpd.conf", VIS_A, VIS_B, body)
    else:
        import re
        S._write_file("/etc/mpd.conf", re.sub(re.escape(VIS_A) + r".*?" + re.escape(VIS_B) + r"\n?", "", txt, flags=re.S))
    S.run("systemctl", "restart", "mpd")


# ---------------------------------------------------------------- drawing
_fc = {}


def font(size, bold=False, thin=False):
    from PIL import ImageFont
    k = (size, bold, thin)
    if k not in _fc:
        names = (["InterDisplay-ExtraLight.woff", "Inter-Light.woff"] if thin else
                 ["Inter-Medium.woff"] if bold else ["Inter-Regular.woff"])
        for n in names:
            try:
                _fc[k] = ImageFont.truetype(os.path.join(FONTS, n), size)
                break
            except OSError:
                pass
        else:
            _fc[k] = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
    return _fc[k]


def _small(f):
    return getattr(f, "size", 99) <= 14


def _gap(font):
    return 1 if font.size <= 8 else 0                  # the tiniest letters need a pixel of air


def _tlen(d, text, font):
    """Width of a text. Small sizes are laid out letter by letter on whole pixels (see _text)."""
    if not _small(font):
        return d.textlength(text, font=font)
    sp = _gap(font)
    return sum(round(d.textlength(ch, font=font)) + sp for ch in text) - (sp if text else 0)


def _text(d, xy, text, font, fill=1):
    """On a 1-bit screen a small font with kerning and half-pixel positions runs letters into each other
    ("HI-RES" looked like "HI-RBS"). Small text is therefore drawn one letter at a time, each on a whole
    pixel (and 1 px of air at the smallest size)."""
    if not _small(font):
        d.text(xy, text, font=font, fill=fill)
        return
    x, y = round(xy[0]), round(xy[1])
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += round(d.textlength(ch, font=font)) + _gap(font)


def _fmt(s):
    s = max(0, int(s))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _scroll(d, text, x0, y, w, f, t, speed):
    """Text in a strip w wide; longer text glides left in a loop with a pause at the start."""
    tw = _tlen(d, text, font=f)
    if tw <= w:
        _text(d, (x0, y), text, font=f, fill=1)
        return
    gap = 24
    cyc = tw + gap
    px = {"slow": 12, "normal": 22, "fast": 36}.get(speed, 22)
    pos = (t * px) % (cyc + px * 2)                    # 2 s still at the start of each loop
    off = max(0, pos - px * 2)
    from PIL import Image, ImageDraw
    strip = Image.new("1", (w, int(f.size * 1.4)), 0)
    sd = ImageDraw.Draw(strip)
    _text(sd, (-off, 0), text, font=f, fill=1)
    _text(sd, (-off + cyc, 0), text, font=f, fill=1)
    d.pil.paste(strip, (x0, y))


def _icon(d, code, x, y, day=True):
    """Weather symbol ~18×16 px, drawn with lines (open-meteo WMO code)."""
    def sun(cx, cy, r=4):
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=1)
        for a in range(8):
            ang = a * math.pi / 4
            d.point((round(cx + math.cos(ang) * (r + 3)), round(cy + math.sin(ang) * (r + 3))), fill=1)

    def moon(cx, cy):
        d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=1)
        d.ellipse((cx - 2, cy - 7, cx + 7, cy + 2), fill=0)

    def cloud(cx, cy, fill=1):
        shapes = [(cx - 8, cy - 3, cx, cy + 5), (cx - 3, cy - 7, cx + 6, cy + 2), (cx + 2, cy - 2, cx + 9, cy + 5)]
        for e in shapes:
            d.ellipse(e, fill=1)
        d.rectangle((cx - 4, cy + 1, cx + 5, cy + 5), fill=1)
        if not fill:                                   # outline only: hollow it out one pixel in
            for a, b, c2, e2 in shapes:
                d.ellipse((a + 1, b + 1, c2 - 1, e2 - 1), fill=0)
            d.rectangle((cx - 4, cy + 1, cx + 5, cy + 4), fill=0)

    code = int(code or 0)
    if code == 0:
        (sun if day else moon)(x + 9, y + 8)
    elif code in (1, 2):
        (sun if day else moon)(x + 6, y + 6)
        cloud(x + 10, y + 9, 0)
    elif code == 3:
        cloud(x + 9, y + 7)
    elif code in (45, 48):
        for i in range(3):
            d.line((x + 1 + (i % 2) * 2, y + 4 + i * 4, x + 17, y + 4 + i * 4), fill=1)
    elif code >= 95:
        cloud(x + 9, y + 5)
        d.line((x + 9, y + 10, x + 6, y + 14, x + 10, y + 14, x + 7, y + 18), fill=1)
    elif code in (71, 73, 75, 77, 85, 86):
        cloud(x + 9, y + 5)
        for dx in (3, 9, 15):
            d.point((x + dx, y + 14), fill=1); d.point((x + dx + 1, y + 16), fill=1)
    else:                                              # drizzle / rain / showers
        cloud(x + 9, y + 5)
        for dx in (3, 8, 13):
            d.line((x + dx + 1, y + 12, x + dx, y + 15), fill=1)


def _icon_small(d, code, x, y):
    """Weather symbol ~16×11 px for the forecast columns."""
    from PIL import Image, ImageDraw
    big = Image.new("1", (20, 22), 0)
    bd = ImageDraw.Draw(big)
    _icon(bd, code, 1, 3)
    box = big.getbbox() or (0, 0, 20, 22)
    small = big.crop(box)
    small = small.resize((max(1, round(small.width * .78)), max(1, round(small.height * .78))), Image.NEAREST)
    d.pil.paste(small, (x + (16 - small.width) // 2, y + (11 - small.height) // 2))


class Painter:
    def __init__(self):
        self.bars = [0.0] * 16
        self.peaks = [0.0] * 16
        self.vu = [0.0, 0.0]
        self.agc = .85
        self.vis = None
        self.t0 = time.time()

    def _fake(self, playing):
        t = time.time()
        if not playing or self.vis is not None:                  # nothing made up – only the preview picture shows some bars
            return [0.0] * 16
        return [abs(math.sin(t * 1.4 + i * .9) * math.cos(t * .66 + i * .4)) * .75 + random.random() * .12 for i in range(16)]

    def anim(self, d, c, st, y0, y1):
        playing = st.get("state") == "play"
        real = self.vis and self.vis.fresh() and playing and (st.get("source") in ("music", "radio", "upnp", "cd")
                                                          or (st.get("source") == "bluetooth" and self.vis.bt_fresh()))
        h = y1 - y0
        if c["anim"] == "vu":
            if real:
                self.vis.pick(c.get("delay", .4))
                tgt = list(self.vis.vu())
            else:
                f = self._fake(playing)
                tgt = [sum(f[:8]) / 8 * 1.2, sum(f[8:]) / 8 * 1.2]
            for i in range(2):
                self.vu[i] += (tgt[i] - self.vu[i]) * (.6 if tgt[i] > self.vu[i] else .2)
            fl = font(8)
            for i, ch in enumerate("LR"):
                yy = y0 + 2 + i * (h // 2)
                _text(d, (0, yy - 2), ch, font=fl, fill=1)
                n = round(max(0, min(1, self.vu[i])) * 22)
                for k in range(22):
                    x = 10 + k * 5
                    if k < n:
                        d.rectangle((x, yy, x + 3, yy + h // 2 - 5), fill=1)
                    else:
                        d.point((x + 1, yy + (h // 2 - 5) // 2), fill=1)
            return
        if real:
            self.vis.pick(c.get("delay", .4))
        tgt = self.vis.spectrum() if real else self._fake(playing)
        if real:
            # loud records would keep every bar near the top: follow the loudest band slowly and
            # shift the scale so the bars keep moving with the beat at any loudness
            m = max(tgt)
            self.agc = max(m, self.agc - .004) if m > .05 else self.agc
            shift = max(0.0, self.agc - .85)
            tgt = [max(0.0, (x - shift - .08) / .92) for x in tgt]
        for i in range(16):
            self.bars[i] += (tgt[i] - self.bars[i]) * (.65 if tgt[i] > self.bars[i] else .25)
            self.peaks[i] = max(self.bars[i], self.peaks[i] - .03)
            bh = round(max(0, min(1, self.bars[i])) * (h - 2))
            x = i * 8 + 1
            for y in range(0, bh, 2):
                d.line((x, y1 - y, x + 5, y1 - y), fill=1)
            if playing:
                py = y1 - round(self.peaks[i] * (h - 2))
                d.line((x, py, x + 5, py), fill=1)

    def playing(self, d, c, st, t):
        {"spectrum": self._big_spectrum, "time": self._big_time}.get(c.get("layout"), self._classic)(d, c, st, t)

    def _info(self, c, st):
        """(top line, second line, elapsed, duration, quality text, live) for any layout."""
        live = st.get("live") or st.get("source") == "radio"
        if live:
            top = st.get("station_name") or "Radio"
            sub = " – ".join(x for x in (st.get("artist"), st.get("title")) if x and x != top) or st.get("info") or ""
        else:
            top = st.get("title") or "—"
            sub = " · ".join(x for x in (st.get("artist"), st.get("album") if c["album"] else "") if x)
        el = st.get("elapsed") or 0
        if st.get("state") == "play":
            el += max(0, time.time() - (st.get("t") or time.time()))
        q = ""
        if c["quality"]:
            q = _qname(st)
            if live and not q:
                q = "LIVE"
        if st.get("state") == "pause":
            q = ("II  " + q).strip()
        return top, sub, el, st.get("duration") or 0, q, live

    def _big_spectrum(self, d, c, st, t):
        """One line of text, the rest is spectrum; time small at the bottom corners."""
        top, sub, el, dur, q, live = self._info(c, st)
        line = top if live and not sub else (f"{top} – {sub}" if live else " – ".join(x for x in (st.get("artist"), top) if x))
        _scroll(d, line, 0, 0, W, font(9), t, c["scroll"])
        anim = dict(c, anim="spectrum")                 # this look is the spectrum
        self.anim(d, anim, st, 13, 54)
        f3 = font(8)
        if c["time"] != "off":
            left = ("-" + _fmt(dur - el)) if c["time"] == "remaining" and dur else _fmt(el)
            _text(d, (0, 56), left, font=f3, fill=1)
            if dur and c["time"] in ("both", "remaining"):
                r = _fmt(dur); _text(d, (W - _tlen(d, r, font=f3), 56), r, font=f3, fill=1)
        if q:
            _text(d, ((W - _tlen(d, q, font=f3)) / 2, 56), q, font=f3, fill=1)

    def _big_time(self, d, c, st, t):
        """Title and artist, the playing time in big digits, a thin bar and a tiny live level beside it."""
        top, sub, el, dur, q, live = self._info(c, st)
        _scroll(d, top, 0, 0, W, font(10, bold=True), t, c["scroll"])
        _scroll(d, sub, 0, 12, W, font(8), t, c["scroll"])
        big = ("-" + _fmt(dur - el)) if c["time"] == "remaining" and dur else _fmt(el)
        f = font(24, thin=True)
        _text(d, ((W - 14 - _tlen(d, big, font=f)) / 2, 21), big, font=f, fill=1)
        lv = self.level(st)                            # little meter at the right edge, follows the music
        for k in range(8):
            y = 46 - k * 3
            if k < round(lv * 8):
                d.rectangle((W - 7, y, W - 1, y + 1), fill=1)
            else:
                d.point((W - 4, y), fill=1)
        if dur:
            p = max(0, min(1, el / dur))
            for x in range(0, W, 2):
                d.point((x, 51), fill=1)
            d.rectangle((0, 50, round((W - 1) * p), 52), fill=1)
        f3 = font(8)
        if dur and c["time"] != "off":
            r = _fmt(dur); _text(d, (W - _tlen(d, r, font=f3), 55), r, font=f3, fill=1)
        if q:
            _text(d, (0, 55), q, font=f3, fill=1)

    def level(self, st):
        playing = st.get("state") == "play"
        if self.vis and self.vis.fresh() and st.get("source") in ("music", "radio", "upnp", "cd") and playing:
            self.vis.pick(c_delay())
            l, r = self.vis.vu()
            tgt = (l + r) / 2
        else:
            f = self._fake(playing); tgt = sum(f) / 16 * 1.3
        self.vu[0] += (tgt - self.vu[0]) * (.6 if tgt > self.vu[0] else .2)
        return max(0, min(1, self.vu[0]))

    def _classic(self, d, c, st, t):
        live = st.get("live") or st.get("source") == "radio"
        f1, f2, f3 = font(11, bold=True), font(9), font(8)
        if live:
            top = st.get("station_name") or "Radio"
            sub = " – ".join(x for x in (st.get("artist"), st.get("title")) if x and x != top) or st.get("info") or ""
        else:
            top = st.get("title") or "—"
            sub = " · ".join(x for x in (st.get("artist"), st.get("album") if c["album"] else "") if x)
        _scroll(d, top, 0, 0, W, f1, t, c["scroll"])
        _scroll(d, sub, 0, 13, W, f2, t, c["scroll"])
        has_bar = not live and st.get("duration")
        self.anim(d, c, st, 25, 45 if has_bar else 50)
        el = st.get("elapsed") or 0
        if st.get("state") == "play":
            el += max(0, time.time() - (st.get("t") or time.time()))
        dur = st.get("duration") or 0
        if has_bar:
            p = max(0, min(1, el / dur))
            for x in range(0, W, 2):
                d.point((x, 49), fill=1)
            d.rectangle((0, 48, round((W - 1) * p), 50), fill=1)
        q = ""
        if c["quality"]:
            q = _qname(st)
            if live and not q:
                q = "LIVE"
        if st.get("state") == "pause":
            q = "II  " + q
        y = 54
        left = right = ""
        if c["time"] != "off":
            if c["time"] in ("elapsed", "both"):
                left = _fmt(el)
            if c["time"] == "remaining" and dur:
                left = "-" + _fmt(dur - el)
            if c["time"] in ("both", "remaining") and dur:
                right = _fmt(dur)
        if left:
            _text(d, (0, y), left, font=f3, fill=1)
        if right:
            _text(d, (W - _tlen(d, right, font=f3), y), right, font=f3, fill=1)
        if q:
            _text(d, ((W - _tlen(d, q, font=f3)) / 2 if left or right else 0, y), q, font=f3, fill=1)

    def volume(self, d, v):
        _text(d, (0, 0), "VOLUME", font=font(9), fill=1)
        f = font(30, thin=True)
        s = str(int(v))
        _text(d, ((W - _tlen(d, s, font=f)) / 2, 10), s, font=f, fill=1)
        d.rectangle((0, 52, W - 1, 61), outline=1)
        d.rectangle((2, 54, 2 + round((W - 5) * max(0, min(100, v)) / 100), 59), fill=1)

    def idle(self, d, c, t):
        lt = time.localtime()
        f = font(30, thin=True)
        s = time.strftime("%H:%M", lt)
        _text(d, ((W - _tlen(d, s, font=f)) / 2, 4), s, font=f, fill=1)
        fb, fs = font(12), font(9, bold=True)
        w1 = _tlen(d, "one", font=fb)
        x = (W - w1 - 4 - _tlen(d, "audio player", font=fs)) / 2
        _text(d, (x, 46), "one", font=fb, fill=1)
        _text(d, (x + w1 + 4, 49), "audio player", font=fs, fill=1)

    def saver(self, d, c, t):
        {"big_clock": self._saver_big, "forecast": self._saver_forecast}.get(c.get("saver_style"), self._saver_cw)(d, c, t)

    @staticmethod
    def _shift(c, t):
        if not c["shift"]:
            return 0, 0
        ph = t / 240
        return round(math.sin(ph * 1.3) * 4), round(math.cos(ph) * 3)

    @staticmethod
    def _date(lt, short=False):
        hu = (S.CFG.get("language") or "").startswith("hu")
        days = (["H", "K", "Sze", "Cs", "P", "Szo", "V"] if hu else ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
        mons = (["jan", "febr", "márc", "ápr", "máj", "jún", "júl", "aug", "szept", "okt", "nov", "dec"] if hu else
                ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
        if short:
            return days
        return (f"{mons[lt.tm_mon - 1]}. {lt.tm_mday}., {days[lt.tm_wday]}" if hu else
                f"{days[lt.tm_wday]}, {mons[lt.tm_mon - 1]} {lt.tm_mday}")

    def _saver_big(self, d, c, t):
        """The clock as big as it fits; date and temperature small underneath."""
        dx, dy = self._shift(c, t)
        lt = time.localtime()
        f = font(44, thin=True)
        s = time.strftime("%H", lt) + (":" if int(t) % 2 == 0 else " ") + time.strftime("%M", lt)
        _text(d, ((W - _tlen(d, "88:88", font=f)) / 2 + dx, -2 + dy), s, font=f, fill=1)
        parts = []
        if c["saver_date"]:
            parts.append(self._date(lt))
        wx = _weather_fn[0]() if c["saver_weather"] else None
        cur = (wx or {}).get("current") or {}
        if cur.get("temperature_2m") is not None:
            parts.append(f"{round(cur['temperature_2m'])}°")
        line = "   ".join(parts)
        fd = font(9)
        _text(d, ((W - _tlen(d, line, font=fd)) / 2 + dx, 50 + dy), line, font=fd, fill=1)

    def _saver_forecast(self, d, c, t):
        """Weather first: now (symbol, temperature) and the next three days; the time small at the top."""
        dx, dy = self._shift(c, t)
        lt = time.localtime()
        wx = _weather_fn[0]() or {}
        cur, dl = wx.get("current") or {}, wx.get("daily") or {}
        fs = font(9)
        tm = time.strftime("%H:%M", lt)
        _text(d, (dx, dy), tm, font=font(10, bold=True), fill=1)
        if c["saver_date"]:
            ds = self._date(lt)
            _text(d, (W - _tlen(d, ds, font=fs) + dx - 1, dy + 1), ds, font=fs, fill=1)
        if cur.get("temperature_2m") is None:
            _text(d, (dx, 28 + dy), "No weather yet", font=fs, fill=1)
            return
        for x in range(0, W, 2):
            d.point((x, 13 + dy), fill=1)
        _icon(d, cur.get("weather_code"), 2 + dx, 20 + dy, bool(cur.get("is_day", 1)))
        ft = font(18, thin=True)
        _text(d, (24 + dx, 17 + dy), f"{round(cur['temperature_2m'])}°", font=ft, fill=1)
        try:
            mm = f"{round(dl['temperature_2m_min'][0])}/{round(dl['temperature_2m_max'][0])}°"
            _text(d, (24 + dx, 40 + dy), mm, font=font(8), fill=1)
        except (KeyError, IndexError, TypeError):
            pass
        days = self._date(lt, short=True)
        f8 = font(8)
        for i in range(1, 4):                          # tomorrow and the two days after
            try:
                x0 = 58 + (i - 1) * 24 + dx
                wd = days[(lt.tm_wday + i) % 7]
                _text(d, (x0 + 10 - _tlen(d, wd, font=f8) / 2, 15 + dy), wd, font=f8, fill=1)
                _icon_small(d, dl["weather_code"][i], x0 + 2, 27 + dy)
                hi = f"{round(dl['temperature_2m_max'][i])}°"
                lo = f"{round(dl['temperature_2m_min'][i])}°"
                _text(d, (x0 + 10 - _tlen(d, hi, font=f8) / 2, 41 + dy), hi, font=f8, fill=1)
                _text(d, (x0 + 10 - _tlen(d, lo, font=f8) / 2, 51 + dy), lo, font=f8, fill=1)
            except (KeyError, IndexError, TypeError):
                break

    def _saver_cw(self, d, c, t):
        dx = dy = 0
        if c["shift"]:
            ph = t / 240                                # one small step every few minutes
            dx, dy = round(math.sin(ph * 1.3) * 4), round(math.cos(ph) * 3)
        lt = time.localtime()
        wx = _weather_fn[0]() if c["saver_weather"] else None
        cur = (wx or {}).get("current") or {}
        show_wx = c["saver_weather"] and cur.get("temperature_2m") is not None
        f = font(28 if show_wx else 34, thin=True)
        s = time.strftime("%H", lt) + (":" if int(t) % 2 == 0 else " ") + time.strftime("%M", lt)
        area = 84 if show_wx else W
        tx = (area - _tlen(d, "88:88", font=f)) / 2
        _text(d, (tx + dx, 6 + dy), s, font=f, fill=1)
        if c["saver_date"]:
            hu = (S.CFG.get("language") or "").startswith("hu")
            days = (["H", "K", "Sze", "Cs", "P", "Szo", "V"] if hu else ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
            mons = (["jan", "febr", "márc", "ápr", "máj", "jún", "júl", "aug", "szept", "okt", "nov", "dec"] if hu else
                    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
            ds = (f"{mons[lt.tm_mon - 1]}. {lt.tm_mday}., {days[lt.tm_wday]}" if hu else
                  f"{days[lt.tm_wday]}, {mons[lt.tm_mon - 1]} {lt.tm_mday}")
            fd = font(9)
            _text(d, ((area - _tlen(d, ds, font=fd)) / 2 + dx, 46 + dy), ds, font=fd, fill=1)
        if show_wx:
            for y in range(8, 58, 2):
                d.point((88 + dx, y + dy), fill=1)
            _icon(d, cur.get("weather_code"), 97 + dx, 6 + dy, bool(cur.get("is_day", 1)))
            ft = font(12, bold=True)
            ts = f"{round(cur['temperature_2m'])}°"
            _text(d, (108 - _tlen(d, ts, font=ft) / 2 + dx, 26 + dy), ts, font=ft, fill=1)
            dl = (wx or {}).get("daily") or {}
            try:
                mm = f"{round(dl['temperature_2m_min'][0])}/{round(dl['temperature_2m_max'][0])}°"
                fm = font(8)
                _text(d, (108 - _tlen(d, mm, font=fm) / 2 + dx, 44 + dy), mm, font=fm, fill=1)
            except (KeyError, IndexError, TypeError):
                pass

    def test(self, d, t):
        d.rectangle((0, 0, W - 1, H - 1), outline=1)
        for i in range(0, W, 8):
            d.line((i, H - 6, i + 3, H - 6), fill=1)
        f = font(12, bold=True)
        s = "OLED OK"
        _text(d, ((W - _tlen(d, s, font=f)) / 2, 14), s, font=f, fill=1)
        s2 = "one audio player"
        _text(d, ((W - _tlen(d, s2, font=font(9))) / 2, 34), s2, font=font(9), fill=1)


DEMO_TRACK = {"state": "play", "source": "music", "title": "Rolling in the Deep", "artist": "Adele", "album": "21",
              "elapsed": 42, "duration": 228, "q": "hires", "volume": -1}


def demo(kind):
    """Show the chosen look for a few seconds (settings page), with a sample song when nothing plays."""
    _st.update(demo=kind if kind in ("play", "saver") else "play", demo_until=time.time() + 6)
    return {"ok": True}


def c_delay():
    return cfg().get("delay", .4)


def _night(c):
    if c["night"] == "off":
        return False
    try:
        now = time.localtime(); m = now.tm_hour * 60 + now.tm_min
        a = [int(x) for x in c["night_from"].split(":")]; b = [int(x) for x in c["night_to"].split(":")]
        a, b = a[0] * 60 + a[1], b[0] * 60 + b[1]
        return (a <= m < b) if a < b else (m >= a or m < b)
    except (ValueError, IndexError):
        return False


def render(c, st, painter, t):
    """One frame as a 1-bit PIL image and the screen state ("on" / "dim" / "off")."""
    from PIL import Image, ImageDraw
    im = Image.new("1", (W, H), 0)
    d = ImageDraw.Draw(im)
    d.fontmode = "1"                                    # crisp pixels, no grey edges
    d.pil = im
    playing = st.get("state") in ("play", "pause") and st.get("source")
    if st.get("state") == "play":
        _st["last_play"] = time.time()
    vol = st.get("volume", -1)
    nudge = st.get("nudge") or {}
    if _st["last_vol"] is not None and vol != _st["last_vol"] and vol >= 0:
        _st["vol_t"] = time.time()
    if nudge.get("kind") == "volume" and time.time() - (nudge.get("t") or 0) < 2:
        _st["vol_t"] = max(_st["vol_t"], nudge["t"])
    _st["last_vol"] = vol
    idle_for = time.time() - max(_st["last_play"], _st["vol_t"])
    saver = c["saver"] and st.get("state") != "play" and (_st["saver"] or idle_for > (S.CFG.get("clock") or {}).get("idle_seconds", 120))
    mode = "on"
    if _st["demo_until"] > time.time():
        if _st["demo"] == "saver":
            painter.saver(d, c, t)
        else:
            painter.playing(d, c, dict(DEMO_TRACK, t=time.time() - (t % 60)), t)
        return im, mode
    if _st["test_until"] > time.time():
        painter.test(d, t)
    elif time.time() - _st["vol_t"] < 2.2 and vol >= 0:
        painter.volume(d, vol)
    elif saver:
        painter.saver(d, c, t)
        if _night(c):
            mode = "off" if c["night"] == "dark" else "dim"
    elif playing:
        painter.playing(d, c, st, t)
    else:
        painter.idle(d, c, t)
        if _night(c):
            mode = "off" if c["night"] == "dark" else "dim"
    return im, mode


# ---------------------------------------------------------------- loop
FPS = 25


def _loop():
    panel, painter = Panel(), Painter()
    opened = None
    next_probe = 0
    while True:
        c = cfg()
        t_frame = time.time()
        try:
            want = c["enabled"] is not False
            if want and _st["addr"] is None and time.time() > next_probe and not S.DEMO:
                _st["addr"] = _probe()
                _st["found"] = _st["addr"] is not None
                next_probe = time.time() + 30
                if _st["found"] and c["enabled"] is None:   # first time a screen shows up: switch it on
                    S.update_config({"oled": {"enabled": True}})
                    c = cfg()
                    sync_vis()
            if c["enabled"] and painter.vis is None:
                painter.vis = get_vis()
            t = time.time() - painter.t0
            st = SRC.STATE or {}
            if c["enabled"] or S.DEMO:
                im, mode = render(c, st, painter, t)
                if c.get("rotate") and S.DEMO:
                    im = im.rotate(180)
                _st["frame"] = im
            if not c["enabled"] or not _st["addr"]:
                if opened:
                    try:
                        panel.power(False)
                    except OSError:
                        pass
                    panel.close(); opened = None
                time.sleep(.5 if c["enabled"] else 1); continue
            key = (_st["addr"], c["type"], c["rotate"])
            if opened != key:
                panel.open(_st["addr"], "sh1106" if c["type"] == "sh1106" else "ssd1306", c["rotate"])
                opened = key
            level = round(c["brightness"] * 2.55)
            panel.set_contrast(max(1, level // 6) if mode == "dim" else level)
            if mode == "off":
                panel.power(False)
            else:
                panel.show(_pages(im))
                panel.power(True)
            _st["err"] = ""
        except OSError as e:
            _st["err"] = str(e)[:80]
            panel.close(); opened = None
            _st["addr"] = None                          # unplugged? look again in a while
            next_probe = time.time() + 10
            time.sleep(2)
        except Exception as e:
            _st["err"] = str(e)[:80]
            time.sleep(1)
        _st["fps"] = round(1 / max(1e-3, time.time() - t_frame), 1)
        time.sleep(max(0.005, 1 / FPS - (time.time() - t_frame)))


# ---------------------------------------------------------------- API
def status():
    c = cfg()
    return {"config": c, "found": bool(_st["found"]) or S.DEMO, "address": f"0x{_st['addr']:02X}" if _st["addr"] else None,
            "i2c": os.path.exists(I2C_DEV) or S.DEMO, "error": _st["err"], "fps": _st.get("fps"), "restart": bool(_st.get("restart")),
            "fast": S.DEMO or _fast_bus()}


def _fast_bus():
    try:
        return BAUD in open(S.BOOT_CFG).read()
    except OSError:
        return False


def save(patch):
    c = cfg()
    for k in ("enabled", "rotate", "album", "quality", "saver", "saver_date", "saver_weather", "shift"):
        if k in patch:
            c[k] = bool(patch[k])
    if "brightness" in patch:
        c["brightness"] = max(1, min(100, int(patch["brightness"])))
    if "delay" in patch:
        c["delay"] = max(0.0, min(1.5, float(patch["delay"])))
    for k, allowed in (("type", ("auto", "ssd1309", "ssd1306", "sh1106")), ("anim", ("spectrum", "vu", "none")),
                       ("time", ("both", "elapsed", "remaining", "off")), ("scroll", ("slow", "normal", "fast")),
                       ("night", ("off", "dim", "dark")),
                       ("layout", ("classic", "spectrum", "time")), ("saver_style", ("clock_weather", "big_clock", "forecast"))):
        if patch.get(k) in allowed:
            c[k] = patch[k]
    for k in ("night_from", "night_to"):
        v = str(patch.get(k) or "")
        if len(v) == 5 and v[2] == ":" and v[:2].isdigit() and v[3:].isdigit():
            c[k] = v
    S.update_config({"oled": c})
    sync_vis()
    restart = False
    if c["enabled"] and not S.DEMO:
        restart = _boot_i2c()
    return {"ok": True, "oled": c, "restart": restart}


def _boot_i2c():
    """I2C on at every start (and the i2c-dev module) – needs one restart the first time."""
    try:
        open("/etc/modules-load.d/oneos-i2c.conf", "w").write("i2c-dev\n")
    except OSError:
        pass
    if not os.path.exists(S.BOOT_CFG):
        return False
    old = open(S.BOOT_CFG).read()
    if MARK_A in old and BAUD in old:
        return False
    txt = old
    if MARK_A in txt:
        txt = txt[:txt.index(MARK_A)] + txt[txt.index(MARK_B) + len(MARK_B):].lstrip("\n")
    # 400 kHz: a full OLED picture takes ~25 ms instead of ~90 ms (the DAC chips are fine with it)
    txt = txt.rstrip("\n") + f"\n\n{MARK_A}\n[all]\ndtparam=i2c_arm=on\n{BAUD}\n{MARK_B}\n"
    S.write_safe(S.BOOT_CFG, txt)
    return True


def test():
    _st["test_until"] = time.time() + 4
    _st["addr"] = _st["addr"] or (None if S.DEMO else _probe())
    _st["found"] = _st["addr"] is not None or _st["found"]
    return {"ok": True, "found": bool(_st["found"]) or S.DEMO}


def saver(on):
    _st["saver"] = bool(on)


def preview_png(scale=3):
    import io
    from PIL import Image
    im = _st["frame"] or Image.new("1", (W, H), 0)
    im = im.convert("L").resize((W * scale, H * scale), Image.NEAREST)
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def all_off():
    if S.DEMO or not _st["addr"]:
        return
    try:
        fd = os.open(I2C_DEV, os.O_RDWR)
        fcntl.ioctl(fd, I2C_SLAVE, _st["addr"])
        os.write(fd, b"\x00\xAE")
        os.close(fd)
    except OSError:
        pass


def start(weather_fn=None):
    if weather_fn:
        _weather_fn[0] = weather_fn
    c = cfg()
    if want_vis() and not S.DEMO:
        sync_vis()
    if c["enabled"] and not S.DEMO:
        try:
            _st["restart"] = _boot_i2c()                # older setups: switch the bus to the fast speed
        except OSError:
            pass
    threading.Thread(target=_loop, daemon=True, name="oled").start()
