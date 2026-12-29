"""Radio station list: seeding on first start, checking streams, finding logos, adding stations."""
import io, json, os, re, threading, time, unicodedata, urllib.parse, urllib.request
import sources as SRC

SEED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "stations-seed.json")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) OneAudioPlayer/1.0 (diyprojects3d@gmail.com)"}
# more mirrors (all.api picks a working one; de1 is being retired)
RB_HOSTS = ("all.api.radio-browser.info", "de2.api.radio-browser.info", "nl1.api.radio-browser.info",
            "at1.api.radio-browser.info", "fi1.api.radio-browser.info", "de1.api.radio-browser.info")
STATUS = {"running": False, "msg": ""}


def _get(url, timeout=10, maxbytes=None):
    r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)
    data = r.read(maxbytes) if maxbytes else r.read()
    return data, r


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s)).strip()


def slug(name):
    return norm(name).replace(" ", "-")[:40] or "station"


def stream_ok(url):
    try:
        data, r = _get(url, 10, 48000)
        ct = (r.headers.get("Content-Type") or "").lower()
        if len(data) < 30000:
            return False
        return any(k in ct for k in ("audio", "ogg", "mpeg", "aac")) or data[:3] == b"ID3" or data[:1] == b"\xff" or data[:4] == b"OggS"
    except Exception:
        return False


def rb_search(name, country=None, limit=15):
    q = {"name": name, "hidebroken": "true", "order": "clickcount", "reverse": "true", "limit": str(limit)}
    if country:
        q["countrycode"] = country
    for h in RB_HOSTS:
        try:
            return json.loads(_get(f"https://{h}/json/stations/search?" + urllib.parse.urlencode(q), 15)[0])
        except Exception:
            continue
    return []


def rb_top(country, limit=60):
    for h in RB_HOSTS:
        try:
            return json.loads(_get(f"https://{h}/json/stations/search?countrycode={country}&hidebroken=true&order=clickcount&reverse=true&limit={limit}", 15)[0])
        except Exception:
            continue
    return []


# ---------------------------------------------------------------- logos
def _square_img(im):
    """Logo -> 600x600 square: cut away a plain border, then centre it on its own edge colour."""
    from PIL import Image, ImageChops
    im = im.convert("RGBA")
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, mask=im.split()[3])
    im = bg
    trimmed = False
    for _ in range(2):  # twice: a grey band around a coloured band around the logo
        corner = im.getpixel((0, 0))
        diff = ImageChops.difference(im, Image.new("RGB", im.size, corner)).convert("L").point(lambda v: 255 if v > 28 else 0)
        box = diff.getbbox()
        if not box or (box[2] - box[0]) < im.size[0] * .3 or (box[3] - box[1]) < im.size[1] * .15:
            break
        if box == (0, 0) + im.size:
            break
        im = im.crop(box)
        trimmed = True
    w, h = im.size
    if not trimmed and abs(w - h) <= min(w, h) * .04:
        return im.resize((600, 600), Image.LANCZOS)   # already a full square picture
    # the colour the logo sits on: the most common colour along its edge
    edge = [im.getpixel((x, y)) for x in range(0, w, max(1, w // 40)) for y in (0, h - 1)] + \
           [im.getpixel((x, y)) for y in range(0, h, max(1, h // 40)) for x in (0, w - 1)]
    q = {}
    for c in edge:
        k = tuple(v // 16 for v in c)
        q.setdefault(k, []).append(c)
    top = max(q.values(), key=len)
    fill = tuple(sum(c[i] for c in top) // len(top) for i in range(3))
    wide = abs(w - h) > min(w, h) * .08
    # a logo cut out of its frame gets room around it; a coloured band (wide) can fill more
    s = int(max(w, h) / ((0.8 if wide else 0.62) if trimmed else (0.78 if wide else 0.84)))
    sq = Image.new("RGB", (s, s), fill)
    sq.paste(im, ((s - w) // 2, (s - h) // 2))
    return sq.resize((600, 600), Image.LANCZOS)


def _square_jpeg(data, out):
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    im.load()
    if min(im.size) < 96:
        raise ValueError("too small")
    _square_img(im).save(out, quality=90)


def resquare_logos():
    """One-off: older logos were padded with white bands – redo them on their own colour."""
    flag = os.path.join(SRC.DATA, "logos.v3")
    if os.path.exists(flag) or not os.path.isdir(SRC.LOGOS):
        return
    try:
        from PIL import Image
    except ImportError:
        return
    for f in os.listdir(SRC.LOGOS):
        if f.endswith(".jpg"):
            p = os.path.join(SRC.LOGOS, f)
            try:
                im = Image.open(p)
                im.load()
                _square_img(im).save(p, quality=90)
            except Exception as e:
                print("logo", f, e)
    open(flag, "w").close()


def icy_meta(url):
    """Does the stream send song titles (ICY metadata)?"""
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=dict(UA, **{"Icy-MetaData": "1"})), timeout=10)
        n = int(r.headers.get("icy-metaint") or 0)
        if not n:
            r.close()
            return False
        data = r.read(n + 1 + 255 * 16)
        r.close()
        ln = data[n] * 16 if len(data) > n else 0
        return b"StreamTitle='" in data[n + 1:n + 1 + ln] and b"StreamTitle='';" not in data[n + 1:n + 1 + ln]
    except Exception:
        return False


def _text_tile(name, out):
    from PIL import Image, ImageDraw, ImageFont
    sq = Image.new("RGB", (600, 600), (20, 20, 24))
    d = ImageDraw.Draw(sq)
    fp = next((f for f in ("/usr/share/fonts/opentype/inter/Inter-Medium.otf",
                           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf") if os.path.exists(f)), None)
    size, words = 96, name.split()
    while True:
        font = ImageFont.truetype(fp, size) if fp else ImageFont.load_default()
        lines, cur = [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if d.textlength(t, font=font) <= 500:
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) <= 3 or size < 50:
            break
        size -= 10
    y = 300 - len(lines) * size * 1.15 / 2
    for ln in lines:
        d.text((300, y), ln, font=font, fill=(240, 240, 240), anchor="ma")
        y += size * 1.15
    sq.save(out, quality=90)


def _logo_candidates(st):
    out = []
    if st.get("favicon"):
        out.append(st["favicon"])
    home = st.get("homepage") or ""
    if home:
        if not home.startswith("http"):
            home = "http://" + home
        try:
            html = _get(home, 12)[0].decode("utf-8", "ignore")
            for pat in (r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
                        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image',
                        r'<link[^>]+rel=["\']apple-touch-icon[^"\']*["\'][^>]+href=["\']([^"\']+)',
                        r'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\']apple-touch-icon'):
                out += [urllib.parse.urljoin(home, m) for m in re.findall(pat, html, re.I)]
        except Exception:
            pass
        out.append(urllib.parse.urljoin(home, "/favicon.ico"))          # the station's own icon
    return out


def _rb_favicons(st):
    """Favicons that radio-browser knows for stations of this name."""
    key = norm(st["name"])
    out = []
    try:
        for r in rb_search(st["name"], st.get("country") or None):
            if r.get("favicon") and key in norm(r.get("name")):
                out.append(r["favicon"])
    except Exception:
        pass
    return out


def make_logo(st, force=False):
    os.makedirs(SRC.LOGOS, exist_ok=True)
    out = os.path.join(SRC.LOGOS, st["id"] + ".jpg")
    mark = out + ".tile"
    if os.path.exists(out) and not force:
        return True
    try:
        from PIL import Image
        best, bsize = None, 0
        for u in _logo_candidates(st) + _rb_favicons(st):
            try:
                data = _get(u, 10)[0]
                if len(data) < 800 or u.split("?")[0].endswith(".svg"):
                    continue
                im = Image.open(io.BytesIO(data))
                im.load()
                m = min(im.size)
                if m < 96:
                    continue
                if m > bsize:
                    best, bsize = data, m       # keep the sharpest picture found
                if m >= 256:
                    break
            except Exception:
                continue
        if best:
            _square_jpeg(best, out)
            if os.path.exists(mark):
                os.remove(mark)
            return True
        if not os.path.exists(out) or os.path.exists(mark):
            _text_tile(st["name"], out)         # nothing found: name tile, we try again later
            open(mark, "w").close()
        return True
    except ImportError:
        return False


def upgrade_tiles(max_age=86400):
    """Stations that only have a name tile (or no picture at all): look for a real logo again."""
    for st in SRC.stations() or []:
        out = os.path.join(SRC.LOGOS, st["id"] + ".jpg")
        mark = out + ".tile"
        try:
            if os.path.exists(out) and not os.path.exists(mark):
                try:
                    from PIL import Image
                    im = Image.open(out).convert("RGB")
                    if all(abs(a - b) < 4 for a, b in zip(im.getpixel((3, 3)), (20, 20, 24))) and im.getpixel((596, 596)) == im.getpixel((3, 3)):
                        open(mark, "w").close()             # an old name tile
                        os.utime(mark, (0, 0))
                except Exception:
                    pass
            if not os.path.exists(out) or (os.path.exists(mark) and time.time() - os.path.getmtime(mark) > max_age):
                STATUS["msg"] = "Finding logo for " + st["name"]
                make_logo(st, force=True)
                if os.path.exists(mark):
                    os.utime(mark)
        except Exception as e:
            print("logo", st.get("name"), e)
    STATUS["msg"] = ""


def save_uploaded_logo(sid, data):
    os.makedirs(SRC.LOGOS, exist_ok=True)
    _square_jpeg(data, os.path.join(SRC.LOGOS, sid + ".jpg"))


# ---------------------------------------------------------------- list operations
def add_station(name, url, extra=None, check=True):
    lst = SRC.stations()
    if any(s.get("url") == url for s in lst):
        raise ValueError("This station is already in the list.")
    if check and not stream_ok(url):
        raise ValueError("No sound came from this address.")
    sid, base, n = slug(name), slug(name), 2
    while any(s["id"] == sid for s in lst):
        sid, n = f"{base}-{n}", n + 1
    st = {"id": sid, "name": name.strip()[:60], "url": url}
    st.update({k: v for k, v in (extra or {}).items() if k in ("genre", "country", "homepage", "favicon")})
    lst.append(st)
    SRC.save_stations(lst)
    threading.Thread(target=make_logo, args=(st,), daemon=True).start()
    return st


def remove_station(sid):
    SRC.save_stations([s for s in SRC.stations() if s.get("id") != sid])
    try:
        os.remove(os.path.join(SRC.LOGOS, sid + ".jpg"))
    except OSError:
        pass


def move_station(sid, delta):
    lst = SRC.stations()
    i = next((k for k, s in enumerate(lst) if s["id"] == sid), None)
    if i is None:
        return
    j = max(0, min(len(lst) - 1, i + int(delta)))
    lst.insert(j, lst.pop(i))
    SRC.save_stations(lst)


def search(q, country=None):
    """by name, by country, or both; a country alone gives its most listened stations."""
    q, country = (q or "").strip(), (country or "").strip().upper()[:2] or None
    if country and not (country.isascii() and country.isalpha()):
        country = None
    if not q and not country:
        return []
    res = rb_top(country, 60) if not q else rb_search(q, country, 40 if country else 25)
    out, seen = [], set()
    for s in res:
        url = s.get("url_resolved") or s.get("url")
        if not url or url in seen:
            continue
        seen.add(url)
        out.append({"name": s.get("name", "").strip(), "url": url, "country": s.get("countrycode", ""),
                    "genre": (s.get("tags") or "")[:60], "bitrate": s.get("bitrate"), "codec": s.get("codec"),
                    "homepage": s.get("homepage"), "favicon": s.get("favicon")})
    return out[:50]


# ---------------------------------------------------------------- first start: seed list
SEED_VER = 8   # UK, US, German and international stations


def _from_seed(w):
    """Seed entry -> station dict with a working stream (or None)."""
    url = w.get("url")
    meta = {}
    if not url or not stream_ok(url):
        url = None
        keys = [norm(k) for k in w.get("match", [w["name"]])]
        cands = [s for s in rb_search(w.get("search", w["name"]), w.get("country"))
                 if any(k in norm(s.get("name")) for k in keys)]
        # prefer the copies of the station that send song titles, then the best bitrate
        cands.sort(key=lambda s: -(s.get("bitrate") or 0))
        good = []                                   # stop after 4 working copies (it tested all, ~2 min a station)
        for s in cands:
            u = s.get("url_resolved") or s.get("url")
            if u and stream_ok(u):
                good.append(s)
                if len(good) >= 4:
                    break
        good.sort(key=lambda s: not icy_meta(s.get("url_resolved") or s.get("url")))
        if good:
            s = good[0]
            url, meta = s.get("url_resolved") or s.get("url"), {"homepage": s.get("homepage"), "favicon": s.get("favicon"), "genre": (s.get("tags") or "")[:60]}
    if not url:
        print("station skipped:", w["name"])
        return None
    st = {"id": slug(w["name"]), "name": w["name"], "url": url, "country": w.get("country", ""),
          "genre": w.get("genre") or meta.get("genre", ""), "homepage": w.get("homepage") or meta.get("homepage") or "",
          "favicon": w.get("favicon") or meta.get("favicon") or ""}
    for k in ("np", "hires"):
        if w.get(k):
            st[k] = w[k]
    return st


def _better_stream(st):
    """A station without song titles: look for another copy of it on radio-browser that has them."""
    if st.get("np") or st.get("hires") or "talk" in (st.get("genre") or "").lower():
        return None
    key = norm(st["name"])
    for s in rb_search(st["name"], st.get("country") or None):
        u = s.get("url_resolved") or s.get("url")
        if u and u != st["url"] and norm(s.get("name")).startswith(key) and stream_ok(u) and icy_meta(u):
            return u
    return None


def seed():
    """Build the starting list from data/stations-seed.json: test every stream, look up missing
    or broken ones by name, then fetch logos. Runs once in the background; a newer seed list
    (SEED_VER) adds its new stations and updates the ones marked "update"."""
    if STATUS["running"]:
        return
    resquare_logos()
    done_flag = os.path.join(SRC.DATA, "stations.seeded")
    ver_file = os.path.join(SRC.DATA, "stations.seedver")
    try:
        ver = int(open(ver_file).read().strip() or 0)
    except (OSError, ValueError):
        ver = 1 if os.path.exists(done_flag) else 0
    lst = SRC.stations() or []
    first = not os.path.exists(done_flag) and not (lst and not os.path.exists(os.path.join(SRC.DATA, "stations.seeding")))
    if not first and ver >= SEED_VER:
        return
    open(os.path.join(SRC.DATA, "stations.seeding"), "w").close()
    STATUS.update(running=True, msg="Setting up radio stations…")
    try:
        try:
            with open(SEED, encoding="utf-8") as f:
                wanted = json.load(f)
        except (OSError, ValueError):
            wanted = []
        have = {x["id"]: x for x in lst}
        new_top = []
        # check the stations that need it six at a time (one by one took about an hour for 50)
        todo = []
        for w in wanted:
            sid = slug(w["name"]); old = have.get(sid)
            if old and not (w.get("update") and ver < SEED_VER and w.get("url") and old.get("url") != w["url"]):
                continue
            if not old and not first and (w.get("since") or 1) <= ver:
                continue
            todo.append(w)
        pre = {}
        if todo:
            import concurrent.futures as CF
            STATUS["msg"] = f"Checking {len(todo)} stations…"
            def job(w):
                st = _from_seed(w)
                if st and not have.get(st["id"]) and not st.get("np") and not st.get("hires") and not icy_meta(st["url"]):
                    u = _better_stream(st)
                    if u:
                        st["url"] = u
                return w["name"], st
            with CF.ThreadPoolExecutor(max_workers=6) as ex:
                for name, st in ex.map(job, todo):
                    pre[name] = st
        for w in wanted:
            sid = slug(w["name"])
            old = have.get(sid)
            if old and not (w.get("update") and ver < SEED_VER and w.get("url") and old.get("url") != w["url"]):
                for k in ("np", "hires"):
                    if w.get(k) and old.get(k) != w[k]:
                        old[k] = w[k]
                continue
            if not old and not first and (w.get("since") or 1) <= ver:
                continue  # the user removed it earlier – leave it out
            st = pre.get(w["name"]) if w["name"] in pre else _from_seed(w)
            if not st:
                continue
            if old:
                old.update({k: v for k, v in st.items() if k != "id"})
            elif not first and w.get("top"):
                new_top.append(st)
            else:
                lst.append(st)
            SRC.save_stations(new_top + lst)
        lst = new_top + lst
        # stations that never send song titles: try to find a copy that does
        if ver < 2:
            for st in lst:
                if not st.get("np") and not st.get("hires") and not icy_meta(st["url"]):
                    STATUS["msg"] = "Looking for song titles: " + st["name"]
                    u = _better_stream(st)
                    if u:
                        print("station", st["name"], "now", u)
                        st["url"] = u
        SRC.save_stations(lst)
        for st in lst:
            STATUS["msg"] = "Finding logo for " + st["name"]
            make_logo(st)
        open(done_flag, "w").close()
        open(ver_file, "w").write(str(SEED_VER))
    finally:
        STATUS.update(running=False, msg="")
        try:
            os.remove(os.path.join(SRC.DATA, "stations.seeding"))
        except OSError:
            pass


def start_seed():
    def run():
        seed()
        upgrade_tiles()
    threading.Thread(target=run, daemon=True).start()
