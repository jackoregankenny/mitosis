#define _GNU_SOURCE
#include <signal.h>
#include <unistd.h>

/* Blood callbacks cannot capture the write and exit services. */
static void violation(int sig, siginfo_t *info, void *ctx) {
    (void)sig;
    (void)ctx;
    char line[] = "Shutting down VM after intercepting a bad syscall (0000000000).\n";
    unsigned n = (unsigned)info->si_syscall;
    for (int i = sizeof(line) - 5; i >= (int)sizeof(line) - 14; --i) {
        line[i] = '0' + n % 10;
        n /= 10;
    }
    (void)write(2, line, sizeof(line) - 1);
    _exit(148);
}

int mitosis_sigsys(void) {
    struct sigaction action = {0};
    action.sa_flags = SA_SIGINFO;
    action.sa_sigaction = violation;
    if (sigfillset(&action.sa_mask)) return -1;
    return sigaction(SIGSYS, &action, 0);
}
