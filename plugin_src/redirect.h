/* E15 gravel surface: the pure rules, shared by pikes_plugin.c and tests/redirect_harness.c.
 * A gravel run loads a few stage files from their gravel copies in pikes_frontend.nefs (source/build_gravel.py);
 * PIKES_GRAVEL_FILES must equal source/gravel.py REDIRECTED. */
#ifndef PIKES_REDIRECT_H
#define PIKES_REDIRECT_H
#include <stddef.h>
#include <string.h>
#include <stdio.h>

#define PIKES_STAGE_DIR "tracks/locations/usa/pikes_peak/"
#define PIKES_GRAVEL_DIR PIKES_STAGE_DIR "gravel/"
static const char *const PIKES_GRAVEL_FILES[] = {
    "route_0/track.jpk", "route_1/track.jpk", "route_2/track.jpk",
    "route_3/track.jpk", "route_4/track.jpk", "route_5/track.jpk",
};

static int pikes_ieq(const char *a, const char *b)
{
    for (; *a && *b; a++, b++) {
        char x = *a, y = *b;
        if (x >= 'A' && x <= 'Z') x += 32;
        if (y >= 'A' && y <= 'Z') y += 32;
        if (x != y) return 0;
    }
    return *a == *b;
}

/* 1 and the gravel path in out when this is a gravel run and path names one of the redirected stage files. */
static int pikes_redirect_path(const char *path, int gravel, char *out, size_t cap)
{
    size_t n = sizeof PIKES_STAGE_DIR - 1;
    if (!gravel || !path || strlen(path) <= n) return 0;
    char head[sizeof PIKES_STAGE_DIR];
    memcpy(head, path, n); head[n] = 0;
    if (!pikes_ieq(head, PIKES_STAGE_DIR)) return 0;
    const char *rest = path + n;
    for (size_t k = 0; k < sizeof PIKES_GRAVEL_FILES / sizeof *PIKES_GRAVEL_FILES; k++)
        if (pikes_ieq(rest, PIKES_GRAVEL_FILES[k])) {
            int w = snprintf(out, cap, "%s%s", PIKES_GRAVEL_DIR, PIKES_GRAVEL_FILES[k]);
            return w > 0 && (size_t)w < cap;
        }
    return 0;
}

/* The Surface selector's value at the confirm: gravel only for a readable 1 with gravel enabled in the ini. */
static int pikes_road_choice(int readable, int index, int enabled)
{
    return readable && index == 1 && enabled;
}
#endif
