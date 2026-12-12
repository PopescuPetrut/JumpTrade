#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/pidfd.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <linux/types.h>
#include <bpf/libbpf.h>

#include "observer.h"
#include "detail.h"
#include "sched.h"
#include "observer.skel.h"

#define NS_PER_MS 1000000ULL
#define SAMPLE_NS (1000 * NS_PER_MS)

static volatile sig_atomic_t stopping;

static void on_signal(int sign)
{
	(void)sign;
	stopping = 1;
}

static int parse_pid(const char *str, pid_t *pid)
{
	char *end;
	long val;

	errno = 0;
	val = strtol(str, &end, 10);
	if (errno || end == str || *end || val <= 0 || val > INT_MAX)
		return -1;

	*pid = (pid_t)val;
	return 0;
}

static int parse_threshold(const char *text, __u64 *ns)
{
	char *end;

	if (*text < '0' || *text > '9')
		return -1;
	errno = 0;
	*ns = strtoull(text, &end, 10);
	return errno || *end ? -1 : 0;
}

static void stats_add(struct syscall_stats *dst,
			  const struct syscall_stats *src)
{
	int b;

	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		dst->duration_hist[b] += src->duration_hist[b];

	dst->errors += src->errors;
	dst->unmatched_exits += src->unmatched_exits;
	dst->start_failures += src->start_failures;
	dst->eligible_events += src->eligible_events;
	dst->dropped_events += src->dropped_events;
}

static void stats_sub(struct syscall_stats *dst,
			  const struct syscall_stats *src)
{
	int b;

	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		dst->duration_hist[b] -= src->duration_hist[b];

	dst->errors -= src->errors;
	dst->unmatched_exits -= src->unmatched_exits;
	dst->start_failures -= src->start_failures;
	dst->eligible_events -= src->eligible_events;
	dst->dropped_events -= src->dropped_events;
}

static int read_totals(const struct bpf_map *map, struct syscall_stats *percpu,
			   int ncpus, struct syscall_stats *total)
{
	__u32 zero = 0;
	int cpu;
	int err;

	err = bpf_map__lookup_elem(map, &zero, sizeof(zero), percpu,
				   ncpus * sizeof(*percpu), 0);
	if (err)
		return err;

	memset(total, 0, sizeof(*total));
	for (cpu = 0; cpu < ncpus; cpu++)
		stats_add(total, &percpu[cpu]);

	return 0;
}

static __u64 monotonic_ns(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec * 1000000000ULL + ts.tv_nsec;
}

static void print_sample(pid_t pid, const struct syscall_stats *s,
			 __u64 start_ns, __u64 elapsed_ns,
			 const struct interval_detail *detail,
			 const struct sched_sample *sched_prev,
			 const struct sched_sample *sched_cur)
{
	unsigned long long calls = 0;
	int b;

	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		calls += s->duration_hist[b];

	printf("{\"timestamp\":%lld,\"pid\":%d", (long long)time(NULL), pid);
	if (elapsed_ns)
		printf(",\"start_ns\":%llu,\"elapsed_ns\":%llu",
		       (unsigned long long)start_ns, (unsigned long long)elapsed_ns);
	printf(",\"syscall_count\":%llu", calls);
	printf(",\"syscall_errors\":%llu", (unsigned long long)s->errors);
	printf(",\"unmatched_exits\":%llu",
		   (unsigned long long)s->unmatched_exits);
	printf(",\"start_failures\":%llu",
		   (unsigned long long)s->start_failures);
	printf(",\"syscall_duration_histogram\":[");
	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		printf("%s%llu", b ? "," : "",
			   (unsigned long long)s->duration_hist[b]);
	printf("]");
	if (detail)
		print_detail(detail, calls, s->errors);
	if (sched_cur)
		print_scheduler(sched_prev, sched_cur, elapsed_ns);
	printf("}\n");
	fflush(stdout);
}

int main(int argc, char **argv)
{
	struct syscall_stats prev = {0}, cur, delta;
	/* Scheduler totals at the previous boundary; zero at launch. */
	struct sched_sample sched_prev = {0}, sched_cur;
	bool sched_prev_ok = true;
	struct syscall_stats *percpu = NULL;
	struct observer_bpf *skel = NULL;
	struct stat pidns;
	struct pollfd fds[2] = {
		{ .fd = -1, .events = POLLIN }, /* process exit */
		{ .fd = -1, .events = POLLIN }, /* ring buffer */
	};
	struct detail_reader reader = {};
	struct ring_buffer *ring = NULL;
	bool launch = argc >= 3 && !strcmp(argv[2], "--wait-exec");
	bool detailed = launch && argc == 5 && !strcmp(argv[3], "--threshold-ns");
	__u64 threshold = 0;
	__u64 origin, previous;
	int ret = 1;
	int ncpus;
	pid_t pid;
	int err;

	if ((argc != 2 && !(argc == 3 && launch) && !detailed) ||
	    parse_pid(argv[1], &pid) ||
	    (detailed && parse_threshold(argv[4], &threshold))) {
		fprintf(stderr, "Usage: %s PID [--wait-exec [--threshold-ns N]]\n",
			argv[0]);
		return 1;
	}

	/* Namespace identity for the BPF helper. All metrics come from eBPF. */
	if (stat("/proc/self/ns/pid", &pidns)) {
		perror("Cannot identify PID namespace");
		return 1;
	}

	ncpus = libbpf_num_possible_cpus();
	if (ncpus <= 0) {
		fprintf(stderr, "Cannot determine CPU count: %s\n",
			strerror(-ncpus));
		return 1;
	}

	percpu = calloc(ncpus, sizeof(*percpu));
	if (!percpu) {
		perror("calloc");
		goto out;
	}

	skel = observer_bpf__open();
	if (!skel) {
		fprintf(stderr, "Failed to open BPF object\n");
		goto out;
	}
	skel->rodata->target_tgid = pid;
	skel->rodata->pidns_dev = pidns.st_dev;
	skel->rodata->pidns_ino = pidns.st_ino;
	skel->rodata->wait_exec = launch;
	skel->rodata->detailed = detailed;
	skel->rodata->threshold_ns = threshold;
	/* Scheduler hooks run on every context switch system-wide. Basic mode
	 * and attach mode never load them. */
	if (!detailed) {
		bpf_program__set_autoload(skel->progs.on_sched_switch, false);
		bpf_program__set_autoload(skel->progs.on_sched_wakeup, false);
		bpf_program__set_autoload(skel->progs.on_sched_wakeup_new, false);
		bpf_program__set_autoload(skel->progs.on_sched_migrate, false);
	}
	if (launch) {
		fds[0].fd = pidfd_open(pid, 0);
		if (fds[0].fd < 0) {
			perror("pidfd_open");
			goto out;
		}
	}

	err = observer_bpf__load(skel);
	if (!err)
		err = observer_bpf__attach(skel);
	if (err) {
		fprintf(stderr, "Failed to load/attach BPF programs: %s\n",
			strerror(-err));
		goto out;
	}

	if (detailed) {
		reader.percpu = calloc(ncpus, sizeof(*reader.percpu));
		if (!reader.percpu) {
			perror("calloc");
			goto out;
		}
		ring = ring_buffer__new(bpf_map__fd(skel->maps.events),
					print_event, &reader, NULL);
		if (!ring) {
			perror("ring_buffer__new");
			goto out;
		}
		fds[1].fd = ring_buffer__epoll_fd(ring);
	}

	signal(SIGINT, on_signal);
	signal(SIGTERM, on_signal);
	if (launch) {
		/* Private runner handshake. Only now may the target exec. */
		puts("READY");
		if (fflush(stdout))
			goto out;
	} else {
		fprintf(stderr, "Watching PID %d; Ctrl-C to stop.\n", pid);
	}

	origin = launch ? 0 : monotonic_ns();
	previous = origin;
	while (!stopping) {
		__u64 now = monotonic_ns();
		__u64 deadline = previous + SAMPLE_NS;
		int timeout_ms = 0;
		bool finished;
		__u32 slot = 0;

		if (!origin)
			timeout_ms = 10;
		else if (deadline > now)
			timeout_ms = (deadline - now + NS_PER_MS - 1) / NS_PER_MS;

		/* A negative fd just waits. A pidfd wakes on whole-process exit. */
		err = poll(fds, 2, timeout_ms);
		if (err < 0) {
			if (errno == EINTR)
				continue;
			perror("poll");
			goto out;
		}
		if (ring && fds[1].revents) {
			err = ring_buffer__poll(ring, 0);
			if (err < 0 || fflush(stdout)) {
				fprintf(stderr, "Failed to drain syscall events\n");
				goto out;
			}
		}
		finished = fds[0].revents != 0;
		if (!origin) {
			origin = skel->bss->launch_ns;
			previous = origin;
			if (!finished)
				continue;
		}
		now = monotonic_ns();
		if (!finished && now < deadline)
			continue;
		/* The target may have exited while we streamed a burst of events. */
		if (!finished && launch) {
			err = poll(fds, 1, 0);
			if (err < 0) {
				perror("poll");
				goto out;
			}
			finished = err > 0;
		}
		if (finished) {
			now = skel->bss->last_exit_ns;
			if (ring && ring_buffer__consume(ring) < 0) {
				fprintf(stderr, "Failed to drain final syscall events\n");
				goto out;
			}
		}
		if (!origin || now <= previous) {
			fprintf(stderr, "Missing or inconsistent process boundaries\n");
			goto out;
		}

		if (detailed) {
			slot = skel->bss->detail_slot;
			skel->bss->detail_slot = slot ^ 1;
		}
		err = read_totals(skel->maps.stats, percpu, ncpus, &cur);
		if (err) {
			fprintf(stderr, "Failed to read stats: %s\n",
				strerror(-err));
			goto out;
		}
		delta = cur;
		stats_sub(&delta, &prev);
		prev = cur;
		if (detailed) {
			err = read_detail(&reader, skel->maps.details, slot, ncpus);
			if (err) {
				fprintf(stderr, "Failed to read syscall detail: %s\n",
					strerror(-err));
				goto out;
			}
		}
		{
			bool publish = false;

			if (detailed) {
				/* Same instant as the sample end, so an open span
				 * is split exactly at the boundary. */
				bool ok = !sched_read(bpf_map__fd(skel->maps.sched_threads),
						      bpf_map__fd(skel->maps.sched_exited),
						      now, &sched_cur);

				publish = ok && sched_prev_ok &&
					  sched_interval_ok(&sched_prev, &sched_cur);
				if (!ok)
					fprintf(stderr, "Scheduler totals unavailable for this sample\n");
				print_sample(pid, &delta, previous - origin, now - previous,
					     &reader.total, &sched_prev,
					     publish ? &sched_cur : NULL);
				if (ok)
					sched_prev = sched_cur;
				sched_prev_ok = ok;
			} else {
				print_sample(pid, &delta, previous - origin,
					     launch ? now - previous : 0, NULL, NULL, NULL);
			}
		}
		if (finished && detailed) {
			printf("{\"event\":\"stream_end\",\"eligible_events\":%llu,"
			       "\"dropped_events\":%llu}\n",
			       cur.eligible_events, cur.dropped_events);
			fflush(stdout);
		}
		if (ferror(stdout))
			goto out;
		previous = now;
		if (finished) {
			ret = 0;
			goto out;
		}
	}
	if (!launch)
		ret = 0;

out:
	if (fds[0].fd >= 0)
		close(fds[0].fd);
	ring_buffer__free(ring);
	free(reader.percpu);
	observer_bpf__destroy(skel);
	free(percpu);
	return ret;
}
