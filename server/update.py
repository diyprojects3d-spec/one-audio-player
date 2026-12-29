"""Updates: from a file (web page or USB stick), and by itself from the project's GitHub releases.

Only packages signed by the author are installed (keys/allowed_signers), wherever they come from. A signed update is a plain
.tar holding "<name>.tar.gz" and "<name>.tar.gz.sig". install.sh keeps the version before (/opt/uwaudio.prev); when the new
one does not start, /usr/local/sbin/oneos-guard puts the old one back and that version is not installed by itself again."""
import json, os, random, re, shutil, subprocess, tarfile, threading, time, urllib.request

import system as S
import sources as SRC

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIGNERS = os.path.join(BASE, "keys", "allowed_signers")
DIR = os.path.join(SRC.DATA, "update")
REPO = os.environ.get("UW_UPDATE_REPO") or "diyprojects3d-spec/one-audio-player"      # <GitHub name>/<project>
API = os.environ.get("UW_UPDATE_API") or "https://api.github.com"
MAX = 100 * 1024 * 1024
HOURS = (2, 3, 4)                                         # by itself only at night (local time of the weather location)
try:
    VERSION = open(os.path.join(BASE, "VERSION")).read().strip()
except OSError:
    VERSION = "0"

_st = {"new": "", "notes": "", "url": "", "checked": 0, "error": "", "state": "", "size": 0}
_lock = threading.Lock()
_env = {"port": 80, "busy": lambda: False, "folders": lambda: [], "music": ""}


def vkey(v):
    """"v0.8.10" -> (0, 8, 10); anything else -> ()"""
    m = re.fullmatch(r"v?(\d{1,4}(?:\.\d{1,5}){0,3})", str(v or "").strip())
    return tuple(int(x) for x in m[1].split(".")) if m else ()


# ----------------------------------------------------------------- from a file
def usb_updates():
    """Update packages (.tar signed / .tar.gz / .tgz) sitting at the top of a plugged-in USB stick."""
    out = []
    for f in _env["folders"]():
        if f["kind"] != "usb":
            continue
        root = os.path.join(_env["music"], f["name"])
        try:
            for n in sorted(os.listdir(root)):
                if n.lower().endswith((".tar.gz", ".tgz", ".tar")):
                    p = os.path.join(root, n)
                    out.append({"usb": f["name"], "file": n, "path": p, "size": os.path.getsize(p)})
        except OSError:
            pass
    return out


def install_from_usb(path):
    """Only a file actually sitting on a currently mounted USB stick may be installed this way."""
    real = os.path.realpath(path)
    if not any(real.startswith(os.path.realpath(os.path.join(_env["music"], f["name"])) + os.sep)
               for f in _env["folders"]() if f["kind"] == "usb"):
        raise ValueError("That file is not on a plugged-in USB stick.")
    return install(real)


def signed_inner(path):
    """Checks the signature. -> path of the checked .tar.gz"""
    bundle = None
    try:
        with tarfile.open(path) as t:
            mem = [m for m in t.getmembers() if m.isfile()]
            pkg = [m for m in mem if m.name.endswith((".tar.gz", ".tgz")) and "/" not in m.name.strip("./")]
            sig = [m for m in mem if m.name.endswith(".sig") and "/" not in m.name.strip("./")]
            if len(mem) == 2 and len(pkg) == 1 and len(sig) == 1:
                d = os.path.join(DIR, "signed")
                shutil.rmtree(d, ignore_errors=True)
                os.makedirs(d, mode=0o700)
                for m, n in ((pkg[0], "pkg.tar.gz"), (sig[0], "pkg.sig")):
                    with t.extractfile(m) as src, open(os.path.join(d, n), "wb") as dst:
                        shutil.copyfileobj(src, dst)
                bundle = (os.path.join(d, "pkg.tar.gz"), os.path.join(d, "pkg.sig"))
    except (tarfile.TarError, EOFError):
        raise ValueError("This is not an update package.")
    if not bundle or not os.path.exists(SIGNERS):
        raise ValueError("This update is not signed by DIYprojects3D, so it was not installed.")
    with open(bundle[0], "rb") as fh:
        r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", SIGNERS, "-I", "diyprojects3d", "-n", "uwaudio-update",
                            "-s", bundle[1]], stdin=fh, capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise ValueError("The signature of this update is not valid, so it was not installed.")
    return bundle[0]


def install(path, newer_only=False):
    """Unpack an update package (after checking its signature) and run its installer in update mode."""
    if not _lock.acquire(blocking=False):
        raise ValueError("An update is already running.")
    try:
        path = signed_inner(path)
        dest = os.path.join(DIR, "unpacked")
        shutil.rmtree(dest, ignore_errors=True)
        with tarfile.open(path) as t:
            names = t.getnames()
            if not any(n.endswith("VERSION") for n in names) or any(n.startswith("/") or ".." in n.split("/") for n in names):
                raise ValueError("This is not an update package.")
            t.extractall(dest)
        root = next((os.path.join(dest, d) for d in os.listdir(dest) if os.path.exists(os.path.join(dest, d, "install.sh"))), None)
        if not root:
            raise ValueError("This is not an update package.")
        with open(os.path.join(root, "VERSION")) as f:
            ver = f.read().strip()
        if newer_only and vkey(ver) <= vkey(VERSION):     # an old, once signed package under a new name
            raise ValueError("The update is not newer than this version.")
        if S.DEMO:
            return {"ok": True, "version": ver}
        # run outside this service, so restarting the service does not stop the installer
        S.run("systemd-run", "--unit=uwaudio-update-" + str(int(time.time())), "--collect",
              "--property=StandardOutput=append:/var/log/uwaudio-update.log", "--property=StandardError=append:/var/log/uwaudio-update.log",
              "/bin/bash", os.path.join(root, "install.sh"), "--update", timeout=15, check=True)
        return {"ok": True, "version": ver}
    finally:
        _lock.release()


# ----------------------------------------------------------------- from GitHub
def _failed():
    try:
        with open(os.path.join(DIR, "failed")) as f:
            return {x.strip() for x in f if x.strip()}
    except OSError:
        return set()


def auto_on():
    return bool((S.CFG.get("update") or {}).get("auto", True))


def _get(url, accept="application/vnd.github+json"):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "OneAudioPlayer/" + VERSION, "Accept": accept}), timeout=25)


def check():
    """Is there a newer version? Only the number and the notes are read, nothing is loaded yet."""
    if not REPO:
        return status()
    try:
        with _get(f"{API}/repos/{REPO}/releases/latest") as r:
            d = json.loads(r.read(2_000_000))
        a = next((x for x in d.get("assets") or [] if str(x.get("name", "")).endswith("signed.tar")), None)
        v = str(d.get("tag_name") or "").lstrip("v")
        newer = bool(a) and vkey(v) > vkey(VERSION)
        _st.update(new=v if newer else "", url=a["browser_download_url"] if newer else "", size=int(a.get("size") or 0) if newer else 0,
                   notes=str(d.get("body") or "")[:1500] if newer else "", checked=time.time(), error="")
    except Exception as e:
        # 404: nothing published yet – that is no error
        none = getattr(e, "code", 0) == 404
        _st.update(checked=time.time(), error="" if none else "offline")
        if not none:
            print("update check:", type(e).__name__, e)
    return status()


def install_online():
    """Load the new version, check it and install it."""
    if not _st["new"]:
        check()
    if not _st["new"]:
        raise ValueError("This is the newest version.")
    if _st["state"]:
        raise ValueError("An update is already running.")
    _st.update(state="loading", error="")
    p = os.path.join(DIR, "new.tar")
    try:
        os.makedirs(DIR, exist_ok=True)
        n = 0
        with _get(_st["url"], "application/octet-stream") as r, open(p, "wb") as f:
            while True:
                b = r.read(1 << 18)
                if not b:
                    break
                n += len(b)
                if n > MAX:
                    raise ValueError("The update is too big.")
                f.write(b)
        if _st["size"] and n != _st["size"]:
            raise ValueError("The download stopped before the end. Please try again.")
        _st.update(state="installing", t=time.time())
        r = install(p, newer_only=True)
        print("update: installing", r.get("version"), flush=True)
        return r
    except ValueError as e:
        _st.update(state="", error=str(e))
        raise
    except Exception as e:
        _st.update(state="", error="offline")
        raise ValueError(f"The update could not be loaded ({type(e).__name__}).")
    finally:
        try:
            os.remove(p)
        except OSError:
            pass


def status():
    return {"version": VERSION, "online": bool(REPO), "auto": auto_on(), "new": _st["new"], "notes": _st["notes"], "state": _st["state"],
            "checked": int(_st["checked"]), "error": _st["error"], "failed": _st["new"] in _failed()}


def set_auto(on):
    S.update_config({"update": {"auto": bool(on)}})
    return status()


def _night():
    off = _env.get("utc_offset", lambda: None)()
    h = time.gmtime(time.time() + off).tm_hour if off is not None else time.localtime().tm_hour
    return h in HOURS


def _confirm():
    """The new version runs and answers: the version before is no longer needed as a way back."""
    p = os.path.join(DIR, "pending")
    if S.DEMO or not os.path.exists(p):
        return
    for n in range(4):
        time.sleep(60)
        try:
            for u in ("api/info", "api/state", ""):
                with urllib.request.urlopen(f"http://127.0.0.1:{_env['port']}/{u}", timeout=20) as r:
                    if r.status != 200 or not r.read(200):
                        raise OSError("no answer")
            break
        except OSError as e:
            print("update: the new version does not answer:", e, flush=True)
            if n == 3:
                os._exit(1)                               # started again by systemd; after a few times the version before comes back
    os.remove(p)
    print("update: version", VERSION, "runs well", flush=True)


def _loop():
    _confirm()
    if S.DEMO or not REPO:
        return
    time.sleep(120 + random.random() * 300)
    nxt = 0
    while True:
        if _st["state"] == "installing" and time.time() - _st["t"] > 1200:      # the installer ended without starting the new version
            _st.update(state="", error="failed")
        if time.time() > nxt:
            check()
            nxt = time.time() + (3600 if _st["error"] else 86400 + random.random() * 7200)      # once a day; not all players at the same second
        if (_st["new"] and not _st["state"] and auto_on() and _st["new"] not in _failed() and _night()
                and S.CFG.get("updates_enabled", True) and not _env["busy"]()):
            try:
                install_online()
            except ValueError as e:
                print("update:", e, flush=True)
                time.sleep(3600)
        time.sleep(120)


def start(**env):
    _env.update(env)
    threading.Thread(target=S.keep_running, args=(_loop,), daemon=True, name="update").start()
