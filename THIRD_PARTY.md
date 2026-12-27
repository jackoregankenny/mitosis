# Third-party material

The [x86 register masks](src/x86_masks.blood) adapt Firecracker 1.19.0 static CPU templates. The [test schema](tests/schema/swagger.json) is a JSON rendering of its API specification with the contact field omitted. Both are covered by the [Apache 2.0 licence](tests/schema/LICENSE) and [Firecracker notices](tests/schema/NOTICE).

Build scripts fetch Blood, Alpine Linux, musl and compiler-rt. The guest kernel, packages and toolchain are separate downloads. Check their individual licences before redistributing binaries or images.

The [launch excerpt](art/fork.gif) contains gameplay footage from DOOM (id Software). The release video contains the same demonstration. The MIT licence covers the project code. Rights to third-party footage, music, marks and software remain with their respective owners. No game executable or WAD is included.

The [gate probes](tests/gate/README.md#scope-and-provenance) derive their cases from the Firecracker functional tests. The differential gate fetches official Firecracker binaries and test clients during setup. [Provisioning details](tests/gate/README.md) list the inputs. The Linux monitor links musl and LLVM compiler-rt. Blood 0.0.23 includes its own third-party and Unicode notices. Retain the applicable notices when distributing compiled artifacts.
