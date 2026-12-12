Environment `petrut-laptop`, kernel `7.0.0-44-generic`, revision `91f7624c66b1`, mode `full`, threshold 100000 ns.

Missing runs: io-intensive-shm-producer, io-intensive-unix-producer, io-intensive-unix-consumer, io-intensive-net-producer, io-intensive-net-consumer, io-intensive-net-iovec-producer, io-intensive-net-iovec-consumer

### Totals per run

| workload | ipc | role | lifetime ms | samples | calls | errors | most frequent syscalls |
|---|---|---|---:|---:|---:|---:|---|
| market-data | shm | producer | 0.4 | 1 | 44 | 2 | mmap 9, close 4, fstat 4, openat 4 |
| market-data | shm | consumer | 0.4 | 1 | 39 | 2 | mmap 9, close 3, fstat 3, mprotect 3 |
| market-data | unix | producer | 501.4 | 1 | 148 | 3 | sendto 100, mmap 8, close 5, fstat 4 |
| market-data | unix | consumer | 0.7 | 1 | 138 | 2 | recvfrom 101, mmap 8, close 3, fstat 3 |
| market-data | net | producer | 501.7 | 1 | 147 | 2 | sendto 100, mmap 8, close 5, fstat 4 |
| market-data | net | consumer | 0.9 | 1 | 138 | 2 | recvfrom 101, mmap 8, close 3, fstat 3 |
| cpu-intensive | shm | producer | 90254.7 | 91 | 39 | 2 | mmap 9, close 3, fstat 3, mprotect 3 |
| cpu-intensive | shm | consumer | 101655.8 | 102 | 39 | 2 | mmap 9, close 3, fstat 3, mprotect 3 |
| cpu-intensive | unix | producer | 11603.3 | 12 | 53 | 3 | writev 10, mmap 8, close 4, fstat 3 |
| cpu-intensive | unix | consumer | 23433.6 | 24 | 47 | 2 | readv 10, mmap 8, close 3, fstat 3 |
| cpu-intensive | net | producer | 11703.2 | 12 | 10042 | 2 | sendto 10000, mmap 8, close 4, fstat 3 |
| cpu-intensive | net | consumer | 12270.0 | 13 | 10038 | 2 | recvfrom 10001, mmap 8, close 3, fstat 3 |
| io-intensive | shm | consumer | 65342.9 | 66 | 30007 | 2 | write 10066, fsync 10001, futex 9900, mmap 9 |

### Duration histogram (count, share of calls)

| run | <10us | 10-100us | 100us-1ms | 1-10ms | >=10ms |
|---|---:|---:|---:|---:|---:|
| market-data shm producer | 42 (95.5%) | 2 (4.5%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) |
| market-data shm consumer | 35 (89.7%) | 4 (10.3%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) |
| market-data unix producer | 145 (98.0%) | 2 (1.4%) | 0 (0.0%) | 0 (0.0%) | 1 (0.7%) |
| market-data unix consumer | 135 (97.8%) | 3 (2.2%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) |
| market-data net producer | 135 (91.8%) | 11 (7.5%) | 0 (0.0%) | 0 (0.0%) | 1 (0.7%) |
| market-data net consumer | 132 (95.7%) | 4 (2.9%) | 2 (1.4%) | 0 (0.0%) | 0 (0.0%) |
| cpu-intensive shm producer | 37 (94.9%) | 2 (5.1%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) |
| cpu-intensive shm consumer | 37 (94.9%) | 2 (5.1%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) |
| cpu-intensive unix producer | 37 (69.8%) | 15 (28.3%) | 0 (0.0%) | 0 (0.0%) | 1 (1.9%) |
| cpu-intensive unix consumer | 36 (76.6%) | 10 (21.3%) | 0 (0.0%) | 0 (0.0%) | 1 (2.1%) |
| cpu-intensive net producer | 10024 (99.8%) | 17 (0.2%) | 0 (0.0%) | 0 (0.0%) | 1 (0.0%) |
| cpu-intensive net consumer | 10018 (99.8%) | 19 (0.2%) | 0 (0.0%) | 1 (0.0%) | 0 (0.0%) |
| io-intensive shm consumer | 12401 (41.3%) | 7605 (25.3%) | 1 (0.0%) | 9877 (32.9%) | 123 (0.4%) |

### Scheduler totals (whole lifetime)

| run | cpu ms | cpu % of lifetime | blocked ms | runnable ms | switch-outs | migrations |
|---|---:|---:|---:|---:|---:|---:|
| market-data shm producer | 0.4 | 100.0% | 0.0 | 0.0 | 0 | 0 |
| market-data shm consumer | 0.4 | 100.0% | 0.0 | 0.0 | 0 | 0 |
| market-data unix producer | 0.7 | 0.1% | 500.7 | 0.0 | 1 | 0 |
| market-data unix consumer | 0.6 | 88.3% | 0.1 | 0.0 | 1 | 0 |
| market-data net producer | 1.0 | 0.2% | 500.7 | 0.0 | 1 | 0 |
| market-data net consumer | 0.7 | 79.6% | 0.2 | 0.0 | 18 | 0 |
| cpu-intensive shm producer | 90203.2 | 99.9% | 0.0 | 51.5 | 2581 | 17 |
| cpu-intensive shm consumer | 101647.2 | 100.0% | 0.0 | 8.6 | 599 | 5 |
| cpu-intensive unix producer | 11096.0 | 95.6% | 500.3 | 6.9 | 578 | 3 |
| cpu-intensive unix consumer | 12306.3 | 52.5% | 11119.6 | 7.7 | 837 | 3 |
| cpu-intensive net producer | 11200.7 | 95.7% | 500.4 | 2.1 | 73 | 5 |
| cpu-intensive net consumer | 12267.6 | 100.0% | 1.2 | 1.2 | 58 | 0 |
| io-intensive shm consumer | 685.2 | 1.0% | 64596.4 | 61.4 | 20121 | 139 |

### Slowest call per run (from slow_syscall events)

| run | syscall | start ms | duration ms | running | blocked | runnable | unknown |
|---|---|---:|---:|---:|---:|---:|---:|
| market-data unix producer | accept | 0.3 | 500.7 | 0.0 | 500.7 | 0.0 | 0.0 |
| market-data net producer | accept | 0.3 | 500.7 | 0.0 | 500.7 | 0.0 | 0.0 |
| market-data net consumer | connect | 0.3 | 0.1 | 0.1 | 0.0 | 0.0 | 0.0 |
| cpu-intensive unix producer | accept | 0.5 | 500.4 | 0.0 | 500.3 | 0.0 | 0.0 |
| cpu-intensive unix consumer | readv | 0.4 | 11119.7 | 0.0 | 11119.6 | 0.0 | 0.0 |
| cpu-intensive net producer | accept | 0.3 | 500.4 | 0.0 | 500.4 | 0.0 | 0.0 |
| cpu-intensive net consumer | recvfrom | 0.3 | 1.2 | 0.0 | 1.2 | 0.0 | 0.0 |
| io-intensive shm consumer | fsync | 26514.4 | 69.4 | 0.0 | 69.4 | 0.0 | 0.0 |

### Where syscall time went (top 3 by total time)

| run | syscall: count, total ms |
|---|---|
| market-data shm producer | mmap: 9, 0.0; openat: 4, 0.0; munmap: 2, 0.0 |
| market-data shm consumer | mmap: 9, 0.0; mprotect: 3, 0.0; munmap: 2, 0.0 |
| market-data unix producer | accept: 1, 500.7; sendto: 100, 0.1; unlink: 2, 0.0 |
| market-data unix consumer | recvfrom: 101, 0.2; mmap: 8, 0.0; connect: 1, 0.0 |
| market-data net producer | accept: 1, 500.7; sendto: 100, 0.4; close: 5, 0.0 |
| market-data net consumer | recvfrom: 101, 0.3; connect: 1, 0.1; mmap: 8, 0.0 |
| cpu-intensive shm producer | munmap: 2, 0.1; mmap: 9, 0.0; openat: 3, 0.0 |
| cpu-intensive shm consumer | munmap: 2, 0.1; unlink: 1, 0.0; mmap: 9, 0.0 |
| cpu-intensive unix producer | accept: 1, 500.4; writev: 10, 0.2; unlink: 2, 0.1 |
| cpu-intensive unix consumer | readv: 10, 11119.9; mmap: 8, 0.0; connect: 1, 0.0 |
| cpu-intensive net producer | accept: 1, 500.4; sendto: 10000, 9.8; mmap: 8, 0.0 |
| cpu-intensive net consumer | recvfrom: 10001, 8.3; connect: 1, 0.1; close: 3, 0.0 |
| io-intensive shm consumer | fsync: 10001, 64983.1; write: 10066, 145.0; futex: 9900, 37.6 |

### Health

| run | run id | unmatched exits | start failures | eligible events | dropped |
|---|---|---:|---:|---:|---:|
| market-data shm producer | `market-data-shm-producer-3d3b72238d46` | 0 | 0 | 0 | 0 |
| market-data shm consumer | `market-data-shm-consumer-c09dde1989c2` | 0 | 0 | 0 | 0 |
| market-data unix producer | `market-data-unix-producer-4130c636667b` | 0 | 0 | 1 | 0 |
| market-data unix consumer | `market-data-unix-consumer-81724851342b` | 0 | 0 | 0 | 0 |
| market-data net producer | `market-data-net-producer-f8c0825ba731` | 0 | 0 | 1 | 0 |
| market-data net consumer | `market-data-net-consumer-777b629f278e` | 0 | 0 | 2 | 0 |
| cpu-intensive shm producer | `cpu-intensive-shm-producer-33c53e154cec` | 0 | 0 | 0 | 0 |
| cpu-intensive shm consumer | `cpu-intensive-shm-consumer-1a943d428014` | 0 | 0 | 0 | 0 |
| cpu-intensive unix producer | `cpu-intensive-unix-producer-e9a29679e97b` | 0 | 0 | 1 | 0 |
| cpu-intensive unix consumer | `cpu-intensive-unix-consumer-b7164a99560f` | 0 | 0 | 1 | 0 |
| cpu-intensive net producer | `cpu-intensive-net-producer-9fc5baee3926` | 0 | 0 | 1 | 0 |
| cpu-intensive net consumer | `cpu-intensive-net-consumer-5a6620eaea6f` | 0 | 0 | 1 | 0 |
| io-intensive shm consumer | `io-intensive-shm-consumer-88bc2b6cdade` | 0 | 0 | 10001 | 0 |
