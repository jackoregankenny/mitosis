// Added to a copy of github.com/containernetworking/plugins/pkg/ns, which has files for Linux only, so that
// firecracker-go-sdk compiles on macOS. The SDK itself is not changed. There are no network namespaces here: every use fails.

//go:build !linux

package ns

import "errors"

var errNone = errors.New("macOS has no network namespaces")

type NetNS interface {
	Do(toRun func(NetNS) error) error
	Set() error
	Path() string
	Fd() uintptr
	Close() error
}

type NSPathNotExistErr struct{ msg string }

func (e NSPathNotExistErr) Error() string { return e.msg }

type NSPathNotNSErr struct{ msg string }

func (e NSPathNotNSErr) Error() string { return e.msg }

func IsNSorErr(string) error                        { return errNone }
func GetNS(string) (NetNS, error)                   { return nil, errNone }
func GetCurrentNS() (NetNS, error)                  { return nil, errNone }
func WithNetNSPath(string, func(NetNS) error) error { return errNone }
