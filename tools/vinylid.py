#!/usr/bin/env python3
"""recognise a short recording (the turntable) – runs inside /opt/uwaudio/shazam (its own Python
environment with the shazamio package, MIT licence). Unofficial Shazam service: may stop working any time.
Usage: vinylid.py file.wav  ->  prints one line of JSON: {"title", "artist", "album", "cover"} or {} when unknown."""
import asyncio, json, sys


async def main(path):
    from shazamio import Shazam
    sh = Shazam()
    # an answer within 20 s or none (the service sometimes keeps the line open)
    if hasattr(sh, "recognize"):
        out = await asyncio.wait_for(sh.recognize(path), 20)
    else:                                   # older shazamio
        out = await asyncio.wait_for(sh.recognize_song(path), 20)
    t = (out or {}).get("track") or {}
    if not t.get("title"):
        return {}
    album = ""
    for sec in t.get("sections") or []:
        for m in sec.get("metadata") or []:
            if (m.get("title") or "").lower() == "album":
                album = m.get("text") or ""
    img = t.get("images") or {}
    off = None                                # how far into the song the recording begins (seconds)
    try:
        off = float((out.get("matches") or [{}])[0].get("offset"))
    except (TypeError, ValueError, AttributeError):
        pass
    return {"offset": off, "title": t.get("title", ""), "artist": t.get("subtitle", ""), "album": album,
            "cover": img.get("coverarthq") or img.get("coverart") or ""}


if __name__ == "__main__":
    try:
        print(json.dumps(asyncio.run(main(sys.argv[1])), ensure_ascii=False))
    except asyncio.TimeoutError:
        print(json.dumps({"error": "no answer within 20 s"}))
    except Exception as e:
        print(json.dumps({"error": (type(e).__name__ + ": " + str(e))[:200]}))
