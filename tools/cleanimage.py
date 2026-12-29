"""Takes everything personal out of a copied system, so that it starts like a new player (used by smallbackup.sh "clean").
  cleanimage.py <folder of the copy>          clean it
  cleanimage.py / secrets                     prints the passwords and sign-ins of the running player, one a line (for the last check)
  cleanimage.py <folder of the copy> check    look for what may be left; prints it, exit code 1 when something must not go out
Only ever works inside the given folder."""
import glob, json, os, re, shutil, subprocess, sys

R = os.path.realpath(sys.argv[1])
SECRETS = sys.argv[1:] == ["/", "secrets"]                    # only reads
if not SECRETS and (R == "/" or not os.path.isdir(os.path.join(R, "etc")) or not os.path.isdir(os.path.join(R, "var/lib/uwaudio"))):
    sys.exit("not a copy of a player: " + R)
D = "var/lib/uwaudio"
KEEP = {"music", "mpd", "playlists", "splash-status.json",
        "ap2-version.txt", "dsp-install.json", "home"}
P = lambda *a: os.path.join(R, *a)


def read(p):
    try:
        with open(P(p), encoding="utf-8", errors="surrogateescape") as f:
            return f.read()
    except OSError:
        return None


def write(p, text):
    st = os.stat(P(p)) if os.path.exists(P(p)) else None
    with open(P(p), "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)
    if st:
        os.chmod(P(p), st.st_mode & 0o7777)


def rm(*pats):
    for pat in pats:
        for p in glob.glob(P(pat), include_hidden=True):
            shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)


def people(root):
    """accounts of persons (the player's own ones are below 1000; "music" belongs to the file sharing)"""
    try:
        with open(os.path.join(root, "etc/passwd")) as f:
            return [l.split(":")[0] for l in f if l.count(":") > 5 and 1000 <= int(l.split(":")[2]) < 60000 and l.split(":")[0] != "music"]
    except (OSError, ValueError):
        return []


def clean():
    # settings: like new. The boot settings of the maker's sound card, LED strip, knob, display and fan go too
    write("etc/uwaudio/config.json", '{"wizard_done": false, "setup_done": false}\n')
    rm("etc/uwaudio/*.bak", "etc/uwaudio/*.cred", "etc/uwaudio/maker", "etc/uwaudio/brightness_saved.json")
    write("etc/uwaudio/release", "")
    t = read("boot/firmware/config.txt")
    if t is not None:
        for a in ("uwaudio dac", "oneos-light", "uwaudio encoder", "oneos-oled", "uwaudio fan", "uwaudio usb"):
            t = re.sub(rf"\n*# >>> {a} >>>.*?# <<< {a} <<<[^\n]*", "\n", t, flags=re.S)
        t = re.sub(r"^#(dtparam=spi=on)\s+# uwaudio:.*$", r"\1", t, flags=re.M)
        t = re.sub(r"^#dtparam=audio=on\s*$", "dtparam=audio=on", t, flags=re.M)
        write("boot/firmware/config.txt", t)
    t = read("etc/mpd.conf")
    if t:                                                     # without this block the player writes all sound settings again at the first start
        write("etc/mpd.conf", re.sub(r"# >>> uwaudio output >>>.*?# <<< uwaudio output <<<\n?", "", t, flags=re.S))
    rm("etc/udev/rules.d/99-uwaudio-touchcal.rules")
    host = (read("etc/hostname") or "").strip()
    write("etc/hostname", "one-audio-player\n")
    t = read("etc/hosts")
    if t:
        write("etc/hosts", re.sub(r"^127\.0\.1\.1\s.*$", "127.0.1.1\tone-audio-player", t, flags=re.M))
    # the player's own data: only what a new player needs stays
    for n in os.listdir(P(D)):
        if n not in KEEP:
            rm(os.path.join(D, glob.escape(n)))
    for n in ("home", "mpd", "playlists", "music"):
        for x in glob.glob(P(D, n, "*"), include_hidden=True) if os.path.isdir(P(D, n)) else []:
            rm(os.path.relpath(glob.escape(x), R))
    m = P(D, "music")
    if os.path.isdir(m):                                     # the folder for own music, writable for the file sharing
        st = os.stat(m)
        os.makedirs(m + "/local-music", exist_ok=True)
        os.chown(m + "/local-music", st.st_uid, st.st_gid)
        os.chmod(m + "/local-music", 0o2775)
    rm("opt/uwaudio.prev", "opt/uwaudio/data", "opt/uwaudio/shazam", "opt/uwaudio/bin", "mnt/*", "root/.[!.]*", "root/*", "var/mail/*", "var/spool/mail/*", "var/lib/bluetooth/*", "var/lib/samba/private/*.tdb",
       "var/lib/systemd/linger/*", "var/lib/dhcpcd/*", "var/lib/dhcp/*", "var/lib/NetworkManager/*",
       "var/log/journal/*", "var/log/samba/*", "tmp/*", "var/tmp/*", "var/cache/apt/*.bin", "etc/ssh/ssh_host_*")
    # accounts of persons, with their folders; what the Raspberry Pi Imager left for the first start (names, passwords)
    who = people(R)
    for f in ("passwd", "shadow", "group", "gshadow", "subuid", "subgid"):
        rm(f"etc/{f}-")
        t = read("etc/" + f)
        if t is None:
            continue
        out = []
        for l in t.splitlines():
            p = l.split(":")
            if p[0] in who:
                continue
            if f in ("group", "gshadow"):
                p[-1] = ",".join(x for x in p[-1].split(",") if x not in who)
            if f == "shadow" and "$" in p[1]:
                p[1] = "!"
            out.append(":".join(p))
        write("etc/" + f, "\n".join(out) + "\n")
    rm("home/*", "etc/sudoers.d/010_*", "etc/systemd/system/getty@tty1.service.d/autologin.conf", "var/lib/cloud/*",
       *("boot/firmware/" + x for x in ("user-data", "meta-data", "userconf*", "ssh", "ssh.txt", "firstrun.sh", "custom.toml", "wpa_supplicant.conf", "*.uwbak")))
    if os.path.isdir(P("etc/cloud")):
        write("etc/cloud/cloud-init.disabled", "")
    print("cleaned; host was", host or "-", "- accounts taken out:", len(who))


def check():
    bad, look = [], []
    if people(R):
        bad.append("an account of a person")
    t = read("etc/shadow") or ""
    if any("$" in (l.split(":") + [""])[1] for l in t.splitlines()):
        bad.append("a password")
    for x in ("addons", "location.json", "weather.json", "wifi-known.json", "health.log", "cd", "vinylrec", "art"):
        if os.path.exists(P(D, x)):
            bad.append(x)
    if glob.glob(P("etc/NetworkManager/system-connections/*")):
        bad.append("a Wi-Fi network")
    if os.listdir(P("home")) if os.path.isdir(P("home")) else False:
        bad.append("a home folder")
    # names of the running system: where are they still written?
    words = set(people("/"))
    try:
        words.add(open("/etc/hostname").read().strip())
        c = json.load(open("/etc/uwaudio/config.json"))
        words |= {c.get("device_name"), (c.get("weather") or {}).get("city"), c.get("share_password")}
    except (OSError, ValueError):
        pass
    try:
        words.add(json.load(open("/var/lib/uwaudio/location.json")).get("city"))
    except (OSError, ValueError):
        pass
    words = {w for w in words if w and len(w) > 3 and w.lower() not in ("auto", "music", "one-audio-player", "one audio player", "raspberrypi")}
    for w in words:
        r = subprocess.run(["grep", "-rlIwF", "-e", w] + [P(x) for x in ("etc", "home", "root", "opt", "usr/local", "boot", D) if os.path.isdir(P(x))],
                           capture_output=True, text=True).stdout.split("\n")
        look += [x[len(R):] for x in r if x][:4]
    print("; ".join(bad) if bad else "ok", "| look at: " + " ".join(sorted(set(look))) if look else "")
    sys.exit(1 if bad else 0)


def secrets():
    out = set()
    def sh(*c):
        return subprocess.run(c, capture_output=True, text=True).stdout if shutil.which(c[0]) else ""
    for l in (sh("nmcli", "-t", "-f", "UUID,TYPE", "connection", "show") or "").splitlines():
        u, _, k = l.partition(":")
        if "wireless" in k or k == "wifi":
            out.add(sh("nmcli", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", u).strip())
    try:
        out |= {l.split(":")[1] for l in open("/etc/shadow") if "$" in l.split(":")[1]}
    except OSError:
        pass
    try:
        c = json.load(open("/etc/uwaudio/config.json"))
        out |= {str(c.get("share_password") or ""), str(c.get("update_password") or "")}
    except (OSError, ValueError):
        pass

    def walk(x, k=""):
        if isinstance(x, dict):
            for a, b in x.items():
                walk(b, a)
        elif isinstance(x, list):
            for b in x:
                walk(b, k)
        elif isinstance(x, str) and len(x) >= 16 and re.search(r"token|secret|refresh|cookie", k, re.I):
            out.add(x)
    for p in glob.glob("/var/lib/uwaudio/*session*.json") + glob.glob("/var/lib/uwaudio/addons/*/data/*.json"):
        try:
            walk(json.load(open(p)))
        except (OSError, ValueError):
            pass
    for p in glob.glob("/etc/uwaudio/*.cred"):
        m = re.search(r"^password=(.+)$", open(p).read(), re.M)
        out.add(m[1] if m else "")
    print("\n".join(sorted(x for x in out if len(x) >= 8 and x not in ("setup1234", "music"))))


if SECRETS:
    secrets()
else:
    check() if len(sys.argv) > 2 and sys.argv[2] == "check" else clean()
