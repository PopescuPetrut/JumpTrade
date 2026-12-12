#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/syscall.h>
#include <bpf/libbpf.h>

#include "detail.h"

static const char *const syscall_names[] = {
#include "syscall_names.inc"
};

static const char *syscall_name(__s64 nr, char fallback[32])
{
	if ((__u64)nr < sizeof(syscall_names) / sizeof(*syscall_names) &&
	    syscall_names[nr])
		return syscall_names[nr];
	snprintf(fallback, 32, "nr_%lld", (long long)nr);
	return fallback;
}

static void add_detail(struct interval_detail *dst,
		       const struct interval_detail *src)
{
	for (int b = 0; b < DURATION_BINS; b++)
		dst->bins[b] += src->bins[b];

	for (int nr = 0; nr < SYSCALL_LIMIT; nr++) {
		const struct syscall_detail *call = &src->calls[nr];
		struct syscall_detail *total = &dst->calls[nr];

		if (!call->count)
			continue;
		total->count += call->count;
		total->errors += call->errors;
		total->total_ns += call->total_ns;
		if (call->max_ns > total->max_ns)
			total->max_ns = call->max_ns;
	}
}

/* The BPF program is already updating the other slot. */
int read_detail(struct detail_reader *reader, const struct bpf_map *map,
		__u32 slot, int ncpus)
{
	size_t bytes = ncpus * sizeof(*reader->percpu);
	int err;

	err = bpf_map__lookup_elem(map, &slot, sizeof(slot), reader->percpu,
				   bytes, 0);
	if (err)
		return err;
	memset(&reader->total, 0, sizeof(reader->total));
	for (int cpu = 0; cpu < ncpus; cpu++)
		add_detail(&reader->total, &reader->percpu[cpu]);

	memset(reader->percpu, 0, bytes);
	return bpf_map__update_elem(map, &slot, sizeof(slot), reader->percpu,
				    bytes, 0);
}

void print_detail(const struct interval_detail *interval, __u64 calls,
		  __u64 errors)
{
	__u64 bin_count = 0, call_count = 0, error_count = 0;
	const char *sep = "";
	char fallback[32];

	/* Concurrent exits may land between two map reads. Never publish a
	 * partial breakdown as if it covered all the matched calls.
	 */
	for (int b = 0; b < DURATION_BINS; b++)
		bin_count += interval->bins[b];
	if (bin_count == calls) {
		printf(",\"duration_bins\":{");
		for (int b = 0; b < DURATION_BINS; b++) {
			if (interval->bins[b]) {
				printf("%s\"%d\":%llu", sep, b, interval->bins[b]);
				sep = ",";
			}
		}
		printf("}");
	}

	for (int nr = 0; nr < SYSCALL_LIMIT; nr++) {
		call_count += interval->calls[nr].count;
		error_count += interval->calls[nr].errors;
	}
	if (call_count != calls || error_count != errors)
		return;

	sep = "";
	printf(",\"syscalls\":[");
	for (int nr = 0; nr < SYSCALL_LIMIT; nr++) {
		const struct syscall_detail *call = &interval->calls[nr];

		if (!call->count)
			continue;
		printf("%s{\"name\":\"%s\",\"count\":%llu,\"errors\":%llu,"
		       "\"total_ns\":%llu,\"max_ns\":%llu}",
		       sep, syscall_name(nr, fallback), call->count, call->errors,
		       call->total_ns, call->max_ns);
		sep = ",";
	}
	printf("]");
}

int print_event(void *context, void *data, size_t size)
{
	struct detail_reader *reader = context;
	const struct slow_call *event = data;
	char fallback[32];

	if (size != sizeof(*event))
		return -EINVAL;
	printf("{\"event\":\"slow_syscall\",\"id\":%llu,\"pid\":%u,\"tid\":%u,"
	       "\"syscall\":\"%s\",\"start_ns\":%llu,\"duration_ns\":%llu,"
	       "\"ret\":%lld",
	       ++reader->event_count, event->pid, event->tid,
	       syscall_name(event->nr, fallback), event->start_ns,
	       event->duration_ns, event->ret);
	/* Phases only when the kernel verified they add up to the duration. */
	if (event->has_phases)
		printf(",\"phases\":{\"running_ns\":%llu,\"blocked_ns\":%llu,"
		       "\"runnable_ns\":%llu,\"unknown_ns\":%llu},"
		       "\"context_switches\":%llu",
		       event->phase_ns[PHASE_RUNNING], event->phase_ns[PHASE_BLOCKED],
		       event->phase_ns[PHASE_RUNNABLE], event->phase_ns[PHASE_UNKNOWN],
		       event->switches);
	printf("}\n");
	return ferror(stdout) ? -EIO : 0;
}
