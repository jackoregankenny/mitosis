// Added to a copy of github.com/vishvananda/netlink: the names that firecracker-go-sdk uses and that exist for Linux only.
// Every call fails.

//go:build !linux

package netlink

const (
	TUNTAP_MODE_TAP  TuntapMode = 2
	TUNTAP_VNET_HDR  TuntapFlag = 0x4000
	TUNTAP_ONE_QUEUE TuntapFlag = 0x2000
)

type U32 struct {
	FilterAttrs
	RedirIndex int
	Actions    []Action
}

func (f *U32) Attrs() *FilterAttrs { return &f.FilterAttrs }
func (f *U32) Type() string        { return "u32" }

func FilterAdd(Filter) error                    { return ErrNotImplemented }
func FilterList(Link, uint32) ([]Filter, error) { return nil, ErrNotImplemented }
func QdiscAdd(Qdisc) error                      { return ErrNotImplemented }
func QdiscDel(Qdisc) error                      { return ErrNotImplemented }
func QdiscList(Link) ([]Qdisc, error)           { return nil, ErrNotImplemented }
