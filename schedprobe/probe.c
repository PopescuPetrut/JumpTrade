/*
 * Test target with known scheduling behaviour, for scripts/sched_check.py.
 * Not one of the graded workloads.
 *
 *   probe blocked    one 2.5 s sleep (blocked across two sample boundaries),
 *                    then 2.2 s of pure computation with no syscalls
 *   probe runnable   pinned to one CPU at nice 19 next to three busy
 *                    contenders at nice 0, then 100 sleeps of 1 ms: each
 *                    wakeup has to wait for the CPU (runnable time)
 *   probe faults DIR anonymous, file-backed and in-syscall page faults of
 *                    known counts (see faults() below), for
 *                    scripts/fault_check.py; writes DIR/rusage.json
 *   probe loop N OUT N empty syscalls (getpid) timed with the vDSO clock;
 *                    writes ns per call to OUT, for scripts/overhead_check.py
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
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
	pid_t parent = getpid();
	int started = 0;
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
			/* The probe may be interrupted between fork and prctl. */
			if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent)
				_exit(1);
			alarm(60);
			for (;;)
				sink++;
		}
		if (contenders[i] < 0) {
			perror("fork");
			goto cleanup;
		}
		started++;
	}
	if (setpriority(PRIO_PROCESS, 0, 19))
		perror("setpriority");
	sleep_ns(100000000L); /* let the contenders saturate the CPU */
	for (int i = 0; i < SHORT_SLEEPS; i++)
		sleep_ns(1000000L);
cleanup:
	for (int i = 0; i < started; i++) {
		kill(contenders[i], SIGKILL);
		waitpid(contenders[i], NULL, 0);
	}
	if (started != CONTENDERS)
		return 1;
	fprintf(stderr, "probe: ran on CPU %d with %d contenders\n", cpu, CONTENDERS);
	return 0;
}

#define ANON_PAGES 20000
#define FILE_PAGES 1000
#define BUFFER_PAGES 256

/* Each phase sits in its own sample: separated by sleeps > 1 s. */
static int faults(const char *dir)
{
	long page = sysconf(_SC_PAGESIZE);
	size_t file_len = (size_t)FILE_PAGES * page;
	char path[4096], out[256];
	struct rusage ru;
	volatile char sum = 0;
	char *anon, *map, *buf;
	int fd, n;

	/* 1. Anonymous memory: one minor fault per page touched. Huge pages
	 * are refused so the count is per 4 KiB page. */
	anon = mmap(NULL, (size_t)ANON_PAGES * page, PROT_READ | PROT_WRITE,
		    MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (anon == MAP_FAILED || madvise(anon, (size_t)ANON_PAGES * page, MADV_NOHUGEPAGE))
		return perror("anon"), 1;
	for (long i = 0; i < ANON_PAGES; i++)
		anon[i * page] = 1;

	/* Prepare a file whose pages are on disk but not in the page cache. */
	snprintf(path, sizeof(path), "%s/faults.bin", dir);
	fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0600);
	if (fd < 0 || ftruncate(fd, file_len))
		return perror("file"), 1;
	map = mmap(NULL, file_len, PROT_WRITE, MAP_SHARED, fd, 0);
	if (map == MAP_FAILED)
		return perror("mmap"), 1;
	for (long i = 0; i < FILE_PAGES; i++)
		map[i * page] = (char)i;
	munmap(map, file_len);
	if (fsync(fd) || posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED))
		return perror("evict"), 1;
	sleep_ns(1200000000L);

	/* 2. File-backed: MADV_RANDOM turns off readahead, so every page is
	 * read from disk by its own (major) fault. */
	map = mmap(NULL, file_len, PROT_READ, MAP_SHARED, fd, 0);
	if (map == MAP_FAILED || madvise(map, file_len, MADV_RANDOM))
		return perror("mmap"), 1;
	for (long i = 0; i < FILE_PAGES; i++)
		sum += map[i * page];
	sleep_ns(1200000000L);

	/* 3. read() into an untouched buffer: the kernel's copy to user space
	 * faults each page in, inside the syscall. The file is cached now. */
	buf = mmap(NULL, (size_t)BUFFER_PAGES * page, PROT_READ | PROT_WRITE,
		   MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	if (buf == MAP_FAILED || madvise(buf, (size_t)BUFFER_PAGES * page, MADV_NOHUGEPAGE))
		return perror("buffer"), 1;
	if (pread(fd, buf, (size_t)BUFFER_PAGES * page, 0) != (ssize_t)BUFFER_PAGES * page)
		return perror("pread"), 1;
	close(fd);
	unlink(path);

	/* Own counters, written without touching new memory. */
	getrusage(RUSAGE_SELF, &ru);
	snprintf(path, sizeof(path), "%s/rusage.json", dir);
	n = snprintf(out, sizeof(out), "{\"minflt\":%ld,\"majflt\":%ld}\n",
		     ru.ru_minflt, ru.ru_majflt);
	fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0 || write(fd, out, n) != n)
		return perror("rusage"), 1;
	close(fd);
	return 0;
}

/* Cost of one syscall as the target sees it: the observer's sys_enter and
 * sys_exit programs run inside every one of these calls. */
static int loop(long n, const char *path)
{
	char out[128];
	long start, ns;
	int fd, len;

	for (long i = 0; i < n / 10; i++) /* warm-up: caches, CPU frequency */
		syscall(SYS_getpid);
	start = now_ns();
	for (long i = 0; i < n; i++)
		syscall(SYS_getpid);
	ns = now_ns() - start;
	len = snprintf(out, sizeof(out), "{\"calls\":%ld,\"ns\":%ld}\n", n, ns);
	fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
	if (fd < 0 || write(fd, out, len) != len)
		return perror("loop"), 1;
	close(fd);
	return 0;
}

int main(int argc, char **argv)
{
	if (argc == 2 && !strcmp(argv[1], "blocked"))
		return blocked();
	if (argc == 2 && !strcmp(argv[1], "runnable"))
		return runnable();
	if (argc == 3 && !strcmp(argv[1], "faults"))
		return faults(argv[2]);
	if (argc == 4 && !strcmp(argv[1], "loop") && atol(argv[2]) > 0)
		return loop(atol(argv[2]), argv[3]);
	fprintf(stderr, "usage: %s blocked|runnable|faults DIR|loop N OUT\n", argv[0]);
	return 2;
}
