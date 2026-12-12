/*
 * Read process scheduler totals at a sample boundary.
 *
 * Threads update their records from any CPU while we read, and an exiting
 * thread moves its totals from the per-thread map into sched_exited. The
 * reader therefore:
 *   - copies each thread record twice and accepts it only when both copies
 *     agree (no torn read),
 *   - reads sched_exited before and after the map walk and retries if its
 *     generation changed (a thread could otherwise be counted twice or not
 *     at all).
 */
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <bpf/bpf.h>

#include "sched.h"
#include "sched_account.h"

/* Thread exits bump the generation. A process that starts and ends hundreds
 * of threads per second can overlap several reads in a row. */
#define READ_ATTEMPTS 64
#define COPY_ATTEMPTS 4

static int read_thread(int fd, __u32 key, struct thread_sched *out)
{
	struct thread_sched again;

	for (int i = 0; i < COPY_ATTEMPTS; i++) {
		if (bpf_map_lookup_elem(fd, &key, out))
			return -errno;
		if (bpf_map_lookup_elem(fd, &key, &again))
			return -errno;
		if (!memcmp(out, &again, sizeof(again)))
			return 0;
	}
	return -EAGAIN;
}

static int read_once(int threads_fd, int exited_fd, __u64 at,
		     struct sched_sample *out)
{
	struct sched_totals before, after;
	__u32 zero = 0, key, prev_key;
	bool first = true;
	int err;

	if (bpf_map_lookup_elem(exited_fd, &zero, &before))
		return -errno;
	memset(out, 0, sizeof(*out));
	for (int i = 0; i < SCHED_PHASES; i++)
		out->ns[i] = before.ns[i];
	out->switches = before.switches;
	out->migrations = before.migrations;
	out->untracked = before.untracked;

	while (!bpf_map_get_next_key(threads_fd, first ? NULL : &prev_key, &key)) {
		struct thread_sched t;
		__u64 snap[SCHED_PHASES];

		first = false;
		prev_key = key;
		err = read_thread(threads_fd, key, &t);
		if (err == -ENOENT)
			continue; /* exited meanwhile: the generation check decides */
		if (err)
			return err;
		sched_snapshot(&t, at, snap);
		for (int i = 0; i < SCHED_PHASES; i++)
			out->ns[i] += snap[i];
		out->switches += t.switches;
		out->migrations += t.migrations;
	}
	if (errno != ENOENT)
		return -errno;

	if (bpf_map_lookup_elem(exited_fd, &zero, &after))
		return -errno;
	return before.generation == after.generation ? 0 : -EAGAIN;
}

int sched_read(int threads_fd, int exited_fd, __u64 at, struct sched_sample *out)
{
	int err = -EAGAIN;

	for (int i = 0; i < READ_ATTEMPTS && err == -EAGAIN; i++)
		err = read_once(threads_fd, exited_fd, at, out);
	return err;
}

bool sched_interval_ok(const struct sched_sample *prev,
		       const struct sched_sample *cur)
{
	if (cur->untracked || cur->ns[PHASE_UNKNOWN] != prev->ns[PHASE_UNKNOWN])
		return false;
	for (int i = 0; i < SCHED_PHASES; i++)
		if (cur->ns[i] < prev->ns[i])
			return false;
	return cur->switches >= prev->switches &&
	       cur->migrations >= prev->migrations;
}

void print_scheduler(const struct sched_sample *prev,
		     const struct sched_sample *cur, __u64 elapsed_ns)
{
	__u64 cpu = cur->ns[PHASE_RUNNING] - prev->ns[PHASE_RUNNING];

	/* cpu_time_ns is cumulative since launch; the rest is per interval. */
	printf(",\"scheduler\":{\"cpu_time_ns\":%llu,\"cpu_percent\":%.4f,"
	       "\"blocked_ns\":%llu,\"runnable_ns\":%llu,"
	       "\"context_switches\":%llu,\"migrations\":%llu}",
	       (unsigned long long)cur->ns[PHASE_RUNNING],
	       100.0 * (double)cpu / (double)elapsed_ns,
	       (unsigned long long)(cur->ns[PHASE_BLOCKED] - prev->ns[PHASE_BLOCKED]),
	       (unsigned long long)(cur->ns[PHASE_RUNNABLE] - prev->ns[PHASE_RUNNABLE]),
	       (unsigned long long)(cur->switches - prev->switches),
	       (unsigned long long)(cur->migrations - prev->migrations));
}
