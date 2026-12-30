// SPDX-License-Identifier: GPL-3.0-or-later
#include "Vpc1640_cpu_arithmetic_lab.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
static uint64_t checks=0;static uint32_t rng=0x16408086;
static uint32_t random32(){rng^=rng<<13;rng^=rng>>17;return rng^=rng<<5;}
int main(int argc,char**argv){Verilated::commandArgs(argc,argv);Vpc1640_cpu_arithmetic_lab d;
 for(unsigned a=0;a<256;a++)for(unsigned b=0;b<256;b++)for(unsigned ctl=0;ctl<4;ctl++){
  d.destination_value=a;d.alu_source=b;d.subtracting=ctl&1;d.carry_input=ctl>>1;d.eval();
  uint32_t expect=(ctl&1)?a-b-(ctl>>1):a+b+(ctl>>1);if(d.sum!=(expect&0x1ffff)){fprintf(stderr,"CPU arithmetic mismatch byte\n");return 1;}checks++;
 }
 for(unsigned i=0;i<1000000;i++){
  d.destination_value=random32();d.alu_source=random32();unsigned ctl=random32()&3;d.subtracting=ctl&1;d.carry_input=ctl>>1;
  d.bx=random32();d.bp=random32();d.si=random32();d.di=random32();d.code=random32()&7;d.eval();
  uint32_t expect=d.subtracting?unsigned(d.destination_value)-d.alu_source-d.carry_input:unsigned(d.destination_value)+d.alu_source+d.carry_input;
  if(d.sum!=(expect&0x1ffff)||d.address_value!=d.old_address_value){fprintf(stderr,"CPU arithmetic mismatch word/EA\n");return 1;}checks+=2;
 }
 for(unsigned v=0;v<65536;v++)for(unsigned ctl=0;ctl<4;ctl++){
  d.string_value=v;d.alu_word=ctl&1;d.direction=ctl>>1;d.eval();unsigned delta=d.alu_word?2:1;
  unsigned expected=d.direction?v-delta:v+delta;if(d.string_next!=(expected&65535)){fprintf(stderr,"CPU arithmetic mismatch stride\n");return 1;}checks++;
 }
 printf("{\"passed\":true,\"checks\":%llu,\"byte_ALU_cases\":262144,\"word_EA_random_cases\":1000000,\"string_stride_cases\":262144}\n",(unsigned long long)checks);
}
