# Linux and the OS

The kernel your services really run on: files, processes, signals, and the isolation between them.

## Why go deeper?

Almost every server, container and Kubernetes node runs Linux. Most days you never think about it. Then:

- The service dies with `too many open files`, and raising a limit "fixes" it for a week.
- `kill` stops the service, but in-flight requests are lost.
- The disk is full, you delete a 20 GB log file, and the disk is _still_ full.
- A container is "out of memory" while the host has 50 GB free.
- Something is slow, and `top` says the CPU is idle.

[Processes, threads and system calls](../fundamentals/processes-and-threads.md) showed how a program asks the kernel for help. This chapter explains the kernel's side. After it, containers are easy to explain: a container is a normal Linux process with a few extra limits on what it can see and use.

## The big picture

```mermaid
flowchart TB
    subgraph U [User space]
        P1[ordersd] --- P2[postgres]
        P3[shell] --- P4[systemd]
    end
    U -->|system calls| K
    subgraph K [Kernel]
        S[Scheduler] --- VM[Virtual memory]
        VFS[Virtual file system] --- NET[Network stack]
        NS[Namespaces + cgroups]
    end
    K --> H[Hardware: CPU, RAM, disk, NIC]
```

1. **Everything is a file** (almost). Disks, sockets, pipes and `/proc` all hide behind one small API: `open`, `read`, `write`, `close`.
2. **Processes live in a tree.** They start, get signals, exit, and must be reaped by their parent.
3. **Namespaces decide what a process can see. Cgroups decide how much it can use.** Together, they are a container.

## Reading order

Each page builds on the one before it.

| #   | Page                                                     | You will learn                                                                         |
| --- | -------------------------------------------------------- | -------------------------------------------------------------------------------------- |
| 1   | [System calls up close](system-calls.md)                 | The user/kernel boundary, `strace`, vDSO, why some calls are slow, how Go makes them   |
| 2   | [File descriptors](file-descriptors.md)                  | The fd table, pipes, sockets, `ulimit`, `O_CLOEXEC`, the "deleted but still open" trap |
| 3   | [Filesystems](filesystems.md)                            | Inodes, links, the page cache, `fsync`, mounts, overlayfs, `/proc` and `/sys`          |
| 4   | [Signals and process lifetime](signals-and-processes.md) | `fork`/`exec`, exit codes, zombies, PID 1, `SIGTERM` vs `SIGKILL`, graceful shutdown   |
| 5   | [Namespaces and cgroups](namespaces-and-cgroups.md)      | PID, mount, network and user namespaces; cgroup v2 limits; build a "container" by hand |
| 6   | [systemd](systemd.md)                                    | Units, dependencies, socket activation, journald, running a Go service with hardening  |
| 7   | [Debugging a Linux box](debugging.md)                    | `ps`, `ss`, `lsof`, `vmstat`, `iostat`, `perf`, eBPF tools, and the USE method         |

## How each page works

The same shape as the [Fundamentals](../fundamentals/index.md): **Why care?**, **The idea**, **Under the hood**, **Try it**, **Traps** and **Check yourself**. All output comes from real runs on Linux (Ubuntu 24.04, kernel 5.15, systemd 255, Go 1.27.4). Some output is what Linux shows inside a VM such as WSL2, for example cgroups in "hybrid" mode. The pages point this out where it matters, and say what native Linux shows. The examples use the `ordersd` service from the [Go chapter](../go/index.md) as the example process.

## You need a Linux kernel

Everything in this chapter talks to the Linux kernel: `/proc`, `/sys`, `strace`, namespaces, cgroups, systemd. How you get one depends on your machine:

- **Linux**: you have one. Every command works as shown, with `sudo` where a page says so.
- **Windows**: use WSL2. It runs a real Linux kernel in a light VM. Its kernel and init differ from a normal distribution in a few places, and the pages say where.
- **macOS**: the macOS kernel is not Linux, so run Linux in a VM. Lima, Colima, OrbStack and UTM give you a Linux shell. Docker Desktop also runs a Linux VM, but it is built for containers, not for a login shell.

Some parts work on macOS without a VM: the Go code that does not call Linux-only system calls, `ps`, `top`, `lsof` and `kill`. Their output and flags differ from the Linux versions. macOS has no `/proc`, `strace`, `perf`, namespaces, cgroups or systemd. Its rough counterparts are `dtruss`, `fs_usage` and `sample` for tracing, and `launchd` for services. They work differently, so run the pages inside the VM.
