/* SPDX-License-Identifier: Apache-2.0
 * LC30: genuine supplier predicate before the ORIGINAL service entrypoint.
 * Freestanding AArch64 code; no provider, property, ioctl result or hardware
 * state is fabricated. Called by an audited register-preserving ELF trampoline.
 */
typedef unsigned long u64;
typedef unsigned int u32;
struct card_resources {
    u64 fb_id_ptr, crtc_id_ptr, connector_id_ptr, encoder_id_ptr;
    u32 count_fbs, count_crtcs, count_connectors, count_encoders;
    u32 min_width, max_width, min_height, max_height;
};
struct ts { long sec, nsec; };
_Static_assert(sizeof(struct card_resources) == 64, "DRM GETRESOURCES ABI");
_Static_assert(sizeof(struct ts) == 16, "AArch64 timespec ABI");
static long call(long n, long a, long b, long c, long d, long e) {
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d;
    register long x4 __asm__("x4") = e;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2),
                     "r"(x3), "r"(x4) : "memory", "cc");
    return x0;
}
#define PTR(x) ((long)(x))
static int transient(long result) {
    /* DAC may not yet be applied to a newly published node. Never bypass it. */
    return result == -2 || result == -19 || result == -4 || result == -13;
}
#ifdef LC30_LIGHT
static int read_value(const char *path, int access, u32 *value) {
    char buf[32];
    long fd = call(56, -100, PTR(path), access | 02000000, 0, 0);
    if (fd < 0) return transient(fd) ? 1 : -1;
    long n = call(63, fd, PTR(buf), sizeof(buf), 0, 0);
    long closed = call(57, fd, 0, 0, 0, 0);
    if (closed < 0 || n <= 0 || n == sizeof(buf)) return -1;
    u32 v = 0;
    for (long i = 0; i < n; ++i) {
        if (buf[i] == '\n' && i && i == n - 1) { *value = v; return 0; }
        if (buf[i] < '0' || buf[i] > '9' || v > (0xffffffffU - 9) / 10) return -1;
        v = v * 10 + buf[i] - '0';
    }
    *value = v;
    return 0;
}
static int ready(void) {
    u32 max, current;
    int result = read_value("/sys/class/leds/lcd-backlight/max_brightness", 0, &max);
    if (result) return result;
    if (!max) return -1;
    /* O_RDWR checks real write access; NO brightness write is performed. */
    result = read_value("/sys/class/leds/lcd-backlight/brightness", 2, &current);
    if (result) return result;
    return current <= max ? 0 : -1;
}
#else
static int ready(void) {
    long fd = call(56, -100, PTR("/dev/dri/card0"), 2 | 02000000, 0, 0);
    if (fd < 0) return transient(fd) ? 1 : -1;
    struct card_resources res = {0};
    long result = call(29, fd, 0xc04064a0UL, PTR(&res), 0, 0);
    long closed = call(57, fd, 0, 0, 0, 0);
    if (closed < 0) return -1;
    if (result < 0) return transient(result) ? 1 : -1;
    return res.count_crtcs && res.count_connectors && res.count_encoders ? 0 : 1;
}
#endif
int gate(void) {
    struct ts start_time, now;
    const struct ts interval = {0, 50000000};
    if (call(113, 1, PTR(&start_time), 0, 0, 0) < 0) return 70;
    for (;;) {
        int state = ready();
        if (!state) return 0;
        if (state < 0) return 72;
        if (call(113, 1, PTR(&now), 0, 0, 0) < 0) return 73;
        if (now.sec - start_time.sec > 60 ||
            (now.sec - start_time.sec == 60 && now.nsec >= start_time.nsec)) return 74;
        /* Predicate polling cadence, not an unconditional boot/startup delay. */
        long slept = call(101, PTR(&interval), 0, 0, 0, 0);
        if (slept < 0 && slept != -4) return 75;
    }
}
