"""Music sources: MPD (own music + radio), AirPlay (shairport-sync), Bluetooth (BlueZ).

One background thread polls everything and builds a single "now playing" state.
When one source starts playing, the others are paused so they never fight over the DAC.
"""
import hashlib
import html, subprocess
import base64, json, math, os, re, threading, time, urllib.error, urllib.parse, urllib.request
from mpdc import MPD, MPDError
import system as S

DATA = os.environ.get("UW_DATA", "/var/lib/uwaudio")
STATIONS_FILE = os.path.join(DATA, "stations.json")
LOGOS = os.path.join(DATA, "logos")
MPD_PORT = int(os.environ.get("UW_MPD_PORT", "6600"))
AIRPLAY_PIPE = "/tmp/shairport-sync-metadata"
LOSSLESS = (".flac", ".wav", ".aif", ".aiff", ".alac", ".m4a", ".ape", ".wv", ".dsf", ".dff", ".tak")


def mpd():
    return MPD("127.0.0.1", MPD_PORT)


def quality(f, fmt):
    if not fmt or not f or f.startswith(("http://", "https://")) or not f.lower().endswith(LOSSLESS):
        return ""
    if fmt.lower().startswith("dsd"):
        return "hires"
    p = fmt.split(":")
    if len(p) < 2 or not p[1].isdigit():
        return ""
    return "hires" if int(p[1]) >= 24 or (p[0].isdigit() and int(p[0]) > 48000) else "cd"


def _stream_quality(fmt, bitrate):
    """Lossless/hi-res badge for streamed tracks: only trust it when the bitrate says lossless."""
    try:
        br = int(bitrate or 0)
    except ValueError:
        br = 0
    p = (fmt or "").split(":")
    if br < 500 or len(p) < 2 or not p[0].isdigit():
        return ""
    rate, bits = int(p[0]), int(p[1]) if p[1].isdigit() else 16
    return "hires" if rate > 48000 or (bits >= 24 and br > 1500) else "cd"


def format_line(f, fmt, bitrate=None):
    out = []
    ext = os.path.splitext(f or "")[1][1:].upper()
    stream = (f or "").startswith(("http://", "https://"))
    if ext and not stream and len(ext) <= 4:
        out.append(ext)
    if fmt:
        p = fmt.split(":")
        if p[0].lower().startswith("dsd"):
            out.append(p[0].upper())
        else:
            if len(p) > 1 and p[1].isdigit():
                out.append(p[1] + " bit")
            if p[0].isdigit():
                out.append(f"{int(p[0]) / 1000:g} kHz")
    if bitrate and bitrate != "0" and (stream or ext in ("MP3", "AAC", "OGG", "OPUS", "M4A")):
        out.append(f"{bitrate} kbps")
    return " · ".join(out)


# ======================================================================= radio stations
_st_lock = threading.Lock()


def stations():
    try:
        with open(STATIONS_FILE, encoding="utf-8") as f:
            lst = json.load(f)
    except (OSError, ValueError):
        return []
    # always in ABC order (accents ignored: "Ö" sorts with "O")
    import unicodedata
    key = lambda s: "".join(c for c in unicodedata.normalize("NFKD", str(s.get("name") or "")) if not unicodedata.combining(c)).casefold()
    return sorted(lst, key=key)


def save_stations(lst):
    with _st_lock:
        os.makedirs(DATA, exist_ok=True)
        with open(STATIONS_FILE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(lst, f, indent=1, ensure_ascii=False)
        os.replace(STATIONS_FILE + ".tmp", STATIONS_FILE)


def station_for_url(url):
    for s in stations():
        if s.get("url") == url:
            return s
    return None


def logo_path(sid):
    p = os.path.join(LOGOS, f"{sid}.jpg")
    return p if os.path.exists(p) else None


# ======================================================================= cover cache
_covers, _cov_lock = S.ImgCache(24), threading.Lock()


def _good_img(res):
    """A picture that really opens and is not a tiny thumbnail – broken or 60×60 covers count as missing."""
    if not res or not res[0]:
        return None
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(res[0]))
        im.load()
        if min(im.size) < 150:
            return None
    except Exception:
        return None
    return res


def _img_side(res):
    """The shorter side of a picture in pixels (0 if it does not open)."""
    try:
        from PIL import Image
        import io
        return min(Image.open(io.BytesIO(res[0])).size)
    except Exception:
        return 0


def _override_path(album, artist):
    key = re.sub(r"[^a-z0-9]+", "-", (artist + "-" + album).lower()).strip("-")[:120] or "x"
    return os.path.join(_ART_DIR, "chosen", key + ".jpg")


def _tags(uri):
    try:
        with mpd() as m:
            t = m.dict("lsinfo", uri)
        t.setdefault("file", uri)
        return t
    except (OSError, MPDError):
        return {}


_THUMBS = os.path.join(DATA, "thumbs")


def cover_thumb(uri, size, v=""):
    """The album cover scaled down (and kept on disk). A 3000×3000 cover from a CD rip takes the Pi's browser
    long to decode for every tile; the grid only needs about 400×400."""
    import hashlib
    try:
        size = max(64, min(1600, int(size)))
    except ValueError:
        size = 400
    key = hashlib.sha1(f"{uri}|{size}|{v}|q92b".encode()).hexdigest()
    path = os.path.join(_THUMBS, key[:2], key + ".jpg")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return (fh.read(), "image/jpeg")
    res = mpd_cover(uri)
    if not res:
        return None
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(res[0]))
        if max(im.size) <= size * 1.15:        # already small: the original as it is, not touched at all
            return res
        im.draft("RGB", (size * 2, size * 2))  # JPEG: decode at a smaller (still bigger than needed) size
        im = im.convert("RGB")
        im.thumbnail((size, size), Image.LANCZOS)
        b = io.BytesIO()
        im.save(b, "JPEG", quality=92, subsampling=0, optimize=True)   # high quality: no visible difference
        data = b.getvalue()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        S.write_safe(path, data, sync=False)
        return (data, "image/jpeg")
    except Exception:
        return res


def cover_version(album, artist):
    """Changes when a cover was picked by hand, so screens load the new one instead of the cached one."""
    try:
        return int(os.path.getmtime(_override_path(album, artist)))
    except OSError:
        return 0


def mpd_cover(uri):
    with _cov_lock:
        if uri in _covers:
            return _covers[uri]
    res = None
    tags = _tags(uri)
    if tags.get("Album"):
        p = _override_path(tags["Album"], _album_key(tags))
        if os.path.exists(p):          # picked by hand on the player
            with open(p, "rb") as fh:
                res = (fh.read(), "image/jpeg")
    try:
        with mpd() as m:
            for name in ("readpicture", "albumart"):
                if res:
                    break
                try:
                    data, mime = m.binary(name, uri)
                except MPDError:
                    data = None
                if data:
                    res = _good_img((data, mime or ("image/png" if data[:4] == b"\x89PNG" else "image/jpeg")))
    except (OSError, MPDError):
        pass
    if res is None:
        res = _good_img(_folder_cover(uri))
    picked = tags.get("Album") and os.path.exists(_override_path(tags["Album"], _album_key(tags)))
    if res is not None and not picked and _img_side(res) < 600:
        # a small cover in the file or folder (often 300×300) looks blurry on a computer screen:
        # a bigger one of the same album from online, when there is one
        big = _online_album_cover(uri)
        if big and _img_side(big) > _img_side(res):
            res = big
    if res is None:
        res = _online_album_cover(uri)
    with _cov_lock:
        if res is not None:
            _covers[uri] = res
    return res


_IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def _folder_cover(uri):
    """Any picture in the album folder (folder.jpg, front.jpg, Scans/…); also one level up for CD1/CD2 folders."""
    base = os.path.join(DATA, "music")
    d = os.path.dirname(os.path.join(base, uri))
    for folder in (d, os.path.dirname(d)):
        if not folder.startswith(base) or folder == base:
            continue
        try:
            files = [f for f in os.listdir(folder) if f.lower().endswith(_IMG_EXT)]
        except OSError:
            continue
        if not files:
            continue
        rank = lambda f: next((i for i, k in enumerate(("cover", "front", "folder", "album")) if k in f.lower()), 9)
        files.sort(key=lambda f: (rank(f), -os.path.getsize(os.path.join(folder, f)) if rank(f) == 9 else 0))
        try:
            with open(os.path.join(folder, files[0]), "rb") as fh:
                data = fh.read()
            return (data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
        except OSError:
            pass
    return None


_ART_DIR = os.path.join(DATA, "art")


_JUNK = re.compile(r"\b(flac|mp3|wav|dsd\d*|hi-?res|24\s*bit|16\s*bit|\d{2,3}\s*khz|web|cd|lp|vinyl|remaster(ed)?|deluxe|edition|"
                   r"perfect|eac|cue|scorn|obzen|thevoid|naftamusic)\b", re.I)


def _album_names(album):
    """Album titles to search for, best first: the clean title, without download-group junk, then shorter."""
    base = _clean(album)
    base = re.sub(r"[_]+", " ", base)
    base = re.sub(r"\s+-\s+\d{4}\b.*$", "", base)                    # "Name - 2013 - FLAC"
    plain = re.sub(r"\s{2,}", " ", _JUNK.sub(" ", base)).strip(" -.")
    out = []
    for n in (base, plain):
        if n and n not in out:
            out.append(n)
    words = plain.split()
    while len(words) > 2 and re.fullmatch(r"[A-Z0-9]{1,4}", words[-1]):   # release-group tags at the end ("YMS X")
        words.pop()
        n = " ".join(words)
        if n not in out:
            out.append(n)
    return out[:4]


# ---- covers from the open MusicBrainz database and the Cover Art Archive (replaced iTunes / Deezer:
#      those two came back as the last resort for brand-new songs, see store_cover(),
#      whose terms allow their artwork only for promoting their stores). MusicBrainz asks for at most one
#      request a second and an identifying User-Agent with a contact address.
MB_UA = "OneAudioPlayer/1.0 ( diyprojects3d@gmail.com )"
_mb_lock, _mb_last = threading.Lock(), [0.0]


def _mb(path, query, limit=8, tries=5):
    """MusicBrainz often answers "busy" (503) and is fine a second later – that used to count as
    "nothing found". Ask again a few times, still at most one request a second."""
    url = "https://musicbrainz.org/ws/2/" + path + "?" + urllib.parse.urlencode({"query": query, "limit": limit, "fmt": "json"})
    for n in range(tries):
        with _mb_lock:
            wait = 1.1 - (time.time() - _mb_last[0])
            if wait > 0:
                time.sleep(wait)
            _mb_last[0] = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": MB_UA, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 502, 503, 504) or n == tries - 1:
                raise


def _lq(t):
    return '"' + re.sub(r'["\\]', " ", t or "").strip() + '"'


def _caa(rgid, size=1200):
    return f"https://coverartarchive.org/release-group/{rgid}/front-{size}"


def _caa_get(rgid, size=1200):
    """The front cover of a release group, or None when the archive has none."""
    try:
        data, ct = _get(_caa(rgid, size), 10)
        return (data, ct or "image/jpeg") if len(data) > 500 else None
    except Exception:
        return None


def _credit(x):
    return " ".join(a.get("name", "") + a.get("joinphrase", "") for a in (x.get("artist-credit") or []))


def mb_album_cover(artist, album, alb_ok=lambda n: True, full=None):
    """Album cover by artist + album title: MusicBrainz release groups, then the Cover Art Archive.
    full: the album's complete name ("… (Part 2)"): the release group with exactly that name is tried first."""
    q = f"releasegroup:{_lq(album)}" + (f" AND artist:{_lq(artist)}" if artist else "")
    rgs = _mb("release-group/", q, 10).get("release-groups", [])
    if full:
        f = _fold(full)
        rgs.sort(key=lambda g: (0 if _fold(g.get("title")) == f else 1 if (f in _fold(g.get("title")) or _fold(g.get("title")) in f) else 2,
                                -int(g.get("score", 0))))
    tried = 0
    for rg in rgs:
        if int(rg.get("score", 0)) < 80 or not alb_ok(rg.get("title")):
            continue
        if artist and _fold(artist) not in _fold(_credit(rg)):
            continue
        res = _caa_get(rg["id"])
        if res:
            return res
        tried += 1
        if tried >= 3:
            break
    return None


# ---- Last.fm: much better coverage of popular and Hungarian music than MusicBrainz. Free API for
#      non-commercial use; Last.fm is credited on the "About & legal" page. Only the API key is used (no account,
#      no scrobbling). The cached pictures stay far below Last.fm's 100 MB limit (see _prune_art).
LFM_KEY = os.environ.get("UW_LASTFM_KEY") or "b1fbddbde829d1729f0631c2ec8fc3db"
LFM_UA = "OneAudioPlayer/1.0 ( diyprojects3d@gmail.com )"
_LFM_BLANK = "2a96cbd8b46e442fc41c2b86b821562f"          # Last.fm's grey star placeholder
_lfm_lock, _lfm_last = threading.Lock(), [0.0]
_lfm_off = [0.0]                                          # until when Last.fm is left alone (key refused)


def _lfm(method, **params):
    if time.time() < _lfm_off[0]:
        raise RuntimeError("Last.fm refuses the key")
    with _lfm_lock:
        wait = 0.25 - (time.time() - _lfm_last[0])
        if wait > 0:
            time.sleep(wait)
        _lfm_last[0] = time.time()
    q = dict(params, method=method, api_key=LFM_KEY, format="json")
    url = "https://ws.audioscrobbler.com/2.0/?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"User-Agent": LFM_UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        # Last.fm now answers 403 "Pro Required" to free keys: don't waste time on it, try again tomorrow
        if e.code == 403:
            _lfm_off[0] = time.time() + 86400
            print("Last.fm refuses the key (403), not asked again for a day")
        raise
    if isinstance(d, dict) and d.get("error"):
        raise LookupError(d.get("message") or "Last.fm error")
    return d


def _lfm_url(images):
    """The biggest real picture of a Last.fm image list, or None for the placeholder."""
    best = ""
    for im in images or []:
        u = (im or {}).get("#text") or ""
        if u and _LFM_BLANK not in u:
            best = u
    if not best:
        return None
    return re.sub(r"/i/u/[^/]+/", "/i/u/600x600/", best)


def _lfm_fetch(url):
    if not url:
        return None
    for u in (url, url.replace("/i/u/600x600/", "/i/u/300x300/")):
        try:
            res = _good_img(_get(u, 10))
            if res:
                return (res[0], res[1] or "image/jpeg")
        except Exception:
            pass
    return None


def lfm_album_cover(artist, album, full=None):
    """Album cover from Last.fm by artist + album; without an artist (compilations) by album search."""
    if not album:
        return None
    if artist:
        try:
            a = _lfm("album.getInfo", artist=artist, album=full or album, autocorrect=1).get("album") or {}
        except Exception:
            a = {}
        if not a and full and full != album:
            try:
                a = _lfm("album.getInfo", artist=artist, album=album, autocorrect=1).get("album") or {}
            except Exception:
                a = {}
        got = _fold(a.get("artist")) if a else ""
        if got and (_fold(artist)[:10] in got or got in _fold(artist)):
            return _lfm_fetch(_lfm_url(a.get("image")))
        return None
    want = _fold(full or album)
    try:
        hits = _lfm("album.search", album=full or album, limit=10).get("results", {}).get("albummatches", {}).get("album", [])
    except Exception:
        return None
    for h in hits:
        if _fold(h.get("name")) == want:
            res = _lfm_fetch(_lfm_url(h.get("image")))
            if res:
                return res
    return None


def lfm_song_cover(artist, title):
    """Cover of the album a song is on, from Last.fm (radio, AirPlay)."""
    a, t = _clean(artist), _clean(title)
    if not a or not t:
        return None
    try:
        tr = _lfm("track.getInfo", artist=a, track=t, autocorrect=1).get("track") or {}
    except LookupError:                      # "Track not found": the artist may still have the album
        return lfm_song_in_albums(a, t)
    except Exception:
        return None
    names = [n for n in (_fold(x) for x in re.split(_ARTIST_SPLIT, a, flags=re.I)) if len(n) > 1]
    found = _fold((tr.get("artist") or {}).get("name"))
    if not found or not any(n in found or found in n for n in names):
        return None
    alb = tr.get("album") or {}
    res = _lfm_fetch(_lfm_url(alb.get("image")))
    if res:
        return res
    if alb.get("title"):
        return lfm_album_cover((tr.get("artist") or {}).get("name") or a, alb["title"])
    return lfm_song_in_albums((tr.get("artist") or {}).get("name") or a, t)


def lfm_song_in_albums(artist, title):
    """new songs often have no album on Last.fm's track page yet (e.g. LEAP – "Exit Signs" from
    "Entropy", 2025): look through the artist's best-known albums for one that has the song on it."""
    want = _fold(re.sub(r"\s*[\(\[].*?[\)\]]", "", title))
    if not want:
        return None
    try:
        albs = _lfm("artist.getTopAlbums", artist=artist, autocorrect=1, limit=8).get("topalbums", {}).get("album", [])
    except Exception:
        return None
    for alb in albs[:8]:
        name = alb.get("name") or ""
        if not name or name.lower() == "(null)":
            continue
        try:
            info = _lfm("album.getInfo", artist=artist, album=name, autocorrect=1).get("album") or {}
        except Exception:
            continue
        tracks = (info.get("tracks") or {}).get("track") or []
        if isinstance(tracks, dict):
            tracks = [tracks]
        if any(_fold(re.sub(r"\s*[\(\[].*?[\)\]]", "", tk.get("name") or "")) == want for tk in tracks) \
                or _fold(name) == want:                       # a single named after the song
            res = _lfm_fetch(_lfm_url(info.get("image") or alb.get("image")))
            if res:
                return res
    return None


def itunes_album_cover(artist, album):
    """Apple (iTunes Search API) album cover, 1000 px – strict artist + album match."""
    names = [n for n in (_fold(x) for x in re.split(_ARTIST_SPLIT, _clean(artist), flags=re.I)) if n]
    t = _fold(_clean(album))
    if not t:
        return None
    try:
        d = json.loads(_get("https://itunes.apple.com/search?" + urllib.parse.urlencode(
            {"term": f"{_clean(artist)} {_clean(album)}".strip(), "entity": "album", "limit": 10}), 8)[0])
        for it in d.get("results") or []:
            ok_artist = _store_match(names, t, it.get("artistName"), it.get("collectionName")) if names \
                else _fold(re.sub(r"\s*[\(\[].*?[\)\]]", "", it.get("collectionName") or "")) == t
            if ok_artist:
                u = (it.get("artworkUrl100") or "").replace("100x100bb", "1400x1400bb")
                res = _good_img(_get(u, 10)) if u else None
                if res:
                    return (res[0], res[1] or "image/jpeg")
    except Exception as e:
        print("itunes album cover:", e)
    return None


def _deezer_albums(q, limit=15):
    d = json.loads(_get("https://api.deezer.com/search/album?" + urllib.parse.urlencode({"q": q, "limit": limit}), 8)[0])
    if d.get("error"):
        raise RuntimeError(str(d["error"]))
    return d.get("data") or []


def deezer_album_cover(artist, album):
    """album cover from Deezer – strict artist + album match, the exact title first."""
    names = [n for n in (_fold(x) for x in re.split(_ARTIST_SPLIT, _clean(artist), flags=re.I)) if n]
    t = _fold(_clean(album))
    if not names or not t:
        return None
    try:
        hits = [h for h in _deezer_albums(f"{_clean(artist)} {_clean(album)}", 10)
                if _store_match(names, t, (h.get("artist") or {}).get("name"), h.get("title"))]
        hits.sort(key=lambda h: _fold(h.get("title")) != t)
        for h in hits[:3]:
            u = h.get("cover_xl") or h.get("cover_big")
            res = _good_img(_get(u, 10)) if u else None
            if res:
                return (res[0], res[1] or "image/jpeg")
    except Exception as e:
        print("deezer album cover:", e)
    return None


def album_cover_online(artist, album, alb_ok=lambda n: True, full=None):
    """iTunes first (radio.itunes_first), then Deezer, Last.fm, MusicBrainz / Cover Art Archive."""
    res = None
    if (S.CFG.get("radio") or {}).get("itunes_first", True):
        res = itunes_album_cover(artist, full or album) or (full and full != album and itunes_album_cover(artist, album))
        if res:
            return res
    res = deezer_album_cover(artist, full or album) or (full and full != album and deezer_album_cover(artist, album))
    if res:
        return res
    try:
        res = lfm_album_cover(artist, album, full)
    except Exception:
        res = None
    if res:
        return res
    return mb_album_cover(artist, album, alb_ok, full)


def _prune_art(limit=60 * 1024 * 1024):
    """Keep the downloaded covers well under Last.fm's 100 MB storage limit: drop the oldest ones."""
    try:
        files = []
        for n in os.listdir(_ART_DIR):
            f = os.path.join(_ART_DIR, n)
            if os.path.isfile(f):
                st = os.stat(f)
                files.append((st.st_mtime, st.st_size, f))
        total = sum(x[1] for x in files)
        for _, size, f in sorted(files):
            if total <= limit:
                break
            os.remove(f)
            total -= size
    except OSError:
        pass


def _online_album_cover(uri):
    """Last resort: look the album up online (Last.fm, then MusicBrainz / Cover Art Archive) and keep the picture on disk."""
    try:
        with mpd() as m:
            tags = m.dict("lsinfo", uri)
    except (OSError, MPDError):
        return None
    tags.setdefault("file", uri)
    artist = _album_key(tags)
    album = tags.get("Album") or ""
    if not artist or not album:
        return None
    various = artist == "Various Artists"
    key = re.sub(r"[^a-z0-9]+", "-", (artist + "-" + album).lower()).strip("-")[:120]
    path = os.path.join(_ART_DIR, key + ".h.jpg")   # new name – bigger covers (iTunes 1400, CAA 1200) replace older downloads
    miss = path + ".miss7"         # Deezer added: earlier misses are tried again
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return (fh.read(), "image/jpeg")
    if os.path.exists(miss) and time.time() - os.path.getmtime(miss) < 7 * 86400:
        return None
    first = "" if various else re.split(r",|&| feat", _clean(artist), flags=re.I)[0].strip()
    alb_ok = lambda name: _fold(_clean(album))[:12] in _fold(name or "") if various else True
    res, failed = None, False
    for name in _album_names(album)[:2]:   # "Absolute Greatest YMS X" → also "Absolute Greatest"
        try:
            res = album_cover_online(first, name, alb_ok, full=album)
        except Exception:
            failed = True
        if res:
            break
    os.makedirs(_ART_DIR, exist_ok=True)
    if not res:
        if not failed:  # really not found: don't ask again for a week
            open(miss, "w").close()
        return None
    try:
        S.write_safe(path, res[0], sync=False)
        _prune_art()
    except OSError:
        pass
    return (res[0], res[1] or "image/jpeg")


def _store_candidates(kind, term, artist):
    """covers to choose from by hand, from the Deezer or iTunes album search (free words)."""
    q = (artist + " " + term).strip()
    out = []
    if kind == "Deezer":
        for h in _deezer_albums(q, 15):
            u = h.get("cover_xl") or h.get("cover_big") or ""
            if _COVER_OK["Deezer"].match(u):
                out.append({"url": u, "thumb": h.get("cover_medium") or u, "title": h.get("title", ""),
                            "artist": (h.get("artist") or {}).get("name", ""), "src": kind})
    else:
        d = json.loads(_get("https://itunes.apple.com/search?" + urllib.parse.urlencode(
            {"term": q, "entity": "album", "limit": 12}), 8)[0])
        for h in d.get("results") or []:
            u = h.get("artworkUrl100") or ""
            big = u.replace("100x100bb", "1400x1400bb")
            if _COVER_OK["iTunes"].match(big):
                out.append({"url": big, "thumb": u.replace("100x100bb", "250x250bb"), "title": h.get("collectionName", ""),
                            "artist": h.get("artistName", ""), "src": kind})
    return out


# the only addresses a cover picked by hand may come from
_COVER_OK = {
    "Cover Art Archive": re.compile(r"^https://coverartarchive\.org/release-group/[0-9a-f-]{36}/front-(250|500|1200)$"),
    "Deezer": re.compile(r"^https://(cdn-images|e-cdns-images|e-cdn-images)\.dzcdn\.net/images/cover/[0-9a-f]{32}/[0-9]{2,4}x[0-9]{2,4}-[0-9-]{1,30}\.(jpg|png)$"),
    "iTunes": re.compile(r"^https://is\d{1,2}-ssl\.mzstatic\.com/image/thumb/[A-Za-z0-9/_.%-]{1,300}/1400x1400bb\.(jpg|png|webp)$"),
}


def cover_candidates(album, artist, q=""):
    """Covers to choose from by hand, when the album has none or the wrong one.
    q: the user's own search words instead of the album's name.
    Deezer, iTunes and MusicBrainz / Cover Art Archive are asked at the same time. The stores answer in under
    a second; MusicBrainz may need several tries, it is only waited for as long as it is useful.
    Raises RuntimeError("busy" / "offline") when nothing was found but somebody did not answer."""
    import concurrent.futures as cf
    q = q.strip()
    names = _album_names(album) or [album]
    who = "" if q or artist in ("", "Various Artists") else re.split(r",|&| feat", _clean(artist), flags=re.I)[0].strip()
    terms = [q] if q else names[:2]

    def store(kind):
        for term in terms:
            for n in (0, 1):                                  # a lost connection: once more
                try:
                    r = _store_candidates(kind, term, who)
                    break
                except Exception as e:
                    print("cover search,", kind + ":", e)
                    if n:
                        raise
                    time.sleep(.5)
            if r:
                return r
        return []

    def archive():
        r, seen = [], set()
        for term in terms:
            _candidates(term, who, r, seen)
            if len(r) >= 12:
                break
        return r

    ex = cf.ThreadPoolExecutor(3)
    jobs = [ex.submit(store, "Deezer"), ex.submit(store, "iTunes"), ex.submit(archive)]
    ex.shutdown(wait=False)
    cf.wait(jobs[:2], timeout=18)
    have = any(j.done() and not j.exception() and j.result() for j in jobs[:2])
    cf.wait(jobs[2:], timeout=3 if have else 20)
    out, seen, bad, off = [], set(), False, 0
    for j in jobs:
        if not j.done() or j.exception():
            bad = True
            off += j.done() and isinstance(j.exception(), OSError) and not isinstance(j.exception(), urllib.error.HTTPError)
            continue
        for c in j.result():
            if c["url"] not in seen:
                seen.add(c["url"])
                out.append(c)
    if not out and bad:
        raise RuntimeError("offline" if off == len(jobs) else "busy")
    # the best fitting first: every searched word in "artist title", then the shorter name
    words = set(_fold(q or f"{who} {names[0]}").split())
    out.sort(key=lambda c: -len(words & set(_fold(c["artist"] + " " + c["title"]).split())))
    return out[:30]


def _candidates(term, artist, out, seen):
    """MusicBrainz release groups that have a front cover in the Cover Art Archive. Raises when MusicBrainz is busy."""
    if artist:
        q = f"releasegroup:{_lq(term)} AND artist:{_lq(artist)}"
    else:                                                     # free words: any of them in the title or the artist, all needed
        w = [x for x in _fold(term).split() if x][:8]
        q = " AND ".join(f"(releasegroup:{x} OR artist:{x})" for x in w) or _lq(term)
    rgs = _mb("release-group/", q, 15, tries=8).get("release-groups", [])
    import concurrent.futures as cf

    def has_art(rg):
        try:
            req = urllib.request.Request(f"https://coverartarchive.org/release-group/{rg['id']}", headers={"User-Agent": MB_UA})
            with urllib.request.urlopen(req, timeout=6) as r:
                return rg if any(i.get("front") for i in json.loads(r.read()).get("images", [])) else None
        except Exception:
            return None
    with cf.ThreadPoolExecutor(6) as ex:
        for rg in ex.map(has_art, [g for g in rgs if g.get("id") not in seen]):
            if rg and rg["id"] not in seen:
                seen.add(rg["id"])
                out.append({"url": _caa(rg["id"], 1200), "thumb": _caa(rg["id"], 250), "title": rg.get("title", ""),
                            "artist": _credit(rg), "src": "Cover Art Archive"})


def set_cover(album, artist, url):
    if not any(rx.match(url or "") for rx in _COVER_OK.values()):
        raise ValueError("Unknown picture address")
    for n in (0, 1):
        try:
            data, ct = _get(url, 10)
            break
        except Exception:
            if n:
                raise ValueError("The picture could not be loaded")
            time.sleep(.5)
    if not _good_img((data, ct)):
        raise ValueError("The picture could not be loaded")
    p = _override_path(album, artist)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    S.write_safe(p, data)
    with _cov_lock:
        _covers.clear()
    _alb.update(key=None)
    return {"ok": True, "v": cover_version(album, artist)}


def reset_cover(album, artist):
    try:
        os.remove(_override_path(album, artist))
    except OSError:
        pass
    with _cov_lock:
        _covers.clear()
    _alb.update(key=None)
    return {"ok": True}


_sc, _sc_lock = S.ImgCache(12), threading.Lock()


def _get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) uwaudio"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def _clean(t):
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", t or "")
    return re.split(r"\s+(feat\.?|ft\.?|featuring)\s+", t, flags=re.I)[0].strip()


def split_stream_title(raw):
    """'Artist - Title' (also with – — / or ' by ') -> (artist, title)."""
    raw = (raw or "").strip()
    for sep in (" - ", " – ", " — ", " / ", " | "):
        if sep in raw:
            a, t = raw.split(sep, 1)
            return a.strip(), t.strip()
    m = re.match(r"(.+?)\s+by\s+(.+)$", raw, re.I)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    return "", raw


_ARTIST_SPLIT = r"\s*(?:,|&|\\|/|;|\+| x | X | and | és | feat\.?| ft\.?| vs\.?)\s*"


def _fold(t):
    import unicodedata
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip()


def _cover_lookup(artist, title):
    """Cover for a song heard on the radio: MusicBrainz recording -> its album -> Cover Art Archive. -> (data, type)"""
    names = [n for n in (_fold(x) for x in re.split(_ARTIST_SPLIT, _clean(artist), flags=re.I)) if n]
    t = _clean(title)
    if not names or not t:
        return None
    ok = lambda found: any(n in _fold(found) or _fold(found) in n for n in names if len(n) > 1)
    try:
        recs = _mb("recording/", f"recording:{_lq(t)} AND artist:{_lq(names[0])}", 8).get("recordings", [])
    except Exception:
        return None
    seen, tried = set(), 0
    for rec in recs:
        if int(rec.get("score", 0)) < 80 or not ok(_credit(rec)):
            continue
        rels = sorted(rec.get("releases") or [], key=lambda r: ((r.get("status") != "Official"),
                      ((r.get("release-group") or {}).get("primary-type") != "Album")))
        for rel in rels:
            rgid = (rel.get("release-group") or {}).get("id")
            if not rgid or rgid in seen:
                continue
            seen.add(rgid)
            res = _caa_get(rgid)
            if res:
                return res
            tried += 1
            if tried >= 3:
                return None
    return None


# ---- the big music stores know every new song on its release day (moOde's "Radio Cover+" uses them too).
#      Deezer is asked only when the open databases have nothing; iTunes is tried first. Free, no key;
#      strict artist + title match.
def _store_match(names, t, artist, title):
    a, tt = _fold(artist), _fold(re.sub(r"\s*[\(\[].*?[\)\]]", "", title or ""))
    return bool(a and tt) and any(n == a or (len(n) > 3 and (n in a or a in n)) for n in names) \
        and (tt == t or (len(t) > 4 and (t in tt or tt in t)))


def store_cover(artist, title):
    names = [n for n in (_fold(x) for x in re.split(_ARTIST_SPLIT, _clean(artist), flags=re.I)) if n]
    t = _fold(_clean(title))
    if not names or not t:
        return None
    q = f"{_clean(artist)} {_clean(title)}"
    try:                                                     # Deezer
        d = json.loads(_get("https://api.deezer.com/search?" + urllib.parse.urlencode({"q": q, "limit": 8}), 8)[0])
        for it in d.get("data") or []:
            if _store_match(names, t, (it.get("artist") or {}).get("name"), it.get("title_short") or it.get("title")):
                u = (it.get("album") or {}).get("cover_xl") or (it.get("album") or {}).get("cover_big")
                res = _good_img(_get(u, 10)) if u else None
                if res:
                    return (res[0], res[1] or "image/jpeg")
    except Exception as e:
        print("deezer cover:", e)
    return itunes_cover(artist, title)


def itunes_cover(artist, title):
    """Apple (iTunes Search API) song cover – clean, official artwork, also for brand-new songs.
    Free, no key, about 20 searches a minute (the radio covers are cached). Strict artist + title match."""
    names = [n for n in (_fold(x) for x in re.split(_ARTIST_SPLIT, _clean(artist), flags=re.I)) if n]
    t = _fold(_clean(title))
    if not names or not t:
        return None
    try:
        d = json.loads(_get("https://itunes.apple.com/search?" + urllib.parse.urlencode(
            {"term": f"{_clean(artist)} {_clean(title)}", "entity": "song", "limit": 8}), 8)[0])
        for it in d.get("results") or []:
            if _store_match(names, t, it.get("artistName"), it.get("trackName")):
                u = (it.get("artworkUrl100") or "").replace("100x100bb", "1400x1400bb")
                res = _good_img(_get(u, 10)) if u else None
                if res:
                    return (res[0], res[1] or "image/jpeg")
    except Exception as e:
        print("itunes cover:", e)
    return None


def lfm_artist_cover(artist):
    """last resort for brand-new songs that no database knows yet: the cover of the artist's best-known
    album (a picture of the right artist instead of the station logo)."""
    names = [n for n in (_fold(x) for x in re.split(_ARTIST_SPLIT, _clean(artist), flags=re.I)) if n]
    if not names:
        return None
    try:
        d = _lfm("artist.getTopAlbums", artist=artist, autocorrect=1, limit=5).get("topalbums", {})
    except Exception:
        return None
    who = _fold(((d.get("@attr") or {}).get("artist")) or "")
    if not who or not any(n == who or (len(n) > 3 and (n in who or who in n)) for n in names):
        return None
    for alb in (d.get("album") or [])[:5]:
        if (alb.get("name") or "").lower() in ("", "(null)"):
            continue
        res = _lfm_fetch(_lfm_url(alb.get("image")))
        if res:
            return res
    return None


def song_cover_online(artist, title):
    """Cover for a radio song (Last.fm, then MusicBrainz / Cover Art Archive). Cached; misses retried after 2 min."""
    key = (artist.lower(), title.lower())
    now = time.time()
    with _sc_lock:
        c = _sc.get(key)
        if c and (c[0] is not None or now - c[1] < 45):
            return c[0]
    res, failed = None, False
    try:
        # some stations send "Title - Artist": try both orders
        # Apple (iTunes) first – its covers are the cleanest; radio.itunes_first: false turns it off
        rc = S.CFG.get("radio") or {}
        res = ((rc.get("itunes_first", True) and (itunes_cover(artist, title) or itunes_cover(title, artist)))
               or lfm_song_cover(artist, title) or _cover_lookup(artist, title)
               or lfm_song_cover(title, artist) or _cover_lookup(title, artist)
               or ((S.CFG.get("radio") or {}).get("store_covers", True) and
                   (store_cover(artist, title) or store_cover(title, artist)))
               or lfm_artist_cover(artist))
    except Exception as e:
        print("song cover:", e)
        failed = True
    if failed:
        return None                              # network hiccup: don't remember it as "no cover", ask again next time
    with _sc_lock:
        _sc[key] = (res, now)
    return res


# ======================================================================= library
_alb = {"key": None, "list": []}


_COMP = set()          # (album, folder) of compilations without an AlbumArtist tag


def _album_dir(f):
    d = os.path.dirname(f)
    return re.sub(r"/(cd|disc|disk)\s*[-_]?\d+$", "", d, flags=re.I)


def _album_key(s):
    """Who an album belongs to. A compilation whose songs have no AlbumArtist tag would fall apart into one
    album per singer: songs of the same album in the same folder by many artists are "Various Artists"."""
    if s.get("AlbumArtist"):
        return s["AlbumArtist"]
    if (s.get("Album"), _album_dir(s.get("file", ""))) in _COMP:
        return "Various Artists"
    if s.get("Artist"):
        return s["Artist"]
    # untagged songs: same-named albums ("Greatest Hits") of different singers must not merge, so the folder
    # above the album folder (…/Nightwish/Greatest Hits/x.flac) stands in for the artist
    parts = _album_dir(s.get("file", "")).split("/")
    return parts[-2] if len(parts) >= 3 else ""


def albums():
    with mpd() as m:
        key = m.dict("stats").get("db_update")
        if _alb["key"] == key and key:
            return _alb["list"]
        try:
            songs = m.songs("listallinfo")
        except MPDError:
            songs = []
    groups = {}
    who = {}
    for s in songs:
        f = s.get("file", "")
        if f and not f.startswith(("http://", "https://")) and s.get("Album") and not s.get("AlbumArtist"):
            who.setdefault((s["Album"], _album_dir(f)), set()).add((s.get("Artist") or "").lower())
    _COMP.clear()
    _COMP.update(k for k, v in who.items() if len(v) > 2)
    for s in songs:
        f = s.get("file", "")
        if not f or f.startswith(("http://", "https://")) or not s.get("Album"):
            continue
        k = (s["Album"], _album_key(s), _album_dir(f))      # same name in another folder = another album
        g = groups.setdefault(k, {"album": k[0], "artist": k[1], "dir": k[2], "file": f, "year": (s.get("Date") or "")[:4], "qn": 0})
        qn = {"hires": 2, "cd": 1}.get(quality(f, s.get("Format", "")), 0)
        if qn > g["qn"]:                                        # the resolution stands beside the badge
            g["qn"], g["fmt"] = qn, format_line(f, s.get("Format", ""))
    lst = sorted(groups.values(), key=lambda g: (g["artist"].lower(), g["year"], g["album"].lower()))
    tops = {}
    for g in lst:
        g["q"] = {2: "hires", 1: "cd"}.get(g.pop("qn"), "")
        top = g["file"].split("/")[0]
        if top not in tops:     # USB sticks and the player's own folder: yes; network shares: no
            tops[top] = not top.startswith("nas-") and not os.path.islink(os.path.join(MUSIC_ROOT, top))
        g["del"] = tops[top]
        cv = cover_version(g["album"], g["artist"])
        if cv:
            g["cv"] = cv
    _alb.update(key=key, list=lst)
    return lst


def _track_sort(s):
    def num(v):
        try:
            return int((v or "0").split("/")[0])
        except ValueError:
            return 0
    return (num(s.get("Disc") or "1"), num(s.get("Track")), s.get("file", ""))


def album_tracks(album, artist, dir=""):
    if _alb["key"] is None:
        try:
            albums()            # knows which albums are compilations
        except (OSError, MPDError):
            pass
    with mpd() as m:
        res = [s for s in m.songs("find", "album", album) if (not artist or _album_key(s) == artist) and (not dir or _album_dir(s.get("file", "")) == dir)]
    return [{"file": s["file"], "title": s.get("Title") or os.path.basename(s["file"]), "artist": s.get("Artist", ""),
             "track": (s.get("Track") or "").split("/")[0], "time": float(s.get("duration") or s.get("Time") or 0),
             "q": quality(s["file"], s.get("Format", "")), "fmt": format_line(s["file"], s.get("Format", ""))} for s in sorted(res, key=_track_sort)]


def queue():
    with mpd() as m:
        q = m.songs("playlistinfo")
    out = []
    for s in q:
        f = s["file"]
        st = station_for_url(f) if f.startswith(("http://", "https://")) else None
        out.append({"pos": int(s.get("Pos", 0)), "file": f, "title": (st or {}).get("name") or s.get("Title") or os.path.basename(f),
                    "artist": "Radio" if st else s.get("Artist", ""), "station": (st or {}).get("id"),
                    "q": quality(f, s.get("Format", "")), "fmt": format_line(f, s.get("Format", ""))})
    return out


def update_library():
    with mpd() as m:
        m.cmd("update")


# ======================================================================= AirPlay (shairport-sync metadata pipe)
class AirPlay:
    def __init__(self):
        self.st = {"state": "stop", "title": "", "artist": "", "album": "", "from": "", "cover_id": 0,
                   "start": None, "cur": None, "end": None, "at": 0, "t": 0}
        self.cover = None
        self.pict_t = 0.0          # when the last picture came from the phone
        self.key = ""              # artist|album|title of the song the picture belongs to
        self.look = S.ImgCache(8)  # artist|album -> picture found on the internet (or None)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        item = re.compile(rb"<item><type>([0-9a-f]{8})</type><code>([0-9a-f]{8})</code><length>(\d+)</length>"
                          rb"(?:\s*<data encoding=\"base64\">\s*(.*?)</data>)?\s*</item>", re.S)
        while True:
            if S.DEMO or not os.path.exists(AIRPLAY_PIPE):
                time.sleep(5)
                continue
            try:
                with open(AIRPLAY_PIPE, "rb") as f:
                    buf = b""
                    while True:
                        chunk = f.read1(65536) if hasattr(f, "read1") else f.read(4096)
                        if not chunk:
                            break
                        buf += chunk
                        while True:
                            m = item.search(buf)
                            if not m:
                                buf = buf[-2_000_000:]
                                break
                            buf = buf[m.end():]
                            self._handle(bytes.fromhex(m.group(1).decode()).decode("latin1"),
                                         bytes.fromhex(m.group(2).decode()).decode("latin1"),
                                         base64.b64decode(m.group(4)) if m.group(4) else b"")
            except OSError:
                time.sleep(3)

    def set_volume(self, v):
        """during AirPlay the player's volume IS the AirPlay volume – one volume, not two stacked ones.
        Ask the phone to change it (its slider follows); if that is not possible, change shairport-sync's own volume."""
        base = ["dbus-send", "--system", "--print-reply", "--reply-timeout=1500", "--dest=org.gnome.ShairportSync", "/org/gnome/ShairportSync"]
        tries = ([base + ["org.gnome.ShairportSync.AdvancedRemoteControl.SetVolume", f"int32:{int(v)}"]],
                 [base + ["org.gnome.ShairportSync.RemoteControl.SetAirplayVolume", f"double:{-144.0 if v <= 0 else (v / 100.0) * 30.0 - 30.0}"]])
        for (cmd,) in tries:
            try:
                if subprocess.run(cmd, capture_output=True, timeout=3).returncode == 0:
                    self.st["vol"], self.st["vol_t"], self.st["vol_own"] = int(v), time.time(), True
                    return True
            except (OSError, subprocess.SubprocessError):
                pass
        return False

    def _handle(self, typ, code, data):
        st = self.st
        txt = data.decode("utf-8", "replace")
        if typ == "core":
            if code == "minm":
                st["title"] = txt
            elif code == "asar":
                st["artist"] = txt
            elif code == "asal":
                st["album"] = txt
        elif typ == "ssnc":
            if code in ("pbeg", "prsm"):
                if code == "pbeg":
                    self.beg_t = time.time()
                st["state"] = "play"
            elif code == "pfls":
                st["state"] = "pause"
            elif code == "pend":
                # between two songs the phone often ends the play session for a moment – keep showing
                # AirPlay (the last song, paused) for a few seconds instead of jumping back to the last album of My music
                st["state"] = "stop"
                st["stop_t"] = time.time()
            elif code == "snam":
                st["from"] = txt
            elif code == "pvol":                       # the phone's AirPlay volume ("-30…0 dB,…"; -144 = muted)
                try:
                    av = float(txt.split(",")[0])
                    was, own, now = st.get("vol"), st.get("vol_t", 0) if st.get("vol_own") else 0, time.time()
                    st["vol"] = 0 if av <= -144 else max(0, min(100, round((av + 30) / 30 * 100)))
                    if now - own > 4:
                        st["vol_own"] = False
                        st["vol_t"] = now
                        # turned on the phone – the slider shows on screen (not when a session just begins)
                        if was is not None and was != st["vol"] and now - getattr(self, "beg_t", 0) > 4 and STATE.get("source") == "airplay":
                            nudge("volume", st["vol"])
                except (ValueError, IndexError):
                    pass
            elif code == "PICT" and len(data) > 100:
                # AirPlay 2 sends the same picture again and again (e.g. on every volume change) – only a
                # really new picture counts, otherwise the screen reloaded the cover each time and stalled for a moment
                self.pict_t = time.time()
                h = hashlib.md5(data).hexdigest()
                if h != getattr(self, "pict_h", None) or not self.cover:
                    self.pict_h = h
                    self.cover = (data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
                    st["cover_id"] += 1
            elif code == "mden":
                self._song_changed()
            elif code == "prgr":
                try:
                    a, b, c = (int(x) for x in txt.split("/"))
                    st.update(start=a, cur=b, end=c, at=time.time())
                except ValueError:
                    pass
        st["t"] = time.time()

    def _song_changed(self):
        """End of a metadata block. A new song: the old picture goes (unless the phone has just sent the new one
        first), and if the phone sends none within a few seconds, the album cover is looked up in the open MusicBrainz / Cover Art Archive."""
        st = self.st
        key = f'{st["artist"]}|{st["album"]}|{st["title"]}'
        if key == self.key or not st["title"]:
            return
        self.key = key
        if time.time() - self.pict_t > 2.5:
            self.cover = None
            st["cover_id"] += 1
        threading.Thread(target=self._fallback, args=(key, st["artist"], st["album"], st["title"]), daemon=True).start()

    def _fallback(self, key, artist, album, title=""):
        time.sleep(4)
        if self.key != key or (self.cover and time.time() - self.pict_t < 8):
            return                                             # the phone sent its picture after all
        ak = f"{artist}|{album}|{title}".lower()
        if ak not in self.look:
            self.look[ak] = None
            try:
                self.look[ak] = (album_cover_online(artist, album, full=album) if album else None) \
                    or song_cover_online(artist, title)
            except Exception:
                pass
        if self.look.get(ak) and self.key == key:
            self.cover = self.look[ak]
            self.st["cover_id"] += 1
            self.st["t"] = time.time()

    AP_GAP = 10                                    # seconds a short AirPlay stop still counts as AirPlay

    def view(self):
        st = self.st
        gap = st["state"] == "stop" and time.time() - st.get("stop_t", 0) < self.AP_GAP
        if st["state"] == "stop" and not gap and (st["title"] or st.get("vol") is not None):
            st.update(title="", artist="", album="", vol=None)      # really stopped: forget the song
        dur = el = 0
        if st["start"] is not None and st["end"]:
            dur = max(0, (st["end"] - st["start"]) / 44100)
            el = max(0, (st["cur"] - st["start"]) / 44100)
            if st["state"] == "play":
                el += time.time() - st["at"]
            el = min(el, dur)
        return {"state": "pause" if gap else st["state"], "title": st["title"], "artist": st["artist"], "album": st["album"],
                "from": st["from"], "duration": dur, "elapsed": el, "vol": st.get("vol"),
                "cover": f"api/cover/airplay?v={st['cover_id']}" if self.cover else None}

    def control(self, action):
        meth = {"toggle": "PlayPause", "next": "Next", "previous": "Previous", "pause": "Pause", "stop": "Stop"}.get(action)
        if meth:
            S.run("busctl", "--system", "call", "org.gnome.ShairportSync", "/org/gnome/ShairportSync",
                  "org.gnome.ShairportSync.RemoteControl", meth, timeout=5)

    def stop(self):
        self.control("stop")
        if self.st["state"] == "play":
            S.run("systemctl", "restart", "shairport-sync")
        self.st["state"] = "stop"


# ======================================================================= Bluetooth (BlueZ AVRCP via busctl)
class Bluetooth:
    def __init__(self):
        self.player = None

    def poll(self):
        if S.DEMO or not S.CFG["services"].get("bluetooth", True):
            return None
        code, out = S.run("busctl", "--system", "--json=short", "call", "org.bluez", "/",
                          "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", timeout=4)
        if code or not out:
            return None
        try:
            objs = json.loads(out)["data"][0]
        except (ValueError, KeyError, IndexError):
            return None
        names = {p: v["org.bluez.Device1"].get("Alias", {}).get("data", "")
                 for p, v in objs.items() if "org.bluez.Device1" in v and v["org.bluez.Device1"].get("Connected", {}).get("data")}
        # the audio link itself: "active" the moment the phone sends sound – many phones report
        # their play state (AVRCP) only much later, so this is what switches over right away
        streaming = {p.rsplit("/", 1)[0] for p, v in objs.items()
                     if "org.bluez.MediaTransport1" in v and (v["org.bluez.MediaTransport1"].get("State") or {}).get("data") in ("active", "pending")}
        self._volumes(objs, names)
        for path, ifs in objs.items():
            mp = ifs.get("org.bluez.MediaPlayer1")
            if not mp:
                continue
            dev = path.rsplit("/", 1)[0]
            if dev not in names:
                continue
            tr = (mp.get("Track") or {}).get("data") or {}
            g = lambda k: (tr.get(k) or {}).get("data", "")
            status = (mp.get("Status") or {}).get("data", "stopped")
            if dev in streaming:
                status = "playing"
            self.player = path
            return {"state": {"playing": "play", "paused": "pause"}.get(status, "stop"),
                    "title": g("Title"), "artist": g("Artist"), "album": g("Album"),
                    "duration": (g("Duration") or 0) / 1000, "elapsed": ((mp.get("Position") or {}).get("data") or 0) / 1000,
                    "from": names[dev], "vol": self.vol}
        self.player = None
        for dev in streaming:
            if dev in names:
                return {"state": "play", "title": "", "artist": "", "album": "", "duration": 0, "elapsed": 0, "from": names[dev], "vol": self.vol}
        return {"state": "stop", "from": next(iter(names.values()), "")} if names else None

    # with Bluetooth the player's volume IS the phone's volume (like AirPlay): turned here the phone's slider
    # follows, turned on the phone it shows here
    vol, vol_t, vdev, dev_t = 100, 0.0, None, 0.0

    def _volumes(self, objs, names):
        """The volume (0…127) of the connected phone's audio link, as BlueZ knows it."""
        best = None
        for p, v in objs.items():
            tr = v.get("org.bluez.MediaTransport1")
            if not tr:
                continue
            dev = (tr.get("Device") or {}).get("data") or p.rsplit("/", 1)[0]
            if dev in names and (best is None or (tr.get("State") or {}).get("data") == "active"):
                best = (dev, (tr.get("Volume") or {}).get("data"))
        if not best:
            return
        if best[0] != self.vdev:                 # another phone
            self.vdev, self.vol, self.vol_t, self.dev_t = best[0], 100, 0.0, time.time()
        if best[1] is not None and self._heard(best[1]):
            NUDGE.update(t=time.time(), kind="volume", value=self.vol)      # (sent with the state being built now)

    def _heard(self, raw):
        """A volume (0…127) reported by the phone. -> True when it was turned on the phone: the slider then shows on screen."""
        now = time.time()
        if now - self.vol_t < 1.5:               # just turned here: BlueZ needs a moment
            return False
        v = max(0, min(100, round(int(raw) / 127 * 100)))
        was, self.vol = self.vol, v
        # not after a turn on the player (phones round it to their own steps), nor while a phone is just connecting
        return v != was and now - self.vol_t > 4 and now - self.dev_t > 4 and STATE.get("source") == "bluetooth" and not _hw_volume()

    def watch(self):
        """the phone's volume buttons at once, not only with the next look a second later."""
        while not S.DEMO:
            try:
                p = subprocess.Popen(["busctl", "--system", "--json=short", "monitor", "--match=type='signal',"
                                      "interface='org.freedesktop.DBus.Properties',member='PropertiesChanged',arg0='org.bluez.MediaTransport1'"],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                for line in p.stdout:
                    try:
                        m = json.loads(line)
                        raw = m["payload"]["data"][1]["Volume"]["data"]
                    except (ValueError, KeyError, IndexError, TypeError):
                        continue
                    if self.vdev and str(m.get("path", "")).startswith(self.vdev + "/") and self._heard(raw):
                        nudge("volume", self.vol)
                p.wait()
            except Exception as e:
                print("bluetooth volume:", e)
            time.sleep(10)

    def set_volume(self, v):
        if not self.vdev:
            return False
        n = round(max(0, min(100, v)) * 127 / 100)
        n = n << 8 | n if n else 0x8080          # left and right; 0 = muted
        code, _ = S.run("busctl", "--system", "set-property", "org.bluealsa",
                        self.vdev.replace("/org/bluez/", "/org/bluealsa/") + "/a2dpsnk/source",
                        "org.bluealsa.PCM1", "Volume", "q", str(n), timeout=3)
        if code:
            return False
        self.vol, self.vol_t = int(v), time.time()
        return True

    def control(self, action):
        meth = {"toggle": None, "next": "Next", "previous": "Previous", "pause": "Pause", "stop": "Pause", "play": "Play"}.get(action)
        if not self.player:
            return
        if action == "toggle":
            meth = "Pause" if STATE.get("state") == "play" else "Play"
        if meth:
            S.run("busctl", "--system", "call", "org.bluez", self.player, "org.bluez.MediaPlayer1", meth, timeout=5)


# ======================================================================= Line in / phono (USB sound card, e.g. Behringer UFO202)
class LineIn:
    """the sound from a USB input (turntable through the UFO202's phono stage, or AUX) goes to the
    player's output. Read with arecord, gain (and volume, when the card has no hardware volume) applied here,
    played with aplay into "uwout" – so EQ, pop-free mode and the spectrum work as for every other source."""
    RATE = 48000

    def __init__(self):
        self.kind = None            # "phono" / "aux" / None
        self.rec = self.play = self.th = None
        self.level = [0.0, 0.0]
        self.peak_t = 0.0
        # song recognition – the last ~12 s of sound, when music started, when it last went quiet
        self.ring, self.ring_n = [], 0
        self.music_t = self.quiet_t = 0.0
        self.song, self.cover, self.cover_id = None, None, 0
        self.last_try, self.tries_t, self.gap = 0.0, 0.0, True
        self.rec_th = None
        self.rec_log = []          # the last attempts, for the status report
        self.level_db = (-140.0, -140.0)
        self.vu_top = -60.0
        self.paused = None         # "phono" / "aux" while paused – the turntable stays the source
        self.resume = False
        self.tap = self.mark = None    # the recorder (vinyl.py) listens here

    def _rlog(self, msg):
        self.rec_log = (self.rec_log + [time.strftime("%H:%M:%S ") + msg])[-15:]
        print("vinyl id:", msg, flush=True)

    def rec_status(self):
        return {"thread": bool(self.rec_th and self.rec_th.is_alive()), "shazam": S.SHAZAM, "kind": self.kind,
                "running": self.running(), "ring_s": round(self.ring_n / self.RATE, 1), "gap": self.gap,
                "music_s": round(time.time() - self.music_t, 1) if self.music_t else 0,
                "quiet_s": round(time.time() - self.quiet_t, 1) if self.quiet_t else 0,
                "level": [round(v, 3) for v in self.level], "song": self.song, "log": self.rec_log}

    def recognize_on(self):
        return bool((S.CFG.get("linein") or {}).get("recognize")) and S.SHAZAM.get("state") == "ready"

    def _keep(self, st):
        """Remember the last ~12 s (after the gain) and follow music / silence – between two songs of a record there is a quiet groove."""
        now = time.time()
        loud = float(abs(st).max(initial=0)) > 250            # ~ -42 dBFS: music, not the hiss of the groove
        if loud:
            if not self.music_t:
                self.music_t = now
            self.quiet_t = 0.0
        else:
            if not self.quiet_t:
                self.quiet_t = now
            if now - self.quiet_t > 1.8:                     # a pause between songs
                self.music_t, self.gap = 0.0, True
        self.ring.append(st.astype("int16"))
        self.ring_n += len(st)
        while self.ring and self.ring_n - len(self.ring[0]) >= self.RATE * 12:
            self.ring_n -= len(self.ring.pop(0))

    def _rec_loop(self):
        import wave
        try:
            import numpy as np
        except ImportError:
            return
        wav = "/tmp/uwaudio-vinyl.wav"
        helper = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "vinylid.py")
        py = os.path.join(S.SHAZAM_DIR, "bin", "python")
        self._rlog("listening")
        while self.running() and self.kind:
            time.sleep(1)
            now = time.time()
            if self.quiet_t and now - self.quiet_t > 25 and self.song:          # the record has ended
                self.song, self.cover = None, None
            if not self.recognize_on():
                continue
            # a new song (after a pause) is tried once it has played 9 s; otherwise every 25 s (75 s when
            # the song is already known) – as long as the last 10 s are music, not just the quiet hiss of the groove
            fresh = self.gap and self.music_t and now - self.music_t >= 9
            wait = 8 if fresh else (60 if self.song else 20)   # fewer questions (known song: every 60 s)
            fails = getattr(self, "rec_fails", 0)
            if fails:                                    # the service did not answer – wait longer each time
                wait = max(wait, min(300, 30 * 2 ** (fails - 1)))   # 30 s, 60 s, 2 min, 4 min, 5 min
            if now - self.last_try < wait:
                continue
            try:
                blocks = list(self.ring)
                if not blocks:
                    continue
                x = np.concatenate(blocks)[-self.RATE * 10:].astype(np.float32)
                if len(x) < self.RATE * 8:
                    continue
                rms = float(np.sqrt(np.mean(np.square(x))))
                db = 20 * math.log10(max(rms, 1.0) / 32768)
                if db < -62:                                                    # only real silence is skipped
                    if now - getattr(self, "quiet_log", 0) > 60:
                        self.quiet_log = now
                        self._rlog(f"too quiet to recognise ({db:.0f} dB)")
                    continue
                self.last_try = now
                mono = x.mean(axis=1) if x.ndim == 2 else x
                n = len(mono) // 3 * 3
                m16 = mono[:n].reshape(-1, 3).mean(axis=1)                    # 48 kHz -> 16 kHz (what Shazam listens to)
                # turned up by its loudness (RMS), not by its loudest click – a record's crackle used to
                # stop quiet music being lifted. Up to +40 dB, softly limited; only for the recognition, not what you hear
                m16 = m16 - float(m16.mean())
                r16 = float(np.sqrt(np.mean(np.square(m16)))) or 1.0
                g = min(4000.0 / r16, 100.0)
                m16 = np.tanh(m16 * g / 30000.0) * 30000.0
                with wave.open(wav, "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
                    w.writeframes(np.clip(m16, -32768, 32767).astype(np.int16).tobytes())
                r = subprocess.run([py, helper, wav], capture_output=True, text=True, timeout=30)
                res = json.loads((r.stdout or "{}").strip().splitlines()[-1] or "{}")
            except subprocess.TimeoutExpired:
                self.rec_fails = getattr(self, "rec_fails", 0) + 1
                self._rlog(f"no answer from the recognition service (try again in {min(300, 30 * 2 ** (self.rec_fails - 1))} s)")
                continue
            except Exception as e:
                self.rec_fails = getattr(self, "rec_fails", 0) + 1
                self._rlog(f"error: {e}")
                continue
            if res.get("error"):
                self.rec_fails = getattr(self, "rec_fails", 0) + 1
                self._rlog("error: " + res["error"] + " " + (r.stderr or "")[-200:])
                continue
            self.rec_fails = 0
            if not res.get("title"):
                self._rlog(f"no match ({db:.0f} dB, lifted +{20 * math.log10(g):.0f} dB)")
                continue                                                         # not known (yet): try again later
            self.gap = False
            if self.mark:                                   # the recorder wants to know every answer, and where in the song it was
                self.mark(res, time.time() - now, res.get("offset"))
            if self.song and (self.song["title"], self.song["artist"]) == (res["title"], res["artist"]):
                self._rlog("same song")
                continue
            cover = None
            if res.get("cover"):
                try:
                    with urllib.request.urlopen(urllib.request.Request(res["cover"], headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as f:
                        data = f.read(4_000_000)
                    cover = (data, "image/png" if data[:4] == b"\x89PNG" else "image/jpeg")
                except Exception:
                    cover = None
            self.song = {"title": res["title"], "artist": res.get("artist", ""), "album": res.get("album", "")}
            self.cover = cover
            self.cover_id += 1
            self._rlog(f'{self.song["artist"]} - {self.song["title"]} ({db:.0f} dB)')

    @staticmethod
    def device():
        """The first USB card that can record (its ALSA id), or None."""
        try:
            cards = open("/proc/asound/cards").read()
        except OSError:
            return None
        for m in re.finditer(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*USB-Audio", cards, re.M):
            if os.path.exists(f"/proc/asound/card{m.group(1)}/pcm0c"):
                return m.group(2)
        return None

    def gain(self):
        c = S.CFG.get("linein") or {}
        db = float(c.get("gain_" + (self.kind or "aux"), 6.0 if self.kind == "phono" else 0.0))
        return 10 ** (max(-12.0, min(24.0, db)) / 20)

    def _soft_volume(self):
        """With a hardware volume control MPD already turns the card itself – then nothing to do here."""
        a = S.CFG.get("audio") or {}
        now = time.time()
        if now - getattr(self, "_hw_t", 0) > 3:            # the card check (runs amixer) only every 3 s
            dev, idx = S.alsa_device()
            self._hw, self._hw_t = bool(a.get("volume") == "hardware" and idx is not None and S.mixer_control(idx)), now
        if self._hw:
            return 1.0
        v = max(0, min(100, int((STATE or {}).get("volume", 50) or 0)))
        return 0.0 if v <= 0 else (math.exp(v / 25.0) - 1) / (math.exp(4) - 1)   # MPD's software curve

    def _pump(self):
        import array
        try:
            import numpy as np
        except ImportError:
            np = None
        n = 512 * 2                                        # samples per block (stereo S16) – ~11 ms, was ~21 ms
        vol, t_vol = self._soft_volume(), time.time()
        k_prev = None
        rec, play = self.rec, self.play                    # keep our own handles – stop() may clear them meanwhile
        while rec and play and rec.poll() is None and self.rec is rec:
            buf = rec.stdout.read(n * 2)
            if not buf:
                break
            if time.time() - t_vol > .05:                  # the knob is read 20× a second (was 2×)
                vol, t_vol = self._soft_volume(), time.time()
            k = self.gain() * vol
            if np is not None:
                raw = np.frombuffer(buf[: len(buf) // 4 * 4], dtype=np.int16)
                if self.tap:
                    try:
                        self.tap(raw)
                    except Exception as e:                 # the music goes on whatever happens
                        print("vinyl recorder:", e, flush=True)
                # song recognition hears the input itself – not turned down by the volume knob
                self._keep(raw.reshape(-1, 2) if raw.size >= 2 else raw.reshape(-1, 1))
                x = raw.astype(np.float32)
                if k_prev is not None and abs(k - k_prev) > 1e-6 and raw.size >= 4:
                    # a short ramp over the block: no click when the volume jumps
                    rmp = np.linspace(k_prev, k, raw.size // 2, dtype=np.float32)
                    x = (x.reshape(-1, 2) * rmp[:, None]).reshape(-1)
                else:
                    x *= k
                k_prev = k
                np.clip(x, -32768, 32767, out=x)
                st = x.reshape(-1, 2) if x.size >= 2 else x.reshape(-1, 1)
                self.level = [float(np.abs(st[:, 0]).max(initial=0)) / 32768, float(np.abs(st[:, -1]).max(initial=0)) / 32768]
                # the VU meters want the loudness in dB (RMS). A record is much quieter than a digital master
                # and the volume knob must not move the needles, so the input itself is measured and lifted so that
                # the loudest moments of the last half minute reach about +1 VU
                rw = raw.reshape(-1, 2) if raw.size >= 2 else raw.reshape(-1, 1)
                ms = np.mean(np.square(rw, dtype=np.float64), axis=0)
                dl = 10 * math.log10(ms[0] / 1073741824 + 1e-14); dr = 10 * math.log10(ms[-1] / 1073741824 + 1e-14)
                self.vu_top = max(dl, dr, self.vu_top - 0.025)        # falls ~0.6 dB a second
                ref = float((S.CFG.get("clock") or {}).get("vu_ref", -8))
                lift = max(0.0, min(30.0, ref + 1.0 - max(self.vu_top, -60.0)))
                self.level_db = (round(dl + lift, 1), round(dr + lift, 1))
                try:
                    play.stdin.write(x.astype(np.int16).tobytes())
                except (BrokenPipeError, OSError, ValueError, AttributeError):
                    break
                continue
            a = array.array("h"); a.frombytes(buf[: len(buf) // 2 * 2])
            l = r = 0
            for i in range(0, len(a), 2):
                x = int(a[i] * k); y = int(a[i + 1] * k) if i + 1 < len(a) else 0
                x = 32767 if x > 32767 else -32768 if x < -32768 else x
                y = 32767 if y > 32767 else -32768 if y < -32768 else y
                a[i] = x
                if i + 1 < len(a):
                    a[i + 1] = y
                ax, ay = abs(x), abs(y)
                if ax > l: l = ax
                if ay > r: r = ay
            self.level = [l / 32768, r / 32768]
            try:
                play.stdin.write(a.tobytes())
            except (BrokenPipeError, OSError, ValueError, AttributeError):
                break
        if self.rec is rec:
            self.stop(quiet=True)

    def start(self, kind):
        dev = self.device()
        if not dev:
            raise ValueError("No USB input found – plug in the UFO202 (or another USB sound card with an input).")
        self.stop(quiet=True)
        self.kind = kind
        fmt = ["-f", "S16_LE", "-r", str(self.RATE), "-c", "2", "-t", "raw", "-q"]
        self.rec = subprocess.Popen(["arecord", "-D", f"plughw:CARD={dev},DEV=0", "-B", "40000"] + fmt,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        # "plug:" in front – with the spectrum tap and an amplifier that takes 32-bit samples only
        # (InnoMaker AMP Pro) "uwout" goes straight to the card, and 16-bit sound was refused: no sound at all
        self.play = subprocess.Popen(["aplay", "-D", "plug:uwout", "-B", "60000"] + fmt,
                                     stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        # small pipes between the recorder, the volume and the player. A full 64 KB pipe held ~⅓ s of
        # sound, so a turn of the volume knob was heard about a second later
        for fd in (self.rec.stdout.fileno(), self.play.stdin.fileno()):
            try:
                import fcntl
                fcntl.fcntl(fd, 1031, 8192)                  # F_SETPIPE_SZ
            except (OSError, ImportError):
                pass
        self.th = threading.Thread(target=self._pump, daemon=True, name="linein")
        self.th.start()
        self.ring, self.ring_n, self.music_t, self.quiet_t, self.gap, self.last_try = [], 0, 0.0, 0.0, True, 0.0
        if not self.resume:                                  # after a pause the same record goes on: keep its title
            self.song, self.cover = None, None
        self.resume, self.paused = False, None
        if (S.CFG.get("linein") or {}).get("recognize"):
            if S.SHAZAM.get("state") != "ready":
                threading.Thread(target=S.ensure_shazam, daemon=True).start()
            if not (getattr(self, "rec_th", None) and self.rec_th.is_alive()):    # one listener only
                self.rec_th = threading.Thread(target=self._rec_loop, daemon=True, name="vinylid")
                self.rec_th.start()

    def stop(self, quiet=False):
        for p in (self.rec, self.play):
            try:
                if p and p.poll() is None:
                    p.terminate()
            except OSError:
                pass
        for p in (self.rec, self.play):                  # wait until the USB input is free again –
            try:                                         # a quick restart found it still busy: no sound
                if p:
                    p.wait(timeout=1.5)
            except Exception:                            # noqa: BLE001
                try:
                    p.kill()
                except OSError:
                    pass
        self.rec = self.play = None
        if not quiet:
            self.kind = None
        self.level = [0.0, 0.0]

    def running(self):
        return bool(self.rec and self.rec.poll() is None and self.play and self.play.poll() is None)

    def view(self):
        st = "play"
        if not self.kind:
            if not self.paused:
                return None
            st, kind = "pause", self.paused                   # paused – still the turntable, not the radio
        else:
            kind = self.kind
            if not self.running():
                self.kind = None
                return None
        name = {"phono": "Turntable", "aux": "AUX"}[kind]
        if self.song:                                   # recognised song
            return {"state": st, "title": self.song["title"], "artist": self.song["artist"], "album": self.song["album"],
                    "duration": 0, "elapsed": 0, "from": self.device() or "",
                    "cover": f"api/cover/line?v={self.cover_id}" if self.cover else
                             f"api/songcover?a={urllib.parse.quote(self.song['artist'])}&t={urllib.parse.quote(self.song['title'])}"}
        return {"state": st, "title": name, "artist": "", "album": "", "duration": 0, "elapsed": 0,
                "from": self.device() or ""}

    def control(self, action):
        if action == "stop":
            self.paused = None
            self.stop()
        elif action in ("toggle", "pause") and self.kind:
            k = self.kind
            self.stop()
            self.paused = k
        elif action in ("toggle", "play") and self.paused:
            self.resume = True
            line_in(self.paused)


AIRPLAY, BT, LINE = AirPlay(), Bluetooth(), LineIn()

# ======================================================================= unified state
STATE = {}
VREC = None
CDROM = None                                 # cd.py
ADDONS = []
NUDGE = {"t": 0, "kind": "", "value": None}


def nudge(kind, value=None):
    """Something happened on the device itself (rotary encoder): wake the screen, show the change."""
    NUDGE.update(t=time.time(), kind=kind, value=value)
    try:
        s = build_state()
        _publish(s)
    except Exception:
        pass
ACTIVE = {"src": None}
_listeners, _l_lock = [], threading.Lock()
_prev_play = {}


def subscribe():
    q = []
    ev = threading.Event()
    with _l_lock:
        _listeners.append((q, ev))
    return q, ev


def unsubscribe(item):
    with _l_lock:
        if item in _listeners:
            _listeners.remove(item)


def _publish(state):
    with _l_lock:
        for q, ev in _listeners:
            q.append(state)
            del q[:-5]
            ev.set()


# ---- ICY titles with Hungarian (or other non-UTF-8) accents
# Many stations send their song titles in Windows-1250 / Latin-2. MPD only accepts UTF-8 and turns
# every other accented letter into "?". When that happens we read the title from the stream
# ourselves (one short request per song change) and decode it properly.
_icy = {"key": None, "fixed": None, "busy": False}


def _decode_meta(b):
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        pass
    try:
        return b.decode("cp1250")
    except UnicodeDecodeError:
        return b.decode("latin-1", "replace")


def _read_icy_title(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 uwaudio", "Icy-MetaData": "1"})
    with urllib.request.urlopen(req, timeout=8) as r:
        n = int(r.headers.get("icy-metaint") or 0)
        if not n:
            return None
        for _ in range(3):               # the first block can be empty
            r.read(n)
            ln = r.read(1)
            if not ln:
                return None
            meta = r.read(ln[0] * 16)
            m = re.search(rb"StreamTitle='(.*?)';", meta, re.S)
            if m and m.group(1).strip():
                return _decode_meta(m.group(1)).strip()
    return None


def _same_shape(fixed, raw):
    if len(fixed) != len(raw):
        return False
    return all(a == b or b == "?" for a, b in zip(fixed, raw))


_HU_WORDS = {"r?di?": "rádió", "rádi?": "rádió", "r?dió": "rádió", "sl?ger": "sláger", "sl?gerek": "slágerek", "h?rek": "hírek", "?l?": "élő",
             "zen?": "zené", "m?sor": "műsor", "reggeli?": "reggeli", "id?j?r?s": "időjárás", "legjobb": "legjobb", "k?zvet?t?s": "közvetítés"}


def _guess_accents(t):
    """Last resort when the stream itself is unreadable: fix a few common words."""
    def fix(m):
        w = m.group(0)
        r = _HU_WORDS.get(w.lower())
        if not r:
            return w
        return r.upper() if w.isupper() and len(w) > 1 else (r[0].upper() + r[1:] if w[0].isupper() else r)
    return re.sub(r"[\w?]+", fix, t)


def icy_fixed(url, raw):
    key = (url, raw)
    if _icy["key"] == key:
        return _icy["fixed"] or _guess_accents(raw)
    if not _icy["busy"]:
        _icy.update(busy=True)

        def job():
            try:
                t = _read_icy_title(url)
                _icy.update(key=key, fixed=t if t and (_same_shape(t, raw) or "?" not in t) else None)
            except Exception as e:
                _icy.update(key=key, fixed=None)
                print("icy:", e)
            _icy["busy"] = False
        threading.Thread(target=job, daemon=True).start()
    return _guess_accents(raw)


def _is_station_name(artist, sname):
    import unicodedata
    strip = lambda x: "".join(c for c in unicodedata.normalize("NFKD", x) if c.isascii())
    a, n = re.sub(r"[^a-z0-9]", "", strip(_guess_accents(artist).lower())), re.sub(r"[^a-z0-9]", "", strip(sname.lower()))
    return bool(a and n) and (n in a or a in n)


# ---- "now playing" from the station's own API (Radio Paradise, AzuraCast stations such as Mother Earth)
_np = {"sid": None, "t": 0, "data": None, "busy": False}


def norm_name(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _np_fetch(stn):
    kind, url = stn.get("np") or "", stn.get("url") or ""
    try:
        if kind.startswith("rp:"):
            d = json.loads(_get("https://api.radioparadise.com/api/now_playing?chan=" + kind[3:], 8)[0])
            return {"artist": d.get("artist", ""), "title": d.get("title", ""), "album": d.get("album", ""), "cover": d.get("cover") or None}
        if kind == "azuracast":
            m = re.match(r"(https?://[^/]+)/listen/([^/]+)/", url)
            if m:
                d = json.loads(_get(f"{m.group(1)}/api/nowplaying/{m.group(2)}", 8)[0])
                song = (d.get("now_playing") or {}).get("song") or {}
                return {"artist": song.get("artist", ""), "title": song.get("title", ""), "album": song.get("album", ""), "cover": song.get("art") or None}
    except Exception as e:
        print("now playing:", stn.get("name"), e)
    return None


# ---- stations whose stream carries no song titles (e.g. Rádió 1 on connectmedia): ask the Icecast
#      server's public status page. When the station's own mount has no title, a sister mount of the same
#      station on the same server often has one (Rádió 1 sends the same programme to its regional streams).
_ice = {"key": None, "t": 0, "raw": "", "busy": False, "dead": {}}


def _ice_fetch(url, sname):
    m = re.match(r"(https?://[^/]+)(/[^?]*)", url or "")
    if not m:
        return ""
    base, mount = m.group(1), m.group(2).rstrip("/")
    if time.time() - _ice["dead"].get(base, 0) < 600:
        return ""
    try:
        d = json.loads(_get(base + "/status-json.xsl", 6)[0].decode("utf-8", "replace"))
    except Exception:
        _ice["dead"][base] = time.time()
        return ""
    srcs = (d.get("icestats") or {}).get("source") or []
    if isinstance(srcs, dict):
        srcs = [srcs]
    song = lambda t: bool(t) and " - " in t and not _is_station_name(t, sname)
    mine = [x for x in srcs if (urllib.parse.urlparse(x.get("listenurl") or "").path.rstrip("/") == mount)]
    for x in mine:
        t = (x.get("title") or "").strip()
        if t and (song(t) or " - " in t):
            return t
    want = _fold(sname)
    words = [w for w in want.split() if len(w) > 0]
    sisters = [x for x in srcs if x not in mine and words
               and all(w in _fold((x.get("server_name") or "") + " " + (x.get("server_description") or "")
                                  + " " + (x.get("listenurl") or "")) for w in words)]
    titles = [(x.get("title") or "").strip() for x in sisters]
    titles = [t for t in titles if " - " in t]
    if not titles:
        return ""
    # the title most sister streams agree on (local ads differ, the music is the same)
    best = max(set(titles), key=titles.count)
    return best


# ---- a "twin" stream with song titles. Many stations run several streams of the same programme
#      (regional or other-bitrate streams); some of them carry the titles even when ours doesn't. Found once
#      through the open radio-browser.info directory, checked by listening for a title, remembered for 12 h.
_twin = {}            # station id -> (twin url or None, time)
_twin_busy = set()


def _twin_find(stn, url):
    import stations as STN
    name, cc = (stn.get("name") or "").strip(), (stn.get("country") or "").strip().upper() or None
    if not name:
        return None
    want = _fold(name)
    seen, cands = {url.rstrip("/")}, []
    hits = STN.rb_search(name, cc) if cc else []
    for h in (hits or STN.rb_search(name)):          # other countries only when the station's own has none
        u = (h.get("url_resolved") or h.get("url") or "").strip()
        if not u or u.rstrip("/") in seen:
            continue
        if want not in _fold(h.get("name")):
            continue
        seen.add(u.rstrip("/"))
        cands.append(u)
    for u in cands[:10]:
        try:
            t = _read_icy_title(u)
        except Exception:
            continue
        if t and " - " in t:
            print("twin stream for", name, "->", u, "|", t)
            return u
    print("twin stream for", name, ": none of", len(cands), "streams sends titles")
    return None


def twin_title(stn, url):
    sid = stn.get("id") or url
    tw = _twin.get(sid)
    if not tw or time.time() - tw[1] > 43200:
        if sid in _twin_busy:
            return ""
        _twin_busy.add(sid)
        try:
            tw = (_twin_find(stn, url), time.time())
            _twin[sid] = tw
        finally:
            _twin_busy.discard(sid)
    if not tw[0]:
        return ""
    try:
        return _read_icy_title(tw[0]) or ""
    except Exception:
        return ""


def icecast_title(stn, url):
    """Cached; refreshed in the background every 15 s while that station plays. '' when nothing found."""
    key = (stn or {}).get("id") or url
    if _ice["key"] != key:
        _ice.update(key=key, t=0, raw="")
    if time.time() - _ice["t"] > 15 and not _ice["busy"]:
        _ice.update(busy=True, t=time.time())

        def job(k=key, sname=(stn or {}).get("name") or ""):
            try:
                r = _ice_fetch(url, sname)
            except Exception as e:
                print("icecast status:", e)
                r = ""
            if not r:
                try:
                    r = twin_title(stn or {}, url)
                except Exception as e:
                    print("twin stream:", e)
                    r = ""
            if _ice["key"] == k:
                _ice["raw"] = r
            _ice["busy"] = False
        threading.Thread(target=job, daemon=True).start()
    return _ice["raw"]


def now_playing_api(stn):
    """Cached; refreshed in the background every 15 s while that station plays."""
    if not stn or not stn.get("np"):
        return None
    if _np["sid"] != stn.get("id"):
        _np.update(sid=stn.get("id"), t=0, data=None)
    if time.time() - _np["t"] > 15 and not _np["busy"]:
        _np.update(busy=True, t=time.time())

        def job(st=dict(stn)):
            d = _np_fetch(st)
            if _np["sid"] == st.get("id"):
                _np["data"] = d or _np["data"]
            _np["busy"] = False
        threading.Thread(target=job, daemon=True).start()
    return _np["data"]


def _mpd_view():
    try:
        with mpd() as m:
            st = m.dict("status")
            cur = m.dict("currentsong")
            libkey = m.dict("stats").get("db_update", "")
    except (OSError, MPDError):
        return None
    f = cur.get("file", "")
    stream = f.startswith(("http://", "https://"))
    v = {"state": st.get("state", "stop"), "volume": int(st.get("volume", -1)), "file": f,
         "elapsed": float(st.get("elapsed") or 0), "duration": float(st.get("duration") or cur.get("duration") or 0),
         "pos": int(st["song"]) if "song" in st else None, "length": int(st.get("playlistlength", 0)),
         "random": st.get("random") == "1", "repeat": st.get("repeat") == "1",
         "libkey": libkey + ("u" if "updating_db" in st else "")}
    if not f:
        v["state"] = "stop" if v["state"] != "stop" else "stop"
        return v
    if CDROM and "/api/cd/" in f:                           # a song of the CD in the drive
        v.update(source="cd", live=False, title=cur.get("Title") or "CD", artist=cur.get("Artist", ""), album=cur.get("Album", ""), year="",
                 fmt="CD · 16 bit · 44.1 kHz", q="disc", cover=None)
        v.update(CDROM.song(f))
        return v
    stn = station_for_url(f) if stream else None
    if stream and not stn and (cur.get("Artist") or cur.get("Album") or v["duration"] > 0):
        # a track sent by a UPnP app (mConnect, BubbleUPnP…) – Tidal / Qobuz
        fmt = st.get("audio") or ""
        low = f.lower()
        v.update(source="upnp", live=False, title=cur.get("Title") or "—", artist=cur.get("Artist", ""),
                 album=cur.get("Album", ""), year=(cur.get("Date") or "")[:4],
                 fmt=format_line(f, fmt, st.get("bitrate")), q=_stream_quality(fmt, st.get("bitrate")),
                 cover="api/upnpcover?" + urllib.parse.urlencode({"f": f, "a": cur.get("Artist", ""),
                                                                   "t": cur.get("Album") or cur.get("Title", "")}))
        v["from"] = "Tidal" if "tidal" in low else "Qobuz" if "qobuz" in low else ""
        for a in ADDONS:                       # a song that an add-on plays: its real length, format and cover
            try:
                v.update(a.info(f) or {})
                if v.get("off"):               # after a jump the entry starts later in the song
                    v["elapsed"] = v["elapsed"] + v.pop("off")
            except Exception:
                pass
        return v
    if stream:
        stn = stn or {}
        sname = stn.get("name") or cur.get("Name") or "Radio"
        raw = cur.get("Title") or ""
        if "?" in raw and not cur.get("Artist"):
            raw = icy_fixed(f, raw)     # accents lost by MPD: read the title ourselves
        if not cur.get("Artist") and not stn.get("np") and (not raw or " - " not in raw or _is_station_name(raw, sname)):
            raw = icecast_title(stn, f) or raw    # no song in the stream – try the server's status page
        if cur.get("Artist"):          # Ogg/FLAC streams carry separate tags
            artist, title = cur.get("Artist", ""), raw
        else:
            artist, title = split_stream_title(raw)
        artist, title = artist.strip(), title.strip()
        artist = re.sub(r"\s*[\\;]\s*", ", ", artist)
        album, cover = cur.get("Album", ""), None
        np = now_playing_api(stn)
        if np and np.get("title"):
            artist, title, album, cover = np.get("artist", ""), np["title"], np.get("album", ""), np.get("cover")
        elif np is not None and "info" in np:          # a programme / ads / news, or no fresh song info
            artist, title = "", np["info"]
        info = ""
        if artist and _is_station_name(artist, sname):
            # "FM95 Rádió 1 - Shawn Mendes - Treat You Better": drop the station, split the rest again;
            # "FM95 Rádió 1 - Csak igazi mai sláger megy" stays a slogan
            artist, title = split_stream_title(title)
            artist, title = artist.strip(), title.strip()
        if not artist and title:
            # station slogans, phone numbers, "Now on air…": show them small, keep the station as the title
            info, title = title, ""
        if RADIO_WANT.get("stalled") and RADIO_WANT.get("sid") == stn.get("id"):
            # the station sends no sound (MPD says "play" but nothing comes): say so instead of an old song
            artist, title, album, cover, info = "", "", "", None, "No sound from the station · trying again…"
        if not cover and artist and title:
            cover = f"api/songcover?{urllib.parse.urlencode({'a': artist, 't': title})}"
        v.update(source="radio", live=True, station=stn.get("id"), station_name=sname,
                 title=title or sname, artist=artist, album=album, info=info,
                 fmt=format_line(f, st.get("audio"), st.get("bitrate")), q=_stream_quality(st.get("audio"), st.get("bitrate")) or (stn.get("hires") if stn.get("hires") in ("hires", "cd") else ""),
                 cover=cover, logo=f"api/logo/{stn['id']}" if stn.get("id") and logo_path(stn["id"]) else None)
    else:
        fmt = st.get("audio") or cur.get("Format", "")
        v.update(source="music", live=False, title=cur.get("Title") or os.path.basename(f), artist=cur.get("Artist", ""),
                 album=cur.get("Album", ""), year=(cur.get("Date") or "")[:4], fmt=format_line(f, fmt, st.get("bitrate")),
                 # a scaled copy (1200 px, kept on disk) – a 2500×2500 cover took a 1 GB Pi 20 s to show
                 q=quality(f, fmt), cover="api/cover?file=" + urllib.parse.quote(f) + "&s=1200&r=2"
                 + (f"&v={cv}" if (cv := cover_version(cur.get("Album", ""), _album_key(dict(cur, file=f)))) else ""))
    return v


MPD_OFF = {"on": False}


def _alsa_outputs(m):
    """IDs of MPD's sound-card outputs (not the fifo the OLED / VU meters read)."""
    outs, cur = [], None
    for k, v in m.cmd("outputs"):
        if k == "outputid":
            cur = {"id": v}
            outs.append(cur)
        elif cur is not None:
            cur[k] = v
    return [o["id"] for o in outs if o.get("plugin", "alsa") == "alsa"] or ["0"]


def _stop_others(keep):
    RADIO_WANT["sid"] = None
    if keep != "mpd":
        try:
            with mpd() as m:
                st = m.dict("status").get("state")
                if st == "play":
                    m.cmd("pause", 1)
                if keep in ("bluetooth", "line") and st in ("play", "pause"):
                    # a paused MPD still holds the sound card, and Bluetooth plays straight to it:
                    # let go of the card now (switched back on as soon as Bluetooth stops)
                    for i in _alsa_outputs(m):
                        m.cmd("disableoutput", i)
                    MPD_OFF["on"] = True
                    if not S.DEMO and keep == "bluetooth":
                        S.run("systemctl", "restart", "bluealsa-aplay", timeout=10)
        except (OSError, MPDError):
            pass
    if keep != "line":
        LINE.paused = None
        if LINE.kind:
            LINE.stop()
    if keep != "airplay" and AIRPLAY.st["state"] == "play":
        AIRPLAY.stop()
    if keep != "bluetooth" and STATE.get("bt_state") == "play":
        BT.control("pause")


def build_state():
    mv = _mpd_view()
    ap = AIRPLAY.view()
    bt = BT.poll()
    lv = LINE.view()
    playing = {"mpd": (mv or {}).get("state") == "play",
               "airplay": ap["state"] == "play", "bluetooth": (bt or {}).get("state") == "play",
               "line": bool(lv) and lv.get("state") == "play"}
    # a source that just started playing takes over
    for src, p in playing.items():
        if p and not _prev_play.get(src):
            if ACTIVE["src"] != src:
                ACTIVE["src"] = src
                threading.Thread(target=_stop_others, args=(src,), daemon=True).start()
    _prev_play.update(playing)
    if MPD_OFF["on"] and not playing["bluetooth"] and not playing["line"]:
        try:
            with mpd() as m:
                for i in _alsa_outputs(m):
                    m.cmd("enableoutput", i)
            MPD_OFF["on"] = False
        except (OSError, MPDError):
            pass
    src = ACTIVE["src"]
    if src and not playing.get(src):
        # keep showing a paused source; fall back when it has fully stopped
        still = {"mpd": mv and mv.get("file"),
                 "airplay": ap["state"] != "stop", "bluetooth": bt and bt.get("state") != "stop", "line": bool(lv)}[src]
        if not still:
            src = ACTIVE["src"] = next((s for s, p in playing.items() if p), "mpd" if mv and mv.get("file") else None)
    if src is None and mv and mv.get("file"):
        src = "mpd"
    vol = (mv or {}).get("volume", -1)
    if src == "airplay":
        s = dict(ap, source="airplay", fmt="AirPlay 2" if S.ap2_active() or S.DEMO else "AirPlay", q="", live=False)
    elif src == "bluetooth" and bt:
        # the phone sends artist and title only – the cover is looked up like for a radio song
        a, t = (bt.get("artist") or "").strip(), (bt.get("title") or "").strip()
        s = dict(bt, source="bluetooth", fmt="Bluetooth", q="", live=False,
                 cover=f"api/songcover?{urllib.parse.urlencode({'a': a, 't': t})}" if a and t else None,
                 novis=_bt_novis(bt.get("state") == "play"))
    elif src == "line" and lv:
        kind = LINE.kind or LINE.paused or "aux"
        s = dict(lv, source=kind, fmt="Phono" if kind == "phono" else "AUX", q="", live=True)
        s.setdefault("cover", None)
    elif src == "mpd" and mv and mv.get("file"):
        s = dict(mv)
    else:
        s = {"source": None, "state": "stop"}
    if src == "airplay" and ap.get("vol") is not None:
        vol = ap["vol"]                                # show (and turn) the AirPlay volume itself
    elif src == "bluetooth" and not _hw_volume() and (bt or {}).get("vol") is not None:
        vol = bt["vol"]
    s["volume"] = vol
    s["bt_connected"] = (bt or {}).get("from") or ""
    s["bt_state"] = (bt or {}).get("state")
    s["mpd_ok"] = mv is not None
    s["linein"] = LINE.device() or ""
    s["vrec"] = VREC() if VREC else None                   # recording a record
    s["cd"] = CDROM.short() if CDROM else None             # a CD drive is there
    s["standby"] = STANDBY["on"]
    if STANDBY["on"] and any(playing.values()) and time.time() - STANDBY["t"] > 4:
        threading.Thread(target=standby, args=(False,), daemon=True).start()   # music from a phone wakes the player
    s["libkey"] = (mv or {}).get("libkey", "")
    # a 5-second listen from the radio search – not shown as playing anywhere
    if PREVIEW["until"] > time.time() and (mv or {}).get("file") == PREVIEW["url"]:
        s["preview"] = True
    s["nudge"] = dict(NUDGE)
    s["t"] = time.time()
    return s


_HWV = {"t": 0.0, "on": False}


def _hw_volume():
    """The sound card's own volume is used: it turns every source, Bluetooth too."""
    if S.DEMO or (S.CFG.get("audio") or {}).get("volume") != "hardware":
        return False
    if time.time() - _HWV["t"] > 30:
        _, idx = S.alsa_device()
        _HWV.update(t=time.time(), on=idx is not None and bool(S.mixer_control(idx)))
    return _HWV["on"]


_BTV = {"since": 0.0, "no": False}


def _bt_novis(playing):
    """True while Bluetooth plays but no copy of its sound arrives (see tools/src/bttap.c): the screen then
    offers no spectrum looks and does not start the VU meters."""
    now = time.time()
    if not playing:
        _BTV["since"] = 0.0
        return _BTV["no"]
    _BTV["since"] = _BTV["since"] or now
    try:
        import oled
        if oled.get_vis().bt_fresh(2.0):
            _BTV["no"] = False
        elif now - _BTV["since"] > 4:
            _BTV["no"] = True
    except Exception:
        _BTV["no"] = True
    return _BTV["no"]


def loop():
    global STATE
    last_sig = None
    while True:
        try:
            s = build_state()
            STATE = s
            sig = json.dumps({k: v for k, v in s.items() if k not in ("t", "elapsed")}, sort_keys=True, default=str)
            if sig != last_sig or int(time.time()) % 5 == 0:
                last_sig = sig
                _publish(s)
        except Exception as e:
            print("state loop:", e)
        time.sleep(1)


def start():
    threading.Thread(target=loop, daemon=True).start()
    threading.Thread(target=BT.watch, daemon=True, name="bt-volume").start()


# ======================================================================= controls
def control(action, value=None):
    src = STATE.get("source")
    if action == "volume":
        v = max(0, min(100, int(value)))
        if src == "airplay" and AIRPLAY.set_volume(v):
            return
        if src == "bluetooth" and not _hw_volume() and BT.set_volume(v):
            return
        try:
            with mpd() as m:
                m.cmd("setvol", v)
        except (OSError, MPDError):
            dev, idx = S.alsa_device()
            mx = S.mixer_control(idx) if idx is not None else None
            if mx:
                S.run("amixer", "-c", str(idx), "sset", mx, f"{v}%")
        return
    if src == "airplay":
        return AIRPLAY.control(action)
    if src == "bluetooth":
        return BT.control(action)
    if src in ("phono", "aux"):
        return LINE.control(action)
    if action in ("stop", "next", "previous") or (action == "toggle" and RADIO_WANT["sid"] and STATE.get("state") == "play"):
        RADIO_WANT["sid"] = None          # the listener stopped the radio: don't restart it
    with mpd() as m:
        if action == "toggle":
            st = m.dict("status").get("state")
            m.cmd("pause", 1) if st == "play" else m.cmd("play")
            if st != "play" and STATE.get("source") == "radio" and STATE.get("station"):
                RADIO_WANT.update(sid=STATE["station"], tries=0, next=time.time() + 8, ok=time.time(), url=None, since=time.time(), el=None, stalled=False)
        elif action == "next":
            m.cmd("next")
        elif action == "previous":
            m.cmd("previous")
        elif action == "stop":
            m.cmd("stop")
        elif action == "seek" and value is not None:
            f = m.dict("currentsong").get("file", "")
            if not any(a.seek(m, f, value) for a in ADDONS):   # an add-on may have to start its stream again from there
                m.cmd("seekcur", float(value))
        elif action == "random":
            m.cmd("random", 0 if m.dict("status").get("random") == "1" else 1)
        elif action == "repeat":
            m.cmd("repeat", 0 if m.dict("status").get("repeat") == "1" else 1)


def line_in(kind):
    """start ("phono" / "aux") or stop ("off") the USB input."""
    if kind not in ("phono", "aux"):
        LINE.stop()
        return {"ok": True}
    _stop_others("line")
    time.sleep(.3)                                         # let MPD let go of the card
    LINE.start(kind)
    ACTIVE["src"] = "line"
    return {"ok": True, "device": LINE.device()}


# standby – screen dark, music stopped, LEDs off; touch, the knob or music from a phone wakes it
STANDBY = {"on": False, "t": 0.0, "hook": None}


def standby(on):
    on = bool(on)
    if on == STANDBY["on"]:
        return {"ok": True, "standby": on}
    if on:
        try:
            src = ACTIVE.get("src") or "mpd"
            if LINE.kind:
                LINE.stop()
            control("stop") if src in ("mpd",) else control("pause")
        except Exception as e:
            print("standby stop:", e)
    STANDBY.update(on=on, t=time.time())
    if STANDBY["hook"]:
        try:
            STANDBY["hook"](on)
        except Exception as e:
            print("standby hook:", e)
    return {"ok": True, "standby": on}


RADIO_WANT = {"sid": None, "tries": 0, "next": 0.0, "ok": 0.0}


def play_station(sid):
    st = next((s for s in stations() if s.get("id") == sid), None)
    if not st:
        raise ValueError("unknown station")
    _stop_others("mpd")
    ACTIVE["src"] = "mpd"
    with mpd() as m:
        m.cmd("clearerror")
        m.cmd("clear")
        m.cmd("add", st["url"])
        m.cmd("play", 0)
    RADIO_WANT.update(sid=sid, tries=0, next=time.time() + 8, ok=time.time(), url=None, since=time.time(), el=None, stalled=False)


PREVIEW = {"until": 0, "url": None, "n": 0}


def _preview_end(n):
    """After 5 s the listen ends by itself – only if nothing else was started meanwhile."""
    if PREVIEW["n"] != n:
        return
    try:
        with mpd() as m:
            if m.dict("currentsong").get("file") == PREVIEW["url"]:
                m.cmd("stop")
                m.cmd("clear")
    except Exception:
        pass
    PREVIEW["until"] = 0


def preview_station(url, name=""):
    """listen to a station from the search before adding it (it isn't saved anywhere).
    only 5 seconds, at the volume already set, and the player screen doesn't come up for it."""
    url = str(url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        raise ValueError("not a stream address")
    _stop_others("mpd")
    ACTIVE["src"] = "mpd"
    with mpd() as m:
        m.cmd("clearerror")
        m.cmd("clear")
        nid = dict(m.cmd("addid", url)).get("Id")
        if name and nid:
            try:
                m.cmd("addtagid", nid, "Title", str(name)[:120])
            except Exception:
                pass
        m.cmd("play", 0)
    PREVIEW["n"] += 1
    PREVIEW.update(until=time.time() + 6, url=url)
    threading.Timer(5.0, _preview_end, args=(PREVIEW["n"],)).start()
    RADIO_WANT.update(sid=None, tries=0, next=time.time() + 8, ok=time.time(), url=None, since=time.time(), el=None, stalled=False)


# ---- the cover a UPnP app (mConnect / Tidal) sends along with the song, straight from the renderer
_UP = {"ctrl": None, "t": 0, "art": {}, "img": S.ImgCache(8)}


def _upnp_ctrl():
    """Find upmpdcli's AVTransport control address on this machine (SSDP, cached)."""
    if _UP["ctrl"] and time.time() - _UP["t"] < 600:
        return _UP["ctrl"]
    import socket
    locs = set()
    try:
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sk.settimeout(1.2)
        msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\n"
               "ST: urn:schemas-upnp-org:service:AVTransport:1\r\n\r\n").encode()
        sk.sendto(msg, ("239.255.255.250", 1900))
        t0 = time.time()
        while time.time() - t0 < 2:
            try:
                data, addr = sk.recvfrom(4096)
            except socket.timeout:
                break
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                locs.add((addr[0], m.group(1).decode()))
        sk.close()
    except OSError:
        return None
    _, own = run_quiet("hostname", "-I")
    mine = set((own or "").split()) | {"127.0.0.1"}
    for ip, loc in locs:
        if ip not in mine:
            continue
        try:
            xml = urllib.request.urlopen(loc, timeout=3).read().decode("utf-8", "replace")
        except Exception:
            continue
        for sv in re.findall(r"<service>(.*?)</service>", xml, re.S):
            if "AVTransport" in sv:
                cu = re.search(r"<controlURL>(.*?)</controlURL>", sv)
                if cu:
                    _UP.update(ctrl=urllib.parse.urljoin(loc, cu.group(1).strip()), t=time.time())
                    return _UP["ctrl"]
    return None


def run_quiet(*cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return r.returncode, r.stdout
    except Exception:
        return 1, ""


def _upnp_pos():
    """(TrackURI, albumArtURI) of what the UPnP renderer is playing right now."""
    ctrl = _upnp_ctrl()
    if not ctrl:
        return None, None
    body = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            '<u:GetPositionInfo xmlns:u="urn:schemas-upnp-org:service:AVTransport:1"><InstanceID>0</InstanceID>'
            '</u:GetPositionInfo></s:Body></s:Envelope>').encode()
    req = urllib.request.Request(ctrl, data=body, headers={
        "Content-Type": 'text/xml; charset="utf-8"',
        "SOAPACTION": '"urn:schemas-upnp-org:service:AVTransport:1#GetPositionInfo"'})
    try:
        x = urllib.request.urlopen(req, timeout=1.5).read().decode("utf-8", "replace")
    except Exception as e:
        _UP["err"] = f"{type(e).__name__}: {e}"[:200]
        _UP["ctrl"] = None
        return None, None
    _UP["last"] = x[:1500]
    uri = re.search(r"<TrackURI>(.*?)</TrackURI>", x, re.S)
    uri = html.unescape(uri.group(1)).strip() if uri else ""
    x = html.unescape(html.unescape(x))
    m = re.search(r"<upnp:albumArtURI[^>]*>\s*([^<\s]+)\s*</upnp:albumArtURI>", x)
    return uri, (m.group(1) if m else None)


def upnp_art_url(track):
    """albumArtURI of this song. the renderer's data can lag a moment behind a song change – ask again
    (up to ~5 s) until it is about THIS song, and only remember a sure answer (it used to keep a miss)."""
    if _UP["art"].get(track):
        return _UP["art"][track]
    t0 = time.time()
    for i in range(7):
        if time.time() - t0 > 6:
            break
        uri, art = _upnp_pos()
        if uri is None and art is None and not _UP["ctrl"]:
            return None
        if uri == track or (uri and track and uri.split("?")[0] == track.split("?")[0]):
            if art:
                if len(_UP["art"]) > 200:
                    _UP["art"].clear()
                _UP["art"][track] = art
            return art
        time.sleep(.8)
    return None


def upnp_cover(track, artist="", album=""):
    """The picture for a UPnP song: the app's own cover first (fast), else the online search."""
    if track in _UP["img"]:
        return _UP["img"][track]
    u = upnp_art_url(track)
    if u:
        # the phone app fetches the picture from Tidal only when asked – the first try can be slow or
        # fail, and its pictures can be small: wait longer, try again, accept any real picture (≥ 60 px)
        for tmo in (10, 15):
            try:
                data, ct = _get(u, tmo)
                from PIL import Image
                import io
                im = Image.open(io.BytesIO(data)); im.load()
                _UP["imginfo"] = f"{u} -> {len(data)} bytes, {ct}, {im.size}"
                if min(im.size) >= 16:                     # any real picture from the phone app
                    _UP["img"][track] = (data, ct or "image/jpeg")
                    return _UP["img"][track]
                break
            except Exception as e:
                _UP["err"] = f"art {type(e).__name__}: {e}"[:200]
                time.sleep(1)
    return song_cover_online(artist, album)


_RLOG = "/var/lib/uwaudio/radio-log.txt"


def rlog(msg):
    """what happened to the radio stream (drops, restarts), kept on the device for /api/diag."""
    print("radio:", msg)
    try:
        old = open(_RLOG).read().splitlines()[-200:] if os.path.exists(_RLOG) else []
        with open(_RLOG, "w") as fh:
            fh.write("\n".join(old + [time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg)]) + "\n")
    except OSError:
        pass


def radio_watchdog():
    """A radio stream that drops (server hiccup, Wi-Fi blip) is started again by itself,
    first after a few seconds, then less and less often. Pause/stop/anything else ends it."""
    while True:
        time.sleep(3)
        w = RADIO_WANT
        if not w["sid"] or ACTIVE.get("src") not in (None, "mpd"):
            continue
        try:
            with mpd() as m:
                st = m.dict("status")
                # someone else changed the queue (mConnect / Tidal, another app, an album): the radio is
                # no longer wanted – it used to come back and push the UPnP song away
                q = [x.get("file", "") for x in m.songs("playlistinfo")]
                stn0 = next((x for x in stations() if x.get("id") == w["sid"]), None)
                if len(q) == 1 and stn0 and w.get("url") and q[0] == w["url"]:
                    pass                                      # the stream address the station resolved to when it started
                elif len(q) != 1 or not stn0 or (q[0] != stn0.get("url") and (station_for_url(q[0]) or {}).get("id") != w["sid"]):
                    if len(q) == 1 and stn0 and not w.get("url") and time.time() - w.get("since", 0) < 20:
                        w["url"] = q[0]                       # a playlist link that MPD opened to another address – still this station
                    else:
                        rlog("queue changed (%d item(s), %s): radio no longer wanted" % (len(q), (q[0][:80] if q else "-")))
                        w["sid"] = None
                        continue
                if st.get("state") == "play" and "error" not in st:
                    # "playing" but the stream stalled (no new sound for 15 s): MPD keeps saying play while it is silent
                    el = float(st.get("elapsed") or 0) if "elapsed" in st else None
                    if el is None:
                        pass
                    elif el != w.get("el"):
                        if w.get("stalled") and el > (w.get("el") or 0):
                            rlog("sound again after %d restart(s)" % w["tries"])
                            w["stalled"] = False
                        w["el"], w["elt"] = el, time.time()
                    elif time.time() - w.get("elt", time.time()) > 15:
                        rlog("stream stalled at %.0f s (bitrate %s) – starting it again" % (el, st.get("bitrate")))
                        w["el"], w["next"], w["stalled"] = None, 0, True
                        m.cmd("stop")
                        st["state"] = "stop"
                    if st["state"] == "play":
                        if time.time() - w["ok"] > 60:
                            w["tries"] = 0
                        continue
                if st.get("state") == "pause" or time.time() < w["next"]:
                    continue
                stn = next((x for x in stations() if x.get("id") == w["sid"]), None)
                if not stn:
                    w["sid"] = None
                    continue
                rlog("stream stopped (%s), starting it again (try %d)" % (st.get("error", st.get("state")), w["tries"] + 1))
                m.cmd("clearerror")
                m.cmd("clear")
                m.cmd("add", stn["url"])
                m.cmd("play", 0)
                w["tries"] += 1
                w["next"] = time.time() + min(60, 4 * 2 ** min(w["tries"], 4))
                w["ok"] = time.time()
        except Exception:
            pass


def mpd_watchdog():
    """MPD itself can hang – a radio stream whose server stops answering in the middle can block it, and
    then every command times out ("timed out" on the screen) until a restart. If MPD does not answer for ~30 s
    while its service runs, it is restarted; the radio watchdog then starts the wanted station again."""
    fails, last = 0, 0.0
    while True:
        time.sleep(6)
        try:
            with MPD("127.0.0.1", MPD_PORT, timeout=8) as m:
                m.dict("status")
            fails = 0
            continue
        except Exception:                       # noqa: BLE001
            r = subprocess.run(["systemctl", "is-active", "--quiet", "mpd"], timeout=20)
            if r.returncode != 0:               # stopped on purpose (EQ switch, update…): not a hang
                fails = 0
                continue
            fails += 1
        if fails >= 4 and time.time() - last > 120:
            rlog("MPD did not answer for ~30 s – restarting it")
            S.run("systemctl", "restart", "mpd", timeout=60)
            last, fails = time.time(), 0
            w = RADIO_WANT
            if w.get("sid"):
                w["next"], w["tries"] = 0, 0       # the radio watchdog starts the station again at once


def play_album(album, artist, pos=0, dir=""):
    tr = album_tracks(album, artist, dir)
    if not tr:
        raise ValueError("empty album")
    _stop_others("mpd")
    ACTIVE["src"] = "mpd"
    with mpd() as m:
        m.cmd("clear")
        for t in tr:
            m.cmd("add", t["file"])
        m.cmd("play", max(0, min(len(tr) - 1, int(pos))))


# ======================================================================= own playlists (MPD stored playlists)
MUSIC_ROOT = os.environ.get("UW_MUSIC", "/var/lib/uwaudio/music")


def _here(f):
    """Is the song's drive plugged in right now?"""
    return DEMO_PL or os.path.exists(os.path.join(MUSIC_ROOT, f))


DEMO_PL = bool(os.environ.get("UW_DEMO"))


def _pl_name(name):
    name = re.sub(r"[\x00-\x1f/\\]", "", str(name or "")).strip()[:60]
    if not name:
        raise ValueError("Give the playlist a name.")
    return name


def playlists():
    """Only playlists that have songs on a drive that is plugged in. A list whose USB stick / SSD is
    removed disappears and comes back with the drive (it is not deleted)."""
    out = []
    with mpd() as m:
        names = [v for k, v in m.cmd("listplaylists") if k == "playlist"]
        for n in sorted(names, key=str.lower):
            files = [v for k, v in m.cmd("listplaylist", n) if k == "file"]
            here = [f for f in files if _here(f)]
            if here:
                out.append({"name": n, "count": len(here), "missing": len(files) - len(here), "cover": here[0]})
    return out


def playlist_tracks(name):
    with mpd() as m:
        songs = m.songs("listplaylistinfo", name)
    out = []
    for i, s in enumerate(songs):
        if not _here(s["file"]):
            continue
        out.append({"pos": i, "file": s["file"], "title": s.get("Title") or os.path.basename(s["file"]), "artist": s.get("Artist", ""),
                    "album": s.get("Album", ""), "time": float(s.get("duration") or s.get("Time") or 0), "q": quality(s["file"], s.get("Format", "")), "fmt": format_line(s["file"], s.get("Format", ""))})
    return out


def playlist_add(name, files):
    name = _pl_name(name)
    files = [f for f in (files or []) if isinstance(f, str) and f and not f.startswith(("http://", "https://"))]
    if not files:
        raise ValueError("Nothing to add.")
    with mpd() as m:
        have = {v for k, v in m.cmd("listplaylist", name) if k == "file"} if name in {v for k, v in m.cmd("listplaylists") if k == "playlist"} else set()
        added = 0
        for f in files:
            if f not in have:
                m.cmd("playlistadd", name, f)
                have.add(f); added += 1
    return {"ok": True, "name": name, "added": added}


def playlist_remove(name, pos):
    with mpd() as m:
        m.cmd("playlistdelete", name, int(pos))
    return {"ok": True}


def playlist_delete(name):
    with mpd() as m:
        m.cmd("rm", name)
    return {"ok": True}


def playlist_rename(name, new):
    with mpd() as m:
        m.cmd("rename", name, _pl_name(new))
    return {"ok": True}


def play_playlist(name, pos=0, shuffle=False):
    tr = playlist_tracks(name)
    if not tr:
        raise ValueError("The songs of this playlist are not plugged in.")
    _stop_others("mpd")
    ACTIVE["src"] = "mpd"
    with mpd() as m:
        m.cmd("clear")
        for t in tr:
            m.cmd("add", t["file"])
        m.cmd("random", 1 if shuffle else 0)
        if shuffle:
            m.cmd("play")
        else:
            start = next((i for i, t in enumerate(tr) if t["pos"] == int(pos)), 0)
            m.cmd("play", start)


def play_pos(pos):
    _stop_others("mpd")
    ACTIVE["src"] = "mpd"
    with mpd() as m:
        m.cmd("play", int(pos))


# ---------------------------------------------------------------- delete an album from a USB stick / the player's own folder
AUDIO_EXT = {".flac", ".mp3", ".m4a", ".aac", ".alac", ".wav", ".aif", ".aiff", ".ogg", ".opus", ".wv", ".ape", ".dsf", ".dff", ".wma"}
SIDE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".cue", ".log", ".txt", ".nfo", ".m3u", ".m3u8", ".pdf", ".md5", ".sfv", ".accurip", ".db", ".ini"}


def _mount_of(path):
    """(mount point, fstype, options) of the file system holding path."""
    best = ("/", "", "")
    try:
        for line in open("/proc/self/mounts"):
            dev, mp, fs, opts = line.split()[:4]
            mp = mp.replace("\\040", " ")
            if (path == mp or path.startswith(mp.rstrip("/") + "/")) and len(mp) >= len(best[0]):
                best = (mp, fs, opts)
    except OSError:
        pass
    return best


def delete_album(album, artist, dir=""):
    """Delete an album's songs from the disk (and its folder when nothing else is left in it).
    USB sticks are mounted read-only: switched to writable for the moment it takes, then back."""
    import shutil
    tracks = album_tracks(album, artist, dir)
    if not tracks:
        raise ValueError("Album not found")
    if tracks[0]["file"].startswith("nas-"):
        raise ValueError("Albums on a network folder can't be deleted from the player")
    root = os.path.realpath(MUSIC_ROOT)
    paths = []
    for t in tracks:
        p = os.path.realpath(os.path.join(MUSIC_ROOT, t["file"]))
        if not p.startswith(root + "/"):
            raise ValueError("Not in the music folder")
        paths.append(p)
    mp, fs, opts = _mount_of(paths[0])
    if fs in ("cifs", "smb3", "nfs", "nfs4"):
        raise ValueError("Albums on a network folder can't be deleted from the player")
    files = {t["file"] for t in tracks}
    # out of the queue first (stops it when one of its songs is playing)
    try:
        with mpd() as m:
            cur = m.dict("currentsong").get("file")
            if cur in files:
                m.cmd("stop")
            for s in sorted(m.songs("playlistinfo"), key=lambda s: -int(s.get("Pos", 0))):
                if s.get("file") in files:
                    m.cmd("delete", s["Pos"])
    except (OSError, MPDError):
        pass
    remount = "ro" in opts.split(",") and mp != "/"
    if remount and not S.DEMO:
        code, _ = S.run("mount", "-o", "remount,rw", mp)
        if code:
            raise ValueError("The USB stick can't be written to (is it locked?)")
    deleted = 0
    try:
        dirs = set()
        for p in paths:
            try:
                os.remove(p); deleted += 1
            except FileNotFoundError:
                pass
            dirs.add(os.path.dirname(p))
        for d in sorted(dirs, key=len, reverse=True):
            # the album folder goes too when only covers, cue sheets, logs… are left in it
            try:
                left = os.listdir(d)
            except OSError:
                continue
            if any(os.path.isdir(os.path.join(d, x)) or os.path.splitext(x)[1].lower() not in SIDE_EXT for x in left):
                continue
            if d in (mp, root) or not d.startswith(root + "/"):
                continue
            shutil.rmtree(d, ignore_errors=True)
            up = os.path.dirname(d)          # an artist folder that is now empty
            while up.startswith(root + "/") and up != mp and os.path.isdir(up) and not os.listdir(up):
                os.rmdir(up)
                up = os.path.dirname(up)
        os.sync()
    finally:
        if remount and not S.DEMO:
            S.run("mount", "-o", "remount,ro", mp)
    try:
        with mpd() as m:
            m.cmd("update", tracks[0]["file"].split("/")[0])
    except (OSError, MPDError):
        pass
    _alb.update(key=None, list=None)
    return {"ok": True, "deleted": deleted}
