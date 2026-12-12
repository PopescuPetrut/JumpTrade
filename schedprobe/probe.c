/*
 * Test target with known scheduling behaviour, for scripts/sched_check.py.
 * Not one of the graded workloads.
 *
 *   probe blocked    one 2.5 s sleep (blocked across two sample boundaries),
 *                    then 2.2 s of pure computation with no syscalls
 *   probe runnable   pinned to one CPU at nice 19 next to three busy
 *                    contenders at nice 0, then 100 sleeps of 1 ms: each
 *                    wakeup has to wait for the CPU (runnable time)
 */
#define _GNU_SOURCE
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define CONTENDERS 3
#define SHORT_SLEEPS 100

static void sleep_ns(long ns)
{
	struct timespec ts = { ns / 1000000000L, ns % 1000000000L };

	while (nanosleep(&ts, &ts))
		;
}

static long now_ns(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts); /* vDSO, no syscall */
	return ts.tv_sec * 1000000000L + ts.tv_nsec;
}

static volatile unsigned long sink;

static void spin_ns(long ns)
{
	long end = now_ns() + ns;

	while (now_ns() < end)
		sink++;
}

static int pin_to_last_cpu(void)
{
	cpu_set_t allowed, one;
	int cpu = -1;

	if (sched_getaffinity(0, sizeof(allowed), &allowed))
		return -1;
	for (int i = 0; i < CPU_SETSIZE; i++)
		if (CPU_ISSET(i, &allowed))
			cpu = i;
	CPU_ZERO(&one);
	CPU_SET(cpu, &one);
	return sched_setaffinity(0, sizeof(one), &one) ? -1 : cpu;
}

static int blocked(void)
{
	sleep_ns(2500000000L);
	spin_ns(2200000000L);
	return 0;
}

static int runnable(void)
{
	pid_t contenders[CONTENDERS];
	int cpu = pin_to_last_cpu();

	if (cpu < 0) {
		perror("sched_setaffinity");
		return 1;
	}
	/* Children inherit the single-CPU affinity; they are separate
	 * processes, so the observer does not count their syscalls. */
	for (int i = 0; i < CONTENDERS; i++) {
		contenders[i] = fork();
		if (contenders[i] == 0) {
			for (;;)
				sink++;
		}
		if (contenders[i] < 0) {
			perror("fork");
			return 1;
		}
	}
	if (setpriority(PRIO_PROCESS, 0, 19))
		perror("setpriority");
	sleep_ns(100000000L); /* let the contenders saturate the CPU */
	for (int i = 0; i < SHORT_SLEEPS; i++)
		sleep_ns(1000000L);
	for (int i = 0; i < CONTENDERS; i++) {
		kill(contenders[i], SIGKILL);
		waitpid(contenders[i], NULL, 0);
	}
	fprintf(stderr, "probe: ran on CPU %d with %d contenders\n", cpu, CONTENDERS);
	return 0;
}

int main(int argc, char **argv)
{
	if (argc == 2 && !strcmp(argv[1], "blocked"))
		return blocked();
	if (argc == 2 && !strcmp(argv[1], "runnable"))
		return runnable();
	fprintf(stderr, "usage: %s blocked|runnable\n", argv[0]);
	return 2;
}
