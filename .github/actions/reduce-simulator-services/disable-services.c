// Run `launchctl disable system/<label>` for every label given, from inside the Simulator (BE-0517).
// One `simctl spawn` per label took one to five minutes on a hosted runner, and the runtime ships no
// shell to loop in. Prints each label launchctl refused, one per line; a refusal is not an error.
// usage: simctl spawn <udid> <this binary> <label>...
#include <fcntl.h>
#include <limits.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

// How many launchctl processes run at once. On one Mac the whole list took 24 to 30 seconds one at a
// time, 4 to 10 seconds with eight, and little less with sixteen.
#define PARALLEL 8

extern char **environ;

int main(int argc, char **argv) {
    // A Simulator process sees the host's file system, so a bare /bin/launchctl is the Mac's own and
    // would turn off the host's services. Only the runtime's copy is ever run.
    const char *root = getenv("SIMULATOR_ROOT");
    if (root == NULL || root[0] == '\0') {
        fprintf(stderr, "SIMULATOR_ROOT is not set: not running inside a Simulator\n");
        return 1;
    }
    char launchctl[PATH_MAX];
    if (snprintf(launchctl, sizeof launchctl, "%s/bin/launchctl", root) >= (int)sizeof launchctl) {
        fprintf(stderr, "SIMULATOR_ROOT is too long\n");
        return 1;
    }

    // launchctl's own output would mix with the refused labels on stdout.
    posix_spawn_file_actions_t actions;
    if (posix_spawn_file_actions_init(&actions) != 0 ||
        posix_spawn_file_actions_addopen(&actions, STDOUT_FILENO, "/dev/null", O_WRONLY, 0) != 0) {
        fprintf(stderr, "cannot send launchctl's output to /dev/null\n");
        return 1;
    }

    pid_t pids[PARALLEL];
    for (int first = 1; first < argc; first += PARALLEL) {
        int count = argc - first < PARALLEL ? argc - first : PARALLEL;
        for (int i = 0; i < count; i++) {
            char target[1024];
            if (snprintf(target, sizeof target, "system/%s", argv[first + i]) >= (int)sizeof target) {
                fprintf(stderr, "label is too long: %s\n", argv[first + i]);
                return 1;
            }
            char *args[] = {"launchctl", "disable", target, NULL};
            int error = posix_spawn(&pids[i], launchctl, &actions, NULL, args, environ);
            if (error != 0) {
                fprintf(stderr, "cannot run %s: %s\n", launchctl, strerror(error));
                return 1;
            }
        }
        for (int i = 0; i < count; i++) {
            int status;
            if (waitpid(pids[i], &status, 0) != pids[i] || !WIFEXITED(status) ||
                WEXITSTATUS(status) != 0) {
                printf("%s\n", argv[first + i]);
            }
        }
    }
    return 0;
}
