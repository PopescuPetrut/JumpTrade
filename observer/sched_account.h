/*
 * Per-thread scheduler accounting, shared by the BPF program and the
 * rootless unit test (sched_test.c), so the test exercises the same code
 * that runs in the kernel.
 *
 * A thread is always in exactly one phase. Every transition first charges
 * the time since the previous transition to the phase being left, so the
 * four cumulative totals always add up to the observed lifetime. A snapshot
 * at time T adds the still-open span, which lets a syscall (or a sample
 * boundary) take a consistent reading without changing the record.
 *
 * Ambiguous histories are charged to UNKNOWN instead of being guessed:
 * a switch-in while BLOCKED means the wakeup was missed, and a switch-in
 * or switch-out from an unexpected state means a transition was missed.
 *
 * The includer provides __u64/__u32 (vmlinux.h or linux/types.h) and
 * observer.h.
 */
#ifndef PULSE_SCHED_ACCOUNT_H
#define PULSE_SCHED_ACCOUNT_H

#ifndef __always_inline
#define __always_inline inline __attribute__((always_inline))
#endif

static __always_inline void sched_init(struct thread_sched *t, __u64 now,
				       __u32 state)
{
	for (int i = 0; i < SCHED_PHASES; i++)
		t->ns[i] = 0;
	t->last_ns = now;
	t->switches = 0;
	t->migrations = 0;
	t->state = state & (SCHED_PHASES - 1);
	t->reserved = 0;
}

/* Exits exactly at the boundary belong to the closing interval. */
static __always_inline __u32 sample_bank(__u64 boundary, __u64 now)
{
	return (boundary >> 63) ^ (now > (boundary & TIME_MASK));
}

/* Process accounting is independent of the lifetime of the TID record.
 * Closing the last span on exit is the only transfer required. */
static __always_inline void sched_transition(struct sched_totals *sum,
					    __u32 from, __u32 to, __u64 now)
{
	if (from < SCHED_PHASES) {
		sum->ns[from] += now;
		sum->open[from]--;
	}
	if (to < SCHED_PHASES) {
		sum->ns[to] -= now;
		sum->open[to]++;
	}
}

static __always_inline void sched_merge(struct sched_totals *a,
				       const struct sched_totals *b)
{
	for (int i = 0; i < SCHED_PHASES; i++) {
		a->ns[i] += b->ns[i];
		a->open[i] += b->open[i];
	}
	a->switches += b->switches;
	a->migrations += b->migrations;
	a->uncertain += b->uncertain;
}

static __always_inline int sched_at(struct sched_totals *sum, __u64 boundary)
{
	for (int i = 0; i < SCHED_PHASES; i++) {
		if (sum->open[i] > 16384)
			return 0;
		sum->ns[i] += sum->open[i] * boundary;
	}
	return !sum->uncertain && !sum->ns[PHASE_UNKNOWN];
}

/* Close the open span at now. Reversed timestamps are ignored. */
static __always_inline void sched_charge(struct thread_sched *t, __u64 now)
{
	if (now > t->last_ns) {
		t->ns[t->state & (SCHED_PHASES - 1)] += now - t->last_ns;
		t->last_ns = now;
	}
}

/* still_ready: preempted, or switched out while TASK_RUNNING. */
static __always_inline void sched_switch_out(struct thread_sched *t,
					     __u64 now, int still_ready)
{
	if (t->state != PHASE_RUNNING)
		t->state = PHASE_UNKNOWN; /* missed a switch-in */
	sched_charge(t, now);
	t->switches++;
	t->state = still_ready ? PHASE_RUNNABLE : PHASE_BLOCKED;
}

static __always_inline void sched_switch_in(struct thread_sched *t, __u64 now)
{
	/* From BLOCKED the wakeup was missed; from RUNNING a switch-out was. */
	if (t->state == PHASE_BLOCKED || t->state == PHASE_RUNNING)
		t->state = PHASE_UNKNOWN;
	sched_charge(t, now);
	t->state = PHASE_RUNNING;
}

/* Only a blocked thread becomes runnable. Duplicate wakeups keep the
 * original start of the runnable wait. */
static __always_inline void sched_wakeup(struct thread_sched *t, __u64 now)
{
	if (t->state != PHASE_BLOCKED)
		return;
	sched_charge(t, now);
	t->state = PHASE_RUNNABLE;
}

/* Cumulative totals as of now, including the open span. */
static __always_inline void sched_snapshot(const struct thread_sched *t,
					   __u64 now, __u64 out[SCHED_PHASES])
{
	for (int i = 0; i < SCHED_PHASES; i++)
		out[i] = t->ns[i];
	if (now > t->last_ns)
		out[t->state & (SCHED_PHASES - 1)] += now - t->last_ns;
}

/*
 * Split one syscall: exit snapshot minus entry snapshot. Returns 1 only
 * when every phase is non-negative and the parts add up to the measured
 * duration exactly; otherwise the caller publishes no phases.
 */
static __always_inline int sched_phases(const __u64 entry[SCHED_PHASES],
					const __u64 exit[SCHED_PHASES],
					__u64 duration, __u64 out[SCHED_PHASES])
{
	__u64 sum = 0;

	for (int i = 0; i < SCHED_PHASES; i++) {
		if (exit[i] < entry[i])
			return 0;
		out[i] = exit[i] - entry[i];
		sum += out[i];
	}
	return sum == duration;
}

#endif /* PULSE_SCHED_ACCOUNT_H */
