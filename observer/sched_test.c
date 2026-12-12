/*
 * Rootless tests for the scheduler accounting in sched_account.h, the same
 * code the BPF program runs. Cases follow docs/AGENT_HANDOFF.md section 8.
 *
 *     bazel test //observer:sched_test
 */
#include <stdio.h>
#include <stdlib.h>
#include <linux/types.h>

#include "observer.h"
#include "sched_account.h"

#define MS 1000000ULL
#define US 1000ULL

static int failures;

#define CHECK_EQ(what, got, want)                                              \
	do {                                                                   \
		unsigned long long g_ = (got), w_ = (want);                    \
		if (g_ != w_) {                                                \
			printf("  FAIL %s: got %llu, want %llu\n", what, g_, w_); \
			failures++;                                            \
		}                                                              \
	} while (0)

/* A syscall as the BPF program sees it: snapshot at entry and at exit. */
struct call {
	__u64 start, entry[SCHED_PHASES], entry_switches;
};

static void enter(struct call *c, const struct thread_sched *t, __u64 now)
{
	c->start = now;
	sched_snapshot(t, now, c->entry);
	c->entry_switches = t->switches;
}

static int leave(const struct call *c, const struct thread_sched *t, __u64 now,
		 __u64 phases[SCHED_PHASES], __u64 *switches)
{
	__u64 exit[SCHED_PHASES];

	sched_snapshot(t, now, exit);
	*switches = t->switches - c->entry_switches;
	return sched_phases(c->entry, exit, now - c->start, phases);
}

static void expect_phases(const char *name, int ok, const __u64 p[SCHED_PHASES],
			  __u64 running, __u64 runnable, __u64 blocked,
			  __u64 unknown, __u64 switches, __u64 want_switches)
{
	printf("%s\n", name);
	CHECK_EQ("split valid", ok, 1);
	CHECK_EQ("running", p[PHASE_RUNNING], running);
	CHECK_EQ("runnable", p[PHASE_RUNNABLE], runnable);
	CHECK_EQ("blocked", p[PHASE_BLOCKED], blocked);
	CHECK_EQ("unknown", p[PHASE_UNKNOWN], unknown);
	CHECK_EQ("switch-outs", switches, want_switches);
}

/* leave() must run before its switch count is read: separate statements. */
#define EXPECT(name, now, running, runnable, blocked, unknown, want_switches)  \
	do {                                                                   \
		int ok_ = leave(&c, &t, (now), p, &sw);                        \
		expect_phases(name, ok_, p, running, runnable, blocked,        \
			      unknown, sw, want_switches);                     \
	} while (0)

int main(void)
{
	struct thread_sched t;
	struct call c;
	__u64 p[SCHED_PHASES], sw, snap[SCHED_PHASES];
	__u64 base = 5 * MS; /* calls start after some earlier history */

	/* 1. Runs the whole time. */
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, base);
	EXPECT("running only, 0 -> 2 ms", base + 2 * MS,
	       2 * MS, 0, 0, 0, 0);

	/* 2. Blocked case (synthetic blocked fixture). */
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, base);
	sched_switch_out(&t, base + 250 * US, 0);
	sched_wakeup(&t, base + 11250 * US);
	sched_switch_in(&t, base + 11750 * US);
	EXPECT("sleep .25, wake 11.25, run 11.75, return 12", base + 12 * MS,
	       500 * US, 500 * US, 11 * MS, 0, 1);

	/* 3. Runnable case (synthetic runnable fixture). */
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, base);
	sched_switch_out(&t, base + 250 * US, 0);
	sched_wakeup(&t, base + 750 * US);
	sched_switch_in(&t, base + 11750 * US);
	EXPECT("sleep .25, wake .75, run 11.75, return 12", base + 12 * MS,
	       500 * US, 11 * MS, 500 * US, 0, 1);

	/* 4. Preempted while ready. */
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, base);
	sched_switch_out(&t, base + 1 * MS, 1);
	sched_switch_in(&t, base + 5 * MS);
	EXPECT("preempted at 1, resumed 5, return 6", base + 6 * MS,
	       2 * MS, 4 * MS, 0, 0, 1);

	/* 5. Duplicate wakeup keeps the original runnable start. */
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, base);
	sched_switch_out(&t, base + 1 * MS, 0);
	sched_wakeup(&t, base + 2 * MS);
	sched_wakeup(&t, base + 4 * MS);
	sched_switch_in(&t, base + 6 * MS);
	EXPECT("duplicate wakeup halfway through runnable", base + 7 * MS,
	       2 * MS, 4 * MS, 1 * MS, 0, 1);

	/* 6. Missing wakeup: the off-CPU span is unknown, the total survives. */
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, base);
	sched_switch_out(&t, base + 1 * MS, 0);
	sched_switch_in(&t, base + 9 * MS);
	EXPECT("missing wakeup between sleep and resume", base + 10 * MS,
	       2 * MS, 0, 0, 8 * MS, 1);

	/* 7. Call spanning a sample boundary: 995 -> 1007 ms from launch. */
	printf("call 995 -> 1007 ms, interval split at 1000 ms\n");
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, 995 * MS);
	sched_switch_out(&t, 995250 * US, 0);
	sched_snapshot(&t, 1000 * MS, snap); /* sample boundary */
	CHECK_EQ("blocked before boundary", snap[PHASE_BLOCKED], 4750 * US);
	CHECK_EQ("running before boundary", snap[PHASE_RUNNING], 995250 * US);
	sched_wakeup(&t, 1006250 * US);
	sched_switch_in(&t, 1006750 * US);
	CHECK_EQ("split valid", leave(&c, &t, 1007 * MS, p, &sw), 1);
	CHECK_EQ("whole call blocked", p[PHASE_BLOCKED], 11 * MS);
	sched_snapshot(&t, 1007 * MS, snap);
	CHECK_EQ("blocked after boundary", snap[PHASE_BLOCKED] - 4750 * US, 6250 * US);

	/* 8. Running 2.2 s with no switch: each interval gets its share. */
	printf("run 2.2 s without switching\n");
	sched_init(&t, 0, PHASE_RUNNING);
	{
		__u64 prev = 0, bounds[] = { 1000 * MS, 2000 * MS, 2200 * MS };
		__u64 want[] = { 1000 * MS, 1000 * MS, 200 * MS };

		for (int i = 0; i < 3; i++) {
			sched_snapshot(&t, bounds[i], snap);
			CHECK_EQ("interval cpu", snap[PHASE_RUNNING] - prev, want[i]);
			prev = snap[PHASE_RUNNING];
		}
	}

	/* 9. Two CPUs and two banks. A switch after the boundary must
	 * not change the first sample, even if the reader runs late. */
	{
		struct sched_totals bank[2] = {0}, snap_totals;
		__u64 cut = 100 * MS;

		CHECK_EQ("exact boundary", sample_bank(cut, cut), 0);
		CHECK_EQ("after boundary", sample_bank(cut, cut + 1), 1);
		CHECK_EQ("second bank", sample_bank(BANK_BIT | cut, cut), 1);
		CHECK_EQ("reused bank", sample_bank(BANK_BIT | cut, cut + 1), 0);
		sched_transition(&bank[0], NO_PHASE, PHASE_RUNNING, 0);
		sched_transition(&bank[sample_bank(cut, 110 * MS)],
				 PHASE_RUNNING, PHASE_BLOCKED, 110 * MS);
		snap_totals = bank[0];
		CHECK_EQ("closed first sample", sched_at(&snap_totals, cut), 1);
		CHECK_EQ("100% CPU before switch", snap_totals.ns[PHASE_RUNNING], cut);
		sched_transition(&bank[1], PHASE_BLOCKED, NO_PHASE, 150 * MS);
		sched_merge(&bank[0], &bank[1]);
		CHECK_EQ("final snapshot", sched_at(&bank[0], 150 * MS), 1);
		CHECK_EQ("no double count", bank[0].ns[PHASE_RUNNING], 110 * MS);
		CHECK_EQ("blocked until exit", bank[0].ns[PHASE_BLOCKED], 40 * MS);
	}

	{
		struct sched_totals a = {0}, b = {0};

		sched_transition(&a, NO_PHASE, PHASE_RUNNING, 0);
		sched_transition(&b, NO_PHASE, PHASE_RUNNABLE, 100 * MS);
		sched_transition(&b, PHASE_RUNNABLE, PHASE_RUNNING, 150 * MS);
		sched_transition(&b, PHASE_RUNNING, NO_PHASE, 600 * MS);
		sched_merge(&a, &b);
		CHECK_EQ("two threads", sched_at(&a, 1000 * MS), 1);
		CHECK_EQ("cpu of both threads", a.ns[PHASE_RUNNING], 1450 * MS);
		CHECK_EQ("new thread runnable", a.ns[PHASE_RUNNABLE], 50 * MS);
	}

	/* 10. A migration changes nothing in the phases. */
	sched_init(&t, 0, PHASE_RUNNING);
	enter(&c, &t, base);
	sched_switch_out(&t, base + 1 * MS, 1);
	t.migrations++; /* moved to another CPU while ready */
	sched_switch_in(&t, base + 3 * MS);
	EXPECT("migration during a call", base + 4 * MS,
	       2 * MS, 2 * MS, 0, 0, 1);
	CHECK_EQ("migrations", t.migrations, 1);

	/* 11. Inconsistent snapshots are rejected rather than published. */
	printf("inconsistent split is rejected\n");
	{
		__u64 entry[SCHED_PHASES] = { 5, 0, 0, 0 }, exit[SCHED_PHASES] = { 4, 0, 0, 0 };

		CHECK_EQ("negative phase", sched_phases(entry, exit, 0, p), 0);
		exit[PHASE_RUNNING] = 10;
		CHECK_EQ("sum differs from duration", sched_phases(entry, exit, 6, p), 0);
	}

	/* 12. Reversed timestamps never move time backwards. */
	printf("reversed timestamp is ignored\n");
	sched_init(&t, 10 * MS, PHASE_RUNNING);
	sched_charge(&t, 5 * MS);
	CHECK_EQ("last_ns unchanged", t.last_ns, 10 * MS);
	CHECK_EQ("nothing charged", t.ns[PHASE_RUNNING], 0);

	/* Only the child's synthetic clone return is exempt from pairing. */
	CHECK_EQ("child clone", child_clone_return(56, 0, 1, 56, 435), 1);
	CHECK_EQ("child clone3", child_clone_return(435, 0, 1, 56, 435), 1);
	CHECK_EQ("parent clone", child_clone_return(56, 42, 1, 56, 435), 0);
	CHECK_EQ("failed clone", child_clone_return(56, -1, 1, 56, 435), 0);
	CHECK_EQ("other zero return", child_clone_return(3, 0, 1, 56, 435), 0);
	CHECK_EQ("leader", child_clone_return(56, 0, 0, 56, 435), 0);

	if (failures) {
		printf("%d check(s) failed\n", failures);
		return EXIT_FAILURE;
	}
	printf("all scheduler accounting checks passed\n");
	return EXIT_SUCCESS;
}
