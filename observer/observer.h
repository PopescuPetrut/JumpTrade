/* Types shared by observer.bpf.c and main.c. */
#ifndef OBSERVER_H
#define OBSERVER_H

/* <10us, <100us, <1ms, <10ms, >=10ms */
#define SYSCALL_HIST_BUCKETS 5
#define DURATION_BINS 64
#define SYSCALL_LIMIT 512

struct syscall_stats {
	/* Completed syscalls, bucketed by duration. */
	__u64 duration_hist[SYSCALL_HIST_BUCKETS];
	/* Negative return values. */
	__u64 errors;
	/* Exits without a recorded entry. */
	__u64 unmatched_exits;
	/* Entry timestamps that could not be stored. */
	__u64 start_failures;
	/* Cumulative health counters for the optional event stream. */
	__u64 eligible_events;
	__u64 dropped_events;
};

struct syscall_detail {
	__u64 count;
	__u64 errors;
	__u64 total_ns;
	__u64 max_ns;
};

struct interval_detail {
	__u64 bins[DURATION_BINS];
	struct syscall_detail calls[SYSCALL_LIMIT];
};

struct slow_call {
	__u64 start_ns;
	__u64 duration_ns;
	__s64 ret;
	__s64 nr;
	__u32 pid;
	__u32 tid;
};

#endif /* OBSERVER_H */
