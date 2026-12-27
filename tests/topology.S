.text
.global _start
_start:
 sub $128,%rsp
 mov $1,%r8d
 mov $1,%r8d
loop_cpu:
 mov %r8,(%rsp)
 mov $203,%eax
 xor %edi,%edi
 mov $8,%esi
 mov %rsp,%rdx
 syscall
 test %rax,%rax
 jnz done
 lea leaves(%rip),%r9
 mov $6,%r10d
read_leaf:
 mov (%r9),%eax
 mov 4(%r9),%ecx
 cpuid
 mov %eax,(%rsp)
 mov %ebx,4(%rsp)
 mov %ecx,8(%rsp)
 mov %edx,12(%rsp)
 mov $1,%eax
 mov $1,%edi
 mov %rsp,%rsi
 mov $16,%edx
 syscall
 add $8,%r9
 dec %r10d
 jnz read_leaf
 shl $1,%r8
 jnz loop_cpu
done:
 mov $60,%eax
 xor %edi,%edi
 syscall
leaves:
.long 1,0,11,0,11,1,11,2,0x80000008,0,0x8000001e,0
