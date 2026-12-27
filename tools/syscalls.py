#!/usr/bin/env python3
"""Compare the ARM64 and x86-64 Firecracker link map and syscall sites with the filter."""
from pathlib import Path
import re
import struct
import sys
import subprocess

root = Path(__file__).resolve().parents[1]
if len(sys.argv) == 1:
    results = [subprocess.call([sys.executable, __file__, arch]) for arch in ('arm64', 'x86_64')]
    sys.exit(max(results))
if sys.argv[1:] not in (['arm64'], ['x86_64']):
    sys.exit("expected arm64 or x86_64")
arch = sys.argv[1]
print(arch, flush=True)
x86 = arch == 'x86_64'
binary = root / f'out/linux-{arch}/firecracker'
link = binary.with_suffix('.map').read_text()
members = set(re.findall(r'libc\.a\((\w+)\.lo\):\(\.text',link))
source = (root / 'src/isolation.blood').read_text()
policy = set(map(int,re.findall(r'\d+',source.split('if x86 {' if x86 else '} else { [', 1)[1].split(']')[0])))
# Linked musl cancellation points and syscall adapters use an indirect number.
adapters = {
    'sendmsg':[211], 'accept': [202], 'connect':[203], 'read':[63], 'write':[64],
    'pread':[67], 'pwrite':[68,287], 'fsync':[82], 'getrandom':[278],
    'epoll':[22], 'clock_nanosleep':[115], 'sigtimedwait':[137],
    'close':[57], 'open':[56], 'poll':[73], 'fcntl':[25], 'ioctl':[29],
    'copy_file_range':[285], 'nanosleep':[101], 'sigaction':[134],
    'pthread_sigmask':[135], 'pthread_create':[220,226,222,215,98,233],
}
if x86:
    adapters = {
        'sendmsg':[46], 'accept':[43], 'connect':[42], 'read':[0], 'write':[1],
        'pread':[17], 'pwrite':[18,328], 'fsync':[74], 'getrandom':[318],
        'epoll':[232], 'clock_nanosleep':[230], 'sigtimedwait':[128],
        'close':[3], 'open':[2], 'poll':[7], 'fcntl':[72], 'ioctl':[16],
        'copy_file_range':[326], 'nanosleep':[35], 'sigaction':[13],
        'pthread_sigmask':[14], 'pthread_create':[56,10,9,11,202,28],
    }
indirect = {nr for name,numbers in adapters.items() if name in members for nr in numbers}
linux = (root / ('src/x86.blood' if x86 else 'src/linux.blood')).read_text()
# pidfd_open belongs to the control server. Include it if any other caller appears.
users = {p.name for p in (root / 'src').glob('*.blood') if 'Os.process_handle(' in p.read_text()}
for line in linux.splitlines():
    if 'fn process_handle(' in line and users == {'serve.blood'}:
        continue
    indirect.update(map(int,re.findall(r'Kernel.tell\((\d+),',line)))
pager = (root / 'src/pager.blood').read_text()
for intel, arm in re.findall(r'Kernel.privileges\(if Abi.packed\(\) \{ (\d+) \} else \{ (\d+) \}', pager):
    indirect.add(int(intel if x86 else arm))

def scan_x86():
    # Decode instructions so embedded bytes do not look like syscall sites.
    data = subprocess.check_output(['objdump', '-d', str(binary)], text=True)
    # Report startup and legacy libc paths separately from monitor calls.
    special = {(34, 'exit'): 'exit fallback after exit_group',
               (158, '__set_thread_area'): 'initial TLS before filter installation',
               (284, 'eventfd'): 'eventfd2 ENOSYS fallback',
               (213, 'epoll'): 'epoll_create1 ENOSYS fallback'}
    ranges = [(int(start,16), int(size,16), obj) for start, size, obj in
              re.findall(r'^\s*([0-9a-f]+)\s+\w+\s+([0-9a-f]+)\s+\d+\s+.*libc\.a\((\w+)\.lo\):\(\.text',link,re.M)]
    number = None
    unresolved = 0
    for line in data.splitlines():
        line = line.split('#', 1)[0].rstrip()
        if line.endswith('>:'):
            number = None
        elif re.search(r'\bsyscall$', line):
            pc = int(line.split(':', 1)[0], 16)
            obj = next((name for base, size, name in ranges if base <= pc < base + size), None)
            if (number, obj) in special:
                print('Filtered libc site', number, special[number, obj])
                number = None
                continue
            if number is None:
                unresolved += 1
            else:
                direct.add(number)
            number = None
        elif re.search(r'%[er]ax\s*$', line):
            match = re.search(r'mov[lq]?\s+\$(0x[0-9a-f]+|[0-9]+),\s*%[er]ax', line)
            number = int(match[1], 0) if match else None
            if re.search(r'xor[lq]?\s+%eax,\s*%eax', line):
                number = 0
        elif re.search(r'\b(callq?|retq?|jmpq?)\b', line):
            number = None
    return unresolved

# Scan executable ELF segments only. An immediate near svc is a candidate,
# not evidence a runtime branch was taken.
elf = binary.read_bytes()
assert elf[:6] == b'\x7fELF\x02\x01' and struct.unpack_from('<H',elf,18)[0] == (62 if x86 else 183)
offset, = struct.unpack_from('<Q',elf,32)
size,count = struct.unpack_from('<HH',elf,54)
direct = set()
unknown = scan_x86() if x86 else 0
for i in range(0 if x86 else count):
    typ,flags,pos,_,_,length = struct.unpack_from('<IIQQQQ',elf,offset+i*size)
    if typ != 1 or not flags & 1:
        continue
    words = struct.unpack_from(f'<{length//4}I',elf,pos)
    for n,op in enumerate(words):
        if op != 0xd4000001:
            continue
        for word in reversed(words[max(0,n-12):n]):
            if word & 0xffe0001f in (0xd2800008,0x52800008):
                direct.add((word>>5)&65535)
                break
        else:
            unknown += 1
print('Linked adapters', ' '.join(sorted(members & adapters.keys())))
for name,values in [('Immediate candidates',direct),('Adapter candidates',indirect),
                    ('Candidates denied',(direct|indirect)-policy),('Other allowances',policy-direct-indirect)]:
    print(name, *sorted(values))
print('Indirect or unresolved syscall sites',unknown)
if (direct|indirect)-policy:
    sys.exit(1)
