#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include "observer.h"

#define NSEC_PER_USEC 1000ULL
#define NSEC_PER_MSEC 1000000ULL

char LICENSE[] SEC("license") = "Dual BSD/GPL";

const volatile __u32 target_tgid;
const volatile __u64 pidns_dev;
const volatile __u64 pidns_ino;
const volatile __u32 wait_exec;
const volatile __u32 detailed;
const volatile __u64 threshold_ns;

/* Boundaries stay available even when both occur before the first sample. */
volatile __u64 launch_ns;
volatile __u64 last_exit_ns;
volatile __u32 skip_exec_return;
volatile __u32 detail_slot;

/* Syscall entry time per thread */
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 16384);
	__type(key, __u64);   /* pid_tgid */
	__type(value, __u64); /* entry time, ns */
} syscall_start SEC(".maps");

struct {
	__uint(type, BPF_MAP_TYPE_PERCPU_ARRAY);
	__uint(max_entries, 1);
	__type(key, __u32);
	__type(value, struct syscall_stats);
} stats SEC(".maps");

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

static __always_inline struct syscall_stats *this_cpu_stats(void)
{
	__u32 zero = 0;

	return bpf_map_lookup_elem(&stats, &zero);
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

static __always_inline void record_detail(__s64 nr, __s64 ret, __u64 duration)
{
	__u32 slot = detail_slot;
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
				      __u64 start, __u64 duration)
{
	struct slow_call *event;

	s->eligible_events++;
	event = bpf_ringbuf_reserve(&events, sizeof(*event), 0);
	if (!event) {
		s->dropped_events++;
		return;
	}
	event->start_ns = start - launch_ns;
	event->duration_ns = duration;
	event->nr = ctx->id;
	event->ret = ctx->ret;
	event->pid = pid_tgid >> 32;
	event->tid = (__u32)pid_tgid;
	bpf_ringbuf_submit(event, 0);
}

SEC("tracepoint/sched/sched_process_exec")
int on_exec(void *ctx)
{
	__u64 pid_tgid;

	if (wait_exec && !launch_ns && current_target(&pid_tgid)) {
		/* The launcher's exec entry occurred before our measurement. */
		skip_exec_return = 1;
		launch_ns = bpf_ktime_get_ns();
	}
	return 0;
}

SEC("tracepoint/raw_syscalls/sys_enter")
int on_sys_enter(void *ctx)
{
	__u64 pid_tgid;
	__u64 start;

	if ((wait_exec && !launch_ns) || !current_target(&pid_tgid))
		return 0;

	if (wait_exec && skip_exec_return)
		skip_exec_return = 0;

	/* A thread can resume on a different CPU before the syscall exits. */
	start = bpf_ktime_get_ns();
	if (bpf_map_update_elem(&syscall_start, &pid_tgid, &start, BPF_ANY)) {
		struct syscall_stats *s = this_cpu_stats();

		if (s)
			s->start_failures++;
	}
	return 0;
}

SEC("tracepoint/raw_syscalls/sys_exit")
int on_sys_exit(struct trace_event_raw_sys_exit *ctx)
{
	__u64 pid_tgid;
	struct syscall_stats *s;
	__u64 now, *start, entered, duration;

	if ((wait_exec && !launch_ns) || !current_target(&pid_tgid))
		return 0;
	if (wait_exec && skip_exec_return) {
		skip_exec_return = 0;
		return 0;
	}

	now = bpf_ktime_get_ns();
	s = this_cpu_stats();
	start = bpf_map_lookup_elem(&syscall_start, &pid_tgid);
	if (!start) {
		if (s)
			s->unmatched_exits++;
		return 0;
	}

	entered = *start;
	duration = now - entered;
	bpf_map_delete_elem(&syscall_start, &pid_tgid);
	if (s) {
		s->duration_hist[duration_bucket(duration)]++;
		if (ctx->ret < 0)
			s->errors++;
		if (detailed) {
			record_detail(ctx->id, ctx->ret, duration);
			if (duration >= threshold_ns)
				emit_call(ctx, s, pid_tgid, entered, duration);
		}
	}
	return 0;
}

SEC("tracepoint/sched/sched_process_exit")
int on_thread_exit(void *ctx)
{
	__u64 pid_tgid;

	if (!current_target(&pid_tgid))
		return 0;
	if (wait_exec && launch_ns)
		last_exit_ns = bpf_ktime_get_ns();
	bpf_map_delete_elem(&syscall_start, &pid_tgid);
	return 0;
}
