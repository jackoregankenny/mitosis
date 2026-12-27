from pathlib import Path
import re
p=Path('src/firecracker.blood')
p.write_text(''.join(re.sub(r'vm.say\((?:[0-9]+u64, )?',f'vm.say({n}u64, ',line) for n,line in enumerate(p.read_text().splitlines(True),1)))
