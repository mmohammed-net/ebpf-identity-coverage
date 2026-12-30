#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>
#include <sys/wait.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <fcntl.h>
#include <errno.h>
/* Workload-mix generator, host-limited fast variant 2026-12-29:
   exec class uses vfork+tiny nostdlib target (same PROCESS_EXEC/EXIT
   semantics, cheaper fork/target); fork-noexec class remains fork.
   Protocol C.
   Deterministic 20-unit cycle per worker-local index i%20:
     0-9   (50%) short-lived exec of unique binary
     10-14 (25%) long-lived worker action: open/read/close a file +
                 UDP sendto loopback (worker process itself is long-lived)
     15-17 (15%) fork-without-exec, child _exit(0), waitpid
     18-19 (10%) openat of unique-prefix file (TracingPolicy target), close
   Usage: gen_mix rate n uniq_exec uniq_file tag workers
   Counts attempted/confirmed per class; final JSON line carries class counts. */
static atomic_long attempted=0, confirmed=0;
static atomic_long att_cls[4], conf_cls[4];
static atomic_int done=0;
static const char *uniq,*ufile,*tag;
static int rate, workers;
static long total_n;
static struct timespec t0;
static double elapsed(void){struct timespec n;clock_gettime(CLOCK_MONOTONIC,&n);return (n.tv_sec-t0.tv_sec)+(n.tv_nsec-t0.tv_nsec)/1e9;}
typedef struct{int w; long count; long start;} Arg;
static void* worker(void*p){
 Arg*a=p; char id[160];
 int udp=socket(AF_INET,SOCK_DGRAM,0);
 struct sockaddr_in dst; memset(&dst,0,sizeof dst);
 dst.sin_family=AF_INET; dst.sin_port=htons(9); dst.sin_addr.s_addr=htonl(0x7f000001);
 for(long i=0;i<a->count;i++){
  long gi=a->start+i; /* global-ish index for class cycle */
  if(rate>0){
   double sched=(double)i*workers/rate;
   double now=elapsed(); double wait=sched-now;
   if(wait>0){struct timespec ts={(time_t)wait,(long)((wait-(time_t)wait)*1e9)}; nanosleep(&ts,NULL);}
  }
  int m=(int)(gi%20); int cls = m<10?0:(m<15?1:(m<18?2:3));
  atomic_fetch_add(&attempted,1); atomic_fetch_add(&att_cls[cls],1);
  int ok=0;
  if(cls==0){
   snprintf(id,sizeof id,"%s-%d-%ld",tag,a->w,i);
   pid_t pid=vfork();
   if(pid==0){ execl(uniq,uniq,id,(char*)NULL); _exit(127); }
   if(pid>0){ int st; while(waitpid(pid,&st,0)<0 && errno==EINTR){}
     ok=(WIFEXITED(st)&&WEXITSTATUS(st)==0); }
  } else if(cls==1){
   int fd=open("/etc/hostname",O_RDONLY);
   char buf[64]; ssize_t r=(fd>=0)?read(fd,buf,sizeof buf):-1;
   if(fd>=0) close(fd);
   if(udp>=0) (void)sendto(udp,"x",1,0,(struct sockaddr*)&dst,sizeof dst);
   ok=(r>=0); /* file action confirms; UDP loopback is best-effort */
  } else if(cls==2){
   pid_t pid=fork();
   if(pid==0){ _exit(0); }
   if(pid>0){ int st; while(waitpid(pid,&st,0)<0 && errno==EINTR){}
     ok=(WIFEXITED(st)&&WEXITSTATUS(st)==0); }
  } else {
   int fd=open(ufile,O_RDONLY);
   if(fd>=0){ close(fd); ok=1; }
  }
  if(ok){ atomic_fetch_add(&confirmed,1); atomic_fetch_add(&conf_cls[cls],1); }
 }
 if(udp>=0) close(udp);
 return NULL;
}
static void* progress(void*p){
 while(!atomic_load(&done)){
  printf("{\"type\":\"progress\",\"t\":%.3f,\"attempted\":%ld,\"confirmed\":%ld}\n",
         elapsed(),atomic_load(&attempted),atomic_load(&confirmed));
  fflush(stdout);
  struct timespec ts={0,250000000}; nanosleep(&ts,NULL);
 }
 return NULL;
}
int main(int argc,char**argv){
 rate=atoi(argv[1]); total_n=atol(argv[2]); uniq=argv[3]; ufile=argv[4];
 tag=argv[5]; workers=atoi(argv[6]);
 clock_gettime(CLOCK_MONOTONIC,&t0);
 pthread_t prog; pthread_create(&prog,NULL,progress,NULL);
 pthread_t th[64]; Arg args[64]; long off=0;
 for(int w=0;w<workers;w++){args[w].w=w; args[w].count=total_n/workers+(w<total_n%workers?1:0);
   args[w].start=off; off+=args[w].count; pthread_create(&th[w],NULL,worker,&args[w]);}
 for(int w=0;w<workers;w++) pthread_join(th[w],NULL);
 atomic_store(&done,1); pthread_join(prog,NULL);
 printf("{\"type\":\"final\",\"t\":%.3f,\"elapsed\":%.3f,\"attempted\":%ld,\"confirmed\":%ld,"
        "\"att_cls\":[%ld,%ld,%ld,%ld],\"conf_cls\":[%ld,%ld,%ld,%ld]}\n",
        elapsed(),elapsed(),atomic_load(&attempted),atomic_load(&confirmed),
        atomic_load(&att_cls[0]),atomic_load(&att_cls[1]),atomic_load(&att_cls[2]),atomic_load(&att_cls[3]),
        atomic_load(&conf_cls[0]),atomic_load(&conf_cls[1]),atomic_load(&conf_cls[2]),atomic_load(&conf_cls[3]));
 fflush(stdout);
 return 0;
}
