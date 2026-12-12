/*
 * Calibration workload for the observer: does a known number of syscalls
 * with known durations every round, so the observer output can be checked
 * against expected values.
 *
 * Usage: calib [ROUNDS]          histogram/error check (one round ~= 1 s)
 *        calib threads [ROUNDS]  thread churn: TODO 4 cleanup check
 *
 * Per round (default mode):
 *   FAST_CALLS     getpid()                 -> bucket 0 (<10us)
 *   ERROR_CALLS    openat() on missing path -> bucket 0, counted as errors
 *   SLEEPS_50US    nanosleep(50us)          -> mostly bucket 1 (<100us)
 *   SLEEPS_300US   nanosleep(300us)         -> mostly bucket 2 (<1ms)
 *   SLEEPS_3MS     nanosleep(3ms)           -> bucket 3 (<10ms)
 *   1 x            nanosleep(rest of round) -> bucket 4 (>=10ms)
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define FAST_CALLS 10000
#define ERROR_CALLS 1000
#define SLEEPS_50US 100
#define SLEEPS_300US 50
#define SLEEPS_3MS 20
#define THREADS_PER_ROUND 200

static void sleep_ns(long ns)
{
	struct timespec ts = { .tv_sec = ns / 1000000000L,
			       .tv_nsec = ns % 1000000000L };

	nanosleep(&ts, NULL);
}

static long now_ns(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts); /* vDSO: not a real syscall */
	return ts.tv_sec * 1000000000L + ts.tv_nsec;
}

static void histogram_round(void)
{
	long start = now_ns(), left;
	int i;

	/* Raw syscalls so libc cannot cache or skip them. */
	for (i = 0; i < FAST_CALLS; i++)
		syscall(SYS_getpid);
	for (i = 0; i < ERROR_CALLS; i++)
		syscall(SYS_openat, AT_FDCWD, "/calib/does/not/exist", O_RDONLY);
	for (i = 0; i < SLEEPS_50US; i++)
		sleep_ns(50 * 1000L);
	for (i = 0; i < SLEEPS_300US; i++)
		sleep_ns(300 * 1000L);
	for (i = 0; i < SLEEPS_3MS; i++)
		sleep_ns(3 * 1000000L);

	/* One long sleep pads the round to ~1 s. */
	left = 1000000000L - (now_ns() - start);
	sleep_ns(left > 20000000L ? left : 20000000L);
}

static void *short_thread(void *arg)
{
	(void)arg;
	syscall(SYS_getpid);
	return NULL; /* ends in exit(): a syscall that never returns */
}

static void threads_round(void)
{
	pthread_t t;
	int i;

	for (i = 0; i < THREADS_PER_ROUND; i++) {
		if (pthread_create(&t, NULL, short_thread, NULL) == 0)
			pthread_join(t, NULL);
	}
	sleep_ns(500000000L);
}

int main(int argc, char **argv)
{
	int threads = argc > 1 && strcmp(argv[1], "threads") == 0;
	const char *rounds_arg = argc > 1 + threads ? argv[1 + threads] : "0";
	long rounds = atol(rounds_arg); /* 0 = run until killed */
	long r;

	/* Default 50us timer slack would push short sleeps into the next bucket. */
	prctl(PR_SET_TIMERSLACK, 1UL);

	fprintf(stderr, "calib %s: pid %d\n", threads ? "threads" : "histogram",
		getpid());

	for (r = 0; rounds == 0 || r < rounds; r++) {
		if (threads)
			threads_round();
		else
			histogram_round();
	}
	return 0;
}
