# A shared memory pool

On ARM64 Linux, guests of any size can freeze when the host runs short of memory. Seen in a virtual machine on a Mac; not tested on a real ARM server. Leave plenty of memory free, and don't rely on the memory pool there yet.

Give a server one memory budget, and let its machines grow and shrink inside it:

```sh
./out/mitosis serve ~/machines out/vmlinuz out/initrd.gz --disk out/disk --memory 8G
```

In another terminal, with the same home directory:

```sh
api() { curl -fsS --unix-socket "$HOME/machines/api.sock" "$@"; }
api http://m/v1/machines -d '{}'                                # up to 7 GiB here on macOS and x86-64 Linux
api http://m/v1/machines -d '{"memory_mb": 4096}'               # may use up to 4 GB, costs 6 MB now
api http://m/v1/machines -d '{"count": 50, "wait_s": 30}'       # waits up to 30 s for room
api http://m/v1/pool
```

`--memory` takes `8G`, `512M` or bytes, and at least 256M. Without it there is no shared limit, and memory still comes back by itself.

On macOS and x86-64 Linux, a new machine from `base` defaults to seven eighths of the pool, rounded down to whole MiB and capped at 32768 MiB. This leaves room to reclaim caches while another guest grows. Pools of 1 GiB or less use the smaller of 512 MiB and the pool total.

Without a pool, `base` keeps its original size (normally 512 MiB). ARM64 Linux keeps that same default even with a pool while we investigate stalls under memory pressure. An explicit `memory_mb` still takes precedence on every host. Other snapshots keep their own size.

The ceiling is not a reservation. The warden still charges actual memory, promises and the reserve described below. For instance, a request for 50 machines in an empty 2 GiB pool is refused even when the machines would all be idle.

## What the API says

| Field | Where | Meaning |
|---|---|---|
| `memory_mb` | create | The most this machine may use, 128 to 32768. Omit it to use the default above. |
| `balloon_mib` | create or fork | A target in MiB without a pool, or the largest balloon the pool may request. Zero disables requests. Free page reporting still works. |
| `wait_s` | create | How long to wait for room. Without it, a create that does not fit fails after a second, with status 503. |
| `memory_bytes` | machine | What it uses of this computer's memory, measured from outside. Pages it shares with its snapshot do not count. |
| `memory_max_bytes` | machine | The most it may use. |
| `balloon_bytes` | machine | What its guest has handed over because it was asked to. |
| `held` | machine | The pool has stopped it for lack of room. `state` stays `running`. Commands to it fail with 409 until it goes on. |

`GET /v1/pool` returns `limit_bytes`, `used_bytes`, `promised_bytes`, `free_bytes`, `peak_bytes`, `waiting`, `state` and a list of `machines`. The state is `roomy`, `short` (idle machines are being asked for memory) or `full` (some machines are held, or would be if they grew). Without `--memory` it is a 404.

Only `base` comes in other sizes. Generated images live under `sizes/`, outside the public snapshot tree. A user snapshot called `base-256` has no effect on a fresh machine, even on a case-insensitive disk. At startup the server prepares the default size in the background while it answers requests. A create that needs that size waits for the snapshot. Other sizes boot on first use. A lock per size prevents duplicate boots. If preparation fails, the next create can try again. A machine made from any other snapshot has the size of that snapshot, and asking for another is refused:

> s4096 has 4096 MB of memory, and so have all machines made from it. Only "base" comes in other sizes

## How memory comes back

Every machine has a virtio balloon (`src/balloon.blood`) with free page reporting. The guest kernel tells the host about free memory within about two seconds, in pieces of 64 KB or more, and nobody has to ask. Alpine's kernel has reporting built in, and the balloon as a module, which `guest/build.sh` puts into the initrd.

What it takes to return a page differs by host:

- **macOS.** `madvise` with `DONTNEED`, `FREE`, `FREE_REUSABLE` or `ZERO` leaves the footprint unchanged while the memory is mapped into the guest. A new `mmap` over it is worse: the guest keeps the old page, and the two sides see different memory. What works is `hv_vm_unmap`, `mmap` over the range, `hv_vm_map`. Of 130 MB, 2 MB are left. Returning 128 MB takes about 1 ms in pieces of 2 MB, 5 ms in pieces of 64 KB and 20 ms in pieces of 16 KB, which is why the guest does not report smaller pieces than 64 KB.
- **Linux.** Anonymous pages use `madvise(MADV_DONTNEED)`. Snapshot pages use a fixed anonymous mapping. KVM invalidates the old translation. Private mappings use `MAP_NORESERVE` so a 4 GiB guest does not require 4 GiB of swap or immediately available memory. Under severe host pressure the kernel can still refuse allocations or end a process.

A returned page reads as zeros, including in a machine made from a snapshot. Reclaim replaces private file mappings with anonymous memory. For incremental snapshots the keeper tracks the ranges that lost their file backing. It saves the pages used again and the zeros that replace nonzero data in the parent. It counts each page once. Device work, remapping and snapshots all run on the same thread while the vCPU is out of the guest. The device skips ranges that intersect a live virtqueue ring.

## User targets

Firecracker manages one machine per process. Its API has no pool. A target of 64 MiB asks the guest to give back 64 MiB. The guest can give less. See [the balloon API](docs/firecracker.md#balloon).

The equivalent setting for machines created by `serve` is `balloon_mib`. With a pool the keeper caps the requested balloon at the smaller of the user target and RAM minus 32 MiB. For example, on a 128 MiB machine with a target of 112 MiB the pool may ask for 0 to 96 MiB. Without a user target the pool uses only the 32 MiB floor. A snapshot or fork keeps the user's cap. A new keeper clears any temporary request from the previous pool and applies its own policy. A machine can still be held if its actual footprint grows too far.

## How the budget is kept

A process of its own, the warden (`src/pool.blood`), measures every machine from outside, every 2 to 250 ms depending on how fast the remaining room could be used up. It outlives the server as the machines do. The server holds an exclusive lock in its state directory. A replacement validates the budget and binds a new socket before retiring the previous warden. If the warden dies, the server refuses admission while it restarts the warden. The next warden reads the keeper locks and gauges to find running and held machines. The keeper checks the published socket inode on each pool order. A resumed old warden cannot issue new holds under its former budget. A launcher and its children share a lock through registration. A server that starts with a budget first waits up to ten seconds for those launches to finish. It then counts the machines and checks the budget, and lets no others register until the socket has changed. If launches take longer, or the budget cannot cover the machines and the reserve, startup fails and says why, and the previous warden keeps its budget. When a warden dies under a running server, the next one starts at once with the same budget, but admits nobody until earlier launches have finished.

Everything is made in `making/` and then renamed. A starting server clears that folder only when it holds both the draft lock and the launch lock alone. Otherwise it leaves everything there for the next start. Snapshots, forks and recoveries share the draft lock from before they create their folder until it is published or used. New machines and size-specific bases share the launch lock. Boot files and the first base are made under the server lock. Deletion only moves discarded files there.

A keeper that saves its machine for recovery takes the pool lock once the draft is verified. It looks at the warden's generation once more, publishes, flushes the folder and exits with the lock held. A warden can only be replaced before or after that, so an order from a retired warden cannot end a machine.

### Lock order

These are `flock` locks in the state directory. Take them in this order:

| Lock | Shared by | Taken alone by |
|---|---|---|
| `sizes/base-<MiB>.lock` | — | the first boot of a size, including background preparation |
| `draft.lock` | snapshot, fork and recovery, from creating the draft until it is published or used | a starting server, to clear `making/` |
| `launch.lock` | create, fork and a new size, from the grant until the machines are registered and answer | a starting server, to clear `making/` and to check a new budget; a new warden, for a moment, before it admits anyone |
| `pool.lock` | recovery, from its last look at the generation until the keeper has ended | a server that replaces or retires the warden |

A recipe holds the draft lock through its check and publication. Automatic recovery refuses private homes and machines containing a marked login. A fork takes the draft lock and then the launch lock. A recovery takes the draft lock and then the pool lock. A server start takes the launch lock and then the pool lock. Only shared requests wait in the kernel. Requests for a lock alone are tried again until a deadline, ten seconds at server start, and none at all when a dead warden is replaced, so they cannot be part of a deadlock. Each lock belongs to a descriptor that is closed on every way out, and the system closes it if the process dies. Children close the ones they inherit: a keeper closes the draft lock at once and the launch lock when it is registered, and a warden closes the pool lock when its socket is in place.

A request whose time is up is removed before room is given out, even if there is room by then. The caller waits up to two seconds longer than it asked for, in case the warden hangs. A first request for a new memory size applies `wait_s` separately to generating the base and to launching the requested machines. The machines of one request have 30 seconds together to report that they can run. A keeper that has not reported by then is ended, and the request fails.

The warden checks the keeper lock before and after each measurement. A failed scan preserves the previous accounts. An unknown owner or missed measurement retains the last charge. These conditions show as `full` and requests wait for a successful scan and receive 503 if their deadline expires first. During that gap policy decisions can be delayed. Starting without a pool removes `pool.required`. Keepers check it after control requests and periodically while held or running with a temporary target, so even a busy keeper eventually releases the hold and restores the user's target.

The public name `base` still works for reads, creates and forks. Saving over it or deleting it returns 409, including case variants. Generated sizes live outside public snapshots.

1. **Memory runs short.** Under an eighth of the limit is free (at least 64 MB, at most 1 GB, and never less than twice the reserve below). Machines are asked through the balloon for what they freed and for their caches, idle ones first. On macOS and x86-64 Linux, pools larger than 1 GiB start asking idle guests for already freed pages at twice this threshold. This gives the guest time to return pages before a burst reaches the reserve.
2. **Memory runs out.** The reserve is the larger of 1/32 of the budget (clamped to 32–256 MiB) and 26,000,000 bytes for every live machine. The latter uses a peak of 13,000 bytes per microsecond over the two-millisecond sampling interval. The controller also projects recent growth across a four-millisecond reaction allowance and accumulates small increases until they reach 256 KiB. Machines that still grow are held, first those above an equal share. A held machine's processor stands still. It uses no CPU and loses nothing.
3. **There is room again.** Held machines go on, the smallest first. Until half of the pool is free they take turns: one grows until it has stopped for a second, or for 30 seconds at most. If they shared the room, all could get stuck halfway.

The balloon only takes what a guest can spare. If a guest has less than 16 MB available, it gets 64 MB back at a time, up to ten times a second, however full the pool is. Growth is limited by holding, not by starving a guest.

Every machine can always have 32 MB. That is set aside from the start, so a full pool cannot starve a small machine.

New machines are let in one request after the other. Each needs its 32 MiB promise plus room for the increased reserve. The server rejects a budget too small for existing promises and the reserve.

## Guests are not trusted

The balloon is a request, and what a guest says about itself only decides whom to ask first. The limit rests on two things a guest cannot influence: its process is measured from outside, and it only runs when its keeper lets it. A guest that ignores the balloon, lies about its memory, or has no driver is held like any other when it grows into the last reserve. One that was asked and gave nothing within three seconds is not asked again for 30.

Hostile requests to the device itself (pages outside the memory, endless lists) stop the device, not the host. `src/balloon_tests.blood` sends it 100,000 damaged ones.

One detail of macOS matters here. It counts a page twice once both the host and the guest have touched it, and a page that only the host touched can vanish from the count. Machines therefore count their own pages when it matters, and add what the footprint does not show.

## Earlier burst tests

Each of eight 512 MiB guests wrote up to 180 MiB into a temporary filesystem in a 1 GiB pool. The test sampled keeper footprints from outside every three milliseconds. The peak was 989,140,416 bytes on Apple silicon and 869,801,984 bytes on ARM Linux under Lima. **The worst sampled overshoot in these two bursts was zero bytes.** Sampling can miss shorter peaks. The burst test allows a sampled overshoot of at most 64 MiB as a regression threshold. It then raises the budget to 2 GiB and requires all eight original requests to finish successfully with 180 MiB each. In a separate recovery test a guest had already written 290 MiB before a 256 MiB budget was applied. Its keeper saved the machine and shut down, and the recovered guest retained the file.

## Measurements from the original pool implementation

On an Apple silicon laptop with 24 GB, with `tests/pool.py`, `tests/pool_record.py` and macOS's own count of each process's memory, read every 3 to 5 ms.

| What | Result |
|---|---|
| A guest writes 350 MB and deletes it | 5 MB, then 349, then 22 within seconds. Before this change it stayed at the top for good. |
| Three generations of incremental snapshots under heavy churn | Byte for byte equal to full snapshots. 137 to 395 MB were given back in each. |
| A machine with a ceiling of 4096 MB | 6 MB until it uses more |
| 1 GB pool: one machine grows to 699 MB in 3.1 s | Two idle ones shrink from 309 and 487 MB to 120 and 139. At most 966 MB together. |
| 1 GB pool: five copies that need 300 MB each | All are held at 887 MB, use no CPU, and finish one after the other once others are deleted. At most 926 MB. |
| 1 GB pool: a guest without a balloon takes all it can | Held at 958 MB. Another machine still gets its 32 MB. At most 989 MB. |
| 2 GB pool: three machines hand 900 MB around, four times | 11.5 s, nobody held, at most 1884 MB. A machine grows by about 400 MB a second. |
| Creating 1 or 10 machines | 5.5 and 10.6 ms without a pool, 5.7 and 11.3 ms with one |
| The warden, with 19 idle machines | 0.6 to 0.8 % of a processor when there is room, about 3 % when memory is short. 1 MB of memory. |

## Limits

- This is a measured budget. There is no guaranteed bound on overshoot or its duration. The original controller could exceed its budget by about 70 MiB with eight fast growers. Holding a machine alone cannot return memory it already owns.
- When actual usage exceeds the budget, even flat or slow consumers above their floor can be held. Idle guests get two seconds to return caches first. After five seconds over budget the warden asks the largest held keeper to save a durable snapshot named `recovery-<machine>-<time>` and exit. The keeper requires the declared disk and reopens the durable draft to check its state and file sizes before publishing it. Only after successful publication and a directory flush does it exit. On failure it stays alive, logs the error in its console and reports `recovery_failed` in the pool member for the rest of its life. The warden skips that victim for 30 seconds after each attempt and may choose another after five seconds. A new warden starts fresh timers. Create from that snapshot to recover it. If storage or the keeper fails, the machine can stay held and the pool can remain over budget. A full pool below budget can wait indefinitely for space.
- Freed memory comes back in up to two seconds by itself, and sooner if the pool asks. In the recorded run 900 MB took 1.4 to 2.3 s to come back.
- The server itself, the processes that answer requests, and clean pages of files are not counted.
- Taking a snapshot takes longer with a higher ceiling: 30 ms for 512 MB, 173 ms for 4 GB, 671 ms for 16 GB.
- Machines made by an older version have no gauge. They cannot be asked or held and can block new admissions while their gauge is unavailable.
- Linux results are from an ARM64 Lima VM with KVM and four vCPUs. These measurements predate the current release.


### Handover tests

From the project root, build the test binaries with `python3 tests/pool_hooks.py mac linux` after building both normal executables. The script temporarily inserts barriers, restores the source and keeps the instrumented executables separately as `hooked` beside each normal binary. Run it with no concurrent builds. The fault suite uses these binaries only for three restart races. It blocks a recovery immediately before the rename, and just before it takes the pool lock, and it stops eight members of a nine-machine batch just before registration. The remaining cases use the normal binary. `RACES_ONLY=1` runs only the races. `HOOKED=PATH` runs the first two against an older build.
