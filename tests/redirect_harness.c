/* Test harness for plugin_src/redirect.h (tests/test_plugin_redirect.py builds and runs it).
 *   redirect_harness path <gravel 0|1> <path>       prints the redirected path, or - when it is left alone
 *   redirect_harness road <readable 0|1> <index> <enabled 0|1>   prints 1 for gravel, 0 for tarmac
 *   redirect_harness reload <location mounted> <overlay mounted> <gravel wanted>   prints 1 to remount the location
 *   redirect_harness popfirst <top> <overlay> <expected>   (archive ids, 0 = none) prints 1 to pop the overlay first
 *   redirect_harness twin <route index> <route count>   prints the gravel twin's index, or -1
 *   redirect_harness regions <region count> <stock count>   prints 1 when the Pikes region(s) are where expected */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../plugin_src/redirect.h"

int main(int argc, char **argv)
{
    if (argc == 4 && !strcmp(argv[1], "path")) {
        char out[260];
        if (pikes_redirect_path(argv[3], atoi(argv[2]), out, sizeof out)) puts(out); else puts("-");
        return 0;
    }
    if (argc == 5 && !strcmp(argv[1], "road")) {
        printf("%d\n", pikes_road_choice(atoi(argv[2]), atoi(argv[3]), atoi(argv[4])));
        return 0;
    }
    if (argc == 5 && !strcmp(argv[1], "reload")) {
        printf("%d\n", pikes_overlay_reload(atoi(argv[2]), atoi(argv[3]), atoi(argv[4])));
        return 0;
    }
    if (argc == 5 && !strcmp(argv[1], "popfirst")) {
        printf("%d\n", pikes_pop_overlay_first((const void *)(size_t)atoi(argv[2]), (const void *)(size_t)atoi(argv[3]),
                                               (const void *)(size_t)atoi(argv[4])));
        return 0;
    }
    if (argc == 4 && !strcmp(argv[1], "twin")) {
        printf("%d\n", pikes_gravel_twin(atoi(argv[2]), atoi(argv[3])));
        return 0;
    }
    if (argc == 4 && !strcmp(argv[1], "regions")) {
        printf("%d\n", pikes_regions_ok(atoi(argv[2]), atoi(argv[3])));
        return 0;
    }
    return 2;
}
