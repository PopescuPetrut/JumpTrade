#include <stdio.h>
#include "sched.h"

void print_scheduler(const struct sched_totals *prev,
		     const struct sched_totals *cur, __u64 elapsed_ns)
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
