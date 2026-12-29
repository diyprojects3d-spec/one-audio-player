"""a CD drive on USB – play an audio CD, copy it into the library as FLAC, eject it.

The sound is read from the disc by the player itself (Linux' own "read CD" command, no extra program). MPD plays it
through /api/cd/<disc>/<track>. The names come from the open MusicBrainz database (the disc is recognised by the
positions of its songs), the cover from the Cover Art Archive or like every other cover of the player.
Copying reads carefully: the drive tells which samples it could not read for certain (C2), those places are read again.
There is no way around copy protection in here: a disc that cannot be read the normal way is not copied.
Only for the user's own CDs and for private use."""
import base64, ctypes, glob, hashlib, json, os, re, shutil, struct, threading, time, urllib.error, urllib.parse, urllib.request
import itertools
from collections import deque

try:
    import fcntl
except ImportError:                          # (tests on another system)
    fcntl = None

import sources as SRC
import system as S
import vinyl as VIN

np = VIN.np
FRAME, FPS = 2352, 75                        # one sector: 588 samples, 75 a second
RUN = 24                                     # sectors in one command (below 64 KB)
DIR = os.path.join(SRC.DATA, "cd")
PORT = 80
FAKE = os.environ.get("UW_CD") if S.DEMO else None

_lock = threading.RLock()
C = {"dev": None, "state": "none", "disc": None, "info": None, "rev": 0}
J = {"state": "", "n": 0, "of": 0, "prog": 0, "eta": 0, "done": [], "bad": {}, "error": "", "saved": "", "stop": False}


# ----------------------------------------------------------------------- the drive
class _Hdr(ctypes.Structure):
    _fields_ = [("interface_id", ctypes.c_int), ("dxfer_direction", ctypes.c_int), ("cmd_len", ctypes.c_ubyte), ("mx_sb_len", ctypes.c_ubyte),
                ("iovec_count", ctypes.c_ushort), ("dxfer_len", ctypes.c_uint), ("dxferp", ctypes.c_void_p), ("cmdp", ctypes.c_void_p),
                ("sbp", ctypes.c_void_p), ("timeout", ctypes.c_uint), ("flags", ctypes.c_uint), ("pack_id", ctypes.c_int), ("usr_ptr", ctypes.c_void_p),
                ("status", ctypes.c_ubyte), ("masked_status", ctypes.c_ubyte), ("msg_status", ctypes.c_ubyte), ("sb_len_wr", ctypes.c_ubyte),
                ("host_status", ctypes.c_ushort), ("driver_status", ctypes.c_ushort), ("resid", ctypes.c_int), ("duration", ctypes.c_uint), ("info", ctypes.c_uint)]


class Drive:
    """The real drive (/dev/sr0)."""
    def __init__(self, path):
        self.path, self.fd, self.c2 = path, os.open(path, os.O_RDONLY | os.O_NONBLOCK), True

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass

    def status(self):
        """1 no disc, 2 tray open, 3 getting ready, 4 disc in"""
        return fcntl.ioctl(self.fd, 0x5326, 0x7fffffff)

    def toc(self):
        b = bytearray(2)
        fcntl.ioctl(self.fd, 0x5305, b)
        out = []
        for n in list(range(b[0], b[1] + 1)) + [0xAA]:
            e = bytearray(struct.pack("BBBxiB3x", n, 0, 1, 0, 0))     # LBA
            fcntl.ioctl(self.fd, 0x5306, e)
            out.append((n, struct.unpack_from("i", e, 4)[0], bool(e[1] >> 4 & 4)))
        return out

    def speed(self, x):
        try:
            fcntl.ioctl(self.fd, 0x5322, x)
        except OSError:
            pass

    def eject(self):
        for req, a in ((0x5329, 0), (0x5309, 0)):                       # unlock the tray, open it
            try:
                fcntl.ioctl(self.fd, req, a)
            except OSError:
                if req == 0x5309:
                    raise

    def raw(self, lba, n, c2=True):
        """n sectors of sound; gives the bytes and for every sector whether the drive was sure of all samples (only with c2)."""
        c2 = c2 and self.c2
        size = FRAME + (294 if c2 else 0)
        buf, sense = ctypes.create_string_buffer(size * n), ctypes.create_string_buffer(32)
        cdb = ctypes.create_string_buffer(struct.pack(">BBiBBBBBB", 0xBE, 0x04, lba, n >> 16 & 255, n >> 8 & 255, n & 255, 0x12 if c2 else 0x10, 0, 0), 12)
        h = _Hdr(interface_id=ord("S"), dxfer_direction=-3, cmd_len=12, mx_sb_len=32, dxfer_len=size * n, dxferp=ctypes.addressof(buf),
                 cmdp=ctypes.addressof(cdb), sbp=ctypes.addressof(sense), timeout=20000)
        fcntl.ioctl(self.fd, 0x2285, h)
        if h.status or h.host_status or h.driver_status & 0xF:
            key, asc = sense.raw[2] & 15, sense.raw[12]
            if c2 and key == 5 and asc in (0x20, 0x24, 0x64):       # this drive has no C2 report
                self.c2 = False
                return self.raw(lba, n)
            raise OSError(f"read error at {lba} ({key:x}/{asc:02x})")
        if not c2:
            return buf.raw, [True] * n
        a = np.frombuffer(buf.raw, np.uint8).reshape(n, size)
        return a[:, :FRAME].tobytes(), [not x for x in a[:, FRAME:].any(axis=1)]


class FakeDrive:
    """For tests: a folder with disc.json (toc) and disc.raw."""
    def __init__(self, path):
        self.path = path
        self.d = json.load(open(os.path.join(path, "disc.json")))

    def close(self): pass
    def speed(self, x): self.x = x
    def status(self): return 4 if os.path.exists(os.path.join(self.path, "in")) else 1
    def toc(self): return [tuple(x) for x in self.d["toc"]]

    def eject(self):
        try:
            os.remove(os.path.join(self.path, "in"))
        except OSError:
            pass

    def raw(self, lba, n, c2=True):
        if self.status() != 4:
            raise OSError("no disc")
        time.sleep(n / FPS / (3 if getattr(self, "x", 0) == QUIET else self.d.get("speed", 24)) + (self.d.get("seek", 0) if lba != getattr(self, "at", lba) else 0))
        self.at = lba + n
        with open(os.path.join(self.path, "disc.raw"), "rb") as f:
            f.seek(lba * FRAME)
            b = f.read(n * FRAME)
        ok = [True] * n
        for i in range(n):
            left = self.d.get("bad", {}).get(str(lba + i), 0)
            if left:
                self.d["bad"][str(lba + i)] = left - 1 if left < 999 else 999
                ok[i] = False
                b = b[:i * FRAME] + b"\x55" * FRAME + b[(i + 1) * FRAME:]
        return b.ljust(n * FRAME, b"\0"), ok


_io, _want = threading.Lock(), [0]
_trace, _events = deque(maxlen=400), deque(maxlen=80)                    # what was read when and for whom (/api/cd/debug)


def _event(*a):
    _events.append((time.strftime("%H:%M:%S"),) + a)


_drv = None
# listening at a quiet speed (measured on the GP60NB60: 8 = three times as fast as the music, 0 = its fastest, 12 times).
# At the fastest it was loud, took the most current from the USB socket and sped up / slowed down all the time
QUIET = 8
_spd, _fast = [None], [None]                                          # what the drive was told; a drive that is too slow when quiet


def _speed(x=None):
    if x is None:
        x = 0 if _fast[0] == getattr(_drv, "path", "") else QUIET
    if _drv is None or _spd[0] == (id(_drv), x):                         # only when it changes: every command is a jolt for the drive
        return
    with _io:
        _drv.speed(x)
    _spd[0] = (id(_drv), x)
    _event("speed", x)


def _raw(lba, n, play=False):
    d = _drv
    if d is None or C["state"] not in ("ready", "reading"):
        raise OSError("no disc")
    while True:
        while not play and _want[0]:                                     # what is being heard goes first
            time.sleep(.01)
        with _io:
            if not play and _want[0]:
                continue
            out, sure = [], []
            for k in range(0, n, RUN):                                   # one piece without anybody in between: fewer jumps of the laser
                m, t = min(RUN, n - k), time.time()
                try:
                    b, ok = d.raw(lba + k, m, not play)
                except OSError as e:
                    _trace.append((round(t, 2), play or "copy", lba + k, m, round((time.time() - t) * 1000), str(e)[-8:]))
                    raise
                _trace.append((round(t, 2), play or "copy", lba + k, m, round((time.time() - t) * 1000), 0 if all(ok) else 1))
                out.append(b)
                sure += ok
            return b"".join(out), sure


def _read_play(lba, n, who="play"):
    """For listening (like an ordinary CD player): straight on, the drive smooths small scratches itself; once more only
    when it could not read at all. Asking for a certain reading made the laser jump back at every small scratch."""
    for k in (0, 1):
        try:
            return _raw(lba, n, who)[0]
        except OSError:
            if C["state"] != "ready":
                raise
    return b"\0" * (n * FRAME)


def _read_copy(lba, n):
    """For copying: places the drive was not sure of are read again until they are clean or come out the same three times.
    Gives the bytes and the number of sectors that stayed uncertain."""
    out, need, seen, sure = [None] * n, set(range(n)), [{} for _ in range(n)], n
    for k in range(12):
        if J["stop"]:
            raise InterruptedError
        try:
            b, ok = _raw(lba, n)
            for i in list(need):
                x = b[i * FRAME:(i + 1) * FRAME]
                seen[i][x] = seen[i].get(x, 0) + 1
                if ok[i] or seen[i][x] >= 3:
                    out[i] = x
                    need.discard(i)
                    sure -= not ok[i]                                    # always the same, but the drive only guessed it
        except OSError:
            if C["state"] != "ready":
                raise
        if not need:
            break
        try:                                                             # look somewhere else, or the drive answers from its memory
            _raw(max(0, lba - 4500 if lba > 6000 else lba + 4500), RUN)
        except OSError:
            pass
    for i in need:
        out[i] = max(seen[i], key=seen[i].get) if seen[i] else b"\0" * FRAME
    return b"".join(out), n - sure + len(need)


# ----------------------------------------------------------------------- the disc
def _disc(toc):
    """From the table of contents: the songs with their positions, and the number MusicBrainz knows the disc by."""
    tr, end = [x for x in toc if x[0] != 0xAA], toc[-1][1]
    audio = [x for x in tr if not x[2]]
    if not audio:
        return None
    pos = [x[1] for x in tr] + [end]
    if any(b <= a for a, b in zip(pos, pos[1:])) or pos[0] < 0:
        raise ValueError("toc")
    lead = end
    after = [x[1] for x in tr if x[2] and x[1] > audio[-1][1]]
    if after:                                                            # a computer part behind the music: it starts a new session
        lead = after[0] - 11400
        if lead <= audio[-1][1]:
            raise ValueError("toc")
    songs = []
    for i, (n, a, data) in enumerate(tr):
        if not data:
            b = pos[i + 1] if i + 1 < len(tr) and not tr[i + 1][2] else lead if after and a == audio[-1][1] else pos[i + 1]
            songs.append({"n": n, "lba": a, "len": b - a})
    first, last = tr[0][0], audio[-1][0]
    off = {n: a + 150 for n, a, _ in tr if n <= last}
    h = hashlib.sha1(f"{first:02X}{last:02X}{lead + 150:08X}".encode())
    for n in range(1, 100):
        h.update(f"{off.get(n, 0):08X}".encode())
    did = base64.b64encode(h.digest()).decode().translate(str.maketrans("+/=", "._-"))
    return {"id": did, "songs": songs, "toc": "+".join(str(x) for x in [first, last, lead + 150] + [off[n] for n in sorted(off)])}


def _by(x):
    return "".join(a.get("name", "") + a.get("joinphrase", "") for a in x.get("artist-credit") or [])


def _file(did, ext):
    return os.path.join(DIR, re.sub(r"[^A-Za-z0-9._-]", "", did) + ext)


def _plain(d):
    return {"artist": "", "album": "", "year": "", "found": "", "tracks": [{"title": "", "artist": ""} for _ in d["songs"]]}


def _load(d):
    try:
        with open(_file(d["id"], ".json")) as f:
            i = json.load(f)
        if len(i["tracks"]) == len(d["songs"]):
            return i
    except (OSError, ValueError, KeyError):
        pass
    return None


def _store(did, info):
    os.makedirs(DIR, exist_ok=True)
    p = _file(did, ".json")
    with open(p + ".new", "w") as f:
        json.dump(info, f, ensure_ascii=False)
    os.replace(p + ".new", p)


def _mb(path, tries=4):
    for n in range(tries):
        with SRC._mb_lock:
            wait = 1.1 - (time.time() - SRC._mb_last[0])
            if wait > 0:
                time.sleep(wait)
            SRC._mb_last[0] = time.time()
        req = urllib.request.Request("https://musicbrainz.org/ws/2/" + path, headers={"User-Agent": SRC.MB_UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {}
            if e.code not in (429, 502, 503, 504) or n == tries - 1:
                raise


def _pick(js, d):
    """The release that fits best: this very disc before a similar one, with a cover, the earliest."""
    c = []
    for r in js.get("releases") or []:
        for m in r.get("media") or []:
            t = m.get("tracks") or []
            if len(t) != len(d["songs"]):
                continue
            same = any(x.get("id") == d["id"] for x in m.get("discs") or [])
            ln = [abs((x.get("length") or (x.get("recording") or {}).get("length") or 0) / 1000 - s["len"] / FPS) for x, s in zip(t, d["songs"])]
            if not same and sorted(ln)[len(ln) // 2] > 4:                # similar positions only: the lengths have to fit
                continue
            caa = r.get("cover-art-archive") or {}
            c.append(((not same, r.get("status") not in ("Official", None), not caa.get("front"), r.get("date") or "9999"), r, m))
    if not c:
        return None
    _, r, m = min(c, key=lambda x: x[0])
    artist, disc = _by(r), ""
    if len(r.get("media") or []) > 1:
        disc = str(m.get("position") or "")
    return {"artist": artist, "album": r.get("title", "") + (f" (CD {disc})" if disc else ""), "year": (r.get("date") or "")[:4], "found": "mb", "disc": disc,
            "mbid": r.get("id", ""), "front": bool((r.get("cover-art-archive") or {}).get("front")),
            "tracks": [{"title": x.get("title") or (x.get("recording") or {}).get("title", ""), "artist": _by(x) or artist} for x in m["tracks"]]}


def _cover(did, info):
    """Fetch the cover once and keep it."""
    if not info.get("album") or os.path.exists(_file(did, ".img")):
        return
    res = None
    if info.get("front"):
        for size in (1200, 500):
            try:
                b, ct = SRC._get(f"https://coverartarchive.org/release/{info['mbid']}/front-{size}", 15)
                if len(b) > 2000:
                    res = (b, ct)
                    break
            except Exception:
                pass
    if not res:
        try:
            res = SRC.album_cover_online(info["artist"], re.sub(r"\s*\((cd|disc) \w+\)$", "", info["album"], flags=re.I))
        except Exception as e:
            print("cd cover:", e, flush=True)
    if res and 500 < len(res[0]) < 8_000_000:
        os.makedirs(DIR, exist_ok=True)
        with open(_file(did, ".img.new"), "wb") as f:
            f.write(res[0])
        os.replace(_file(did, ".img.new"), _file(did, ".img"))
        _bump()


def cover(did=None):
    did = did or (C["disc"] or {}).get("id") or ""
    try:
        with open(_file(did, ".img"), "rb") as f:
            b = f.read()
    except OSError:
        return None
    return b, "image/png" if b[:4] == b"\x89PNG" else "image/webp" if b[8:12] == b"WEBP" else "image/jpeg"


def _cover_url(did):
    p = _file(did, ".img")
    return f"api/cd/cover?id={urllib.parse.quote(did)}&v={int(os.path.getmtime(p))}" if os.path.exists(p) else None


def _bump():
    C["rev"] += 1


def _names(d):
    """In the background: who and what is this? Tried again for a while when there is no internet yet."""
    for wait in (0, 5, 15, 40, 90):
        time.sleep(wait)
        if C["disc"] is not d or (C["info"] or {}).get("found"):
            break
        try:
            info = _pick(_mb(f"discid/{d['id']}?inc=recordings+artist-credits&cdstubs=no&fmt=json&toc={d['toc']}"), d)
        except Exception as e:
            print("cd names:", repr(e), flush=True)
            continue
        with _lock:
            if C["disc"] is not d:
                return
            if (C["info"] or {}).get("found"):
                break
            C["info"] = info or dict(_plain(d), found="none")
            if info:
                _store(d["id"], info)
            C["looking"] = False
            _bump()
        break
    if C["disc"] is d:
        C["looking"] = False
        _bump()
        _cover(d["id"], C["info"])


def _insert():
    global _drv
    try:
        with _io:
            t = _drv.toc()
        d = _disc(t)
    except ValueError:
        C.update(state="bad", disc=None, info=None)
        return _bump()
    except OSError as e:
        print("cd toc:", e, flush=True)
        return                                                           # not ready yet: next round
    if d is None:
        C.update(state="data", disc=None, info=None)
        return _bump()
    with _lock:
        info = _load(d)
        J.update(state="", n=0, of=0, prog=0, eta=0, done=[], bad={}, error="", saved="", stop=False)
        C.update(state="ready", disc=d, info=info or _plain(d), looking=not info)
        _bump()
    print(f"cd: {len(d['songs'])} songs, disc {d['id']}, {'known' if info else 'new'}", flush=True)
    threading.Thread(target=_names if not info else lambda x: _cover(x["id"], info), args=(d,), daemon=True, name="cdnames").start()


def _gone(state):
    had = C["disc"]
    _spd[0] = None                                                       # a new disc: the drive forgets the speed
    with _lock:
        J["stop"] = True
        C.update(state=state, disc=None, info=None, looking=False)
        _bump()
    if had:
        _unqueue()


def _unqueue():
    """The disc is out: its songs leave the queue, and it stops when one of them was playing."""
    try:
        with SRC.mpd() as m:
            for s in reversed(m.songs("playlistinfo")):
                if "/api/cd/" in s.get("file", ""):
                    m.cmd("deleteid", s["Id"])
    except Exception as e:
        print("cd queue:", e, flush=True)


def _watch():
    global _drv
    bad = 0
    while True:
        try:
            p = FAKE if FAKE else (sorted(glob.glob("/dev/sr*")) or [None])[0]
            if _drv is None or p != _drv.path:
                if _drv is not None:
                    _drv.close()
                    _drv = None
                    _gone("none")
                C["dev"] = p
                if p:
                    _drv = (FakeDrive if FAKE else Drive)(p)
                    C["state"] = "empty"
                    _bump()
            if _drv is not None:
                with _io:
                    st = _drv.status()
                bad = 0
                if st == 4 and C["disc"] is None and C["state"] not in ("data", "bad"):
                    if C["state"] != "reading":
                        C["state"] = "reading"
                        _bump()
                    _insert()
                elif st == 3 and C["disc"] is None and C["state"] != "reading":
                    C["state"] = "reading"
                    _bump()
                elif st in (1, 2) and C["state"] != ("open" if st == 2 else "empty"):
                    _gone("open" if st == 2 else "empty")
        except OSError as e:
            bad += 1
            if bad == 3:                                                 # pulled out
                print("cd drive:", e, flush=True)
                if _drv is not None:
                    _drv.close()
                _drv = None
                C["dev"] = None
                _gone("none")
        except Exception as e:
            print("cd:", repr(e), flush=True)
        time.sleep(1.5 if _drv is not None else 3)


def start(port):
    global PORT
    PORT = port
    if fcntl is not None and np is not None:
        threading.Thread(target=_watch, daemon=True, name="cd").start()


# ----------------------------------------------------------------------- for the screens
def short():
    """Part of the player's state: None without a drive."""
    if C["state"] == "none":
        return None
    i, d = C["info"] or {}, C["disc"]
    return {"state": C["state"], "id": d["id"] if d else "", "rev": C["rev"], "artist": i.get("artist", ""), "album": i.get("album", ""),
            "job": {k: J[k] for k in ("state", "n", "of", "prog")} if J["state"] else None}


def _title(i, n):
    return (i["tracks"][n].get("title") or "").strip() or f"Track {n + 1}"


def view():
    with _lock:
        d, i = C["disc"], C["info"]
        out = {"state": C["state"], "rev": C["rev"], "looking": bool(C.get("looking"))}
        if d:
            out.update(id=d["id"], artist=i["artist"], album=i["album"], year=i["year"], found=i["found"], cover=_cover_url(d["id"]),
                       copied=bool(i.get("saved") and os.path.isdir(i["saved"])), saved_as=i.get("saved_as", ""),
                       tracks=[{"n": s["n"], "title": x["title"], "artist": x["artist"] or i["artist"], "time": round(s["len"] / FPS)} for s, x in zip(d["songs"], i["tracks"])])
        out["job"] = {k: J[k] for k in ("state", "n", "of", "prog", "eta", "done", "bad", "error", "saved")}
        out.update(dest=VIN._dest(), dests=VIN.dests())
        return out


def song(url):
    """What the player shows while a song of the disc plays."""
    m = re.search(r"/api/cd/([^/]+)/(\d+)", url)
    if not m:
        return {}
    out = {"cover": _cover_url(urllib.parse.unquote(m[1]))}
    d, i = C["disc"], C["info"]
    if d and d["id"] == urllib.parse.unquote(m[1]):
        k = next((k for k, s in enumerate(d["songs"]) if s["n"] == int(m[2])), None)
        if k is not None:
            out.update(title=_title(i, k), artist=i["tracks"][k]["artist"] or i["artist"], album=i["album"], year=i["year"], cdn=k)
    return out


# ----------------------------------------------------------------------- playing
def play(pos=0):
    d, i = C["disc"], C["info"]
    if not d:
        raise ValueError("There is no audio CD in the drive.")
    pos = max(0, min(len(d["songs"]) - 1, int(pos or 0)))
    if J["state"] != "copy":
        _speed()
    SRC._stop_others("mpd")
    SRC.ACTIVE["src"] = "mpd"
    with SRC.mpd() as m:
        m.cmd("clear")
        for k, s in enumerate(d["songs"]):
            sid = dict(m.cmd("addid", f"http://127.0.0.1:{PORT}/api/cd/{urllib.parse.quote(d['id'])}/{s['n']}")).get("Id")
            for tag, v in (("Title", _title(i, k)), ("Artist", i["tracks"][k]["artist"] or i["artist"] or "CD"), ("Album", i["album"]), ("Track", str(s["n"]))):
                if sid and v:
                    try:
                        m.cmd("addtagid", sid, tag, v)
                    except Exception:
                        pass
        m.cmd("play", pos)
    return {"ok": True}


_count = itertools.count(1)
# only ONE song at a time reads from the disc – the one that is being played. MPD 0.24 leaves the connection of a skipped song
# open and goes on asking for it; served in turns the laser ran to and fro between two songs (0.6 – 1.3 s each time), so the music
# broke off. _act: the open songs {number of the connection: song}; _newest: each song's last connection; _cur: the song MPD is really playing
_act, _born, _newest, _cur, _look = {}, {}, {}, (None, 0), threading.Lock()


def _playing():
    """Runs while songs are open: which one does MPD play?"""
    global _cur
    if not _look.acquire(blocking=False):
        return
    try:
        while _act:
            t, x = time.time(), None
            try:
                with SRC.mpd() as m:
                    u = dict(m.cmd("currentsong")).get("file") or ""
                x = re.search(r"/api/cd/[^/]+/(\d+)$", u)
            except Exception:
                pass
            _cur = (int(x[1]) if x else None, t)
            time.sleep(.25)
        _cur = (None, 0)
        _born.clear()
    finally:
        _look.release()


def _turn(me):
    """1: this one reads; 0: it waits; -1: a song from before the one that is playing, nobody needs it any more."""
    a, (c, t) = dict(_act), _cur
    n = a.get(me)
    if n is None:
        return 1
    # just opened: it goes first until MPD was asked again. (During a change MPD does not answer before the new song has begun –
    # going by its old answer would let both wait for each other.)
    if c is None or _born.get(max(a), 0) >= t:
        return 1 if me == max(a) else 0
    if n != c and me < _newest.get(c, 0):
        return -1
    return 1 if me == max([k for k, v in a.items() if v == c] or a) else 0


def stream(h, did, n):
    """One song as plain samples, with ranges (jumping inside the song). A few seconds are read ahead."""
    d = C["disc"]
    s = next((x for x in d["songs"] if x["n"] == n), None) if d and d["id"] == did else None
    if not s:
        return h._send(404, b"no disc", "text/plain")
    size, a, b = s["len"] * FRAME, 0, None
    m = re.match(r"bytes=(\d+)-(\d*)", h.headers.get("Range") or "")
    if m:
        a, b = int(m[1]), int(m[2]) if m[2] else None
        if a >= size:
            h.send_response(416); h.send_header("Content-Range", f"bytes */{size}"); h.send_header("Content-Length", "0"); h.end_headers()
            return
    b = size - 1 if b is None else min(b, size - 1)
    h.send_response(206 if m else 200)
    h.send_header("Content-Type", "audio/x-mpd-cdda-pcm")
    h.send_header("Accept-Ranges", "bytes")
    h.send_header("Content-Length", str(b - a + 1))
    if m:
        h.send_header("Content-Range", f"bytes {a}-{b}/{size}")
    h.send_header("Cache-Control", "no-store")
    h.send_header("Connection", "close")
    h.close_connection = True
    h.end_headers()
    if h.command == "HEAD":
        return
    q, cv, st = deque(), threading.Condition(), {"end": False, "stop": False, "sent": 0, "t": time.time(), "t0": time.time()}

    def lead():                                                          # how many seconds of music the player got more than it can have played
        return st["sent"] / 176400 + len(q) * RUN * 3 / FPS - (time.time() - st["t0"])

    # 90 s in stock, then the drive rests until 25 are left; copying waits until the stock is full. That much only for a song that is
    # really being taken (MPD may open others just to look at them)
    FULL, LOW, no = 90, 25, next(_count)
    me = f"{n}:{no}"
    _born[no] = time.time()
    _act[no], _newest[n] = n, no
    if not _look.locked():
        threading.Thread(target=_playing, daemon=True, name="cdturn").start()
    _event("open", me, h.headers.get("Range") or "", h.headers.get("User-Agent") or "")

    def fill():
        p, last, wants = a // FRAME, b // FRAME + 1, True
        t0, p0 = time.time(), p
        _want[0] += 1
        try:
            while p < last:
                with cv:
                    # only for one that keeps taking: MPD has room for a whole song itself, and it leaves the connection of a
                    # song that was skipped open for minutes – that one went on reading next to the new song (the clicking after a change)
                    def full():
                        return FULL if st["sent"] > 1_500_000 and time.time() - st["t"] < 3 else 4
                    if len(q) >= full():
                        _want[0] -= 1; wants = False
                        if p - p0 > FPS * 20:
                            _event("full", me, round((p - p0) / FPS), round(time.time() - t0, 1), len(q))
                        while not st["stop"] and len(q) >= (LOW if full() == FULL else 4):
                            if _turn(no) < 0:
                                _event("dropped", me)
                                wants = False
                                return
                            cv.wait(1)
                        _want[0] += 1; wants = True
                        t0, p0 = time.time(), p
                    if st["stop"]:
                        return
                k = _turn(no)
                if k < 1:                                                # another song's turn (or never again)
                    if k < 0:
                        _event("dropped", me)
                        return
                    _want[0] -= 1; wants = False
                    while not st["stop"] and _turn(no) == 0:
                        time.sleep(.03)
                    _want[0] += 1; wants = True
                    st["t0"] = time.time()
                    continue
                n2 = min(RUN * 3, last - p)
                x = _read_play(p + s["lba"], n2, me)
                p += n2
                with cv:
                    q.append(x); cv.notify_all()
        except OSError as e:
            print("cd read:", e, flush=True)
        finally:
            if wants:
                _want[0] -= 1
            _act.pop(no, None)
            with cv:
                st["end"] = True; cv.notify_all()
    threading.Thread(target=fill, daemon=True, name="cdread").start()
    skip, left, slow = a % FRAME, b - a + 1, 0
    try:
        while left > 0:
            t = time.time()
            with cv:
                while not q and not st["end"]:
                    cv.wait(5)
                if not q:
                    break
                x = q.popleft(); cv.notify_all()
            if st["sent"] and time.time() - t > 1:
                _event("waited", me, round(time.time() - t, 1))
            if q or lead() > 1 or time.time() - st["t0"] < 8:
                slow = 0
            else:
                slow += 1
                if slow == 3 and _fast[0] is None:                       # this drive is too slow like that: its own speed after all
                    _fast[0] = getattr(_drv, "path", "")
                    _speed(0)
            x = x[skip:][:left]
            skip = 0
            left -= len(x)
            t = time.time()
            h.wfile.write(x)
            st["sent"] += len(x)
            st["t"] = time.time()
            if st["t"] - t > 2:                                          # the player was full (or paused): count from here again
                st["t0"] = max(st["t0"], st["t"] + 5 - st["sent"] / 176400)
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        with cv:
            st["stop"] = True; cv.notify_all()
        _event("close", me, round(st["sent"] / 176400), len(q))


def debug():
    return {"events": list(_events), "trace": list(_trace), "want": _want[0], "open": dict(_act), "playing": _cur[0]}


def speedtest(x=0, secs=20):
    """How fast is the drive? Reads some seconds from the middle of the disc (for the diagnosis)."""
    d = C["disc"]
    if not d:
        raise ValueError("There is no audio CD in the drive.")
    s = d["songs"][len(d["songs"]) // 2]
    _drv.speed(x)
    out, p, t0 = [], s["lba"], time.time()
    _want[0] += 1
    try:
        for k in range(min(60, secs)):
            t = time.time()
            for q in range(0, 72, RUN):
                _read_play(p + q, RUN)
            p += 72
            out.append(round(time.time() - t, 3))
    finally:
        _want[0] -= 1
        _spd[0] = None
        _speed()
    n = len(out) * 72 / FPS
    return {"speed": x, "seconds": n, "took": round(time.time() - t0, 2), "times": round(n / (time.time() - t0), 1), "c2": getattr(_drv, "c2", None), "steps": out}


# ----------------------------------------------------------------------- copying
def copy(dest=None):
    with _lock:
        d, i = C["disc"], C["info"]
        if not d:
            raise ValueError("There is no audio CD in the drive.")
        if J["state"] == "copy":
            raise ValueError("The CD is already being copied.")
        if VIN.FM["busy"]():
            raise ValueError("A copy is already running.")
        dest = VIN._dest(dest)
        S.update_config({"linein": {"rec_dest": dest}})
        free = next((x["free"] for x in VIN.dests() if x["id"] == dest), 0)
        if free < sum(s["len"] for s in d["songs"]) * FRAME * .8 + 50_000_000:
            raise ValueError("Not enough free space there.")
        J.update(state="copy", n=1, of=len(d["songs"]), prog=0, eta=0, done=[], bad={}, error="", saved="", stop=False)
        _bump()
    threading.Thread(target=_copy, args=(d, json.loads(json.dumps(i)), dest), daemon=True, name="cdcopy").start()
    return view()


def _copy(d, i, dest):
    rw, tmp = False, None
    artist, album = i["artist"] or "Unknown artist", i["album"] or "CD " + time.strftime("%Y-%m-%d %H.%M")
    t0, total, got = time.time(), sum(s["len"] for s in d["songs"]), 0
    try:
        _speed(0)                                                        # as fast as it can
        VIN.FM["rw"](dest, True); rw = True
        base = os.path.join(VIN.FM["real"](dest, True), VIN._name(artist, "Unknown artist"))
        folder, k = os.path.join(base, VIN._name(album, "CD")), 2
        while os.path.exists(folder):
            folder = os.path.join(base, VIN._name(album, "CD") + f" {k}"); k += 1
        tmp = folder + ".part"
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        with open(os.path.join(tmp, ".mpdignore"), "w") as f:            # not in the library before it is finished
            f.write("*\n")
        for k, s in enumerate(d["songs"]):
            J.update(n=k + 1)
            _bump()
            bad = [0]

            def blocks(s=s, bad=bad):
                nonlocal got
                for p in range(0, s["len"], RUN * 3):
                    if J["stop"] or C["disc"] is not d:
                        raise InterruptedError
                    n = min(RUN * 3, s["len"] - p)
                    b, u = _read_copy(s["lba"] + p, n)
                    bad[0] += u
                    if bad[0] > max(FPS * 10, s["len"] // 10):
                        raise ValueError("This CD can't be copied. It is badly scratched or copy-protected.")
                    got += n
                    J["prog"] = min(99, int(got * 100 / total))
                    J["eta"] = int((time.time() - t0) / got * (total - got)) if got > 1500 else 0
                    yield np.frombuffer(b, "<i2").reshape(-1, 2)
            title = _title(i, k)
            tags = [("TITLE", title), ("ARTIST", i["tracks"][k]["artist"] or artist), ("ALBUMARTIST", artist), ("ALBUM", album), ("TRACKNUMBER", str(s["n"])),
                    ("MEDIA", "CD"), ("MUSICBRAINZ_DISCID", d["id"])] + ([("DATE", i["year"])] if i["year"] else []) + ([("DISCNUMBER", i["disc"])] if i.get("disc") else [])
            c = cover(d["id"])
            VIN.write_flac(os.path.join(tmp, VIN._name(f"{s['n']:02d} - {title}", f"{s['n']:02d}") + ".flac"), blocks(), tags, c if c and len(c[0]) < 6_000_000 else None,
                           rate=44100, total=s["len"] * 588)
            if bad[0]:
                J["bad"][str(k)] = round(bad[0] / FPS, 2)
            J["done"] = J["done"] + [k]
        c = cover(d["id"])
        if c:
            with open(os.path.join(tmp, "cover." + ("png" if "png" in c[1] else "jpg")), "wb") as f:
                f.write(c[0])
        for r, _, fs in os.walk(tmp):
            for n in [""] + fs:
                try:
                    os.chmod(os.path.join(r, n), 0o664 if n else 0o775)
                except OSError:
                    pass
        os.remove(os.path.join(tmp, ".mpdignore"))
        os.rename(tmp, folder)
        tmp = None
        os.sync()
        with _lock:
            J.update(state="done", prog=100, eta=0, saved=album)
            if C["disc"] is d:
                C["info"].update(saved=folder, saved_as=album)
                _store(d["id"], C["info"])
            _bump()
        print(f"cd: copied {len(d['songs'])} songs to {dest} in {time.time() - t0:.0f} s, uncertain: {J['bad'] or 'nothing'}", flush=True)
    except InterruptedError:
        J.update(state="", done=[], prog=0)
    except Exception as e:
        print("cd copy:", repr(e), flush=True)
        J.update(state="" if C["disc"] is not d else "error", error=str(e) or "Copying failed.", done=[])
    if C["disc"] is d:
        _speed()                                                         # quiet again for listening
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            os.rmdir(os.path.dirname(tmp))                              # the artist folder, only when it is empty
        except OSError:
            pass
    _bump()
    if rw:
        try:
            VIN.FM["rw"](dest, False)
        except Exception as e:
            print("cd: read-only again:", e, flush=True)
    if J["state"] == "done":
        try:
            SRC.update_library()
        except Exception:
            pass


def stop():
    J["stop"] = True
    for _ in range(100):
        if J["state"] != "copy":
            break
        time.sleep(.1)
    return view()


def eject():
    if _drv is None:
        raise ValueError("There is no CD drive.")
    if J["state"] == "copy":
        stop()
    _unqueue()
    with _io:
        try:
            _drv.eject()
        except OSError:
            raise ValueError("The tray did not open – press the button on the drive.")
    _gone("open")
    return view()


# ----------------------------------------------------------------------- the names, by hand
def edit(b):
    with _lock:
        d, i = C["disc"], C["info"]
        if not d:
            raise ValueError("There is no audio CD in the drive.")
        old = (i["artist"], i["album"])
        for k in ("artist", "album", "year"):
            if k in b:
                i[k] = str(b[k] or "").strip()[:200]
        for x, y in zip(i["tracks"], b.get("tracks") or []):
            x["title"] = str(y.get("title") or "").strip()[:200]
            if not x["artist"] or x["artist"] == old[0]:
                x["artist"] = i["artist"]
        i["found"] = i["found"] if i["found"] in ("mb", "list") else "hand"
        if (i["artist"], i["album"]) != old:
            i["front"] = False
            try:
                os.remove(_file(d["id"], ".img"))
            except OSError:
                pass
        _store(d["id"], i)
        _bump()
    threading.Thread(target=_cover, args=(d["id"], i), daemon=True).start()
    return view()


def find(artist, album):
    """The disc is not in the database: look the album up by its name."""
    d = C["disc"]
    if not d:
        raise ValueError("There is no audio CD in the drive.")
    best = None
    for c in VIN.album_list(artist, album):
        if len(c["tl"]) == len(d["songs"]):
            w = sorted(abs(x["dur"] - s["len"] / FPS) for x, s in zip(c["tl"], d["songs"]))[len(c["tl"]) // 2]
            if w < 5 and (best is None or w < best[0]):
                best = (w, c)
    if not best:
        raise ValueError("Album not found – check the names, or type the songs in.")
    c = best[1]
    with _lock:
        if C["disc"] is not d:
            raise ValueError("There is no audio CD in the drive.")
        C["info"] = {"artist": c["artist"], "album": c["title"], "year": c["year"], "found": "list", "tracks": [{"title": x["title"], "artist": x["artist"]} for x in c["tl"]]}
        try:
            os.remove(_file(d["id"], ".img"))
        except OSError:
            pass
        _store(d["id"], C["info"])
        _bump()
    threading.Thread(target=_cover, args=(d["id"], C["info"]), daemon=True).start()
    return view()
