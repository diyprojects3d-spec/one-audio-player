"""Small MPD client (Python standard library only)."""
import socket


class MPDError(Exception):
    pass


class MPD:
    def __init__(self, host="127.0.0.1", port=6600, timeout=5):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.f = self.s.makefile("rb")
        hello = self.f.readline()
        if not hello.startswith(b"OK MPD"):
            raise MPDError("not an MPD server")

    def close(self):
        try:
            self.s.sendall(b"close\n")
        except OSError:
            pass
        self.s.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    @staticmethod
    def _q(arg):
        a = str(arg).replace("\\", "\\\\").replace('"', '\\"')
        return f'"{a}"'

    def _send(self, name, *args):
        self.s.sendall((name + "".join(" " + self._q(a) for a in args) + "\n").encode("utf-8"))

    def _read_pairs(self):
        out = []
        while True:
            line = self.f.readline()
            if not line:
                raise MPDError("connection lost")
            line = line.decode("utf-8", "replace").rstrip("\n")
            if line == "OK":
                return out
            if line.startswith("ACK"):
                raise MPDError(line)
            k, _, v = line.partition(": ")
            out.append((k, v))

    def cmd(self, name, *args):
        self._send(name, *args)
        return self._read_pairs()

    def dict(self, name, *args):
        return dict(self.cmd(name, *args))

    def songs(self, name, *args):
        res, cur = [], None
        for k, v in self.cmd(name, *args):
            if k in ("file", "directory", "playlist"):
                cur = {"file": v} if k == "file" else None
                if cur is not None:
                    res.append(cur)
            elif cur is not None:
                cur.setdefault(k, v)
        return res

    def binary(self, name, uri):
        """albumart / readpicture – read the picture in chunks."""
        data, offset, mime = b"", 0, None
        while True:
            self._send(name, uri, offset)
            size = binlen = None
            while True:
                line = self.f.readline()
                if not line:
                    raise MPDError("connection lost")
                line = line.decode("utf-8", "replace").rstrip("\n")
                if line.startswith("ACK"):
                    raise MPDError(line)
                if line == "OK":
                    return None, None
                k, _, v = line.partition(": ")
                if k == "size":
                    size = int(v)
                elif k == "type":
                    mime = v
                elif k == "binary":
                    binlen = int(v)
                    break
            chunk = self.f.read(binlen)
            self.f.readline()
            if self.f.readline().strip() != b"OK":
                raise MPDError("bad binary reply")
            data += chunk
            offset += binlen
            if size is None or offset >= size or binlen == 0:
                return data, mime
