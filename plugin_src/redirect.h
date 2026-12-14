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

/* The gravel overlay sits on the archive stack right above the Pikes location archive. The game keeps the location
 * mounted from one Pikes run to the next, so when this run's surface differs from what is mounted, the plugin makes
 * the game remount the location (and the overlay with it, or without it). */
static int pikes_overlay_reload(int location_mounted, int overlay_mounted, int gravel_wanted)
{
    return location_mounted && !overlay_mounted != !gravel_wanted;
}

/* The game pops one archive per entry it unloads and knows nothing of the overlay: when the overlay is on top and the
 * game means some other archive (or whatever is on top), the overlay goes first, so the game's pop lands on its own. */
static int pikes_pop_overlay_first(const void *top, const void *overlay, const void *expected)
{
    return overlay && top == overlay && expected != overlay;
}

/* The route table ends with the four tarmac Pikes routes and then their gravel twins in the same order
 * (build_catalogue.py): a tarmac route at index i has its twin at i + 4. Any other index has none (-1); the plugin
 * also checks that both records name the same location and route before it swaps. */
static int pikes_gravel_twin(int index, int count)
{
    return count >= 8 && index >= count - 8 && index < count - 4 ? index + 4 : -1;
}

/* Region records: the stock ones, then Pikes Peak's, then (catalogues with gravel twins) the twins' unlisted one. */
static int pikes_regions_ok(int count, int stock)
{
    return count == stock + 1 || count == stock + 2;
}
#endif
