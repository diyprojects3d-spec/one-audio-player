"""Rotary encoder (EC11, KY-040 …) on the GPIO pins.

The kernel does the hard work: config.txt gets
  dtoverlay=rotary-encoder  -> an input device that sends REL_DIAL +1/-1 per click
  dtoverlay=gpio-key        -> an input device that sends KEY_F21 for the push button
This module reads those input events (no extra Python packages) and turns them into actions."""
import glob, os, re, select, struct, threading, time
import system as S
import sources as SRC

EV_KEY, EV_REL, REL_DIAL, KEY_CODE = 1, 2, 7, 191   # KEY_F21: a key no app reacts to
FMT = "llHHi"
SIZE = struct.calcsize(FMT)
MARK_A, MARK_B = "# >>> uwaudio encoder >>>", "# <<< uwaudio encoder <<<"
FREE_PINS = [4, 5, 6, 12, 13, 16, 17, 22, 23, 24, 25, 26, 27]


def free_pins():
    """an amplifier HAT's own pins (and GPIO 26, the LED strip's chip select then) are not offered."""
    taken = S.amp_pins()
    if taken:
        taken = taken | {26}
    return [p for p in FREE_PINS if p not in taken]


def clash(e):
    pins = {int(e.get("pin_a") or 0), int(e.get("pin_b") or 0), int(e.get("pin_sw") or 0)} - {0}
    return sorted(pins & (S.amp_pins() | ({26} if S.amp_pins() else set())))
TURN = {"volume": "Volume", "track": "Next / previous song", "off": "Nothing"}
PRESS = {"playpause": "Play / pause", "next": "Next song", "previous": "Previous song", "mute": "Mute", "home": "Home screen",
         "standby": "Standby", "off": "Nothing"}


def cfg():
    e = S.CFG.setdefault("encoder", {})
    for k, v in {"enabled": False, "pin_a": 23, "pin_b": 24, "pin_sw": 17, "reverse": False, "turn": "volume",
                 "step": 2, "press": "playpause", "long": "next", "half": False}.items():
        e.setdefault(k, v)
    return e


# ---------------------------------------------------------------- config.txt
def overlay_lines(e):
    if not e.get("enabled") or clash(e):
        return []                      # pins taken by the amplifier – the encoder waits until it is moved
    a, b, sw = int(e["pin_a"]), int(e["pin_b"]), int(e.get("pin_sw") or 0)
    lines = ["[all]", f"dtoverlay=rotary-encoder,pin_a={a},pin_b={b},relative_axis=1,linux_axis={REL_DIAL}"
                      + (",steps-per-period=2" if e.get("half") else "")]
    if sw:
        lines.append(f"dtoverlay=gpio-key,gpio={sw},active_low=1,gpio_pull=up,keycode={KEY_CODE},label=\"ENC\"")
    return lines


def current_block():
    try:
        with open(S.BOOT_CFG, encoding="utf-8") as f:
            m = re.search(re.escape(MARK_A) + r"\n(.*?)" + re.escape(MARK_B), f.read(), re.S)
        return m.group(1).strip().splitlines() if m else []
    except OSError:
        return []


def write_overlay(e):
    """Returns True if config.txt changed (a restart is needed)."""
    want = overlay_lines(e)
    if want == current_block() or S.DEMO:
        return False if S.DEMO else want != current_block()
    with open(S.BOOT_CFG, encoding="utf-8") as f:
        txt = f.read()
    txt = re.sub(re.escape(MARK_A) + r".*?" + re.escape(MARK_B) + r"\n?", "", txt, flags=re.S).rstrip("\n") + "\n"
    if want:
        txt += "\n" + MARK_A + "\n" + "\n".join(want) + "\n" + MARK_B + "\n"
    S.write_safe(S.BOOT_CFG, txt)
    return True


def save(patch):
    e = cfg()
    for k in ("enabled", "reverse", "half"):
        if k in patch:
            e[k] = bool(patch[k])
    for k in ("pin_a", "pin_b", "pin_sw"):
        if k in patch:
            v = int(patch[k] or 0)
            if v and v not in free_pins():
                raise ValueError(f"GPIO {v} is not free to use")
            e[k] = v
    if e["pin_a"] == e["pin_b"] or (e["pin_sw"] and e["pin_sw"] in (e["pin_a"], e["pin_b"])):
        raise ValueError("Every pin can be used only once.")
    if patch.get("turn") in TURN:
        e["turn"] = patch["turn"]
    for k in ("press", "long"):
        if patch.get(k) in PRESS:
            e[k] = patch[k]
    if "step" in patch:
        e["step"] = max(1, min(10, int(patch["step"])))
    S.save_config()
    restart = write_overlay(e)
    return {"ok": True, "restart": restart, "encoder": e}


def status():
    e = cfg()
    devs = _devices()
    return {"config": e, "pins": free_pins(), "turn": TURN, "press": PRESS, "clash": clash(e),
            "active": bool(devs), "pending": overlay_lines(e) != current_block()}


# ---------------------------------------------------------------- input events
def _devices():
    """Input devices that send REL_DIAL or our key."""
    out = []
    for ev in glob.glob("/sys/class/input/event*"):
        try:
            caps = open(ev + "/device/capabilities/rel").read().strip() if os.path.exists(ev + "/device/capabilities/rel") else "0"
            keys = open(ev + "/device/capabilities/key").read().split() if os.path.exists(ev + "/device/capabilities/key") else []
        except OSError:
            continue
        rel = int(caps.split()[-1], 16) if caps and caps != "0" else 0
        key_bits = 0
        for i, word in enumerate(reversed(keys)):   # the key bitmap is printed as words, most significant first
            key_bits |= int(word, 16) << (64 * i)
        if (rel >> REL_DIAL) & 1 or (key_bits >> KEY_CODE) & 1:
            out.append("/dev/input/" + os.path.basename(ev))
    return out


class Encoder:
    def __init__(self):
        self.vol, self.vol_t, self.sent_t = None, 0, 0
        self.down_t, self.long_done = 0, False
        self.last_track = 0

    # --- actions
    def turn(self, delta):
        if SRC.STANDBY["on"]:
            if time.time() - SRC.STANDBY["t"] > 1.5:
                SRC.standby(False)                 # turning the knob wakes the player
            return
        e = cfg()
        if e.get("reverse"):
            delta = -delta
        if e["turn"] == "volume":
            now = time.time()
            cur = SRC.STATE.get("volume", -1)
            if self.vol is None or now - self.vol_t > 1.5:
                self.vol = cur if isinstance(cur, (int, float)) and cur >= 0 else None
            if self.vol is None:
                return
            self.vol = max(0, min(100, self.vol + delta * int(e.get("step", 2))))
            self.vol_t = now
            SRC.control("volume", self.vol)
            SRC.nudge("volume", self.vol)
        elif e["turn"] == "track":
            if time.time() - self.last_track < 0.35:
                return
            self.last_track = time.time()
            SRC.control("next" if delta > 0 else "previous")
            SRC.nudge("track")

    def press(self, kind):
        if SRC.STANDBY["on"]:
            if time.time() - SRC.STANDBY["t"] > 1.5:
                SRC.standby(False)
            return
        a = cfg().get(kind, "off")
        if a == "standby":
            SRC.standby(True)
            return
        if a == "off":
            return
        if a == "playpause":
            SRC.control("toggle")
        elif a in ("next", "previous"):
            SRC.control(a)
        elif a == "mute":
            cur = SRC.STATE.get("volume", -1)
            if cur and cur > 0:
                self.muted_from = cur
                SRC.control("volume", 0)
            else:
                SRC.control("volume", getattr(self, "muted_from", 30))
        SRC.nudge(a)

    # --- reading
    def run(self):
        fds, known, last_scan = {}, set(), 0
        while True:
            if time.time() - last_scan > 10:
                last_scan = time.time()
                for path in _devices():
                    if path not in known:
                        try:
                            fds[os.open(path, os.O_RDONLY | os.O_NONBLOCK)] = path
                            known.add(path)
                            print("encoder input:", path)
                        except OSError:
                            pass
            if not fds:
                time.sleep(2)
                continue
            r, _, _ = select.select(list(fds), [], [], 0.25)
            for fd in r:
                try:
                    data = os.read(fd, SIZE * 64)
                except OSError:
                    known.discard(fds.pop(fd, None)); os.close(fd)
                    continue
                for i in range(0, len(data) - SIZE + 1, SIZE):
                    _, _, typ, code, val = struct.unpack(FMT, data[i:i + SIZE])
                    try:
                        if typ == EV_REL and code == REL_DIAL and val:
                            self.turn(val)
                        elif typ == EV_KEY and code == KEY_CODE:
                            if val == 1:
                                self.down_t, self.long_done = time.time(), False
                            elif val == 0:
                                if self.down_t and not self.long_done:
                                    self.press("press")
                                self.down_t = 0
                    except Exception as e:
                        print("encoder action:", e)
            # long press fires while the button is still held
            if self.down_t and not self.long_done and time.time() - self.down_t > 0.8:
                self.long_done = True
                try:
                    self.press("long")
                except Exception as e:
                    print("encoder action:", e)


def start():
    if S.DEMO:
        return
    cfg()
    threading.Thread(target=S.keep_running, args=(Encoder().run,), daemon=True).start()



# ---- a touch wakes the player from standby even when the screen output is switched off
#      (then the browser gets no touches) – read the touch screen ourselves while in standby.
def _touch_devices():
    out = []
    for ev in glob.glob("/sys/class/input/event*"):
        try:
            absb = open(ev + "/device/capabilities/abs").read().split()
        except OSError:
            continue
        bits = 0
        for i, word in enumerate(reversed(absb)):
            bits |= int(word, 16) << (64 * i)
        if (bits >> 0x35) & 1 or (bits & 3) == 3:          # ABS_MT_POSITION_X, or plain ABS_X + ABS_Y
            out.append("/dev/input/" + os.path.basename(ev))
    return out


def touch_wake():
    while True:
        time.sleep(.5)
        if not SRC.STANDBY["on"] or S.DEMO:
            continue
        fds = []
        for d in _touch_devices():
            try:
                fds.append(os.open(d, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                pass
        try:
            for fd in fds:                       # forget touches from before the standby
                try:
                    while os.read(fd, SIZE * 64):
                        pass
                except (BlockingIOError, OSError):
                    pass
            while SRC.STANDBY["on"] and fds:
                r, _, _ = select.select(fds, [], [], 1)
                if r and time.time() - SRC.STANDBY["t"] > 1.5:
                    print("standby: touch – waking up")
                    SRC.standby(False)
                    break
                for fd in r:
                    try:
                        os.read(fd, SIZE * 64)
                    except (BlockingIOError, OSError):
                        pass
        finally:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass
