"""record a record – the turntable's sound goes into the library as FLAC files.

The sound is taken from the USB input itself (sources.LineIn), before the volume and the gain, and written to the
player's own storage while the record plays. Afterwards the recording is cut into songs: by the quiet grooves between
them, and – when the album is known – by its list of songs and their lengths (Deezer). The names come from the song
recognition or from what the user types in. Nothing is saved before the user has looked at the list; the raw recording
is deleted only when every file has been written and checked, or when the user throws it away.
Only for the user's own records and for private use."""
import ctypes, ctypes.util, heapq, json, math, os, queue, re, shutil, struct, threading, time
from collections import Counter

import sources as SRC
import system as S

try:
    import numpy as np
except ImportError:
    np = None

RATE = 48000
HOP = 2400                                   # the loudness is looked at in steps of 50 ms
QUIET_S = 10                                 # the needle is off the record for this long: the recording ends
FLAT = 2.5                                    # dB: how even the noise of the empty groove is
LONG = 400                                   # only silence longer than 20 s (record turned over) is cut away
MIN_FREE = 600 * 1024 * 1024
MAX_S = 3 * 3600
DIR = os.path.join(SRC.DATA, "vinylrec")
RAW, META = os.path.join(DIR, "side.raw"), os.path.join(DIR, "meta.json")
FM = {}                                      # file helpers of app.py: real, rw, dest_ok, folders, home, busy

_lock = threading.RLock()
R = {"state": "idle", "error": "", "artist": "", "album": "", "year": "", "tracks": [], "dest": "", "found": "", "prog": 0, "saved": "", "rev": 0}
_rec = {"q": None, "frames": 0, "peak": 0.0, "lv": 0.0, "loud_t": 0.0, "marks": [], "off_t": 0.0, "th": None,
        "acc": [], "accn": 0, "lev": [], "qs": 0, "floor": None, "breaks": [], "old": None}


# ----------------------------------------------------------------------- where to
def dests():
    out = []
    for f in FM["folders"]():
        n = f["name"]
        if not FM["dest_ok"](n):
            continue
        try:
            free = shutil.disk_usage(os.path.realpath(os.path.join(SRC.MUSIC_ROOT, n))).free
        except OSError:
            continue
        label = ""
        if n.startswith("usb-"):
            label = S.run("lsblk", "-no", "LABEL", "/dev/" + n[4:], timeout=4)[1].strip().splitlines()[:1]
            label = label[0].strip() if label else ""
        out.append({"id": n, "usb": n.startswith("usb-"), "label": label, "free": free})
    if not any(d["id"] == FM["home"] for d in out):
        out.insert(0, {"id": FM["home"], "usb": False, "label": "", "free": shutil.disk_usage(SRC.DATA).free})
    out.sort(key=lambda d: d["usb"])
    return out


def _dest(want=None):
    ids = [d["id"] for d in dests()]
    want = want or (S.CFG.get("linein") or {}).get("rec_dest") or ""
    if want in ids:
        return want
    return next((i for i in ids if i.startswith("usb-")), ids[0]) if want.startswith("usb-") else ids[0]


# ----------------------------------------------------------------------- recording
def short():
    """For the player's state (sent to every screen): is a recording on, how long already."""
    return {"state": R["state"], "t": int(_rec["frames"] / RATE)} if R["state"] != "idle" else None


def view():
    with _lock:
        out = {k: R[k] for k in ("state", "error", "artist", "album", "year", "tracks", "found", "prog", "saved", "rev")}
        rec = R["state"] == "rec"
        out.update(t=round(_rec["frames"] / RATE, 1), level=round(_rec["lv"], 3), running=SRC.LINE.running() and SRC.LINE.kind == "phono",
                   songs=[{"title": m["title"], "artist": m["artist"], "t": round(m["t"])} for i, m in enumerate(_rec["marks"])
                          if not i or m["title"] != _rec["marks"][i - 1]["title"]],
                   quiet=_rec["qs"] if rec and _rec["loud_t"] else 0, side=len(_rec["breaks"]) + 1,
                   recognize=SRC.LINE.recognize_on(), dest=R["dest"] or _dest(), dests=dests())
        return out


def _feed(raw):
    """Called for every block of the input (the sound thread): only hand it on, never wait."""
    q = _rec["q"]
    if q is None:
        return
    q.put(raw.tobytes())
    x = raw.reshape(-1, 2)
    pk = float(np.abs(x.astype(np.int32)).max(initial=0)) / 32768
    _rec["lv"] = max(pk, _rec["lv"] * .9)
    m = x.astype(np.float32).mean(axis=1) / 32768
    n = (len(m) - 8) // 120
    if n > 0:
        d = m[8:8 + n * 120] - m[:n * 120]                       # without rumble; the middle value: without clicks
        _rec["acc"].append(float(np.median((d * d).reshape(n, 120).mean(axis=1))))
    _rec["accn"] += len(m)
    if _rec["accn"] >= RATE:
        _second(10 * math.log10((sum(_rec["acc"]) / max(1, len(_rec["acc"]))) + 1e-12))
        _rec["acc"], _rec["accn"] = [], 0


def _second(v):
    """Once per second of sound: is there music, or only the groove / the lifted needle?"""
    lev = _rec["lev"]
    lev.append(v)
    top = float(np.percentile(lev, 75)) if len(lev) >= 8 else 0.0
    peak = float(np.percentile(lev, 95)) if len(lev) >= 8 else 0.0
    if len(lev) < 8 or peak - min(lev) < 18:                     # no difference between loud and quiet yet: no music so far
        _rec["qs"] = 0
        return
    ref = max(top, peak - 10)                                    # also when most of it was silence until now
    if v < ref - 18:
        _rec["qs"] += 1
        old = lev[:-_rec["qs"]]
        if old:
            _rec["floor"] = min(old)                             # the quietest second before this silence
    else:
        _rec["qs"] = 0
        _rec["loud_t"] = time.time()


def _over():
    """Silent for ten seconds, as quiet as the groove between the songs. A soft passage in the music is louder than that;
    when it is not certain (nothing to compare with), it waits longer."""
    q, lev = _rec["qs"], _rec["lev"]
    if not _rec["loud_t"] or q < QUIET_S:
        return False
    f = _rec["floor"]
    return q >= 30 or (f is not None and max(lev[-QUIET_S:]) < f + 7)


def _mark(song, age=0.0, offset=None):
    """The song recognition knows what is playing. age: seconds since it listened (10 s long); offset: how far into the song that was."""
    if R["state"] == "rec":
        t = _rec["frames"] / RATE - age
        _rec["marks"].append({"t": max(0.0, t - 5), "title": song.get("title", ""), "artist": song.get("artist", ""),
                              "album": song.get("album", ""), "st": None if offset is None else round(t - 10 - offset, 2)})


def _writer(q, mode="wb"):
    err = ""
    try:
        with open(RAW, mode, buffering=1 << 20) as f:
            n = 0
            while True:
                b = q.get()
                if b is None:
                    break
                f.write(b)
                _rec["frames"] += len(b) // 4
                n += len(b)
                if n > 20_000_000:                              # about every 100 s: really on the card
                    n = 0
                    f.flush(); os.fsync(f.fileno())
            f.flush(); os.fsync(f.fileno())
    except OSError as e:
        err = str(e)
        _rec["q"] = None
    _rec["werr"] = err


def _watch(q):
    """Ends the recording by itself: record over, input gone, card full, much too long."""
    while _rec["q"] is q:
        time.sleep(1)
        now = time.time()
        on = SRC.LINE.running() and SRC.LINE.kind == "phono"
        _rec["off_t"] = 0.0 if on else (_rec["off_t"] or now)
        why = ""
        if _rec["off_t"] and now - _rec["off_t"] > 90:
            why = "the turntable input was stopped"
        elif on and now - max(_rec["loud_t"], _rec["t0"]) > 240:
            why = "four minutes of silence"
        elif on and _over():
            why = "the record is over"
        elif _rec["frames"] > MAX_S * RATE:
            why = "three hours"
        elif shutil.disk_usage(DIR).free < MIN_FREE // 2:
            why = "the storage is full"
        if why and _rec["q"] is q:
            print("vinyl recording ended:", why, flush=True)
            try:
                stop()
            except ValueError:
                pass
            return


def start(dest=None):
    if np is None:
        raise ValueError("Recording is not possible on this player (numpy is missing).")
    if not SRC.LINE.device():
        raise ValueError("Plug the UFO202 (USB input) into the player first.")
    with _lock:
        if R["state"] in ("rec", "analyse", "save"):
            raise ValueError("A recording is already running.")
        if R["state"] == "review":
            raise ValueError("Save or delete the last recording first.")
        os.makedirs(DIR, exist_ok=True)
        _clear(); _last.clear(); _env.clear()
        if shutil.disk_usage(DIR).free < MIN_FREE * 2:
            raise ValueError("Not enough free space on the player.")
        R.update(state="rec", error="", artist="", album="", year="", tracks=[], dest=_dest(dest), found="", prog=0, saved="")
        S.update_config({"linein": {"rec_dest": R["dest"]}})
        q = queue.Queue()
        _rec.update(q=None, frames=0, peak=0.0, lv=0.0, loud_t=0.0, marks=[], off_t=0.0, t0=time.time(), werr="",
                    acc=[], accn=0, lev=[], qs=0, floor=None, breaks=[], old=None)
        _rec["th"] = threading.Thread(target=_writer, args=(q,), daemon=True, name="vinylrec")
        _rec["th"].start()
        _rec["q"] = q
        SRC.LINE.tap, SRC.LINE.mark = _feed, _mark
        threading.Thread(target=_watch, args=(q,), daemon=True).start()
    try:
        if not (SRC.LINE.running() and SRC.LINE.kind == "phono"):
            SRC.line_in("phono")
        elif SRC.LINE.song:                                    # already known before the recording started
            pass                                                 # the next answer of the recognition comes soon
    except Exception:
        discard()
        raise
    return view()


def more():
    """the other side of the record – goes on behind what is recorded already."""
    if not SRC.LINE.device():
        raise ValueError("Plug the UFO202 (USB input) into the player first.")
    with _lock:
        if R["state"] != "review" or not os.path.exists(RAW):
            raise ValueError("No recording to look at.")
        if shutil.disk_usage(DIR).free < MIN_FREE * 2:
            raise ValueError("Not enough free space on the player.")
        _save_meta()
        n = os.path.getsize(RAW) // 4
        os.truncate(RAW, n * 4)
        q = queue.Queue()
        _rec.update(q=None, frames=n, lv=0.0, loud_t=0.0, off_t=0.0, t0=time.time(), werr="", acc=[], accn=0, lev=[], qs=0, floor=None,
                    breaks=_rec["breaks"] + [n], old={"tracks": [dict(x) for x in R["tracks"]], "found": R["found"]})
        R.update(state="rec", error="")
        _rec["th"] = threading.Thread(target=_writer, args=(q, "ab"), daemon=True, name="vinylrec")
        _rec["th"].start()
        _rec["q"] = q
        SRC.LINE.tap, SRC.LINE.mark = _feed, _mark
        threading.Thread(target=_watch, args=(q,), daemon=True).start()
    try:
        if not (SRC.LINE.running() and SRC.LINE.kind == "phono"):
            SRC.line_in("phono")
    except Exception:
        discard()
        raise
    return view()


def _back():
    """Side B was not wanted after all: side A is still there as it was."""
    n, old = _rec["breaks"].pop(), _rec["old"]
    os.truncate(RAW, n * 4)
    _rec["frames"], _rec["old"] = n, None
    _rec["marks"] = [m for m in _rec["marks"] if m["t"] < n / RATE]
    R.update(state="review", tracks=old["tracks"], found=old["found"], rev=R["rev"] + 1)
    _save_meta()


def stop():
    with _lock:
        if R["state"] != "rec":
            raise ValueError("No recording is running.")
        q, _rec["q"] = _rec["q"], None
        SRC.LINE.tap = SRC.LINE.mark = None
        R["state"] = "analyse"
    if q is not None:
        q.put(None)
    _rec["th"].join(30)
    if _rec["werr"]:
        R["error"] = "The recording could not be written: " + _rec["werr"]
    if _rec["old"] and _rec["frames"] - _rec["breaks"][-1] < RATE * 15:
        _back()
        raise ValueError("The recording is too short (less than 15 seconds).")
    if _rec["frames"] < RATE * 15:
        discard()
        raise ValueError("The recording is too short (less than 15 seconds).")
    _save_meta()
    threading.Thread(target=_analyse, daemon=True).start()
    return view()


def _clear():
    for p in (RAW, META):
        try:
            os.remove(p)
        except OSError:
            pass


def discard():
    with _lock:
        if R["state"] == "save":
            raise ValueError("Saving – please wait.")
        q, _rec["q"] = _rec["q"], None
        SRC.LINE.tap = SRC.LINE.mark = None
        if q is not None:
            q.put(None)
            _rec["th"].join(10)
        if R["state"] == "rec" and _rec["old"]:                  # only side B is thrown away
            _back()
            return view()
        _clear(); _last.clear(); _env.clear()
        R.update(state="idle", error="", tracks=[], artist="", album="", found="")
        _rec["frames"], _rec["marks"], _rec["breaks"], _rec["old"] = 0, [], [], None
    return view()


def _save_meta():
    try:
        with open(META + ".new", "w") as f:
            json.dump({"done": R["state"] == "done", "marks": _rec["marks"], "breaks": _rec["breaks"], "frames": _rec["frames"], "r": {k: R[k] for k in ("artist", "album", "year", "tracks", "dest", "found")}}, f)
        os.replace(META + ".new", META)
    except OSError:
        pass


def recover():
    """After a restart: a recording that was not saved yet is still there."""
    if np is None or not os.path.exists(RAW):
        return
    n = os.path.getsize(RAW) // 4
    if n < RATE * 60:
        return _clear()
    _rec["frames"] = n
    m = {}
    try:
        with open(META) as f:
            m = json.load(f)
    except (OSError, ValueError):
        pass
    if m.get("done"):                                            # saved already
        _rec["frames"] = 0
        return _clear()
    _rec["marks"] = m.get("marks") or []
    r = m.get("r") or {}
    _rec["breaks"] = [int(x) for x in m.get("breaks") or []]
    if r.get("tracks") and n - (m.get("frames") or n) > RATE * 30:   # switched off while side B was being recorded
        _rec["breaks"].append(int(m["frames"]))
        _rec["old"] = {"tracks": r["tracks"], "found": r.get("found", "")}
        R.update(state="analyse", **{k: r.get(k, R[k]) for k in ("artist", "album", "year", "dest", "found")})
        threading.Thread(target=_analyse, daemon=True).start()
    elif r.get("tracks"):
        R.update(state="review", **{k: r.get(k, R[k]) for k in ("artist", "album", "year", "tracks", "dest", "found")})
    else:
        R["state"] = "analyse"
        threading.Thread(target=_analyse, daemon=True).start()


# ----------------------------------------------------------------------- cutting it into songs
def _envelope(path):
    """Loudness (dB, without the rumble of the turntable) and highest sample of every 50 ms."""
    x = np.memmap(path, dtype=np.int16, mode="r")
    n = len(x) // 2 // HOP
    e, pk = np.empty(n, np.float32), np.empty(n, np.float32)
    step = 200
    for i in range(0, n, step):
        k = min(step, n - i)
        b = np.asarray(x[i * HOP * 2:(i + k) * HOP * 2], dtype=np.float32).reshape(-1, 2) / 32768
        pk[i:i + k] = np.abs(b).max(axis=1).reshape(k, HOP).max(axis=1)
        m = b.mean(axis=1)
        d = np.zeros_like(m)
        d[8:] = m[8:] - m[:-8]                                   # takes away what is below ~300 Hz: hum and rumble
        # the middle value of 2.5 ms pieces: a click of the record lasts less than that and does not count
        e[i:i + k] = 10 * np.log10(np.median((d * d).reshape(k, HOP // 120, 120).mean(axis=2), axis=1) + 1e-12)
    return e, pk


def _smooth(e, w):
    p = np.concatenate([[0.0], np.cumsum(10 ** (e.astype(np.float64) / 10))])
    n = len(e)
    a = np.clip(np.arange(n) - w // 2, 0, n)
    b = np.clip(a + w, 0, n)
    return 10 * np.log10((p[b] - p[a]) / np.maximum(b - a, 1) + 1e-12)


def _runs(mask):
    d = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def _gaps(e):
    """Quiet places: (from, to, depth in dB, sure) in steps of 50 ms, and how loud the empty groove is.
    first the noise of the empty groove is found, then every place that is as quiet as that – also after a
    fade-out and before a soft beginning."""
    n = len(e)
    s, m = _smooth(e, 6), _smooth(e, 14)
    q = 400                                                      # how loud the music around is: 20-second pieces
    loud = np.array([np.percentile(m[i:i + q], 90) for i in range(0, n, q)])
    top = float(np.percentile(m, 75))
    loud = np.maximum(loud, top - 14)                            # not lost in a long silence
    lo = np.interp(np.arange(n), np.arange(len(loud)) * q + q / 2, loud)
    c = []
    for a, b in _runs(m < lo - 9):
        for i in _dips(m, a, b):
            v = float(m[i])
            x, y = i, i
            while x > 0 and s[x - 1] < v + 5:
                x -= 1
            while y < n - 1 and s[y + 1] < v + 5:
                y += 1
            if y - x >= 8:
                c.append([x, y + 1, float(lo[i]) - v, v, _even(e, x, y + 1, v)])
    c.sort(key=lambda g: g[3])
    out = []
    for g in c:                                                  # the deeper one counts, with its own edges
        if not any(g[0] < h[1] and h[0] < g[1] for h in out):
            out.append(g)
    out.sort()
    # the empty groove: even, deep, music on both sides within 25 seconds; it always hisses at the same level, so the
    # lowest level that shows up at least twice is taken (the lifted needle alone is quieter, a soft passage louder)
    ground, v, still = None, [], []
    for g in out:
        if g[4] > FLAT:
            continue
        if g[1] - g[0] > 130:
            still.append(g[3])
        elif g[2] >= 10:
            a, b = m[max(0, g[0] - 500):g[0]], m[g[1]:g[1] + 500]
            if len(a) > 100 and len(b) > 100 and np.percentile(a, 80) > g[3] + 10 and np.percentile(b, 80) > g[3] + 10:
                v.append(g[3])
    for x in sorted(v):
        near = [y for y in v + still if abs(y - x) < 3]
        if len(near) >= 2:
            ground = float(np.median([y for y in v + still if x - 1 < y < x + 3]))
            break
    else:
        if v:
            ground = min(v)
    if ground is not None and still and ground > min(still) + 20:   # far above the silence: that was only a soft passage
        ground = None
    res = []
    for g in out:
        sure = ground is not None and g[2] >= 9 and g[3] <= ground + 4 and g[4] <= FLAT + .5
        if sure:                                                 # exactly the part that is as quiet as the groove
            r = [(a, b) for a, b in _runs(s[g[0]:g[1]] < max(ground + 6, g[3] + 4))]
            a, b = max(r, key=lambda x: x[1] - x[0]) if r else (0, g[1] - g[0])
            sure = b - a >= 12
            if sure and g[1] - g[0] <= 130:
                g = [g[0] + a, g[0] + b] + g[2:]
        res.append((int(g[0]), int(g[1]), float(g[2]), bool(sure)))
    return res, ground


def _even(e, a, b, v):
    """How even the sound is in the quietest half second (dB between its softer and louder moments): the empty groove
    hisses evenly, music that dies away or breathes does not."""
    best = 99.0
    for i in range(a, max(a + 1, b - 9), 2):
        k = e[i:i + 10]
        if len(k) >= 6 and np.median(k) < v + 3:
            q = np.percentile(k, (15, 85))
            best = min(best, float(q[1] - q[0]))
    return best


def _dips(m, a, b):
    """The deepest places of a quiet stretch: one in a short one, several (6 s apart) in a long one."""
    if b - a < 160:
        return [a + int(m[a:b].argmin())]
    r = []
    for k in np.argsort(m[a:b], kind="stable")[::1]:
        i = a + int(k)
        if m[i] > m[a:b].min() + 9 or len(r) >= 12:
            break
        if all(abs(i - x) > 120 for x in r):
            r.append(i)
    return r


def _sides(e, ground, breaks=()):
    """The parts with music between long silences (needle up, record turned over)."""
    n = len(e)
    s = _smooth(e, 14)
    top = float(np.percentile(s, 75))
    quiet = s < (min(top - 14, ground + 5) if ground is not None else top - 25)
    # short knocks (needle down, clicks in the last groove) are no music
    for a, b in _runs(~quiet):
        if b - a < 30:
            quiet[a:b] = True
    out, last = [], None
    cuts = [int(x // HOP) for x in breaks]                       # where side B was added
    for c in cuts:
        quiet[max(0, c - 1):c + 1] = True
    for a, b in _runs(~quiet):
        if last is not None and a - last[1] < LONG and not any(last[1] <= c <= a for c in cuts):              # a pause between songs or a very soft passage: nothing is left out
            last[1] = b
        else:
            last = [a, b]
            out.append(last)
    sides = []
    for a, b in out:
        if b - a < 300:                                          # less than 15 s
            continue
        # give the soft beginning and the fade-out back
        base = float(np.percentile(s[max(0, a - 200):a + 1], 20)) if a > 20 else -90.0
        if ground is not None:                                   # the groove before the first note is no music
            base = max(base, ground)
        lim = max(0, a - 60)
        while a > lim and s[a - 1] > base + 3 and s[a - 1] > top - 40:
            a -= 1
        base = float(np.percentile(s[b - 1:b + 200], 20)) if b < n - 20 else -90.0
        if ground is not None:
            base = max(base, ground)
        lim = min(n, b + 60)
        while b < lim and s[b] > base + 3 and s[b] > top - 40:
            b += 1
        sides.append((int(max(0, a - 10)), int(min(n, b + 40))))
    return sides or [(0, n)]


def _fold(s):
    s = re.sub(r"[\(\[].*?[\)\]]", " ", s or "")
    s = re.split(r"\s[-–]\s(?=.*(remaster|version|mono|stereo|live|mix|edit))", s, flags=re.I)[0]
    return SRC._fold(s)


def _end(g):
    """End of a song before a quiet place: at most two seconds of silence stay, the next song starts right before its first note."""
    return g[0] + 40 if g[1] - g[0] > 50 else g[1] - 5


def _starts(marks, e):
    """Where the songs began, from the song recognition: it also tells how far into the song it was listening.
    {folded title: (step, title)} – moved to the quietest moment close by."""
    by = {}
    for x in marks:
        if x.get("st") is not None:
            by.setdefault(_fold(x["title"]), []).append(x)
    m, out = _smooth(e, 10), {}
    for k, v in by.items():
        t = float(np.median([x["st"] for x in v])) / .05
        near = [x["st"] / .05 for x in v if abs(x["st"] / .05 - t) < 120]
        if not near or t < 100 or t > len(e) - 100:
            continue
        t = int(sum(near) / len(near))
        a, b = max(0, t - 80), min(len(e), t + 60)
        i = a + int(m[a:b].argmin())
        out[k] = i if m[i] < np.median(m[a:b]) - 4 else t
    return out


def _cuts(a, b, gaps, st):
    """Possible cuts of a side: [end of the song, start of the next one, price, folded title that starts here]."""
    c = [[_end(g), g[1] - 5, 0.0 if g[3] else 1.3, None] for g in gaps if g[0] > a + 200 and g[1] < b - 200]
    mid = [(g[0] + g[1]) / 2 for g in gaps if g[0] > a + 200 and g[1] < b - 200]
    for k, t in st.items():
        if not a + 300 < t < b - 300:
            continue
        near = [i for i, x in enumerate(mid) if abs(x - t) < 100 or abs(c[i][1] - t) < 100]
        if near:
            i = min(near, key=lambda i: (c[i][2], abs(mid[i] - t)))
            c[i][2], c[i][3] = min(c[i][2], .2), k
        else:
            c.append([t, t, .4, k])
    c.sort()
    return c


def _by_gaps(sides, gaps, st):
    tr = []
    for a, b in sides:
        p = a
        for x in _cuts(a, b, gaps, st):
            if x[2] < 1 and x[0] - p > 500 and b - x[1] > 300:    # songs shorter than 25 s: rather a soft passage
                tr.append([p, x[0], None]); p = x[1]
        tr.append([p, b, None])
    return tr


def _by_list(sides, gaps, tl, marks, st):
    """Lay the album's list of songs over the recording. Returns (songs, how well it fits – smaller is better).
    the quiet places of the record decide, the lengths only help: other pressings have other lengths."""
    N = len(tl)
    names = [_fold(x["title"]) for x in tl]
    D = [x["dur"] / .05 for x in tl]
    ms = [(m["t"] / .05, _fold(m["title"])) for m in marks if _fold(m["title"]) in names]
    ways = [(0.0, -1, [])]                                       # all sides together: (price, last song used, pieces)

    def length(L, d):
        r = abs(L - d) / d
        return min(2.2, max(0.0, r - .025) * 6) if abs(L - d) > 60 else 0.0
    for a, b in sides:
        cuts = _cuts(a, b, gaps, st)

        def inside(p, q, j, exact):
            v = 0.0
            for g in gaps:
                if g[3] and p + 100 < g[0] and g[1] < q - 100:
                    v += 1.4 if exact else 2.6                     # a silence in the middle of a song is rare
            seen = {nm for t, nm in ms if p + 60 < t < q}
            return v + sum(3.0 for nm in seen if nm != names[j]) - (1.0 if names[j] in seen else 0)
        # best[(place, next song)] = (price, first song, pieces)
        opts, best = {}, {(a, j, j): (0.0, []) for j in range(N)}
        order, seen_ = [(a, j, j) for j in range(N)], set()       # always the earliest place first
        low = {}
        while order:
            key0 = heapq.heappop(order)
            if key0 in seen_:
                continue
            seen_.add(key0)
            p, j, j0 = key0
            cost, pieces = best[key0]
            if cost > low.get(p, 1e9) + 9:                        # hopeless
                continue
            low[p] = min(cost, low.get(p, 1e9))
            if j >= N:
                continue
            d = D[j]
            # the side ends with this song (also when it was stopped too early)
            L = b - p
            v = cost + (length(L, d) if L > d or L > d * .8 else 1.2) + inside(p, b, j, length(L, d) == 0)
            if (j0, j) not in opts or v < opts[j0, j][0]:
                opts[j0, j] = (v, pieces + [[p, b, j]])
            nxt = [(x[0], x[1], x[2] if x[3] is None or j + 1 < N and x[3] == names[j + 1] else 2.5) for x in cuts if x[0] > p + 200]
            if p + d < b - 200 and not any(x[2] < .5 and abs(x[0] - p - d) < d * .12 for x in cuts):
                nxt.append((int(p + d), int(p + d), 3.0))         # nothing to be seen or heard: cut by the length
            for q, r, price in nxt:
                L = q - p
                if L > d * 1.7 + 400:
                    continue
                lc = length(L, d)
                if p == a and a == sides[0][0] and L < d:         # recording started in the middle of the song
                    lc = min(lc, .8)
                v = cost + price + lc + inside(p, q, j, lc == 0)
                key = (r, j + 1, j0)
                if key not in best or v < best[key][0]:
                    best[key] = (v, pieces + [[p, q, j]]); heapq.heappush(order, key)
        nx = {}
        for pts, used, tr0 in ways:
            for (j0, j), (v, tr) in opts.items():
                w = pts + v + (0 if j0 == used + 1 else 5 if j0 <= used else 1.2)   # side B does not start with the songs of side A
                if j not in nx or w < nx[j][0]:
                    nx[j] = (w, j, tr0 + tr)
        ways = list(nx.values()) or ways
    price, _, tr = min(ways, key=lambda w: w[0])
    return tr, price


def _jget(url):
    return json.loads(SRC._get(url, 8)[0])


def album_list(artist, album):
    """The songs of an album with their lengths: [{"title", "artist", "dur"}], year, name – from Deezer. The candidates best first."""
    art, alb = SRC._clean(artist), SRC._clean(re.sub(r"\(vinyl\)", "", album, flags=re.I))
    if not alb:
        return []
    fa, fb = SRC._fold(art), SRC._fold(alb)
    c = []
    for h in SRC._deezer_albums((art + " " + alb).strip(), 12):
        ha, ht = SRC._fold((h.get("artist") or {}).get("name", "")), h.get("title", "")
        if fa and not (fa in ha or ha in fa):
            continue
        ft = _fold(ht)
        if not (fb in ft or ft in fb):
            continue
        c.append(((ft != fb), SRC._fold(ht) != fb, h.get("nb_tracks") or 99, h))
    c.sort(key=lambda x: x[:3])
    out = []
    for *_, h in c[:4]:
        try:
            d = _jget(f"https://api.deezer.com/album/{int(h['id'])}")
            tl = [{"title": x.get("title", ""), "artist": (x.get("artist") or {}).get("name", ""), "dur": int(x.get("duration") or 0)}
                  for x in (d.get("tracks") or {}).get("data") or []]
            if tl and all(x["dur"] > 5 for x in tl):
                out.append({"tl": tl, "year": (d.get("release_date") or "")[:4], "title": d.get("title", ""),
                            "artist": (d.get("artist") or {}).get("name", "")})
        except Exception as e:
            print("vinyl album list:", e, flush=True)
    return out


_env = {}


def _analyse(artist=None, album=None):
    try:
        if _env.get("n") != _rec["frames"]:
            e, pk = _envelope(RAW)
            g, ground = _gaps(e)
            _env.update(n=_rec["frames"], e=e, pk=pk, gaps=g, ground=ground, sides=_sides(e, ground, _rec["breaks"]))
        gaps, sides, marks = _env["gaps"], _env["sides"], _rec["marks"]
        if album is None and _rec["old"] and R["album"]:       # side B of an album that is known already
            artist, album = R["artist"], re.sub(r"\s*\(vinyl\)", "", R["album"], flags=re.I)
        typed = album is not None
        if not typed:
            al = Counter((m["artist"], m["album"]) for m in marks if m.get("album"))
            ar = Counter(m["artist"] for m in marks if m.get("artist"))
            artist = ar.most_common(1)[0][0] if ar else ""
            tries = [k for k, _ in al.most_common(3)]
        else:
            tries = [(artist, album)]
        st = _starts(marks, _env["e"])
        plain = _by_gaps(sides, gaps, st)
        best, info = None, None
        for a, b in tries:
            try:
                cands = album_list(a, b)
            except Exception as ex:
                print("vinyl album search:", ex, flush=True)
                cands = []
            for c in cands:
                tr, sc = _by_list(sides, gaps, c["tl"], marks, st)
                if best is None or sc < best[1] - .3:
                    best, info = (tr, sc), c
        if best and (typed or best[1] < 1.4 * len(best[0])):
            tr, tl = best[0], info["tl"]
        else:
            tr, tl, info = plain, None, None
        tracks = []
        for i, (a, b, j) in enumerate(tr):
            it = {"s": round(a * .05, 2), "e": round(b * .05, 2), "on": True, "title": "", "artist": "", "n": i + 1}
            if j is not None and tl:
                it.update(title=tl[j]["title"], artist=tl[j]["artist"], n=j + 1)
            else:
                k = [m for m in marks if it["s"] <= m["t"] < it["e"]]
                if k:
                    t, x = Counter((m["title"], m["artist"]) for m in k).most_common(1)[0][0]
                    it.update(title=t, artist=x)
            tracks.append(it)
        old, _rec["old"] = _rec["old"], None
        keep = old and (old["found"] == "list" or any(x["title"] for x in old["tracks"]))
        if keep:                                               # side A stays as the user left it, side B comes behind it
            c = _rec["breaks"][-1] / RATE
            new = [x for x in tracks if x["e"] > c + 1]
            if not tl:
                k = max([x["n"] for x in old["tracks"]] + [0])
                for i, x in enumerate(new):
                    x["n"] = k + i + 1
            tracks = old["tracks"] + new
        with _lock:
            if keep and R["album"]:
                R["found"] = "list" if tl else old["found"]
            elif info:
                R.update(artist=info["artist"], album=info["title"] + " (Vinyl)", year=info["year"], found="list")
            else:
                if not typed:
                    R.update(artist=artist, album=(tries[0][1] + " (Vinyl)") if tries else "")
                R["found"] = "none" if typed else ("songs" if any(x["title"] for x in tracks) else "")
            R.update(tracks=tracks, state="review", rev=R["rev"] + 1)
        _save_meta()
    except Exception as ex:
        print("vinyl analyse:", repr(ex), flush=True)
        with _lock:
            R.update(state="review", error="The recording could not be cut into songs.",
                     tracks=[{"s": 0, "e": round(_rec["frames"] / RATE, 2), "on": True, "title": "", "artist": "", "n": 1}])


def find(artist, album):
    """The user typed the album: look up its songs and cut again."""
    with _lock:
        if R["state"] != "review":
            raise ValueError("No recording to look at.")
        if not (album or "").strip():
            raise ValueError("Type in the album's name first.")
        R.update(state="analyse", artist=artist.strip(), album=album.strip())
    threading.Thread(target=_analyse, args=(artist.strip(), album.strip()), daemon=True).start()
    return view()


_last = {}


def reopen():
    """back to the list of a recording that was saved already."""
    with _lock:
        if R["state"] != "done" or not os.path.exists(RAW):
            raise ValueError("No recording to look at.")
        _last["again"] = True
        R.update(state="review", rev=R["rev"] + 1)
        _save_meta()
    return view()


def load(dirs, artist="", album=""):
    """Take saved recordings (folders below the music folder) back as one recording, one folder after the other = side A, B …"""
    with _lock:
        if R["state"] not in ("idle", "done"):
            raise ValueError("Save or delete the last recording first.")
        os.makedirs(DIR, exist_ok=True)
        _clear(); _last.clear(); _env.clear()
        R.update(state="analyse", error="", artist=artist, album=album, year="", tracks=[], dest=_dest(), found="", prog=0, saved="")
        _rec.update(frames=0, marks=[], breaks=[], old=None)

    def run():
        try:
            n = 0
            with open(RAW, "wb") as f:
                for i, d in enumerate(dirs):
                    if i:
                        _rec["breaks"].append(n)
                    p = FM["real"](d)
                    for x in sorted(os.listdir(p)):
                        if x.endswith(".flac"):
                            n += read_flac(os.path.join(p, x), f)
            _rec["frames"] = n
            _save_meta()
        except Exception as e:
            print("vinyl load:", repr(e), flush=True)
            R["state"] = "idle"
            return
        _analyse(artist or None, album or None)
    threading.Thread(target=run, daemon=True).start()
    return view()


def envelope():
    """For finding faults: the loudness curve and what was found in it."""
    e = _env.get("e")
    if e is None:
        return {}
    k = len(e) // 4 * 4
    return {"n": len(e), "e": [int(x) for x in np.rint(np.asarray(e))], "gaps": _env["gaps"], "sides": _env["sides"], "ground": _env.get("ground"),
            "marks": _rec["marks"], "breaks": _rec["breaks"], "k": k}


def edit(b):
    with _lock:
        if R["state"] != "review":
            raise ValueError("No recording to look at.")
        end = _rec["frames"] / RATE
        R["rev"] += 1
        for k in ("artist", "album", "year"):
            if k in b:
                R[k] = str(b[k])[:200].strip()
        if "dest" in b:
            R["dest"] = _dest(b["dest"])
            S.update_config({"linein": {"rec_dest": R["dest"]}})
        if "tracks" in b:
            tr = []
            for i, x in enumerate(b["tracks"][:200]):
                s, e = max(0.0, float(x["s"])), min(end, float(x["e"]))
                if e - s < 1:
                    continue
                tr.append({"s": s, "e": e, "on": bool(x.get("on", True)), "title": str(x.get("title", ""))[:200].strip(),
                           "artist": str(x.get("artist", ""))[:200].strip(), "n": int(x.get("n") or i + 1)})
            if tr:
                R["tracks"] = tr
        _save_meta()
    return view()


# ----------------------------------------------------------------------- FLAC
_lib = None


def _flac():
    """libFLAC – always there, MPD needs it."""
    global _lib
    if _lib is None:
        for n in (ctypes.util.find_library("FLAC"), "libFLAC.so.14", "libFLAC.so.12", "libFLAC.so.8", "libFLAC.so"):
            try:
                _lib = ctypes.CDLL(n) if n else None
                if _lib:
                    break
            except OSError:
                continue
        if _lib is None:
            raise ValueError("The FLAC library is missing on this player.")
        v, i, p = ctypes.c_void_p, ctypes.c_int, "FLAC__stream_encoder_"
        for name, res, args in (("new", v, []), ("delete", None, [v]), ("finish", i, [v]), ("get_state", i, [v]),
                                ("set_channels", i, [v, ctypes.c_uint32]), ("set_bits_per_sample", i, [v, ctypes.c_uint32]),
                                ("set_sample_rate", i, [v, ctypes.c_uint32]), ("set_compression_level", i, [v, ctypes.c_uint32]),
                                ("set_verify", i, [v, i]), ("set_total_samples_estimate", i, [v, ctypes.c_uint64]),
                                ("set_metadata", i, [v, ctypes.POINTER(v), ctypes.c_uint32]),
                                ("init_file", i, [v, ctypes.c_char_p, v, v]),
                                ("process_interleaved", i, [v, v, ctypes.c_uint32])):
            f = getattr(_lib, p + name)
            f.restype, f.argtypes = res, args
        _lib.FLAC__metadata_object_new.restype, _lib.FLAC__metadata_object_new.argtypes = v, [i]
        _lib.FLAC__metadata_object_delete.restype, _lib.FLAC__metadata_object_delete.argtypes = None, [v]
    return _lib


def read_flac(path, out):
    """Decode a FLAC file (16 bit, stereo) into an open raw file; gives the number of frames."""
    L, D = _flac(), "FLAC__stream_decoder_"
    v = ctypes.c_void_p
    getattr(L, D + "new").restype = v
    total = [0]
    P = ctypes.POINTER(ctypes.c_int32)

    def on_data(dec, frame, buf, c):
        n = ctypes.c_uint32.from_address(frame).value
        a = np.stack([np.ctypeslib.as_array(buf[k], (n,)) for k in (0, 1)], 1)
        out.write(a.astype(np.int16).tobytes()); total[0] += n
        return 0
    W = ctypes.CFUNCTYPE(ctypes.c_int, v, v, ctypes.POINTER(P), v)(on_data)
    E = ctypes.CFUNCTYPE(None, v, ctypes.c_int, v)(lambda *_: None)
    for n, res, args in (("init_file", ctypes.c_int, [v, ctypes.c_char_p, v, v, v, v]), ("process_until_end_of_stream", ctypes.c_int, [v]),
                         ("finish", ctypes.c_int, [v]), ("delete", None, [v])):
        f = getattr(L, D + n); f.restype, f.argtypes = res, args
    d = getattr(L, D + "new")()
    try:
        if getattr(L, D + "init_file")(d, os.fsencode(path), ctypes.cast(W, v), None, ctypes.cast(E, v), None) != 0:
            raise OSError("Can't read " + path)
        getattr(L, D + "process_until_end_of_stream")(d)
        getattr(L, D + "finish")(d)
    finally:
        getattr(L, D + "delete")(d)
    return total[0]


def _tag_block(tags, pic):
    def s(x):
        b = x.encode("utf-8")
        return struct.pack("<I", len(b)) + b
    vc = s("One Audio Player") + struct.pack("<I", len(tags)) + b"".join(s(f"{k}={v}") for k, v in tags)
    blocks = [(4, vc)]
    if pic:
        data, mime = pic
        m = mime.encode()
        blocks.append((6, struct.pack(">I", 3) + struct.pack(">I", len(m)) + m + struct.pack(">IIIIII", 0, 0, 0, 0, 0, len(data)) + data))
    return blocks


def write_flac(path, blocks, tags, pic=None, rate=RATE, total=0, level=5):
    """blocks: int16 arrays (n, 2). The file is checked while it is written (libFLAC "verify")."""
    L = _flac()
    meta = _tag_block(tags, pic)
    need = sum(4 + len(b) for _, b in meta) + 4096
    E = "FLAC__stream_encoder_"
    enc = getattr(L, E + "new")()
    pad = L.FLAC__metadata_object_new(1)
    ctypes.c_uint32.from_address(pad + 8).value = need               # FLAC__StreamMetadata.length: room for our own tags
    try:
        ok = (getattr(L, E + "set_channels")(enc, 2) and getattr(L, E + "set_bits_per_sample")(enc, 16)
              and getattr(L, E + "set_sample_rate")(enc, rate) and getattr(L, E + "set_compression_level")(enc, level)
              and getattr(L, E + "set_verify")(enc, 1) and getattr(L, E + "set_total_samples_estimate")(enc, total)
              and getattr(L, E + "set_metadata")(enc, (ctypes.c_void_p * 1)(pad), 1))
        if not ok or getattr(L, E + "init_file")(enc, os.fsencode(path), None, None) != 0:
            raise OSError("The file could not be created.")
        for x in blocks:
            a = np.ascontiguousarray(x, dtype=np.int32)
            if not getattr(L, E + "process_interleaved")(enc, a.ctypes.data, len(a)):
                raise OSError("Writing failed (drive full or pulled out?).")
        if not getattr(L, E + "finish")(enc):
            raise OSError("Writing failed (drive full or pulled out?).")
    finally:
        getattr(L, E + "delete")(enc)
        L.FLAC__metadata_object_delete(pad)
    with open(path, "r+b") as f:
        head = f.read(4 + 4 + 34)
        if head[:4] != b"fLaC":
            raise OSError("Not a FLAC file.")
        end, last = 42, bool(head[4] & 0x80)
        while not last:
            f.seek(end)
            h = f.read(4)
            last = bool(h[0] & 0x80)
            end += 4 + int.from_bytes(h[1:4], "big")
        room = end - 42 - sum(4 + len(b) for _, b in meta) - 4
        if room < 0:
            raise OSError("No room for the tags.")
        f.seek(42)
        for t, b in meta:
            f.write(bytes([t]) + len(b).to_bytes(3, "big") + b)
        f.write(bytes([0x81]) + room.to_bytes(3, "big") + b"\0" * room)
        f.flush(); os.fsync(f.fileno())


# ----------------------------------------------------------------------- saving
def _name(s, fallback):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", s or "").strip(" .-")[:90].strip(" .")
    return s or fallback


def save(b):
    edit(b)
    with _lock:
        if R["state"] != "review":
            raise ValueError("No recording to look at.")
        if FM["busy"]():
            raise ValueError("A copy is already running.")
        tr = [x for x in R["tracks"] if x["on"]]
        if not tr:
            raise ValueError("No song is selected.")
        dest = R["dest"] or _dest()
        need = int(sum(x["e"] - x["s"] for x in tr) * RATE * 4 * .8) + 30_000_000
        free = next((d["free"] for d in dests() if d["id"] == dest), 0)
        if free < need:
            raise ValueError("Not enough free space there.")
        R.update(state="save", prog=0, error="")
    threading.Thread(target=_save, args=(tr, dest), daemon=True).start()
    return view()


def _save(tr, dest):
    artist, album = R["artist"] or "Unknown artist", R["album"] or "Vinyl " + time.strftime("%Y-%m-%d %H.%M")
    folder, rw, tmp = None, False, None
    try:
        cover = None
        try:
            clean = re.sub(r"\s*\(vinyl\)", "", album, flags=re.I)
            cover = SRC.album_cover_online(artist, clean) if R["artist"] and R["album"] else None
            if cover and len(cover[0]) > 6_000_000:
                cover = None
        except Exception as e:
            print("vinyl cover:", e, flush=True)
        FM["rw"](dest, True); rw = True
        base = os.path.join(FM["real"](dest, True), _name(artist, "Unknown artist"))
        folder, k = os.path.join(base, _name(album, "Vinyl")), 2
        while os.path.exists(folder):
            folder = os.path.join(base, _name(album, "Vinyl") + f" {k}"); k += 1
        tmp = folder + ".part"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        x = np.memmap(RAW, dtype=np.int16, mode="r")
        x = x[:len(x) // 2 * 2].reshape(-1, 2)
        pk = _env.get("pk")
        if pk is None or _env.get("n") != _rec["frames"]:
            pk = _envelope(RAW)[1]
        top = max(float(pk[int(t["s"] / .05):max(int(t["s"] / .05) + 1, int(math.ceil(t["e"] / .05)))].max(initial=0)) for t in tr)
        gain = min(10 ** (30 / 20), .89 / max(top, 1e-4))          # one gain for the whole record: loudest moment at -1 dB
        gain = max(gain, 1.0) if top < .99 else 1.0
        done, total = 0.0, sum(t["e"] - t["s"] for t in tr)
        nums = [t["n"] for t in tr]
        if len(set(nums)) != len(nums):
            nums = list(range(1, len(tr) + 1))
        for i, t in enumerate(tr):
            a, b = int(t["s"] * RATE), min(len(x), int(t["e"] * RATE))
            f_in = not (i and abs(tr[i - 1]["e"] - t["s"]) < .02)      # songs that run into each other stay joined
            f_out = not (i + 1 < len(tr) and abs(tr[i + 1]["s"] - t["e"]) < .02)

            def blocks(a=a, b=b, f_in=f_in, f_out=f_out):
                nonlocal done
                step, F = RATE * 5, RATE // 20
                for p in range(a, b, step):
                    q = min(b, p + step)
                    y = np.asarray(x[p:q], dtype=np.float32) * gain
                    if f_in and p < a + F:
                        m = min(len(y), a + F - p)
                        y[:m] *= ((np.arange(m) + p - a) / F)[:, None]
                    if f_out and q > b - F:
                        m = min(len(y), q - (b - F))
                        y[-m:] *= ((b - np.arange(q - m, q)) / F)[:, None]
                    yield np.clip(np.rint(y), -32768, 32767).astype(np.int32)
                    done += (q - p) / RATE
                    R["prog"] = round(done / total * 100)
            title = t["title"] or f"Track {nums[i]}"
            tags = [("TITLE", title), ("ARTIST", t["artist"] or artist), ("ALBUMARTIST", artist), ("ALBUM", album),
                    ("TRACKNUMBER", str(nums[i])), ("MEDIA", "Vinyl")] + ([("DATE", R["year"])] if R["year"] else [])
            write_flac(os.path.join(tmp, _name(f"{nums[i]:02d} - {title}", f"{nums[i]:02d}") + ".flac"), blocks(), tags, cover, total=b - a)
        if cover:
            with open(os.path.join(tmp, "cover." + ("png" if "png" in cover[1] else "jpg")), "wb") as f:
                f.write(cover[0])
        for d, _, fs in os.walk(tmp):
            for n in [""] + fs:
                try:
                    os.chmod(os.path.join(d, n), 0o664 if n else 0o775)
                except OSError:
                    pass
        files = sorted(os.listdir(tmp))
        old = _last if _last.get("again") and _last.get("dest") == dest else None
        if old:                                                  # cut again: takes the place of the first try
            for n in old["files"]:
                try:
                    os.remove(os.path.join(old["folder"], n))
                except OSError:
                    pass
            try:
                os.rmdir(old["folder"])
                first = os.path.join(base, _name(album, "Vinyl"))
                folder = first if not os.path.exists(first) else folder
            except OSError:
                pass
        os.rename(tmp, folder)
        tmp = None
        if hasattr(os, "sync"):
            os.sync()
        if len([n for n in os.listdir(folder) if n.endswith(".flac")]) != len(tr):
            raise OSError("Not every song was written.")
        with _lock:
            _last.update(folder=folder, files=files, dest=dest)
            R.update(state="done", saved=album, error="")        # the recording itself stays until the next one: it can be cut again
        _save_meta()
        print(f"vinyl: saved {len(tr)} songs to {dest}, gain {20 * math.log10(gain):.1f} dB", flush=True)
    except Exception as e:
        print("vinyl save:", repr(e), flush=True)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                os.rmdir(os.path.dirname(tmp))                  # the artist folder, only when it is empty
            except OSError:
                pass
        with _lock:
            R.update(state="review", error=str(e) or "Saving failed.")
    if rw:
        try:
            FM["rw"](dest, False)
        except Exception as e:
            print("vinyl: read-only again:", e, flush=True)
    try:
        SRC.update_library()
    except Exception:
        pass
