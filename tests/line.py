#!/usr/bin/env python3
"""Freezes a machine exactly while its serial interrupt is up and not yet taken, and asks copies of it to answer a typed command.
While a guest prints, the line is up in many of the moments at which it can be frozen; the state file says so. The guest
prints a limited burst: with endless output its shell can wait for the terminal for ever, restored or not.
COUNTS, COPIES and BIN choose what is tested. HOLD=X123 passes a delay to a test build."""
import struct,random
source=open(__file__.rsplit('/',1)[0]+'/cpus.py').read().split('\ntry:')[0]
exec(source)
Vm.binary=os.path.abspath(os.getenv("BIN","out/mitosis"))
if "HOLD" in os.environ: os.environ["MITOSIS_HOLD"]=os.environ["HOLD"]
COPIES=int(os.getenv("COPIES","4")); LIMIT=float(os.getenv("LIMIT","3"))

def serial(file):
    """The level of the line and the UART's registers, as in Machine.freeze, and whether a processor was already handling
    an interrupt. If it was, the handler finishes in the copy and lowers the line, which hides a lost one."""
    b=file.read_bytes(); at=b.index(b"MITO",b.index(b"\n")); version,=struct.unpack_from("<I",b,at+4); kind=b[at+8:at+12]; at+=20
    cpus=[]
    def cpu():
        nonlocal at
        n,=struct.unpack_from("<I",b,at); cpus.append(b[at+4:at+4+n]); at+=4+n
    if version!=4:
        n,=struct.unpack_from("<I",b,at); at+=4; n &= 255
        for _ in range(n-1): cpu()
    cpu()
    # ICC_AP1R0_EL1 is the seventh of nine: on KVM they end the state, on the Mac they follow 77 other words.
    handling=any(struct.unpack_from("<Q",c,len(c)-24 if kind==b"KVM1" else 83*8)[0] for c in cpus if c)
    line,ier,lcr,mcr,scratch,fifo,due,divisor,waiting=struct.unpack_from("<7BHI",b,at)
    return dict(line=line,handling=handling,ier=ier,tx_due=due,waiting=waiting)

failed=0
try:
    for count in map(int,os.getenv("COUNTS","1 2 4").split()):
        vm=boot(count)
        burst=b"for i in $(seq 1 60); do echo ----------------------------------------; done; echo fin''ished\n"
        def answers(who,early=False):
            since=len(who.text); begin=time.monotonic()
            who.p.stdin.write(b"echo wor''ked\n"); who.p.stdin.flush()
            if early: request(who,"PATCH","/vm",dict(state="Resumed"))
            return who.wait(b"worked",since,LIMIT),round(time.monotonic()-begin,2)
        if "BUSY" in os.environ: vm.run("for i in 1 2; do sh -c 'while :; do :; done' & done; echo busy",5)
        for tries in range(int(os.getenv('TRIES','600'))):
            since=len(vm.text)
            # Sample isolated input as well as output. A long burst can keep
            # one of the CPUs in the transmit handler for the entire sample.
            receive=tries%2==0
            if receive:
                vm.p.stdin.write(b" "); vm.p.stdin.flush()
                if tries%4: time.sleep(random.random()*.0002)
            else:
                vm.p.stdin.write(burst); vm.p.stdin.flush()
                # A fast guest can finish the burst within the normal 10 ms polling interval.
                deadline=time.monotonic()+5
                while b"-----\r\n---" not in vm.text[since:]:
                    assert time.monotonic()<deadline and vm.p.poll() is None
                    time.sleep(.0005)
                time.sleep(random.random()*.004)
            request(vm,"PATCH","/vm",dict(state="Paused"))
            request(vm,"PUT","/snapshot/create",dict(snapshot_path="state",mem_file_path="ram",sync_snapshot_files=False))
            got=serial(base/"state")
            if tries % 25 == 24: print(count, "CPUs, trials", tries+1, got, flush=True)
            request(vm,"PATCH","/vm",dict(state="Resumed"))
            if not receive: assert vm.wait(b"finished\r\n",since,5),"the original did not go on"
            assert answers(vm)[0],"the original does not answer"
            if got["line"] and not got["handling"]: break
        assert got["line"] and not got["handling"],"never frozen with the line up and nobody at it"
        vm.p.kill(); vm.p.wait()
        answered=0; times=[]
        for i in range(COPIES):
            other=Vm(f"{count}-{i}")
            # Every other copy is typed to before it runs, so that the input meets a line that is still up.
            early=i%2==0
            request(other,"PUT","/snapshot/load",dict(snapshot_path="state",mem_file_path="ram",resume_vm=not early))
            ok,took=answers(other,early)
            answered+=ok; times.append(took)
            if not ok:
                a=len(other.text); time.sleep(.5); c=len(other.text)
                request(other,"PATCH","/vm",dict(state="Paused"))
                request(other,"PUT","/snapshot/create",dict(snapshot_path="stuck",mem_file_path="stuckram"))
                print("  no answer,",("typed before" if early else "typed after"),"it ran: printed",a,"then",c-a,"more in 0.5 s;",serial(base/"stuck"),other.text[-60:],flush=True)
                keep=Path(os.getenv("KEEP",base))/f"kept-{count}-{os.getpid()}"
                if "KEEP" in os.environ and not keep.exists():
                    keep.mkdir(parents=True)
                    for f in ("state","ram","stuck","data"): shutil.copyfile(base/f,keep/f)
            other.p.kill(); other.p.wait()
        failed+=COPIES-answered
        print(f"{count} CPUs, frozen after {tries+1} tries, {got}: {answered} of {COPIES} copies answered, seconds {times}",flush=True)
finally:
    for p in Vm.started:
        if p.poll() is None: p.kill()
        p.wait()
    shutil.rmtree(base)
sys.exit(failed!=0)
