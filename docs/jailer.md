# Linux jailer

Build on the Mac with `./tools/build-linux.sh` and `./tools/build-x86.sh`, then `./tools/build-jailer.sh`.
The first two build the monitors and fetch the C libraries that the jailer needs.
The Blood entry is `mitosis.jailer.main`. Both Linux targets use musl. Set
`X86_SYSROOT` to take the x86-64 C library from another folder. Never use an ARM monitor as the x86 test payload.

Run from the checkout on Linux as root with iproute2, Bash, Perl, curl,
coreutils and a static monitor in `out/linux-$arch/firecracker`. Use `arm64`
or `x86_64` for the directory. Set `FC` to override the monitor.

```sh
OFFICIAL_JAILER=/path/to/official/jailer ./tests/jail.sh
./tests/tap.sh
```

The test compares both jailers with the same monitor. It also searches PATH
for jailer. Each label contributes to the final count. A missing delegated
pids controller produces a skip. The scripts use private temporary directories
and network namespaces. Run on a disposable host with a trusted jail base.
Use a fresh ID and prevent other users from altering the base or its ancestors.

## Source comparison

References are relative to Firecracker v1.19.0 `src/jailer/src` unless specified.
Our function names refer to `src/jailer.blood`. Mac means a Blood unit test.
Linux refers to the test scripts. See the run record below for coverage. Review means a
source comparison only. Neither cross-compilation nor the Mac tests exercise
Linux isolation.

| Step | Official file and line | Ours | Tested how |
|---|---|---|---|
| Close inherited descriptors above 2 with CLOSE_RANGE_UNSHARE, clear environment | main.rs:259–301 | main, J.close_range, J.clear | Review |
| Required options, repeatable options, help, version, trailing arguments | main.rs:161–237, 327–348 | parse, main, HELP | Mac defaults, repeats, separator and failures |
| Error display and process status | main.rs:24–156, 317–325 | Error, problem, main | Linux compares stderr and exit 1 for four invalid requests |
| Instance ID length and characters | env.rs:170–179, ../../utils/src/validators.rs:19–32 | parse | Mac invalid character, Linux invalid ID |
| Canonical executable and base, regular file and directory | env.rs:180–199, 318–336 | real, mode, launch | Linux successful copy, review negative paths |
| UID, GID and namespace options | env.rs:200–221 | number, parse | Mac overflow, Linux process status |
| Validate parent, version, controller and properties | env.rs:222–282, cgroup.rs:35–123, 155–182 | safe_path, hierarchy, parse, launch | Mac synthetic mounts, nested paths and invalid arguments |
| Join an existing v2 parent without properties | env.rs:242–255 | groups before directory setup | Review |
| Read optional device numbers | env.rs:435–456 | launch, isolate | Review |
| Create base/name/id/root, copy binary with source permission bits, reject hard links, fchown | main.rs:355–362, env.rs:505–553 | directory, copy_exe, statx | Mac architecture flag constants, Linux executable startup |
| Join network namespace | env.rs:556–564, 665–667 | launch, J.join | Linux namespace inode |
| Set both hard and soft fsize, then no-file, default 2048 | env.rs:338–357, 670, resource_limits.rs:84–115 | parse, launch, J.limit | Mac parsing and defaults, Linux no-file 512 |
| v1 controller mounts and inheritance through empty ancestors | cgroup.rs:96–121, 273–317, 329–375 | hierarchy, groups | Mac mount selection and temporary paths, Linux pids.max on v1 |
| v2 availability and subtree control from root through parent | cgroup.rs:382–474 | launch, groups | Mac mount selection, Linux pids.max if delegated |
| Apply all properties before writing PID to tasks or cgroup.procs | cgroup.rs:367–375, 476–496 | groups, save | Mac temporary files, Linux membership |
| Open null device before changing root | env.rs:678–685 | launch | Linux daemon stdin |
| ARM64 cache indices 0 through 7 and MIDR | env.rs:585–657, 686–689 | cpu, save | Linux MIDR comparison, cache review |
| Private mount namespace, recursive slave propagation, recursive bind | chroot.rs:19–60 | isolate | Linux separate mount namespace |
| Switch directory, pivot, detach old root and remove mountpoint | chroot.rs:62–106 | isolate, additional chroot | Linux process root and mount namespace |
| Root, dev, dev/net and run owned by guest UID/GID with mode 0700 | env.rs:490–503, 694–698 | isolate | Linux root and run metadata |
| Character devices mode 0600, TUN 10:200, KVM 10:232, urandom 1:9, optional userfaultfd and nitro_enclaves | env.rs:458–487, 700–733 | node, isolate | Linux device type, TUN ownership and mode |
| Double fork, setsid, redirect three descriptors | env.rs:737–789 | daemonize | Linux daemon socket and stdin |
| New PID namespace, session leader handling and PID file | env.rs:360–433, 791–795 | execute, unshare then fork, pipe barrier | Linux namespace, PID 1 and foreground PID |
| Pass timing arguments, clear groups, drop GID and UID, exec with empty environment | env.rs:566–583 | launch, execute | Linux API and credentials, timing review |
| Network namespace TAP attachment and busy device | ../../vmm/src/devices/virtio/net/tap.rs:127–186 | src/isolation.blood attach | Linux tests/tap.sh checks HTTP results |
| SIGSYS logging and exit 148 | ../../vmm/src/signal_handler.rs:61–74, 110–116, ../../vmm/src/lib.rs:196 | tools/sigsys.c, src/isolation.blood constrain | Mac BPF interpreter and ARM64 link map, native violation pending |

## Differences to verify

The jailer stops if urandom creation fails. Upstream prints a warning and
continues. Reading /proc/misc is mandatory here. The launcher rejects empty
namespace paths, noncanonical relative parent paths and slash-containing
property names. It checks the destination type and uses no-follow directory
opens. The PID child waits until the parent writes its PID. The daemon opens
/dev/null read-write. A detached parent can exit before a later child error.
Both implementations require supervision of the resulting process.

The parser checks some values before canonicalization. Multiple simultaneous
errors can therefore have a different first failure. Rust's secondary Debug
diagnostic is implemented for common parser, validation and OS errors. OS errors and uncommon failures still need byte-for-byte comparison.
Sanitization failures abort, matching the upstream release panic profile. CPU time and metadata,
all controller combinations and hostile filesystem races remain
unverified. Do not treat this table as a launch approval.

## ARM64 syscall comparison

Run `python3 tools/syscalls.py` after building both Linux targets, or pass
`arm64` or `x86_64` to check one. It compares ELF instructions, link maps,
raw calls and known musl wrappers with each filter. The x86 scan requires
`objdump` and reports filtered startup and fallback sites separately.
Indirect calls can remain unresolved. Static candidates do not establish
runtime coverage. Trace startup, guest execution, snapshots and shutdown
on each architecture to check the calls actually taken.

| Source | Allowed ARM64 syscalls |
|---|---|
| epoll, event loop and timerfd | 19 eventfd2, 20 epoll_create1, 21 epoll_ctl, 22 epoll_pwait, 73 ppoll, 85 timerfd_create, 86 timerfd_settime |
| Descriptors, files, KVM and TAP | 24 dup3, 25 fcntl, 29 ioctl, 35 unlinkat, 37 linkat, 38 renameat, 46 ftruncate, 56 openat, 57 close, 59 pipe2, 62 lseek, 63 read, 64 write, 66 writev, 67 pread64, 68 pwrite64, 79 newfstatat, 80 fstat, 82 fsync |
| Runtime and musl threads | 93 exit, 94 exit_group, 96 set_tid_address, 98 futex, 99 set_robust_list, 101 nanosleep, 113 clock_gettime, 115 clock_nanosleep, 119 sched_setscheduler in pthread_create, 123 sched_getaffinity, 124 sched_yield, 220 clone |
| Signals and vCPU kick | 130 tkill, 131 tgkill, 132 sigaltstack, 134 rt_sigaction, 135 rt_sigprocmask, 137 rt_sigtimedwait, 139 rt_sigreturn |
| Process information and randomness | 160 uname, 163 getrlimit, 169 gettimeofday, 172 getpid, 173 getppid, 179 sysinfo, 261 prlimit64, 278 getrandom |
| Socket layer | 198 socket, 200 bind, 201 listen, 202 accept, 203 connect, 204 getsockname, 208 setsockopt, 209 getsockopt, 210 shutdown, 211 sendmsg |
| Allocator and guest memory | 214 brk, 215 munmap, 216 mremap, 222 mmap, 226 mprotect, 233 madvise, 282 userfaultfd |
| Source allowances outside the scanner's candidate set | 287 pwritev2 via musl, 178 gettid from Kernel.thread and 285 copy_file_range from Kernel.copy_range. The standalone link map lacks copy_file_range. |
| Setup only | 167 prctl and 277 seccomp run before enforcement. The filter denies both afterward. |

The filter checks the audit architecture and uses TSYNC for existing threads.
Wrong architecture kills the process. A denied syscall produces SIGSYS. The
handler writes the offending number to stderr and exits 148. Daemon mode
redirects stderr to /dev/null. The explicit no-seccomp switch bypasses setup.
Custom filter files are rejected. Split policy() at worker entry points once
the SMP implementation assigns stable roles. Shared ioctl and clone access
still needs argument-level review.

The jailer uses Blood only. The VMM links one C handler because Blood 0.0.23
rejects ambient services in an extern callback. The reproducer is
`tests/probes/sigsys.blood.txt`. Copy it to src/sigprobe.blood in a temporary
checkout and build mitosis.sigprobe.main. The compiler reports service_wiring
at Signals.install. A named handler declaring needs also fails with
second_class_closure. The shim uses only signal setup, a fixed stack buffer,
write and _exit. The linker map records both mitosis_sigsys and violation.

## Nested ARM64 run, 26 December 2026

Lima with nested KVM, using the official v1.19.0 aarch64 release after
sha256sum verified its published .tgz.sha256.txt file. The same static Mitosis
monitor was passed to each jailer. The tests reuse the same paths and IDs
after stopping each set of children. All 64 checks passed, including tree
metadata, both resource limits, empty environment, daemonization, namespaces,
pids.max on v2, four rejection cases and help and version output.
The comparison covers the tested inputs. It does not establish parity for
other rejection cases, cgroup v1 or undelegated hierarchies.

All 10 TAP checks passed including an ICMP exchange with the jailed guest.
The test needs a filesystem allowing devices. Lima mounts /tmp with nodev.
The monitor currently accepts a fixed guest MAC. The test uses that address.

All 146 Firecracker API checks passed under the default filter. The first
boot trapped syscall 287. strace identified pwritev2 with RWF_NOAPPEND
on a guest disk write through musl pwrite. The filter permits this positioned
write for the same reason as pwrite64. The x86 number is 328. Neither
filter restricts the descriptor or flags. No unresolved guest hang occurred.
The x86 binaries have run on one AMD host with nested KVM, including a jailed guest with a TAP network.
