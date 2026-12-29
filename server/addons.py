"""add-ons – extra pages that are installed separately and stay when the player is updated.
An add-on is a folder below <data>/addons/<name>/ with
  server.py   get(handler, path, query) / post(handler, path, body) -> True when it was its address,
              info(url) -> what to show for a song it plays, seek(mpd, url, seconds) -> True when it did it
  web/        its script (<name>.js), style (<name>.css) and pictures, reached as /addons/<name>/...
  VERSION
Everything else in the folder (its settings, sign-ins) is never given out over the network."""
import html, importlib.util, os, re

import sources as SRC

DIR = os.path.join(SRC.DATA, "addons")
LIST = []


def load():
    for n in sorted(os.listdir(DIR)) if os.path.isdir(DIR) else []:
        p = os.path.join(DIR, n, "server.py")
        if not re.fullmatch(r"[a-z0-9]{2,20}", n) or not os.path.isfile(p):
            continue
        try:
            sp = importlib.util.spec_from_file_location("addon_" + n, p)
            m = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(m)
            m.NAME = n
            try:
                with open(os.path.join(DIR, n, "VERSION")) as f:
                    m.VER = f.read().strip()[:20]
            except OSError:
                m.VER = ""
            LIST.append(m)
        except Exception as e:                                   # a broken add-on must never stop the player
            print("add-on", n, "not loaded:", repr(e), flush=True)
    SRC.ADDONS[:] = LIST


def get(h, p, q):
    return any(a.get(h, p, q) for a in LIST)


def post(h, p, b):
    return any(a.post(h, p, b) for a in LIST)


def info():
    return [{"name": a.NAME, "version": a.VER} for a in LIST]


def web_file(p):
    """/addons/<name>/<file> -> the file in the add-on's web folder, or None."""
    m = re.fullmatch(r"/addons/([a-z0-9]{2,20})/(.+)", p)
    if not m or not any(a.NAME == m[1] for a in LIST):
        return None
    base = os.path.realpath(os.path.join(DIR, m[1], "web"))
    f = os.path.realpath(os.path.join(base, m[2]))
    return f if f.startswith(base + os.sep) else None


def tags():
    out = ""
    for a in LIST:
        v = html.escape(a.VER)
        if os.path.exists(os.path.join(DIR, a.NAME, "web", a.NAME + ".css")):
            out += f'<link rel="stylesheet" href="addons/{a.NAME}/{a.NAME}.css?v={v}">\n'
        if os.path.exists(os.path.join(DIR, a.NAME, "web", a.NAME + ".js")):
            out += f'<script src="addons/{a.NAME}/{a.NAME}.js?v={v}"></script>\n'
    return out.encode()


load()
