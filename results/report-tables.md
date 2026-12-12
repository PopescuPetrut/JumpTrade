### Recording sources

| workload or run | runs | host | kernel | revision | mode | threshold ns |
|---|---:|---|---|---|---|---:|
| market-data, cpu-intensive | 12 | `petrut-laptop` | `7.0.0-44-generic` | `91f7624c66b1` | full | 100000 |
| io-intensive | 8 | `racheta` | `6.6.87.2-microsoft-standard-WSL2` | `8cd853469c1f` | full | 100000 |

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
| io-intensive | shm | producer | 19945.1 | 20 | 19962 | 10 | futex 19830, write 66, read 26, mmap 9 |
| io-intensive | shm | consumer | 20505.8 | 21 | 30072 | 2 | write 9072, fsync 9014, futex 8970, mmap 9 |
| io-intensive | unix | producer | 19432.3 | 20 | 10136 | 3 | sendto 10000, write 66, read 26, mmap 8 |
| io-intensive | unix | consumer | 19989.1 | 20 | 30106 | 2 | write 7015, recvfrom 6969, fsync 6969, mmap 8 |
| io-intensive | net | producer | 557.8 | 1 | 10135 | 2 | sendto 10000, write 66, read 26, mmap 8 |
| io-intensive | net | consumer | 19799.0 | 20 | 30108 | 2 | write 10066, recvfrom 10003, fsync 10001, mmap 8 |
| io-intensive | net-iovec | producer | 507.0 | 1 | 292 | 2 | writev 157, write 66, read 26, mmap 8 |
| io-intensive | net-iovec | consumer | 20739.0 | 21 | 20266 | 2 | write 10066, fsync 10001, readv 161, mmap 8 |

Per-syscall names can undercount when the optional breakdown is absent. The coverage table uses all matched calls as its denominator.

| run | calls | calls with a per-syscall breakdown |
|---|---:|---:|
| io-intensive shm consumer | 30072 | 27096 (90.1%) |
| io-intensive unix consumer | 30106 | 20991 (69.7%) |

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
| io-intensive shm producer | 9980 (50.0%) | 67 (0.3%) | 17 (0.1%) | 9888 (49.5%) | 10 (0.1%) |
| io-intensive shm consumer | 127 (0.4%) | 19840 (66.0%) | 105 (0.3%) | 9986 (33.2%) | 14 (0.0%) |
| io-intensive unix producer | 9966 (98.3%) | 117 (1.2%) | 5 (0.0%) | 0 (0.0%) | 48 (0.5%) |
| io-intensive unix consumer | 7482 (24.9%) | 12537 (41.6%) | 87 (0.3%) | 9991 (33.2%) | 9 (0.0%) |
| io-intensive net producer | 10029 (99.0%) | 102 (1.0%) | 3 (0.0%) | 0 (0.0%) | 1 (0.0%) |
| io-intensive net consumer | 9835 (32.7%) | 10155 (33.7%) | 117 (0.4%) | 9994 (33.2%) | 7 (0.0%) |
| io-intensive net-iovec producer | 249 (85.3%) | 41 (14.0%) | 1 (0.3%) | 0 (0.0%) | 1 (0.3%) |
| io-intensive net-iovec consumer | 94 (0.5%) | 10009 (49.4%) | 163 (0.8%) | 9984 (49.3%) | 16 (0.1%) |

### Scheduler totals (whole lifetime)

| run | samples with scheduler | cpu ms | cpu % of lifetime | blocked ms | runnable ms | switch-outs | migrations |
|---|---:|---:|---:|---:|---:|---:|---:|
| market-data shm producer | 1/1 | 0.4 | 100.0% | 0.0 | 0.0 | 0 | 0 |
| market-data shm consumer | 1/1 | 0.4 | 100.0% | 0.0 | 0.0 | 0 | 0 |
| market-data unix producer | 1/1 | 0.7 | 0.1% | 500.7 | 0.0 | 1 | 0 |
| market-data unix consumer | 1/1 | 0.6 | 88.3% | 0.1 | 0.0 | 1 | 0 |
| market-data net producer | 1/1 | 1.0 | 0.2% | 500.7 | 0.0 | 1 | 0 |
| market-data net consumer | 1/1 | 0.7 | 79.6% | 0.2 | 0.0 | 18 | 0 |
| cpu-intensive shm producer | 91/91 | 90203.2 | 99.9% | 0.0 | 51.5 | 2581 | 17 |
| cpu-intensive shm consumer | 102/102 | 101647.2 | 100.0% | 0.0 | 8.6 | 599 | 5 |
| cpu-intensive unix producer | 12/12 | 11096.0 | 95.6% | 500.3 | 6.9 | 578 | 3 |
| cpu-intensive unix consumer | 24/24 | 12306.3 | 52.5% | 11119.6 | 7.7 | 837 | 3 |
| cpu-intensive net producer | 12/12 | 11200.7 | 95.7% | 500.4 | 2.1 | 73 | 5 |
| cpu-intensive net consumer | 13/13 | 12267.6 | 100.0% | 1.2 | 1.2 | 58 | 0 |
| io-intensive shm producer | 20/20 | 612.6 | 3.1% | 19260.7 | 71.8 | 9922 | 100 |
| io-intensive shm consumer | 21/21 | 2059.2 | 10.0% | 18284.7 | 162.0 | 20120 | 174 |
| io-intensive unix producer | 20/20 | 62.9 | 0.3% | 19369.0 | 0.4 | 50 | 4 |
| io-intensive unix consumer | 20/20 | 1789.6 | 9.0% | 18033.1 | 166.4 | 20117 | 186 |
| io-intensive net producer | 1/1 | 51.2 | 9.2% | 505.7 | 0.8 | 22 | 1 |
| io-intensive net consumer | 20/20 | 1797.3 | 9.1% | 17843.6 | 158.2 | 20114 | 143 |
| io-intensive net-iovec producer | 1/1 | 6.2 | 1.2% | 500.7 | 0.0 | 1 | 0 |
| io-intensive net-iovec consumer | 21/21 | 1766.3 | 8.5% | 18798.9 | 173.8 | 20114 | 159 |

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
| io-intensive shm producer | futex | 1.0 | 503.5 | 0.0 | 503.5 | 0.0 | 0.0 |
| io-intensive shm consumer | fsync | 18902.3 | 73.5 | 0.1 | 73.4 | 0.0 | 0.0 |
| io-intensive unix producer | accept | 0.8 | 504.1 | 0.0 | 504.1 | 0.0 | 0.0 |
| io-intensive unix consumer | fsync | 17267.5 | 58.0 | 0.1 | 57.9 | 0.0 | 0.0 |
| io-intensive net producer | accept | 0.8 | 505.8 | 0.0 | 505.7 | 0.0 | 0.0 |
| io-intensive net consumer | fsync | 14071.8 | 36.9 | 0.1 | 36.8 | 0.0 | 0.0 |
| io-intensive net-iovec producer | accept | 0.7 | 500.7 | 0.0 | 500.7 | 0.0 | 0.0 |
| io-intensive net-iovec consumer | fsync | 12256.5 | 39.6 | 0.1 | 39.4 | 0.0 | 0.0 |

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
| io-intensive shm producer | futex: 19830, 19466.0; write: 66, 0.3; read: 26, 0.2 |
| io-intensive shm consumer | fsync: 9014, 17251.6; write: 9072, 458.9; futex: 8970, 277.4 |
| io-intensive unix producer | sendto: 10000, 18904.3; accept: 1, 504.1; write: 66, 0.2 |
| io-intensive unix consumer | fsync: 6969, 13199.0; write: 7015, 340.1; recvfrom: 6969, 59.8 |
| io-intensive net producer | accept: 1, 505.8; sendto: 10000, 28.7; write: 66, 0.2 |
| io-intensive net consumer | fsync: 10001, 18673.5; write: 10066, 501.8; recvfrom: 10003, 66.8 |
| io-intensive net-iovec producer | accept: 1, 500.7; writev: 157, 2.3; read: 26, 0.1 |
| io-intensive net-iovec consumer | fsync: 10001, 19666.9; write: 10066, 522.0; readv: 161, 3.1 |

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
| io-intensive shm producer | `io-intensive-shm-producer-663f0b925c1c` | 0 | 0 | 9915 | 0 |
| io-intensive shm consumer | `io-intensive-shm-consumer-64bd69d0fe78` | 0 | 0 | 10105 | 0 |
| io-intensive unix producer | `io-intensive-unix-producer-a22112593b55` | 0 | 0 | 53 | 0 |
| io-intensive unix consumer | `io-intensive-unix-consumer-7bdf30bc94ce` | 0 | 0 | 10087 | 0 |
| io-intensive net producer | `io-intensive-net-producer-27629d6ffa2b` | 0 | 0 | 4 | 0 |
| io-intensive net consumer | `io-intensive-net-consumer-b1ae5f48fe8d` | 0 | 0 | 10118 | 0 |
| io-intensive net-iovec producer | `io-intensive-net-iovec-producer-f07d6c7fbd1c` | 0 | 0 | 2 | 0 |
| io-intensive net-iovec consumer | `io-intensive-net-iovec-consumer-c3b588af11c3` | 0 | 0 | 10163 | 0 |
