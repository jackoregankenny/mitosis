// Added to a copy of golang.org/x/sys/unix: names that exist for Linux only, for code that compiles and is not used here.
// macOS has a Mount of its own with other parameters. setup-go.sh gives that one another name.

//go:build !linux

package unix

const (
	ETH_P_ALL    = 0x3
	TUNSETOWNER  = 0x400454cc
	TUNSETGROUP  = 0x400454ce
	CLONE_NEWNET = 0x40000000
	MS_BIND      = 0x1000
	MNT_DETACH   = 0x2
)

func Unshare(int) error                               { return ENOSYS }
func Mount(_, _, _ string, _ uintptr, _ string) error { return ENOSYS }
