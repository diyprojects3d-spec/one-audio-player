"""Writes an invisible mouse-pointer theme, so the touch screen never shows a pointer.
Usage: python3 nocursor.py /usr/share/icons/uwnone"""
import os, struct, sys

NAMES = """default left_ptr arrow top_left_arrow pointer hand1 hand2 pointing_hand text xterm ibeam
wait watch progress left_ptr_watch half-busy crosshair cross move fleur grab grabbing openhand closedhand
not-allowed no-drop forbidden circle help question_arrow context-menu cell copy alias all-scroll
col-resize row-resize ew-resize ns-resize nesw-resize nwse-resize n-resize s-resize e-resize w-resize
ne-resize nw-resize se-resize sw-resize sb_h_double_arrow sb_v_double_arrow size_hor size_ver
size_bdiag size_fdiag zoom-in zoom-out vertical-text dnd-move dnd-copy dnd-link dnd-none X_cursor
right_ptr center_ptr""".split()


def xcursor(size=24):
    w = h = size
    img = struct.pack("<IIIIIIIII", 36, 0xFFFD0002, size, 1, w, h, 0, 0, 0) + b"\0" * (w * h * 4)
    hdr = struct.pack("<4sIII", b"Xcur", 16, 0x10000, 1)
    toc = struct.pack("<III", 0xFFFD0002, size, 16 + 12)
    return hdr + toc + img


root = sys.argv[1] if len(sys.argv) > 1 else "/usr/share/icons/uwnone"
cur = os.path.join(root, "cursors")
os.makedirs(cur, exist_ok=True)
data = xcursor()
for n in NAMES:
    with open(os.path.join(cur, n), "wb") as f:
        f.write(data)
with open(os.path.join(root, "index.theme"), "w") as f:
    f.write("[Icon Theme]\nName=default\nComment=Invisible pointer\n")
print("invisible pointer theme:", root)
