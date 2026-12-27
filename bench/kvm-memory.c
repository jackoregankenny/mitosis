// Does KVM on this host give a guest the memory it should, and how fast? A guest of a few instructions, and no Mitosis in here.
//   cc -O2 -static -o kvm-memory bench/kvm-memory.c      (ARM64 Linux, 4 KB pages)
//   ./kvm-memory cow SECONDS FILE [PAGES]   guests write to private mappings of a file, over and over; says STUCK when a store never ends
//   ./kvm-memory vmid SECONDS               thousands of machines come and go, while others live on
//   ./kvm-memory many SECONDS N             4 x N machines take turns
//   ./kvm-memory cost                       a pass over warm memory, and again after the host took one page away
//   ./kvm-memory turns SECONDS [PAGES]      warm machines take turns on one CPU
//   ./kvm-memory info
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <sched.h>
#include <time.h>
#include <sys/mman.h>
#include <sys/ioctl.h>
#include <sys/wait.h>
#include <sys/time.h>
#include <signal.h>
typedef uint64_t u64;
#define RAM 0x40000000ull
#define CODE 0
#define TABLE 0x1000
#define DATA 0x10000
#define CORE 0x6030000000100000ull
#define SYS 0x6030000000130000ull
#define die(s) do{perror(s);exit(2);}while(0)
// x0 data, x1 pages, x2 seed, x3 mmio, x4 generation already there
asm(".pushsection .rodata\n.balign 8\n.global g0\ng0:\n"
"1: mov x6,x0\n mov x7,#0\n add x11,x4,#1\n"
"2: add x8,x2,x7\n add x8,x8,x4,lsl #32\n add x12,x2,x7\n add x12,x12,x11,lsl #32\n mov x9,#0\n"
"3: ldr x5,[x6,x9]\n cmp x5,x8\n b.ne 9f\n str x12,[x6,x9]\n add x9,x9,#512\n cmp x9,#4096\n b.lo 3b\n"
" add x6,x6,#4096\n add x7,x7,#1\n cmp x7,x1\n b.lo 2b\n"
" mov x4,x11\n str x4,[x3]\n b 1b\n"
"9: str x5,[x3,#8]\n b 9b\n.global g1\ng1:\n.popsection");
extern char g0[],g1[];
static int kvm;
struct vm{int vm,cpu;char*run,*mem;size_t size;u64 pages,seed;size_t rs;};
static void set(int c,u64 id,u64 v){u64 r[2]={id,(u64)&v};if(ioctl(c,0x4010aeac,r))die("set");}
static u64 get(int c,u64 id){u64 v=0,r[2]={id,(u64)&v};if(ioctl(c,0x4010aeab,r))return ~0ull;return v;}
static void fill(char*m,u64 pages,u64 seed){
  memset(m,0,DATA);memcpy(m+CODE,g0,g1-g0);u64*t=(u64*)(m+TABLE);
  t[0]=0|1<<10|1<<2|1; t[1]=RAM|1<<10|3<<8|1;
  for(u64 p=0;p<pages;p++)for(int i=0;i<8;i++)*(u64*)(m+DATA+p*4096+i*512)=seed+p;
}
static struct vm mk(char*mem,u64 pages,u64 seed){
  struct vm v={0};v.mem=mem;v.pages=pages;v.seed=seed;v.size=DATA+pages*4096;
  v.vm=ioctl(kvm,0xae01,0);if(v.vm<0)die("vm");
  u64 s[4]={0,RAM,v.size,(u64)mem};if(ioctl(v.vm,0x4020ae46,s))die("mem");
  v.cpu=ioctl(v.vm,0xae41,0);if(v.cpu<0)die("vcpu");
  u64 in[4]={0};ioctl(v.vm,0x8020aeaf,in);in[0]|=1ull<<34;if(ioctl(v.cpu,0x4020aeae,in))die("init");
  v.rs=ioctl(kvm,0xae04,0);v.run=mmap(0,v.rs,3,1,v.cpu,0);if(v.run==MAP_FAILED)die("run");
  set(v.cpu,SYS|0xc510,0xff);set(v.cpu,SYS|0xc102,25|1<<8|1<<10|3<<12|1<<23|2ull<<32);
  set(v.cpu,SYS|0xc100,RAM+TABLE);set(v.cpu,SYS|0xc080,0x30d01805);
  set(v.cpu,CORE|0,RAM+DATA);set(v.cpu,CORE|2,pages);set(v.cpu,CORE|4,seed);set(v.cpu,CORE|6,0x9000000);set(v.cpu,CORE|8,0);
  set(v.cpu,CORE|64,RAM);set(v.cpu,CORE|66,0x3c5);return v;
}
static int rounds(struct vm*v,int n){ // 0 is good
  while(n--){int r;u64 was=0;int same=0;while((r=ioctl(v->cpu,0xae80,0))<0&&errno==EINTR){
      // The alarm, every two seconds. A guest that is only slow has moved on to another page by then.
      u64 is=get(v->cpu,CORE|64)^get(v->cpu,CORE|14)<<16^get(v->cpu,CORE|18)<<40^get(v->cpu,CORE|8)<<52;
      same=is==was?same+1:0;was=is;
      if(same==3||same==6){printf("STUCK for %d s at pc %llx page %llu offset %llu generation %llu\n",same*2,(long long)get(v->cpu,CORE|64),(long long)get(v->cpu,CORE|14),(long long)get(v->cpu,CORE|18),(long long)get(v->cpu,CORE|8));fflush(stdout);
        if(same==3){mprotect(v->mem,v->size,1);mprotect(v->mem,v->size,3);puts("took all pages away once");}else return 1;}}
    if(r<0)die("KVM_RUN");
    uint32_t why=*(uint32_t*)(v->run+8);u64 at=*(u64*)(v->run+32),x=*(u64*)(v->run+40);
    if(why!=6||at!=0x9000000){printf("BAD exit %u at %llx value %llx seed %llx page %llu gen %llu\n",why,(long long)at,(long long)x,(long long)v->seed,(long long)get(v->cpu,CORE|14),(long long)get(v->cpu,CORE|8));fflush(stdout);return 1;}
  }return 0;}
static void rm(struct vm*v){munmap(v->run,v->rs);close(v->cpu);close(v->vm);}
static void nothing(int s){(void)s;}
static void watch(void){struct sigaction a={0};a.sa_handler=nothing;sigaction(SIGALRM,&a,0);struct itimerval t={{2,0},{2,0}};setitimer(ITIMER_REAL,&t,0);}
static double now(){struct timespec t;clock_gettime(1,&t);return t.tv_sec+t.tv_nsec/1e9;}
int main(int c,char**a){
  kvm=open("/dev/kvm",O_RDWR|O_CLOEXEC);if(kvm<0)die("kvm");
  if(c<2)return 1; double t=now(),lim=c>2?atof(a[2]):10;
  if(!strcmp(a[1],"info")){char*m=mmap(0,DATA+4096,3,0x22,-1,0);fill(m,1,7);struct vm v=mk(m,1,7);
    printf("MMFR1 %llx MMFR2 %llx ISAR0 %llx CTR %llx rounds %d\n",(long long)get(v.cpu,SYS|0xc039),(long long)get(v.cpu,SYS|0xc03a),(long long)get(v.cpu,SYS|0xc030),(long long)get(v.cpu,0x60200000001100f1ull&0?0:SYS|0xd801),rounds(&v,3));return 0;}
  if(!strcmp(a[1],"vmid")){ // one VM lives on while many others come and go
    int procs=4,bad=0;for(int k=0;k<procs;k++)if(!fork()){watch();
      cpu_set_t s;CPU_ZERO(&s);CPU_SET(k,&s);if(!(k&1))sched_setaffinity(0,sizeof s,&s);
      u64 P=64;size_t z=DATA+P*4096;char*m=mmap(0,z,3,0x22,-1,0),*o=mmap(0,z,3,0x22,-1,0);
      fill(m,P,0x1000000ull*(k+1));struct vm keep=mk(m,P,0x1000000ull*(k+1));if(rounds(&keep,2))_exit(1);
      u64 n=0;while(now()-t<lim){n++;u64 seed=0x1000000ull*(k+1)+0x10000+n*256;fill(o,P,seed);struct vm v=mk(o,P,seed);
        if(rounds(&v,2)){printf("in new VM %llu of %d\n",(long long)n,k);_exit(1);}rm(&v);
        if(n%16==0&&rounds(&keep,1)){printf("in old VM after %llu of %d\n",(long long)n,k);_exit(1);}}
      printf("process %d: %llu VMs\n",k,(long long)n);fflush(stdout);_exit(0);}
    int st;while(wait(&st)>0)bad|=st;puts(bad?"FAIL":"ok");return !!bad;}
  if(!strcmp(a[1],"many")){ // a[3] VMs in each of 4 processes, all alive, taking turns
    int N=atoi(a[3]),bad=0;for(int k=0;k<4;k++)if(!fork()){watch();u64 P=64;size_t z=DATA+P*4096;struct vm*v=calloc(N,sizeof*v);
      for(int i=0;i<N;i++){char*m=mmap(0,z,3,0x22,-1,0);u64 seed=0x1000000ull*(k+1)+i*4096;fill(m,P,seed);v[i]=mk(m,P,seed);}
      u64 n=0;while(now()-t<lim){n++;for(int i=0;i<N;i++){if(rounds(&v[i],1)){printf("VM %d of %d in turn %llu\n",i,k,(long long)n);_exit(1);}
        if(n%4==0&&i%3==0)madvise(v[i].mem+DATA,4096*8,20)||0;}}
      printf("process %d: %llu turns\n",k,(long long)n);fflush(stdout);_exit(0);}
    int st;while(wait(&st)>0)bad|=st;puts(bad?"FAIL":"ok");return !!bad;}
  if(!strcmp(a[1],"cost")){ // one pass over warm memory, and the same after the host took ONE page away
    for(u64 P=64;P<=16384;P*=4){size_t z=DATA+P*4096;char*m=mmap(0,z,3,0x22,-1,0);madvise(m,z,15);fill(m,P,7);struct vm v=mk(m,P,7);rounds(&v,3);
      double w=0,o=0,x;for(int i=0;i<10;i++){x=now();rounds(&v,1);w+=now()-x;mprotect(m+DATA,4096,1);mprotect(m+DATA,4096,3);x=now();rounds(&v,1);o+=now()-x;}
      printf("%6llu pages: warm pass %8.0f us, after one page was invalidated %8.0f us, %.1f us for each page\n",(long long)P,w*1e5,o*1e5,(o-w)*1e5/P);fflush(stdout);rm(&v);munmap(m,z);}
    return 0;}
  if(!strcmp(a[1],"turns")){ // N warm VMs take turns, and nothing is ever taken from them
    cpu_set_t cs;CPU_ZERO(&cs);CPU_SET(1,&cs);sched_setaffinity(0,sizeof cs,&cs);
    u64 P=c>3?atoi(a[3]):1024;size_t z=DATA+P*4096;static struct vm v[128];int have=0;
    for(int N=1;N<=128;N*=2){for(;have<N;have++){char*m=mmap(0,z,3,0x22,-1,0);madvise(m,z,15);fill(m,P,7);v[have]=mk(m,P,7);}
      for(int r=0;r<2;r++)for(int i=0;i<N;i++)rounds(&v[i],1);
      double w=now();int turns=N<8?16:4;for(int r=0;r<turns;r++)for(int i=0;i<N;i++)rounds(&v[i],1);
      printf("%3d VMs: %8.0f us for each pass\n",N,(now()-w)*1e6/turns/N);fflush(stdout);}
    return 0;}
  if(!strcmp(a[1],"cow")){ // private file memory; file given as a[3]
    u64 P=c>4?atoi(a[4]):16384;size_t z=DATA+P*4096;int fd=open(a[3],O_RDWR|O_CREAT|O_TRUNC,0600);if(fd<0||ftruncate(fd,z))die("file");
    char*f=mmap(0,z,3,1,fd,0);fill(f,P,0x77000000);munmap(f,z);int bad=0;
    for(int k=0;k<4;k++)if(!fork()){watch();u64 n=0,g=0;while(now()-t<lim){n++;
        char*m=mmap(0,z,3,2,fd,0);struct vm v=mk(m,P,0x77000000);
        for(int j=0;j<8;j++,g++){if(j==3){// host changes its mind about the mapping
             mprotect(m,z,1);mprotect(m,z,3);}
          if(rounds(&v,1)){printf("in VM %llu of %d\n",(long long)n,k);_exit(1);}}
        for(u64 p=0;p<P;p++)for(int i=0;i<8;i++)if(*(u64*)(m+DATA+p*4096+i*512)!=0x77000000+p+(8ull<<32)){printf("host sees other data, page %llu\n",(long long)p);_exit(1);}
        rm(&v);munmap(m,z);}
      printf("process %d: %llu VMs %llu passes\n",k,(long long)n,(long long)g);fflush(stdout);_exit(0);}
    int st;while(wait(&st)>0)bad|=st;unlink(a[3]);puts(bad?"FAIL":"ok");return !!bad;}
}
