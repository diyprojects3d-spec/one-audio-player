"""Spectrum tap: ALSA's "file" plugin hands this program a copy of the sound every player sends to "uwout".
It passes the bytes on to the player app over UDP on this computer and never blocks or stops: if nobody listens,
the packets are simply dropped, so the music can never wait for it.
Chunks are always a multiple of 24 bytes, so every packet starts on a whole frame (2 ch x 2/3/4 bytes)."""
import os
import socket
import sys

ADDR = ("127.0.0.1", 5599)
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setblocking(False)
fd = sys.stdin.buffer.fileno()
rest = b""
while True:
    try:
        b = os.read(fd, 8160)
    except InterruptedError:
        continue
    except OSError:
        break                                   # stdin gone: the player closed the device
    if not b:
        break
    try:
        b = rest + b
        n = len(b) - len(b) % 24
        rest = b[n:]
        if n:
            s.sendto(b[:n], ADDR)
    except Exception:
        rest = b""                              # nobody listening / buffer full: drop it, never stop reading
