package main

import (
	"fmt"
	"golang.org/x/sys/unix"
	"os"
	"time"
)

func check(e error) {
	if e != nil {
		panic(e)
	}
}
func main() {
	time.AfterFunc(5*time.Second, func() { os.Exit(2) })
	fd, e := unix.Socket(unix.AF_VSOCK, unix.SOCK_STREAM, 0)
	check(e)
	if os.Args[1] == "listen" {
		check(unix.Bind(fd, &unix.SockaddrVM{CID: 0xffffffff, Port: 5500}))
		check(unix.Listen(fd, 1))
		fmt.Println("LISTEN")
		fd, _, e = unix.Accept(fd)
		check(e)
	} else {
		check(unix.Connect(fd, &unix.SockaddrVM{CID: 2, Port: 5501}))
	}
	_, e = unix.Write(fd, []byte("guest\n"))
	check(e)
	b := make([]byte, 32)
	n, e := unix.Read(fd, b)
	check(e)
	fmt.Print(string(b[:n]))
}
