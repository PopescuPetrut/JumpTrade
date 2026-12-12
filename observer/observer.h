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
	/* Page faults (full mode), counted like the kernel's min_flt/maj_flt. */
	__u64 faults_minor;
	__u64 faults_major;
	/* Faults taken while a syscall of the same thread was in progress. */
	__u64 faults_in_syscall;
	/* Faults whose start time could not be stored: not in fault_hist. */
	__u64 faults_untimed;
	/* Handling time, first attempt to completion, syscall bucket edges. */
	__u64 fault_hist[SYSCALL_HIST_BUCKETS];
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

/* Scheduler phases. Index order is part of the binary layout. */
#define PHASE_RUNNING 0
#define PHASE_RUNNABLE 1
#define PHASE_BLOCKED 2
#define PHASE_UNKNOWN 3
#define SCHED_PHASES 4

/* One tracked thread, keyed by its kernel TID. */
struct thread_sched {
	__u64 last_ns; /* time of the last transition */
	__u64 ns[SCHED_PHASES]; /* cumulative time per phase */
	__u64 switches; /* switch-outs */
	__u64 migrations;
	__u32 state; /* PHASE_* */
	__u32 reserved;
};

/* Totals of exited threads plus health counters for the whole process. */
struct sched_totals {
	__u64 generation; /* bumped when a thread moves here from the map */
	__u64 ns[SCHED_PHASES];
	__u64 switches;
	__u64 migrations;
	__u64 untracked; /* target threads that could not be registered */
};

/* Value of syscall_start: entry time plus the thread's scheduler clock. */
struct call_start {
	__u64 start_ns;
	__u64 ns[SCHED_PHASES];
	__u64 switches;
	__u32 has_sched;
	__u32 reserved;
};

struct slow_call {
	__u64 start_ns;
	__u64 duration_ns;
	__s64 ret;
	__s64 nr;
	__u32 pid;
	__u32 tid;
	/* Valid only when has_phases: the parts add up to duration_ns. */
	__u64 phase_ns[SCHED_PHASES];
	__u64 switches;
	__u32 has_phases;
	__u32 reserved;
};

#endif /* OBSERVER_H */
