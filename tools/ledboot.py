#!/usr/bin/python3
"""boot animation on the LED strip, in step with the boot screen: the strip comes up as a faint
hairline, then a soft light glides along it from left to right every 3 s, fading in and out at the ends –
the same movement as the light under the "one" wordmark. Runs from early boot until the screen app starts
(the kiosk stops it); the player app leaves the strip alone while this runs (/run/uwaudio-ledboot)."""
import fcntl, json, math, os, signal, struct, time

DEV = "/dev/spidev0.0"
CFG = os.path.join(os.environ.get("UW_ETC", "/etc/uwaudio"), "config.json")
FLAG = "/run/uwaudio-ledboot"
FPS = 50
PERIOD = 3.0          # one glide, as on the boot screen (150 frames at 50 fps)
MAX_RUN = 150         # never longer than this (seconds)

LUT = []
for v in range(256):
    bits = 0
    for i in range(7, -1, -1):
        bits = (bits << 3) | (0b110 if v >> i & 1 else 0b100)
    LUT.append(bits.to_bytes(3, "big"))
RESET = bytes(90)


def load():
    try:
        c = (json.load(open(CFG)).get("light") or {})
    except (OSError, ValueError):
        return None
    if not c.get("enabled") or c.get("boot_anim") is False:
        return None
    n = max(1, min(150, int(c.get("leds", 14))))
    first = max(1, min(n, int(c.get("first", 1) or 1)))
    last = int(c.get("last", 0) or 0)
    last = n if not last else max(first, min(n, last))
    return {"n": n, "a": first - 1, "e": last, "bright": int(c.get("brightness", 50)),
            "order": {"GRB": (1, 0, 2), "RGB": (0, 1, 2), "BRG": (2, 0, 1)}.get(c.get("order", "GRB"), (1, 0, 2)),
            "rev": bool(c.get("reverse", False))}


def frame(c, level):
    """level: one 0..1 value per active LED -> soft warm white."""
    g = lambda x: int(255 * ((max(0.0, min(255.0, x)) / 255) ** 2.2) * c["bright"] / 100)
    base = (255, 236, 214)
    dark = LUT[0] * 3
    out = []
    for lv in level:
        col = [b * lv for b in base]
        out.append(b"".join(LUT[g(col[k])] for k in c["order"]))
    return RESET + dark * c["a"] + b"".join(out) + dark * (c["n"] - c["e"]) + RESET


def main():
    c = load()
    if not c:
        return
    for _ in range(100):                     # the SPI device may appear a moment after we start
        if os.path.exists(DEV):
            break
        time.sleep(.1)
    else:
        return
    fd = os.open(DEV, os.O_WRONLY)
    fcntl.ioctl(fd, 0x40046B04, struct.pack("I", 2_400_000))
    fcntl.ioctl(fd, 0x40016B01, struct.pack("B", 0))
    open(FLAG, "w").write(str(os.getpid()))
    stop = {"t": None}
    signal.signal(signal.SIGTERM, lambda *a: stop.update(t=stop["t"] or time.time()))
    signal.signal(signal.SIGINT, lambda *a: stop.update(t=stop["t"] or time.time()))
    m = c["e"] - c["a"]
    t0 = time.time()
    try:
        while True:
            t = time.time() - t0
            fade_out = 1.0
            if stop["t"] is not None:
                fade_out = 1 - (time.time() - stop["t"]) / .6
                if fade_out <= 0:
                    break
            if t > MAX_RUN:
                break
            line = min(1.0, t / 1.2) * .06                      # the faint hairline
            p = (t % PERIOD) / PERIOD                          # the gliding light
            e = math.sin(p * math.pi) * min(1.0, max(0.0, (t - .6) / 1.0))
            centre = -0.15 + p * 1.3                           # enters and leaves past the ends
            level = []
            for i in range(m):
                x = (i + .5) / m
                if c["rev"]:
                    x = 1 - x
                d = (x - centre) / .14
                level.append((line + math.exp(-d * d) * e) * fade_out)
            os.write(fd, frame(c, level))
            time.sleep(1 / FPS)
        os.write(fd, frame(c, [0] * m))
    finally:
        os.close(fd)
        try:
            os.remove(FLAG)
        except OSError:
            pass


if __name__ == "__main__":
    main()
