/* bttap – a copy of the Bluetooth sound for the spectrum and the VU meters.
 *
 * Loaded into bluealsa-aplay with LD_PRELOAD. It looks at every piece of sound AFTER the program has handed it to
 * ALSA and sends a copy to the player app (a local datagram socket). It is not part of the sound's own way: nothing is
 * changed or delayed, and when nobody listens or the socket is full the copy is simply dropped. (ALSA's "file" plugin,
 * used for the other players, made Bluetooth stutter: there the sound itself had to wait for the copy.)
 *
 * Packet: 20 byte header "UWB1", format, channels, rate, frames still to be played before the END of this piece; then PCM.
 * Build:  zig cc -target aarch64-linux-gnu.2.28 -O2 -shared -fPIC -s -o bttap-aarch64.so bttap.c -ldl  (same for arm) */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <sys/un.h>

typedef struct _snd_pcm snd_pcm_t;
typedef struct _hw hw_t;
#define MAXPCM 8160
#define NAME "uwaudio-bttap"

static long (*r_writei)(snd_pcm_t *, const void *, unsigned long);
static int (*r_delay)(snd_pcm_t *, long *);
static size_t (*r_sizeof)(void);
static int (*r_cur)(snd_pcm_t *, hw_t *);
static int (*r_fmt)(const hw_t *, int *), (*r_ch)(const hw_t *, unsigned *), (*r_rate)(const hw_t *, unsigned *, int *);
static int (*r_width)(int);
static int sk = -1, ok;
static struct sockaddr_un to;
static socklen_t tolen;

__attribute__((constructor)) static void init(void) {
  r_writei = (long (*)(snd_pcm_t *, const void *, unsigned long))dlsym(RTLD_NEXT, "snd_pcm_writei");
  r_delay = (int (*)(snd_pcm_t *, long *))dlsym(RTLD_NEXT, "snd_pcm_delay");
  r_sizeof = (size_t (*)(void))dlsym(RTLD_NEXT, "snd_pcm_hw_params_sizeof");
  r_cur = (int (*)(snd_pcm_t *, hw_t *))dlsym(RTLD_NEXT, "snd_pcm_hw_params_current");
  r_fmt = (int (*)(const hw_t *, int *))dlsym(RTLD_NEXT, "snd_pcm_hw_params_get_format");
  r_ch = (int (*)(const hw_t *, unsigned *))dlsym(RTLD_NEXT, "snd_pcm_hw_params_get_channels");
  r_rate = (int (*)(const hw_t *, unsigned *, int *))dlsym(RTLD_NEXT, "snd_pcm_hw_params_get_rate");
  r_width = (int (*)(int))dlsym(RTLD_NEXT, "snd_pcm_format_physical_width");
  sk = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
  to.sun_family = AF_UNIX;                       /* abstract name: no file, works inside the service's sandbox */
  memcpy(to.sun_path + 1, NAME, sizeof NAME - 1);
  tolen = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + sizeof NAME - 1);
  ok = sk >= 0 && r_delay && r_sizeof && r_cur && r_fmt && r_ch && r_rate && r_width;
}

static void copy(snd_pcm_t *p, const char *buf, long frames) {
  static __thread snd_pcm_t *last;
  static __thread int n, fmt;
  static __thread unsigned ch, rate, fb;
  if (p != last || ++n > 200) {                  /* the format: asked again now and then, a device can be reopened */
    n = 0; last = p; fb = 0;
    hw_t *hw = calloc(1, r_sizeof());
    if (hw && r_cur(p, hw) >= 0 && r_fmt(hw, &fmt) >= 0 && r_ch(hw, &ch) >= 0 && r_rate(hw, &rate, 0) >= 0) {
      int w = r_width(fmt);
      if (w > 0 && ch > 0) fb = (unsigned)w / 8 * ch;
    }
    free(hw);
  }
  if (!fb || fb > 64) return;
  long delay = 0;
  if (r_delay(p, &delay) < 0 || delay < 0) delay = 0;
  long per = MAXPCM / fb;
  for (long at = 0; at < frames; at += per) {
    long k = frames - at < per ? frames - at : per;
    struct { char m[4]; int32_t fmt; uint32_t ch, rate; int32_t delay; } h =
      {{'U', 'W', 'B', '1'}, fmt, ch, rate, (int32_t)(delay - (frames - at - k))};
    struct iovec v[2] = {{&h, sizeof h}, {(void *)(buf + at * fb), (size_t)k * fb}};
    struct msghdr m; memset(&m, 0, sizeof m);
    m.msg_name = &to; m.msg_namelen = tolen; m.msg_iov = v; m.msg_iovlen = 2;
    if (sendmsg(sk, &m, MSG_DONTWAIT | MSG_NOSIGNAL) < 0) return;
  }
}

long snd_pcm_writei(snd_pcm_t *p, const void *buf, unsigned long size) {
  if (!r_writei) { errno = ENOSYS; return -ENOSYS; }
  long r = r_writei(p, buf, size);
  if (ok && r > 0) { int e = errno; copy(p, buf, r); errno = e; }
  return r;
}
