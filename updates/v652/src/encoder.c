#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
#include <errno.h>
static unsigned char *pixels;
static uint32_t *now,*prev,*prev2;
static char *full,*delta;
static unsigned char *compressed;
static int w,h,x0,y0,step;
static uint64_t output_bytes,output_limit=512ull*1024*1024;
static int budget_exceeded;
static int permit_output(uint64_t size){
 if(size>output_limit-output_bytes){budget_exceeded=1;return 0;}
 output_bytes+=size;return 1;
}
static char component_text[256][4];
static unsigned char component_length[256];

static char *append_rgb(char *out,uint32_t color){
 for(int shift=16;shift>=0;shift-=8){
  unsigned component=(color>>shift)&255;
  size_t len=component_length[component];
  *out++=';';
  memcpy(out,component_text[component],len);
  out+=len;
 }
 return out;
}

static char *append_colors(char *out,uint32_t fg,uint32_t bg,int change_fg,int change_bg){
 memcpy(out,"\033[",2);out+=2;
 if(change_fg){
  memcpy(out,"38;2",4);out+=4;
  out=append_rgb(out,fg);
 }
 if(change_fg&&change_bg)*out++=';';
 if(change_bg){
  memcpy(out,"48;2",4);out+=4;
  out=append_rgb(out,bg);
 }
 *out++='m';
 return out;
}

static uint32_t rgb(const unsigned char *p){
 unsigned a[3];for(int i=0;i<3;i++){a[i]=((p[i]+step/2)/step)*step;if(a[i]>255)a[i]=255;}
 return a[0]<<16|a[1]<<8|a[2];
}
static size_t render(char *out,const uint32_t *ref){
 char *s=out;uint32_t fg=0xffffffff,bg=0xffffffff;
 for(int y=0;y<h;y+=2){int cursor=-1;
  for(int x=0;x<w;x++){int i=y*w+x,j=i+w;uint32_t u=now[i],l=now[j];
   if(ref&&u==ref[i]&&l==ref[j])continue;
   if(cursor!=x){
    if(cursor>=0&&x>cursor&&x-cursor<100){
     if(x-cursor==1){memcpy(s,"\033[C",3);s+=3;}
     else s+=sprintf(s,"\033[%dC",x-cursor);
    }else s+=sprintf(s,"\033[%d;%dH",y0+y/2,x0+x);
   }
   if(u==l){if(bg!=u){s=append_colors(s,fg,u,0,1);bg=u;}*s++=' ';}
   else {int flip=(fg==l)+(bg==u)>(fg==u)+(bg==l);uint32_t a=flip?l:u,b=flip?u:l;
    if(a!=fg||b!=bg){
     s=append_colors(s,a,b,a!=fg,b!=bg);
     fg=a;bg=b;
    }
    memcpy(s,flip?"\342\226\204":"\342\226\200",3);s+=3;}
   cursor=x+1;
  }
 }
 if(s!=out){memcpy(s,"\033[0m",4);s+=4;}return s-out;
}
static int write_record(FILE *f,uLongf len){
 uint32_t k=(uint32_t)len;unsigned char hdr[]={k&255,(k>>8)&255,(k>>16)&255,k>>24};
 return permit_output((uint64_t)len+4)&&fwrite(hdr,1,4,f)==4&&fwrite(compressed,1,len,f)==len;
}
static uLongf encode_record(const char *data,size_t size,size_t cap){
 uLongf len=cap;
 return compress2(compressed,&len,(const unsigned char*)data,size,1)==Z_OK?len:0;
}
static int record(FILE *f,const char *data,size_t size,size_t cap){
 uLongf len=encode_record(data,size,cap);
 return len&&write_record(f,len);
}
static int number(const char *s,int lo,int hi){
 char *end;errno=0;long n=strtol(s,&end,10);
 if(errno||end==s||*end||n<lo||n>hi)return -1;
 return (int)n;
}
int main(int argc,char **argv){
 if(argc!=7)return 2;
 const char *limit=getenv("TERMINAL_CINEMA_CACHE_LIMIT");
 if(limit){char *end;errno=0;unsigned long long n=strtoull(limit,&end,10);
  if(errno||end==limit||*end||n<4096||n>512ull*1024*1024)return 2;
  output_limit=n;}

 w=number(argv[1],2,512);h=number(argv[2],2,512);x0=number(argv[3],1,65535);y0=number(argv[4],1,65535);step=number(argv[5],1,64);
 if(w<2||w>512||h<2||h>512||h%2||step<1||step>64||x0<1||y0<1)return 2;
 for(unsigned value=0;value<256;value++)
  component_length[value]=(unsigned char)snprintf(component_text[value],sizeof component_text[value],"%u",value);
 size_t n=(size_t)w*h,cap=n*48+4096,zcap=compressBound(cap);
 pixels=malloc(n*3);now=malloc(n*4);prev=calloc(n,4);prev2=malloc(n*4);full=malloc(cap);delta=malloc(cap);compressed=malloc(zcap);
 FILE *f=fopen(argv[6],"wb");if(!f||!pixels||!now||!prev||!prev2||!full||!delta||!compressed)return 2;
 int frames=0;size_t got;
 while((got=fread(pixels,1,n*3,stdin))==n*3){
  size_t changed=0;
  for(size_t i=0;i<n;i++){
   now[i]=rgb(pixels+3*i);
   if(frames>=2&&now[i]!=prev2[i])changed++;
  }
  size_t a=render(full,NULL);
  uLongf full_len=encode_record(full,a,zcap);
  if(!full_len||!write_record(f,full_len))return budget_exceeded?4:3;
  if(!frames){
   if(!write_record(f,full_len))return budget_exceeded?4:3;
  }else{
   size_t b=render(delta,prev);
   if(b>a||(b==a&&memcmp(full,delta,a)==0)){
    if(!write_record(f,full_len))return budget_exceeded?4:3;
   }else if(!record(f,delta,b,zcap))return budget_exceeded?4:3;
  }
  /* Optional two-step delta: skip one frame without repainting the viewport.
     High-motion frames get an absent-record marker, not a third full image. */
  size_t bridge=a;
  if(frames>=2&&changed*5<n*3)bridge=render(delta,prev2);
  if(bridge<a){
   if(!record(f,delta,bridge,zcap))return budget_exceeded?4:3;
  }else{
   static const unsigned char absent[4]={0,0,0,0};
   if(!permit_output(4)||fwrite(absent,1,4,f)!=4)return budget_exceeded?4:3;
  }
  uint32_t *tmp=prev2;prev2=prev;prev=now;now=tmp;frames++;
 }
 int bad=ferror(stdin)||got!=0||fclose(f)!=0||!frames;
 free(pixels);free(now);free(prev);free(prev2);free(full);free(delta);free(compressed);return bad?3:0;
}
