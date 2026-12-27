# ARM vCPUs

Use `--cpus 4` with run, freeze or a new server. The default is one.

## Worker capacity and CPU templates

The machine scope requests 34 slots for the coordinator, the control
loop and up to 32 CPUs, even on a smaller host. No launcher needs to
set BLOOD_THREADS. KVM can use a new affinity level after CPU 15.
Use MPIDR_EL1 for the device tree and redistributor state.

On ARM, PUT /cpu-config accepts a custom template. A config file can
supply the object or a path under cpu-config. The legacy cpu_template
field on PUT or PATCH /machine-config selects V1N1 or clears it with
None. These requests return the Deprecation header. The last selection
wins. The snapshot records the selection, including the custom masks.
KVM applies feature words during vCPU initialization and register masks
before boot. Hypervisor.framework refuses nonempty templates at start
because it cannot implement KVM feature words and ID register writes.

The x86 KVM port includes C3, T2, T2S, T2CL and T2A and custom CPUID
and MSR modifiers. Static templates depend on the host vendor and model.
The x86 port supports 1–32 vCPUs. KVM tracks guest writes for Diff snapshots. The monitor also compares memory with the last successful baseline to catch device writes and failed saves.
