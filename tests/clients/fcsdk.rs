// Uses `mitosis firecracker` through the Rust crate fc-sdk. Run by tests/clients.py.
//   fcsdk FIRECRACKER KERNEL ROOT_DISK FOLDER
use fc_sdk::{restore, types::*, FirecrackerProcessBuilder};
use serde_json::json;
use std::io::{BufRead, BufReader, Read, Write};
use std::os::unix::net::UnixStream;
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::time::Duration;

static BAD: AtomicBool = AtomicBool::new(false);
fn check(what: &str, ok: bool, seen: &str) {
    println!("{} {what} {}", if ok { "ok   " } else { "FAIL " }, if ok { "" } else { seen });
    if !ok { BAD.store(true, Relaxed) }
}
fn good<T, E: std::fmt::Debug>(what: &str, r: Result<T, E>) -> Option<T> {
    check(what, r.is_ok(), &r.as_ref().err().map(|e| format!("{e:?}")).unwrap_or_default());
    r.ok()
}
fn refused<T, E: std::fmt::Debug>(what: &str, words: &str, r: Result<T, E>) {
    let said = r.err().map(|e| format!("{e:?}")).unwrap_or_default();
    check(&format!("refused: {what}"), said.contains(words), &said);
}
// A guest program listens on vsock port 53 and gives each caller a shell.
fn ask(uds: &str, command: &str) -> std::io::Result<String> {
    for _ in 0..400 {
        if let Ok(mut s) = UnixStream::connect(uds) {
            s.set_read_timeout(Some(Duration::from_secs(20)))?;
            s.write_all(b"CONNECT 53\n")?;
            let (mut r, mut line, mut out) = (BufReader::new(s.try_clone()?), String::new(), String::new());
            r.read_line(&mut line)?;
            if line.starts_with("OK ") {
                s.write_all(format!("{command}; exit\n").as_bytes())?;
                r.read_to_string(&mut out)?;
                return Ok(out);
            }
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    Err(std::io::Error::other("the guest does not answer"))
}
// The types come from Firecracker's own API description, so this is how its JSON is written down.
fn of<T: serde::de::DeserializeOwned>(v: serde_json::Value) -> T { serde_json::from_value(v).unwrap() }

#[tokio::main(flavor = "current_thread")]
async fn main() {
    let a: Vec<String> = std::env::args().collect();
    let (bin, kernel, disk, dir) = (&a[1], &a[2], &a[3], &a[4]);
    let uds = format!("{dir}/rust.vsock");
    let (state, memory) = (format!("{dir}/rust.state"), format!("{dir}/rust.mem"));
    let start = |name: &str| FirecrackerProcessBuilder::new(bin, format!("{dir}/{name}.sock")).id(name).no_seccomp(true)
        .log_path(format!("{dir}/{name}.log")).log_level("Info").show_level(true).metrics_path(format!("{dir}/{name}.metrics"));

    let Some(p) = good("the SDK starts the binary with its log and metrics options", start("rust-a").spawn().await) else { std::process::exit(1) };
    let vm = p.vm_builder()
        .boot_source(of(json!({"kernel_image_path": kernel, "boot_args": "console=ttyS0 quiet reboot=k panic=1 init=/root/serve"})))
        .machine_config(of(json!({"vcpu_count": 1, "mem_size_mib": 256})))
        .root_drive(of(json!({"drive_id": "rootfs", "path_on_host": disk, "is_root_device": true, "is_read_only": false})))
        .vsock(of(json!({"guest_cid": 3, "uds_path": uds})))
        .start().await;
    let Some(vm) = good("VmBuilder boots it: kernel, drive, vsock", vm) else { std::process::exit(1) };
    let out = ask(&uds, "mount | grep ' / '; echo kept > /root/mark; echo here > /tmp/mark; sync").unwrap_or_default();
    check("a guest shell answers over vsock", out.contains("ext4 (rw"), &out);
    good("describe", vm.describe().await);
    good("version", vm.version().await);
    good("machine_configuration", vm.machine_configuration().await);
    let config = good("config, which reads all of GET /vm/config", vm.config().await);
    good("flush_metrics", vm.flush_metrics().await);
    good("pause", vm.pause().await);
    good("create_snapshot", vm.create_snapshot(&state, &memory).await);
    good("resume", vm.resume().await);
    check("it goes on", ask(&uds, "cat /tmp/mark").unwrap_or_default() == "here\n", "");
    good("create_diff_snapshot", { let _ = vm.pause().await; vm.create_diff_snapshot(&state, &memory).await });
    good("send_ctrl_alt_del", vm.send_ctrl_alt_del().await);
    refused("balloon_config", "No balloon", vm.balloon_config().await);
    // The SDK expects a map, but the uninitialized store returns JSON null.
    refused("get_mmds", "invalid type: null", vm.get_mmds().await);
    refused("update_drive", "different backend", vm.update_drive("rootfs", of(json!({"drive_id": "rootfs"}))).await);
    drop(p); // Ends the process.
    tokio::time::sleep(Duration::from_millis(300)).await;

    let _ = std::fs::remove_file(&uds); // Firecracker, like Mitosis, does not take over a socket file that is there.
    let p = start("rust-b").spawn().await.unwrap();
    let params: SnapshotLoadParams = of(json!({"snapshot_path": state, "mem_backend": {"backend_type": "File", "backend_path": memory}, "resume_vm": true}));
    let vm = good("restore from a snapshot, resumed", restore(format!("{dir}/rust-b.sock"), params).await);
    let out = ask(&uds, "cat /tmp/mark /root/mark").unwrap_or_default();
    check("with its memory, drive and vsock listener", vm.is_some() && out == "here\nkept\n", &out);
    drop(p);
    tokio::time::sleep(Duration::from_millis(300)).await;

    if let Some(config) = config {
        let _ = std::fs::remove_file(&uds);
        let p = start("rust-c").spawn().await.unwrap();
        good("VmBuilder::from_config boots an exported configuration", fc_sdk::VmBuilder::from_config(format!("{dir}/rust-c.sock"), config).start().await);
        check("it is a new machine", ask(&uds, "cat /tmp/mark || echo new").unwrap_or_default().ends_with("new\n"), "");
        drop(p);
    }
    refused("enable_pci", "ProcessExited", start("rust-d").enable_pci(true).socket_timeout(Duration::from_secs(1)).spawn().await);
    if BAD.load(Relaxed) { std::process::exit(1) }
}
