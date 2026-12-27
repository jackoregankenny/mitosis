package main

import (
	"context"
	"fmt"
	fc "github.com/firecracker-microvm/firecracker-go-sdk"
	"github.com/firecracker-microvm/firecracker-go-sdk/client/models"
	"os"
	"time"
)

func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	cfg := fc.Config{SocketPath: "sdk.sock", KernelImagePath: "kernel", KernelArgs: "console=ttyS0 reboot=k panic=1 init=/init autostop", Drives: []models.Drive{{DriveID: fc.String("root"), PathOnHost: fc.String("root"), IsRootDevice: fc.Bool(true), IsReadOnly: fc.Bool(false)}}, MachineCfg: models.MachineConfiguration{VcpuCount: fc.Int64(1), MemSizeMib: fc.Int64(256), Smt: fc.Bool(false)}}
	cmd := fc.VMCommandBuilder{}.WithBin(os.Args[1]).WithSocketPath(cfg.SocketPath).WithStdout(os.Stdout).WithStderr(os.Stderr).Build(ctx)
	m, e := fc.NewMachine(ctx, cfg, fc.WithProcessRunner(cmd))
	if e == nil {
		e = m.Start(ctx)
	}
	if e == nil {
		e = m.Wait(ctx)
	}
	if e != nil {
		fmt.Println(e)
		os.Exit(1)
	}
}
