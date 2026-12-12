#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include "observer.h"
#include "sched_account.h"

#define NSEC_PER_USEC 1000ULL
#define NSEC_PER_MSEC 1000000ULL

char LICENSE[] SEC("license") = "Dual BSD/GPL";

const volatile __u32 target_tgid;
const volatile __s64 clone_nr;
const volatile __s64 clone3_nr;
const volatile __u64 pidns_dev;
const volatile __u64 pidns_ino;
const volatile __u32 wait_exec;
const volatile __u32 detailed;
const volatile __u64 threshold_ns;
const volatile __u64 interval_ns;
const volatile __u64 duration_ns;

/* Boundaries stay available even when both occur before the first sample. */
volatile __u64 launch_ns;
volatile __u64 last_exit_ns;
volatile __u32 skip_exec_return;
volatile __u64 boundary;
volatile __u64 stop_ns;
/* Kernel (init namespace) TGID of the target, learned at exec. Scheduler
 * hooks see other tasks as current, so they match on task->tgid. */
volatile __u32 kernel_tgid;

/* Syscall entry time per thread, plus its scheduler clock at entry */
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 16384);
	__type(key, __u64);   /* namespace pid_tgid */
	__type(value, struct call_start);
} syscall_start SEC(".maps");

/* Scheduler state per target thread, keyed by kernel TID (full mode). */
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 16384);
	__type(key, __u32);
	__type(value, struct thread_sched);
} sched_threads SEC(".maps");

struct {
	__uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
	__uint(max_entries, 1);
	__type(key, __u32);
	__type(value, struct cpu_stats);
} stats SEC(".maps");

/* Start of the page fault a target thread is handling (full mode). */
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 16384);
	__type(key, __u32);   /* namespace tid */
	__type(value, __u64);
} fault_start SEC(".maps");

/* Swap slots at the sample boundary. A maximum cannot be differenced. */
struct {
	__uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
	__uint(max_entries, 2);
	__type(key, __u32);
	__type(value, struct interval_detail);
} details SEC(".maps");

struct {
	__uint(type, BPF_MAP_TYPE_RINGBUF);
	__uint(max_entries, 1 << 20);
} events SEC(".maps");

/* The PID supplied by the shell is local to its PID namespace (e.g. WSL2). */
static __always_inline bool current_target(__u64 *pid_tgid)
{
	struct bpf_pidns_info ids;

	if (bpf_get_ns_current_pid_tgid(pidns_dev, pidns_ino, &ids, sizeof(ids)))
		return false;
	if (ids.tgid != target_tgid)
		return false;

	*pid_tgid = ((__u64)ids.tgid << 32) | ids.pid;
	return true;
}

/* Cheap pre-filter for the global syscall and fault hooks: once the target's
 * kernel TGID is known, any other process is rejected with one helper call,
 * before the namespace lookup in current_target(). */
static __always_inline bool other_process(void)
{
	__u32 k = kernel_tgid;

	return k && (__u32)(bpf_get_current_pid_tgid() >> 32) != k;
}

/* Mark a writer BEFORE taking the timestamp. Once the boundary has passed,
 * user space waits for each CPU to have no in-flight writer before reusing
 * that bank. Updates starting later already belong to the other bank. */
struct update {
	struct cpu_stats *cpu;
	struct syscall_stats *stats;
	__u64 now;
	__u32 slot;
};

static __always_inline void end_update(struct update *u)
{
	__sync_fetch_and_add(&u->cpu->writers, -1);
}

static __always_inline bool begin_update(struct update *u)
{
	__u32 zero = 0;
	__u64 stop;

	u->cpu = bpf_map_lookup_elem(&stats, &zero);
	if (!u->cpu)
		return false;
	__sync_fetch_and_add(&u->cpu->writers, 1);
	u->now = bpf_ktime_get_ns();
	stop = stop_ns;
	if (stop && u->now > stop) {
		end_update(u);
		return false;
	}
	u->slot = sample_bank(boundary, u->now);
	u->stats = &u->cpu->bank[u->slot & 1];
	return true;
}

static __always_inline void sched_register(__u32 tid, __u64 now, __u32 state,
					   struct sched_totals *sum)
{
	struct thread_sched fresh;

	sched_init(&fresh, now, state);
	if (bpf_map_update_elem(&sched_threads, &tid, &fresh, BPF_NOEXIST))
		sum->uncertain++;
	else
		sched_transition(sum, NO_PHASE, state, now);
}

static __always_inline struct thread_sched *sched_member(struct task_struct *task)
{
	__u32 tid;

	if (!kernel_tgid || task->tgid != kernel_tgid)
		return NULL;
	tid = task->pid;
	return bpf_map_lookup_elem(&sched_threads, &tid);
}

static __always_inline __u32 duration_bucket(__u64 ns)
{
	if (ns < 10 * NSEC_PER_USEC)
		return 0;
	if (ns < 100 * NSEC_PER_USEC)
		return 1;
	if (ns < NSEC_PER_MSEC)
		return 2;
	if (ns < 10 * NSEC_PER_MSEC)
		return 3;
	return 4;
}

/* ceil(log2(ns)), with 0 and 1 ns in bin 0. No floating point in BPF. */
static __always_inline __u32 duration_bin(__u64 ns)
{
	__u64 value;
	__u32 index = 0;

	if (ns <= 1)
		return 0;
	value = ns - 1;
#pragma unroll
	for (int shift = 32; shift > 0; shift >>= 1) {
		if (value >> shift) {
			value >>= shift;
			index += shift;
		}
	}
	return index < DURATION_BINS - 1 ? index + 1 : DURATION_BINS - 1;
}

static __always_inline void record_detail(__s64 nr, __s64 ret, __u64 duration, __u32 slot)
{
	struct interval_detail *interval = bpf_map_lookup_elem(&details, &slot);
	struct syscall_detail *call;

	if (!interval)
		return;
	interval->bins[duration_bin(duration)]++;
	if ((__u64)nr >= SYSCALL_LIMIT)
		return;

	call = &interval->calls[nr];
	call->count++;
	if (ret < 0)
		call->errors++;
	call->total_ns += duration;
	if (duration > call->max_ns)
		call->max_ns = duration;
}

static __always_inline void emit_call(struct trace_event_raw_sys_exit *ctx,
				      struct syscall_stats *s, __u64 pid_tgid,
				      const struct call_start *entry,
				      __u64 now, __u64 duration)
{
	struct slow_call *event;
	struct thread_sched *t;
	__u32 tid;

	s->eligible_events++;
	event = bpf_ringbuf_reserve(&events, sizeof(*event), 0);
	if (!event) {
		s->dropped_events++;
		return;
	}
	event->start_ns = entry->start_ns - launch_ns;
	event->duration_ns = duration;
	event->nr = ctx->id;
	event->ret = ctx->ret;
	event->pid = pid_tgid >> 32;
	event->tid = (__u32)pid_tgid;
	event->switches = 0;
	event->has_phases = 0;
	event->reserved = 0;
	for (int i = 0; i < SCHED_PHASES; i++)
		event->phase_ns[i] = 0;

	/* Split the call with the thread's scheduler clock, if it was known
	 * at entry. A split that does not add up exactly is not published. */
	tid = (__u32)bpf_get_current_pid_tgid();
	t = entry->has_sched ? bpf_map_lookup_elem(&sched_threads, &tid) : NULL;
	if (t) {
		__u64 exit[SCHED_PHASES];

		sched_snapshot(t, now, exit);
		if (sched_phases(entry->ns, exit, duration, event->phase_ns) &&
		    t->switches >= entry->switches) {
			event->switches = t->switches - entry->switches;
			event->has_phases = 1;
		}
	}
	bpf_ringbuf_submit(event, 0);
}

SEC("tracepoint/sched/sched_process_exec")
int on_exec(void *ctx)
{
	__u64 pid_tgid;

	if (wait_exec && !launch_ns && current_target(&pid_tgid)) {
		__u64 now = bpf_ktime_get_ns();
		__u64 kernel_ids = bpf_get_current_pid_tgid();

		/* The launcher's exec entry occurred before our measurement. */
		skip_exec_return = 1;
		kernel_tgid = kernel_ids >> 32;
		/* Time zero: the target is running on this CPU right now. */
		stop_ns = duration_ns ? now + duration_ns : 0;
		boundary = now + (duration_ns && duration_ns < interval_ns
				  ? duration_ns : interval_ns);
		if (detailed) {
			__u32 zero = 0;
			struct cpu_stats *cpu = bpf_map_lookup_elem(&stats, &zero);

			if (cpu)
				sched_register((__u32)kernel_ids, now, PHASE_RUNNING,
					       &cpu->bank[0].sched);
		}
		launch_ns = now;
	}
	return 0;
}

SEC("tracepoint/raw_syscalls/sys_enter")
int on_sys_enter(void *ctx)
{
	struct call_start entry = {};
	struct thread_sched *t;
	__u64 pid_tgid;
	__u32 tid;

	if (other_process() || (wait_exec && !launch_ns) || !current_target(&pid_tgid))
		return 0;
	/* Attach mode learns the kernel TGID from the target's first syscall. */
	if (!kernel_tgid)
		kernel_tgid = bpf_get_current_pid_tgid() >> 32;

	if (wait_exec && skip_exec_return)
		skip_exec_return = 0;

	/* A thread can resume on a different CPU before the syscall exits. */
	entry.start_ns = bpf_ktime_get_ns();
	if (detailed) {
		/* Same timestamp for the duration and the scheduler snapshot. */
		tid = (__u32)bpf_get_current_pid_tgid();
		t = bpf_map_lookup_elem(&sched_threads, &tid);
		if (t) {
			sched_snapshot(t, entry.start_ns, entry.ns);
			entry.switches = t->switches;
			entry.has_sched = 1;
		}
	}
	if (bpf_map_update_elem(&syscall_start, &pid_tgid, &entry, BPF_ANY)) {
		struct update u;

		if (begin_update(&u)) {
			u.stats->start_failures++;
			end_update(&u);
		}
	}
	return 0;
}

SEC("tracepoint/raw_syscalls/sys_exit")
int on_sys_exit(struct trace_event_raw_sys_exit *ctx)
{
	__u64 pid_tgid;
	struct update u;
	struct call_start *start, entry;
	__u64 duration;

	if (other_process() || (wait_exec && !launch_ns) || !current_target(&pid_tgid))
		return 0;
	if (wait_exec && skip_exec_return) {
		skip_exec_return = 0;
		return 0;
	}

	if (!begin_update(&u))
		return 0;
	start = bpf_map_lookup_elem(&syscall_start, &pid_tgid);
	if (!start) {
		/* clone enters once in the parent and can return in both threads.
		 * Only the parent owns a timed syscall. A new worker's zero
		 * return has no entry by design, even with full coverage. */
		if (!child_clone_return(ctx->id, ctx->ret, (__u32)pid_tgid != target_tgid,
					clone_nr, clone3_nr))
			u.stats->unmatched_exits++;
		end_update(&u);
		return 0;
	}

	entry = *start;
	duration = u.now - entry.start_ns;
	bpf_map_delete_elem(&syscall_start, &pid_tgid);
	u.stats->duration_hist[duration_bucket(duration)]++;
	if (ctx->ret < 0)
		u.stats->errors++;
	if (detailed) {
		record_detail(ctx->id, ctx->ret, duration, u.slot);
		if (duration >= threshold_ns)
			emit_call(ctx, u.stats, pid_tgid, &entry, u.now, duration);
	}
	end_update(&u);
	return 0;
}

SEC("tracepoint/sched/sched_process_exit")
int on_thread_exit(void *ctx)
{
	__u64 pid_tgid;
	struct thread_sched *t;
	struct update u;
	__u32 tid;

	if (!current_target(&pid_tgid))
		return 0;
	tid = (__u32)bpf_get_current_pid_tgid();
	if ((!wait_exec || launch_ns) && begin_update(&u)) {
		last_exit_ns = u.now;
		t = detailed ? bpf_map_lookup_elem(&sched_threads, &tid) : NULL;
		if (t)
			sched_transition(&u.stats->sched, t->state, NO_PHASE, u.now);
		end_update(&u);
	} else if (stop_ns) {
		last_exit_ns = stop_ns;
	}
	bpf_map_delete_elem(&sched_threads, &tid);
	bpf_map_delete_elem(&syscall_start, &pid_tgid);
	tid = (__u32)pid_tgid;
	bpf_map_delete_elem(&fault_start, &tid);
	return 0;
}

/*
 * Scheduler hooks, loaded only in full mode. Typed BTF tracepoints give the
 * task pointers, so each side of a switch is matched on its own: at a wakeup
 * or switch, current is often a different process.
 */
SEC("tp_btf/sched_switch")
int BPF_PROG(on_sched_switch, bool preempt, struct task_struct *prev,
	     struct task_struct *next, unsigned int prev_state)
{
	struct thread_sched *out = sched_member(prev);
	struct thread_sched *in = sched_member(next);
	struct update u;
	struct sched_totals *sum;

	/* Keep two separate null checks. LLVM otherwise ORs two map pointers,
	 * which the BPF verifier rejects. */
	if (!out) {
		barrier_var(in);
		if (!in)
			return 0;
	}
	if (!begin_update(&u))
		return 0;
	sum = &u.stats->sched;
	if (out) {
		__u32 from = out->state;

		if (from != PHASE_RUNNING)
			sum->uncertain++;
		sched_switch_out(out, u.now, preempt || prev_state == 0);
		sched_transition(sum, from, out->state, u.now);
		sum->switches++;
	}
	if (in) {
		__u32 from = in->state;

		if (from != PHASE_RUNNABLE)
			sum->uncertain++;
		sched_switch_in(in, u.now);
		sched_transition(sum, from, PHASE_RUNNING, u.now);
	}
	end_update(&u);
	return 0;
}

SEC("tp_btf/sched_wakeup")
int BPF_PROG(on_sched_wakeup, struct task_struct *p)
{
	struct thread_sched *t = sched_member(p);
	struct update u;

	if (t && t->state == PHASE_BLOCKED && begin_update(&u)) {
		sched_wakeup(t, u.now);
		sched_transition(&u.stats->sched, PHASE_BLOCKED, PHASE_RUNNABLE, u.now);
		end_update(&u);
	}
	return 0;
}

SEC("tp_btf/sched_wakeup_new")
int BPF_PROG(on_sched_wakeup_new, struct task_struct *p)
{
	struct update u;

	if (kernel_tgid && p->tgid == kernel_tgid && begin_update(&u)) {
		sched_register(p->pid, u.now, PHASE_RUNNABLE, &u.stats->sched);
		end_update(&u);
	}
	return 0;
}

SEC("tp_btf/sched_migrate_task")
int BPF_PROG(on_sched_migrate, struct task_struct *p, int dest_cpu)
{
	struct update u;

	if (sched_member(p) && begin_update(&u)) {
		u.stats->sched.migrations++;
		end_update(&u);
	}
	return 0;
}

/*
 * Page faults, loaded only in full mode. handle_mm_fault() is where every
 * user fault and get_user_pages() fault is resolved, and it returns the
 * classification. Counting follows mm_account_fault(): an attempt that
 * returns VM_FAULT_RETRY is not counted (the retry is), errors are not
 * counted, and a fault is major if it did I/O or needed a retry.
 */
#define FAULT_ERROR (VM_FAULT_OOM | VM_FAULT_SIGBUS | VM_FAULT_SIGSEGV | \
		     VM_FAULT_HWPOISON | VM_FAULT_HWPOISON_LARGE | VM_FAULT_FALLBACK)

SEC("fentry/handle_mm_fault")
int BPF_PROG(on_fault_enter, struct vm_area_struct *vma, unsigned long address,
	     unsigned int flags, struct pt_regs *regs)
{
	__u64 pid_tgid, now;
	__u32 tid;

	if (other_process() || (wait_exec && !launch_ns) || !current_target(&pid_tgid))
		return 0;
	tid = (__u32)pid_tgid;
	/* A retry keeps the start of the first attempt, which did the I/O. */
	if ((flags & FAULT_FLAG_TRIED) && bpf_map_lookup_elem(&fault_start, &tid))
		return 0;
	now = bpf_ktime_get_ns();
	bpf_map_update_elem(&fault_start, &tid, &now, BPF_ANY);
	return 0;
}

SEC("fexit/handle_mm_fault")
int BPF_PROG(on_fault_exit, struct vm_area_struct *vma, unsigned long address,
	     unsigned int flags, struct pt_regs *regs, vm_fault_t ret)
{
	struct update u;
	struct syscall_stats *s;
	__u64 pid_tgid, *start;
	__u32 tid;

	if (other_process() || (wait_exec && !launch_ns) || !current_target(&pid_tgid))
		return 0;
	if (ret & VM_FAULT_RETRY)
		return 0;
	if (!begin_update(&u))
		return 0;
	tid = (__u32)pid_tgid;
	start = bpf_map_lookup_elem(&fault_start, &tid);
	s = u.stats;
	if (!(ret & FAULT_ERROR)) {
		if ((ret & VM_FAULT_MAJOR) || (flags & FAULT_FLAG_TRIED))
			s->faults_major++;
		else
			s->faults_minor++;
		if (start && u.now >= *start)
			s->fault_hist[duration_bucket(u.now - *start)]++;
		else
			s->faults_untimed++;
		if (bpf_map_lookup_elem(&syscall_start, &pid_tgid))
			s->faults_in_syscall++;
	}
	if (start)
		bpf_map_delete_elem(&fault_start, &tid);
	end_update(&u);
	return 0;
}
