/* SPDX-License-Identifier: Apache-2.0
 * Diagnostic configfs binder. No authentication, role, driver, or storage changes.
 * The kernel refuses FunctionFS binding until descriptors are ready.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifndef DIAG_TEST
#include <android/log.h>
#define LOG(msg) __android_log_write(ANDROID_LOG_INFO, "lc-diag-usb", msg)
#else
#define LOG(msg) ((void)(msg))
#endif

static const char udc_path[] = "/config/usb_gadget/g1/UDC";
static const char controller[] = "musb-hdrc";

/* 0=bound, 1=not ready yet, -1=permanent failure. Never unbind a gadget. */
static int bind_once(void) {
    char current[128] = {0};
    int fd = open(udc_path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return errno == ENOENT ? 1 : -1;
    ssize_t n = read(fd, current, sizeof(current) - 1);
    int saved = errno;
    close(fd);
    if (n < 0) { errno = saved; return -1; }
    current[strcspn(current, "\n")] = 0;
    if (current[0]) return strcmp(current, controller) == 0 ? 0 : -1;
    fd = open(udc_path, O_WRONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    n = write(fd, controller, sizeof(controller) - 1);
    saved = errno;
    close(fd);
    if (n == (ssize_t)sizeof(controller) - 1) return 0;
    errno = saved;
    /* ENODEV includes FunctionFS descriptors / UDC not yet ready. EBUSY can
     * race a successful bind; next iteration verifies the actual controller. */
    return n < 0 && (saved == ENODEV || saved == EBUSY) ? 1 : -1;
}

static int run_binder(void) {
    struct timespec start, now;
    const struct timespec interval = {.tv_sec = 0, .tv_nsec = 100000000};
    if (clock_gettime(CLOCK_MONOTONIC, &start)) return 1;
    for (;;) {
        int result = bind_once();
        if (result == 0) { LOG("UDC bound; enumeration and authentication unverified"); return 0; }
        if (result < 0) { LOG("binding failed; no unbind or fallback attempted"); return 1; }
        if (clock_gettime(CLOCK_MONOTONIC, &now)) return 1;
        if (now.tv_sec - start.tv_sec >= 30) {
            LOG("30s deadline; no unbind or fallback attempted");
            return 2;
        }
        if (nanosleep(&interval, NULL) && errno != EINTR) return 1;
    }
}

#ifndef DIAG_TEST
int main(void) { return run_binder(); }
#endif
