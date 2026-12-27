// Uses `mitosis firecracker` through the npm package node-firecracker, which talks to a process that is already there.
//   nodefc.mjs PACKAGE FIRECRACKER KERNEL ROOT_DISK FOLDER
import { spawn } from 'node:child_process'
import { connect } from 'node:net'
import { existsSync, rmSync } from 'node:fs'
const [pkg, bin, kernel, disk, dir] = process.argv.slice(2)
const { FirecrackerClient, FirecrackerApiError } = await import(pkg)
let bad = 0
const check = (what, ok, seen = '') => { console.log(ok ? 'ok   ' : 'FAIL ', what, ok ? '' : seen); if (!ok) bad = 1 }
const good = async (what, p) => { try { const r = await p; check(what, true); return r } catch (e) { check(what, false, String(e)) } }
const refused = async (what, words, p) => {
  try { await p; check('refused: ' + what, false, 'it was accepted') } catch (e) { check('refused: ' + what, e instanceof FirecrackerApiError && e.statusCode === 400 && e.faultMessage.includes(words), String(e)) }
}
const sleep = ms => new Promise(r => setTimeout(r, ms))
const started = []
async function begin(name) {
  const path = `${dir}/${name}.sock`, p = spawn(bin, ['--api-sock', path, '--id', name], { stdio: ['pipe', 'pipe', 'inherit'] })
  const vm = { p, text: '', client: new FirecrackerClient({ socketPath: path }), gone: new Promise(r => p.on('exit', r)) }
  p.stdout.on('data', d => { vm.text += d }); started.push(p)
  while (!existsSync(path)) await sleep(5)
  return vm
}
const until = async f => { for (let i = 0; i < 2000; i++) { if (f()) return true; await sleep(10) } return false }
// A guest program listens on vsock port 53 and gives each caller a shell.
const once = (uds, command) => new Promise(r => {
  let got = ''; const s = connect(uds, () => s.write('CONNECT 53\n'))
  s.on('data', d => { if (!got && String(d).startsWith('OK ')) s.write(command + '; exit\n'); got += d }).on('error', () => r('')).on('close', () => r(got.replace(/^OK \d+\n/, '')))
})
const ask = async (uds, command) => { for (let i = 0; i < 400; i++) { const r = await once(uds, command); if (r) return r; await sleep(50) } return '' }
try {
  const uds = `${dir}/node.vsock`, a = await begin('node-a'), c = a.client
  check('getVersion', (await c.getVersion()).firecracker_version === '1.19.0')
  await good('logger.set', c.logger.set({ log_path: `${dir}/node.log`, level: 'Info', show_level: true }))
  await good('metrics.set', c.metrics.set({ metrics_path: `${dir}/node.metrics` }))
  await good('machineConfig.set', c.machineConfig.set({ vcpu_count: 1, mem_size_mib: 128 }))
  await good('machineConfig.update', c.machineConfig.update({ mem_size_mib: 256 }))
  await good('bootSource.set', c.bootSource.set({ kernel_image_path: kernel, boot_args: 'console=ttyS0 reboot=k panic=1 pci=off init=/root/serve' }))
  await good('drive.set', c.drive('rootfs').set({ drive_id: 'rootfs', is_root_device: true, path_on_host: disk }))
  await good('networkInterface.set, with Mitosis\' network', c.networkInterface('eth0').set({ iface_id: 'eth0', host_dev_name: 'tap0' }))
  await good('vsock.set', c.vsock.set({ guest_cid: 3, uds_path: uds }))
  await good("action('InstanceStart')", c.action('InstanceStart'))
  check('getInstanceInfo says Running', (await c.getInstanceInfo()).state === 'Running')
  check('the console prints on the process\'s output', await until(() => a.text.includes('ready')), a.text.slice(-500))
  let out = await ask(uds, 'echo here > /tmp/mark; echo kept > /root/mark; sync; cat /tmp/mark')
  check('a guest shell answers over vsock', out === 'here\n', out)
  check('vmConfig.get', (await c.vmConfig.get()).drives[0].drive_id === 'rootfs')
  await good("vm.update('Paused')", c.vm.update('Paused'))
  await good('snapshot.create', c.snapshot.create({ snapshot_path: `${dir}/node.state`, mem_file_path: `${dir}/node.mem` }))
  await good("vm.update('Resumed')", c.vm.update('Resumed'))
  check('it goes on', await ask(uds, 'cat /tmp/mark') === 'here\n')
  await refused('balloon.get', 'No balloon', c.balloon.get())
  await good('mmds.set', c.mmds.set({ a: 1 }))
  await good('drive.update', c.drive('rootfs').update({ drive_id: 'rootfs', path_on_host: disk }))
  await good("action('SendCtrlAltDel')", c.action('SendCtrlAltDel'))
  a.p.kill('SIGKILL'); await a.gone
  rmSync(uds) // Firecracker, like Mitosis, does not take over a socket file that is there.
  const b = await begin('node-b')
  await good('a TAP device', (await begin('node-c')).client.networkInterface('eth0').set({ iface_id: 'eth0', host_dev_name: 'tap0' }))
  await good('snapshot.load, resumed', b.client.snapshot.load({ snapshot_path: `${dir}/node.state`, mem_backend: { backend_type: 'File', backend_path: `${dir}/node.mem` }, resume_vm: true }))
  out = await ask(uds, 'cat /tmp/mark /root/mark'); check('with its memory, drive and vsock listener', out === 'here\nkept\n', out)
} catch (e) { console.log(e); bad = 1 } finally { for (const p of started) p.kill('SIGKILL') }
process.exit(bad)
