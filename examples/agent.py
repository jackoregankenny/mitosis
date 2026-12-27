#!/usr/bin/env python3
"""An agent that tries several fixes at once: it forks one warm sandbox per attempt, runs the tests in each, keeps the
best copy and goes on from there. It is written against E2B's Python package and nothing else.

    export E2B_API_URL=http://127.0.0.1:3000 E2B_SANDBOX_URL=http://127.0.0.1:3000 E2B_API_KEY=$(cat DIR/token)
    python examples/agent.py

No model is asked: ROUNDS holds what one might have proposed. Replace `propose` to use a real one."""
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
from e2b import CommandExitException, Sandbox

BROKEN = "module.exports = s => parseInt(s)\n"
# The tests run in a server that has everything loaded, as a real project's would. Forks get it running.
TESTS = """
const table = new Map(); for (let i = 0; i < 3e6; i++) table.set(i, i)  // the slow start that a fork does not repeat
const cases = [['90s', 90], ['2m', 120], ['1h', 3600], ['1h30m', 5400], ['1h 5s', 3605], ['0.5h', 1800], ['', null], ['x', null], ['5', null]]
require('http').createServer((q, r) => {
  delete require.cache[require.resolve('./duration.js')]
  const failed = cases.filter(([text, want]) => { try { return require('./duration.js')(text) !== want } catch { return true } })
  r.end(JSON.stringify({ passed: cases.length - failed.length, of: cases.length, failed: failed.map(c => c[0]) }))
}).listen(9000, () => console.log('ready'))
"""
UNITS = "const U = { h: 3600, m: 60, s: 1 }\n"
ROUNDS = [
    {   # First ideas. None is right.
        "look at the last letter": UNITS + "module.exports = s => parseInt(s) * U[s.at(-1)]\n",
        "one regular expression": UNITS + "module.exports = s => { const m = /^(\\d+)([hms])$/.exec(s); return m ? m[1] * U[m[2]] : null }\n",
        "add up all parts": UNITS + "module.exports = s => [...s.matchAll(/(\\d+)([hms])/g)].reduce((t, m) => t + m[1] * U[m[2]], 0)\n",
        "a typing mistake": UNITS + "module.exports = s => { retrun null }\n",
    },
    {   # Improvements of whatever won.
        "allow fractions": UNITS + "module.exports = s => [...s.matchAll(/([\\d.]+)([hms])/g)].reduce((t, m) => t + m[1] * U[m[2]], 0)\n",
        "refuse nonsense": UNITS + "module.exports = s => /^(\\d+[hms])+$/.test(s) ? [...s.matchAll(/(\\d+)([hms])/g)].reduce((t, m) => t + m[1] * U[m[2]], 0) : null\n",
        "both": UNITS + "module.exports = s => /^(\\s*[\\d.]+[hms])+$/.test(s) ? [...s.matchAll(/([\\d.]+)([hms])/g)].reduce((t, m) => t + m[1] * U[m[2]], 0) : null\n",
    },
]

def propose(round, state):
    """Where a model would be asked, with `state["failed"]` in its prompt."""
    return ROUNDS[round] if round < len(ROUNDS) else {}

def score(box):
    return json.loads(box.commands.run("wget -q -O - http://127.0.0.1:9000").stdout)

def attempt(box, name, code):
    box.files.write("duration.js", code)
    try: box.commands.run("node --check duration.js")
    except CommandExitException: return {"passed": -1, "failed": ["it does not even parse"]}
    return score(box)

def main():
    start = time.time()
    box = Sandbox.create(timeout=300, metadata={"example": "agent"})
    try:
        box.files.write_files([{"path": "duration.js", "data": BROKEN}, {"path": "tests.js", "data": TESTS}])
        server = box.commands.run("node tests.js", background=True, timeout=0)
        next(iter(server)); server.disconnect()
        state = score(box)
        print(f"warm after {time.time() - start:.1f} s, {state['passed']} of {state['of']} tests pass")
        round = 0
        while state["failed"] and (ideas := propose(round, state)):
            t = time.time(); copies = box.fork(count=len(ideas), timeout=120); forked = time.time() - t
            with ThreadPoolExecutor(len(copies)) as pool: results = list(pool.map(attempt, copies, ideas.keys(), ideas.values()))
            print(f"\nround {round + 1}: {len(copies)} copies in {forked * 1000:.0f} ms, all tried after {(time.time() - t) * 1000:.0f} ms")
            for name, r in zip(ideas, results): print(f"  {r['passed']:3}  {name}{'' if not r['failed'] else '   fails: ' + ', '.join(map(repr, r['failed']))}")
            best = max(range(len(copies)), key=lambda i: results[i]["passed"])
            # The others vanish with everything that they did. If nothing got better, all of them do.
            if results[best]["passed"] > state["passed"]: box, copies[best], state = copies[best], box, results[best]
            for c in copies: c.kill()
            round += 1
        print(f"\n{'solved' if not state['failed'] else 'gave up'} after {time.time() - start:.1f} s:\n{box.files.read('duration.js')}", end="")
        return 0 if not state["failed"] else 1
    finally: box.kill()

if __name__ == "__main__": sys.exit(main())
