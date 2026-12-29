"""Ambient light: a short WS2812B / SK6812 LED strip on GPIO 10 (SPI MOSI) that glows in the main colour
of the cover (or station logo) that is playing, plus the front LED on GPIO 15 (MOSFET).

The Pi 5 cannot drive these LEDs with the classic PWM/DMA library, so the data signal is made with SPI:
at 2.4 MHz every LED bit becomes 3 SPI bits (100 = 0, 110 = 1). Needs dtparam=spi=on in config.txt."""
import fcntl, io, math, os, struct, threading, time, urllib.request
import system as S
import sources as SRC

MARK_A, MARK_B = "# >>> oneos-light >>>", "# <<< oneos-light <<<"
GPIO_A, GPIO_B = "# >>> oneos-gpio >>>", "# <<< oneos-gpio <<<"
SPI_DEV = "/dev/spidev0.0"
SPI_HZ = 2_400_000
PRESETS = ["#ff7a1a", "#ffb347", "#ffe8c2", "#ffffff", "#ff3b30", "#ff2d95", "#a259ff", "#3a7bff", "#00c2ff", "#2fe08a"]
_lock = threading.Lock()
_now = {"rgb": (0, 0, 0), "target": (0, 0, 0), "test_until": 0, "test": None, "src": None, "err": ""}
_cache = {}


def cfg():
    c = S.CFG.setdefault("light", {})
    for k, v in {"enabled": False, "leds": 14, "brightness": 50, "mode": "cover", "color": "#ff7a1a",
                 "idle": "dim", "speed": "smooth", "order": "GRB", "front": True,
                 "first": 1, "last": 0, "player_only": True, "dual": True, "anim": True, "sat": 100}.items():
        c.setdefault(k, v)
    return c


# ---------------------------------------------------------------- config.txt
def _block(text, a, b, lines):
    if a in text:
        text = text[:text.index(a)] + text[text.index(b) + len(b):].lstrip("\n")
    if lines:
        text = text.rstrip("\n") + "\n\n" + a + "\n" + "\n".join(lines) + "\n" + b + "\n"
    return text


def _write_boot(fn):
    if S.DEMO or not os.path.exists(S.BOOT_CFG):
        return False
    old = open(S.BOOT_CFG).read()
    new = fn(old)
    if new != old:
        S.write_safe(S.BOOT_CFG, new)
        return True
    return False


def spi_ready():
    return os.path.exists(SPI_DEV)


FRONT_PINS = [15, 12, 16, 22, 27]


def front_pin():
    """the front LED's GPIO (MOSFET). None when an amplifier HAT uses that pin itself."""
    p = int(cfg().get("front_pin") or 15)
    return None if p in S.amp_pins() else p


def _front(level):
    p = front_pin()
    if p is not None and not S.DEMO:
        S.run("pinctrl", "set", str(p), "op", level)


def set_front(on):
    """GPIO 15 (or the chosen pin) → MOSFET → front LED. Now and at every start."""
    if S.DEMO:
        return
    p = front_pin()
    _front("dh" if on else "dl")
    _write_boot(lambda t: _block(t, GPIO_A, GPIO_B, ["[all]", f"gpio={p}=op,{'dh' if on else 'dl'}"] if p is not None else ["[all]"]))


def save(patch):
    c = cfg()
    for k in ("enabled", "front"):
        if k in patch:
            c[k] = bool(patch[k])
    if "front_pin" in patch and int(patch["front_pin"]) in FRONT_PINS:
        c["front_pin"] = int(patch["front_pin"])
        patch["front"] = c.get("front", True)          # rewrite the boot line for the new pin
    if "leds" in patch:
        c["leds"] = max(1, min(150, int(patch["leds"])))
    if "brightness" in patch:
        c["brightness"] = max(1, min(100, int(patch["brightness"])))
    if "sat" in patch:
        c["sat"] = max(20, min(150, int(patch["sat"])))
    if "dual" in patch:
        c["dual"] = bool(patch["dual"])
    if "anim" in patch:
        c["anim"] = bool(patch["anim"])
    if "player_only" in patch:
        c["player_only"] = bool(patch["player_only"])
    if "first" in patch:
        c["first"] = max(1, int(patch["first"]))
    if "last" in patch:
        c["last"] = max(0, int(patch["last"]))
    # active LEDs: first..last (1-based) inside the strip; last 0 = up to the end
    c["first"] = min(c.get("first", 1), c["leds"])
    if c.get("last", 0) and (c["last"] > c["leds"] or c["last"] < c["first"]):
        c["last"] = c["leds"] if c["last"] > c["leds"] else c["first"]
    for k, allowed in (("mode", ("cover", "color")), ("idle", ("off", "dim", "color")),
                       ("speed", ("smooth", "fast")), ("order", ("GRB", "RGB", "BRG"))):
        if patch.get(k) in allowed:
            c[k] = patch[k]
    if isinstance(patch.get("color"), str) and len(patch["color"]) == 7 and patch["color"].startswith("#"):
        c["color"] = patch["color"].lower()
    S.update_config({"light": c})
    if "front" in patch:
        set_front(c["front"])
    restart = False
    if c["enabled"] and not spi_ready():
        restart = _write_boot(lambda t: _block(t, MARK_A, MARK_B, ["[all]", "dtparam=spi=on"])) or not S.DEMO
    return {"ok": True, "light": c, "restart": restart}


def status():
    c = cfg()
    r, g, b = _now["rgb"]
    return {"config": c, "spi": spi_ready() or S.DEMO, "presets": PRESETS, "now": "#%02x%02x%02x" % (int(r), int(g), int(b)),
            "error": _now["err"], "pending": c["enabled"] and not spi_ready() and not S.DEMO,
            "front_pins": [p for p in FRONT_PINS if p not in S.amp_pins()], "front_pin": front_pin(), "amp_pins": sorted(S.amp_pins())}


FADE_OUT, FADE_IN = 3.0, .9            # seconds; the picture on the screen fades in 3 s too


def saver(on):
    """Screensaver on: the strip fades out slowly; off again (touch, knob, music): back to normal, with a quick, smooth wake-up."""
    on = bool(on)
    if _now.get("saver") and not on:
        _now["wake"] = time.time()                 # just woke up: ramp back in quickly instead of the slow idle crawl
    if on != bool(_now.get("saver")) and not S.DEMO and cfg().get("front", True):
        # the front LED (GPIO 15) sleeps with the screen; at the end of the fade (it can only be on or off)
        if on:
            t = threading.Timer(FADE_OUT, lambda: _now.get("saver") and _front("dl"))
            t.daemon = True; t.start()
        else:
            _front("dh")
    _now["saver"] = on


def view(player, vu=None):
    """The touch screen tells us whether the big player is on screen (cover colour only there)
    and whether the VU meters are showing (then their colour)."""
    _now["player_view"] = bool(player)
    _now["vu"] = _hex(vu) if isinstance(vu, str) and len(vu) == 7 and vu.startswith("#") else None
    _now["view_t"] = time.time()
    return {"ok": True}


def test(color):
    _now.update(test=_hex(color), test_until=time.time() + 3)
    return {"ok": True}


# ---------------------------------------------------------------- colour of the cover
def _hex(h):
    h = (h or "#000000").lstrip("#")
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 122, 26)


WHITE = (255, 240, 224)                                   # looks plain white on WS2812 strips (255,255,255 is bluish)


def _vivid(r, g, b):
    import colorsys
    h, sat, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if sat < .15:                                         # grey / black-and-white: white (was a warm white that read as orange)
        return WHITE
    return tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h, min(1, sat * 1.35 + .1), 1))


def _shape(rgb, strength=100):
    """Cover colour → what the strip shows. Burnt/rust oranges at full saturation read as red on these LEDs,
    so they are pulled back a little (a warm orange, not a washed-out one); then the user's
    "Colour strength" (20…150 %) scales the saturation of every colour."""
    import colorsys
    r, g, b = rgb
    h, sat, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if sat < .15:
        return rgb
    hdeg = h * 360
    orange = max(0.0, 1 - min(abs(hdeg - 22), 360 - abs(hdeg - 22)) / 22)
    sat = min(sat, 1 - .3 * orange)                       # peak orange: 70 % saturation
    sat = max(0.0, min(1.0, sat * strength / 100))
    return tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h, sat, v))


def palette(pixels):
    """The three main colours of a picture: the strongest colourful hue, and the next two that are clearly
    different from it and from each other (falls back to repeating earlier colours when the picture has fewer)."""
    import colorsys
    bins = {}
    n = colourful = 0
    for r, g, b in pixels:
        h, sat, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        n += 1
        if sat > .25 and v > .2:
            colourful += 1
        if v < .12:
            continue
        w = (sat ** 1.5) * v + .02
        k = int(h * 24) % 24
        e = bins.setdefault(k, [0, 0, 0, 0])
        e[0] += w; e[1] += r * w; e[2] += g * w; e[3] += b * w
    if not bins or colourful < n * .08:                     # a (nearly) black-and-white cover: white light
        return (WHITE, WHITE, WHITE)
    order = sorted(bins.items(), key=lambda kv: -kv[1][0])
    ks, cs = [], []
    for k, (w, r, g, b) in order:
        if any(min((k - k0) % 24, (k0 - k) % 24) < 2 for k0 in ks):
            continue                                       # too close in hue to one we already picked
        if ks and w < order[0][1][0] * .12:                 # too small a part of the picture
            continue
        ks.append(k); cs.append(_vivid(r / w, g / w, b / w))
        if len(cs) == 3:
            break
    while len(cs) < 3:
        cs.append(cs[-1] if cs else (255, 140, 60))
    return tuple(cs)


def dominant(url):
    """(main, second, third colour) of a cover – cached; the touch screen usually sends them in advance."""
    if url in _cache:
        return _cache[url]
    from PIL import Image
    full = url if url.startswith("http") else f"http://127.0.0.1:{int(os.environ.get('UW_PORT', '80'))}/{url.lstrip('/')}"
    data = urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": "uwaudio"}), timeout=8).read()
    im = Image.open(io.BytesIO(data)).convert("RGB").resize((40, 40))
    out = palette(im.getdata())
    if len(_cache) > 200:
        _cache.clear()
    _cache[url] = out
    return out


def colors(url, cols):
    """The touch screen already decoded the cover: take its (up to three) colours right away (no download, no delay)."""
    try:
        tri = tuple(_hex(x) for x in cols[:3])
        while len(tri) < 3:
            tri += (tri[-1] if tri else (255, 140, 60),)
        _cache[url] = tri
        _now["kick"] = time.time()
    except Exception:
        pass
    return {"ok": True}


_pending = set()


def _dom(url):
    """Cached colours; when not known yet they are worked out in the background so the LED loop never waits."""
    if url in _cache:
        return _cache[url]
    bad = _cache.get(("bad", url))
    if (bad and time.time() - bad < 60) or url in _pending:
        return None
    _pending.add(url)

    def work():
        try:
            dominant(url)
            _now["kick"] = time.time()
        except Exception as e:
            _cache[("bad", url)] = time.time()
            _now["err"] = str(e)[:80]
        finally:
            _pending.discard(url)
    threading.Thread(target=work, daemon=True).start()
    return None


def _target(c, st):
    """(centre colour, left-edge colour, right-edge colour)"""
    playing = st.get("state") == "play" and st.get("source")
    _now["animok"] = False
    fixed = _hex(c["color"])
    one = lambda x: (x, x, x)
    if _now["test_until"] > time.time():
        return one(_now["test"])
    if _now.get("saver"):                                  # the colours stay, _light() takes them down together
        return _now.get("rgbs") or one(fixed)
    # a new source (radio → Bluetooth/TV, AirPlay…) forgets the last cover's colours
    if st.get("source") and st.get("source") != _now.get("last_srcname"):
        _now["last_srcname"] = st.get("source")
        _now["src"], _now["last_art"] = None, None
        _now["kick"] = time.time()
    if not playing:
        if c["idle"] == "off":
            return _now.get("rgbs") or one(fixed)          # dark as well: _light()
        base = one(fixed) if c["idle"] == "color" or c["mode"] == "color" else (_now["src"] or one(fixed))
        k = .25 if c["idle"] == "dim" else 1
        return tuple(tuple(x * k for x in col) for col in base)
    if _now.get("vu"):
        return one(_now["vu"])                             # VU meters on screen: their colour
    if c["mode"] == "color":
        return one(fixed)
    if c.get("player_only", True) and not _now.get("player_view", True):
        # music plays but the player is not on screen (home, library, settings): soft base colour
        return one(tuple(x * .3 for x in fixed))
    art, logo = st.get("cover"), st.get("logo")
    if (art or logo) != _now.get("last_art"):
        _now["last_art"] = art or logo
        _now["kick"] = time.time()                         # new cover: change over quickly
    art_bad = bool(art) and bool(_cache.get(("bad", art))) and time.time() - _cache[("bad", art)] < 60
    # no cover found for this song → the station logo's colours (as on the screen), not the last song's
    tri = (_dom(art) if art and not art_bad else None) or (_dom(logo) if logo and (not art or art_bad) else None)
    if tri:
        k = int(c.get("sat", 100))
        tri = tuple(_shape(x, k) for x in tri)
        _now["src"] = tri if c.get("dual", True) else one(tri[0])
    elif art or logo:
        return _now["rgbs"] if _now.get("rgbs") else one(fixed)      # still working it out: keep what is lit
    else:
        # nothing to take colours from (Bluetooth / TV, AirPlay without a cover): the chosen base colour,
        # not the radio station that played before
        _now["src"] = None
        return one(fixed)
    _now["animok"] = True                                  # the cover colours are on: they may move
    return _now["src"] or one(fixed)


# ---------------------------------------------------------------- SPI output
_LUT = []
for _v in range(256):
    bits = 0
    for i in range(7, -1, -1):
        bits = (bits << 3) | (0b110 if _v >> i & 1 else 0b100)
    _LUT.append(bits.to_bytes(3, "big"))
RESET = bytes(90)                         # > 280 µs low between frames (WS2812B V5)


def _levels(rgb, n, bright, first=1, last=0, rgb2=None, mix=0.0, breath=1.0, rgb3=None, master=1.0):
    """rgb in the middle of the active part, melting softly into rgb2 towards the start and rgb3 towards the end.
    Gives (first LED, [(r, g, b) as exact values 0…255, …]). master 0…1 is the brightness as the eye sees it."""
    top = 255 * bright / 100 * max(0.0, master) ** 2.2
    g = lambda x: (max(0.0, min(255.0, x)) / 255) ** 2.2 * top             # gamma + brightness
    a = max(1, min(n, first)) - 1                       # LEDs before the active part stay dark
    e = n if not last else max(a + 1, min(n, last))
    m = e - a
    rgb2 = rgb2 or rgb
    rgb3 = rgb3 or rgb2
    out = []
    for i in range(m):
        p = (i + .5) / m                                # 0 at the start, 1 at the end of the active part
        edge = rgb2 if p < .5 else rgb3
        t = abs(p - .5) * 2                              # 0 in the middle, 1 at the near edge
        f = min(1.0, max(0.0, (t - .2) / .6))           # a wide, slow melt towards that edge's colour
        f = f * f * (3 - 2 * f)
        f = f * (1 - mix) + .5 * mix                    # mix > 0: the colours run into each other
        out.append(tuple(g((rgb[j] + (edge[j] - rgb[j]) * f) * breath) for j in range(3)))
    return a, out


def _pack(a, cols, n, order, err=None):
    """The bytes for the strip. An LED knows only whole steps, and near dark every step can be seen. With err (one number per
    LED and colour) the rest is carried on to the next picture: 2.3 becomes 2, 2, 3, 2, 2, 3 … – much too fast for the eye."""
    pick = {"GRB": (1, 0, 2), "RGB": (0, 1, 2), "BRG": (2, 0, 1)}[order]
    dark = _LUT[0] * 3
    out = []
    for i, col in enumerate(cols):
        for k in pick:
            v = col[k]
            if err is None:
                q = int(v + .5)
            else:
                v = v + err[i * 3 + k] if v > .1 and max(col) > .3 else 0.0      # weaker: single sparks; all colours end together
                q = int(v)
                err[i * 3 + k] = v - q
            out.append(_LUT[min(255, q)])
    return RESET + dark * a + b"".join(out) + dark * (n - a - len(cols)) + RESET


def _frame(rgb, n, order, bright, first=1, last=0, rgb2=None, mix=0.0, breath=1.0, rgb3=None):
    return _pack(*_levels(rgb, n, bright, first, last, rgb2, mix, breath, rgb3), n, order)


def _boot_anim_running():
    """tools/ledboot.py plays the boot animation until the screen app starts – leave the strip to it."""
    try:
        pid = int(open("/run/uwaudio-ledboot").read().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


class Strip:
    def __init__(self):
        self.fd = None
        self.err = None

    def open(self):
        if self.fd is None and spi_ready():
            self.fd = os.open(SPI_DEV, os.O_WRONLY)
            fcntl.ioctl(self.fd, 0x40046B04, struct.pack("I", SPI_HZ))   # SPI_IOC_WR_MAX_SPEED_HZ
            fcntl.ioctl(self.fd, 0x40016B01, struct.pack("B", 0))        # SPI_IOC_WR_MODE: mode 0
        return self.fd is not None

    def show(self, rgb, c, rgb2=None, mix=0.0, breath=1.0, rgb3=None, master=1.0, soft=False):
        if S.DEMO or _boot_anim_running() or not self.open():
            return
        try:
            a, cols = _levels(rgb, c["leds"], c["brightness"], c.get("first", 1), c.get("last", 0), rgb2, mix, breath, rgb3, master)
            if not soft:
                self.err = None
            elif self.err is None or len(self.err) != len(cols) * 3:
                self.err = [(i * .618034) % 1 for i in range(len(cols) * 3)]       # every LED steps at another moment
            os.write(self.fd, _pack(a, cols, c["leds"], c["order"], self.err if master > 0 else None))
        except OSError as e:
            _now["err"] = str(e)[:80]
            os.close(self.fd); self.fd = None


_ramp = {"v": 1.0, "a": 1.0, "b": 1.0, "t0": 0.0, "len": 1.0}


def _light(want, now):
    """how bright the whole strip is, 0…1. Goes to `want` by the clock and with a soft start and end, so a busy
    moment of the Pi makes no jump; all colours go down together (before, each colour went out at another moment)."""
    p = _ramp
    if want != p["b"]:
        p.update(a=p["v"], b=want, t0=now, len=max(.25, (FADE_IN if want > p["v"] else FADE_OUT) * abs(want - p["v"])))
    x = min(1.0, max(0.0, (now - p["t0"]) / p["len"]))
    p["v"] = p["a"] + (p["b"] - p["a"]) * x * x * (3 - 2 * x)
    return p["v"], x < 1


def _loop():
    strip = Strip()
    last, off_sent, t_last = None, False, time.monotonic()
    flow = 0.0                                    # how much the colours move, 0…1 (comes and goes softly)
    while True:
        c = cfg()
        pause = .05
        if _now.get("off"):
            time.sleep(1); continue
        try:
            if not c["enabled"]:
                if not off_sent:                  # a few black frames, long enough for any strip
                    for _ in range(3):
                        strip.show((0, 0, 0), dict(c, leds=150, brightness=0)); time.sleep(.02)
                    _now["rgb"] = (0, 0, 0); _now["rgbs"] = None; last = None; off_sent = True
                time.sleep(.2); continue
            off_sent = False
            mono = time.monotonic()
            dt, t_last = min(.2, mono - t_last), mono
            st = SRC.STATE or {}
            tgt = _target(c, st)
            cur = _now.get("rgbs") or (_now["rgb"], _now["rgb"], _now["rgb"])
            testing = _now["test_until"] > time.time()
            dark = not testing and (_now.get("saver") or (c["idle"] == "off" and not (st.get("state") == "play" and st.get("source"))))
            master, fading = _light(0.0 if dark else 1.0, mono)
            if testing:
                k = .5
            elif time.time() - _now.get("wake", 0) < .9:
                k = .4                            # just woke from the screensaver: a quick, smooth ramp-in
            elif time.time() - _now.get("kick", 0) < 1.2:
                k = .2                            # a new cover just arrived: change over quickly (~0.5 s)
            else:
                k = .5 if c["speed"] == "fast" else .07   # per 50 ms
            k = 1 - (1 - k) ** (dt / .05)
            moving = any(abs(b - a) > .6 for cc, tt in zip(cur, tgt) for a, b in zip(cc, tt))
            step = lambda cc, tt: tuple(a + (b - a) * k if abs(b - a) > .6 else b for a, b in zip(cc, tt))
            cur = tuple(step(cc, tt) for cc, tt in zip(cur, tgt))
            _now["rgbs"] = cur; _now["rgb"] = tuple(x * master for x in cur[0])
            on = c.get("anim", True) and _now.get("animok") and not testing and not dark
            flow = min(1.0, flow + dt / 1.5) if on else max(0.0, flow - dt / 1.5)
            mix, breath = 0.0, 1.0
            if flow > 0:
                f = flow * flow * (3 - 2 * flow)
                if cur[0] == cur[1] == cur[2]:
                    breath = round(1 - f * (.12 - .12 * math.sin(time.time() * 2 * math.pi / 16)), 4)     # one colour: a soft breath, 16 s
                else:
                    # several colours melt into each other a little, slowly breathing in and out
                    # faster – one wave in 2 s
                    mix = round(f * (.3 + .12 * math.sin(time.time() * 2 * math.pi / 2)), 4)
            # while something gets brighter or darker: about 100 pictures a second with the fine steps between; else 20 are enough
            soft = (fading or moving or 0 < flow < 1) and not testing
            if soft:
                pause = .008 if c["leds"] <= 60 else .018
            key = tuple(round(x) for col in cur for x in col) + (c["leds"], c["brightness"], c["order"], c.get("first", 1), c.get("last", 0), mix, breath, master)
            if soft or key != last:
                strip.show(cur[0], c, cur[1], mix, breath, cur[2], master, soft); last = None if soft else key
        except Exception as e:
            _now["err"] = str(e)[:80]
            time.sleep(1)
        time.sleep(pause)


def all_off(front=True):
    """Strip dark (and the front LED off) right now: before power-off/reboot and when the app stops.
    The Pi keeps 5 V on its pins after shutdown, so the strip would otherwise keep its last colour."""
    _now["off"] = True
    if S.DEMO:
        return
    try:
        if spi_ready():
            fd = os.open(SPI_DEV, os.O_WRONLY)
            fcntl.ioctl(fd, 0x40046B04, struct.pack("I", SPI_HZ))
            for _ in range(3):
                os.write(fd, _frame((0, 0, 0), 150, "GRB", 0)); time.sleep(.02)
            os.close(fd)
    except OSError:
        pass
    if front:
        _front("dl")


def start():
    import atexit, signal
    atexit.register(all_off)
    signal.signal(signal.SIGTERM, lambda *a: (all_off(), os._exit(0)))
    c = cfg()
    if not S.DEMO and c.get("front", True):
        _front("dh")
    threading.Thread(target=_loop, daemon=True, name="ambilight").start()
