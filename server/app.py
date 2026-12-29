#!/usr/bin/env python3
"""UW audio player – web server and API (Python standard library only)."""
import json, math, os, re, shutil, socket, subprocess, sys, tarfile, threading, time, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import system as S
import sources as SRC
import vinyl as VIN
import cd as CD
import update as UPD
import stations as ST
import encoder as ENC
import ambilight as AMB
import oled as OLED
import eq as EQ
import addons as ADD

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(BASE, "web")
VERSION = open(os.path.join(BASE, "VERSION")).read().strip() if os.path.exists(os.path.join(BASE, "VERSION")) else "dev"
PORT = int(os.environ.get("UW_PORT", "80"))
UA = {"User-Agent": "OneAudioPlayer/1.0 (diyprojects3d@gmail.com)"}


# ======================================================================= weather (Open-Meteo, no key)
_weather = {"t": 0, "data": None}
_backup_lock = threading.Lock()
BACKUP_DIR = "/var/lib/uwaudio/backup"


def _maker():
    """a copy of the whole card (with the Wi-Fi password in it) is only given out on the maker's own players."""
    return S.DEMO or os.path.exists(os.path.join(S.ETC, "maker"))


def small_backup_status():
    try:
        with open(os.path.join(BACKUP_DIR, "status.json")) as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {"state": "none"}
    if st.get("state") == "running":
        r = subprocess.run(["systemctl", "is-active", "oneos-smallbackup"], capture_output=True, text=True).stdout.strip()
        if r not in ("active", "activating"):
            tail = subprocess.run(["journalctl", "-u", "oneos-smallbackup", "-n", "6", "--no-pager", "-o", "cat"],
                                  capture_output=True, text=True).stdout.strip().replace("\n", " | ")[-400:]
            st = {"state": "error", "msg": "the backup stopped unexpectedly" + (": " + tail if tail else "")}
    return st


def small_backup_start(nowifi=False, nolibrary=False, clean=False):
    if small_backup_status().get("state") == "running":
        return {"ok": True, "already": True}
    os.makedirs(BACKUP_DIR, exist_ok=True)
    with open(os.path.join(BACKUP_DIR, "status.json"), "w") as f:
        json.dump({"state": "running", "msg": "Starting"}, f)
    subprocess.run(["systemctl", "reset-failed", "oneos-smallbackup"], capture_output=True)
    S.run("systemd-run", "--unit=oneos-smallbackup", "--collect", "--property=Nice=10", "--property=IOSchedulingClass=idle",
          "/bin/bash", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "smallbackup.sh"),
          *(["clean"] if clean else []), *(["nowifi"] if nowifi else []), *(["nolibrary"] if nolibrary else []), timeout=15, check=True)
    return {"ok": True}


def small_backup_clear():
    for n in ("OneOS-small.img.gz", "OneOS-small.img", "status.json"):
        try:
            os.remove(os.path.join(BACKUP_DIR, n))
        except OSError:
            pass
    return {"ok": True}
LOC_FILE = os.path.join(SRC.DATA, "location.json")


def _http_json(url, timeout=8):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.load(r)


def resolve_location():
    w = S.CFG["weather"]
    if w.get("latitude") is not None and w.get("longitude") is not None:
        return {"lat": w["latitude"], "lon": w["longitude"], "city": w.get("city") or ""}
    city = (w.get("city") or "auto").strip()
    key = city.lower()
    try:
        with open(LOC_FILE) as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = None
    if cache and cache.get("key") == key and time.time() - cache.get("t", 0) < (86400 if key == "auto" else 30 * 86400):
        return cache
    try:
        if key == "auto":
            try:
                d = _http_json("https://ipapi.co/json/")
                loc = {"lat": d["latitude"], "lon": d["longitude"], "city": d.get("city", "")}
            except Exception:
                d = _http_json("http://ip-api.com/json/?fields=status,lat,lon,city")
                loc = {"lat": d["lat"], "lon": d["lon"], "city": d.get("city", "")}
        else:
            r = (geocode(city, "en") or [None])[0]          # names, postcodes ("10115") and "10115 Berlin" all work
            if not r:
                raise ValueError("unknown city")
            loc = {"lat": r["lat"], "lon": r["lon"], "city": r["name"] or city}
        loc.update(key=key, t=time.time())
        os.makedirs(SRC.DATA, exist_ok=True)
        with open(LOC_FILE, "w") as f:
            json.dump(loc, f)
        return loc
    except Exception as e:
        print("location:", e)
        return cache


def geocode(q, lang="en"):
    """Town suggestions for the weather location picker (Open-Meteo geocoding). Understands names, postcodes and "10115 Berlin"."""
    q = (q or "").strip()
    if len(q) < 2:
        return []
    lang = lang if lang in ("en", "hu", "de", "sr", "fr", "es", "it", "nl", "pt", "pl", "cs", "sk", "ro", "hr", "sv", "da", "fi", "tr", "ru", "uk", "zh", "ja") else "en"
    import re
    pc = re.findall(r"\b\d{3,6}\b", q)
    name = re.sub(r"\b\d{3,6}\b", " ", q).strip(" ,;")
    queries = []
    if not pc:
        queries.append(q)
    else:
        queries.append(pc[0])
        if name:
            queries.append(name)
    found, err, low = [], 0, name.lower()
    for qq in queries:
        try:
            d = _http_json("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
                {"name": qq, "count": 30 if name else 15, "language": lang, "format": "json"}))
            found += d.get("results") or []
        except Exception as e:
            err += 1
            print("geocode:", e)
    if err == len(queries):
        return None
    if not found and " " in name:                      # several words: the service matches the first word best
        try:
            found += _http_json("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
                {"name": name.split()[0], "count": 50, "language": lang, "format": "json"})).get("results") or []
        except Exception as e:
            print("geocode:", e)
        found = [r for r in found if (r.get("name") or "").lower().startswith(low)] or found
    seen, out = set(), []
    if not any(x.startswith(pc[0]) for r in found for x in [str(y) for y in (r.get("postcodes") or [])]) if pc else not found:
        try:                                            # OpenStreetMap knows postcodes and small villages
            for r in _http_json("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
                    {"q": q, "format": "jsonv2", "addressdetails": 1, "limit": 8, "accept-language": lang}), 10):
                a = r.get("address") or {}
                nm = next((a[k] for k in ("city", "town", "village", "municipality", "hamlet", "suburb", "county") if a.get(k)), "")
                if not nm:
                    nm = next((x.strip() for x in (r.get("display_name") or "").split(",") if x.strip() and not x.strip().isdigit()), "")
                if not nm:
                    continue
                found.append({"name": nm, "latitude": float(r["lat"]), "longitude": float(r["lon"]), "postcodes": [a["postcode"]] if a.get("postcode") else ([pc[0]] if pc else []),
                              "admin1": a.get("state"), "admin2": a.get("county") or a.get("state"), "country": a.get("country"), "population": 10 ** 6})
        except Exception as e:
            print("nominatim:", e)
    def rank(r):
        pcs = [str(x) for x in (r.get("postcodes") or [])]
        hit = bool(pc) and any(x.startswith(pc[0]) for x in pcs)
        nm = (r.get("name") or "").lower()
        return (0 if hit and low and nm.startswith(low) else 1 if hit else 2 if low and nm.startswith(low) else 3, -(r.get("population") or 0))
    for r in sorted(found, key=rank):
        key = (round(r.get("latitude", 0), 2), round(r.get("longitude", 0), 2), r.get("name"))
        if key in seen:
            continue
        seen.add(key)
        pcs = [str(x) for x in (r.get("postcodes") or [])]
        mine = next((x for x in pcs if pc and x.startswith(pc[0])), "")
        reg = ", ".join(x for x in (r.get("admin2") or r.get("admin1"), r.get("country")) if x)
        out.append({"name": r.get("name", ""), "region": (mine + " · " if mine else "") + reg, "lat": r.get("latitude"), "lon": r.get("longitude")})
        if len(out) >= 10:
            break
    return out


def get_weather():
    if not S.CFG["weather"].get("enabled", True):
        return None
    if time.time() - _weather["t"] < 900 and _weather["data"]:
        return _weather["data"]
    loc = resolve_location()
    if not loc:
        return _weather["data"]
    q = urllib.parse.urlencode({
        "latitude": loc["lat"], "longitude": loc["lon"],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
        "timezone": "auto", "forecast_days": 5})
    wf = os.path.join(SRC.DATA, "weather.json")
    try:
        data = _http_json("https://api.open-meteo.com/v1/forecast?" + q)
        data["city"] = loc.get("city", "")
        _weather.update(t=time.time(), data=data)
        try:
            with open(wf, "w") as f:
                json.dump({"saved": time.time(), "lat": loc["lat"], "lon": loc["lon"], "data": data}, f)
        except OSError:
            pass
    except Exception as e:
        print("weather:", e)
        _weather["t"] = time.time() - 840
        if not _weather["data"]:                      # no internet right now: show the last known weather (up to 12 h old)
            try:
                with open(wf) as f:
                    c = json.load(f)
                if time.time() - c.get("saved", 0) < 43200 and abs(c.get("lat", 0) - loc["lat"]) < .01 and abs(c.get("lon", 0) - loc["lon"]) < .01:
                    _weather["data"] = c["data"]
            except (OSError, ValueError, KeyError):
                pass
    return _weather["data"]


# ======================================================================= music folders (USB + network shares)
MUSIC_DIR = os.environ.get("UW_MUSIC", "/var/lib/uwaudio/music")


def folders():
    out = []
    if os.path.isdir(MUSIC_DIR):
        for n in sorted(os.listdir(MUSIC_DIR)):
            p = os.path.join(MUSIC_DIR, n)
            kind = "network" if n.startswith("nas-") else "usb" if n.startswith("usb-") else "local"
            out.append({"name": n, "kind": kind, "ok": os.path.isdir(p) and bool(os.listdir(p)) if os.path.isdir(p) else False})
    return out


def add_share(server, share, user="", password=""):
    if not re.match(r"^[A-Za-z0-9._-]+$", server or ""):
        raise ValueError("Check the server name or IP address.")
    if not share or not re.match(r"^[^\s\\]+(/[^\s\\]+)*$", share.strip("/")):
        raise ValueError("Check the share name.")
    name = "nas-" + re.sub(r"[^a-z0-9]+", "-", (server + "-" + share).lower()).strip("-")[:40]
    mnt = "/mnt/" + name
    cred = os.path.join(S.ETC, name + ".cred")
    if not S.DEMO:
        os.makedirs(mnt, exist_ok=True)
        if re.search(r"[\r\n]", f"{user}{password}"):
            raise ValueError("Check the user name and the password.")
        with os.fdopen(os.open(cred, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(f"username={user or 'guest'}\npassword={password}\n")
        line = (f"//{server}/{share.strip('/')} {mnt} cifs credentials={cred},ro,vers=3.0,iocharset=utf8,"
                f"nofail,_netdev,x-systemd.automount,x-systemd.mount-timeout=15 0 0\n")
        with open("/etc/fstab") as f:
            fstab = [l for l in f if f" {mnt} " not in l]
        S.write_safe("/etc/fstab", "".join(fstab + [line]))
        S.run("systemctl", "daemon-reload")
        code, out = S.run("mount", mnt, timeout=30)
        if code and not os.listdir(mnt):
            raise ValueError("Could not open the share. Check the address, user and password.")
        os.makedirs(MUSIC_DIR, exist_ok=True)
        link = os.path.join(MUSIC_DIR, name)
        if not os.path.islink(link):
            os.symlink(mnt, link)
    SRC.update_library()
    return {"name": name}


def remove_folder(name):
    if not re.match(r"^(nas|usb|local)-[a-z0-9-]+$", name):
        raise ValueError("bad name")
    if not S.DEMO and name.startswith("nas-"):
        mnt = "/mnt/" + name
        S.run("umount", "-l", mnt)
        with open("/etc/fstab") as f:
            fstab = [l for l in f if f" {mnt} " not in l]
        S.write_safe("/etc/fstab", "".join(fstab))
        for p in (os.path.join(MUSIC_DIR, name), os.path.join(S.ETC, name + ".cred")):
            try:
                os.remove(p)
            except OSError:
                pass
    SRC.update_library()


CLIENTLOG = {}


# Settings -> Help & support. The address problems go to, and the page where people can support the project ("" = not shown).
HELP_MAIL = "diyprojects3d@gmail.com"
SUPPORT_URL = "https://ko-fi.com/diyprojects3d"


def help_info(screen=""):
    """What the page needs: a ready email (only version and hardware in it, nothing personal), the support link and its QR code."""
    try:
        with open("/proc/device-tree/model") as f:
            model = f.read().strip("\x00\n ")
    except OSError:
        model = "Raspberry Pi"
    try:
        with open("/proc/meminfo") as f:
            gb = max(1, round(int(f.readline().split()[1]) / 1048576 + .3))
    except (OSError, ValueError, IndexError):
        gb = 0
    try:
        a = S.audio_status()
        dac = a.get("hat") or "-"
    except Exception:
        dac = "-"
    info = [f"One Audio Player {VERSION}", model + (f", {gb} GB" if gb else ""), "Sound: " + str(dac)[:60]]
    if re.fullmatch(r"\d{2,5}x\d{2,5}", screen or ""):
        info.append("Screen: " + screen)
    q = urllib.parse.quote
    mail = (f"mailto:{HELP_MAIL}?subject=" + q(f"One Audio Player {VERSION}")
            + "&body=" + q("My problem or idea:\r\n\r\n\r\n---\r\n" + "\r\n".join(info)))

    def qr(text):
        try:
            out = subprocess.run(["qrencode", "-t", "SVG", "-l", "L", "-m", "2", "-o", "-", text], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return ""
        i = out.find("<svg")
        return out[i:] if i >= 0 else ""
    return {"address": HELP_MAIL, "info": info, "mail": mail,
            "support": SUPPORT_URL, "support_qr": qr(SUPPORT_URL) if SUPPORT_URL else ""}


# ======================================================================= HTTP
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp",
        ".woff": "font/woff", ".woff2": "font/woff2", ".otf": "font/otf", ".ttf": "font/ttf", ".webmanifest": "application/manifest+json",
        ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    server_version = "uwaudio"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # a phone that goes to sleep leaves its connection open for ever – every one kept a thread and its memory. Between
    # two requests a connection may be silent for 90 s; answers have no limit (a paused CD keeps its line open for long)
    def handle_one_request(self):
        self.connection.settimeout(90)
        super().handle_one_request()

    def parse_request(self):
        ok = super().parse_request()
        self.connection.settimeout(None)
        return ok

    def _own_page(self):
        """orders come from the player's own pages (or a program like curl), not from any website open on a phone or
        computer at home: a browser always says which site is asking."""
        o = self.headers.get("Origin")
        if not o:
            return True
        host = lambda x: re.sub(r":80$", "", x.lower())
        return host(urllib.parse.urlparse(o).netloc) == host(self.headers.get("Host") or "")

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if ctype.startswith("application/json") else "max-age=300")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _small_file(self):
        f = os.path.join(BACKUP_DIR, "OneOS-small.img.gz")
        if not os.path.exists(f) or small_backup_status().get("state") != "done":
            return self._json({"error": "No backup ready."}, 404)
        n = os.path.getsize(f)
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header("Content-Length", str(n))
        self.send_header("Content-Disposition", 'attachment; filename="OneAudioPlayer-small.img.gz"')
        self.end_headers()
        try:
            with open(f, "rb") as fh:
                shutil.copyfileobj(fh, self.wfile, 1 << 20)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _backup(self):
        """Stream a gzip'd image of the whole system card (up to the end of its last partition)."""
        if not _backup_lock.acquire(blocking=False):
            return self._json({"error": "A backup is already running."}, 409)
        proc = None
        try:
            src = subprocess.run(["findmnt", "-no", "SOURCE", "/"], capture_output=True, text=True).stdout.strip()
            disk = subprocess.run(["lsblk", "-no", "PKNAME", src], capture_output=True, text=True).stdout.strip().splitlines()[0]
            end = 0
            base = f"/sys/class/block/{disk}"
            for part in os.listdir(base):
                if part.startswith(disk) and os.path.exists(f"{base}/{part}/start"):
                    st = int(open(f"{base}/{part}/start").read()); sz = int(open(f"{base}/{part}/size").read())
                    end = max(end, (st + sz) * 512)
            if not end:
                raise RuntimeError("could not size the card")
            subprocess.run(["sync"])
            name = time.strftime("OneAudioPlayer-backup-%Y-%m-%d.img.gz")
            self.send_response(200)
            self.send_header("Content-Type", "application/gzip")
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("X-Image-Bytes", str(end))
            self.send_header("Connection", "close")
            self.end_headers()
            proc = subprocess.Popen(["sh", "-c", f"dd if=/dev/{disk} bs=4M count={end} iflag=count_bytes status=none | gzip -1"],
                                    stdout=subprocess.PIPE)
            while True:
                chunk = proc.stdout.read(1 << 20)
                if not chunk:
                    break
                self.wfile.write(chunk)
            proc.wait()
            self.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._json({"error": str(e)}, 500)
            except Exception:
                pass
        finally:
            if proc and proc.poll() is None:
                proc.kill()
            _backup_lock.release()

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str))

    def _img(self, res, cache="max-age=86400"):
        if not res:
            return self._send(404, b"", "text/plain")
        self._send(200, res[0], res[1] or "image/jpeg", {"Cache-Control": cache})

    def _body(self, raw=False, limit=64 * 1024 * 1024):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("too large")
        data = self.rfile.read(n) if n else b""
        if raw:
            return data
        return json.loads(data or b"{}")

    # ----------------------------------------------------------------- GET
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        p = u.path
        try:
            if ADD.get(self, p, q):                         # pages of an add-on
                return
            if p.startswith(("/api/backup", "/api/smallbackup")) and not _maker():
                return self._json({"error": "unknown"}, 404)
            if p == "/api/backup":
                return self._backup()
            if p == "/api/smallbackup/status":
                return self._json(small_backup_status())
            if p == "/api/smallbackup/file":
                return self._small_file()
            if p == "/api/backup/info":
                return self._json({"backup": True, "running": _backup_lock.locked()})
            if p == "/api/splash/status":
                try:
                    with open("/var/lib/uwaudio/splash-status.json") as f:
                        return self._json(json.load(f))
                except (OSError, ValueError):
                    return self._json({"state": "unknown"})
            if p == "/api/events":
                return self._events()
            if p == "/api/vu":
                return self._vu()
            if p == "/api/state":
                return self._json(SRC.STATE)
            if p == "/api/fan":
                return self._json(S.fan_status())
            if p == "/api/touchcal":
                return self._json({"matrix": S.touch_matrix()})
            if p == "/api/airplay2":
                return self._json(S.ap2_status())
            if p == "/api/eq":
                return self._json(EQ.status())
            if p == "/api/power":
                if S.DEMO:
                    return self._json({"v": 5.08, "uv_now": False, "uv_seen": False})
                hn = subprocess.run(["vcgencmd", "pmic_read_adc", "EXT5V_V"], capture_output=True, text=True, timeout=5).stdout
                th = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=5).stdout
                try:
                    v = round(float(re.search(r"=([\d.]+)", hn).group(1)), 2)
                except Exception:
                    v = None
                try:
                    t = int(th.strip().split("=")[-1], 16)
                except Exception:
                    t = 0
                return self._json({"v": v, "uv_now": bool(t & 1), "uv_seen": bool(t & 0x10000)})
            if p == "/api/health":
                return self._json(health_report())
            if p == "/api/info":
                return self._json({"version": VERSION, "update": UPD.status()["new"], "name": S.CFG["device_name"], "wifi": S.wifi_status(),
                                   "setup_done": S.CFG.get("setup_done"), "stations_status": ST.STATUS})
            if p == "/api/config":
                c = S.CFG
                out = {k: c[k] for k in ("device_name", "language", "display", "clock", "weather", "services", "setup_done", "wizard_done", "encoder", "light", "oled") if k in c}
                out["linein"] = c.get("linein") or {}
                out["airplay2"] = S.ap2_active()
                return self._json(out)
            if p == "/api/weather":
                return self._json(get_weather())
            if p == "/api/geocode":
                r = geocode(q.get("q", ""), q.get("lang", "en"))
                return self._json({"results": r or [], "error": r is None})
            if p == "/api/stations":
                return self._json([dict(s, logo=f"api/logo/{s['id']}" if SRC.logo_path(s["id"]) else None) for s in SRC.stations()])
            if p == "/api/stations/search":
                return self._json(ST.search(q.get("q", ""), q.get("country") or None))
            if p.startswith("/api/logo/"):
                lp = SRC.logo_path(os.path.basename(p))
                return self._img((open(lp, "rb").read(), "image/jpeg") if lp else None, "max-age=3600")
            if p == "/api/cover":
                if q.get("s"):          # small copy for the album grid: much lighter to scroll on the Pi
                    return self._img(SRC.cover_thumb(q.get("file", ""), q.get("s"), q.get("v", "")))
                return self._img(SRC.mpd_cover(q.get("file", "")))
            if p == "/api/cover/airplay":
                return self._img(SRC.AIRPLAY.cover, "no-store")
            if p == "/api/cover/line":
                return self._img(SRC.LINE.cover, "no-store")
            if p == "/api/upnpcover":
                return self._img(SRC.upnp_cover(q.get("f", ""), q.get("a", ""), q.get("t", "")))
            if p == "/api/songcover":
                return self._img(SRC.song_cover_online(q.get("a", ""), q.get("t", "")))
            if p == "/api/cover/search":
                return self._json(SRC.cover_candidates(q.get("album", ""), q.get("artist", ""), q.get("q", "")))
            if p == "/api/albums":
                return self._json(SRC.albums())
            if p == "/api/playlists":
                return self._json(SRC.playlists())
            if p == "/api/playlist":
                return self._json(SRC.playlist_tracks(q.get("name", "")))
            if p == "/api/album":
                return self._json(SRC.album_tracks(q.get("album", ""), q.get("artist", ""), q.get("dir", "")))
            if p == "/api/queue":
                return self._json(SRC.queue())
            if p == "/api/folders":
                return self._json(folders())
            if p == "/api/update/usb":
                return self._json({"files": UPD.usb_updates()})
            if p == "/api/share":
                return self._json(share_status())
            if p == "/api/fm/list":
                try:
                    return self._json(fm_list(q.get("path", "")))
                except (ValueError, OSError) as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/cd":                               # CD drive
                return self._json(CD.view())
            if p == "/api/cd/speedtest":
                return self._json(CD.speedtest(int(q.get("x", 0)), int(q.get("s", 20))))
            if p == "/api/cd/debug":
                return self._json(CD.debug())
            if p == "/api/cd/cover":
                return self._img(CD.cover(q.get("id")))
            if p.startswith("/api/cd/"):
                a = p.split("/")
                return CD.stream(self, urllib.parse.unquote(a[3]), int(a[4])) if len(a) == 5 and a[4].isdigit() else self._send(404, b"", "text/plain")
            if p == "/api/vinyl/env":
                return self._json(VIN.envelope())
            if p == "/api/vinyl":
                return self._json(VIN.view())
            if p == "/api/fm/job":
                return self._json(dict(_fm_job))
            if p == "/api/share/diag":
                return self._json(share_diag())
            if p == "/api/wifi/status":
                return self._json(S.wifi_status())
            if p == "/api/bt/devices":
                return self._json(S.bt_devices())
            if p == "/api/wifi/scan":
                return self._json(S.wifi_scan(q.get("rescan", "1") == "1"))
            if p == "/api/wifi/qr":
                svg = S.wifi_qr_svg()
                return self._send(200, svg, "image/svg+xml") if svg else self._send(404, b"", "text/plain")
            if p == "/api/update":
                return self._json(UPD.check() if q.get("check") else UPD.status())
            if p == "/api/help":
                return self._json(help_info(q.get("screen", "")))
            if p == "/api/diag":
                extra = ["== screen (cover)\n" + json.dumps({k: v for k, v in CLIENTLOG.items() if k != "art"}, default=str)
                         + "\n" + "\n".join(CLIENTLOG.get("art", []))]
                try:
                    with SRC.mpd() as m:
                        extra.append("== mpd status\n" + json.dumps(m.dict("status")))
                        extra.append("== mpd queue\n" + "\n".join(x.get("file", "")[:140] for x in m.songs("playlistinfo")[:10]))
                    extra.append("== player\n" + json.dumps({"active": SRC.ACTIVE, "radio_want": SRC.RADIO_WANT}, default=str))
                    extra.append("== vinyl id\n" + json.dumps(SRC.LINE.rec_status(), default=str))
                    try:
                        ctl = SRC._upnp_ctrl()
                        pos = SRC._upnp_pos() if ctl else None
                        test = ""
                        if pos and pos[1]:
                            try:
                                d, ct = SRC._get(pos[1], 12)
                                try:
                                    from PIL import Image
                                    import io
                                    im = Image.open(io.BytesIO(d)); im.load(); sz = im.size
                                except Exception as e:
                                    sz = f"not a picture: {e}; starts {d[:60]!r}"
                                test = f"art test: {len(d)} bytes, {ct}, {sz}"
                            except Exception as e:
                                test = f"art test FAILED: {type(e).__name__}: {e}"
                        extra.append("== upnp art\n" + test + "\nlast: " + str(SRC._UP.get("imginfo")) + "\nimg cache: " + str(list(SRC._UP["img"].d)[-3:]))
                        extra.append("== upnp cover\n" + json.dumps({"ctrl": ctl, "pos": pos, "err": SRC._UP.get("err"),
                                                                     "cached": list(SRC._UP["art"].items())[-3:]}, default=str)
                                     + "\n" + (SRC._UP.get("last") or "")[:1200])
                    except Exception as e:
                        extra.append(f"== upnp cover\n{e}")
                    _, lg = S.run("journalctl", "-u", "uwaudio", "-n", "40", "--no-pager", "-o", "cat", timeout=10)
                    extra.append("== app log\n" + "\n".join(l for l in (lg or "").splitlines() if "station skipped" not in l)[-3000:])
                except Exception as e:
                    extra.append(f"== player\n{e}")
                return self._send(200, S.diag_text() + "\n".join(extra) + "\n== wifi log\n" + (S.wifi_log() or "")[-1500:],
                                  "text/plain; charset=utf-8")
            if p == "/api/wifi/log":
                return self._send(200, S.wifi_log() or "(empty)", "text/plain; charset=utf-8")
            if p == "/api/wifi/hotspot":
                return self._json({"ssid": S.hotspot_ssid(), "password": S.HOTSPOT_PASS, "url": "http://10.42.0.1"})
            if p == "/api/audio":
                return self._json(S.audio_status())
            if p == "/api/display":
                return self._json(S.display_info())
            if p == "/api/display/ddc":
                return self._json(S.ddc_values(q.get("refresh") == "1"))
            if p == "/api/encoder":
                return self._json(ENC.status())
            if p == "/api/light":
                return self._json(AMB.status())
            if p == "/api/oled":
                return self._json(OLED.status())
            if p == "/api/oled/preview.png":
                return self._send(200, OLED.preview_png(), "image/png", {"Cache-Control": "no-store"})
            if p == "/api/addons":
                return self._json(ADD.info())
            return self._static(p)
        except ConnectionError:                             # the phone or screen went away in the middle
            self.close_connection = True
        except Exception as e:
            print("GET", p, e)
            return self._json({"error": str(e)}, 500)

    do_HEAD = do_GET

    def _static(self, p):
        if p in ("/", "") or not os.path.splitext(p)[1]:
            p = "/index.html"
        path = ADD.web_file(p) if p.startswith("/addons/") else os.path.normpath(os.path.join(WEB, p.lstrip("/")))
        if not path or not (p.startswith("/addons/") or path.startswith(WEB + os.sep)) or not os.path.isfile(path):
            return self._send(404, b"not found", "text/plain")
        with open(path, "rb") as f:
            data = f.read()
        if p == "/index.html":
            data = data.replace(b"<!--addons-->", ADD.tags())
        ext = os.path.splitext(path)[1]
        self._send(200, data, MIME.get(ext, "application/octet-stream"),
                   {"Cache-Control": "no-cache" if ext in (".html", ".js", ".css") else "max-age=86400"})

    def _vu(self):
        """Server-sent events, ~30 a second: loudness of the left and right channel for the VU meters.
        l/r are null when the sound can't be measured (AirPlay, Bluetooth, nothing playing)."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        vis = OLED.get_vis()
        mode = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("m") or ["vu"])[0]
        top, low = [-200.0], [0.0]                 # loudest / quietest level of the last seconds (auto-lift)
        try:
            while True:
                st = SRC.STATE or {}
                if vis.fresh() and st.get("state") == "play" and (st.get("source") in ("music", "radio", "upnp", "cd") or S.vis_tap_on()
                                                                         or (st.get("source") == "bluetooth" and vis.bt_fresh())):
                    vis.pick(float((S.CFG.get("clock") or {}).get("vu_delay", .3)))
                    bt = st.get("source") == "bluetooth" and vis.bt_fresh()        # Bluetooth's own copy
                    l, r = (vis.levels_bt(float((S.CFG.get("clock") or {}).get("vu_delay", .3))) if bt
                            else vis.levels() if st.get("source") in ("music", "radio", "upnp", "cd")
                            else tuple(SRC.LINE.level_db) if st.get("source") in ("phono", "aux") else vis.levels_tap())
                    if st.get("source") in ("music", "radio", "upnp", "cd") and S.vis_tap_on():
                        # the tap hears the music after MPD's software volume; the needles expect it before
                        # the volume (the screen allows for the volume itself) – add the volume back, or at a low
                        # volume (now that the AMP Pro plays at full strength) the needles hardly moved
                        g = SRC.LINE._soft_volume()
                        if 0 < g < 1:
                            back = min(60.0, -20 * math.log10(g))
                            l, r = round(l + back, 1), round(r + back, 1)
                    # AirPlay, Bluetooth, Spotify… reach the tap after their own volume (their own curves):
                    # at a low volume the needles and bars stood still. Quiet music is lifted until its loudest
                    # moments of the last seconds reach about -14 dB (never turned down; the turntable has its own)
                    lift = 0.0
                    if st.get("source") not in ("phono", "aux"):
                        pk = max(l, r)
                        top[0] = pk if pk > top[0] else max(pk, top[0] - .05)
                        low[0] = pk if pk < low[0] else min(pk, low[0] + .05)
                        # music moves; the steady hiss of a paused stream (dither) does not – that is never lifted
                        # very quiet is no music (noise after a stop) – lifting it made the needles jump
                        if top[0] > -72 and top[0] - low[0] > 5:
                            lift = max(0.0, min(70.0, -14.0 - top[0]))
                            l, r = round(l + lift, 1), round(r + lift, 1)
                    extra = ""
                    if mode == "scope":
                        wl, wr = vis.wave()
                        extra = f',"wl":{json.dumps(wl, separators=(",", ":"))},"wr":{json.dumps(wr, separators=(",", ":"))}'
                    elif mode == "spectrum":
                        sd = vis.spectrum_db()
                        if lift and st.get("source") not in ("music", "radio", "upnp", "cd"):
                            sd = [x + lift for x in sd]           # same lift as the needles
                        elif S.vis_tap_on() and not bt:
                            # the tap hears the sound after the volume. Low volumes are lifted so the bars
                            # already move at volume 1 about like they did at 20, then grow gradually up to 100
                            g = SRC.LINE._soft_volume()
                            if 0 < g < 1:
                                v = max(1, min(100, int(st.get("volume") or 0)))
                                lift = max(0.0, -32.8 * (1 - v / 100) - 20 * math.log10(g))
                                sd = [x + lift for x in sd]
                        extra = (',"sp":' + json.dumps([round(max(0.0, min(1.0, (x + 20) / 52)), 3) for x in sd], separators=(",", ":"))
                                 + ',"sd":' + json.dumps([round(x, 1) for x in sd], separators=(",", ":")))
                    msg = f'data: {{"l":{l},"r":{r}{extra}}}\n\n'
                else:
                    msg = 'data: {"l":null,"r":null}\n\n'
                self.wfile.write(msg.encode())
                self.wfile.flush()
                time.sleep(1 / 30)
        except (OSError, ValueError):
            pass
        finally:
            self.close_connection = True

    def _events(self):
        """Server-sent events: the now-playing state, pushed whenever it changes."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        sub = SRC.subscribe()
        q, ev = sub
        try:
            self.wfile.write(f"data: {json.dumps(SRC.STATE, default=str)}\n\n".encode())
            self.wfile.flush()
            while True:
                ev.wait(15)
                ev.clear()
                items = q[:]
                del q[:]
                msg = "".join(f"data: {json.dumps(s, default=str)}\n\n" for s in items[-1:]) or ": ping\n\n"
                self.wfile.write(msg.encode())
                self.wfile.flush()
        except (OSError, ValueError):
            pass
        finally:
            SRC.unsubscribe(sub)
            self.close_connection = True

    # ----------------------------------------------------------------- POST
    def do_POST(self):
        p = urllib.parse.urlparse(self.path).path
        if not self._own_page():
            self.close_connection = True
            return self._json({"error": "Not allowed from another website."}, 403)
        try:
            if p == "/api/update":
                if not S.CFG.get("updates_enabled", True):
                    return self._json({"error": "Updates are switched off."}, 403)
                os.makedirs(UPD.DIR, exist_ok=True)
                tmp = os.path.join(UPD.DIR, "upload.tar")
                with open(tmp, "wb") as f:
                    f.write(self._body(raw=True, limit=UPD.MAX))
                try:
                    return self._json(UPD.install(tmp))
                except (ValueError, OSError, tarfile.TarError, subprocess.SubprocessError) as e:
                    return self._json({"error": str(e)}, 400)
            if p == "/api/update/auto":                    # updates by itself, at night
                return self._json(UPD.set_auto(self._body().get("on")))
            if p == "/api/update/online":
                if not S.CFG.get("updates_enabled", True):
                    return self._json({"error": "Updates are switched off."}, 403)
                return self._json(UPD.install_online())
            if p == "/api/update/usb":
                if not S.CFG.get("updates_enabled", True):
                    return self._json({"error": "Updates are switched off."}, 403)
                b = self._body()
                try:
                    return self._json(UPD.install_from_usb(b.get("path", "")))
                except (ValueError, OSError, tarfile.TarError, subprocess.SubprocessError) as e:
                    return self._json({"error": str(e)}, 400)
            if p.startswith("/api/smallbackup") and not _maker():
                return self._json({"error": "unknown"}, 404)
            if p == "/api/smallbackup/start":
                qs = urllib.parse.urlparse(self.path).query or ""
                return self._json(small_backup_start("nowifi=1" in qs, "nolibrary=1" in qs, "clean=1" in qs))
            if p == "/api/smallbackup/clear":
                return self._json(small_backup_clear())
            if p == "/api/stations/logo":
                sid = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id", [""])[0]
                ST.save_uploaded_logo(sid, self._body(raw=True, limit=10 * 1024 * 1024))
                return self._json({"ok": True})
            b = self._body()
            if p == "/api/cmd":
                SRC.control(b.get("cmd"), b.get("value"))
                time.sleep(0.15)
                return self._json(SRC.build_state())
            if p == "/api/stations/play":
                SRC.play_station(b["id"])
                return self._json({"ok": True})
            if p == "/api/stations/preview":
                SRC.preview_station(b.get("url"), b.get("name", ""))
                return self._json({"ok": True})
            if p == "/api/stations/add":
                return self._json(ST.add_station(b["name"], b["url"], b, check=b.get("check", True)))
            if p == "/api/stations/remove":
                ST.remove_station(b["id"])
                return self._json({"ok": True})
            if p == "/api/stations/move":
                ST.move_station(b["id"], b.get("delta", 0))
                return self._json({"ok": True})
            if p == "/api/playlist/add":
                return self._json(SRC.playlist_add(b.get("name"), b.get("files")))
            if p == "/api/playlist/remove":
                return self._json(SRC.playlist_remove(b["name"], b.get("pos", 0)))
            if p == "/api/playlist/delete":
                return self._json(SRC.playlist_delete(b["name"]))
            if p == "/api/playlist/rename":
                return self._json(SRC.playlist_rename(b["name"], b.get("new")))
            if p == "/api/playlist/play":
                SRC.play_playlist(b["name"], b.get("pos", 0), bool(b.get("shuffle")))
                return self._json({"ok": True})
            if p == "/api/playalbum":
                SRC.play_album(b.get("album", ""), b.get("artist", ""), b.get("pos", 0), b.get("dir", ""))
                return self._json({"ok": True})
            if p == "/api/playpos":
                SRC.play_pos(b.get("pos", 0))
                return self._json({"ok": True})
            if p == "/api/library/update":
                SRC.update_library()
                return self._json({"ok": True})
            if p == "/api/folders/add":
                return self._json(add_share(b.get("server", "").strip(), b.get("share", "").strip(), b.get("user", ""), b.get("password", "")))
            if p == "/api/share":
                return self._json(share_set(b.get("on"), b.get("password")))
            if p == "/api/fm/copy":
                return self._json(fm_copy(b.get("items") or [], b.get("dest") or FM_HOME))
            if p == "/api/fm/delete":
                return self._json(fm_delete(b.get("items") or []))
            if p == "/api/fm/mkdir":
                return self._json(fm_mkdir(b.get("path", ""), b.get("name", "")))
            if p == "/api/folders/remove":
                remove_folder(b.get("name", ""))
                return self._json({"ok": True})
            if p == "/api/wifi/radio":
                return self._json(S.set_wifi(bool(b.get("on"))))
            if p == "/api/wifi/connect":
                r = S.wifi_connect(b.get("ssid", ""), b.get("password", ""))
                if r.get("ok"):
                    S.update_config({"setup_done": True})
                return self._json(r)
            if p == "/api/setup/done":
                S.update_config({"setup_done": True, "wizard_done": True})
                return self._json({"ok": True})
            if p == "/api/config":
                allowed = {k: b[k] for k in ("language", "display", "clock", "weather") if k in b}
                if "weather" in allowed:
                    try:
                        os.remove(LOC_FILE)
                    except OSError:
                        pass
                    _weather["t"] = 0
                tap_was = S.vis_tap_on()
                S.update_config(allowed)
                if allowed.get("language") in S.FONT_PKGS:     # Cyrillic / Chinese / Japanese need a system font
                    threading.Thread(target=S.ensure_fonts, args=(allowed["language"],), daemon=True).start()
                if S.vis_tap_on() != tap_was:
                    threading.Thread(target=S.write_player_configs, daemon=True).start()   # tap + the shorter AirPlay/BT buffer (players restart once)
                if "clock" in allowed or "display" in allowed:
                    threading.Thread(target=OLED.sync_vis, daemon=True).start()   # VU meters need MPD's sound
                return self._json({"ok": True})
            if p == "/api/audio":
                return self._json(S.apply_audio({**{k: b[k] for k in ("type", "dac", "volume", "rate") if k in b},
                                                  **({"steady": bool(b["steady"])} if "steady" in b else {})}))
            if p == "/api/linein":                       # {"kind": "phono" | "aux" | "off"}
                return self._json(SRC.line_in(b.get("kind", "off")))
            if p == "/api/linein/recognize":            # {"on": true/false} – song recognition for the turntable
                on = bool(b.get("on"))
                S.update_config({"linein": {"recognize": on}})
                if on:
                    threading.Thread(target=S.ensure_shazam, daemon=True).start()
                    if SRC.LINE.running() and not (SRC.LINE.rec_th and SRC.LINE.rec_th.is_alive()):
                        SRC.LINE.rec_th = threading.Thread(target=SRC.LINE._rec_loop, daemon=True, name="vinylid")
                        SRC.LINE.rec_th.start()
                else:
                    SRC.LINE.song = SRC.LINE.cover = None
                return self._json({"ok": True, "shazam": S.SHAZAM})
            if p == "/api/linein/recognize/status":
                return self._json({"on": bool((S.CFG.get("linein") or {}).get("recognize")), "shazam": S.SHAZAM})
            if p.startswith("/api/cd/"):                    # CD drive
                act = p.rsplit("/", 1)[1]
                if act == "play":
                    return self._json(CD.play(b.get("pos")))
                if act == "copy":
                    return self._json(CD.copy(b.get("dest")))
                if act == "find":
                    return self._json(CD.find(b.get("artist") or "", b.get("album") or ""))
                if act == "edit":
                    return self._json(CD.edit(b))
                if act in ("stop", "eject"):
                    return self._json(getattr(CD, act)())
            if p.startswith("/api/vinyl/"):                 # record a record
                act = p.rsplit("/", 1)[1]
                if act == "start":
                    return self._json(VIN.start(b.get("dest")))
                if act == "find":
                    return self._json(VIN.find(b.get("artist") or "", b.get("album") or ""))
                if act in ("edit", "save"):
                    return self._json(getattr(VIN, act)(b))
                if act == "load":
                    return self._json(VIN.load(b.get("dirs") or [], b.get("artist") or "", b.get("album") or ""))
                if act in ("stop", "discard", "more", "reopen"):
                    return self._json(getattr(VIN, act)())
            if p == "/api/linein/gain":
                k = "gain_" + ("phono" if b.get("kind") == "phono" else "aux")
                S.update_config({"linein": {k: max(-12.0, min(24.0, float(b.get("db", 0))))}})
                return self._json({"ok": True, "linein": S.CFG.get("linein")})
            if p == "/api/audio/test":
                S.test_tone()
                return self._json({"ok": True})
            if p == "/api/device/name":
                return self._json(S.set_device_name(b.get("name", "")))
            if p == "/api/clientlog":
                CLIENTLOG.update(b if isinstance(b, dict) else {}, t=time.strftime("%H:%M:%S"))
                return self._json({"ok": True})
            if p == "/api/services":
                S.set_service(b["key"], b.get("on", True))
                return self._json({"ok": True})
            if p == "/api/bt/device":
                return self._json(S.bt_device(b.get("mac"), b.get("action")))
            if ADD.post(self, p, b):
                return
            if p == "/api/encoder":
                return self._json(ENC.save(b))
            if p == "/api/light":
                return self._json(AMB.save(b))
            if p == "/api/oled":
                return self._json(OLED.save(b))
            if p == "/api/cover/set":
                return self._json(SRC.set_cover(b.get("album", ""), b.get("artist", ""), b.get("url", "")))
            if p == "/api/cover/reset":
                return self._json(SRC.reset_cover(b.get("album", ""), b.get("artist", "")))
            if p == "/api/album/delete":
                return self._json(SRC.delete_album(b.get("album", ""), b.get("artist", ""), b.get("dir", "")))
            if p == "/api/oled/demo":
                return self._json(OLED.demo(b.get("kind")))
            if p == "/api/oled/test":
                return self._json(OLED.test())
            if p == "/api/light/colors":
                return self._json(AMB.colors(str(b.get("url") or ""), b.get("colors") or []))
            if p == "/api/light/view":
                return self._json(AMB.view(b.get("player"), b.get("vu")))
            if p == "/api/light/test":
                return self._json(AMB.test(b.get("color")))
            if p == "/api/display/ddc":
                return self._json(S.ddc_set(b.get("code"), b.get("value", 0)))
            if p == "/api/standby":                      # {"on": true | false}
                return self._json(SRC.standby(b.get("on")))
            if p == "/api/brightness":
                S.set_brightness(b.get("action"))
                if b.get("action") in ("dim", "restore"):
                    AMB.saver(b.get("action") == "dim")
                    OLED.saver(b.get("action") == "dim")
                return self._json({"ok": True})
            if p == "/api/eq":
                return self._json(EQ.save(b))
            if p == "/api/touchcal":
                return self._json({"matrix": S.set_touch_matrix(S.IDENT if b.get("reset") else b.get("matrix"))})
            if p == "/api/usbpower":
                S.write_usb_power(bool(b.get("on")))
                return self._json({"ok": True, "reboot": True})
            if p == "/api/fan":
                S.write_fan(b.get("mode", "auto"))
                return self._json({"ok": True, "reboot": True})
            if p == "/api/system/reboot":
                S.reboot()
                return self._json({"ok": True})
            if p == "/api/system/poweroff":
                S.poweroff()
                return self._json({"ok": True})
            return self._json({"error": "unknown"}, 404)
        except ConnectionError:
            self.close_connection = True
        except (ValueError, KeyError) as e:
            return self._json({"error": str(e) or "bad request"}, 400)
        except Exception as e:
            print("POST", p, e)
            return self._json({"error": str(e)}, 500)


# ======================================================================= file sharing: copy music from a laptop (SMB)
SHARE_USER = "music"


def _share_password():
    return (S.CFG.get("share_password") or "music")


def share_status():
    host = socket.gethostname()
    code, out = S.run("systemctl", "is-active", "smbd")
    installed = S.DEMO or shutil.which("smbd") is not None
    return {"installed": installed, "on": S.DEMO or (out or "").strip() == "active", "host": host, "user": SHARE_USER,
            "password": _share_password(), "win": "\\\\" + host + "\\Music", "mac": "smb://" + host + ".local/Music"}


def share_sync(password=None):
    """Make the Samba password match the setting (also run at every start, so a fresh image always has the default)."""
    if S.DEMO or not shutil.which("smbpasswd"):
        return
    pw = password or _share_password()
    try:
        if S.run("id", SHARE_USER)[0]:
            S.run("useradd", "-M", "-s", "/usr/sbin/nologin", SHARE_USER)
        subprocess.run(["smbpasswd", "-a", "-s", SHARE_USER], input=f"{pw}\n{pw}\n", text=True, capture_output=True, timeout=20)
        subprocess.run(["smbpasswd", "-e", SHARE_USER], capture_output=True, timeout=20)
    except Exception as e:
        print("share_sync:", e)


def share_diag():
    out = []
    def sh(title, *cmd):
        c, o = S.run(*cmd, timeout=15)
        out.append("== " + title + "\n" + (o or "").strip()[-700:])
    sh("smbd", "systemctl", "is-active", "smbd")
    sh("nmbd", "systemctl", "is-active", "nmbd")
    sh("port 445", "sh", "-c", "ss -ltn 2>/dev/null | grep -E ':445|:139' || echo nothing is listening")
    sh("share", "sh", "-c", "testparm -s 2>/dev/null | sed -n '/\\[Music\\]/,$p' | head -14 || true")
    sh("folder", "sh", "-c", "ls -ld %s/local-music 2>&1" % MUSIC_DIR)
    try:
        with open(os.path.join(SRC.DATA, "share-install.log"), errors="replace") as f:
            out.append("== install log\n" + f.read()[-700:])
    except OSError:
        out.append("== install log\n(none)")
    return {"text": "\n\n".join(out)}


def share_set(on=None, password=None):
    if password is not None:
        password = str(password)
        if len(password) < 4 or len(password) > 40 or not re.match(r"^[\x21-\x7e]+$", password):
            raise ValueError("The password needs 4 to 40 characters, without spaces.")
        S.update_config({"share_password": password})
        share_sync(password)
    if on is not None and not S.DEMO:
        for u in ("smbd", "nmbd", "wsdd"):
            S.run("systemctl", "enable" if on else "disable", "--now", u, timeout=30)
    return share_status()


# ======================================================================= file manager: copy music from USB / network to the player's own storage
FM_HOME = "local-music"
_fm_job = {"state": "idle"}
_fm_lock = threading.Lock()


def _fm_real(rel, create=False):
    """'usb-x/Album/01.flac' -> real path, never outside the music folders."""
    rel = (rel or "").strip("/")
    if not rel:
        return None
    parts = rel.split("/")
    if any(x in ("", ".", "..") for x in parts) or not re.match(r"^(nas|usb|local)-[A-Za-z0-9._-]+$", parts[0]):
        raise ValueError("bad path")
    root = os.path.join(MUSIC_DIR, parts[0])
    if create and parts[0] == FM_HOME:
        os.makedirs(root, exist_ok=True)
    if not os.path.exists(root):
        raise ValueError("bad path")
    return os.path.join(os.path.realpath(root), *parts[1:])


def _fm_dest_ok(root):
    """Where files may be copied to: the player's own folder and every plugged-in USB stick / USB disk."""
    return root == FM_HOME or (root.startswith("usb-") and os.path.ismount(os.path.join(MUSIC_DIR, root)))


def _fm_rw(root, on):
    """USB drives stay read-only (safe to pull out); while copying onto one it is switched to writable."""
    if not root.startswith("usb-") or S.DEMO:
        return
    mp = os.path.join(MUSIC_DIR, root)
    if on:
        code, out = S.run("mount", "-o", "remount,rw", mp)
        if code:
            raise ValueError("This drive can't be written to (is it locked, or a Mac/NTFS disk in use?)")
    else:
        os.sync()
        S.run("mount", "-o", "remount,ro", mp)


def fm_list(rel=""):
    if not rel:
        os.makedirs(os.path.join(MUSIC_DIR, FM_HOME), exist_ok=True)
        out = []
        for f in folders():
            real = os.path.realpath(os.path.join(MUSIC_DIR, f["name"]))
            try:
                du = shutil.disk_usage(real)
                free = du.free
            except OSError:
                free = None
            out.append({"name": f["name"], "dir": True, "free": free, "home": f["name"] == FM_HOME, "w": _fm_dest_ok(f["name"])})
        return {"path": "", "items": out, "home": False}
    real = _fm_real(rel)
    items = []
    for n in sorted(os.listdir(real), key=str.lower):
        if n.startswith("."):
            continue
        fp = os.path.join(real, n)
        isd = os.path.isdir(fp)
        items.append({"name": n, "dir": isd, "size": None if isd else os.path.getsize(fp)})
    items.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    return {"path": rel.strip("/"), "items": items, "home": rel.strip("/").split("/")[0] == FM_HOME}


def _fm_size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs)


def fm_copy(items, dest):
    dest = (dest or FM_HOME).strip("/")
    droot = dest.split("/")[0]
    if not _fm_dest_ok(droot):
        raise ValueError("Files can only be copied to the player's own folder or a USB drive.")
    dreal = _fm_real(dest, create=True)
    srcs = [(i, _fm_real(i)) for i in items]
    for _, sp in srcs:
        if os.path.isdir(sp) and (dreal + "/").startswith(sp.rstrip("/") + "/"):
            raise ValueError("A folder can't be copied into itself.")
    with _fm_lock:
        if _fm_job.get("state") == "running":
            raise ValueError("A copy is already running.")
        _fm_job.clear()
        _fm_job.update(state="running", done=0, total=0, file="", error="", count=0)

    def work():
        rw = False
        try:
            _fm_rw(droot, True); rw = True
            os.makedirs(dreal, exist_ok=True)
            total = sum(_fm_size(sp) for _, sp in srcs)
            _fm_job["total"] = total
            if total > shutil.disk_usage(dreal).free - 50 * 1024 * 1024:
                raise OSError("Not enough free space.")
            def cp(sp, dp):
                if os.path.isdir(sp):
                    os.makedirs(dp, exist_ok=True)
                    for n in sorted(os.listdir(sp)):
                        cp(os.path.join(sp, n), os.path.join(dp, n))
                    return
                _fm_job["file"] = os.path.basename(sp)
                if os.path.exists(dp) and os.path.getsize(dp) == os.path.getsize(sp):
                    _fm_job["done"] += os.path.getsize(sp)
                    return
                with open(sp, "rb") as a, open(dp + ".part", "wb") as b:
                    while True:
                        chunk = a.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        b.write(chunk)
                        _fm_job["done"] += len(chunk)
                os.replace(dp + ".part", dp)
                try:
                    os.chmod(dp, 0o664)
                except OSError:
                    pass                      # FAT / exFAT drives have no file permissions
                _fm_job["count"] += 1
            for rel, sp in srcs:
                cp(sp, os.path.join(dreal, os.path.basename(sp.rstrip("/"))))
            _fm_job["state"] = "done"
        except Exception as e:
            _fm_job.update(state="error", error=str(e) or "Copy failed.")
        if rw:
            try:
                _fm_rw(droot, False)
            except Exception:
                pass
        try:
            SRC.update_library()
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()
    return {"ok": True}


def fm_delete(items):
    for rel in items:
        if rel.strip("/").split("/")[0] != FM_HOME or rel.strip("/") == FM_HOME:
            raise ValueError("Only files inside the player's own music folder can be deleted.")
        real = _fm_real(rel)
        if os.path.isdir(real):
            shutil.rmtree(real)
        elif os.path.exists(real):
            os.remove(real)
    SRC.update_library()
    return {"ok": True}


def fm_mkdir(path, name):
    name = (name or "").strip()
    if not name or not re.match(r"^[^/\\:*?\"<>|]{1,80}$", name) or name in (".", ".."):
        raise ValueError("Letters, numbers, spaces, dots and dashes.")
    root = (path or "").strip("/").split("/")[0]
    if not _fm_dest_ok(root):
        raise ValueError("Only inside the player's own folder or on a USB drive.")
    _fm_rw(root, True)
    try:
        os.makedirs(os.path.join(_fm_real(path, create=True), name), exist_ok=True)
    finally:
        _fm_rw(root, False)
    return {"ok": True}


# ======================================================================= record a record (vinyl.py)
VIN.FM.update(folders=folders, real=_fm_real, rw=_fm_rw, dest_ok=_fm_dest_ok, home=FM_HOME, busy=lambda: _fm_job.get("state") == "running")
SRC.VREC = VIN.short
SRC.CDROM = CD


# ======================================================================= health log (temperature, power, load)
HEALTH_LOG = os.path.join(SRC.DATA, "health.log")


def _health_now():
    def sh(*c):
        try:
            return subprocess.run(c, capture_output=True, text=True, timeout=5).stdout.strip()
        except Exception:
            return ""
    try:
        temp = round(int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000, 1)
    except (OSError, ValueError):
        temp = None
    thr = sh("vcgencmd", "get_throttled").split("=")[-1]
    v5 = sh("vcgencmd", "pmic_read_adc", "EXT5V_V").split("=")[-1]
    try:
        load = open("/proc/loadavg").read().split()[0]
        up = int(float(open("/proc/uptime").read().split()[0]))
        mem = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo") if l.split(":")[0] in ("MemTotal", "MemAvailable")}
    except (OSError, ValueError):
        load, up, mem = "", 0, {}
    st = os.statvfs("/")
    fan = S.fan_status() if not S.DEMO else {}
    return {"t": int(time.time()), "fan_rpm": fan.get("rpm"), "fan_level": fan.get("level"), "temp": temp, "throttled": thr, "v5": v5, "load": load, "uptime": up,
            "mem_free_mb": mem.get("MemAvailable", 0) // 1024, "disk_free_gb": round(st.f_bavail * st.f_frsize / 1e9, 1)}


def _reset_reason():
    """Pi 5 bootloader: why the last start happened (power-on, watchdog, brown-out…)."""
    try:
        raw = open("/proc/device-tree/chosen/bootloader/rsts", "rb").read()
        v = int.from_bytes(raw[:4], "big")
    except (OSError, ValueError):
        return None
    return {"raw": hex(v)}


def persistent_journal():
    """Keep the system log across restarts (small), so a sudden restart can be explained."""
    conf = "/etc/systemd/journald.conf.d/uwaudio.conf"
    if os.path.exists(conf):
        return
    try:
        os.makedirs(os.path.dirname(conf), exist_ok=True)
        with open(conf, "w") as f:
            f.write("[Journal]\nStorage=persistent\nSystemMaxUse=60M\n")
        os.makedirs("/var/log/journal", exist_ok=True)
        subprocess.run(["systemd-tmpfiles", "--create", "--prefix", "/var/log/journal"], capture_output=True, timeout=20)
        subprocess.run(["systemctl", "restart", "systemd-journald"], capture_output=True, timeout=20)
    except Exception as e:
        print("journal:", e)


def health_logger():
    """Once a minute a line to health.log (kept across restarts), so a sudden switch-off can be explained afterwards."""
    while True:
        try:
            h = _health_now()
            with open(HEALTH_LOG, "a") as f:
                f.write(json.dumps(h) + "\n")
            if os.path.getsize(HEALTH_LOG) > 400_000:
                lines = open(HEALTH_LOG).readlines()[-3000:]
                open(HEALTH_LOG, "w").writelines(lines)
        except Exception:
            pass
        time.sleep(60)


def health_report():
    try:
        lines = open(HEALTH_LOG).read().splitlines()[-240:]
    except OSError:
        lines = []
    hist = []
    for l in lines:
        try:
            hist.append(json.loads(l))
        except ValueError:
            pass
    boots = subprocess.run(["journalctl", "--list-boots", "--no-pager"], capture_output=True, text=True).stdout.strip().splitlines()[-4:]
    prev = subprocess.run(["journalctl", "-b", "-1", "--no-pager", "-n", "60", "-o", "short-iso"], capture_output=True, text=True).stdout.strip().splitlines()
    warn = subprocess.run(["journalctl", "-k", "-b", "-1", "--no-pager", "-o", "short-iso"], capture_output=True, text=True).stdout
    warn = [l for l in warn.splitlines() if re.search(r"voltage|throttl|oom|killed|panic|thermal|mmc|ext4|error", l, re.I)][-30:]
    return {"now": _health_now(), "reset_reason": _reset_reason(), "history": hist, "boots": boots, "previous_boot_end": prev, "previous_boot_kernel_warnings": warn}


def _busy():
    """Nothing may be interrupted by an update: music, a recording, a copy, a backup."""
    st = SRC.STATE or {}
    return (st.get("state") == "play" or bool(VIN.short()) or CD.J.get("state") == "copy" or _fm_job.get("state") == "running"
            or _backup_lock.locked() or small_backup_status().get("state") == "running")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):     # a screen that went away is no fault
            super().handle_error(request, client_address)


def main():
    os.makedirs(SRC.DATA, exist_ok=True)
    threading.Thread(target=S.sync_audio, daemon=True).start()
    SRC.start()
    VIN.recover()                                          # a record that was recorded but not saved yet
    CD.start(PORT)
    UPD.start(port=PORT, busy=_busy, folders=folders, music=MUSIC_DIR, utc_offset=lambda: (_weather["data"] or {}).get("utc_offset_seconds"))
    ENC.start()
    AMB.start()
    OLED.start(get_weather)
    ST.start_seed()
    threading.Thread(target=S.ensure_network, daemon=True).start()
    threading.Thread(target=share_sync, daemon=True).start()
    S.boot_brightness()                                                  # dimmed when switched off
    threading.Thread(target=S.keep_running, args=(SRC.mpd_watchdog,), daemon=True).start()     # restarts a hung MPD
    threading.Thread(target=SRC.radio_watchdog, daemon=True).start()   # restarts a radio stream that dropped
    if not S.DEMO:
        threading.Thread(target=health_logger, daemon=True).start()
        threading.Thread(target=persistent_journal, daemon=True).start()
        threading.Thread(target=EQ.boot, daemon=True).start()
        threading.Thread(target=S.drop_touchcal, daemon=True).start()
        threading.Thread(target=S.tap_players_sync, daemon=True).start()
        threading.Thread(target=S.bt_tap_sync, daemon=True).start()
        threading.Thread(target=S.keep_running, args=(S.ap2_sync,), daemon=True).start()
        threading.Thread(target=S.keep_running, args=(S.steady_keeper,), daemon=True).start()

        def _standby_hook(on):
            S.set_brightness("standby" if on else "restore")
            AMB.saver(on)
            OLED.saver(on)
        SRC.STANDBY["hook"] = _standby_hook
        threading.Thread(target=S.ensure_wlopm, daemon=True, name="wlopm").start()
        threading.Thread(target=S.ensure_fonts, args=(S.CFG.get("language") or "en",), daemon=True, name="fonts").start()
        if (S.CFG.get("linein") or {}).get("recognize"):
            threading.Thread(target=S.ensure_shazam, daemon=True, name="shazam").start()
        threading.Thread(target=ENC.touch_wake, daemon=True, name="touchwake").start()
        threading.Thread(target=EQ.loud_watch, args=(lambda: (SRC.STATE or {}).get("volume"),), daemon=True, name="loudness").start()
    srv = Server(("0.0.0.0", PORT), Handler)
    print(f"uwaudio {VERSION} on port {PORT}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
