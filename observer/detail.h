#ifndef PULSE_DETAIL_H
#define PULSE_DETAIL_H

#include <stddef.h>
#include <linux/types.h>
#include "observer.h"

struct bpf_map;

struct detail_reader {
	struct interval_detail *percpu;
	struct interval_detail total;
	__u64 event_count;
};

int read_detail(struct detail_reader *reader, const struct bpf_map *map,
		__u32 slot, int ncpus);
void print_detail(const struct interval_detail *interval, __u64 calls,
		  __u64 errors);
int print_event(void *context, void *data, size_t size);

#endif
