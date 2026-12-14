/* Pikes Peak plugin for DiRT Rally 2.0 (build 1.18.130.9032, exe timestamp 0x605cbae3).
 *
 * Loaded as XINPUT9_1_0.dll from the game folder. Every XInput call is forwarded to the Windows copy.
 * The plugin never rewrites dirtrally2.exe on disk. In memory it places small detours on functions whose
 * first bytes are checked first; any mismatch disables that detour and is logged.
 *
 * E15 (this version): Surface selector, Tarmac / Gravel, on the Pikes stage select. A gravel run loads the stage's
 *   collision from gravel copies in pikes_frontend.nefs (hk_file_open, redirect.h) and remembers the choice in
 *   pikes_plugin.ini [pikes] last_road; [pikes] gravel=0 keeps every run on tarmac.
 * E14: no co-driver voice during a Pikes session (the game's own replay "mute_co_driver" event;
 *   pikes_plugin.ini [pikes] codriver=1 restores it; hk_audio_post, codriver_mute).
 * E13: the Pikes stage select reopens with the last confirmed Time of day and Conditions (kept in
 *   pikes_plugin.ini [pikes] last_time_of_day / last_conditions; hk_stage_fill).
 * E12: Pikes stage select with Time of day (Dawn/Day/Dusk/Night) and Conditions (clear dry /
 *   cloudy wet) selectors; the chosen cell's conditions preset is set at the Time Trial confirm (pikes_conditions).
 * E11: all classes and cars in the Pikes car select (hk_tt_list).
 * E4:
 *  - Pikes Peak menu: hands the game modified system/screens.bin, flow.bin and states.bin from
 *    _pikes_peak_poc\menu (built by source\build_menu.py) when the loaded originals match menu\replace.txt.
 *    Freeplay's Clubs tile becomes PIKES PEAK and opens a Pikes screen (stage + conditions), then car select.
 *  - On the Pikes screen's confirm, turns the run into a Time Trial (mode 4) on the chosen pikes_peak route.
 *  - Never posts Time Trial times for [block] locations or for any run started from the Pikes screen (E3).
 *  - Logs archive mounts and RaceNet host/path (never headers or bodies).
 * Earlier: E1 Free Roam route swap experiment ([experiment] freeroam_route), E2 Time Trial tracing.
 *
 * The Free Roam Location Conditions mod replaces the Free Roam screen's vtable entry and refuses to load if
 * that entry was already changed. This plugin therefore detours the original handler's code instead, so
 * the two work in either load order.
 */
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#include "redirect.h"

/* ------------------------------------------------------------------ addresses (offsets from image base) */
#define RVA_FREEROAM_CONFIRM  0x2375a0   /* original Free Roam conditions handler (this, const char* event) */
#define RVA_GAME_SETUP        0x559de0   /* returns the global game-setup object */
#define RVA_MOUNT_A           0x7f9af0   /* archive mount (normal) */
#define RVA_MOUNT_B           0x7fa6e0   /* archive mount (plain, used by the Free Roam mod for DirtFish) */
#define RVA_DB                0x1695160  /* pointer to the record catalogue */
#define RVA_MODE_OBJ          0x16951c8  /* pointer to object whose +0x150 is the game mode */
#define ROUTE_TYPE            0xb8e12aaau
#define GS_FREEROAM_ROUTE     0x9aa68
#define GS_FREEROAM_COND      0x9aa78
#define GS_TT_ROUTE           0x320
#define GS_TT_COND            0x330
#define GS_LOCATION           0x98ed0
#define GS_EVENT_KIND         0x98ec8

static uint8_t *g_base;
static char g_dir[MAX_PATH];        /* ...\DiRT Rally 2.0\_pikes_peak_poc\ */
static char g_ini[MAX_PATH];        /* g_dir + pikes_plugin.ini */
static CRITICAL_SECTION g_log_cs;
static int g_log_ready;
static char g_freeroam_route[128];  /* "location_id:route_string" or empty */
static int g_log_mounts = 1;

/* ------------------------------------------------------------------ logging */
static void logf(const char *fmt, ...)
{
    if (!g_log_ready) return;
    char line[1024];
    SYSTEMTIME t; GetLocalTime(&t);
    int n = snprintf(line, sizeof line, "%02d:%02d:%02d.%03d ", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds);
    va_list ap; va_start(ap, fmt);
    n += vsnprintf(line + n, sizeof line - n - 2, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof line - 3) n = sizeof line - 3;
    line[n++] = '\r'; line[n++] = '\n';
    char path[MAX_PATH]; snprintf(path, sizeof path, "%splugin.log", g_dir);
    EnterCriticalSection(&g_log_cs);
    HANDLE h = CreateFileA(path, FILE_APPEND_DATA, FILE_SHARE_READ, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE) { DWORD w; WriteFile(h, line, n, &w, NULL); CloseHandle(h); }
    LeaveCriticalSection(&g_log_cs);
}

/* ------------------------------------------------------------------ safe memory helpers */
static int readable(const void *p, size_t n)
{
    MEMORY_BASIC_INFORMATION m;
    if (!p || !VirtualQuery(p, &m, sizeof m)) return 0;
    if (m.State != MEM_COMMIT || (m.Protect & (PAGE_NOACCESS | PAGE_GUARD))) return 0;
    return (const uint8_t *)p + n <= (const uint8_t *)m.BaseAddress + m.RegionSize;
}
static uint64_t rd64(const void *p) { return readable(p, 8) ? *(const uint64_t *)p : 0; }
static uint32_t rd32(const void *p) { return readable(p, 4) ? *(const uint32_t *)p : 0; }

/* Copies a printable C string from p, or "-" when p is not a readable printable string. */
static const char *str_at(const void *p, char *buf, size_t cap)
{
    size_t i = 0;
    const char *s = (const char *)p;
    if (!readable(s, 1)) { snprintf(buf, cap, "-"); return buf; }
    for (; i + 1 < cap; i++) {
        if (!readable(s + i, 1)) break;
        char c = s[i];
        if (!c) break;
        if (c < 0x20 || c > 0x7e) { snprintf(buf, cap, "-"); return buf; }
        buf[i] = c;
    }
    buf[i] = 0;
    if (!i) snprintf(buf, cap, "-");
    return buf;
}

/* ------------------------------------------------------------------ detours */
static uint8_t *g_near;  /* executable block within +-2 GB of the image */
static size_t g_near_used;

static uint8_t *alloc_near(uint8_t *target)
{
    SYSTEM_INFO si; GetSystemInfo(&si);
    uintptr_t gran = si.dwAllocationGranularity;
    uintptr_t lo = (uintptr_t)g_base & ~(gran - 1);           /* image start */
    uintptr_t hi = ((uintptr_t)g_base + 0x2255000 + gran) & ~(gran - 1);  /* first granule after the image */
    (void)target;
    for (int dir = -1; dir <= 1; dir += 2) {
        for (uintptr_t step = 1; step < 0x6000; step++) {   /* up to about 1.5 GB away from the image */
            uintptr_t a = dir < 0 ? lo - step * gran : hi + (step - 1) * gran;
            MEMORY_BASIC_INFORMATION m;
            if (!VirtualQuery((void *)a, &m, sizeof m)) continue;
            if (m.State != MEM_FREE) continue;
            void *p = VirtualAlloc((void *)a, 0x1000, MEM_RESERVE | MEM_COMMIT, PAGE_EXECUTE_READWRITE);
            if (p) return p;
        }
    }
    return NULL;
}

/* Replaces the first `copy` bytes at target (which must equal `expect`, must hold whole instructions and no
 * RIP-relative operands, and be >= 5) with a jump to hook. Returns a trampoline that runs the original. */
static void *detour(uint32_t rva, const uint8_t *expect, size_t copy, void *hook, const char *name)
{
    uint8_t *target = g_base + rva;
    if (copy < 5 || !readable(target, copy) || memcmp(target, expect, copy) != 0) {
        logf("detour %s skipped: unexpected bytes at +0x%x", name, rva);
        return NULL;
    }
    if (!g_near && !(g_near = alloc_near(target))) { logf("detour %s skipped: no memory near the image", name); return NULL; }
    if (g_near_used + 64 > 0x1000) { logf("detour %s skipped: near block full", name); return NULL; }
    uint8_t *relay = g_near + g_near_used, *tramp = relay + 16;
    g_near_used += 64;
    relay[0] = 0xFF; relay[1] = 0x25; memset(relay + 2, 0, 4); memcpy(relay + 6, &hook, 8);
    memcpy(tramp, target, copy);
    uint8_t *back = target + copy;
    tramp[copy] = 0xFF; tramp[copy + 1] = 0x25; memset(tramp + copy + 2, 0, 4); memcpy(tramp + copy + 6, &back, 8);
    int64_t rel = (int64_t)(relay - (target + 5));
    if (rel < INT32_MIN || rel > INT32_MAX) { logf("detour %s skipped: relay out of range", name); return NULL; }
    DWORD old;
    if (!VirtualProtect(target, copy, PAGE_EXECUTE_READWRITE, &old)) { logf("detour %s skipped: VirtualProtect failed", name); return NULL; }
    uint8_t patch[16]; memset(patch, 0x90, sizeof patch);
    patch[0] = 0xE9; int32_t r32 = (int32_t)rel; memcpy(patch + 1, &r32, 4);
    memcpy(target, patch, copy);
    VirtualProtect(target, copy, old, &old);
    FlushInstructionCache(GetCurrentProcess(), target, copy);
    FlushInstructionCache(GetCurrentProcess(), g_near, 0x1000);
    logf("detour %s installed at +0x%x", name, rva);
    return tramp;
}

/* ------------------------------------------------------------------ catalogue */
typedef struct { uint64_t *records; int count; } table_t;

static table_t find_table(uint32_t type)
{
    table_t t = {0, 0};
    uint8_t *db = (uint8_t *)rd64(g_base + RVA_DB);
    if (!db) return t;
    for (uint8_t *b = (uint8_t *)rd64(db + 0x38); b; b = (uint8_t *)rd64(b + 0x18)) {
        for (uint64_t *n = (uint64_t *)rd64(b + 0x20); n; n = (uint64_t *)rd64(n)) {
            uint8_t *desc = (uint8_t *)rd64(n + 1);
            if (desc && rd32(desc + 0x18) == type && rd32(n + 2) != 0) {
                t.records = (uint64_t *)rd64(n + 3);
                t.count = (int)rd32(n + 2);
                return t;
            }
        }
    }
    return t;
}

/* A route handle points at an 8-byte slot holding the record pointer. */
static void route_strings(uint64_t *handle, char *loc, char *route, char *title, size_t cap)
{
    uint8_t *rec = (uint8_t *)rd64(handle);
    str_at((void *)rd64(rec + 0x10), loc, cap);
    str_at((void *)rd64(rec + 0x60), route, cap);
    str_at((void *)rd64(rec + 0x70), title, cap);
}

static int g_catalogue_logged;
static void log_catalogue(void)
{
    if (g_catalogue_logged) return;
    g_catalogue_logged = 1;
    table_t t = find_table(ROUTE_TYPE);
    logf("route table: %d records at %p", t.count, (void *)t.records);
    char a[96], b[96], c[96];
    for (int i = 0; t.records && i < t.count && i < 600; i++) {
        uint64_t *h = t.records + i;
        route_strings(h, a, b, c, sizeof a);
        logf("  route[%d] handle=%p loc=%s route=%s title=%s", i, (void *)h, a, b, c);
    }
}

static uint64_t *find_route(const char *spec)
{
    char want_loc[96], want_route[96];
    const char *colon = strchr(spec, ':');
    if (!colon) return NULL;
    snprintf(want_loc, sizeof want_loc, "%.*s", (int)(colon - spec), spec);
    snprintf(want_route, sizeof want_route, "%s", colon + 1);
    table_t t = find_table(ROUTE_TYPE);
    char a[96], b[96], c[96];
    for (int i = 0; t.records && i < t.count; i++) {
        route_strings(t.records + i, a, b, c, sizeof a);
        if (strstr(a, want_loc) && strcmp(b, want_route) == 0) return t.records + i;
    }
    return NULL;
}

/* E16: the gravel twin of a tarmac Pikes route (catalogue: four tarmac routes, then their twins with surface 2 and
 * an unlisted region; pikes_gravel_twin). NULL, logged, when the record there is not the same location and route. */
static uint64_t *gravel_route_of(uint64_t *tarmac)
{
    table_t t = find_table(ROUTE_TYPE);
    if (!tarmac || !t.records) return NULL;
    long long i = tarmac - t.records;
    int j = i >= 0 && i < t.count ? pikes_gravel_twin((int)i, t.count) : -1;
    char a[96], b[96], c[96], a2[96], b2[96], c2[96];
    route_strings(tarmac, a, b, c, sizeof a);
    if (j < 0) { logf("  gravel: route %s:%s (#%lld of %d) has no gravel twin", a, b, i, t.count); return NULL; }
    route_strings(t.records + j, a2, b2, c2, sizeof a2);
    if (strcmp(a, a2) || strcmp(b, b2) || strcmp(c, c2) || strcmp(a, "pikes_peak")) {
        logf("  gravel: record #%d is %s:%s, not the twin of %s:%s", j, a2, b2, a, b);
        return NULL;
    }
    return t.records + j;
}

/* ------------------------------------------------------------------ hooks */
typedef char (*confirm_fn)(void *self, const char *event);
static confirm_fn o_confirm;
typedef uint8_t *(*setup_fn)(void);

static void log_route(const char *what, uint64_t *h)
{
    char a[96], b[96], c[96];
    if (!h) { logf("%s: null", what); return; }
    route_strings(h, a, b, c, sizeof a);
    logf("%s: handle=%p loc=%s route=%s title=%s", what, (void *)h, a, b, c);
}

static int read_screen_int(void *state, const char *path, int *out);
static int write_screen_int(void *state, const char *path, int value);
static void pikes_launch(int stage);

static char hk_confirm(void *self, const char *event)
{
    /* Only the Pikes Peak screen declares pikes_stage_index, so a successful read identifies it. Read it before
     * the original handler runs, while the screen data certainly exists. */
    int stage = -1;
    int is_confirm = event && readable(event, 8) && strcmp(event, "confirm") == 0;
    if (is_confirm && !read_screen_int(self, "pikes_stage_index", &stage)) stage = -1;
    char r = o_confirm(self, event);
    if (!r || !is_confirm) return r;
    if (stage >= 0) { pikes_launch(stage); return r; }
    uint8_t *gs = ((setup_fn)(g_base + RVA_GAME_SETUP))();
    uint8_t *mode_obj = (uint8_t *)rd64(g_base + RVA_MODE_OBJ);
    logf("Free Roam confirm: game setup %p, mode %u, event kind %u", gs, mode_obj ? rd32(mode_obj + 0x150) : 0, rd32(gs + GS_EVENT_KIND));
    log_route("  free roam route (+0x9aa68)", (uint64_t *)rd64(gs + GS_FREEROAM_ROUTE));
    logf("  free roam conditions (+0x9aa78) %p, time trial route (+0x320) %p, location (+0x98ed0) %p",
         (void *)rd64(gs + GS_FREEROAM_COND), (void *)rd64(gs + GS_TT_ROUTE), (void *)rd64(gs + GS_LOCATION));
    log_catalogue();
    if (g_freeroam_route[0]) {
        uint64_t *h = find_route(g_freeroam_route);
        if (h) {
            *(uint64_t **)(gs + GS_FREEROAM_ROUTE) = h;
            log_route("  EXPERIMENT: free roam route replaced with", h);
        } else {
            logf("  EXPERIMENT: route %s not found; Free Roam left unchanged", g_freeroam_route);
        }
    }
    return r;
}

typedef uint64_t (*mount_fn)(void *a, const char *name, uint64_t c, uint64_t d, uint64_t e);
static mount_fn o_mount_a, o_mount_b;

/* ---- Pikes Peak is its own location, "pikes_peak" (E8).
 * The catalogue the plugin serves (pikes_frontend.nefs: catalogues/base.ctpk) adds location 181 and routes 669-672,
 * so the game itself loads and unloads Pikes like any other location; New England is never touched. The game then
 * asks for locations/usa__pikes_peak.nefs; that archive lives in _pikes_peak_poc\pikes\, so its mount is
 * redirected there (the file keeps that exact name: its header names its own data volume). */
static volatile LONG g_pikes_session;  /* a Pikes Peak run was set up from the Pikes screen; cleared at the main menu */
#define PIKES_LOCATION "pikes_peak"
#define PIKES_ARCHIVE_GAME "/locations/usa__pikes_peak.nefs"
#define PIKES_ARCHIVE_POC "00000000:/_pikes_peak_poc/pikes/usa__pikes_peak.nefs"

static const char *pikes_redirect(const char *name, const char *s)
{
    if (!strstr(s, PIKES_ARCHIVE_GAME)) return name;
    char file[MAX_PATH]; snprintf(file, sizeof file, "%spikes\\usa__pikes_peak.nefs", g_dir);
    if (GetFileAttributesA(file) == INVALID_FILE_ATTRIBUTES) { logf("Pikes Peak: %s not found", file); return name; }
    logf("Pikes Peak: location archive %s -> %s", s, PIKES_ARCHIVE_POC);
    return PIKES_ARCHIVE_POC;
}

static uint64_t hk_mount_a(void *a, const char *name, uint64_t c, uint64_t d, uint64_t e)
{
    char s[200];
    str_at(name, s, sizeof s);
    uint64_t r = o_mount_a(a, pikes_redirect(name, s), c, d, e);
    if (g_log_mounts) logf("mount A %s -> %llu", s, (unsigned long long)r);
    return r;
}

#define RVA_MOUNT_EXE 0x819f20  /* (fs, header, header size, secondary, u32, char *name, u8, out handle, u64): logging only */
typedef uint64_t (*mount_exe_fn)(void *fs, void *hdr, uint64_t size, void *sec, uint64_t a5, const char *name,
                                 uint64_t a7, void *out, uint64_t a9);
static mount_exe_fn o_mount_exe;
static uint64_t hk_mount_exe(void *fs, void *hdr, uint64_t size, void *sec, uint64_t a5, const char *name,
                             uint64_t a7, void *out, uint64_t a9)
{
    uint64_t r = o_mount_exe(fs, hdr, size, sec, a5, name, a7, out, a9);
    char s[200];
    if (g_log_mounts) logf("mount exe-headed %s, header +0x%llx -> %llu", str_at(name, s, sizeof s),
                           (unsigned long long)((uint8_t *)hdr - g_base), (unsigned long long)r);
    return r;
}

/* Install-chunk availability check (this, a, b): formats "%s__%s.nefs" and waits (Sleep loop in its caller) until
 * the chunk is installed. It answers "available" at once unless chunked install is active (this+0xc0), which it
 * should not be on PC; logged, and forced to "available" for Pikes Peak names as a safety net against a hang. */
#define RVA_CONTENT_CHECK 0x5df3c0
typedef char (*content_check_fn)(void *self, const char *a, const char *b);
static content_check_fn o_content_check;
static volatile LONG g_content_logged;
static char hk_content_check(void *self, const char *a, const char *b)
{
    char r = o_content_check(self, a, b);
    char sa[96], sb[96];
    str_at(a, sa, sizeof sa);
    if (b) str_at(b, sb, sizeof sb); else snprintf(sb, sizeof sb, "tiles");
    int pikes = strstr(sa, PIKES_LOCATION) || strstr(sb, PIKES_LOCATION);
    if (pikes || InterlockedIncrement(&g_content_logged) <= 20)
        logf("content check %s__%s.nefs -> %d%s", sa, sb, r, pikes && !r ? " (forced available)" : "");
    return pikes ? 1 : r;
}
static int g_frontend_archive = 1;      /* [frontend] archive: mount _pikes_peak_poc\pikes_frontend.nefs */
static volatile LONG g_frontend_mounted;
/* [frontend] order: late (default) = at the first menu-file load, after the archives whose headers live in the exe
 * (game_1.dat, game_2*.dat); before / after = around game.nefs (E5b / E5: game_1.dat's copy still won). The startup
 * code (0x1403a4280) mounts game.nefs first and the exe-headed patch archives after it, and a patch overrides
 * game.nefs, so the last mount wins. */
static int g_frontend_order;            /* 0 late, 1 before game.nefs, 2 after game.nefs */
static void *g_mount_fs;                /* first argument of the game's own game.nefs mount */
static uint64_t g_frontend_handle;      /* the mount writes the new archive's handle here (4th argument) */

static void mount_frontend(void *a, const char *when)
{
    if (!a || InterlockedExchange(&g_frontend_mounted, 1)) return;
    char file[MAX_PATH]; snprintf(file, sizeof file, "%spikes_frontend.nefs", g_dir);
    if (GetFileAttributesA(file) == INVALID_FILE_ATTRIBUTES) { logf("frontend: %s not found; not mounted", file); return; }
    uint64_t r2 = o_mount_b(a, "00000000:/_pikes_peak_poc/pikes_frontend.nefs", 0, (uint64_t)&g_frontend_handle, 0);
    logf("frontend: mounted _pikes_peak_poc/pikes_frontend.nefs %s -> %llu (handle %llx)", when, (unsigned long long)r2,
         (unsigned long long)g_frontend_handle);
}

/* E16: the gravel overlay (pikes/usa__pikes_peak_gravel.nefs: tracksplit.pssg and the route_N/routesplit.pssg files
 * with the gravel road look, at the stage's own paths). Big level files are read straight from the mounted archives,
 * not through the file open the jpk redirect uses, so gravel runs mount the overlay right above the Pikes location
 * archive, where the last mount wins. The game's location loader (0x505ae0) keeps a list of what it mounted and pops
 * one archive per entry it unloads (0x822d90); it keeps the location mounted from one run to the next. */
#define RVA_LOC_LOADER 0x505ae0   /* (loader): desired entries at +0x80 (list head, next at +8), path at entry+0x58,
                                   * entry+0x14 bit 4 = remount this entry and everything after it */
#define RVA_ARCH_POP   0x822d90   /* (fs, expected or 0) -> 0: pops the top archive of fs+0x38's vector */
#define GRAVEL_OVERLAY_FILE "pikes\\usa__pikes_peak_gravel.nefs"
#define GRAVEL_OVERLAY_GAME "00000000:/_pikes_peak_poc/pikes/usa__pikes_peak_gravel.nefs"
static volatile LONG g_gravel;          /* this run's surface (set at the Time Trial confirm, cleared at the main menu) */
static void *g_loc_arch, *g_overlay_arch;
static uint8_t *g_remount_entry;        /* the loader entry the plugin marked for a remount */
typedef int (*arch_pop_fn)(void *fs, void *expected);
static arch_pop_fn o_arch_pop;
typedef void (*loc_loader_fn)(uint8_t *self);
static loc_loader_fn o_loc_loader;

static void *archive_top(void *fs)
{
    uint8_t *vec = (uint8_t *)rd64((uint8_t *)fs + 0x38);
    uint64_t b = vec ? rd64(vec + 8) : 0, e = vec ? rd64(vec + 0x10) : 0;
    return b && e > b ? (void *)rd64((void *)(e - 8)) : NULL;
}

static int hk_arch_pop(void *fs, void *expected)
{
    if (fs && fs == g_mount_fs && pikes_pop_overlay_first(archive_top(fs), g_overlay_arch, expected)) {
        int r0 = o_arch_pop(fs, g_overlay_arch);
        logf("gravel overlay unmounted -> %d", r0);
        if (r0 == 0) g_overlay_arch = NULL;
    }
    void *top = fs && fs == g_mount_fs ? archive_top(fs) : NULL;
    int r = o_arch_pop(fs, expected);
    if (r == 0 && top && top == g_loc_arch) { g_loc_arch = NULL; logf("Pikes location archive unmounted"); }
    return r;
}

static void hk_loc_loader(uint8_t *self)
{
    if (self && o_arch_pop && g_pikes_session && !g_remount_entry &&
        pikes_overlay_reload(g_loc_arch != NULL, g_overlay_arch != NULL, g_gravel != 0)) {
        uint8_t *head = self + 0x80;
        int k = 0;
        for (uint8_t *n = (uint8_t *)rd64(self + 0x88); n && n != head && k < 256; n = (uint8_t *)rd64(n + 8), k++) {
            char path[200];
            if (!strstr(str_at(n + 0x58, path, sizeof path), PIKES_ARCHIVE_GAME) || !readable(n + 0x14, 1)) continue;
            n[0x14] |= 4;
            g_remount_entry = n;
            logf("Pikes surface changed to %s: the location archive is remounted for this run", g_gravel ? "Gravel" : "Tarmac");
            break;
        }
    }
    o_loc_loader(self);
}

static void mount_gravel_overlay(void *fs, uint64_t c, uint64_t e)
{
    char file[MAX_PATH]; snprintf(file, sizeof file, "%s" GRAVEL_OVERLAY_FILE, g_dir);
    if (GetFileAttributesA(file) == INVALID_FILE_ATTRIBUTES) { logf("gravel overlay: %s not found; road looks like tarmac", file); return; }
    void *arch = NULL;
    uint64_t r = o_mount_b(fs, GRAVEL_OVERLAY_GAME, c, (uint64_t)&arch, e);
    if (r == 0 && arch) g_overlay_arch = arch;
    logf("gravel overlay mounted -> %llu", (unsigned long long)r);
}

static uint64_t hk_mount_b(void *a, const char *name, uint64_t c, uint64_t d, uint64_t e)
{
    char s[200];
    str_at(name, s, sizeof s);
    int is_game = g_frontend_archive && strstr(s, "/game/game.nefs") != NULL;
    if (is_game) g_mount_fs = a;
    if (is_game && g_frontend_order == 1) mount_frontend(a, "before game.nefs");
    int is_pikes = strstr(s, PIKES_ARCHIVE_GAME) != NULL;
    if (is_pikes && g_remount_entry) { g_remount_entry[0x14] &= (uint8_t)~4; g_remount_entry = NULL; }
    uint64_t r = o_mount_b(a, pikes_redirect(name, s), c, d, e);
    if (is_pikes && r == 0 && d) {
        g_loc_arch = (void *)rd64((void *)d);
        g_overlay_arch = NULL;
        if (a == g_mount_fs && o_arch_pop && o_loc_loader && g_gravel && g_pikes_session) mount_gravel_overlay(a, c, e);
    }
    if (g_log_mounts) logf("mount B %s (args %llx %llx %llx) -> %llu", s, (unsigned long long)c, (unsigned long long)d,
                           (unsigned long long)e, (unsigned long long)r);
    if (is_game && g_frontend_order == 2) mount_frontend(a, "after game.nefs");
    return r;
}

/* ------------------------------------------------------------------ E2: Time Trial and flow tracing */
#define RVA_TT_CONFIRM   0x374da0   /* Time Trial stage confirm: writes gs+0x320/+0x330/+0x339/+0x98ec8 */
#define RVA_STATE_ENTER  0x2768c0   /* base state enter (this, arg), called first by derived enters */

/* Locations whose Time Trial times must never be posted (pikes_plugin.ini [block] locations, comma list). */
static char g_block_locs[256] = "pikes_peak";   /* plus the Pikes session flag; New England uploads normally */
static volatile LONG g_block_session;   /* set by a Time Trial confirm on a blocked location, cleared at the main menu */

static int loc_blocked(const char *loc)
{
    if (!loc || !loc[0] || loc[0] == '-') return 0;
    const char *p = g_block_locs;
    size_t n = strlen(loc);
    while (*p) {
        while (*p == ',' || *p == ' ') p++;
        const char *e = p; while (*e && *e != ',') e++;
        size_t m = (size_t)(e - p); while (m && p[m - 1] == ' ') m--;
        if (m == n && strncmp(p, loc, n) == 0) return 1;
        p = e;
    }
    return 0;
}

/* Reference values from a real Time Trial confirm, to compare with what the Pikes launch writes. */
static void log_tt_reference(uint8_t *gs, uint64_t *route);

/* E12: stage conditions. The stock stage select offers only the two presets of the region's 0xf183ad33 record, so
 * the Pikes stage select (tt_stage_select_pikes, build_menu.py) has Time of day and Conditions selectors instead.
 * After the Time Trial confirm (which wrote gs+0x330 from the stock list) the chosen cell's preset replaces it.
 * A preset (type 0x0b779432) picks lighting_<time>_<surface>_00.xml from the stage archive by its time code; the
 * three Pikes lacked (sunset dry, dusk wet, night wet) are borrowed in objects21 (build_lighting.py). */
#define CONDITIONS_TYPE 0x0b779432ull
static const int PIKES_PRESET[4][2] = {   /* [Dawn, Day, Dusk, Night][Clear/dry, Cloudy/wet] */
    {47, 46},   /* sunrise_dry, sunrise_wet */
    {1, 11},    /* midday_dry, midday_wet */
    {4, 8},     /* dusk_dry, dusk_wet */
    {3, 15},    /* night_dry, night_wet */
};
static const char *const PIKES_TOD_NAME[4] = {"Dawn", "Day", "Dusk", "Night"};
static const char *const PIKES_SURFACE_NAME[2] = {"Clear, dry", "Cloudy, wet"};
/* E13: the last confirmed choice, restored whenever the Pikes stage select opens (the screen's own defaults are
 * Day / Clear). Kept in pikes_plugin.ini [pikes] last_time_of_day / last_conditions across game restarts. */
static int g_last_time = 1, g_last_surface = 0;
/* E15: Surface. g_gravel is this run's choice (set at the Time Trial confirm, cleared at the main menu). */
static int g_last_road = 0, g_gravel_enabled = 1, g_diag_vfs = 0;
static volatile LONG g_gravel_logged;
static const char *const PIKES_ROAD_NAME[2] = {"Tarmac", "Gravel"};
static void remember_road(int r)
{
    g_last_road = r;
    char v[8]; snprintf(v, sizeof v, "%d", r); WritePrivateProfileStringA("pikes", "last_road", v, g_ini);
}
static void pikes_road(void *state)
{
    int r = -1;
    int readable = read_screen_int(state, "pikes_road_index", &r);
    int gravel = pikes_road_choice(readable, r, g_gravel_enabled);
    InterlockedExchange(&g_gravel, gravel);
    InterlockedExchange(&g_gravel_logged, 0);
    if (!readable || r < 0 || r > 1) {
        logf("  Pikes surface: not readable (readable %d, index %d); tarmac", readable, r);
        return;
    }
    remember_road(r);
    logf("  Pikes surface: %s%s", PIKES_ROAD_NAME[gravel], r == 1 && !gravel ? " (Gravel chosen, but [pikes] gravel=0)" : "");
}
static void remember_conditions(int t, int s)
{
    g_last_time = t; g_last_surface = s;
    char v[8];
    snprintf(v, sizeof v, "%d", t); WritePrivateProfileStringA("pikes", "last_time_of_day", v, g_ini);
    snprintf(v, sizeof v, "%d", s); WritePrivateProfileStringA("pikes", "last_conditions", v, g_ini);
}
static void pikes_conditions(void *state, uint8_t *gs)
{
    pikes_road(state);
    if (g_gravel) {                     /* E16: gravel's own route record: gravel tyres, bests and ghosts */
        uint64_t *twin = gravel_route_of((uint64_t *)rd64(gs + GS_TT_ROUTE));
        if (twin) { *(uint64_t **)(gs + GS_TT_ROUTE) = twin; log_route("  gravel route (+0x320)", twin); }
        else { InterlockedExchange(&g_gravel, 0); logf("  gravel: no gravel route record; this run is tarmac"); }
    }
    int t = -1, s = -1;
    if (!read_screen_int(state, "pikes_time_index", &t) || !read_screen_int(state, "pikes_surface_index", &s)) {
        logf("  Pikes conditions: selectors not readable (time %d, surface %d); the stage select's own choice stays", t, s);
        return;
    }
    if (t < 0 || t > 3 || s < 0 || s > 1) {
        logf("  Pikes conditions: index out of range (time %d, surface %d); the stage select's own choice stays", t, s);
        return;
    }
    int id = PIKES_PRESET[t][s];
    void *db = (void *)rd64(g_base + RVA_DB);
    uint64_t *h = db ? ((uint64_t *(*)(void *, uint64_t, uint64_t))(g_base + 0x0e89a0))(db, (uint64_t)id | (CONDITIONS_TYPE << 32), 0)  /* RVA_DB_LOOKUP */ : NULL;
    if (!h) { logf("  Pikes conditions: %s / %s -> preset %d not in the catalogue; the stage select's own choice stays",
                   PIKES_TOD_NAME[t], PIKES_SURFACE_NAME[s], id); return; }
    *(uint64_t **)(gs + GS_TT_COND) = h;
    logf("  Pikes conditions: %s / %s -> preset %d (%p)", PIKES_TOD_NAME[t], PIKES_SURFACE_NAME[s], id, (void *)h);
    remember_conditions(t, s);
}

/* Stage select vtable slot 16 (this): fills the screen's data. The base enter (0x1402d2040) calls it once per visit,
 * right after opening the screen. The Pikes screen declares no defaults for its two selectors (an SBDataDeclarator
 * applied them after this point and reset the choice, E13 first try): the plugin creates both values here, set to
 * the last confirmed choice, as the stage select does for its own location_conditions_index. Only during a Pikes
 * session: the stock Time Trial stage select is reached through the main menu, which ends the session (at worst two
 * unused values would be created there). */
#define RVA_STAGE_SELECT_FILL 0x355060
typedef void (*stage_fill_fn)(void *self);
static stage_fill_fn o_stage_fill;
static void hk_stage_fill(void *self)
{
    o_stage_fill(self);
    if (!g_pikes_session) return;
    int ok = write_screen_int(self, "pikes_time_index", g_last_time) &&
             write_screen_int(self, "pikes_surface_index", g_last_surface) &&
             write_screen_int(self, "pikes_road_index", g_last_road);
    int t = -1, s = -1;
    read_screen_int(self, "pikes_time_index", &t); read_screen_int(self, "pikes_surface_index", &s);
    int r = -1; read_screen_int(self, "pikes_road_index", &r);
    logf("Pikes stage select: selectors set to the last choice %s / %s / %s (%s; read back %d / %d / %d)",
         PIKES_TOD_NAME[g_last_time], PIKES_SURFACE_NAME[g_last_surface], PIKES_ROAD_NAME[g_last_road],
         ok ? "ok" : "FAILED", t, s, r);
}

typedef void (*tt_confirm_fn)(void *self);
static tt_confirm_fn o_tt_confirm;
static void hk_tt_confirm(void *self)
{
    o_tt_confirm(self);
    uint8_t *gs = ((setup_fn)(g_base + RVA_GAME_SETUP))();
    uint8_t *mode_obj = (uint8_t *)rd64(g_base + RVA_MODE_OBJ);
    logf("Time Trial confirm: mode %u, gs+0x9aa40 %u, event kind %u, flag+0x339 %u",
         mode_obj ? rd32(mode_obj + 0x150) : 0, rd32(gs + 0x9aa40), rd32(gs + GS_EVENT_KIND), gs[0x339]);
    uint64_t *route = (uint64_t *)rd64(gs + GS_TT_ROUTE);
    log_route("  time trial route (+0x320)", route);
    logf("  conditions (+0x330) %p, location (+0x98ed0) %p", (void *)rd64(gs + GS_TT_COND), (void *)rd64(gs + GS_LOCATION));
    log_tt_reference(gs, route);
    char a[96], b[96], c[96];
    if (route) route_strings(route, a, b, c, sizeof a); else a[0] = 0;
    LONG on = loc_blocked(a);
    InterlockedExchange(&g_block_session, on);
    logf("  upload block for this session: %s", on ? "ON" : "off");
    if (g_pikes_session) pikes_conditions(self, gs);
}

/* TimeTrial.PostTime is created only by this method (this, laptime record, p3, int *time, p5, p6). It already
 * returns 0 without creating a request when a post is pending or the time is 0; the block uses that path. */
#define RVA_POST_TIME   0x141060
#define RVA_DB_LOOKUP   0x0e89a0   /* (catalogue, index | type<<32, 0) -> record handle */
#define RVA_MAIN_MENU_ENTER 0x30fcf0
#define LAPTIME_TYPE    0x7245e185ull
typedef uint32_t (*post_time_fn)(void *self, uint8_t *lap, void *p3, int *time, void *p5, void *p6);
typedef uint64_t *(*db_lookup_fn)(void *db, uint64_t key, uint64_t z);
static post_time_fn o_post_time;
static volatile LONG g_blocked_count;
static uint32_t hk_post_time(void *self, uint8_t *lap, void *p3, int *time, void *p5, void *p6)
{
    uint32_t id = lap ? rd32(lap + 0xc) : 0;
    uint64_t *h = NULL;
    void *db = (void *)rd64(g_base + RVA_DB);
    if (db && lap) h = ((db_lookup_fn)(g_base + RVA_DB_LOOKUP))(db, (uint64_t)id | (LAPTIME_TYPE << 32), 0);
    char a[96] = "-", b[96] = "-", c[96] = "-";
    if (h && readable(h, 8)) route_strings(h, a, b, c, sizeof a);
    int by_record = loc_blocked(a);
    int by_session = g_block_session != 0;
    logf("TimeTrial.PostTime: record id %u -> handle %p loc=%s route=%s title=%s, time %d; session block %d, record block %d",
         id, (void *)h, a, b, c, time && readable(time, 4) ? *time : -1, by_session, by_record);
    if (by_record || by_session) {
        InterlockedIncrement(&g_blocked_count);
        logf("  BLOCKED: no TimeTrial.PostTime request created (%ld blocked so far)", g_blocked_count);
        return 0;
    }
    return o_post_time(self, lap, p3, time, p5, p6);
}

/* ------------------------------------------------------------------ E14: no co-driver on Pikes Peak */
/* Global audio events by name go through 0x140b0a4e0 (audio system, const char *event), which posts the Wwise
 * event with no game object. The replay screen's co-driver toggle (data codriver_calls_enabled, 0x14050a320) posts
 * "mute_co_driver" / "unmute_co_driver" through it, and leaving the replay (0x140502910) posts "unmute_co_driver".
 * The audio system is *(*(*0x141695150 + 8) + 8 * *(int *)0x141693fa4), as those callers read it.
 * During a Pikes session the plugin posts "mute_co_driver" at every state enter (so it also lands after the stage
 * has loaded) and turns the game's own "unmute_co_driver" into "mute_co_driver"; when the session ends at the
 * main menu it posts "unmute_co_driver" once. Switch: pikes_plugin.ini [pikes] codriver (0 = silent, default). */
#define RVA_AUDIO_POST     0xb0a4e0
#define RVA_SYSTEMS        0x1695150
#define RVA_AUDIO_INDEX    0x1693fa4
#define RVA_STR_UNMUTE_CD  0x127efc8   /* "unmute_co_driver", the only string the game passes for it */
#define RVA_STR_MUTE_CD    0x127f110   /* "mute_co_driver" */
typedef void (*audio_post_fn)(void *sys, const char *event);
static audio_post_fn o_audio_post;
static int g_codriver = 0;              /* [pikes] codriver: 0 = no co-driver on Pikes Peak, 1 = stock */
static volatile LONG g_cd_muted;
static volatile LONG g_cd_swapped;

static void *audio_system(void)
{
    uint8_t *mgr = (uint8_t *)rd64(g_base + RVA_SYSTEMS);
    uint8_t *arr = mgr ? (uint8_t *)rd64(mgr + 8) : NULL;
    int idx = (int)rd32(g_base + RVA_AUDIO_INDEX);
    if (!arr || idx < 0 || idx > 0x10000) return NULL;
    return (void *)rd64(arr + 8 * (size_t)idx);
}

static void codriver_mute(int mute, const char *why)
{
    if (!o_audio_post) return;
    void *sys = audio_system();
    if (!sys) { logf("co-driver: audio system not found (%s)", why); return; }
    o_audio_post(sys, (const char *)(g_base + (mute ? RVA_STR_MUTE_CD : RVA_STR_UNMUTE_CD)));
    if (InterlockedExchange(&g_cd_muted, mute) != mute) logf("co-driver %s (%s)", mute ? "muted" : "unmuted", why);
}

static void hk_audio_post(void *sys, const char *event)
{
    if (!g_codriver && g_pikes_session && event == (const char *)(g_base + RVA_STR_UNMUTE_CD)) {
        event = (const char *)(g_base + RVA_STR_MUTE_CD);
        if (InterlockedIncrement(&g_cd_swapped) <= 20) logf("co-driver: game's unmute kept muted (Pikes session)");
    }
    o_audio_post(sys, event);
}

typedef void (*menu_enter_fn)(void *self, void *arg);
static menu_enter_fn o_menu_enter;
static void hk_menu_enter(void *self, void *arg)
{
    if (InterlockedExchange(&g_block_session, 0)) logf("main menu: upload block session ended");
    if (InterlockedExchange(&g_pikes_session, 0)) logf("main menu: Pikes Peak session ended");
    if (g_cd_muted) codriver_mute(0, "main menu");
    InterlockedExchange(&g_gravel, 0);
    g_remount_entry = NULL;
    o_menu_enter(self, arg);
}

/* ------------------------------------------------------------------ E4: Pikes Peak menu and launch */
/* Catalogue bucket holding a handle (handles are slots inside a bucket's record array). */
static uint32_t bucket_of(const void *handle, int *index)
{
    uint8_t *db = (uint8_t *)rd64(g_base + RVA_DB);
    for (uint8_t *b = db ? (uint8_t *)rd64(db + 0x38) : NULL; b; b = (uint8_t *)rd64(b + 0x18)) {
        for (uint64_t *n = (uint64_t *)rd64(b + 0x20); n; n = (uint64_t *)rd64(n)) {
            uint64_t *recs = (uint64_t *)rd64(n + 3);
            uint32_t cnt = rd32(n + 2);
            if (recs && cnt && (const uint64_t *)handle >= recs && (const uint64_t *)handle < recs + cnt) {
                if (index) *index = (int)((const uint64_t *)handle - recs);
                return rd32((uint8_t *)rd64(n + 1) + 0x18);
            }
        }
    }
    if (index) *index = -1;
    return 0;
}

/* Event descriptor at gs+0x98eb8: u8, pointer, u32 kind, location handle, u32 (copied as one block by the game). */
static void log_event_block(const char *what, uint8_t *gs)
{
    int i1, i2;
    uint32_t t1 = bucket_of((void *)rd64(gs + 0x98ec0), &i1), t2 = bucket_of((void *)rd64(gs + GS_LOCATION), &i2);
    logf("%s: +98eb8 %u, +98ec0 %p (type %08x #%d), kind %u, location %p (type %08x #%d), +98ed8 %u, gs+9aa30 %u",
         what, gs[0x98eb8], (void *)rd64(gs + 0x98ec0), t1, i1, rd32(gs + GS_EVENT_KIND), (void *)rd64(gs + GS_LOCATION), t2, i2,
         rd32(gs + 0x98ed8), gs[0x9aa30]);
}

/* Screen data read, the same calls the Free Roam Location Conditions extension makes for its selector. */
#define RVA_DATA_PATH    0xc7e320   /* (path object, const char *) */
#define RVA_DATA_RESULT  0xc7e340   /* (result object) */
#define RVA_DATA_LOCK    0xc81e70   /* (container, container+0x98) */
#define RVA_DATA_FIND    0xc83b20   /* (container, state+0x40, path, result) -> 0 when found */
#define RVA_DATA_NODE    0xc815e0   /* (container, result word) -> node; node+0x38 == 6 means int at +0x30 */
#define RVA_DATA_UNLOCK  0xc83fc0   /* (container, container+0x98) */
static int read_screen_int(void *state, const char *path, int *out)
{
    uint8_t *box = (uint8_t *)rd64((uint8_t *)state + 0x38);
    if (!box || !readable(box, 0xa0)) return 0;
    uint8_t p[64] __attribute__((aligned(16))), res[64] __attribute__((aligned(16)));
    memset(p, 0, sizeof p); memset(res, 0, sizeof res);
    ((void (*)(void *, const char *))(g_base + RVA_DATA_PATH))(p, path);
    ((void (*)(void *))(g_base + RVA_DATA_RESULT))(res);
    ((void (*)(void *, void *))(g_base + RVA_DATA_LOCK))(box, box + 0x98);
    int ok = 0;
    int r = ((int (*)(void *, void *, void *, void *, uint64_t))(g_base + RVA_DATA_FIND))(box, (uint8_t *)state + 0x40, p, res, 0);
    if (r == 0) {
        uint8_t *node = ((uint8_t *(*)(void *, uint64_t))(g_base + RVA_DATA_NODE))(box, *(uint64_t *)res);
        if (node && readable(node, 0x40) && node[0x38] == 6) { *out = *(int *)(node + 0x30); ok = 1; }
    }
    ((void (*)(void *, void *))(g_base + RVA_DATA_UNLOCK))(box, box + 0x98);
    return ok;
}

/* Creates (or finds) an int screen value under the state's scope and sets it, the exact sequence the stage select
 * itself uses for location_conditions_index while filling its screen (FUN_14037b370): path, scope result
 * (0x140c7e2d0), lock, find-or-create (0x140c80850), set int (0x1401ea790: makes the node type 6, stores the value
 * and notifies the screen), unlock. */
#define RVA_DATA_SCOPE    0xc7e2d0   /* (result, scope) */
#define RVA_DATA_FIND_NEW 0xc80850   /* (container, scope, path, result, 0) -> 0 when found or created */
#define RVA_DATA_SET_INT  0x1ea790   /* (container, result word *, int *) -> 0 on success */
static int write_screen_int(void *state, const char *path, int value)
{
    uint8_t *box = (uint8_t *)rd64((uint8_t *)state + 0x38);
    if (!box || !readable(box, 0xa0)) return 0;
    uint8_t *scope = (uint8_t *)state + 0x40;
    uint8_t p[64] __attribute__((aligned(16))), res[64] __attribute__((aligned(16)));
    memset(p, 0, sizeof p); memset(res, 0, sizeof res);
    ((void (*)(void *, const char *))(g_base + RVA_DATA_PATH))(p, path);
    ((void (*)(void *, void *))(g_base + RVA_DATA_SCOPE))(res, scope);
    ((void (*)(void *, void *))(g_base + RVA_DATA_LOCK))(box, box + 0x98);
    int r = ((int (*)(void *, void *, void *, void *, uint64_t))(g_base + RVA_DATA_FIND_NEW))(box, scope, p, res, 0);
    if (r == 0) r = ((int (*)(void *, void *, int *))(g_base + RVA_DATA_SET_INT))(box, res, &value);
    ((void (*)(void *, void *))(g_base + RVA_DATA_UNLOCK))(box, box + 0x98);
    return r == 0;
}

/* Stage selector order (menu/build-report.json) -> pikes_peak route (catalogue routes 669-672). */
#define REGION_TYPE   0x7604d91eu   /* region records (display location, sun position); a real Time Trial stores one
                                       as gs+0x98ed0: New England's is #25 ("usa"), which the Pikes routes share */
#define REGION_COUNT_STOCK 34    /* the served catalogue appends region 47 "pikes_peak", then the gravel twins' 48 */
static const char *const PIKES_SLOTS[] = {"route_0", "route_2", "route_3", "route_4"};
static const char *const PIKES_NAMES[] = {"Full Course", "Sector 1", "Sector 2", "Sector 3"};
#define RVA_SET_MODE        0x327ff0   /* (mode): what the main menu calls for its tiles; Time Trial = 4 */
#define RVA_ROUTE_LOCATION  0x0f1410   /* (route handle) -> record+0x88 */
#define RVA_LOCATION_KIND   0x102190   /* (handle) -> 0,1,2 or -1 */
#define RVA_TT_FLAG_SINK    0x3e0750   /* (*0x1416952d0, flag): Time Trial confirm passes gs+0x339 here */
#define RVA_TT_FLAG_OBJ     0x16952d0

static void log_tt_reference(uint8_t *gs, uint64_t *route)
{
    void *loc = route ? ((void *(*)(void *))(g_base + RVA_ROUTE_LOCATION))(route) : NULL;
    int ci; uint32_t ct = bucket_of((void *)rd64(gs + GS_TT_COND), &ci);
    logf("  reference: route+0x88 %p %s location; conditions type %08x #%d", loc,
         loc == (void *)rd64(gs + GS_LOCATION) ? "EQUALS" : "differs from", ct, ci);
    log_event_block("  reference", gs);
}

/* Called after the Free Roam handler accepted "confirm" on the Pikes Peak screen. It turns the run into a
 * Time Trial on the chosen Pikes slot, with the writes the Time Trial stage confirm (0x140374da0) makes. */
static void pikes_launch(int stage)
{
    if (stage < 0 || stage > 3) { logf("Pikes Peak confirm: stage index %d out of range; using Full Course", stage); stage = 0; }
    char spec[64]; snprintf(spec, sizeof spec, PIKES_LOCATION ":%s", PIKES_SLOTS[stage]);
    uint64_t *route = find_route(spec);
    uint8_t *gs = ((setup_fn)(g_base + RVA_GAME_SETUP))();
    uint8_t *mode_obj = (uint8_t *)rd64(g_base + RVA_MODE_OBJ);
    logf("Pikes Peak confirm: stage %d (%s) -> %s, mode %u, gs+9aa40 %u", stage, PIKES_NAMES[stage], spec,
         mode_obj ? rd32(mode_obj + 0x150) : 0, rd32(gs + 0x9aa40));
    log_event_block("  before", gs);
    if (!route) { logf("  route %s not found; leaving the Free Roam setup unchanged", spec); return; }
    InterlockedExchange(&g_block_session, 1);   /* never post these times, whatever happens below */
    InterlockedExchange(&g_pikes_session, 1);
    uint64_t cond = rd64(gs + GS_FREEROAM_COND);
    int ci; uint32_t ct = bucket_of((void *)cond, &ci);
    ((void (*)(int))(g_base + RVA_SET_MODE))(4);
    *(uint64_t **)(gs + GS_TT_ROUTE) = route;
    *(uint64_t *)(gs + GS_TT_COND) = cond;
    void *loc = ((void *(*)(void *))(g_base + RVA_ROUTE_LOCATION))(route);
    int kind = loc ? ((int (*)(void *))(g_base + RVA_LOCATION_KIND))(loc) : -1;
    uint8_t flag = kind == 0;
    gs[0x339] = flag;
    void *sink = (void *)rd64(g_base + RVA_TT_FLAG_OBJ);
    if (sink) ((void (*)(void *, int))(g_base + RVA_TT_FLAG_SINK))(sink, flag);
    *(uint32_t *)(gs + GS_EVENT_KIND) = 7;
    int li; uint32_t lt = bucket_of(loc, &li);
    table_t regions = find_table(REGION_TYPE);
    if (regions.records && pikes_regions_ok(regions.count, REGION_COUNT_STOCK)) *(void **)(gs + GS_LOCATION) = regions.records + REGION_COUNT_STOCK;
    else if (regions.records) { logf("  region table has %d records (expected %d); using New England's region", regions.count, REGION_COUNT_STOCK + 1);
                                *(void **)(gs + GS_LOCATION) = regions.records + 25; }
    else { logf("  region table not found; location handle left from the route"); *(void **)(gs + GS_LOCATION) = loc; }
    log_route("  time trial route (+0x320)", route);
    logf("  conditions %p (type %08x #%d), route+0x88 %p (type %08x #%d, kind %d), flag+0x339 %u, mode now %u",
         (void *)cond, ct, ci, loc, lt, li, kind, flag, mode_obj ? rd32(mode_obj + 0x150) : 0);
    log_event_block("  after", gs);
}

/* E10: the PIKES PEAK tile (main-menu event "clubs") opens the game's own Time Trial stage select. Before the
 * flow moves on, set up what the main menu's "time_trial" tile and the Time Trial location select leave behind:
 * mode 4, gs+0x9aa30 = 1, and the event block with kind 7 and the Pikes Peak region as the location. */
#define RVA_MAIN_MENU_EVENT 0x318c50   /* (main menu, const char *event) -> handled */
typedef char (*menu_event_fn)(void *self, const char *event);
static menu_event_fn o_menu_event;
static void pikes_prepare(void)
{
    uint8_t *gs = ((setup_fn)(g_base + RVA_GAME_SETUP))();
    table_t regions = find_table(REGION_TYPE);
    if (!gs || !regions.records || !pikes_regions_ok(regions.count, REGION_COUNT_STOCK)) {
        logf("PIKES PEAK tile: region table has %d records (expected %d); Pikes Peak not selected", regions.count,
             REGION_COUNT_STOCK + 1);
        return;
    }
    InterlockedExchange(&g_block_session, 1);   /* never post these times */
    InterlockedExchange(&g_pikes_session, 1);
    ((void (*)(int))(g_base + RVA_SET_MODE))(4);
    gs[0x9aa30] = 1;
    gs[0x98eb8] = 0;
    *(uint64_t *)(gs + 0x98ec0) = 0;
    *(uint32_t *)(gs + GS_EVENT_KIND) = 7;
    *(void **)(gs + GS_LOCATION) = regions.records + REGION_COUNT_STOCK;
    *(uint32_t *)(gs + 0x98ed8) = 1;
    uint8_t *mode_obj = (uint8_t *)rd64(g_base + RVA_MODE_OBJ);
    logf("PIKES PEAK tile: Time Trial (mode %u) with location = Pikes Peak region %p", mode_obj ? rd32(mode_obj + 0x150) : 0,
         (void *)(regions.records + REGION_COUNT_STOCK));
    log_event_block("  event block", gs);
}
static char hk_menu_event(void *self, const char *event)
{
    if (event && readable(event, 6) && strcmp(event, "clubs") == 0) pikes_prepare();
    return o_menu_event(self, event);
}

/* E11: all classes and cars in the Pikes car select. The Time Trial car list (*0x1416952d0) is rebuilt by
 * 0x1403e0750 (list, flag): it clears the list, asks the catalogue for the classes linked to ONE discipline
 * (flag 0 -> rally, 1 -> rallycross; table 0xf848713d links classes to disciplines) and adds every car of those
 * classes (0x1403e05f0). The car select then makes one tab per class from that list (state+0x270). During a
 * Pikes session the hook does the same with the classes of every discipline, so the RX classes (Supercars,
 * RX Group B, RX 1600s, Lites, Crosskart, Supercars 2019) appear next to the rally ones. Other modes: stock. */
#define RVA_DISCIPLINE_ID 0x0ec4f0   /* (u32 *out, index 0..8) -> discipline record id (rally 1, rallycross 2, ...) */
#define RVA_DISC_CLASSES  0x3d5f50   /* (catalogue, {&discipline handle, &id array}, &scratch) appends class ids */
#define RVA_LIST_ADD      0x3e05f0   /* (list, &id array, u8 1): adds every car of the listed classes */
#define RVA_LIST_ENTRY_VT 0x12cfc78  /* vtable the clear loop writes into each 0x120-byte entry (+0x50, +0xa8) */
#define DISCIPLINE_TYPE   0x744671e9ull
#define DISCIPLINE_COUNT  9
typedef struct { uint32_t *data; uint64_t cap; uint64_t count; } id_array_t;
typedef void (*tt_list_fn)(void *list, int flag);
static tt_list_fn o_tt_list;
static int g_all_classes = 1;
static void hk_tt_list(void *list, int flag)
{
    if (!g_all_classes || !g_pikes_session || !list) { o_tt_list(list, flag); return; }
    uint8_t *l = (uint8_t *)list;
    void *db = (void *)rd64(g_base + RVA_DB);
    if (!db || !readable(l, 0x12571)) { o_tt_list(list, flag); return; }
    /* the original's clear */
    uint8_t *e = (uint8_t *)rd64(l + 0x10), *end = e + rd64(l + 0x20) * 0x120;
    void *vt = g_base + RVA_LIST_ENTRY_VT;
    for (; e && e != end; e += 0x120) { *(void **)(e + 0xa8) = vt; *(void **)(e + 0x50) = vt; }
    *(uint64_t *)(l + 0x20) = 0;
    *(uint32_t *)(l + 8) = 0xffffffffu;
    l[0x12570] = 0;
    /* classes of every discipline, rally first, without repeats (Crosskart is linked twice) */
    static uint32_t ids[64];
    id_array_t arr = {ids, 64, 0};
    for (int d = 0; d < DISCIPLINE_COUNT; d++) {
        uint32_t did = 0;
        ((void (*)(uint32_t *, int))(g_base + RVA_DISCIPLINE_ID))(&did, d);
        if (!did) continue;
        uint64_t *disc = ((db_lookup_fn)(g_base + RVA_DB_LOOKUP))(db, (uint64_t)did | (DISCIPLINE_TYPE << 32), 0);
        if (!disc) continue;
        void *pair[2] = {&disc, &arr};
        uint64_t scratch = 0;
        uint64_t before = arr.count;
        ((void (*)(void *, void *, void *))(g_base + RVA_DISC_CLASSES))(db, pair, &scratch);
        uint64_t k = before;
        for (uint64_t i = before; i < arr.count; i++) {
            int dup = 0;
            for (uint64_t j = 0; j < k; j++) if (ids[j] == ids[i]) { dup = 1; break; }
            if (!dup) ids[k++] = ids[i];
        }
        arr.count = k;
    }
    ((void (*)(void *, void *, int))(g_base + RVA_LIST_ADD))(list, &arr, 1);
    char buf[256]; int n = 0;
    for (uint64_t i = 0; i < arr.count && n < (int)sizeof buf - 8; i++) n += snprintf(buf + n, sizeof buf - n, " %u", ids[i]);
    logf("Pikes car list: %llu classes (%s), %llu cars (stock flag %d ignored)", (unsigned long long)arr.count, buf,
         (unsigned long long)rd64(l + 0x20), flag);
    if (!rd64(l + 0x20)) { logf("  empty list: falling back to the stock list"); o_tt_list(list, flag); }
}

/* Menu files: the plugin hands the game's BinXml parser its own screens/flow/states when the loaded buffer
 * matches menu/replace.txt exactly (size and FNV-1a 64). The parser keeps pointers into the buffer, so each
 * replacement buffer is a fresh copy that is never freed. */
#define RVA_BINXML_PARSE 0xc54330   /* (document, buffer, size) */
typedef uint64_t (*parse_fn)(void *doc, const uint8_t *buf, uint64_t size);
static parse_fn o_parse;
typedef struct { uint64_t size, hash; uint8_t *data; uint64_t len; char name[40]; volatile LONG hits; } repl_t;
static repl_t g_repl[8];
static int g_nrepl;

static uint64_t fnv64(const uint8_t *p, uint64_t n)
{
    uint64_t h = 0xcbf29ce484222325ull;
    for (uint64_t i = 0; i < n; i++) { h ^= p[i]; h *= 0x100000001b3ull; }
    return h;
}

/* ---- Pikes Peak text. Every UI string goes through the language object's lookup, vtable slot 1
 * (language, const char *key) -> UTF-8 text or NULL; a NULL key is shown as "<key>" (0x140559f90, 0x140d010c0).
 * The language object is *(*(*0x141695150 + 8) + 8 * *(int *)0x141693f70). Its vtable slot 1 is replaced once the
 * language is loaded (first menu-file load); keys not in this table go to the original lookup. */
#define RVA_LANG_MANAGER 0x1695150
#define RVA_LANG_INDEX   0x1693f70
static const char *const PIKES_TEXT[][2] = {
    {"lng_hillclimb_tile_subtitle", "CONQUER THE RACE TO THE CLOUDS"},
    {"lng_pikes_peak_desc", "Pikes Peak International Hill Climb, Colorado: 156 turns of mountain road from the pine "
                            "forest to the 4,302 m summit, run against the clock one car at a time."},
    {"lng_location_full_pikes_peak", "Pikes Peak, USA"},
    {"lng_location_pikes_peak_lowercase", "Pikes Peak"},
    /* E12 stage conditions selectors (tt_stage_select_pikes) */
    {"lng_pikes_time_of_day", "Time of day"},
    {"lng_pikes_tod_dawn", "Dawn"},
    {"lng_pikes_tod_day", "Day"},
    {"lng_pikes_tod_dusk", "Dusk"},
    {"lng_pikes_tod_night", "Night"},
    {"lng_pikes_surface", "Conditions"},
    {"lng_pikes_surface_dry", "Clear, dry surface"},
    {"lng_pikes_surface_wet", "Cloudy, wet surface"},
    /* E15 Surface selector */
    {"lng_pikes_road", "Surface"},
    {"lng_pikes_road_tarmac", "Tarmac"},
    {"lng_pikes_road_gravel", "Gravel"},
};
typedef const char *(*lang_lookup_fn)(void *lang, const char *key);
static lang_lookup_fn o_lang_lookup;
static volatile LONG g_lang_hooked;
static const char *hk_lang_lookup(void *lang, const char *key)
{
    if (key && key[0] == 'l')
        for (size_t i = 0; i < sizeof PIKES_TEXT / sizeof *PIKES_TEXT; i++)
            if (strcmp(key, PIKES_TEXT[i][0]) == 0) return PIKES_TEXT[i][1];
    return o_lang_lookup(lang, key);
}
static void hook_language(void)
{
    if (InterlockedExchange(&g_lang_hooked, 1)) return;
    uint8_t *mgr = (uint8_t *)rd64(g_base + RVA_LANG_MANAGER);
    uint8_t *arr = mgr ? (uint8_t *)rd64(mgr + 8) : NULL;
    int idx = (int)rd32(g_base + RVA_LANG_INDEX);
    void **lang = arr && idx >= 0 && idx < 64 ? (void **)rd64(arr + 8 * (size_t)idx) : NULL;
    void **vt = lang ? (void **)rd64(lang) : NULL;
    if (!vt || !readable(vt + 1, 8)) { logf("language: object not found (manager %p, index %d); Pikes texts unavailable", mgr, idx); return; }
    DWORD old;
    if (!VirtualProtect(vt + 1, 8, PAGE_READWRITE, &old)) { logf("language: VirtualProtect failed"); return; }
    o_lang_lookup = (lang_lookup_fn)vt[1];
    vt[1] = (void *)hk_lang_lookup;
    VirtualProtect(vt + 1, 8, old, &old);
    logf("language: lookup hooked (object %p, vtable +0x%llx, original +0x%llx)", (void *)lang,
         (unsigned long long)((uint8_t *)vt - g_base), (unsigned long long)((uint8_t *)o_lang_lookup - g_base));
}

static volatile LONG g_parse_logged;
static uint64_t hk_parse(void *doc, const uint8_t *buf, uint64_t size)
{
    /* First menu-file load: every startup archive is mounted by now and the frontend bundles are not loaded yet. */
    if (g_frontend_archive && g_frontend_order == 0 && !g_frontend_mounted) mount_frontend(g_mount_fs, "at the first menu-file load");
    if (!g_lang_hooked) hook_language();
    /* The buffer may be larger than the file (padding), so match on the length in the file's own header. */
    uint64_t flen = (buf && size >= 8 && readable(buf, 8) && *(const uint32_t *)buf == 0x7252221a)
                    ? (uint64_t)*(const uint32_t *)(buf + 4) + 8 : 0;
    if (flen > size) flen = 0;
    uint64_t hash = 0; int hashed = 0;
    if (flen >= 60000 && InterlockedIncrement(&g_parse_logged) <= 60) {
        hash = fnv64(buf, flen); hashed = 1;
        logf("binxml parse: buffer %llu bytes, file %llu bytes, hash %016llx", (unsigned long long)size,
             (unsigned long long)flen, (unsigned long long)hash);
    }
    for (int i = 0; flen && i < g_nrepl; i++) {
        repl_t *r = &g_repl[i];
        if (flen != r->size) continue;
        if (!hashed) { hash = fnv64(buf, flen); hashed = 1; }
        if (hash != r->hash) continue;
        /* keep the game's buffer shape: file bytes plus the same padding (a trailing zero byte in practice) */
        uint64_t pad = size - flen, total = r->len + pad;
        uint8_t *copy = (uint8_t *)VirtualAlloc(NULL, total, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
        if (!copy) { logf("menu %s: out of memory; stock file used", r->name); break; }
        memcpy(copy, r->data, r->len);
        memcpy(copy + r->len, buf + flen, pad);
        LONG n = InterlockedIncrement(&r->hits);
        logf("menu %s: replaced (load %ld, %llu -> %llu bytes)", r->name, n, (unsigned long long)size, (unsigned long long)total);
        return o_parse(doc, copy, total);
    }
    return o_parse(doc, buf, size);
}

static uint8_t *read_file(const char *path, uint64_t *len)
{
    HANDLE h = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) return NULL;
    LARGE_INTEGER sz; uint8_t *p = NULL; DWORD got = 0;
    if (GetFileSizeEx(h, &sz) && sz.QuadPart > 0 && sz.QuadPart < 64 * 1024 * 1024 &&
        (p = (uint8_t *)VirtualAlloc(NULL, (SIZE_T)sz.QuadPart, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE)) &&
        ReadFile(h, p, (DWORD)sz.QuadPart, &got, NULL) && got == (DWORD)sz.QuadPart) {
        *len = (uint64_t)sz.QuadPart;
    } else if (p) { VirtualFree(p, 0, MEM_RELEASE); p = NULL; }
    CloseHandle(h);
    return p;
}

/* ------------------------------------------------------------------ E5 diagnostics: virtual file system */
#define RVA_FILE_OPEN    0x83c580   /* (fs, out handle, const char *path, ...) */
#define RVA_FS_RESOLVE   0x843dc0   /* (fs, start device or 0, const char *path, path buffer, u8) -> device or 0 */
typedef uint64_t (*file_open_fn)(void *fs, void *out, const char *path, uint64_t a4, uint64_t a5, uint64_t a6,
                                 uint64_t a7, uint64_t a8, uint64_t a9, uint64_t a10, uint64_t a11, uint64_t a12);
typedef void *(*resolve_fn)(void *fs, void *start, const char *path, void *pbuf, uint64_t flag);
static file_open_fn o_file_open;
static resolve_fn o_resolve;
static volatile LONG g_open_logged, g_resolve_logged, g_devices_logged;

static const char *dev_name(void *dev, char *buf, size_t cap)
{
    return dev ? str_at((void *)rd64((uint8_t *)dev + 0x18), buf, cap) : "-";
}

/* path buffer the game passes to the resolver: {vtable, capacity, char *ptr, inline buffer[0x104]} */
typedef struct { void *vt; uint64_t cap; char *ptr; char buf[0x108]; } pathbuf_t;

static void log_devices_and_probe(void *fs)
{
    if (InterlockedExchange(&g_devices_logged, 1)) return;
    char n[96];
    int i = 0;
    for (uint8_t *d = (uint8_t *)rd64((uint8_t *)fs + 0xe0); d && i < 64; d = (uint8_t *)rd64(d + 0x140), i++)
        logf("vfs device %d: %p name '%s' vtable +0x%llx", i, d, dev_name(d, n, sizeof n),
             (unsigned long long)(rd64(d) - (uint64_t)g_base));
    static const char *const probes[] = {
        "file:./_pikes_peak_poc/menu/replace.txt", "file:_pikes_peak_poc/menu/replace.txt",
        "file:/_pikes_peak_poc/menu/replace.txt", "host:_pikes_peak_poc/menu/replace.txt",
        "neon:/data/frontend/bundles/b_nonpersistent.pssg", "frontend/bundles/b_nonpersistent.pssg"};
    for (size_t k = 0; k < sizeof probes / sizeof *probes; k++) {
        pathbuf_t pb; memset(&pb, 0, sizeof pb);
        pb.vt = g_base + 0x123bea0; pb.cap = 0x104; pb.ptr = pb.buf;
        void *d = o_resolve(fs, NULL, probes[k], &pb, 0);
        char rest[200]; str_at(pb.buf, rest, sizeof rest);
        logf("vfs probe '%s' -> device %p '%s', remainder '%s'", probes[k], d, dev_name(d, n, sizeof n), rest);
    }
}

static void *hk_resolve(void *fs, void *start, const char *path, void *pbuf, uint64_t flag)
{
    void *d = o_resolve(fs, start, path, pbuf, flag);
    char p[200], n[96];
    str_at(path, p, sizeof p);
    if ((strstr(p, "frontend") || strstr(p, "bundles") || strstr(p, "streamed")) && InterlockedIncrement(&g_resolve_logged) <= 300)
        logf("vfs resolve '%s' start %p -> device %p '%s'", p, start, d, dev_name(d, n, sizeof n));
    return d;
}

static uint64_t hk_file_open(void *fs, void *out, const char *path, uint64_t a4, uint64_t a5, uint64_t a6,
                             uint64_t a7, uint64_t a8, uint64_t a9, uint64_t a10, uint64_t a11, uint64_t a12)
{
    char gp[260];
    if (g_gravel && g_pikes_session && pikes_redirect_path(path, 1, gp, sizeof gp)) {
        uint64_t r = o_file_open(fs, out, gp, a4, a5, a6, a7, a8, a9, a10, a11, a12);
        if (InterlockedIncrement(&g_gravel_logged) <= 64) logf("gravel: %s -> %s (%llu)", path, gp, (unsigned long long)r);
        return r;
    }
    if (!g_diag_vfs) return o_file_open(fs, out, path, a4, a5, a6, a7, a8, a9, a10, a11, a12);
    if (o_resolve) log_devices_and_probe(fs);
    uint64_t r = o_file_open(fs, out, path, a4, a5, a6, a7, a8, a9, a10, a11, a12);
    char p[200];
    str_at(path, p, sizeof p);
    /* location files (grass, ground cover, ...) are always logged; anything else only for the first 400 opens */
    int always = strstr(p, "grass") || strstr(p, "ground_cover") || strstr(p, "groundcover") || strstr(p, "pikes_peak");
    if (always || InterlockedIncrement(&g_open_logged) <= 400) logf("vfs open '%s' (fs %p) -> %llu", p, fs, (unsigned long long)r);
    if (strstr(p, "grass.grs") || strstr(p, "landscape.heightfield") || strstr(p, "ground_cover.xml")) {
        /* who reads these: game return addresses (RVA) on the stack, innermost first */
        void *fr[32]; USHORT n = RtlCaptureStackBackTrace(0, 32, fr, NULL);
        char line[700]; int k = 0;
        for (USHORT i = 0; i < n && k < (int)sizeof line - 16; i++) {
            uint64_t a = (uint64_t)fr[i];
            if (a >= (uint64_t)g_base && a < (uint64_t)g_base + 0x2000000)
                k += snprintf(line + k, sizeof line - k, " %llx", (unsigned long long)(a - (uint64_t)g_base));
        }
        logf("  stack of '%s':%s", p, line);
    }
    return r;
}

static void load_menu_replacements(void)
{
    char path[MAX_PATH]; snprintf(path, sizeof path, "%smenu\\replace.txt", g_dir);
    uint64_t len = 0; uint8_t *txt = read_file(path, &len);
    if (!txt) { logf("menu: %s not found; stock menus", path); return; }
    static char s[4096];
    if (len >= sizeof s) len = sizeof s - 1;
    memcpy(s, txt, len); s[len] = 0;
    for (char *line = s; line && *line && g_nrepl < 8; ) {
        char *next = strpbrk(line, "\r\n");
        if (next) { while (*next == '\r' || *next == '\n') *next++ = 0; }
        unsigned long long size, hash; char name[40];
        if (line[0] != ';' && sscanf(line, "%llu %llx %39s", &size, &hash, name) == 3) {
            repl_t *r = &g_repl[g_nrepl];
            char fp[MAX_PATH]; snprintf(fp, sizeof fp, "%smenu\\%s", g_dir, name);
            r->data = read_file(fp, &r->len);
            if (r->data && r->len >= 16 && *(uint32_t *)r->data == 0x7252221a) {
                r->size = size; r->hash = hash; snprintf(r->name, sizeof r->name, "%s", name);
                logf("menu %s: ready (%llu bytes, replaces %llu bytes with hash %016llx)", name, (unsigned long long)r->len, size, hash);
                g_nrepl++;
            } else logf("menu %s: missing or not a BinXml file; skipped", name);
        }
        line = next;
    }
    VirtualFree(txt, 0, MEM_RELEASE);
}

/* Class name of a state, read from its first virtual method when that is "lea rax,[rip+d]; ret". */
static const char *state_name(void *obj, char *buf, size_t cap)
{
    uint8_t *vt = (uint8_t *)rd64(obj);
    uint8_t *f = (uint8_t *)rd64(vt);
    if (f && readable(f, 8) && f[0] == 0x48 && f[1] == 0x8D && f[2] == 0x05 && f[7] == 0xC3) {
        int32_t d; memcpy(&d, f + 3, 4);
        return str_at(f + 7 + d, buf, cap);
    }
    snprintf(buf, cap, "vtable+0x%llx", (unsigned long long)((uintptr_t)vt - (uintptr_t)g_base));
    return buf;
}

typedef void (*enter_fn)(void *self, void *arg);
static enter_fn o_state_enter;
static char g_last_state[96];
static int g_log_states;
static void hk_state_enter(void *self, void *arg)
{
    char n[96];
    state_name(self, n, sizeof n);
    if (strcmp(n, g_last_state) != 0) {
        if (g_log_states) logf("state %s", n);
        snprintf(g_last_state, sizeof g_last_state, "%s", n);
    }
    o_state_enter(self, arg);
    if (!g_codriver && g_pikes_session) codriver_mute(1, n);   /* every state of the session, the stage's included */
}

/* WinHTTP: host and path only (query strings cut), never headers or bodies. */
typedef void *(WINAPI *whconnect_t)(void *, const wchar_t *, unsigned short, DWORD);
typedef void *(WINAPI *whopen_t)(void *, const wchar_t *, const wchar_t *, const wchar_t *, const wchar_t *, const wchar_t **, DWORD);
static whconnect_t o_whconnect;
static whopen_t o_whopen;
static void *WINAPI hk_whconnect(void *s, const wchar_t *server, unsigned short port, DWORD r)
{
    void *h = o_whconnect(s, server, port, r);
    logf("http connect %ls:%u -> %p", server ? server : L"?", port, h);
    return h;
}
static void *WINAPI hk_whopen(void *c, const wchar_t *verb, const wchar_t *obj, const wchar_t *ver, const wchar_t *ref, const wchar_t **acc, DWORD fl)
{
    wchar_t path[160] = L"?";
    if (obj) {
        size_t i = 0;
        for (; obj[i] && obj[i] != L'?' && i + 1 < 160; i++) path[i] = obj[i];
        path[i] = 0;
    }
    logf("http %ls %ls (connection %p)", verb ? verb : L"GET", path, c);
    return o_whopen(c, verb, obj, ver, ref, acc, fl);
}

static void hook_iat(const char *dll, const char *fn, void *hook, void **orig)
{
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)g_base;
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(g_base + dos->e_lfanew);
    IMAGE_DATA_DIRECTORY dd = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    for (IMAGE_IMPORT_DESCRIPTOR *d = (IMAGE_IMPORT_DESCRIPTOR *)(g_base + dd.VirtualAddress); d->Name; d++) {
        if (_stricmp((char *)(g_base + d->Name), dll) != 0) continue;
        IMAGE_THUNK_DATA64 *names = (IMAGE_THUNK_DATA64 *)(g_base + (d->OriginalFirstThunk ? d->OriginalFirstThunk : d->FirstThunk));
        IMAGE_THUNK_DATA64 *iat = (IMAGE_THUNK_DATA64 *)(g_base + d->FirstThunk);
        for (; names->u1.AddressOfData; names++, iat++) {
            if (IMAGE_SNAP_BY_ORDINAL64(names->u1.Ordinal)) continue;
            IMAGE_IMPORT_BY_NAME *ibn = (IMAGE_IMPORT_BY_NAME *)(g_base + names->u1.AddressOfData);
            if (strcmp((char *)ibn->Name, fn) != 0) continue;
            DWORD old;
            if (!VirtualProtect(&iat->u1.Function, 8, PAGE_READWRITE, &old)) { logf("IAT %s!%s: VirtualProtect failed", dll, fn); return; }
            *orig = (void *)iat->u1.Function;
            iat->u1.Function = (ULONGLONG)hook;
            VirtualProtect(&iat->u1.Function, 8, old, &old);
            logf("IAT hook %s!%s installed", dll, fn);
            return;
        }
    }
    logf("IAT hook %s!%s: import not found", dll, fn);
}

/* ------------------------------------------------------------------ config and start-up */
static void read_config(void)
{
    snprintf(g_ini, sizeof g_ini, "%spikes_plugin.ini", g_dir);
    GetPrivateProfileStringA("experiment", "freeroam_route", "", g_freeroam_route, sizeof g_freeroam_route, g_ini);
    g_log_mounts = GetPrivateProfileIntA("log", "mounts", 1, g_ini);
    g_frontend_archive = GetPrivateProfileIntA("frontend", "archive", 1, g_ini);
    {
        char order[16]; GetPrivateProfileStringA("frontend", "order", "late", order, sizeof order, g_ini);
        g_frontend_order = !_stricmp(order, "before") ? 1 : !_stricmp(order, "after") ? 2 : 0;
    }
}

static int game_supported(void)
{
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)g_base;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return 0;
    IMAGE_NT_HEADERS64 *nt = (IMAGE_NT_HEADERS64 *)(g_base + dos->e_lfanew);
    return nt->Signature == IMAGE_NT_SIGNATURE && nt->FileHeader.TimeDateStamp == 0x605cbae3 &&
           nt->OptionalHeader.SizeOfImage == 0x2255000;
}

static void start(HMODULE self)
{
    char p[MAX_PATH];
    GetModuleFileNameA(NULL, p, sizeof p);
    char *slash = strrchr(p, '\\');
    if (slash) slash[1] = 0;
    snprintf(g_dir, sizeof g_dir, "%s_pikes_peak_poc\\", p);
    InitializeCriticalSection(&g_log_cs);
    g_log_ready = 1;
    g_base = (uint8_t *)GetModuleHandleA(NULL);
    (void)self;
    logf("---- Pikes Peak plugin E17 (gravel surface, road look and route records), game image %p", g_base);
    if (!game_supported()) { logf("unsupported executable; plugin inactive (XInput still forwarded)"); return; }
    read_config();
    if (GetPrivateProfileIntA("menu", "enabled", 1, g_ini)) {
        load_menu_replacements();
        static const uint8_t parse_head[7] = {0x48, 0x83, 0xEC, 0x28, 0x4C, 0x8B, 0xD1};      /* sub rsp,28h; mov r10,rcx */
        if (g_nrepl) o_parse = (parse_fn)detour(RVA_BINXML_PARSE, parse_head, 7, (void *)hk_parse, "binxml_parse");
    } else logf("menu: disabled in pikes_plugin.ini");
    g_diag_vfs = GetPrivateProfileIntA("diag", "vfs", 0, g_ini) != 0;
    g_gravel_enabled = GetPrivateProfileIntA("pikes", "gravel", 1, g_ini) != 0;
    g_last_road = GetPrivateProfileIntA("pikes", "last_road", 0, g_ini) == 1;
    if (g_diag_vfs || g_gravel_enabled) {
        static const uint8_t open_head[10] = {0x48, 0x89, 0x5C, 0x24, 0x10, 0x4C, 0x89, 0x4C, 0x24, 0x20};
        static const uint8_t resolve_head[10] = {0x48, 0x89, 0x5C, 0x24, 0x08, 0x48, 0x89, 0x74, 0x24, 0x10};
        if (g_diag_vfs) o_resolve = (resolve_fn)detour(RVA_FS_RESOLVE, resolve_head, 10, (void *)hk_resolve, "vfs_resolve");
        o_file_open = (file_open_fn)detour(RVA_FILE_OPEN, open_head, 10, (void *)hk_file_open, "vfs_open");
    }
    if (g_gravel_enabled && !o_file_open) g_gravel_enabled = 0;
    logf("Pikes surface: gravel %s, last choice %s", g_gravel_enabled ? "available" : (o_file_open ? "off (ini)" : "OFF (hook missing)"),
         PIKES_ROAD_NAME[g_last_road]);
    logf("config: freeroam_route='%s' log_mounts=%d", g_freeroam_route, g_log_mounts);
    static const uint8_t confirm_head[6] = {0x40, 0x53, 0x48, 0x83, 0xEC, 0x20};             /* push rbx; sub rsp,20h */
    static const uint8_t mount_head[6] = {0x40, 0x55, 0x41, 0x54, 0x41, 0x55};               /* push rbp; push r12; push r13 */
    o_confirm = (confirm_fn)detour(RVA_FREEROAM_CONFIRM, confirm_head, 6, (void *)hk_confirm, "freeroam_confirm");
    o_mount_a = (mount_fn)detour(RVA_MOUNT_A, mount_head, 6, (void *)hk_mount_a, "mount_a");
    o_mount_b = (mount_fn)detour(RVA_MOUNT_B, mount_head, 6, (void *)hk_mount_b, "mount_b");
    if (!o_mount_a || !o_mount_b) logf("WARNING: mount hooks incomplete");
    if (g_gravel_enabled && o_mount_b) {
        static const uint8_t pop_head[5] = {0x48, 0x89, 0x74, 0x24, 0x18};                    /* mov [rsp+18h],rsi */
        static const uint8_t loader_head[5] = {0x40, 0x55, 0x56, 0x41, 0x55};                 /* push rbp; push rsi; push r13 */
        o_arch_pop = (arch_pop_fn)detour(RVA_ARCH_POP, pop_head, 5, (void *)hk_arch_pop, "archive_pop");
        if (o_arch_pop) o_loc_loader = (loc_loader_fn)detour(RVA_LOC_LOADER, loader_head, 5, (void *)hk_loc_loader, "location_loader");
        if (!o_arch_pop || !o_loc_loader) logf("WARNING: gravel road look off (unmount hooks missing); gravel runs look like tarmac");
    }
    static const uint8_t exe_head[10] = {0x48, 0x89, 0x6C, 0x24, 0x20, 0x56, 0x41, 0x54, 0x41, 0x57}; /* mov [rsp+20h],rbp; push rsi; push r12; push r15 */
    o_mount_exe = (mount_exe_fn)detour(RVA_MOUNT_EXE, exe_head, 10, (void *)hk_mount_exe, "mount_exe");
    static const uint8_t check_head[11] = {0x48, 0x8B, 0xC4, 0x56, 0x48, 0x81, 0xEC, 0x50, 0x01, 0x00, 0x00}; /* mov rax,rsp; push rsi; sub rsp,150h */
    o_content_check = (content_check_fn)detour(RVA_CONTENT_CHECK, check_head, 11, (void *)hk_content_check, "content_check");
    static const uint8_t tt_head[6] = {0x48, 0x89, 0x5C, 0x24, 0x08, 0x57};                  /* mov [rsp+8],rbx; push rdi */
    static const uint8_t enter_head[10] = {0x48, 0x89, 0x5C, 0x24, 0x08, 0x48, 0x89, 0x74, 0x24, 0x10}; /* mov [rsp+8],rbx; mov [rsp+10h],rsi */
    GetPrivateProfileStringA("block", "locations", "pikes_peak", g_block_locs, sizeof g_block_locs, g_ini);
    logf("upload block locations: %s", g_block_locs);
    static const uint8_t post_head[5] = {0x48, 0x89, 0x5C, 0x24, 0x18};                       /* mov [rsp+18h],rbx */
    static const uint8_t menu_head[5] = {0x48, 0x89, 0x5C, 0x24, 0x10};                       /* mov [rsp+10h],rbx */
    o_post_time = (post_time_fn)detour(RVA_POST_TIME, post_head, 5, (void *)hk_post_time, "post_time");
    if (!o_post_time) logf("WARNING: upload block NOT active; do not run blocked locations in Time Trial");
    o_menu_enter = (menu_enter_fn)detour(RVA_MAIN_MENU_ENTER, menu_head, 5, (void *)hk_menu_enter, "main_menu_enter");
    static const uint8_t menu_event_head[10] = {0x48, 0x89, 0x5C, 0x24, 0x08, 0x48, 0x89, 0x74, 0x24, 0x10}; /* mov [rsp+8],rbx; mov [rsp+10h],rsi */
    o_menu_event = (menu_event_fn)detour(RVA_MAIN_MENU_EVENT, menu_event_head, 10, (void *)hk_menu_event, "main_menu_event");
    if (!o_menu_event) logf("WARNING: PIKES PEAK tile cannot pre-select Pikes Peak");
    o_tt_confirm = (tt_confirm_fn)detour(RVA_TT_CONFIRM, tt_head, 6, (void *)hk_tt_confirm, "tt_confirm");
    g_all_classes = GetPrivateProfileIntA("pikes", "all_classes", 1, g_ini);
    static const uint8_t list_head[11] = {0x40, 0x53, 0x56, 0x57, 0x48, 0x81, 0xEC, 0xB0, 0x00, 0x00, 0x00}; /* push rbx/rsi/rdi; sub rsp,0B0h */
    o_tt_list = (tt_list_fn)detour(RVA_TT_FLAG_SINK, list_head, 11, (void *)hk_tt_list, "tt_car_list");
    logf("Pikes car select: all classes %s", g_all_classes && o_tt_list ? "ON" : "off");
    g_last_time = GetPrivateProfileIntA("pikes", "last_time_of_day", 1, g_ini);
    g_last_surface = GetPrivateProfileIntA("pikes", "last_conditions", 0, g_ini);
    if (g_last_time < 0 || g_last_time > 3) g_last_time = 1;
    if (g_last_surface < 0 || g_last_surface > 1) g_last_surface = 0;
    o_stage_fill = (stage_fill_fn)detour(RVA_STAGE_SELECT_FILL, tt_head, 6, (void *)hk_stage_fill, "stage_select_fill");
    logf("Pikes stage select: last choice %s / %s, restore %s", PIKES_TOD_NAME[g_last_time],
         PIKES_SURFACE_NAME[g_last_surface], o_stage_fill ? "ON" : "off");
    g_log_states = GetPrivateProfileIntA("log", "states", 1, g_ini);
    g_codriver = GetPrivateProfileIntA("pikes", "codriver", 0, g_ini) != 0;
    if (g_log_states || !g_codriver)
        o_state_enter = (enter_fn)detour(RVA_STATE_ENTER, enter_head, 10, (void *)hk_state_enter, "state_enter");
    if (!g_codriver) {
        static const uint8_t audio_head[11] = {0x48, 0x83, 0xEC, 0x28, 0x48, 0x8B, 0x89, 0x38, 0x3A, 0x04, 0x00}; /* sub rsp,28h; mov rcx,[rcx+43A38h] */
        if (memcmp(g_base + RVA_STR_UNMUTE_CD, "unmute_co_driver", 17) == 0 && memcmp(g_base + RVA_STR_MUTE_CD, "mute_co_driver", 15) == 0)
            o_audio_post = (audio_post_fn)detour(RVA_AUDIO_POST, audio_head, 11, (void *)hk_audio_post, "audio_post");
        else logf("co-driver: event names not at the expected addresses; co-driver left on");
    }
    logf("Pikes co-driver: %s", g_codriver ? "on (stock)" : o_audio_post && o_state_enter ? "silent" : "NOT silenced (hook missing)");
    if (GetPrivateProfileIntA("log", "http", 1, g_ini)) {
        hook_iat("WINHTTP.dll", "WinHttpConnect", (void *)hk_whconnect, (void **)&o_whconnect);
        hook_iat("WINHTTP.dll", "WinHttpOpenRequest", (void *)hk_whopen, (void **)&o_whopen);
    }
}

/* ------------------------------------------------------------------ XInput forwarding */
static HMODULE g_xinput;
static INIT_ONCE g_xinput_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK load_xinput(PINIT_ONCE o, PVOID p, PVOID *c)
{
    (void)o; (void)p; (void)c;
    wchar_t path[MAX_PATH];
    UINT n = GetSystemDirectoryW(path, MAX_PATH);
    if (n && n < MAX_PATH - 20) { lstrcatW(path, L"\\xinput9_1_0.dll"); g_xinput = LoadLibraryW(path); }
    return TRUE;
}
static FARPROC xi(const char *name)
{
    InitOnceExecuteOnce(&g_xinput_once, load_xinput, NULL, NULL);
    return g_xinput ? GetProcAddress(g_xinput, name) : NULL;
}

__declspec(dllexport) DWORD WINAPI XInputGetState(DWORD i, void *s)
{
    typedef DWORD (WINAPI *f_t)(DWORD, void *); f_t f = (f_t)xi("XInputGetState");
    return f ? f(i, s) : ERROR_DEVICE_NOT_CONNECTED;
}
__declspec(dllexport) DWORD WINAPI XInputSetState(DWORD i, void *v)
{
    typedef DWORD (WINAPI *f_t)(DWORD, void *); f_t f = (f_t)xi("XInputSetState");
    return f ? f(i, v) : ERROR_DEVICE_NOT_CONNECTED;
}
__declspec(dllexport) DWORD WINAPI XInputGetCapabilities(DWORD i, DWORD fl, void *c)
{
    typedef DWORD (WINAPI *f_t)(DWORD, DWORD, void *); f_t f = (f_t)xi("XInputGetCapabilities");
    return f ? f(i, fl, c) : ERROR_DEVICE_NOT_CONNECTED;
}
__declspec(dllexport) DWORD WINAPI XInputGetDSoundAudioDeviceGuids(DWORD i, GUID *r, GUID *c)
{
    typedef DWORD (WINAPI *f_t)(DWORD, GUID *, GUID *); f_t f = (f_t)xi("XInputGetDSoundAudioDeviceGuids");
    return f ? f(i, r, c) : ERROR_DEVICE_NOT_CONNECTED;
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r)
{
    (void)r;
    if (reason == DLL_PROCESS_ATTACH) { DisableThreadLibraryCalls(h); start(h); }
    return TRUE;
}
