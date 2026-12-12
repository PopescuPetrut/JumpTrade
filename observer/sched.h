#ifndef PULSE_SCHED_H
#define PULSE_SCHED_H

#include <stdbool.h>
#include <linux/types.h>
#include "observer.h"

/* Process-wide scheduler totals at one instant: live threads with their
 * open span cut at that instant, plus every thread that already exited. */
struct sched_sample {
	__u64 ns[SCHED_PHASES];
	__u64 switches;
	__u64 migrations;
	__u64 untracked;
};

/* 0 on a consistent reading, -EAGAIN if threads kept exiting, or -errno. */
int sched_read(int threads_fd, int exited_fd, __u64 at, struct sched_sample *out);

/* Whether the interval prev -> cur may be published: complete coverage,
 * no ambiguous time, nothing went backwards. */
bool sched_interval_ok(const struct sched_sample *prev,
		       const struct sched_sample *cur);

void print_scheduler(const struct sched_sample *prev,
		     const struct sched_sample *cur, __u64 elapsed_ns);

#endif
