#define _GNU_SOURCE
#include <sys/mman.h>
#include <stdio.h>
#include <stdint.h>
#include <unistd.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <errno.h>
static void fail(const char *s){perror(s);exit(1);}
static uint64_t word(size_t i){return (i*0x9e3779b97f4a7c15ULL)^0xf02134acc55acafeULL;}
int main(void){
 setbuf(stdout,NULL);
 FILE *f=fopen("/proc/meminfo","r");char buf[256];unsigned long available=0;
 while(fgets(buf,sizeof buf,f))if(sscanf(buf,"MemAvailable: %lu kB",&available)==1)break;
 fclose(f);
 if(available<262144)return 1;
 size_t bytes=((available/1024)-160)*1048576,n=bytes/8;
 volatile uint64_t *a=mmap(NULL,bytes,3,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
 if(a==MAP_FAILED)fail("mmap");
 for(size_t i=0;i<n;i++)a[i]=word(i);
 int fd=open("/proc/self/pagemap",O_RDONLY);if(fd<0)fail("pagemap");
 size_t lo=0,hi=0,above=0;uint64_t pages[512];
 for(size_t i=0;i<bytes/4096;i+=512){
  size_t count=bytes/4096-i;if(count>512)count=512;
  if(pread(fd,pages,count*8,((uintptr_t)a/4096+i)*8)!=(ssize_t)(count*8))fail("page read");
  for(size_t j=0;j<count;j++){
   uint64_t pfn=pages[j]&((1ULL<<55)-1);
   if(!(pages[j]>>63)||!pfn)return 2;
   if(pfn>=1048576){hi++;above=(i+j)*512;}
   else if(pfn<786432)lo++;else return 3;
  }
 }
 close(fd);
 if(hi){
  int d=open("/dev/vda",O_RDWR|O_DIRECT);if(d<0)fail("disk");
  if(pwrite(d,(void*)(a+above),4096,0)!=4096)fail("write");
  memset((void*)(a+above),0,4096);
  if(pread(d,(void*)(a+above),4096,0)!=4096)fail("read");
  close(d);
  for(size_t j=above;j<above+512;j++)if(a[j]!=word(j))return 4;
 }
 printf("PATTERN bytes=%zu low=%zu high=%zu dma=%zu\n",bytes,lo,hi,above);
 for(int phase=0;phase<=1;phase++){
  if(!fgets(buf,sizeof buf,stdin))return 5;
  for(size_t i=0;i<n;i++){
   uint64_t expect=word(i)^(phase&&(i==0||i==above)?0xaa:0);
   if(a[i]!=expect){printf("mismatch at %zu\n",i);return 6;}
  }
  if(!phase){a[0]^=0xaa;if(above)a[above]^=0xaa;}
  printf("VERIFIED phase%d\n",phase);
 }
 return 0;
}
