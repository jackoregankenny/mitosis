#!/usr/bin/env node
// Uses `mitosis serve --e2b` through E2B's own JavaScript packages, unchanged. Needs out/disk from guest/disk.sh, or another
// one named in $DISK, and npm to install the packages into out/.e2b-js. No E2B account, and no internet once they are installed.
// With a disk from `guest/disk.sh agent` it also tries bash, python3, git and run_code.
import { execFileSync, spawn } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createHash, randomBytes } from 'node:crypto'
import { createRequire } from 'node:module'
import { createInterface } from 'node:readline'
import http from 'node:http'
import path from 'node:path'
process.chdir(path.join(import.meta.dirname, '..'))
// A folder that begins with a dot, because Blood refuses packages with symbolic links in them and skips these.
const HOME = 'out/.e2b-js', WANT = { e2b: '2.68.0', '@e2b/code-interpreter': '2.9.1' }, DISK = process.env.DISK ?? 'out/disk', PORT = +(process.env.PORT ?? 23960)
if (!existsSync(DISK)) { console.error('run guest/disk.sh first'); process.exit(1) }
if (!existsSync(HOME + '/node_modules/@e2b/code-interpreter')) {
  mkdirSync(HOME, { recursive: true })
  execFileSync('npm', ['install', '--silent', '--ignore-scripts', '--no-audit', '--no-fund', '--prefix', HOME, ...Object.entries(WANT).map(x => x.join('@'))], { stdio: 'inherit' })
}
let bad = 0, last = Date.now()
const check = (what, ok, seen) => { last = Date.now(); console.log(ok ? 'ok   ' : 'FAIL ', what, ok || seen === undefined ? '' : JSON.stringify(seen)); if (!ok) bad = 1 }
const raised = async (kind, f) => { try { await f(); return null } catch (e) { return e instanceof kind ? e : null } }
const sleep = ms => new Promise(r => setTimeout(r, ms))
const work = mkdtempSync('out/tmp'), state = work + '/s'
const server = spawn('./out/mitosis', ['serve', state, 'out/vmlinuz', 'out/initrd.gz', '--disk', DISK, '--e2b', String(PORT)], { stdio: ['ignore', 'ignore', 'pipe'] })
const first = await new Promise(r => { createInterface(server.stderr).once('line', r); server.once('exit', () => r('the server ended')) })
if (!first.includes('serving')) { console.error(first); process.exit(1) }
// All that code written for E2B has to be told.
Object.assign(process.env, { E2B_API_URL: `http://127.0.0.1:${PORT}`, E2B_SANDBOX_URL: `http://127.0.0.1:${PORT}`, E2B_API_KEY: readFileSync(state + '/token', 'utf8') })
for (const k of ['E2B_DEBUG', 'E2B_DOMAIN', 'E2B_ACCESS_TOKEN']) delete process.env[k]
const load = createRequire(path.resolve(HOME, 'x.js'))
const { Sandbox, CommandExitError, NotFoundError, SandboxError, TimeoutError, AuthenticationError, InvalidArgumentError, FileType } = load('e2b')
const fetchPort = (host, body) => new Promise((yes, no) => {
  // As browsers do: every name below localhost is this computer.
  const q = http.request({ host: '127.0.0.1', port: PORT, path: '/a?b', method: body ? 'POST' : 'GET', headers: { host }, agent: false }, r => { let t = ''; r.on('data', d => { t += d }).on('end', () => yes([r.statusCode, t])) })
  q.on('error', no).end(body)
})
const end = async () => {
  server.kill('SIGKILL')
  // Whatever a failure left: only processes of this test's own folder.
  await sleep(300); try { for (const p of execFileSync('pgrep', ['-f', state], { encoding: 'utf8' }).split('\n')) if (+p) process.kill(+p, 'SIGKILL') } catch {}
  rmSync(work, { recursive: true, force: true })
  console.log(bad ? 'FAILED' : 'all good'); process.exit(bad)
}
setInterval(() => { if (Date.now() - last > 60_000) { last = Infinity; check('a step took over 60 seconds', false); last = Infinity; end() } }, 1000).unref()
try {
  check('the packages are the versions that this test is about', Object.entries(WANT).every(([k, v]) => JSON.parse(readFileSync(`${HOME}/node_modules/${k}/package.json`)).version === v))
  // The first example in E2B's README.
  const sandbox = await Sandbox.create()
  const hello = await sandbox.commands.run('echo "Hello from E2B!"')
  check('the example in E2B\'s README', hello.stdout === 'Hello from E2B!\n', hello)
  await sandbox.kill()

  // Sandboxes.
  const s = await Sandbox.create({ timeoutMs: 120_000, envs: { A: 'x y' }, metadata: { who: 'a b&c', n: '1' } })
  let i = await s.getInfo()
  check('create and getInfo: metadata, template, state and end', i.metadata.who === 'a b&c' && i.templateId === 'base' && i.state === 'running' && Math.abs(i.endAt - Date.now() - 120_000) < 5000, i)
  const other = await Sandbox.create({ metadata: { who: 'other' } })
  const list = async query => { const p = Sandbox.list({ query, limit: 1 }), all = []; while (p.hasNext) all.push(...await p.nextItems()); return all.map(x => x.sandboxId).sort() }
  check('list by metadata and page by page', String(await list()) === String([s.sandboxId, other.sandboxId].sort()) && String(await list({ metadata: { who: 'a b&c' } })) === s.sandboxId)
  await s.setTimeout(300_000); i = await s.getInfo(); check('setTimeout moves the end', Math.abs(i.endAt - Date.now() - 300_000) < 5000, i)
  check('Sandbox.connect by ID, and the static setTimeout, getInfo and kill', (await (await Sandbox.connect(other.sandboxId)).commands.run('echo on')).stdout === 'on\n' && await Sandbox.setTimeout(other.sandboxId, 60_000) === undefined &&
    (await Sandbox.getInfo(other.sandboxId)).sandboxId === other.sandboxId && await Sandbox.kill(other.sandboxId) && !await Sandbox.kill(other.sandboxId))

  // Commands.
  let r = await s.commands.run('echo $A $B $PWD; whoami; echo no >&2', { envs: { B: 'z' }, cwd: '/tmp' })
  check('commands.run with envs and cwd', r.stdout === 'x y z /tmp\nuser\n' && r.stderr === 'no\n' && r.exitCode === 0, r)
  let e = await raised(CommandExitError, () => s.commands.run('echo out; exit 7')); check('an exit code is an error', e?.exitCode === 7 && e.stdout === 'out\n', e)
  const seen = [], times = []
  await s.commands.run('for i in 1 2 3; do printf é$i; sleep 0.2; done; echo e >&2', { onStdout: d => { seen.push(d); times.push(Date.now()) }, onStderr: d => { seen.push(d) } })
  check('output streams as it is made', seen.join('') === 'é1é2é3e\n' && times.at(-1) - times[0] > 300, seen)
  check('a timeout ends a command', await raised(TimeoutError, () => s.commands.run('sleep 41', { timeoutMs: 1000 })))
  let b = await s.commands.run('echo on; sleep 43', { background: true })
  check('a background command is listed and killed', (await s.commands.list()).map(p => p.pid).includes(b.pid) && await b.kill() && !await s.commands.kill(b.pid) && await raised(CommandExitError, () => b.wait()))
  b = await s.commands.run('read x; echo got $x; cat', { background: true, stdin: true })
  await s.commands.sendStdin(b.pid, 'héllo\n'); await s.commands.sendStdin(b.pid, 'more'); await s.commands.closeStdin(b.pid)
  r = await b.wait(); check('sendStdin and closeStdin', r.stdout === 'got héllo\nmore', r)
  b = await s.commands.run('sleep 1; echo late; exit 3', { background: true }); await b.disconnect()
  e = await raised(CommandExitError, async () => (await s.commands.connect(b.pid)).wait()); check('commands.connect to one that was left', e?.exitCode === 3 && e.stdout === 'late\n', e)
  check('20 commands at once', (await Promise.all(Array.from({ length: 20 }, (_, k) => s.commands.run(`sleep 0.2; echo ${k}`)))).every((x, k) => x.stdout === k + '\n'))

  // Files.
  const data = randomBytes(20_000_001), sum = createHash('sha256').update(data).digest('hex')
  const w = await s.files.write('dir/new/f', data.buffer.slice(data.byteOffset, data.byteOffset + data.length))
  check('a 20 MB file arrives intact both ways', w.path === '/home/user/dir/new/f' && Buffer.compare(Buffer.from(await s.files.read(w.path, { format: 'bytes' })), data) === 0 && (await s.commands.run('sha256sum < dir/new/f')).stdout.startsWith(sum))
  await s.files.write([{ path: '/tmp/a b+c%', data: 'one' }, { path: 'two.txt', data: new Blob(['zwei']) }])
  check('several files at once, as text, blob and stream', await s.files.read('/tmp/a b+c%') === 'one' && await (await s.files.read('two.txt', { format: 'blob' })).text() === 'zwei' && await new Response(await s.files.read('two.txt', { format: 'stream' })).text() === 'zwei')
  await s.files.write('streamed', new Response('from a stream').body); check('a stream can be written', await s.files.read('streamed') === 'from a stream')
  check('makeDir, once', await s.files.makeDir('d1/d2') && !await s.files.makeDir('d1/d2'))
  await s.files.write('d1/d2/x', 'hi\n'); const ls = await s.files.list('d1', { depth: 2 })
  check('list, with a depth', ls.map(x => x.path).join() === '/home/user/d1/d2,/home/user/d1/d2/x' && ls[0].type === FileType.DIR && ls[1].size === 3, ls)
  check('getInfo, exists and rename', (await s.files.getInfo('d1/d2/x')).owner === 'user' && (await s.files.rename('d1/d2/x', 'd3/y')).path === '/home/user/d3/y' && await s.files.exists('d3/y') && !await s.files.exists('d1/d2/x'))
  await s.files.remove('d1'); check('remove', !await s.files.exists('d1') && await raised(NotFoundError, () => s.files.read('d1/d2/x')))
  check('a folder is not a file', await raised(InvalidArgumentError, () => s.files.read('/tmp')))

  // Ports.
  const node = (await s.commands.run('command -v node || true')).stdout !== ''
  if (node) {
    await s.files.write('/tmp/web.js', "require('http').createServer((q, r) => { let n = 0; q.on('data', d => n += d.length); q.on('end', () => r.end(q.url + ' ' + n)) }).listen(8080)")
    await s.commands.run('node /tmp/web.js', { background: true, timeoutMs: 0 })
    let a; for (let k = 0; k < 100 && (a = await fetchPort(s.getHost(8080)))[0] !== 200; k++) await sleep(50)
    check('getHost reaches a port: ' + s.getHost(8080), a[1] === '/a?b 0' && (await fetchPort(s.getHost(8080), 'x'.repeat(1_000_000)))[1] === '/a?b 1000000', a)
  } else console.log('skip  getHost: the disk has no node')

  // Pause, forks, snapshots.
  await s.files.write('who', 'parent')
  check('pause, once', await s.pause() && !await s.pause() && (await s.getInfo()).state === 'paused' && !await s.isRunning())
  const again = await Sandbox.connect(s.sandboxId, { timeoutMs: 200_000 }); check('connect resumes', await again.isRunning() && await s.files.read('who') === 'parent')
  const forks = await s.fork({ count: 4, timeoutMs: 60_000 })
  await Promise.all(forks.map((f, k) => f.files.write('who', String(k))))
  check('fork makes 4, each on its own', (await Promise.all(forks.map(f => f.files.read('who')))).join() === '0,1,2,3' && await s.files.read('who') === 'parent')
  await Promise.all(forks.map(f => f.kill()))
  const snap = await s.createSnapshot({ name: 'warm' }), old = await Sandbox.create(snap.snapshotId)
  check('a snapshot is a template', await old.files.read('who') === 'parent' && (await Sandbox.listSnapshots().nextItems()).map(x => x.snapshotId).join() === 'warm'); await old.kill()
  check('deleteSnapshot, once', await Sandbox.deleteSnapshot('warm') && !await Sandbox.deleteSnapshot('warm'))

  // What agents expect to find.
  const agent = (await s.commands.run('command -v bash && command -v python3 && command -v git && command -v node && command -v sudo || true')).stdout.split('\n').length === 6
  const code = load('@e2b/code-interpreter')
  if (!agent) console.log('skip  bash, python3, git, node, sudo and run_code: the disk is not from `guest/disk.sh agent`')
  else {
    r = await s.commands.run('a=(1 2 3); [[ ${#a[@]} == 3 ]] && echo ${a[-1]} && cat <(echo sub)'); check('bash\'s own syntax', r.stdout === '3\nsub\n', r)
    r = await s.commands.run('sudo id -u && git init -q r && cd r && git config user.email fixture-invalid && git config user.name a && echo 1 > f && git add f && git commit -qm one && git log --format=%s'); check('sudo and git', r.stdout === '0\none\n', r)
    await s.files.write('app.py', 'import json, sys\nprint(json.dumps({"v": sys.version_info[0]}))'); r = await s.commands.run('python3 app.py'); check('python3', r.stdout === '{"v": 3}\n', r)
    r = await s.commands.run('python3 -m venv v && v/bin/python -c "print(1)" && pip --version'); check('venv and pip', r.stdout.startsWith('1\npip '), r)
    check('without the template, code-interpreter says what is missing', (await raised(SandboxError, () => code.Sandbox.create()))?.message.includes("template 'code-interpreter-v1' not found"))
    // What examples/code_interpreter.py does.
    const box = await Sandbox.create()
    await box.files.write('/usr/local/lib/run_code.py', readFileSync('guest/run_code.py', 'utf8'), { user: 'root' })
    await box.commands.run('python3 /usr/local/lib/run_code.py', { background: true, timeoutMs: 0 })
    await box.commands.run('until curl -sf http://127.0.0.1:49999/health; do sleep 0.1; done'); await box.createSnapshot({ name: 'code-interpreter-v1' }); await box.kill()
    // E2B's cookbook, examples/hello-world-js, and the README.
    const sbx = await code.Sandbox.create()
    let x = await sbx.runCode('print("hello world")'); check('the cookbook\'s hello-world', x.logs.stdout.join('') === 'hello world\n' && (await sbx.files.list('/')).some(f => f.name === 'etc'), x)
    x = await sbx.runCode('x = 1; x += 1; x'); check('runCode: the README\'s example', x.text === '2', x)
    x = await sbx.runCode('x + 40'); check('runCode keeps variables', x.text === '42', x)
    x = await sbx.runCode('import sys\nprint("no", file=sys.stderr)\n1/0'); check('runCode reports errors', x.error?.name === 'ZeroDivisionError' && x.error.traceback.includes('line 3') && x.logs.stderr.join('') === 'no\n', x)
    const got = []; x = await sbx.runCode('import time\nfor i in range(3):\n  print(i); time.sleep(0.2)', { onStdout: m => { got.push([m.line, Date.now()]) } })
    check('runCode streams', got.map(g => g[0]).join('') === '0\n1\n2\n' && got.at(-1)[1] - got[0][1] > 300, got)
    x = await sbx.runCode('!echo shell $K', { envs: { K: 'v' } }); check('runCode with envs and a line for the shell', x.logs.stdout.join('') === 'shell v\n', x)
    const c = await sbx.createCodeContext({ cwd: '/tmp' })
    x = await sbx.runCode('import os; os.getcwd(), "x" in globals()', { context: c }); check('code contexts are apart', x.text === "('/tmp', False)" && (await sbx.listCodeContexts()).length === 2, x)
    await sbx.runCode('y = 1', { context: c }); await sbx.restartCodeContext(c); x = await sbx.runCode('y', { context: c }); check('and can be restarted and removed', x.error?.name === 'NameError' && await sbx.removeCodeContext(c) === undefined && (await sbx.listCodeContexts()).length === 1, x)
    check('runCode in another language is refused', (await raised(SandboxError, () => sbx.runCode('1', { language: 'js' })))?.message.includes('Python only'))
    await sbx.runCode('z = 7'); const [f] = await sbx.fork({ count: 1 }); x = await code.Sandbox.connect(f.sandboxId).then(f => f.runCode('z')); check('a fork has the variables', x.text === '7', x)
    await f.kill(); await sbx.kill()
  }

  // What is not there says so.
  const no = { lifecycle: () => Sandbox.create({ lifecycle: { onTimeout: 'pause' } }), network: () => Sandbox.create({ network: { denyOut: ['1.1.1.1'] } }), mcp: () => Sandbox.create({ mcp: { exa: { apiKey: 'x' } } }),
    getMetrics: () => s.getMetrics(), pty: () => s.pty.create({ cols: 80, rows: 24, onData() {} }), watchDir: () => s.files.watchDir('/tmp', () => {}), 'another template': () => Sandbox.create('no-such-template') }
  for (const [k, f] of Object.entries(no)) { e = await raised(Error, f); check(`refused: ${k}: ${e?.message.slice(0, 110)}`, e) }
  check('the wrong key opens nothing', await raised(AuthenticationError, () => Sandbox.create({ apiKey: 'e2b_' + '0'.repeat(40) })))
  check('kill ends a sandbox, once', await s.kill() && !await s.kill() && !await s.isRunning() && await raised(NotFoundError, () => s.getInfo()))
} catch (e) { console.log(e); bad = 1 } finally { await end() }
