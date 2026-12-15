#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>
static unsigned char *pixels;
static uint32_t *now,*prev,*prev2;
static char *full,*delta;
static unsigned char *compressed;
static int w,h,x0,y0,step;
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
   if(u==l){if(bg!=u){s+=sprintf(s,"\033[48;2;%u;%u;%um",u>>16,(u>>8)&255,u&255);bg=u;}*s++=' ';}
   else {int flip=(fg==l)+(bg==u)>(fg==u)+(bg==l);uint32_t a=flip?l:u,b=flip?u:l;
    if(a!=fg&&b!=bg){s+=sprintf(s,"\033[38;2;%u;%u;%u;48;2;%u;%u;%um",a>>16,(a>>8)&255,a&255,b>>16,(b>>8)&255,b&255);fg=a;bg=b;}
    else if(a!=fg){s+=sprintf(s,"\033[38;2;%u;%u;%um",a>>16,(a>>8)&255,a&255);fg=a;}
    else if(b!=bg){s+=sprintf(s,"\033[48;2;%u;%u;%um",b>>16,(b>>8)&255,b&255);bg=b;}
    memcpy(s,flip?"\342\226\204":"\342\226\200",3);s+=3;}
   cursor=x+1;
  }
 }
 if(s!=out){memcpy(s,"\033[0m",4);s+=4;}return s-out;
}
static int record(FILE *f,char *p,size_t n,size_t cap){
 uLongf len=cap;if(compress2(compressed,&len,(unsigned char*)p,n,1)!=Z_OK)return 0;
 uint32_t k=(uint32_t)len;unsigned char hdr[]={k&255,(k>>8)&255,(k>>16)&255,k>>24};
 return fwrite(hdr,1,4,f)==4&&fwrite(compressed,1,len,f)==len;
}
int main(int argc,char **argv){
 if(argc!=7)return 2;
 w=atoi(argv[1]);h=atoi(argv[2]);x0=atoi(argv[3]);y0=atoi(argv[4]);step=atoi(argv[5]);
 if(w<2||w>512||h<2||h>512||h%2||step<1||step>64||x0<1||y0<1)return 2;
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
  size_t a=render(full,NULL),b=render(delta,frames?prev:NULL);
  if(!record(f,full,a,zcap)||!record(f,b>a?full:delta,b>a?a:b,zcap))return 3;
  /* Optional two-step delta: skip one frame without repainting the viewport.
     High-motion frames get an absent-record marker, not a third full image. */
  size_t bridge=a;
  if(frames>=2&&changed*5<n*3)bridge=render(delta,prev2);
  if(bridge<a){
   if(!record(f,delta,bridge,zcap))return 3;
  }else{
   static const unsigned char absent[4]={0,0,0,0};
   if(fwrite(absent,1,4,f)!=4)return 3;
  }
  uint32_t *tmp=prev2;prev2=prev;prev=now;now=tmp;frames++;
 }
 int bad=ferror(stdin)||got!=0||fclose(f)!=0||!frames;
 free(pixels);free(now);free(prev);free(prev2);free(full);free(delta);free(compressed);return bad?3:0;
}
