#ifndef PULSE_SCHED_H
#define PULSE_SCHED_H

#include <stdbool.h>
#include <linux/types.h>
#include "observer.h"

void print_scheduler(const struct sched_totals *prev,
		     const struct sched_totals *cur, __u64 elapsed_ns);

#endif
