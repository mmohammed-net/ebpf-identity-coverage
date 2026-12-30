#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>
#include <sys/wait.h>
#include <errno.h>
#include <spawn.h>
extern char **environ;
static atomic_long attempted=0, confirmed=0;
static atomic_int done=0;
static const char *uniq,*tag,*mode;
static int rate, workers;
static long total_n;
static struct timespec t0;
static double elapsed(void){struct timespec n;clock_gettime(CLOCK_MONOTONIC,&n);return (n.tv_sec-t0.tv_sec)+(n.tv_nsec-t0.tv_nsec)/1e9;}
typedef struct{int w; long count;} Arg;
static void* worker(void*p){
 Arg*a=p; char id[128];
 for(long i=0;i<a->count;i++){
  if(rate>0){
   double sched=(double)i*workers/rate;
   double now=elapsed(); double wait=sched-now;
   if(wait>0){struct timespec ts={(time_t)wait,(long)((wait-(time_t)wait)*1e9)}; nanosleep(&ts,NULL);}
  }
  snprintf(id,sizeof id,"%s-%d-%ld",tag,a->w,i);
  atomic_fetch_add(&attempted,1);
  pid_t pid=-1;
  if(!strcmp(mode,"spawn")){
   char *argv[]={(char*)uniq,id,NULL};
   if(posix_spawn(&pid,uniq,NULL,NULL,argv,environ)!=0) pid=-1;
  } else if(!strcmp(mode,"vfork")){
   pid=vfork();
   if(pid==0){ execl(uniq,uniq,id,(char*)NULL); _exit(127); }
  } else {
   pid=fork();
   if(pid==0){ execl(uniq,uniq,id,(char*)NULL); _exit(127); }
  }
  if(pid<0) continue;
  int st; while(waitpid(pid,&st,0)<0 && errno==EINTR){}
  if(WIFEXITED(st)&&WEXITSTATUS(st)==0) atomic_fetch_add(&confirmed,1);
 }
 return NULL;
}
static void* progress(void*p){
 while(!atomic_load(&done)){
  printf("{\"type\":\"progress\",\"t\":%.3f,\"attempted\":%ld,\"confirmed\":%ld}\n",elapsed(),atomic_load(&attempted),atomic_load(&confirmed));
  fflush(stdout);
  struct timespec ts={0,250000000}; nanosleep(&ts,NULL);
 }
 return NULL;
}
int main(int argc,char**argv){
 // genfast rate n uniq tag workers mode(fork|vfork|spawn)
 rate=atoi(argv[1]); total_n=atol(argv[2]); uniq=argv[3]; tag=argv[4]; workers=atoi(argv[5]); mode=argv[6];
 clock_gettime(CLOCK_MONOTONIC,&t0);
 pthread_t prog; pthread_create(&prog,NULL,progress,NULL);
 pthread_t th[64]; Arg args[64];
 for(int w=0;w<workers;w++){args[w].w=w; args[w].count=total_n/workers+(w<total_n%workers?1:0); pthread_create(&th[w],NULL,worker,&args[w]);}
 for(int w=0;w<workers;w++) pthread_join(th[w],NULL);
 atomic_store(&done,1); pthread_join(prog,NULL);
 printf("{\"type\":\"final\",\"t\":%.3f,\"elapsed\":%.3f,\"attempted\":%ld,\"confirmed\":%ld}\n",elapsed(),elapsed(),atomic_load(&attempted),atomic_load(&confirmed));
 fflush(stdout);
 return 0;
}
