"""System integration: config file, Wi-Fi (NetworkManager), DAC / audio output, display, brightness.

Set UW_DEMO=1 to run on a normal computer: every system command is replaced by sample data.
"""
import glob, json, os, re, shutil, subprocess, threading, time

DEMO = os.environ.get("UW_DEMO") == "1"
ETC = os.environ.get("UW_ETC", "/etc/uwaudio")
CFG_PATH = os.path.join(ETC, "config.json")
BOOT_CFG = "/boot/firmware/config.txt" if os.path.exists("/boot/firmware/config.txt") else "/boot/config.txt"

DEFAULTS = {
    "device_name": "One Audio Player",
    "language": "en",
    "audio": {"type": "auto", "dac": "auto", "card": None, "volume": "hardware", "rate": "bitperfect"},
    "display": {"layout": "auto", "rotation": 0, "text": "normal", "theme": "dark", "bg": "black", "ih_style": "colour", "ambient": True, "vis_tap": "all", "grid": "l", "picture": {"brightness": 100, "contrast": 100, "saturate": 100, "warmth": 0}, "kiosk_url": "http://localhost/"},
    "encoder": {"enabled": False, "pin_a": 23, "pin_b": 24, "pin_sw": 17, "reverse": False, "turn": "volume", "step": 2,
                "press": "playpause", "long": "next", "half": False},
    "clock": {"enabled": True, "idle_seconds": 120, "dim": True, "brightness": 1, "clock_24h": True, "style": "classic"},
    "weather": {"enabled": True, "city": "", "latitude": None, "longitude": None},
    "music_folders": [],
    "services": {"airplay": True, "bluetooth": True, "upnp": True},
    "setup_done": False,
    "wizard_done": True,          # the first-start wizard runs only where install.sh / the clean image wrote false
}

_lock = threading.Lock()


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(base.get(k), dict) and isinstance(v, dict) else v
    return out


def load_config():
    for p in (CFG_PATH, CFG_PATH + ".bak"):              # a file damaged by a power cut: the last good copy, not the factory settings
        try:
            with open(p, encoding="utf-8") as f:
                c = json.load(f)
            if isinstance(c, dict):
                return _merge(DEFAULTS, c)
        except (OSError, ValueError):
            pass
    return json.loads(json.dumps(DEFAULTS))


def write_safe(path, data, sync=True):
    """the new text first goes completely into a file next to it, then takes its place: after a power cut there is
    either the old or the new file, never half of one (config.txt, fstab … – the player would not start any more)."""
    tmp = path + ".uwtmp"
    with open(tmp, "wb") as f:
        f.write(data.encode("utf-8") if isinstance(data, str) else data)
        if sync:
            f.flush()
            os.fsync(f.fileno())
    try:
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
    except OSError:
        pass
    os.replace(tmp, path)


def keep_running(fn, *args):
    """runs a background job for good: an unexpected error is written to the log and the job starts again."""
    while True:
        try:
            return fn(*args)
        except Exception as e:
            print(f"{getattr(fn, '__name__', 'job')}: {type(e).__name__}: {e} - starting it again", flush=True)
            time.sleep(10)


class ImgCache:
    """pictures kept in memory, limited by their size and not by their number: 300 big covers were several hundred
    MB, more than a player with 1 GB has. The longest unused one goes first."""
    def __init__(self, mb):
        self.max, self.n, self.d, self.lock = mb * 1048576, 0, {}, threading.Lock()

    @staticmethod
    def _len(v):
        while isinstance(v, tuple) and v:
            v = v[0]
        return len(v) if isinstance(v, (bytes, bytearray)) else 0

    def __contains__(self, k):
        return k in self.d

    def get(self, k, default=None):
        with self.lock:
            if k not in self.d:
                return default
            v = self.d.pop(k)
            self.d[k] = v
            return v

    def __getitem__(self, k):
        return self.get(k)

    def __setitem__(self, k, v):
        with self.lock:
            self.n += self._len(v) - self._len(self.d.pop(k, None))
            self.d[k] = v
            while self.d and (self.n > self.max or len(self.d) > 500):
                self.n -= self._len(self.d.pop(next(iter(self.d))))

    def clear(self):
        with self.lock:
            self.d.clear()
            self.n = 0


CFG = load_config()


def save_config():
    with _lock:
        os.makedirs(ETC, exist_ok=True)
        text = json.dumps(CFG, indent=2, ensure_ascii=False)
        for p in (CFG_PATH, CFG_PATH + ".bak"):
            write_safe(p, text)
            os.chmod(p, 0o600)                            # it can hold the passwords for sharing and updating


def update_config(patch):
    CFG.update(_merge(CFG, patch))
    save_config()
    return CFG


def run(*cmd, timeout=20, check=False):
    """Run a command, return (code, stdout). Never raises for a missing program."""
    if DEMO:
        return 0, ""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if check and r.returncode:
            raise RuntimeError((r.stderr or r.stdout).strip() or f"{cmd[0]} failed")
        return r.returncode, r.stdout
    except FileNotFoundError:
        if check:
            raise RuntimeError(f"{cmd[0]} is not installed")
        return 127, ""
    except subprocess.TimeoutExpired:
        # a hanging system tool (e.g. a stuck NetworkManager) must not freeze the whole player
        if check:
            raise RuntimeError(f"{cmd[0]} did not answer in {timeout} s")
        return 124, ""


# ======================================================================= Wi-Fi
HOTSPOT_CON = "uw-setup"
HOTSPOT_PASS = "setup1234"


def hotspot_ssid():
    return (CFG.get("device_name") or "UW") + " Setup"


def _nm_split(line):
    # nmcli -t escapes ':' as '\:'
    return [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]


def wifi_on():
    return not CFG.get("wifi_off")


def set_wifi(on):
    """Switch the Wi-Fi radio on/off (kept across restarts)."""
    CFG["wifi_off"] = not on
    CFG["setup_done"] = True               # never drop into the Wi-Fi setup screen because it is off
    save_config()
    if not DEMO:
        if not on:
            hotspot_stop()
        run("nmcli", "radio", "wifi", "on" if on else "off", timeout=20)
    return {"ok": True, "on": bool(on)}


_wst = {"t": 0, "v": None}


def wifi_status():
    """cached for 3 s and asked with short time limits – the screen asks often, and a busy
    NetworkManager made every page wait ("Loading…", "timeout")."""
    if _wst["v"] is not None and time.time() - _wst["t"] < 3:
        return dict(_wst["v"])
    v = _wifi_status()
    _wst.update(t=time.time(), v=v)
    return dict(v)


def wifi_signal():
    """strength of the joined network in per cent (-50 dBm and better = 100, -100 dBm = 0)."""
    try:
        for l in open("/proc/net/wireless").read().splitlines()[2:]:
            v = float(l.split()[3])
            if v < 0:
                return int(max(0, min(100, 2 * (v + 100))))
    except (OSError, ValueError, IndexError):
        pass
    _, out = run("iw", "dev", "wlan0", "link", timeout=4)
    m = re.search(r"signal:\s*(-?\d+)", out or "")
    return max(0, min(100, 2 * (int(m[1]) + 100))) if m else None


def bt_devices():
    """Phones and computers that were paired with this player."""
    if DEMO:
        return list(_btdemo)
    _, out = run("bluetoothctl", "devices", "Paired", timeout=6)
    r = []
    for mac, name in re.findall(r"^Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) (.*)$", out or "", re.M)[:12]:
        _, i = run("bluetoothctl", "info", mac, timeout=6)
        r.append({"mac": mac, "name": name.strip() or mac, "connected": "Connected: yes" in (i or "")})
    return sorted(r, key=lambda x: (not x["connected"], x["name"].lower()))


_btdemo = [{"mac": "AA:BB:CC:00:11:22", "name": "iPhone", "connected": True}, {"mac": "AA:BB:CC:00:11:33", "name": "Galaxy Tab", "connected": False}]


def bt_device(mac, action):
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", str(mac)) or action not in ("connect", "disconnect", "remove"):
        raise ValueError("Unknown device.")
    if DEMO:
        for x in list(_btdemo):
            if x["mac"] == mac:
                _btdemo.remove(x) if action == "remove" else x.update(connected=action == "connect")
        return bt_devices()
    rc, out = run("bluetoothctl", action, mac, timeout=15)
    if rc and action == "connect":
        raise ValueError("The phone does not answer. Is it nearby, with Bluetooth on?")
    return bt_devices()


def _wifi_status():
    if DEMO:
        return {"connected": True, "ssid": None if CFG.get("wifi_off") else "Home", "ip": "192.168.1.101",
                "hotspot": False, "ethernet": False, "radio": wifi_on(), "signal": int(os.environ.get("UW_SIG", 82))}
    _, out = run("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device", timeout=6)
    st = {"connected": False, "ssid": None, "ip": None, "hotspot": False, "ethernet": False, "radio": wifi_on()}
    for line in out.splitlines():
        dev, typ, state, con = (_nm_split(line) + ["", "", "", ""])[:4]
        if typ == "ethernet" and state == "connected":
            st["ethernet"] = True
            st["connected"] = True
        if typ == "wifi" and state == "connected":
            if con == HOTSPOT_CON:
                st["hotspot"] = True
            else:
                st["connected"] = True
                # the connection's name can be "netplan-wlan0-Starlink": show the network's real name
                _, ss = run("nmcli", "-t", "-g", "802-11-wireless.ssid", "connection", "show", con, timeout=6)
                st["ssid"] = ss.strip() or re.sub(r"^netplan-\w+-", "", con)
    _, ip = run("hostname", "-I")
    st["ip"] = (ip.split() or [None])[0]
    st["signal"] = wifi_signal() if st["ssid"] else None
    return st


def wifi_scan(rescan=True):
    if DEMO:
        return [{"ssid": "Home", "signal": 86, "secure": True, "active": True},
                {"ssid": "Home-5G", "signal": 71, "secure": True, "active": False},
                {"ssid": "Guest", "signal": 44, "secure": False, "active": False},
                {"ssid": "Vodafone-2D41", "signal": 22, "secure": True, "active": False}]
    if rescan:
        run("nmcli", "device", "wifi", "rescan", timeout=15)
        time.sleep(2)
    _, out = run("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list")
    nets = {}
    for line in out.splitlines():
        use, ssid, sig, sec = (_nm_split(line) + ["", "", "0", ""])[:4]
        if not ssid or ssid == hotspot_ssid():
            continue
        sig = int(sig or 0)
        if ssid not in nets or nets[ssid]["signal"] < sig:
            nets[ssid] = {"ssid": ssid, "signal": sig, "secure": bool(sec and sec != "--"), "active": use == "*"}
    _adopt_nm()
    known = wifi_known()
    for n in nets.values():
        n["known"] = n["ssid"] in known
    return sorted(nets.values(), key=lambda n: (-n["active"], -n["signal"]))


_WLOG = os.path.join(os.environ.get("UW_DATA", "/var/lib/uwaudio"), "wifi-log.txt")
_WKNOWN = os.path.join(os.environ.get("UW_DATA", "/var/lib/uwaudio"), "wifi-known.json")


def wifi_known():
    """passwords of networks this player has joined before (kept on the device only, readable by root only)."""
    try:
        with open(_WKNOWN) as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _nm_psks():
    """Passwords NetworkManager still keeps for networks joined before this version ({ssid: psk})."""
    out = {}
    if DEMO:
        return out
    _, conns = run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show")
    for line in (conns or "").splitlines():
        name, _, typ = line.rpartition(":")
        name = name.replace("\\:", ":")
        if typ != "802-11-wireless" or name == HOTSPOT_CON:
            continue
        _, v = run("nmcli", "-s", "-g", "802-11-wireless.ssid,802-11-wireless-security.psk", "connection", "show", name)
        parts = (v or "").splitlines()
        if len(parts) >= 2 and parts[0].strip() and parts[1].strip():
            out[parts[0].strip()] = parts[1].strip()
    return out


_NM_ONCE = {"done": False}


def _adopt_nm():
    """Once per start: take over the passwords NetworkManager already knows, so old networks count as saved too."""
    if _NM_ONCE["done"]:
        return
    _NM_ONCE["done"] = True
    try:
        known = wifi_known()
        for ssid, psk in _nm_psks().items():
            if ssid not in known:
                wifi_remember(ssid, psk)
    except Exception:
        pass


def wifi_remember(ssid, password):
    d = wifi_known()
    if password:
        d[ssid] = password
    else:
        d.pop(ssid, None)
    try:
        fd = os.open(_WKNOWN + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(d, fh)
        os.replace(_WKNOWN + ".tmp", _WKNOWN)
        os.chmod(_WKNOWN, 0o600)
    except OSError:
        pass


def wlog(msg):
    """what happened while joining a network, kept on the device (Settings → Wi-Fi → log) for finding faults."""
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg)
    print("wifi:", msg)
    try:
        old = open(_WLOG).read().splitlines()[-150:] if os.path.exists(_WLOG) else []
        with open(_WLOG, "w") as fh:
            fh.write("\n".join(old + [line]) + "\n")
    except OSError:
        pass


def wifi_log():
    try:
        return open(_WLOG).read()[-12000:]
    except OSError:
        return ""


def _wait_seen(ssid, secs=20):
    """Right after the setup hotspot the chip needs a few seconds before it sees other networks again."""
    t0 = time.time()
    while time.time() - t0 < secs:
        run("nmcli", "device", "wifi", "rescan", "ifname", "wlan0", timeout=15)
        time.sleep(3)
        _, out = run("nmcli", "-t", "-f", "SSID,SIGNAL,CHAN,SECURITY", "device", "wifi", "list", "ifname", "wlan0")
        for line in (out or "").splitlines():
            f = _nm_split(line) + ["", "", "", ""]
            if f[0] == ssid:
                wlog(f"seen '{ssid}' signal {f[1]} channel {f[2]} security {f[3]}")
                return True
    wlog(f"'{ssid}' not seen after {secs}s")
    return False


def wifi_connect(ssid, password=""):
    saved = False
    _adopt_nm()
    if not password and ssid in wifi_known():              # joined before – use the saved password
        password, saved = wifi_known()[ssid], True
    r = _wifi_connect(ssid, password)
    if r.get("ok") and password:
        wifi_remember(ssid, password)
    elif saved and not r.get("ok"):
        r["saved_failed"] = True                           # the saved password did not work (changed?) – ask again
    return r


def _wifi_connect(ssid, password=""):
    if CFG.get("wifi_off"):                # picking a network switches Wi-Fi back on
        CFG["wifi_off"] = False
        save_config()
        if not DEMO:
            run("nmcli", "radio", "wifi", "on", timeout=20)
            time.sleep(3)
    if DEMO:
        time.sleep(1.5)
        return {"ok": True, "ip": "192.168.1.101"}
    was_ap = HOTSPOT_CON in (run("nmcli", "-t", "-f", "NAME", "connection", "show", "--active")[1] or "")
    hotspot_stop(reset=was_ap)
    run("rfkill", "unblock", "wifi")
    run("nmcli", "radio", "wifi", "on", timeout=20)
    run("iw", "dev", "wlan0", "set", "power_save", "off")
    time.sleep(2)
    # old saved profiles for this network (old password / missing key-mgmt) make nmcli refuse a good
    # password – remove them first, then scan (right after the setup hotspot the scan list is empty) and retry
    _, conns = run("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show")
    for line in (conns or "").splitlines():
        name, _, typ = line.rpartition(":")
        name = name.replace("\\:", ":")
        if typ != "802-11-wireless" or name == HOTSPOT_CON:
            continue
        _, cs = run("nmcli", "-g", "802-11-wireless.ssid", "connection", "show", name)
        if (cs or "").strip() == ssid or name == ssid:
            run("nmcli", "connection", "delete", name)
    wifi_country()
    sp = " (starts/ends with a space!)" if password and password != password.strip() else ""
    wlog(f"connect to '{ssid}' (password {len(password)} characters{sp}), country {_regdom() or '?'}")
    _wait_seen(ssid)
    err = ""
    for attempt in range(3):
        if attempt:
            run("nmcli", "device", "wifi", "rescan", "ifname", "wlan0", timeout=15)
            time.sleep(3 + 2 * attempt)
        args = ["nmcli", "--wait", "40", "device", "wifi", "connect", ssid, "ifname", "wlan0"]
        if password:
            args += ["password", password]
        code, out = run(*args, timeout=55)
        if not code:
            run("nmcli", "connection", "modify", ssid, "connection.autoconnect", "yes", "802-11-wireless.powersave", "2")
            wlog(f"connected (attempt {attempt + 1})")
            return {"ok": True, "ip": wifi_status().get("ip")}
        err = (out or "").strip().splitlines()[-1] if (out or "").strip() else "nmcli failed"
        wlog(f"attempt {attempt + 1} failed: {err}")
        _why()
        if re.search(r"(?i)secrets were required|password|802-1x|key-mgmt", err):
            if attempt == 0:
                # very often a failed handshake of the chip, not a wrong password: restart the interface once
                # (no driver reload any more – that could leave NetworkManager hanging)
                run("nmcli", "connection", "delete", ssid)
                _wlan_reset()
                _wait_seen(ssid, 25)
                continue
            break
    # many routers run WPA2/WPA3 mixed mode, where the Pi's Wi-Fi chip fails the WPA3 (SAE) handshake
    # and nmcli reports it as a wrong password. Build the profile by hand: WPA2 (wpa-psk) first, then WPA3 (sae).
    if password and not re.search(r"(?i)no network with ssid", err):
        # pmf: 2 = optional for WPA2, 3 = required for WPA3 (was 1 = off, which WPA3 can never use)
        for km, pmf in (("wpa-psk", "2"), ("wpa-psk", "1"), ("sae", "3")):
            run("nmcli", "connection", "delete", ssid)
            run("nmcli", "connection", "add", "type", "wifi", "ifname", "wlan0", "con-name", ssid, "ssid", ssid,
                "wifi-sec.key-mgmt", km, "wifi-sec.psk", password, "wifi-sec.pmf", pmf,
                "802-11-wireless.powersave", "2", "connection.autoconnect", "yes")
            code, out = run("nmcli", "--wait", "40", "connection", "up", ssid, timeout=55)
            if not code:
                wlog(f"connected with {km} pmf {pmf}")
                return {"ok": True, "ip": wifi_status().get("ip")}
            err2 = (out or "").strip().splitlines()[-1] if (out or "").strip() else "failed"
            wlog(f"{km} pmf {pmf} failed: {err2}")
        run("nmcli", "connection", "delete", ssid)
    st = wifi_status()
    if not st.get("ethernet"):
        hotspot_start()                                      # no other way in: reopen the setup hotspot
    msg = "The router did not accept the password. Check it (tap the eye to see it) – letters are case-sensitive." if re.search(r"(?i)secrets were required|password", err) else \
          "Network not found – move closer or rescan." if re.search(r"(?i)no network with ssid|not found", err) else \
          "Could not connect."
    return {"ok": False, "error": msg + " (" + err[:120] + ")"}


_TZ_CC = {"Berlin": "DE", "Budapest": "HU", "Vienna": "AT", "Belgrade": "RS", "Zurich": "CH", "Bratislava": "SK",
          "Prague": "CZ", "Zagreb": "HR", "Ljubljana": "SI", "Bucharest": "RO", "London": "GB", "Paris": "FR",
          "Amsterdam": "NL", "Rome": "IT", "Madrid": "ES", "Warsaw": "PL"}


_CMDLINE = "/boot/firmware/cmdline.txt"


def _regdom():
    _, reg = run("iw", "reg", "get")
    m = re.search(r"country ([A-Z]{2})", reg or "")
    return m.group(1) if m else ""


def _cmdline_cc():
    try:
        m = re.search(r"cfg80211\.ieee80211_regdom=([A-Z]{2})", open(_CMDLINE).read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def wifi_country():
    """Without a Wi-Fi country the chip stays in 'world' mode (channels 12-13 and many 5 GHz channels off).
    The Raspberry Pi's Wi-Fi chip only takes the country at boot (cmdline.txt), so it is written there too.
    -> True when the boot setting had to be added (a restart makes it work)."""
    if DEMO:
        return False
    cc = _cmdline_cc()
    if cc and re.fullmatch(r"(?!00)[A-Z]{2}", _regdom() or ""):
        return False
    if not cc:
        cc = "DE"
        try:
            tz = os.path.realpath("/etc/localtime").split("zoneinfo/")[-1]
            cc = _TZ_CC.get(tz.split("/")[-1], "DE")
        except Exception:
            pass
    added = not _cmdline_cc()
    run("raspi-config", "nonint", "do_wifi_country", cc, timeout=30)
    run("iw", "reg", "set", cc)
    if not _cmdline_cc():                  # older raspi-config: write it ourselves
        try:
            t = open(_CMDLINE).read().strip()
            if t:
                write_safe(_CMDLINE, t + f" cfg80211.ieee80211_regdom={cc}\n")
        except OSError as e:
            wlog(f"cmdline.txt: {e}")
    wlog(f"wifi country set to {cc} (boot setting {'added' if added else 'already there'}), now {_regdom() or '?'}")
    return added and bool(_cmdline_cc())


def hotspot_start():
    if DEMO or not wifi_on():
        return
    run("rfkill", "unblock", "wifi")
    run("nmcli", "connection", "delete", HOTSPOT_CON)
    # built by hand instead of "nmcli device wifi hotspot": the Pi's Wi-Fi chip cannot do protected
    # management frames (PMF) or WPA3 as an access point, and newer NetworkManager turns those on by default,
    # so phones saw the setup network but could not join it.
    run("nmcli", "connection", "add", "type", "wifi", "ifname", "wlan0", "con-name", HOTSPOT_CON,
        "ssid", hotspot_ssid(), "autoconnect", "no",
        "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg", "802-11-wireless.channel", "6",
        "802-11-wireless.powersave", "2",
        "wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", HOTSPOT_PASS, "wifi-sec.proto", "rsn",
        "wifi-sec.pairwise", "ccmp", "wifi-sec.group", "ccmp", "wifi-sec.pmf", "1",
        "ipv4.method", "shared", "ipv4.addresses", "10.42.0.1/24", "ipv6.method", "disabled", timeout=30)
    code, out = run("nmcli", "--wait", "30", "connection", "up", HOTSPOT_CON, timeout=40)
    wlog(f"setup hotspot '{hotspot_ssid()}': {'on' if not code else 'FAILED ' + (out or '').strip()[-150:]}")
    if code:                               # fall back to NetworkManager's own hotspot
        run("nmcli", "connection", "delete", HOTSPOT_CON)
        code, out = run("nmcli", "device", "wifi", "hotspot", "ifname", "wlan0", "con-name", HOTSPOT_CON,
                        "ssid", hotspot_ssid(), "password", HOTSPOT_PASS, timeout=30)
        run("nmcli", "connection", "modify", HOTSPOT_CON, "connection.autoconnect", "no")
        wlog(f"fallback hotspot: {'on' if not code else 'FAILED ' + (out or '').strip()[-150:]}")


def hotspot_stop(reset=False):
    if DEMO:
        return
    run("nmcli", "connection", "down", HOTSPOT_CON)
    run("nmcli", "connection", "delete", HOTSPOT_CON)
    if reset:
        _wlan_reset()


def _wlan_reset(driver=False):
    """after the setup hotspot (access-point mode) the Pi's Wi-Fi chip sometimes fails the WPA handshake
    with a router (NetworkManager then reports "secrets required" although the password is right).
    Restart the interface – or, harder, reload the Wi-Fi driver – and switch power saving off."""
    if driver:
        wlog("reloading the Wi-Fi driver")
        run("modprobe", "-r", "brcmfmac_wcc", timeout=20)
        run("modprobe", "-r", "brcmfmac", timeout=20)
        time.sleep(2)
        run("modprobe", "brcmfmac", timeout=20)
        for _ in range(20):
            if os.path.exists("/sys/class/net/wlan0"):
                break
            time.sleep(1)
        time.sleep(3)
        run("nmcli", "radio", "wifi", "on", timeout=20)
    else:
        run("ip", "link", "set", "wlan0", "down")
        time.sleep(1)
        run("ip", "link", "set", "wlan0", "up")
    run("iw", "dev", "wlan0", "set", "power_save", "off")
    time.sleep(3)


def _why():
    """The real reason of a failed join, from the Wi-Fi system log (handshake timeout, wrong key, …)."""
    _, out = run("journalctl", "-u", "NetworkManager", "-u", "wpa_supplicant", "--since", "-100s", "--no-pager", "-o", "cat",
                 timeout=15)
    keep = [l.strip()[-160:] for l in (out or "").splitlines()
            if re.search(r"(?i)reason|handshake|4-way|wrong_key|auth|assoc|disconnect|timeout|ssid-temp-disabled|no-secrets", l)]
    for l in keep[-8:]:
        wlog("  log: " + l)


def wifi_qr_svg():
    """QR code (SVG) to join the setup hotspot."""
    text = f"WIFI:T:WPA;S:{hotspot_ssid()};P:{HOTSPOT_PASS};;"
    code, out = run("qrencode", "-t", "SVG", "-m", "1", "-o", "-", text)
    return out if code == 0 and out else None


_ipw = {"on": False}


def ensure_network(wait=40):
    """First boot / no network: open the setup hotspot so a phone can configure Wi-Fi."""
    if DEMO:
        return
    if not _ipw["on"]:
        _ipw["on"] = True
        threading.Thread(target=keep_running, args=(_ip_watch,), daemon=True).start()
        threading.Thread(target=upnp_heal, daemon=True).start()
    if not wifi_on():                      # switched off in Settings -> Wi-Fi
        run("nmcli", "radio", "wifi", "off", timeout=20)
        return
    run("rfkill", "unblock", "wifi")
    run("nmcli", "radio", "wifi", "on", timeout=20)
    if wifi_country():
        flag = os.path.join(os.environ.get("UW_DATA", "/var/lib/uwaudio"), "regdom-reboot")
        if not os.path.exists(flag) and not wifi_status().get("connected"):
            open(flag, "w").close()
            wlog("first start: restarting once so the Wi-Fi chip uses the country setting")
            run("sync")
            run("systemctl", "reboot")
            return
    t0 = time.time()
    while time.time() - t0 < wait:
        st = wifi_status()
        if st["connected"]:
            if st.get("ethernet"):
                time.sleep(15)                               # an old hotspot profile may come up a bit later
                if wifi_status().get("hotspot"):
                    hotspot_stop()                           # cable works: free the Wi-Fi chip for normal use
            return
        time.sleep(4)
    wlog("no network after start: setup hotspot on")
    hotspot_start()
    threading.Thread(target=keep_running, args=(_cable_watch,), daemon=True).start()


def _airplay_check():
    """AirPlay started before there was a network (the very first start, a slow router) announces itself with the address
    000000000000, and no iPhone can use it: start it again. Its timing helper must run too."""
    if DEMO or (CFG.get("services") or {}).get("airplay") is False or not _svc_lock.acquire(blocking=False):
        return
    try:
        bad = False
        if ap2_active():
            if run("systemctl", "is-active", "--quiet", "nqptp", timeout=8)[0]:
                run("systemctl", "enable", "--now", "nqptp", timeout=20)
                bad = True
            _, log = run("journalctl", "-u", "shairport-sync", "-b", "-n", "400", "--no-pager", "-o", "cat", timeout=15)
            ids = re.findall(r"service '([0-9A-Fa-f]{12})@", log or "")
            bad = bad or bool(ids) and set(ids[-1]) == {"0"}
        if run("systemctl", "is-active", "--quiet", "shairport-sync", timeout=8)[0]:
            bad = True
        if bad:
            wlog("AirPlay was not ready: starting it again")
            run("systemctl", "enable", "shairport-sync", timeout=20)
            run("systemctl", "restart", "shairport-sync", timeout=30)
    finally:
        _svc_lock.release()


def _ip_watch():
    """the UPnP player (upmpdcli – Tidal / Qobuz from mConnect) only announces itself on the address it
    had when it started. When the address changes (cable plugged in, Wi-Fi joined after the setup, new address
    from the router) mConnect could not find the player any more: restart it then."""
    last, n = None, 0
    while True:
        _, out = run("hostname", "-I", timeout=5)
        ips = tuple(sorted(a for a in (out or "").split() if "." in a and not a.startswith("10.42.")))
        dev = upnp_iface()
        if ips and dev and CFG["services"].get("upnp", True) and shutil.which("upmpdcli"):
            if _upnp_conf_iface() != dev or (last is not None and ips != last):
                wlog(f"network {list(last or ())} -> {list(ips)} on {dev}: restarting the UPnP player there")
                _upnp_set_iface(dev)
                time.sleep(2)
                run("systemctl", "restart", "upmpdcli", timeout=30)
        n = 0 if ips != last else n + 1
        if ips and (n in (1, 4) or n and n % 30 == 0):       # 10 and 40 s after a new address, then every 5 minutes
            _airplay_check()
        last = ips
        time.sleep(10)


def upnp_heal():
    """the Tidal / Qobuz (UPnP) player must really run when it is switched on: install it when it is
    missing (an image or update without internet at that moment), write its settings and start it."""
    if DEMO or not CFG["services"].get("upnp", True):
        return
    for _ in range(60):                                       # wait (up to 10 min) for the network
        _, out = run("hostname", "-I", timeout=5)
        if any("." in a and not a.startswith("10.42.") for a in (out or "").split()):
            break
        time.sleep(10)
    if not shutil.which("upmpdcli"):
        wlog("UPnP player (upmpdcli) missing: installing it")
        env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
        # upmpdcli is not in the Raspberry Pi OS / Debian 13 repositories: add its author's repository
        if run("apt-cache", "show", "upmpdcli", timeout=60)[0]:
            _upnp_repo()
        for args in (["apt-get", "-o", "Acquire::ForceIPv4=true", "update"],
                     ["apt-get", "-o", "Acquire::ForceIPv4=true", "install", "-y", "--no-install-recommends", "upmpdcli"]):
            try:
                r = subprocess.run(args, capture_output=True, text=True, timeout=900, env=env)
                if r.returncode:
                    wlog(f"{' '.join(args[-2:])}: {(r.stderr or r.stdout).strip()[-200:]}")
            except Exception as e:
                wlog(f"apt: {e}")
        if not shutil.which("upmpdcli"):
            wlog("UPnP player could not be installed")
            return
        try:
            os.makedirs("/etc/systemd/system/upmpdcli.service.d", exist_ok=True)
            with open("/etc/systemd/system/upmpdcli.service.d/uwaudio.conf", "w") as fh:
                fh.write("[Unit]\nAfter=mpd.service network-online.target\nWants=network-online.target\n"
                         "[Service]\nRestart=on-failure\nRestartSec=3\n")
        except OSError:
            pass
    try:
        empty = not open("/etc/upmpdcli.conf").read().strip() or "friendlyname" not in open("/etc/upmpdcli.conf").read()
    except OSError:
        empty = True
    try:
        if re.search(r"^ownqueue\s*=\s*0", open("/etc/upmpdcli.conf").read(), re.M):
            empty = True                                         # old setting – write the new one
    except OSError:
        pass
    if empty:
        wlog("UPnP player settings missing or old: writing them")
        write_player_configs()
    code, _ = run("systemctl", "is-active", "--quiet", "upmpdcli")
    if code:
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", "--now", "upmpdcli", timeout=40)
        code, _ = run("systemctl", "is-active", "--quiet", "upmpdcli")
        wlog("UPnP player " + ("started" if not code else "did NOT start – see /api/diag"))


def _upnp_repo():
    """The upmpdcli author's own apt repository (lesbonscomptes.com) with its signing key."""
    codename = "trixie"
    try:
        m = re.search(r"VERSION_CODENAME=(\w+)", open("/etc/os-release").read())
        codename = m.group(1) if m else codename
    except OSError:
        pass
    key, src = "/usr/share/keyrings/lesbonscomptes.gpg", "/etc/apt/sources.list.d/upmpdcli.sources"
    c1, _ = run("curl", "-fsSL", "-m", "60", "-o", key, "https://www.lesbonscomptes.com/pages/lesbonscomptes.gpg", timeout=70)
    c2, _ = run("curl", "-fsSL", "-m", "60", "-o", src,
                f"https://www.lesbonscomptes.com/upmpdcli/pages/upmpdcli-r{codename}.sources", timeout=70)
    wlog(f"UPnP repository added for {codename}: key {'ok' if not c1 else 'FAILED'}, list {'ok' if not c2 else 'FAILED'}")


def upnp_iface():
    """The network interface the router is reached through (eth0 on a cable, else wlan0)."""
    _, out = run("ip", "-4", "route", "show", "default", timeout=5)
    devs = re.findall(r"dev (\S+)", out or "")
    devs = [d for d in devs if d != "lo"]
    return "eth0" if "eth0" in devs else (devs[0] if devs else "")


def _upnp_conf_iface():
    try:
        m = re.search(r"^upnpiface\s*=\s*(\S+)", open("/etc/upmpdcli.conf").read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def _upnp_set_iface(dev):
    """tie the UPnP player to the interface that really reaches the home network – with a cable and
    Wi-Fi (or the old setup hotspot) it could pick the wrong one and phones never saw it."""
    try:
        t = open("/etc/upmpdcli.conf").read()
        t = re.sub(r"^upnpiface\s*=.*\n?", "", t, flags=re.M)
        with open("/etc/upmpdcli.conf", "w") as fh:
            fh.write(t.rstrip("\n") + f"\nupnpiface = {dev}\n")
    except OSError as e:
        wlog(f"upmpdcli.conf: {e}")


def diag_text():
    """a short health report for finding faults from a computer (no SSH on shared images)."""
    out = []
    for title, cmd in (("version", ["cat", "/opt/uwaudio/VERSION"]), ("uptime", ["uptime"]),
                       ("addresses", ["ip", "-br", "-4", "addr"]), ("routes", ["ip", "-4", "route"]),
                       ("bluetooth tap", ["sh", "-c", "cat /etc/systemd/system/bluealsa-aplay.service.d/*.conf; p=$(pidof bluealsa-aplay) && grep -c bttap /proc/$p/maps; journalctl -u bluealsa-aplay -n 8 --no-pager -o cat"]),
                       ("services", ["systemctl", "is-active", "mpd", "upmpdcli", "shairport-sync", "bluealsa-aplay", "avahi-daemon"]),
                       ("upmpdcli", ["sh", "-c", "command -v upmpdcli; systemctl is-enabled upmpdcli 2>&1; dpkg -s upmpdcli 2>&1 | grep -E '^(Status|Version)'"]),
                       ("upmpdcli.conf", ["cat", "/etc/upmpdcli.conf"]),
                       ("update log", ["sh", "-c", "grep -iE 'upmpdcli|tidal|!!' /var/log/uwaudio-update.log | tail -8"]),
                       ("upmpdcli log", ["journalctl", "-u", "upmpdcli", "-n", "30", "--no-pager", "-o", "cat"]),
                       ("power", ["vcgencmd", "get_throttled"]),
                       ("radio log", ["sh", "-c", "tail -40 /var/lib/uwaudio/radio-log.txt 2>/dev/null"]),
                       ("mpd status", ["python3", "-c", "import socket;s=socket.create_connection(('127.0.0.1',6600),3);s.recv(99);s.sendall(b'status\\ncurrentsong\\nclose\\n');import time;time.sleep(.5);print(s.recv(9999).decode())"]),
                       ("mpd log", ["journalctl", "-u", "mpd", "-n", "40", "--no-pager", "-o", "short-iso"]),
                       ("network now", ["sh", "-c", "nmcli -t -f DEVICE,STATE,CONNECTION device; iw dev wlan0 link 2>/dev/null | grep -E 'signal|tx bitrate'"]),
                       ("cpu", ["sh", "-c", "vcgencmd measure_temp; top -bn1 | head -15"]),
                       # touch screen problems – what the Pi sees attached, and what the kiosk said
                       ("model", ["sh", "-c", "tr -d '\\0' < /proc/device-tree/model; echo"]),
                       ("screens", ["sh", "-c", "for d in /sys/class/drm/card*-*; do echo \"$(basename $d): $(cat $d/status 2>/dev/null) $(head -1 $d/modes 2>/dev/null)\"; done"]),
                       ("usb", ["sh", "-c", "lsusb 2>/dev/null || ls /sys/bus/usb/devices"]),
                       # USB disks / sound cards that do not show up – power limit, over-current, resets
                       ("usb power", ["sh", "-c", "vcgencmd get_config usb_max_current_enable; vcgencmd pmic_read_adc EXT5V_V 2>/dev/null; grep -n usb_max_current /boot/firmware/config.txt 2>/dev/null; lsusb -t 2>/dev/null"]),
                       ("usb kernel", ["sh", "-c", "dmesg 2>/dev/null | grep -iE 'usb|xhci|over-current|overcurrent|sd[a-z]|scsi|uas|current|under-voltage|undervolt' | grep -viE 'usbcore: registered|hid-generic' | tail -60"]),
                       ("disks", ["sh", "-c", "lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT 2>/dev/null; grep -E '/media|/mnt' /proc/mounts"]),
                       ("input devices", ["sh", "-c", "grep -E '^(N|H|B: EV|B: ABS)' /proc/bus/input/devices"]),
                       ("touch rules", ["sh", "-c", "ls /etc/udev/rules.d/; cat /etc/udev/rules.d/*touch* 2>/dev/null"]),
                       ("kiosk log", ["journalctl", "-u", "uwaudio-kiosk", "-n", "30", "--no-pager", "-o", "cat"]),
                       # sound card problems – what the boot asked for and what the kernel did with it
                       ("boot audio", ["sh", "-c", "grep -nE 'dtoverlay|dtparam|uwaudio' /boot/firmware/config.txt 2>/dev/null || grep -nE 'dtoverlay|dtparam' /boot/config.txt"]),
                       ("hat eeprom", ["sh", "-c", "for f in product vendor; do printf '%s: ' $f; tr -d '\\0' < /proc/device-tree/hat/$f 2>/dev/null; echo; done"]),
                       ("sound cards", ["sh", "-c", "cat /proc/asound/cards; aplay -l 2>&1 | head -20"]),
                       ("kernel audio", ["sh", "-c", "dmesg 2>/dev/null | grep -iE 'merus|ma120|snd|sound|i2s|asoc|pcm51|tas57|overlay|gpio|pinctrl|busy|defer|fail|i2c' | grep -v iommu | tail -60"]),
                       ("i2c devices", ["sh", "-c", "ls /sys/bus/i2c/devices/ 2>/dev/null; for d in /sys/bus/i2c/devices/*/name; do echo \"$d: $(cat $d)\"; done 2>/dev/null"]),
                       ("mpd output", ["sh", "-c", "sed -n '/uwaudio output >>>/,/uwaudio output <<</p' /etc/mpd.conf; sed -n '/uwaudio out >>>/,/uwaudio out <<</p' /etc/asound.conf"]),
                       ("mpd outputs", ["python3", "-c", "import socket,time;s=socket.create_connection(('127.0.0.1',6600),3);s.recv(99);s.sendall(b'outputs\\nstatus\\nclose\\n');time.sleep(.5);print(s.recv(9999).decode())"]),
                       ("pins", ["sh", "-c", "command -v pinctrl >/dev/null && pinctrl get 2-27 2>&1 | head -30"]),
                       ("gpio users", ["sh", "-c", "grep -E 'GPIO(4|5|6|7|8|26)[ )]|gpio-(57[0-9]|58[0-9])' /sys/kernel/debug/gpio 2>/dev/null | head -20; command -v gpioinfo >/dev/null && gpioinfo 2>/dev/null | grep -E '\"GPIO(4|5|6|7|8|26)\"' | head -12"]),
                       ("merus overlay", ["sh", "-c", "f=/boot/firmware/overlays/merus-amp.dtbo; [ -e $f ] || f=/boot/overlays/merus-amp.dtbo; command -v dtc >/dev/null && dtc -q -I dtb -O dts $f 2>&1 | head -120 || echo 'no dtc'"]),
                       ("kernel", ["uname", "-a"]),
                       ("eq", ["sh", "-c", "ls -l /usr/local/bin/camilladsp 2>&1; systemctl is-active uwaudio-dsp; journalctl -u uwaudio-dsp -n 25 --no-pager -o cat 2>&1 | tail -25; head -12 /var/lib/uwaudio/dsp.yml 2>/dev/null"]),
                       ("asound.conf", ["sh", "-c", "cat -n /etc/asound.conf 2>&1 | head -60; echo; echo '-- broken copy:'; cat -n /var/lib/uwaudio/asound.conf.broken 2>/dev/null | head -40"]),
                       ("i2c scan", ["sh", "-c", "command -v i2cdetect >/dev/null && i2cdetect -y 1 2>&1 | head -12"]),
                       ("mixers", ["sh", "-c", "for c in $(seq 0 9); do [ -e /proc/asound/card$c ] && echo \"card $c:\" && amixer -c $c scontrols 2>&1 | head -12; done"]),
                       # the values too – the DAC/amplifier's own volumes, limiter, error flags
                       ("playing now (hw_params)", ["sh", "-c", "for f in /proc/asound/card*/pcm*p/sub0/hw_params; do echo \"$f:\"; cat $f; done"]),
                       ("mixer values", ["sh", "-c", "for c in $(seq 0 9); do [ -e /proc/asound/card$c ] && grep -qv -e vc4 -e Loopback /proc/asound/card$c/id && echo \"card $c:\" && amixer -c $c 2>&1 | grep -v -e Capabilities -e 'Playback channels' | head -60; done"]),
                       ("mixer changes", ["sh", "-c", "journalctl -u uwaudio -b --no-pager -o cat 2>&1 | grep -E '^mixer ' | tail -20"])):
        _, o = run(*cmd, timeout=10)
        out.append(f"== {title}\n{(o or '').strip()}")
    return "\n".join(out) + "\n"


def _cable_watch():
    """while the setup hotspot is on, a network cable plugged in later is taken at once (every 3 s):
    the hotspot closes and the player continues on the cable – it used to stay in setup for a long time."""
    while True:
        time.sleep(3)
        _, out = run("nmcli", "-t", "-f", "TYPE,STATE", "device", timeout=6)
        eth = any(l.split(":")[:2] == ["ethernet", "connected"] for l in (out or "").splitlines())
        _wst["t"] = 0                                        # no stale cached status
        if eth:
            st = wifi_status()
            if st.get("hotspot"):
                wlog("network cable connected: setup hotspot off")
                hotspot_stop()
                _wst["t"] = 0
            return
        if not wifi_status().get("hotspot") and wifi_status().get("connected"):
            return                                           # joined a Wi-Fi network meanwhile


# ======================================================================= audio output / DAC
# id -> (label, dtoverlay, note)
DACS = [
    ("auto", "", None, ""),
    ("hifiberry-dac2hd", "HiFiBerry DAC2 HD", "hifiberry-dacplushd", "192 kHz / 24 bit"),
    ("hifiberry-dacplus", "HiFiBerry DAC+ / DAC+ Pro / DAC2 Pro", "hifiberry-dacplus", "192 kHz / 24 bit · hardware volume"),
    ("hifiberry-dac", "HiFiBerry DAC+ Light / DAC+ Zero / MiniAmp", "hifiberry-dac", "No hardware volume"),
    ("hifiberry-digi", "HiFiBerry Digi+ / Digi2", "hifiberry-digi", "S/PDIF out"),
    ("hifiberry-digi-pro", "HiFiBerry Digi+ Pro / Digi2 Pro", "hifiberry-digi-pro", "S/PDIF out · 192 kHz"),
    ("hifiberry-amp", "HiFiBerry Amp+", "hifiberry-amp", "Built-in amplifier"),
    ("hifiberry-amp2", "HiFiBerry Amp2 / Amp4", "hifiberry-dacplus", "Built-in amplifier"),
    ("hifiberry-amp4pro", "HiFiBerry Amp4 Pro", "hifiberry-amp4pro", "Built-in amplifier · hardware volume"),
    ("hifiberry-amp100", "HiFiBerry Amp100", "hifiberry-amp100", "2×60 W (4 Ω, 24 V) · 192 kHz · hardware volume · 12–30 V supply"),
    ("rpi-dacpro", "Raspberry Pi DAC Pro / IQaudio DAC+", "iqaudio-dacplus", "192 kHz / 24 bit · hardware volume"),
    ("rpi-dacplus", "Raspberry Pi DAC+", "iqaudio-dacplus", "hardware volume"),
    ("rpi-digiamp", "Raspberry Pi DigiAMP+ / IQaudio DigiAMP+", "iqaudio-dacplus,unmute_amp", "Built-in amplifier"),
    ("allo-boss", "Allo Boss / Mini Boss", "allo-boss-dac-pcm512x-audio", "192 kHz / 32 bit"),
    ("allo-katana", "Allo Katana", "allo-katana-dac-audio", "384 kHz"),
    ("allo-digione", "Allo DigiOne / DigiOne Signature", "allo-digione", "S/PDIF out"),
    ("justboom-dac", "JustBoom DAC / Amp", "justboom-dac", "hardware volume"),
    ("innomaker-pro", "InnoMaker HiFi DAC Pro (ES9038Q2M)", "allo-katana-dac-audio", "384 kHz / 32 bit · DSD · hardware volume"),
    ("innomaker", "InnoMaker HiFi DAC / PCM5122 HATs", "allo-boss-dac-pcm512x-audio", "Most cheap PCM5122 boards"),
    ("innomaker-amp-pro", "InnoMaker HiFi AMP Pro (MA12070P)", "merus-amp", "2×80 W amplifier · hardware volume · 9–24 V supply"),
    ("innomaker-amp", "InnoMaker HiFi AMP HAT (TAS5713)", "hifiberry-amp", "25 W amplifier · hardware volume"),
    ("generic-i2s", "Generic I²S DAC (PCM5102A)", "hifiberry-dac", "No hardware volume"),
]
DAC_IDS = {d[0]: d for d in DACS}
DAC_S32 = set()                                  # cards that must always get 32-bit samples
# amplifiers whose driver needs GPIO 7/8 (the MA12070P "booster" line on the InnoMaker AMP Pro).
# SPI0 normally keeps both as chip selects (-EBUSY, no sound card); the LED strip needs no chip select,
# so SPI0 is switched to the spi0-0cs overlay while such a card is chosen.
DAC_FREE_CS = {"innomaker-amp-pro"}
# GPIO pins an amplifier HAT drives itself (from its overlay). Nothing else may use them:
# MA12070P on the InnoMaker AMP Pro: enable 14, mute 15, booster 17, error 23.
DAC_PINS = {"innomaker-amp-pro": {14, 15, 17, 23}, "hifiberry-amp100": {4, 17}}   # Amp100: mute GPIO 4, reset GPIO 17
# cards that only take up to 48 kHz (the MA12070P) – the equalizer then runs at 48 kHz instead of 96 kHz
DAC_MAXRATE = {"innomaker-amp-pro": 48000}


def steady_on():
    """"pop-free mode": the sound card is kept running at 48 kHz all the time (silence when nothing plays),
    so the amplifier never mutes / unmutes between songs, sources or sample rates. On by default for amplifier HATs."""
    a = CFG.get("audio") or {}
    v = a.get("steady")
    if v is None:
        v = a.get("type") == "hat" and a.get("dac") in DAC_MAXRATE
    return bool(v) and not DEMO


def steady_fmt():
    return (CFG.get("audio") or {}).get("steady_fmt") or "S32_LE"


def dsp_rate():
    a = CFG.get("audio") or {}
    return DAC_MAXRATE.get(a.get("dac"), 96000) if a.get("type") == "hat" else 96000


def amp_pins():
    a = CFG.get("audio") or {}
    return DAC_PINS.get(a.get("dac"), set()) if a.get("type") == "hat" else set()
_CS_MARK = "  # uwaudio: spi0-0cs for the amplifier"
MARK_A, MARK_B = "# >>> uwaudio dac >>>", "# <<< uwaudio dac <<<"


def alsa_cards():
    if DEMO:
        return [{"index": 0, "id": "sndrpihifiberry", "name": "snd_rpi_hifiberry_dacplushd", "kind": "hat"},
                {"index": 1, "id": "vc4hdmi0", "name": "vc4-hdmi-0", "kind": "hdmi"}]
    cards = []
    try:
        with open("/proc/asound/cards") as f:
            txt = f.read()
    except OSError:
        return cards
    for m in re.finditer(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*(\S+)\s+-\s+(.+)$", txt, re.M):
        idx, cid, drv, name = int(m.group(1)), m.group(2), m.group(3), m.group(4).strip()
        if drv == "Loopback" or cid == "Loopback":        # the equalizer's virtual card is no output: "Automatic" took it, and nothing was heard
            continue
        low = (cid + " " + drv + " " + name).lower()
        kind = "usb" if "usb" in low else "hdmi" if "hdmi" in low else "analog" if "headphones" in low or "bcm2835" in low else "hat"
        cards.append({"index": idx, "id": cid, "name": name, "kind": kind})
    return cards


def hat_eeprom():
    try:
        with open("/proc/device-tree/hat/product") as f:
            return f.read().strip("\x00\n ")
    except OSError:
        return None


def audio_status():
    cards = alsa_cards()
    a = CFG["audio"]
    want = a.get("type", "auto")
    card = pick_card(cards, want)
    return {"config": a, "cards": cards, "card": card, "hat": hat_eeprom() or (card or {}).get("name"),
            "dacs": [{"id": d[0], "name": d[1], "note": d[3]} for d in DACS if d[0] != "auto"],      # chosen by hand only; "auto" = nothing chosen yet
            "mixer": mixer_control(card["index"]) if card else None, "steady": steady_on(),
            "steady_default": [d for d in DAC_MAXRATE]}


def pick_card(cards, want="auto"):
    order = {"hat": ["hat"], "usb": ["usb"], "hdmi": ["hdmi"],
             "auto": ["usb", "hat", "hdmi", "analog"]}.get(want, ["hat", "usb", "hdmi", "analog"])
    for kind in order:
        for c in cards:
            if c["kind"] == kind:
                return c
    return cards[0] if cards else None


def mixer_control(card_index):
    if DEMO:
        return "Digital"
    _, out = run("amixer", "-c", str(card_index), "scontrols")
    names = re.findall(r"'([^']+)'", out)
    for pref in ("Digital", "Master", "PCM", "Speaker", "Headphone"):
        if pref in names:
            return pref
    return names[0] if names else None


def balance_mixer():
    """Both channels the same and nothing muted on the DAC's own volume controls.
    With software volume they go to 100 % (the player does the volume); with hardware volume the
    right channel follows the louder one. A DAC that wakes up with one channel down plays one speaker."""
    if DEMO:
        return
    dev, idx = alsa_device()
    if idx is None:
        return
    soft = CFG["audio"].get("volume") != "hardware"
    hw_mixer = None if soft else mixer_control(idx)
    _, out = run("amixer", "-c", str(idx), "scontrols")
    for name in re.findall(r"'([^']+)'", out):
        # an amplifier chip also has limiter, protection and error controls (MA12070P: "D.Lim thresh",
        # "F.Limiter Enable", "I.Err …"). Those are not volumes: leave them alone, and keep the limiter off –
        # turned on (as before) it squeezed the InnoMaker AMP Pro down to a whisper
        if re.search(r"lim|err|attck|rls|thresh|boost", name, re.I):
            if re.search(r"limiter enable", name, re.I):
                _, info = run("amixer", "-c", str(idx), "sget", name)
                if "[on]" in info:
                    print("mixer", name, "-> off", flush=True)
                    run("amixer", "-c", str(idx), "sset", name, "off")
                elif re.search(r"Item0: 'Enabled'", info):          # the MA12070P names it 'Enabled' / 'Bypassed'
                    print("mixer", name, "-> Bypassed", flush=True)
                    run("amixer", "-c", str(idx), "sset", name, "Bypassed")
            continue
        # switches that change the sound are no mutes. "Everything that is off -> on" used to turn on the DAC2 HD's
        # "Invert Output" (polarity) and "Rolloff Filter" (slow filter), and "Deemphasis" (less treble) on PCM5122 boards.
        # The chip's normal setting is off for all three.
        if re.search(r"invert|roll.?off|de-?emph", name, re.I):
            _, info = run("amixer", "-c", str(idx), "sget", name)
            if "[on]" in info:
                print("mixer", name, "-> off", flush=True)
                run("amixer", "-c", str(idx), "sset", name, "off")
            continue
        if re.search(r"\bdop\b|\bdsd\b|filter|phase", name, re.I):
            continue
        _, info = run("amixer", "-c", str(idx), "sget", name)
        # the MA12070P driver shows its volumes as "capture" controls – they are the amplifier's volumes all the same
        if not any(k in info for k in ("pvolume", "pswitch", "cvolume", "Capture channels")):
            continue
        dbs = [float(x) for x in re.findall(r"\[(-?\d+(?:\.\d+)?)dB\]", info)]
        if dbs and (soft or name != hw_mixer):
            # a volume with a dB scale: 0 dB is "unchanged" – 100 % can be +24 dB (clipping) on amplifier chips
            if any(abs(d) > 0.01 for d in dbs) or "[off]" in info:
                print("mixer", name, dbs, "-> 0dB", flush=True)
                run("amixer", "-c", str(idx), "sset", name, "0dB", *(["unmute"] if "switch" in info else []))
            continue
        vals = [int(x) for x in re.findall(r"\[(\d+)%\]", info)]
        if not vals:
            if "[off]" in info:
                run("amixer", "-c", str(idx), "sset", name, "on")
            continue
        target = 100 if soft else max(vals)
        if (soft and min(vals) < 100) or len(set(vals)) > 1 or "[off]" in info:
            print("mixer", name, vals, "->", target)
            run("amixer", "-c", str(idx), "sset", name, f"{target}%", "unmute")


def write_dac_overlay(dac_id):
    """Put the chosen overlay into config.txt (between our markers). Needs a restart."""
    if DEMO:
        return
    d = DAC_IDS.get(dac_id)
    with open(BOOT_CFG, encoding="utf-8") as f:
        txt = f.read()
    txt = re.sub(re.escape(MARK_A) + r".*?" + re.escape(MARK_B) + r"\n?", "", txt, flags=re.S)
    block = [MARK_A]
    # give GPIO 7/8 back to the amplifier (or the chip selects back to SPI0 when another card is chosen)
    txt = re.sub(r"^#(dtparam=spi=on)" + re.escape(_CS_MARK) + r"\s*$", r"\1", txt, flags=re.M)
    if d and d[0] in DAC_FREE_CS:
        txt = re.sub(r"^(dtparam=spi=on)\s*$", r"#\1" + _CS_MARK, txt, flags=re.M)
        block.append("dtoverlay=spi0-1cs,cs0_pin=26")   # spi0-0cs still held GPIO 8 on the Pi 5; the chip select goes to the free GPIO 26
    if d and d[2]:
        block += ["dtparam=audio=off", "dtoverlay=" + d[2]]
        txt = re.sub(r"^dtparam=audio=on\s*$", "#dtparam=audio=on", txt, flags=re.M)
    block.append(MARK_B)
    txt = txt.rstrip("\n") + "\n\n" + "\n".join(block) + "\n"
    write_safe(BOOT_CFG, txt)


def apply_audio(patch, restart_needed_cb=None):
    """Save audio settings, rewrite player configs. Returns {'restart': bool}."""
    old = dict(CFG["audio"])
    update_config({"audio": patch})
    a = CFG["audio"]
    restart = False
    type_changed = a.get("type") != old.get("type")
    dac_changed = a.get("type") == "hat" and a.get("dac") != old.get("dac")
    if type_changed or dac_changed:
        overlay_before = old.get("type") == "hat" and old.get("dac") not in (None, "auto")
        overlay_now = a.get("type") == "hat" and a.get("dac") not in (None, "auto")
        write_dac_overlay(a.get("dac") if overlay_now else None)
        restart = overlay_before or overlay_now
        # the encoder and the front LED step off (or back onto) the pins an amplifier HAT uses
        try:
            import encoder as ENC, ambilight as AMB
            ENC.write_overlay(ENC.cfg())
            AMB.set_front(AMB.cfg().get("front", True))
        except Exception as e:                      # never block the sound card change
            print("pin update:", e)
    write_player_configs()
    balance_mixer()
    return {"restart": restart}


def alsa_device():
    card = pick_card(alsa_cards(), CFG["audio"].get("type", "auto"))
    # by name, so the device stays right if card numbers move after a restart
    return (f"hw:CARD={card['id']},DEV=0", card["index"]) if card else ("default", None)


def sync_audio():
    """At start-up: if the DAC/card changed since the configs were written (e.g. after picking a
    new DAC and restarting), write them again so every player uses the right output."""
    if DEMO:
        return
    dev = play_device()
    try:
        with open("/etc/mpd.conf", encoding="utf-8") as f:
            txt = f.read()
        ok = f'device "{dev}"' in txt
        # once after the update: the volume for DSD files
        if ok and 'mixer_type "software"' in txt and 'filters "uwpcm"' not in txt and dsd_volume_lines(True)[1]:
            ok = False
    except OSError:
        ok = False
    if not ok:
        print("audio output changed ->", dev)
        write_player_configs()
    balance_mixer()


def eq_on():
    e = CFG.get("eq") or {}
    return bool(e.get("enabled")) and os.path.exists("/usr/local/bin/camilladsp")


def play_device():
    """Every player sends its sound to "uwout"; that name points at the DAC, or at the equalizer when it is on.
    Switching it needs no player restart, so the music keeps playing."""
    return "uwout" if not DEMO else alsa_device()[0]


def asound_ok(path="/etc/asound.conf"):
    """does ALSA accept the file? (asks libasound itself – a broken file silences every player)"""
    try:
        import ctypes
        lib = ctypes.CDLL("libasound.so.2")
        top, inp = ctypes.c_void_p(), ctypes.c_void_p()
        if lib.snd_config_top(ctypes.byref(top)) < 0:
            return True
        if lib.snd_input_stdio_open(ctypes.byref(inp), path.encode(), b"r") < 0:
            return True                                   # no file: nothing to repair
        r = lib.snd_config_load(top, inp)
        lib.snd_input_close(inp)
        lib.snd_config_delete(top)
        return r >= 0
    except Exception:
        return True


def asound_heal():
    """if /etc/asound.conf does not parse, keep only our own block (written fresh) and drop the rest."""
    if DEMO or asound_ok():
        return False
    try:
        bad = open("/etc/asound.conf").read()
        open(os.path.join(os.environ.get("UW_DATA", "/var/lib/uwaudio"), "asound.conf.broken"), "w").write(bad)       # kept for the diagnostics
    except OSError:
        pass
    _write_file("/etc/asound.conf", "")
    write_uwout()
    for unit in ("mpd", "uwaudio-dsp", "shairport-sync", "bluealsa-aplay"):
        run("systemctl", "try-restart", unit, timeout=20)
    print("asound.conf was broken – rewritten")
    return True


_KEEP = {"p": None, "fails": 0}


def steady_keeper():
    """keeps the pop-free dmix open with digital silence. Restarts it if it stops; if the card refuses
    32-bit, falls back to 24 and then 16 bit (rewriting the ALSA config)."""
    while True:
        want = steady_on() and not eq_on()
        p = _KEEP["p"]
        if not want:
            if p and p.poll() is None:
                p.terminate()
            _KEEP["p"] = None
        elif p is None or p.poll() is not None:
            if p is not None and p.returncode not in (0, -15):
                _KEEP["fails"] += 1
                if _KEEP["fails"] >= 3:                  # the card does not take this format – try the next one
                    order = ["S32_LE", "S24_LE", "S16_LE"]
                    nxt = order[(order.index(steady_fmt()) + 1) % 3] if steady_fmt() in order else "S16_LE"
                    update_config({"audio": {"steady_fmt": nxt}})
                    write_uwout()
                    _KEEP["fails"] = 0
            try:
                _KEEP["p"] = subprocess.Popen(["aplay", "-q", "-D", "uwmix", "-t", "raw", "-f", steady_fmt(),
                                               "-r", "48000", "-c", "2", "/dev/zero"],
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        time.sleep(5)


def tap_players_sync():
    """after an update – the AirPlay / Bluetooth buffer must match the spectrum-tap setting."""
    asound_heal()
    try:
        has = "buffer_size = 12288" in open("/etc/shairport-sync.conf").read()
    except OSError:
        return
    try:
        bt = "--pcm=uwbt" in open("/etc/systemd/system/bluealsa-aplay.service.d/uwaudio.conf").read()
    except OSError:
        bt = vis_tap_on()
    if has != vis_tap_on() or bt != vis_tap_on():   # Bluetooth's own tap-free output too
        write_player_configs()


def bt_tap_sync():
    """spectrum and VU meters with Bluetooth: tools/bttap-*.so is loaded into bluealsa-aplay and sends a copy
    of the sound (the sound itself is not touched). A system it does not fit just plays on without it."""
    if DEMO:
        return
    so = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", f"bttap-{os.uname().machine}.so")
    path = "/etc/systemd/system/bluealsa-aplay.service.d/uwaudio-tap.conf"
    want = f"[Service]\nEnvironment=LD_PRELOAD={so}\n" if os.path.exists(so) else ""
    try:
        have = open(path).read()
    except OSError:
        have = ""
    if have == want:
        return
    if want:
        _write_file(path, want)
    else:
        os.remove(path)
    run("systemctl", "daemon-reload")
    run("systemctl", "try-restart", "bluealsa-aplay", timeout=20)


def vis_tap_on():
    """"spectrum from every source": a copy of whatever goes to "uwout" is handed to the spectrum."""
    return (CFG.get("display") or {}).get("vis_tap") == "all"


def write_uwout(eq=None):
    """ALSA device "uwout": straight to the DAC (untouched, bit-perfect) or, with the equalizer on, any format
    and rate in -> 96 kHz / 32 bit to the loopback CamillaDSP listens on.
    With the spectrum tap on, ALSA's "file" plugin sits in front and gives tools/vistap.py a copy of the sound
    (it passes the data through unchanged, so the DAC still gets exactly what the player sends)."""
    eq = eq_on() if eq is None else eq
    dev, _ = alsa_device()
    tap = vis_tap_on() and not DEMO
    helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "vistap.py")
    tapdef = lambda name, slave: (f'pcm.{name} {{\n    type file\n    slave.pcm "{slave}"\n'
                                  f'    file "|exec /usr/bin/python3 -I -S {os.path.normpath(helper)}"\n    format "raw"\n}}\n')
    if eq:
        conv = '    rate_converter "speexrate_medium"\n' if glob.glob("/usr/lib/*/alsa-lib/libasound_module_rate_speexrate*.so") else ""
        # dmix in front of the loopback: two players (say AirPlay waking up while the radio plays) never get "device busy"
        body = ('pcm.uwmix {\n    type dmix\n    ipc_key 52817\n    ipc_perm 0666\n'
                f'    slave {{ pcm "hw:Loopback,0,0"; rate {dsp_rate()}; format S32_LE; channels 2; period_size 1024; buffer_size 8192; }}\n}}\n'
                + (tapdef("uwtap", "uwmix") if tap else "")
                + 'pcm.uwout {\n    type plug\n' + conv + f'    slave.pcm "{"uwtap" if tap else "uwmix"}"\n}}\n'
                + (f'pcm.uwbt {{\n    type plug\n{conv}    slave.pcm "uwmix"\n}}\n' if tap else ""))
    elif steady_on() and re.match(r"hw:CARD=([^,]+),DEV=(\d+)", dev):
        conv2 = '    rate_converter "speexrate_medium"\n' if glob.glob("/usr/lib/*/alsa-lib/libasound_module_rate_speexrate*.so") else ""
        # pop-free: every player goes into one dmix that never closes (a keeper plays silence into it)
        body = ('pcm.uwmix {\n    type dmix\n    ipc_key 52818\n    ipc_perm 0666\n'
                f'    slave {{ pcm "{dev}"; rate 48000; format {steady_fmt()}; channels 2; period_size 1024; buffer_size 8192; }}\n}}\n'
                + (tapdef("uwtap", "uwmix") if tap else "")
                + 'pcm.uwout {\n    type plug\n' + conv2 + f'    slave.pcm "{"uwtap" if tap else "uwmix"}"\n}}\n'
                + (f'pcm.uwbt {{\n    type plug\n{conv2}    slave.pcm "uwmix"\n}}\n' if tap else ""))
    else:
        m = re.match(r"hw:CARD=([^,]+),DEV=(\d+)", dev)
        a = CFG.get("audio") or {}
        if m and a.get("type") == "hat" and (a.get("dac") in DAC_S32 or a.get("dac") in DAC_MAXRATE):
            # amplifier chips run without a driver (MA12070P on the InnoMaker AMP Pro) read 32-bit I²S slots
            # only – 16-bit frames came out as a huge, volume-less noise-like signal. Always 32 bit to these
            # (16/24 -> 32 is exact padding, nothing is lost).
            # a plug in front of the amplifier chip: every rate the driver accepts goes through untouched
            # (bit-perfect), only a rate it refuses is converted – before, such a hi-res file simply did not play
            conv3 = '    rate_converter "speexrate_best"\n' if glob.glob("/usr/lib/*/alsa-lib/libasound_module_rate_speexrate*.so") else ""
            f32 = '        format S32_LE\n' if a.get("dac") in DAC_S32 else ""
            hw = (f'    type plug\n{conv3}    slave {{\n        pcm "hw:CARD={m.group(1)},DEV={m.group(2)}"\n'
                  f'{f32}    }}\n')
        else:
            hw = (f'    type hw\n    card "{m.group(1)}"\n    device {m.group(2)}\n' if m else '    type plug\n    slave.pcm "default"\n')
        body = (f'pcm.uwdac {{\n{hw}}}\n' + tapdef("uwout", "uwdac") + 'pcm.uwbt {\n    type plug\n    slave.pcm "uwdac"\n}\n'
                if tap else f'pcm.uwout {{\n{hw}}}\n')
    _write_between("/etc/asound.conf", "# >>> uwaudio out >>>", "# <<< uwaudio out <<<", body)
    p = globals().get("_KEEP", {}).get("p")
    if p and p.poll() is None:                        # the silence keeper reopens with the new config
        p.terminate()
    if not DEMO and not asound_ok():                  # something else in the file breaks it – start clean
        _write_file("/etc/asound.conf", "# >>> uwaudio out >>>\n" + body + "# <<< uwaudio out <<<\n")
    # an older name
    try:
        txt = open("/etc/asound.conf").read()
        if "# >>> uwaudio dsp >>>" in txt:
            _write_file("/etc/asound.conf", re.sub(r"# >>> uwaudio dsp >>>.*?# <<< uwaudio dsp <<<\n?", "", txt, flags=re.S))
    except OSError:
        pass


_DSDVOL = {"bad": False}


def dsd_volume_lines(soft):
    """MPD's software volume does nothing on DSD (.dsf / .dff) – "TODO: implement this" in its source. A filter
    in front of the volume turns DSD into 32-bit PCM first; everything else passes through it bit for bit.
    Returns (the filter's definition, the line for the audio output); both empty when it is not needed or not possible."""
    if not soft or _DSDVOL["bad"]:
        return "", ""
    mpd = shutil.which("mpd") or "/usr/bin/mpd"
    if "libavfilter" not in run("ldd", mpd)[1]:              # this MPD was built without that filter
        return "", ""
    return ('filter {\n    plugin "ffmpeg"\n    name "uwpcm"\n    graph "anull"\n}\n', '    filters "uwpcm"\n')


def write_player_configs():
    """Point MPD, shairport-sync and bluealsa at the chosen device."""
    if DEMO:
        return
    dev, idx = alsa_device()
    card_dev = dev
    write_uwout()
    dev = play_device()
    a = CFG["audio"]
    mixer = mixer_control(idx) if (idx is not None and a.get("volume") == "hardware") else None
    rate = {"96k": "96000:*:*", "48k": "48000:*:*"}.get(a.get("rate"), None)
    if steady_on() and not eq_on():
        rate = "48000:*:*"                            # MPD's own (good) resampler does the conversion
    mixdev = card_dev.replace(",DEV=0", "")
    # --- MPD
    # "hardware" on a card without its own volume control (e.g. an amplifier HAT run as a plain I²S DAC)
    # used to mean no volume control at all – full volume whatever the slider said. Now it falls back to software.
    soft = a.get("volume") == "software" or (a.get("volume") == "hardware" and not mixer)
    mixer_lines = (f'    mixer_type "hardware"\n    mixer_device "{mixdev}"\n    mixer_control "{mixer}"\n' if mixer
                   else '    mixer_type "software"\n' if soft else '    mixer_type "none"\n')
    fmt = f'    format "{rate}"\n' if rate else ""
    maxrate_down = (a.get("type") == "hat" and a.get("dac") in DAC_MAXRATE and not eq_on())
    # the Pi's driver for the AMP Pro (snd-rpi-simple / merus-amp) refuses everything above 48 kHz
    # ("Unsupported samplerate 96000"), although the MA12070P chip itself could take 192 kHz. MPD now converts
    # hi-res down itself (its good resampler); 44.1 and 48 kHz still go through untouched.
    if maxrate_down and rate == "96000:*:*":
        rate = None
    allowed = ('    allowed_formats "48000:*:* 44100:*:*"\n' if maxrate_down and not rate and DAC_MAXRATE[a["dac"]] <= 48000 else "")
    fdef, fuse = dsd_volume_lines(soft)
    out = (f'{fdef}audio_output {{\n    type "alsa"\n    name "{CFG["device_name"]}"\n    device "{dev}"\n'
           f'{mixer_lines}{fuse}{fmt}{allowed}'
           + ('    buffer_time "150000"\n' if not mixer and soft else "")   # software volume is heard after the buffer: keep it short
           # a card that stops at 48 kHz (AMP Pro) without pop-free mode: let ALSA turn hi-res down
           + f'    auto_resample "no"\n    auto_format "no"\n    auto_channels "no"\n}}\n')
    _write_between("/etc/mpd.conf", "# >>> uwaudio output >>>", "# <<< uwaudio output <<<", out)
    # --- shairport-sync
    name = CFG["device_name"].replace('"', "")
    _write_between("/etc/shairport-sync.conf", "// >>> uwaudio >>>", "// <<< uwaudio <<<",
                   f'general = {{ name = "{name}"; dbus_service_bus = "system"; mpris_service_bus = "system"; }};\n'
                   f'alsa = {{ output_device = "{dev}";'
                   + (f' mixer_control_name = "{mixer}"; mixer_device = "{mixdev}";' if mixer else "")
                   # with the spectrum tap ALSA's "file" plugin hands the copy over one whole sound-card buffer
                   # late – AirPlay's default buffer is ~1 s, so the needles trailed the music by ~1 s. A short buffer
                   # (12288 frames ≈ 0.28 s, still above AirPlay's 0.15 s) brings it down to ~0.1 s.
                   + (' buffer_size = 12288;' if vis_tap_on() else "") + ' };\n'
                   'metadata = { enabled = "yes"; include_cover_art = "yes"; pipe_name = "/tmp/shairport-sync-metadata"; };\n'
                   'sessioncontrol = { allow_session_interruption = "yes"; session_timeout = ' + ('60' if ap2_active() else '20') + '; };\n')
    # --- upmpdcli: UPnP / OpenHome renderer on top of MPD (Tidal & Qobuz from mConnect, BubbleUPnP…)
    if os.path.isdir("/etc") and shutil.which("upmpdcli"):
        icon = "/opt/uwaudio/web/icon-512.png"
        _write_file("/etc/upmpdcli.conf",
                    f"friendlyname = {name}\nohproductroom = {name}\nupnpav = 1\nopenhome = 1\n"
                    "mpdhost = 127.0.0.1\nmpdport = 6600\nownqueue = 1\ncheckcontentformat = 0\n"
                    + (f"iconpath = {icon}\n" if os.path.exists(icon) else "")
                    + (f"upnpiface = {upnp_iface()}\n" if upnp_iface() else ""))
    # --- bluealsa-aplay: play Bluetooth audio on the same device
    _write_file("/etc/systemd/system/bluealsa-aplay.service.d/uwaudio.conf",
                # Bluetooth stuttered through the spectrum tap (its data comes in uneven bursts) – it skips
                # the tap and plays to "uwbt" (the same output, without the copy for the spectrum)
                f"[Service]\nExecStart=\nExecStart=/usr/bin/bluealsa-aplay -S --pcm={'uwbt' if vis_tap_on() and dev == 'uwout' else dev}\n")
    run("systemctl", "daemon-reload")
    code, _ = run("systemctl", "restart", "mpd")
    if fdef and code not in (0, 124) and run("systemctl", "is-active", "--quiet", "mpd")[0]:
        print("mpd does not start with the DSD volume filter: without it")
        _DSDVOL["bad"] = True
        _write_between("/etc/mpd.conf", "# >>> uwaudio output >>>", "# <<< uwaudio output <<<",
                       out.replace(fdef, "").replace(fuse, ""))
        run("systemctl", "reset-failed", "mpd")
        run("systemctl", "restart", "mpd")
    for svc, key in (("shairport-sync", "airplay"), ("bluealsa-aplay", "bluetooth"), ("upmpdcli", "upnp")):
        if CFG["services"].get(key, True):
            run("systemctl", "restart", svc)


def _write_file(path, text):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_safe(path, text)
    except OSError as e:
        print("write error", path, e)


def _write_between(path, a, b, body):
    try:
        with open(path, encoding="utf-8") as f:
            txt = f.read()
    except OSError:
        txt = ""
    txt = re.sub(re.escape(a) + r".*?" + re.escape(b) + r"\n?", "", txt, flags=re.S)
    if path.endswith("shairport-sync.conf"):
        # our sections replace the stock ones
        txt = ""
    txt = txt.rstrip("\n") + ("\n\n" if txt.strip() else "") + a + "\n" + body + b + "\n"
    _write_file(path, txt)


_svc_lock = threading.Lock()


def set_service(key, on):
    with _svc_lock:                                        # off and on again quickly: one after the other, or the last one wins only half
        _set_service(key, on)


def _set_service(key, on):
    unit = {"airplay": "shairport-sync", "bluetooth": "bluealsa-aplay", "upnp": "upmpdcli"}[key]
    update_config({"services": {key: bool(on)}})
    run("systemctl", "enable" if on else "disable", "--now", unit)
    if key == "airplay" and ap2_active():
        run("systemctl", "enable" if on else "disable", "--now", "nqptp")
    if key == "bluetooth":
        if on:
            run("bluetoothctl", "power", "on")
        run("bluetoothctl", "discoverable", "on" if on else "off")
        if not on:
            run("bluetoothctl", "power", "off")     # off means off: connected phones / TVs are dropped too


def test_tone():
    dev, _ = alsa_device()
    threading.Thread(target=run, args=("speaker-test", "-D", dev, "-c", "2", "-t", "sine", "-f", "440", "-l", "1"),
                     kwargs={"timeout": 15}, daemon=True).start()


def set_device_name(name):
    name = re.sub(r"[^A-Za-z0-9 ._-]", "", name).strip()[:40] or "One Audio Player"
    update_config({"device_name": name})
    host = re.sub(r"[^a-z0-9-]", "-", name.lower()).strip("-")[:30] or "uwaudio"
    run("hostnamectl", "set-hostname", host)
    try:  # keep the name resolvable (sudo and avahi complain otherwise)
        with open("/etc/hosts", encoding="utf-8") as f:
            hs = f.read()
        hs = re.sub(r"^127\.0\.1\.1\s.*$", "127.0.1.1\t" + host, hs, flags=re.M) if re.search(r"^127\.0\.1\.1\s", hs, re.M) else hs + "\n127.0.1.1\t" + host + "\n"
        write_safe("/etc/hosts", hs)
    except OSError:
        pass
    run("bluetoothctl", "system-alias", name)
    write_player_configs()
    balance_mixer()
    return {"name": name, "host": host}


def _lights_off():
    try:
        import ambilight
        ambilight.all_off()
        import oled
        oled.all_off()
    except Exception:
        pass


def reboot():
    _lights_off()
    threading.Thread(target=lambda: (time.sleep(1.5), run("systemctl", "reboot")), daemon=True).start()


def poweroff():
    _lights_off()
    threading.Thread(target=lambda: (time.sleep(1.5), run("systemctl", "poweroff")), daemon=True).start()


# ======================================================================= display + brightness
def display_info():
    w = h = None
    for p in glob.glob("/sys/class/drm/card*-*/modes"):
        try:
            with open(p.replace("modes", "status")) as f:
                if f.read().strip() != "connected":
                    continue
            with open(p) as f:
                m = re.match(r"(\d+)x(\d+)", f.readline())
            if m:
                w, h = int(m.group(1)), int(m.group(2))
                break
        except OSError:
            pass
    if DEMO:
        w, h = 1600, 600
    return {"width": w, "height": h, "config": CFG["display"]}


BRIGHT_FILE = os.path.join(ETC, "brightness_saved.json")
_bright_lock = threading.Lock()


_ddc_bus = {"n": None, "t": 0, "bad_t": 0}


def ddc_busno():
    """The HDMI screen's own DDC bus. ddcutil must never scan the other I2C buses: a DAC HAT
    (HiFiBerry DAC2 HD, …) sits on i2c-1 and probing it can upset the sound."""
    if time.time() - _ddc_bus["t"] < 60:
        return _ddc_bus["n"]
    n = None
    for c in sorted(glob.glob("/sys/class/drm/card*-HDMI-A-*")):
        try:
            if open(os.path.join(c, "status")).read().strip() != "connected":
                continue
            link = os.path.realpath(os.path.join(c, "ddc"))
            m = re.search(r"i2c-(\d+)$", link)
            if m:
                n = m.group(1)
                break
        except OSError:
            continue
    _ddc_bus.update(n=n, t=time.time())
    return n


def ddc(*args, timeout=8, force=False):
    """ddcutil on the HDMI bus only; skipped for a while when the screen does not answer (unless force)."""
    n = ddc_busno()
    if not n or (not force and time.time() - _ddc_bus["bad_t"] < 600):
        return 1, ""
    rc, out = run("ddcutil", "--bus", n, *args, timeout=timeout)
    if args and args[0] == "getvcp" and not re.search(r"VCP [0-9A-Fa-f]+ C", out):
        _ddc_bus["bad_t"] = time.time()   # e.g. "Invalid display": stop asking for a while
    return rc, out


def _get_brightness():
    _, out = ddc("getvcp", "10", "--brief", "--sleep-multiplier", ".3", timeout=15)
    m = re.search(r"VCP 10 C (\d+) (\d+)", out)
    return int(m.group(1)) if m else None


_bright_gen = [0]
_bri_known = [None]   # last brightness we set while awake
_ddc_power = [False]  # we switched the screen off with DDC power mode (standby)


DDC_FAST = ["--sleep-multiplier", ".1", "--noverify"]   # shorter waits on the DDC bus: each step takes ~0.1 s instead of ~0.4 s


def _fade(start, end, seconds, gen, eye=False):
    """Change the backlight over `seconds` (by the clock, so slow screens just take bigger steps);
    stops early if another request came in."""
    t0, last = time.time(), None
    while True:
        if _bright_gen[0] != gen:
            return False
        frac = min(1.0, (time.time() - t0) / seconds) if seconds > 0 else 1.0
        # `eye`: equal steps for the eye (each a few per cent of what is left), not equal numbers
        v = int(round(max(1, start) * (max(1, end) / max(1, start)) ** frac if eye and frac < 1 else start + (end - start) * frac))
        if v != last:
            ddc("setvcp", "10", str(v), *DDC_FAST, timeout=8)
            last = v
        if frac >= 1.0:
            return True
        time.sleep(0.05)


# ---- switch the HDMI signal off in standby (wlr output power management, via wlopm, as the screen sees it:
#      "no signal" – the backlight goes off). Brightness 0 still glows, and a DDC "off" is undone by the running signal.
_scr_off = [False]


def _wayland_env():
    import glob
    for sock in sorted(glob.glob("/run/user/*/wayland-[0-9]")):
        return dict(os.environ, XDG_RUNTIME_DIR=os.path.dirname(sock), WAYLAND_DISPLAY=os.path.basename(sock))
    return None


_scr_out = [None]


def _wlr_output(env):
    """Name of the screen output as the compositor knows it (e.g. HDMI-A-1)."""
    if _scr_out[0]:
        return _scr_out[0]
    try:
        r = subprocess.run(["wlr-randr"], capture_output=True, text=True, timeout=8, env=env)
        for ln in r.stdout.splitlines():
            if ln and not ln[0].isspace():
                _scr_out[0] = ln.split()[0]
                return _scr_out[0]
    except Exception:
        pass
    return "HDMI-A-1"


def screen_power(on):
    """True when the compositor switched the screen output on/off."""
    env = _wayland_env()
    if not env or DEMO:
        return False
    cmds = []
    if (CFG.get("display") or {}).get("wlopm_ok") is not False:
        cmds.append(["wlopm", "--on" if on else "--off", "*"])
    if shutil.which("wlr-randr"):
        cmds.append(["wlr-randr", "--output", _wlr_output(env), "--on" if on else "--off"])
    for cmd in cmds:
        if not shutil.which(cmd[0]):
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=8, env=env)
            print("screen power", "on" if on else "off", "via", cmd[0], "rc", r.returncode, (r.stderr or "").strip()[:150])
            if r.returncode == 0:
                return True
            if cmd[0] == "wlopm" and "does not support" in (r.stderr or ""):
                update_config({"display": {"wlopm_ok": False}})   # this compositor can't: don't ask again
        except Exception as e:
            print("screen power:", e)
    return False


# languages whose letters the built-in Inter font does not have – a system font is installed once, the first time one is chosen
FONT_PKGS = {"ru": ("ru", "fonts-dejavu-core"), "uk": ("uk", "fonts-dejavu-core")}
_font_busy = threading.Lock()


def ensure_fonts(lang):
    if DEMO or lang not in FONT_PKGS:
        return
    fc_lang, pkg = FONT_PKGS[lang]
    has = lambda: subprocess.run(["fc-list", ":lang=" + fc_lang], capture_output=True, text=True).stdout.strip() != ""
    if not _font_busy.acquire(blocking=False):
        return
    try:
        if has():
            return
        env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
        for args in (["apt-get", "-o", "Acquire::ForceIPv4=true", "install", "-y", "--no-install-recommends", pkg],
                     ["apt-get", "-o", "Acquire::ForceIPv4=true", "update"],
                     ["apt-get", "-o", "Acquire::ForceIPv4=true", "install", "-y", "--no-install-recommends", pkg]):
            if has():
                break
            try:
                r = subprocess.run(args, capture_output=True, text=True, timeout=1800, env=env)
                if r.returncode:
                    print("fonts:", (r.stderr or r.stdout).strip()[-200:])
            except Exception as e:
                print("fonts:", e)
        if has():
            subprocess.run(["fc-cache", "-f"], capture_output=True, timeout=300)
            subprocess.run(["systemctl", "restart", "uwaudio-kiosk"], capture_output=True, timeout=60)   # the screen picks up the new letters
    finally:
        _font_busy.release()


# song recognition for the turntable (unofficial Shazam through the "shazamio" package, in its own
# Python environment so the system's Python is never touched). Installed the first time it is switched on.
SHAZAM_DIR = "/var/lib/uwaudio/shazam"    # outside /opt/uwaudio – every update replaced that folder
SHAZAM = {"state": "off", "msg": ""}
_shz_busy = threading.Lock()


def shazam_ready():
    py = os.path.join(SHAZAM_DIR, "bin", "python")
    if not os.path.exists(py):
        return False
    try:
        return subprocess.run([py, "-c", "import shazamio"], capture_output=True, timeout=60).returncode == 0
    except Exception:
        return False


def ensure_shazam():
    if DEMO or not _shz_busy.acquire(blocking=False):
        return
    try:
        if shazam_ready():
            SHAZAM.update(state="ready", msg="")
            return
        SHAZAM.update(state="installing", msg="")
        env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
        apt = ["apt-get", "-o", "Acquire::ForceIPv4=true"]
        # Debian's Python makes environments only with python3-venv (it brings "ensurepip"); without it an
        # environment is left half made, with no pip in it – install it, then start the environment afresh
        if subprocess.run(["python3", "-c", "import ensurepip"], capture_output=True).returncode:
            pk = ["install", "-y", "--no-install-recommends", "python3-venv", "python3-pip"]
            if subprocess.run(apt + pk, capture_output=True, timeout=1800, env=env).returncode:
                subprocess.run(apt + ["update"], capture_output=True, timeout=1800, env=env)
                subprocess.run(apt + pk, capture_output=True, timeout=1800, env=env)
        py = os.path.join(SHAZAM_DIR, "bin", "python")
        if os.path.exists(py) and subprocess.run([py, "-m", "pip", "--version"], capture_output=True).returncode:
            shutil.rmtree(SHAZAM_DIR, ignore_errors=True)
        if not os.path.exists(py):
            r = subprocess.run(["python3", "-m", "venv", SHAZAM_DIR], capture_output=True, text=True, timeout=600)
            if r.returncode or subprocess.run([py, "-m", "pip", "--version"], capture_output=True).returncode:
                shutil.rmtree(SHAZAM_DIR, ignore_errors=True)
                SHAZAM.update(state="failed", msg=("python3-venv: " + (r.stderr or r.stdout).strip())[-200:])
                print("shazam:", SHAZAM["msg"])
                return
        r = subprocess.run([py, "-m", "pip", "install", "--prefer-binary", "--no-cache-dir", "shazamio"],
                           capture_output=True, text=True, timeout=3600)
        if shazam_ready():
            SHAZAM.update(state="ready", msg="")
            print("shazam: ready")
        else:
            SHAZAM.update(state="failed", msg=(r.stderr or r.stdout).strip()[-300:])
            print("shazam:", SHAZAM["msg"])
    except Exception as e:
        SHAZAM.update(state="failed", msg=str(e)[:200])
    finally:
        _shz_busy.release()


def ensure_wlopm():
    """Installed once in the background (Debian packages 'wlopm', 'wlr-randr')."""
    if DEMO or (shutil.which("wlopm") and shutil.which("wlr-randr")):
        return
    time.sleep(60)
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    for args in (["apt-get", "-o", "Acquire::ForceIPv4=true", "install", "-y", "--no-install-recommends", "wlopm", "wlr-randr"],
                 ["apt-get", "-o", "Acquire::ForceIPv4=true", "update"],
                 ["apt-get", "-o", "Acquire::ForceIPv4=true", "install", "-y", "--no-install-recommends", "wlopm", "wlr-randr"]):
        if shutil.which("wlopm") and shutil.which("wlr-randr"):
            break
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=900, env=env)
            if r.returncode:
                print("wlopm:", (r.stderr or r.stdout).strip()[-200:])
        except Exception as e:
            print("wlopm:", e)
    print("wlopm installed" if shutil.which("wlopm") else "wlopm could not be installed")


def _ddc_on():
    """Screen on again (DDC power mode 01), checked by reading back; True when it answered."""
    for attempt in range(4):
        ddc("setvcp", "D6", "01", "--sleep-multiplier", ".5", timeout=10, force=True)
        time.sleep(0.5 + attempt * 0.5)
        _, out = ddc("getvcp", "D6", "--brief", "--sleep-multiplier", ".5", timeout=10, force=True)
        if re.search(r"VCP D6 SNC x01", out, re.I) or re.search(r"VCP D6 C 1 ", out):
            return True
    return False


def _ddc_power_test():
    """switch the screen off and on once. Only when it wakes reliably is standby allowed to switch it off
    (some screens do not answer while off – they would stay dark). The result is remembered."""
    rc, out = ddc("getvcp", "D6", "--brief", "--sleep-multiplier", ".5", timeout=10, force=True)
    ok = False
    if rc == 0 and "D6" in out:
        ddc("setvcp", "D6", "04", "--sleep-multiplier", ".5", timeout=10, force=True)
        time.sleep(1.5)
        ok = _ddc_on()
    print("DDC power test:", "screen can be switched off and on" if ok else "not supported", (out or "").strip()[:100])
    update_config({"display": {"ddc_power": ok}})
    return ok


def _brightness_job(action, gen):
    with _bright_lock:
        if _bright_gen[0] != gen:
            return
        try:
            saved = None
            if os.path.exists(BRIGHT_FILE):
                with open(BRIGHT_FILE) as f:
                    saved = json.load(f).get("saved")
            if action in ("dim", "standby"):
                cur = _bri_known[0] if _bri_known[0] is not None else _get_brightness()   # no slow read if we know it
                if cur is None:
                    return
                if saved is None:
                    with open(BRIGHT_FILE, "w") as f:
                        json.dump({"saved": cur}, f)
                # standby goes all the way down
                # the backlight can only go in steps, and they were seen while the picture was still bright. So the picture
                # fades first (that is perfectly smooth), then the backlight follows slowly behind the dark clock screen
                t0 = time.time()
                while action == "dim" and time.time() - t0 < 3.6 and _bright_gen[0] == gen:
                    time.sleep(.05)
                if action == "standby":
                    _fade(cur, 0, 0.8, gen)
                else:
                    _fade(cur, int(CFG["clock"].get("brightness", 1)), 4.0, gen, eye=True)
                if action == "standby" and _bright_gen[0] == gen:
                    # brightness 0 still glows on many panels – ask the screen to switch its backlight off
                    # (DDC/CI power mode D6: 04 = off). The touch panel is a separate USB device and keeps working.
                    if screen_power(False):
                        _scr_off[0] = True
                        return
                    safe = (CFG.get("display") or {}).get("ddc_power")
                    if safe is None:
                        safe = _ddc_power_test()          # once: can the screen be switched on again over DDC?
                    if safe and _bright_gen[0] == gen:
                        rc, out = ddc("setvcp", "D6", "04", "--sleep-multiplier", ".5", timeout=10, force=True)
                        _ddc_power[0] = rc == 0
                        print("standby: screen off via DDC", "ok" if rc == 0 else "failed", (out or "").strip()[:120])
            elif action == "restore":
                if _scr_off[0]:
                    _scr_off[0] = False
                    screen_power(True)
                    time.sleep(0.3)
                if _ddc_power[0]:
                    _ddc_power[0] = False
                    _ddc_on()                                   # screen on again
                target = saved if saved is not None else _bri_known[0]
                if target is None:
                    return
                target = int(target)
                # a single quick write was sometimes lost on the DDC bus (or skipped while the bus was
                # marked "bad") and the screen stayed dim until the slider was touched – write, read back, retry
                ok = False
                for attempt in range(4):
                    if _bright_gen[0] != gen:
                        return
                    ddc("setvcp", "10", str(target), "--sleep-multiplier", ".5" if attempt else ".2", timeout=10, force=True)
                    time.sleep(0.15)
                    _, out = ddc("getvcp", "10", "--brief", "--sleep-multiplier", ".5", timeout=10, force=True)
                    m = re.search(r"VCP 10 C (\d+)", out)
                    if m and abs(int(m.group(1)) - target) <= 1:
                        ok = True
                        break
                    time.sleep(0.6 * (attempt + 1))
                _bri_known[0] = target
                if ok:
                    _ddc_bus["bad_t"] = 0
                    if os.path.exists(BRIGHT_FILE):
                        os.remove(BRIGHT_FILE)
                else:
                    print("brightness: restore to", target, "not confirmed – trying again shortly")
                    threading.Timer(6, set_brightness, args=("restore",)).start()
        except Exception as e:
            print("brightness error:", e)


# picture controls the screen itself understands (DDC/CI over HDMI)
VCP = [("10", "brightness", "Brightness"), ("12", "contrast", "Contrast"), ("16", "red", "Red"),
       ("18", "green", "Green"), ("1A", "blue", "Blue"), ("87", "sharpness", "Sharpness")]
_ddc = {"t": 0, "v": None}


def ddc_values(force=False):
    """{'supported': bool, 'controls': [{code, key, label, value, max}]} — cached for a minute."""
    if DEMO:
        return {"supported": True, "controls": [{"code": c, "key": k, "label": l, "value": 50, "max": 100} for c, k, l in VCP]}
    if not force and _ddc["v"] is not None and time.time() - _ddc["t"] < 60:
        return _ddc["v"]
    ctl = []
    with _bright_lock:
        for code, key, label in VCP:
            rc, out = ddc("getvcp", code, "--brief", timeout=8)
            m = re.search(r"VCP %s C (\d+) (\d+)" % code, out, re.I)
            if m and int(m.group(2)) > 0:
                ctl.append({"code": code, "key": key, "label": label, "value": int(m.group(1)), "max": int(m.group(2))})
            elif code == "10" and not m:
                break  # no brightness control: the screen does not talk DDC/CI
        # the clock dims the screen: show the brightness it goes back to, not the dimmed one
        try:
            if os.path.exists(BRIGHT_FILE):
                with open(BRIGHT_FILE) as f:
                    saved = json.load(f).get("saved")
                for c in ctl:
                    if c["code"] == "10" and saved is not None:
                        c["value"] = int(saved)
        except Exception:
            pass
    _ddc["v"], _ddc["t"] = {"supported": bool(ctl), "controls": ctl}, time.time()
    return _ddc["v"]


def ddc_set(code, value):
    code = str(code).upper()
    if code not in {c for c, _, _ in VCP}:
        raise ValueError("unknown control")
    value = max(0, int(value))
    if DEMO:
        return {"ok": True}
    with _bright_lock:
        ddc("setvcp", code, str(value), "--noverify", timeout=8)
        if code == "10":
            _bri_known[0] = value
            if os.path.exists(BRIGHT_FILE):
                os.remove(BRIGHT_FILE)
    if _ddc["v"]:
        for c in _ddc["v"]["controls"]:
            if c["code"] == code:
                c["value"] = value
    return {"ok": True}


def boot_brightness():
    """the player was switched off while the clock had the screen dimmed – the screen keeps the dim
    value in its own memory, so on the next start put back the brightness that was saved before dimming."""
    if DEMO or not os.path.exists(BRIGHT_FILE):
        return
    def go():
        time.sleep(12)                      # let the screen and its DDC bus wake up first
        print("brightness: dimmed at shutdown – restoring the saved brightness")
        set_brightness("restore")
    threading.Thread(target=go, daemon=True).start()


def set_brightness(action):
    if (CFG["clock"].get("dim", True) or action in ("restore", "standby")) and not DEMO:
        _bright_gen[0] += 1   # a newer request stops a fade that is still running
        threading.Thread(target=_brightness_job, args=(action, _bright_gen[0]), daemon=True).start()


# ======================================================================= cooling fan (Raspberry Pi 5 fan header / Active Cooler)
FAN_A, FAN_B = "# >>> uwaudio fan >>>", "# <<< uwaudio fan <<<"
# four steps: (start temperature °C, speed 0-255). The firmware turns the fan up step by step.
FAN_MODES = {
    "quiet": [(60, 90), (67, 140), (73, 200), (78, 255)],
    "auto": None,                                   # Raspberry Pi default: 50 / 60 / 67.5 / 75 °C
    "cool": [(45, 110), (52, 160), (58, 210), (64, 255)],
    "max": [(25, 255), (26, 255), (27, 255), (28, 255)],
}


def fan_status():
    import glob
    st = {"present": False, "rpm": None, "level": None, "levels": None}
    for d in glob.glob("/sys/class/thermal/cooling_device*"):
        try:
            if open(d + "/type").read().strip() in ("pwm-fan", "gpio-fan", "fan"):
                st.update(present=True, level=int(open(d + "/cur_state").read()), levels=int(open(d + "/max_state").read()))
        except (OSError, ValueError):
            pass
    for f in glob.glob("/sys/class/hwmon/hwmon*/fan1_input") + glob.glob("/sys/devices/platform/cooling_fan/hwmon/*/fan1_input"):
        try:
            st["rpm"] = int(open(f).read())
            st["present"] = True
            break
        except (OSError, ValueError):
            pass
    try:
        st["temp"] = round(int(open("/sys/class/thermal/thermal_zone0/temp").read()) / 1000, 1)
    except (OSError, ValueError):
        st["temp"] = None
    st["mode"] = (CFG.get("fan") or {}).get("mode", "auto")
    # USB full power (Pi 5) – asked for in config.txt / active since the last start
    try:
        st["usb_full"] = USB_A in open(BOOT_CFG, encoding="utf-8").read()
    except OSError:
        st["usb_full"] = False
    out = run("vcgencmd", "get_config", "usb_max_current_enable", timeout=5)[1] if not DEMO else ""
    st["usb_full_now"] = "=1" in out
    return st


USB_A, USB_B = "# >>> uwaudio usb >>>", "# <<< uwaudio usb <<<"


def write_usb_power(on):
    """Pi 5 – let the USB ports take up to 1.6 A together even without the official 5 A supply
    (a HAT that powers the Pi through the GPIO pins cannot tell the Pi how strong it is, so the Pi
    allows only 600 mA and a USB disk or sound card drops out). Takes effect after a restart."""
    if DEMO:
        return
    with open(BOOT_CFG, encoding="utf-8") as f:
        txt = f.read()
    txt = re.sub(re.escape(USB_A) + r".*?" + re.escape(USB_B) + r"\n?", "", txt, flags=re.S)
    if on:
        txt = txt.rstrip("\n") + "\n\n" + USB_A + "\n[pi5]\nusb_max_current_enable=1\n[all]\n" + USB_B + "\n"
    write_safe(BOOT_CFG, txt)


def write_fan(mode):
    """Fan curve into config.txt (Pi 5 fan_temp dtparams). Takes effect after a restart."""
    if mode not in FAN_MODES:
        raise ValueError("unknown fan mode")
    CFG["fan"] = {"mode": mode}
    save_config()
    if DEMO:
        return
    with open(BOOT_CFG, encoding="utf-8") as f:
        txt = f.read()
    txt = re.sub(re.escape(FAN_A) + r".*?" + re.escape(FAN_B) + r"\n?", "", txt, flags=re.S)
    steps = FAN_MODES[mode]
    if steps:
        parts = []
        for i, (t, sp) in enumerate(steps):
            parts += [f"fan_temp{i}={t * 1000}", f"fan_temp{i}_hyst={3000 if mode != 'max' else 1000}", f"fan_temp{i}_speed={sp}"]
        txt = txt.rstrip("\n") + "\n\n" + FAN_A + "\n[pi5]\ndtparam=" + ",".join(parts) + "\n[all]\n" + FAN_B + "\n"
    write_safe(BOOT_CFG, txt)


# ======================================================================= touch screen calibration (libinput matrix)
TOUCH_RULE = "/etc/udev/rules.d/99-uwaudio-touchcal.rules"
IDENT = [1, 0, 0, 0, 1, 0]


def touch_matrix():
    m = CFG.get("touch_matrix") or IDENT
    return [float(x) for x in m][:6] if len(m) >= 6 else list(IDENT)


def set_touch_matrix(m):
    """Store the 2x3 correction (screen fractions) and hand it to libinput; the kiosk restarts to load it."""
    m = [float(x) for x in (m or IDENT)][:6]
    if len(m) != 6 or not (0.5 < abs(m[0]) < 1.6 and 0.5 < abs(m[4]) < 1.6 and abs(m[2]) < 0.4 and abs(m[5]) < 0.4):
        raise ValueError("That calibration looks wrong – please try again.")
    CFG["touch_matrix"] = m
    save_config()
    if DEMO:
        return m
    if m == IDENT:
        try:
            os.remove(TOUCH_RULE)
        except FileNotFoundError:
            pass
    else:
        with open(TOUCH_RULE, "w") as f:
            f.write('# One Audio Player touch calibration (Settings -> Display -> Calibrate touch)\n'
                    'ACTION=="add|change", KERNEL=="event*", ENV{ID_INPUT_TOUCHSCREEN}=="1", '
                    'ENV{LIBINPUT_CALIBRATION_MATRIX}="%s"\n' % " ".join("%.6f" % x for x in m))

    def reload():
        time.sleep(1.2)
        run("udevadm", "control", "--reload-rules")
        run("udevadm", "trigger", "--action=change", "--subsystem-match=input")
        time.sleep(0.5)
        run("systemctl", "restart", "uwaudio-kiosk")
    threading.Thread(target=reload, daemon=True).start()
    return m


def drop_touchcal():
    """calibration removed again - wipe any old rule and reload the touch screen."""
    CFG.pop("touch_matrix", None)
    if DEMO or not os.path.exists(TOUCH_RULE):
        return
    try:
        os.remove(TOUCH_RULE)
        save_config()
    except OSError:
        return
    run("udevadm", "control", "--reload-rules")
    run("udevadm", "trigger", "--action=change", "--subsystem-match=input")
    time.sleep(1)
    run("systemctl", "restart", "uwaudio-kiosk")


# ======================================================================= AirPlay 2
# Shairport Sync built with AirPlay 2 + NQPTP (tools/ap2setup.sh); a systemd drop-in points the shairport-sync service at it.
# AirPlay 2 is THE AirPlay now, there is one switch (services.airplay). A player that does not have it yet builds it once by
# itself in the background; until it is ready the packaged AirPlay 1 player does the work.
AP2_BIN = "/usr/local/bin/shairport-sync-ap2"
AP2_DROP = "/etc/systemd/system/shairport-sync.service.d/uwaudio-ap2.conf"
_AP2_DATA = os.environ.get("UW_DATA", "/var/lib/uwaudio")
AP2_ST = os.path.join(_AP2_DATA, "ap2-install.json")


def ap2_installed():
    return os.path.exists(AP2_BIN) and os.path.exists("/usr/local/bin/nqptp")


def ap2_active():
    return os.path.exists(AP2_DROP)


def _ap2_state():
    try:
        return json.load(open(AP2_ST))
    except (OSError, ValueError):
        return {}


def ap2_wanted():
    return (CFG.get("services") or {}).get("airplay") is not False


def ap2_apply(on):
    """Switch the AirPlay service between the AirPlay 1 package and the AirPlay 2 build."""
    if DEMO:
        return
    on = bool(on) and ap2_installed()
    if on:
        _write_file(AP2_DROP, "[Unit]\nWants=nqptp.service\nAfter=nqptp.service\n"
                              f"[Service]\nExecStart=\nExecStart={AP2_BIN} -c /etc/shairport-sync.conf -vv\n"
                              # AirPlay 2 needs its audio threads in real time ("Can not set realtime
                              # properties") – without it, on a busy screen the sound came late and the gaps were filled
                              "LimitRTPRIO=99\nLimitNICE=-20\nNice=-10\n")
        run("systemctl", "daemon-reload")
        if ap2_wanted():
            run("systemctl", "enable", "--now", "nqptp")
    else:
        try:
            os.remove(AP2_DROP)
        except OSError:
            pass
        run("systemctl", "daemon-reload")
        run("systemctl", "disable", "--now", "nqptp")
    write_player_configs()      # the AirPlay buffer setting follows (AirPlay 2: its own large buffer)


def ap2_status():
    st = _ap2_state()
    if st.get("state") == "running" and time.time() - st.get("t", 0) > 2400:
        st = {"state": "error", "msg": "the installation took too long"}
    on = ap2_wanted()
    # finished building: switch the service over now
    if not DEMO and ap2_installed() and not ap2_active():
        threading.Thread(target=ap2_apply, args=(True,), daemon=True).start()
    ver = ""
    try:
        ver = open(os.path.join(_AP2_DATA, "ap2-version.txt")).read().strip().splitlines()[0][:60]
    except (OSError, IndexError):
        pass
    log = ""
    try:
        with open(os.path.join(_AP2_DATA, "ap2-install.log"), errors="replace") as f:
            log = "".join(f.readlines()[-60:])
    except OSError:
        pass
    run_log = ""
    if not DEMO and ap2_active():
        _, run_log = run("sh", "-c", "systemctl is-active nqptp shairport-sync; ss -ulpn | grep -E ':(319|320) ' ; "
                         "pgrep -af vistap; pgrep -af aplay; for f in /proc/asound/card*/pcm*p/sub*/hw_params; do echo \"== $f\"; cat $f; done 2>/dev/null; journalctl -u shairport-sync -n 4000 --no-pager -o short-iso 2>&1 | grep -E \"incoming audio encoding|outgoing audio switching|setting output configuration\" | tail -n 30; journalctl -u nqptp -u shairport-sync -n 60 --no-pager -o short-iso 2>&1; cat /etc/shairport-sync.conf 2>&1", timeout=10)
    return {"on": on, "installed": ap2_installed(), "active": ap2_active(), "install": st, "version": ver, "run": run_log, "log": log}


def ap2_install():
    """Build it once in the background – quietly: music and touch always come first."""
    if DEMO or ap2_installed() or ap2_status()["install"].get("state") == "running":
        return
    with open(AP2_ST, "w") as f:
        json.dump({"state": "running", "msg": "Starting", "t": int(time.time())}, f)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "ap2setup.sh")
    run("systemd-run", "--no-block", "--collect", f"--unit=uwaudio-ap2setup-{int(time.time())}", "-p", "Nice=19", "-p", "CPUWeight=5",
        "-p", "IOSchedulingClass=idle", "/bin/bash", script, _AP2_DATA, timeout=15)


_ap2_lock = threading.Lock()


def ap2_sync():
    """From the start on: the service uses the AirPlay 2 player as soon as there is one; a missing one is built."""
    if DEMO or not _ap2_lock.acquire(blocking=False):
        return
    try:
        tries, nxt = 0, time.time() + 120
        while True:
            if ap2_installed():
                try:
                    cur = open(AP2_DROP).read() if ap2_active() else ""
                except OSError:
                    cur = ""
                if "LimitRTPRIO=99" not in cur or " -vv" not in cur:
                    ap2_apply(True)
                return
            if ap2_active():                                             # the drop-in without its program (e.g. another SD card)
                ap2_apply(False)
            if (ap2_wanted() and time.time() > nxt and tries < 3 and wifi_status().get("ip")
                    and ap2_status()["install"].get("state") != "running"):
                tries += 1
                nxt = time.time() + 3600 * tries                         # no internet, GitHub away …: again after an hour
                ap2_install()
            time.sleep(30)
    finally:
        _ap2_lock.release()
