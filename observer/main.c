#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/pidfd.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
#include <linux/types.h>
#include <bpf/libbpf.h>

#include "observer.h"
#include "detail.h"
#include "sched.h"
#include "sched_account.h"
#include "observer.skel.h"

#define NS_PER_MS 1000000ULL
#define DEFAULT_INTERVAL_MS 1000ULL
#define MIN_INTERVAL_MS 10ULL
#define MAX_INTERVAL_MS 3600000ULL
#define MAX_DURATION_S (366ULL * 24 * 3600)

struct options {
	pid_t pid;
	bool launch;     /* --wait-exec: private runner protocol */
	bool detailed;   /* --threshold-ns: full mode */
	__u64 threshold_ns;
	__u64 interval_ns;
	__u64 duration_ns; /* 0: until the target exits or Ctrl-C */
	const char *output; /* NULL: stdout */
};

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

static int parse_u64(const char *text, __u64 *value)
{
	char *end;

	if (*text < '0' || *text > '9')
		return -1;
	errno = 0;
	*value = strtoull(text, &end, 10);
	return errno || *end ? -1 : 0;
}

static void usage(FILE *out, const char *prog)
{
	fprintf(out,
		"Usage: %s PID [options]\n"
		"\n"
		"Prints one JSON line per sampling interval with the system call\n"
		"statistics of process PID, until it exits or Ctrl-C.\n"
		"\n"
		"  --interval-ms N    sampling interval in ms (default 1000, %llu..%llu)\n"
		"  --duration-s N     stop after N seconds of observation\n"
		"  --output FILE      write to a new FILE (or /dev/null)\n"
		"  --wait-exec        runner protocol: PID is stopped before exec;\n"
		"                     print READY, then measure from its exec\n"
		"  --threshold-ns N   with --wait-exec: full mode (per-syscall detail,\n"
		"                     scheduler, page faults, calls >= N ns as events)\n"
		"  -h, --help         show this help\n",
		prog, MIN_INTERVAL_MS, MAX_INTERVAL_MS);
}

static int parse_options(int argc, char **argv, struct options *o)
{
	static const struct option longopts[] = {
		{ "interval-ms", required_argument, NULL, 'i' },
		{ "duration-s", required_argument, NULL, 'd' },
		{ "output", required_argument, NULL, 'o' },
		{ "wait-exec", no_argument, NULL, 'w' },
		{ "threshold-ns", required_argument, NULL, 't' },
		{ "help", no_argument, NULL, 'h' },
		{ 0 },
	};
	__u64 interval_ms = DEFAULT_INTERVAL_MS, duration_s = 0;
	int opt;

	memset(o, 0, sizeof(*o));
	opterr = 0;
	while ((opt = getopt_long(argc, argv, "h", longopts, NULL)) != -1) {
		switch (opt) {
		case 'i':
			if (parse_u64(optarg, &interval_ms) ||
			    interval_ms < MIN_INTERVAL_MS || interval_ms > MAX_INTERVAL_MS) {
				fprintf(stderr, "--interval-ms must be %llu..%llu\n",
					MIN_INTERVAL_MS, MAX_INTERVAL_MS);
				return -1;
			}
			break;
		case 'd':
			if (parse_u64(optarg, &duration_s) || !duration_s ||
			    duration_s > MAX_DURATION_S) {
				fprintf(stderr, "--duration-s must be a positive number of seconds\n");
				return -1;
			}
			break;
		case 'o':
			if (!*optarg) {
				fprintf(stderr, "--output needs a file name\n");
				return -1;
			}
			o->output = optarg;
			break;
		case 'w':
			o->launch = true;
			break;
		case 't':
			if (parse_u64(optarg, &o->threshold_ns)) {
				fprintf(stderr, "--threshold-ns must be a number of ns\n");
				return -1;
			}
			o->detailed = true;
			break;
		case 'h':
			usage(stdout, argv[0]);
			exit(0);
		default:
			fprintf(stderr, "Unknown or incomplete option: %s\n", argv[optind - 1]);
			return -1;
		}
	}
	if (optind != argc - 1 || parse_pid(argv[optind], &o->pid)) {
		fprintf(stderr, "Expected exactly one PID\n");
		return -1;
	}
	if (o->detailed && !o->launch) {
		fprintf(stderr, "--threshold-ns needs --wait-exec\n");
		return -1;
	}
	o->interval_ns = interval_ms * NS_PER_MS;
	o->duration_ns = duration_s * 1000 * NS_PER_MS;
	return 0;
}

/* Open, configure, load and attach. Page fault hooks are optional: a kernel
 * without fentry support still gets every other metric. */
static struct observer_bpf *start_bpf(const struct options *o,
				      const struct stat *pidns, bool faults)
{
	struct observer_bpf *skel = observer_bpf__open();
	int err;

	if (!skel) {
		fprintf(stderr, "Failed to open BPF object\n");
		return NULL;
	}
	skel->rodata->target_tgid = o->pid;
	skel->rodata->clone_nr = SYS_clone;
	skel->rodata->clone3_nr = SYS_clone3;
	skel->rodata->pidns_dev = pidns->st_dev;
	skel->rodata->pidns_ino = pidns->st_ino;
	skel->rodata->wait_exec = o->launch;
	skel->rodata->detailed = o->detailed;
	skel->rodata->threshold_ns = o->threshold_ns;
	skel->rodata->interval_ns = o->interval_ns;
	skel->rodata->duration_ns = o->duration_ns;
	/* Attach mode starts in bank zero until the first deadline is armed. */
	skel->bss->boundary = TIME_MASK;
	/* Scheduler and fault hooks fire system-wide. Basic mode and attach
	 * mode never load them. */
	if (!o->detailed) {
		bpf_program__set_autoload(skel->progs.on_sched_switch, false);
		bpf_program__set_autoload(skel->progs.on_sched_wakeup, false);
		bpf_program__set_autoload(skel->progs.on_sched_wakeup_new, false);
		bpf_program__set_autoload(skel->progs.on_sched_migrate, false);
	}
	if (!faults) {
		bpf_program__set_autoload(skel->progs.on_fault_enter, false);
		bpf_program__set_autoload(skel->progs.on_fault_exit, false);
	}
	err = observer_bpf__load(skel);
	if (!err)
		err = observer_bpf__attach(skel);
	if (err) {
		fprintf(stderr, "Failed to load/attach BPF programs%s: %s\n",
			faults ? " (with page fault hooks)" : "", strerror(-err));
		observer_bpf__destroy(skel);
		return NULL;
	}
	return skel;
}

static void stats_add(struct syscall_stats *dst,
			  const struct syscall_stats *src)
{
	int b;

	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		dst->duration_hist[b] += src->duration_hist[b];

	sched_merge(&dst->sched, &src->sched);
	dst->errors += src->errors;
	dst->unmatched_exits += src->unmatched_exits;
	dst->start_failures += src->start_failures;
	dst->eligible_events += src->eligible_events;
	dst->dropped_events += src->dropped_events;
	dst->faults_minor += src->faults_minor;
	dst->faults_major += src->faults_major;
	dst->faults_in_syscall += src->faults_in_syscall;
	dst->faults_untimed += src->faults_untimed;
	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		dst->fault_hist[b] += src->fault_hist[b];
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
	dst->faults_minor -= src->faults_minor;
	dst->faults_major -= src->faults_major;
	dst->faults_in_syscall -= src->faults_in_syscall;
	dst->faults_untimed -= src->faults_untimed;
	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		dst->fault_hist[b] -= src->fault_hist[b];
}

static __u64 monotonic_ns(void)
{
	struct timespec ts;

	clock_gettime(CLOCK_MONOTONIC, &ts);
	return ts.tv_sec * 1000000000ULL + ts.tv_nsec;
}

/* The deadline has passed. New writers use the other bank. Wait until
 * every CPU has crossed a quiescent point, then copy the closed bank.
 * A second lookup is essential: a map copy can straddle the last write. */
static int read_closed(const struct bpf_map *map, struct cpu_stats *percpu,
		       bool *idle, int ncpus, __u32 slot, struct syscall_stats *out)
{
	__u64 limit = monotonic_ns() + 100 * NS_PER_MS;
	__u32 key = 0;
	size_t bytes = ncpus * sizeof(*percpu);
	int waiting = ncpus;
	int err;

	memset(idle, 0, ncpus * sizeof(*idle));
	while (waiting) {
		err = bpf_map__lookup_elem(map, &key, sizeof(key), percpu, bytes, 0);
		if (err)
			return err;
		for (int cpu = 0; cpu < ncpus; cpu++) {
			if (!idle[cpu] && !percpu[cpu].writers) {
				idle[cpu] = true;
				waiting--;
			}
		}
		if (waiting && monotonic_ns() > limit)
			return -EBUSY;
	}
	err = bpf_map__lookup_elem(map, &key, sizeof(key), percpu, bytes, 0);
	if (err)
		return err;
	memset(out, 0, sizeof(*out));
	for (int cpu = 0; cpu < ncpus; cpu++)
		stats_add(out, &percpu[cpu].bank[slot]);
	return 0;
}

static void print_faults(const struct syscall_stats *s)
{
	int b;

	printf(",\"page_faults\":{\"total\":%llu,\"minor\":%llu,\"major\":%llu,"
	       "\"in_syscall\":%llu,\"untimed\":%llu,\"duration_histogram_us\":[",
	       (unsigned long long)(s->faults_minor + s->faults_major),
	       (unsigned long long)s->faults_minor,
	       (unsigned long long)s->faults_major,
	       (unsigned long long)s->faults_in_syscall,
	       (unsigned long long)s->faults_untimed);
	for (b = 0; b < SYSCALL_HIST_BUCKETS; b++)
		printf("%s%llu", b ? "," : "", (unsigned long long)s->fault_hist[b]);
	printf("]}");
}

static void print_sample(pid_t pid, const struct syscall_stats *s,
			 __u64 start_ns, __u64 elapsed_ns, bool faults,
			 const struct interval_detail *detail,
			 const struct sched_totals *sched_prev,
			 const struct sched_totals *sched_cur)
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
	if (faults)
		print_faults(s);
	printf("}\n");
	fflush(stdout);
}

int main(int argc, char **argv)
{
	struct syscall_stats banks[2] = {0}, prev = {0}, cur, delta;
	bool *idle = NULL;
	/* Scheduler totals at the previous boundary; zero at launch. */
	struct sched_totals sched_prev = {0}, sched_cur;
	bool sched_prev_ok = true;
	struct cpu_stats *percpu = NULL;
	struct observer_bpf *skel = NULL;
	struct stat pidns;
	struct pollfd fds[2] = {
		{ .fd = -1, .events = POLLIN }, /* process exit */
		{ .fd = -1, .events = POLLIN }, /* ring buffer */
	};
	struct detail_reader reader = {};
	struct ring_buffer *ring = NULL;
	struct options opt;
	bool launch, detailed, faults;
	__u64 origin, previous, deadline = 0, stop = 0;
	__u32 slot = 0;
	int out_fd = -1;
	int ret = 1;
	int ncpus;
	pid_t pid;
	int err;

	if (parse_options(argc, argv, &opt)) {
		usage(stderr, argv[0]);
		return 1;
	}
	pid = opt.pid;
	launch = opt.launch;
	detailed = opt.detailed;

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
	idle = calloc(ncpus, sizeof(*idle));
	if (!percpu || !idle) {
		perror("calloc");
		goto out;
	}

	fds[0].fd = pidfd_open(pid, 0);
	if (fds[0].fd < 0) {
		perror("pidfd_open");
		goto out;
	}

	faults = detailed;
	skel = start_bpf(&opt, &pidns, faults);
	if (!skel && faults) {
		fprintf(stderr, "Page fault tracing unavailable; continuing without it\n");
		faults = false;
		skel = start_bpf(&opt, &pidns, faults);
	}
	if (!skel)
		goto out;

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

	if (opt.output) {
		int flags = O_WRONLY | O_CLOEXEC | O_NOFOLLOW;

		/* Preserve existing captures even if startup or a later write fails. */
		if (strcmp(opt.output, "/dev/null"))
			flags |= O_CREAT | O_EXCL;
		out_fd = open(opt.output, flags, 0644);
		if (out_fd < 0) {
			fprintf(stderr, "Cannot open %s: %s\n", opt.output, strerror(errno));
			goto out;
		}
	}

	signal(SIGINT, on_signal);
	signal(SIGTERM, on_signal);
	if (launch) {
		/* Private runner handshake. Only now may the target exec. */
		puts("READY");
		if (fflush(stdout))
			goto out;
	}
	/* Samples (and events) go to the file; READY above stays on stdout. */
	if (out_fd >= 0 && dup2(out_fd, STDOUT_FILENO) < 0) {
		perror("dup2");
		goto out;
	}
	if (!launch) {
		fprintf(stderr, "Watching PID %d; Ctrl-C to stop.\n", pid);
	}

	origin = launch ? 0 : monotonic_ns();
	previous = origin;
	if (!launch) {
		stop = opt.duration_ns ? origin + opt.duration_ns : 0;
		deadline = origin + opt.interval_ns;
		if (stop && deadline > stop)
			deadline = stop;
		skel->bss->stop_ns = stop;
		skel->bss->boundary = deadline;
	}
	while (!stopping) {
		__u64 now = monotonic_ns(), end, exit_ns;
		int timeout_ms = 0;
		bool exited, final, publish = false;

		if (!origin)
			timeout_ms = 10;
		else if (deadline > now)
			timeout_ms = (deadline - now + NS_PER_MS - 1) / NS_PER_MS;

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
		if (!origin) {
			origin = skel->bss->launch_ns;
			previous = origin;
			deadline = skel->bss->boundary & TIME_MASK;
			stop = skel->bss->stop_ns;
			if (!origin && !fds[0].revents)
				continue;
		}

		/* The target can exit while the ring is being drained. */
		err = poll(fds, 1, 0);
		if (err < 0) {
			if (errno == EINTR)
				continue;
			perror("poll");
			goto out;
		}
		exited = err > 0;
		now = monotonic_ns();
		if (!exited && now <= deadline)
			continue;
		exit_ns = skel->bss->last_exit_ns;
		if (exited && !launch && !exit_ns)
			exit_ns = now;
		if (!origin || (exited && (!exit_ns || exit_ns < previous))) {
			fprintf(stderr, "Missing or inconsistent process boundaries\n");
			goto out;
		}
		/* Even a late poll must close the first bank before reading a
		 * final partial interval that has already started in the other. */
		end = exited && exit_ns < deadline ? exit_ns : deadline;
		final = (exited && exit_ns <= deadline) || (stop && deadline == stop);
		err = read_closed(skel->maps.stats, percpu, idle, ncpus, slot, &banks[slot]);
		if (err) {
			fprintf(stderr, "Failed to read closed counters: %s\n", strerror(-err));
			goto out;
		}
		if (detailed) {
			err = read_detail(&reader, skel->maps.details, slot, ncpus);
			if (err) {
				fprintf(stderr, "Failed to read syscall detail: %s\n",
					strerror(-err));
				goto out;
			}
		}
		if (!final) {
			__u64 next = deadline + opt.interval_ns;

			now = monotonic_ns();
			if (next <= now + NS_PER_MS)
				next = now + opt.interval_ns;
			if (stop && next > stop)
				next = stop;
			/* Publish bank and cutoff together. Writers that started
			 * after the old cutoff see the same bank on either side. */
			__atomic_store_n(&skel->bss->boundary,
					 next | (slot ? 0 : BANK_BIT), __ATOMIC_RELEASE);
			if (!exited && next != stop && monotonic_ns() >= next) {
				fprintf(stderr, "Missed interval rearm deadline\n");
				goto out;
			}
			deadline = next;
		}
		cur = banks[0];
		stats_add(&cur, &banks[1]);
		delta = cur;
		stats_sub(&delta, &prev);
		prev = cur;

		if (detailed) {
			bool valid;

			sched_cur = cur.sched;
			valid = sched_at(&sched_cur, end);
			publish = valid && sched_prev_ok;
			for (int i = 0; i < SCHED_PHASES; i++)
				if (sched_cur.ns[i] < sched_prev.ns[i])
					publish = false;
			sched_prev_ok = valid;
			if (final && ring_buffer__consume(ring) < 0) {
				fprintf(stderr, "Failed to drain final syscall events\n");
				goto out;
			}
		}
		if (end > previous)
			print_sample(pid, &delta, previous - origin,
				     launch ? end - previous : 0, faults,
				     detailed ? &reader.total : NULL, &sched_prev,
				     publish ? &sched_cur : NULL);
		if (detailed)
			sched_prev = sched_cur;
		if (final && detailed) {
			printf("{\"event\":\"stream_end\",\"eligible_events\":%llu,"
			       "\"dropped_events\":%llu}\n",
			       cur.eligible_events, cur.dropped_events);
			fflush(stdout);
		}
		if (ferror(stdout))
			goto out;
		previous = end;
		slot ^= 1;
		if (final) {
			ret = 0;
			goto out;
		}
	}
	if (!launch)
		ret = 0;

out:
	if (out_fd >= 0)
		close(out_fd);
	if (fds[0].fd >= 0)
		close(fds[0].fd);
	ring_buffer__free(ring);
	free(reader.percpu);
	observer_bpf__destroy(skel);
	free(idle);
	free(percpu);
	return ret;
}
