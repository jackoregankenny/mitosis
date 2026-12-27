// Uses `mitosis firecracker` through firecracker-go-sdk. Run by tests/clients.py.
//
//	gosdk KERNEL ROOT_DISK FOLDER     with `firecracker` in PATH
package main

import (
	"bufio"
	"bytes"
	"context"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"strings"
	"sync"
	"time"

	fc "github.com/firecracker-microvm/firecracker-go-sdk"
	"github.com/firecracker-microvm/firecracker-go-sdk/client/models"
	"github.com/firecracker-microvm/firecracker-go-sdk/vsock"
	"github.com/sirupsen/logrus"
)

var failed bool
var kernel, disk, dir string
var ctx = context.Background()

func check(what string, ok bool, seen ...any) {
	if ok {
		fmt.Println("ok   ", what)
	} else {
		failed = true
		s := fmt.Sprint(seen...)
		if len(s) > 1500 {
			s = s[len(s)-1500:]
		}
		fmt.Println("FAIL ", what, s)
	}
}

// What Mitosis lacks: the call has to fail, and to say so.
func refused(what, words string, err error) {
	check("refused: "+what, err != nil && strings.Contains(err.Error(), words), err)
	if err != nil {
		fmt.Println("        ", err)
	}
}

type console struct {
	sync.Mutex
	text []byte
	in   io.WriteCloser
	n    int
}

func (c *console) Write(b []byte) (int, error) {
	c.Lock()
	defer c.Unlock()
	c.text = append(c.text, b...)
	return len(b), nil
}
func (c *console) since(n int) string { c.Lock(); defer c.Unlock(); return string(c.text[n:]) }
func (c *console) len() int           { c.Lock(); defer c.Unlock(); return len(c.text) }
func (c *console) wait(s string, from int, limit time.Duration) bool {
	for end := time.Now().Add(limit); time.Now().Before(end); time.Sleep(5 * time.Millisecond) {
		if strings.Contains(c.since(from), s) {
			return true
		}
	}
	return false
}

// Runs a command in the guest's shell, and returns what it printed.
func (c *console) run(command string) string {
	c.n++
	from, mark := c.len(), fmt.Sprintf("end-%d-", c.n)
	fmt.Fprintf(c.in, "%s; echo en''%s\n", command, mark[2:])
	c.wait(mark, from, time.Minute)
	return c.since(from)
}

func machine(name string, cfg fc.Config, opts ...fc.Opt) (*fc.Machine, *console, error) {
	c := &console{}
	r, w, _ := os.Pipe()
	c.in = w
	cfg.SocketPath = dir + "/" + name + ".sock"
	cfg.VMID = name
	cfg.ForwardSignals = []os.Signal{}
	l := logrus.New()
	l.SetOutput(io.Discard)
	cmd := fc.VMCommandBuilder{}.WithSocketPath(cfg.SocketPath).AddArgs("--id", name).WithStdin(r).WithStdout(c).WithStderr(c).Build(ctx)
	m, err := fc.NewMachine(ctx, cfg, append([]fc.Opt{fc.WithProcessRunner(cmd), fc.WithLogger(logrus.NewEntry(l))}, opts...)...)
	if err == nil {
		err = m.Start(ctx)
	}
	r.Close()
	return m, c, err
}

func config() fc.Config {
	return fc.Config{
		KernelImagePath: kernel,
		KernelArgs:      "console=ttyS0 quiet reboot=k panic=1 pci=off init=/bin/sh",
		Drives:          fc.NewDrivesBuilder(disk).Build(),
		MachineCfg:      models.MachineConfiguration{VcpuCount: fc.Int64(1), MemSizeMib: fc.Int64(256), Smt: fc.Bool(false)},
	}
}

func echo(path string) error {
	// The SDK does not use its own WithRetryTimeout: without this end it tries for ever.
	limit, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	c, err := vsock.DialContext(limit, path, 52)
	if err != nil {
		return err
	}
	defer c.Close()
	c.SetDeadline(time.Now().Add(20 * time.Second))
	sent := bytes.Repeat([]byte("0123456789abcdef"), 100_000)
	go c.Write(sent)
	got := make([]byte, len(sent))
	if _, err = io.ReadFull(c, got); err == nil && !bytes.Equal(sent, got) {
		err = fmt.Errorf("other bytes came back")
	}
	return err
}

func main() {
	kernel, disk, dir = os.Args[1], os.Args[2], os.Args[3]
	log := &console{}
	cfg := config()
	cfg.LogFifo, cfg.MetricsFifo, cfg.LogLevel, cfg.FifoLogWriter = dir+"/log.fifo", dir+"/metrics.fifo", "Debug", log
	cfg.VsockDevices = []fc.VsockDevice{{ID: "root", Path: dir + "/go.vsock", CID: 3}}
	// Use a normal TAP name and a guest-selected subnet.
	cfg.NetworkInterfaces = fc.NetworkInterfaces{{StaticConfiguration: &fc.StaticNetworkConfiguration{HostDevName: "tap0", IPConfiguration: &fc.IPConfiguration{
		IPAddr: net.IPNet{IP: net.IPv4(192, 168, 77, 91), Mask: net.CIDRMask(24, 32)}, Gateway: net.IPv4(192, 168, 77, 1), Nameservers: []string{"10.0.2.3"}, IfName: "eth0"}}}}
	m, c, err := machine("go-a", cfg)
	check("NewMachine and Start: binary, logger, metrics, kernel, drive, network, vsock", err == nil, err, c.since(0))
	if err != nil {
		os.Exit(1)
	}
	check("the console answers on stdin and stdout", c.wait("# ", 0, 30*time.Second), c.since(0))
	c.run("mount -t proc proc /proc; mount -t sysfs sysfs /sys; mount -t tmpfs tmpfs /tmp")
	out := c.run("mount | grep ' / '; cat /proc/cmdline")
	check("the root drive is mounted, with the SDK's kernel arguments", strings.Contains(out, "ext4 (rw") && strings.Contains(out, "root=/dev/vda rw"), out)
	v, err := m.GetFirecrackerVersion(ctx)
	check("GetFirecrackerVersion: "+v, err == nil && v != "", err)
	i, err := m.DescribeInstanceInfo(ctx)
	check("DescribeInstanceInfo", err == nil && *i.State == "Running" && *i.ID == "go-a", err)
	check("the log arrives through the SDK's FIFO", log.wait("The API server received", 0, 5*time.Second), log.since(0))
	out = c.run("echo nameserver 10.0.2.3 > /etc/resolv.conf; wget -qO- http://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/aarch64/latest-releases.yaml | head -c 300")
	check("the guest has the SDK's static address and reaches the internet", strings.Contains(out, "alpine"), out)
	c.run("mine=remembered; echo kept > /root/mark; socat VSOCK-LISTEN:52,fork,reuseaddr EXEC:cat & sleep 0.3; sync")
	err = echo(dir + "/go.vsock")
	check("vsock.Dial: 1.6 MB there and back", err == nil, err)

	c.run("(i=0; while :; do echo tick; sleep 0.05; done) & true")
	err = m.PauseVM(ctx)
	time.Sleep(200 * time.Millisecond)
	n := c.len()
	time.Sleep(400 * time.Millisecond)
	check("PauseVM stops the guest", err == nil && c.len() == n, err)
	err = m.CreateSnapshot(ctx, dir+"/mem", dir+"/state")
	check("CreateSnapshot", err == nil, err)
	err = m.ResumeVM(ctx)
	check("ResumeVM carries on", err == nil && c.wait("tick", n, 5*time.Second), err)
	refused("CreateBalloon after boot", "after starting the microVM", m.CreateBalloon(ctx, 10, true, 1))
	check("UpdateGuestDrive", m.UpdateGuestDrive(ctx, "root_drive", disk) == nil, "")
	check("SetMetadata", m.SetMetadata(ctx, map[string]string{"a": "b"}) == nil, "")
	check("UpdateGuestNetworkInterfaceRateLimit", m.UpdateGuestNetworkInterfaceRateLimit(ctx, "1", fc.RateLimiterSet{}) == nil, "")
	err = m.Shutdown(ctx)
	check("Shutdown ends the process", err == nil && m.Wait(ctx) != nil, err)

	// A snapshot has the paths of the drive and the vsock in it, and this SDK cannot change them: the original has to be gone.
	// Its socket file stays, and Firecracker, like Mitosis, does not take over a file that is there. Who loads a snapshot deletes it.
	for _, b := range []struct {
		name string
		opt  fc.Opt
	}{{"WithSnapshot", fc.WithSnapshot(dir+"/mem", dir+"/state")}, {"WithSnapshot and WithMemoryBackend", fc.WithSnapshot("", dir+"/state", fc.WithMemoryBackend("File", dir+"/mem"))}} {
		os.Remove(dir + "/go.vsock")
		began := time.Now()
		m, c, err := machine("go-b", fc.Config{}, b.opt)
		took := time.Since(began)
		check(fmt.Sprintf("%s: loaded, process included, in %d ms", b.name, took.Milliseconds()), err == nil, err, c.since(0))
		if err != nil {
			continue
		}
		time.Sleep(200 * time.Millisecond)
		check("it is paused until ResumeVM", c.len() == 0 && m.ResumeVM(ctx) == nil && c.wait("tick", 0, 5*time.Second), c.since(0))
		err = echo(dir + "/go.vsock")
		check("its vsock listener still serves: 1.6 MB there and back", err == nil, err)
		out = c.run("kill %% 2>/dev/null; echo $mine; cat /root/mark")
		check("memory and drive are those of the original", strings.Contains(out, "remembered") && strings.Contains(out, "kept"), out)
		fmt.Fprint(c.in, "reboot -f\n")
		end, cancel := context.WithTimeout(ctx, 20*time.Second)
		err = m.Wait(end)
		cancel()
		check("Wait returns without an error when the guest reboots", err == nil, err)
	}

	// The SDK's own way of starting the binary: no command given, "firecracker" in PATH.
	cfg = config()
	cfg.SocketPath, cfg.ForwardSignals = dir+"/default.sock", []os.Signal{}
	null, _ := os.Open(os.DevNull)
	stdin := os.Stdin
	os.Stdin = null
	q := logrus.New()
	q.SetOutput(io.Discard)
	m, err = fc.NewMachine(ctx, cfg, fc.WithLogger(logrus.NewEntry(q)))
	if err == nil {
		err = m.Start(ctx)
	}
	os.Stdin = stdin
	check("the SDK's default command, with --no-seccomp", err == nil, err)
	if err == nil {
		pid, _ := m.PID()
		args, _ := exec.Command("ps", "-o", "args=", "-p", fmt.Sprint(pid)).Output()
		r := bufio.NewReader(bytes.NewReader(args))
		line, _ := r.ReadString('\n')
		check("it runs "+strings.Join(strings.Fields(line)[1:2], ""), strings.Contains(line, "mitosis firecracker"), line)
		m.StopVMM()
	}

	// What does not work.
	try := func(what, words string, change func(*fc.Config)) {
		cfg := config()
		change(&cfg)
		m, _, err := machine("go-c", cfg)
		if words == "" && (what == "two vCPUs" || what == "dirty page tracking" || what == "a TAP device" || what == "a rate limiter on a drive") {
			check(what, err == nil, err)
		} else {
			refused(what, words, err)
		}
		if m != nil {
			m.StopVMM()
		}
	}
	try("a TAP device", "", func(c *fc.Config) {
		c.NetworkInterfaces = fc.NetworkInterfaces{{StaticConfiguration: &fc.StaticNetworkConfiguration{HostDevName: "tap0", MacAddress: "06:00:AC:10:00:02"}}}
	})
	try("two vCPUs", "", func(c *fc.Config) { c.MachineCfg.VcpuCount = fc.Int64(2) })
	try("SMT", "multithreading is not supported on aarch64", func(c *fc.Config) { c.MachineCfg.Smt = fc.Bool(true) })
	try("dirty page tracking", "", func(c *fc.Config) { c.MachineCfg.TrackDirtyPages = fc.Bool(true) })
	try("a rate limiter on a drive", "", func(c *fc.Config) {
		c.Drives[0].RateLimiter = &models.RateLimiter{Bandwidth: &models.TokenBucket{Size: fc.Int64(1), RefillTime: fc.Int64(1)}}
	})
	try("a network namespace", "macOS has no network namespaces", func(c *fc.Config) { c.NetNS = "/var/run/netns/x" })
	try("CNI", "", func(c *fc.Config) {
		c.NetworkInterfaces = fc.NetworkInterfaces{{CNIConfiguration: &fc.CNIConfiguration{NetworkName: "fcnet", IfName: "veth0"}}}
	})
	cfg = config()
	cfg.JailerCfg = &fc.JailerConfig{GID: fc.Int(os.Getgid()), UID: fc.Int(os.Getuid()), ID: "j", NumaNode: fc.Int(0), ExecFile: "/usr/bin/true", ChrootBaseDir: dir + "/jail",
		ChrootStrategy: fc.NewNaiveChrootStrategy(kernel), Stdout: io.Discard, Stderr: io.Discard}
	cfg.ForwardSignals = []os.Signal{}
	m, err = fc.NewMachine(ctx, cfg, fc.WithLogger(logrus.NewEntry(q)))
	if err == nil {
		err = m.Start(ctx)
	}
	refused("the jailer", "jailer", err)
	if failed {
		os.Exit(1)
	}
}
