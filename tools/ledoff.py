#!/usr/bin/python3
"""LED strip dark and front LED (GPIO 15) off. Runs when the player app stops, e.g. at power-off,
because the Pi keeps 5 V on its pins after shutdown and the strip would keep glowing."""
import fcntl, os, struct, subprocess, time
DEV = "/dev/spidev0.0"
zero = bytes([0b10010010, 0b01001001, 0b00100100])      # one 0x00 byte as SPI bits (100 per bit)
frame = bytes(90) + zero * 3 * 150 + bytes(90)
try:
    if os.path.exists(DEV):
        fd = os.open(DEV, os.O_WRONLY)
        fcntl.ioctl(fd, 0x40046B04, struct.pack("I", 2_400_000))
        for _ in range(3):
            os.write(fd, frame); time.sleep(.02)
        os.close(fd)
except OSError:
    pass
# front LED off only on shutdown/reboot, not on a normal app restart
try:
    st = subprocess.run(["systemctl", "is-system-running"], capture_output=True, text=True).stdout.strip()
    if st == "stopping":
        subprocess.run(["pinctrl", "set", "15", "op", "dl"])
except Exception:
    pass
