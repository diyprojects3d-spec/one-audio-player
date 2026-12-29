#!/usr/bin/env python3
"""Draw the boot/shutdown images for the Plymouth theme (needs python3-pil).
Wordmark: thin lowercase "one" where the "o" is a play-button (red ring, white
triangle); under it a slightly heavier, letter-spaced "the audio player"."""
import os, sys
from PIL import Image, ImageDraw, ImageFont

out = sys.argv[1] if len(sys.argv) > 1 else "."
HERE = os.path.dirname(os.path.abspath(__file__))
WEBF = os.path.join(HERE, "..", "web", "fonts")
SYSF = "/usr/share/fonts/opentype/inter"


def font(names, size):
    for n in names:
        for d in (WEBF, SYSF):
            p = os.path.join(d, n)
            if os.path.exists(p):
                try:
                    return ImageFont.truetype(p, size)
                except OSError:
                    pass
    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)


S = 4  # draw 4x, scale down = smooth edges
FG = (236, 235, 231, 255)
RED = (229, 56, 59, 255)


def text_png(txt, f, path, color=FG, spacing=0.0):
    """Text image with optional letter spacing (em)."""
    size = f.size
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    widths = [tmp.textlength(ch, font=f) for ch in txt]
    track = spacing * size
    w = int(sum(widths) + track * (len(txt) - 1)) + 8 * S
    asc, desc = f.getmetrics()
    im = Image.new("RGBA", (w, asc + desc + 8 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = 4 * S
    for ch, cw in zip(txt, widths):
        d.text((x, 4 * S), ch, font=f, fill=color)
        x += cw + track
    im = im.crop(im.getbbox() or (0, 0, w, 10))
    pad = Image.new("RGBA", (im.width + 4 * S, im.height + 4 * S), (0, 0, 0, 0))
    pad.paste(im, (2 * S, 2 * S))
    pad.resize((max(1, pad.width // S), max(1, pad.height // S)), Image.LANCZOS).save(path)


# "one" with the "o" drawn as a play-button (red ring, white triangle), same baseline as "ne"
def wordmark(path):
    f1 = font(["InterDisplay-Thin.woff", "InterDisplay-Thin.otf", "Inter-Thin.otf"], 150 * S)
    f3 = font(["Inter-Medium.woff", "Inter-Regular.woff", "Inter-Medium.otf", "Inter-Regular.otf"], 15 * S)
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    w_o = tmp.textlength("o", font=f1)
    w_ne = tmp.textlength("ne", font=f1)
    a1, d1 = f1.getmetrics()
    pad0 = 8 * S
    im = Image.new("RGBA", (int(w_o + w_ne) + 2 * pad0 + 24 * S, a1 + d1 + 2 * pad0), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    base = pad0 + a1
    d.text((pad0 + w_o, base), "ne", font=f1, fill=FG, anchor="ls")
    bbox_o = d.textbbox((pad0, base), "o", font=f1, anchor="ls")
    cx, cy = (bbox_o[0] + bbox_o[2]) / 2, (bbox_o[1] + bbox_o[3]) / 2
    r = (bbox_o[3] - bbox_o[1]) / 2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=RED, width=max(2, int(2.5 * S)))
    tr = r * 0.55
    d.polygon([(cx - tr * 0.45, cy - tr * 0.9), (cx - tr * 0.45, cy + tr * 0.9), (cx + tr * 1.05, cy)], fill=FG)
    # tiny "TM", level with the top of "one", right after "ne"
    xh = f1.getbbox("o", anchor="ls")[1]          # top of the small letters of "one" (negative)
    d.text((pad0 + w_o + w_ne + 3 * S, base + xh), "TM", font=f3, fill=(200, 198, 193, 255), anchor="lt")
    im = im.crop(im.getbbox())
    pad = Image.new("RGBA", (im.width + 4 * S, im.height + 4 * S), (0, 0, 0, 0))
    pad.paste(im, (2 * S, 2 * S))
    pad.resize((pad.width // S, pad.height // S), Image.LANCZOS).save(path)


wordmark(os.path.join(out, "one.png"))
text_png("audio player", font(["Inter-Regular.woff", "Inter-Regular.otf"], 24 * S), os.path.join(out, "player.png"), (200, 198, 193, 255), 0.38)
text_png("shutting down", font(["Inter-Light.woff", "Inter-Light.otf"], 20 * S), os.path.join(out, "bye.png"), (130, 128, 124, 255), 0.30)

# a faint hairline (as wide as "the audio player") and a soft light that glides along it
TW = Image.open(os.path.join(out, "player.png")).width
Image.new("RGBA", (TW, 1), (236, 235, 231, 40)).save(os.path.join(out, "track.png"))
G = 110
g = Image.new("RGBA", (G, 1))
for x in range(G):
    a = int(255 * (1 - abs(x - G / 2) / (G / 2)) ** 1.6)
    g.putpixel((x, 0), (236, 235, 231, a))
g.save(os.path.join(out, "glow.png"))
