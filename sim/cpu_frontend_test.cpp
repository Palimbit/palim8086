// SPDX-License-Identifier: GPL-3.0-or-later
// Source-derived edge/duty invariants. No expected CPU state feeds the design.
#include "Vpalim8086_frontend.h"
#include "verilated.h"
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
static void require(bool b,const char* s){if(!b)throw std::runtime_error(s);}
struct Bench {
 VerilatedContext ctx;Vpalim8086_frontend d{&ctx};std::ofstream log;
 unsigned half=0,rises=0,falls=0;bool last_clk=false,last_reset=true,last_ready=false;
 explicit Bench(const std::string& path):log(path){
  d.efi=0;d.power_reset=1;d.csync=0;d.res_n=0;d.rdy1=d.rdy2=0;d.aen1=d.aen2=0;
  d.async_mode=0;d.intr_pin=d.nmi_pin=d.test_pin=0;d.eval();
  for(unsigned i=0;i<8;i++)step();d.power_reset=0;
 }
 void step(){
  bool clk=d.cpu_clk,reset=d.reset_pin,ready=d.ready;
  d.efi=!d.efi;d.eval();ctx.timeInc(1);half++;
  bool rising=!clk && d.cpu_clk,falling=clk && !d.cpu_clk;
  if(rising)rises++;if(falling)falls++;
  if(!d.power_reset){
   require(reset==bool(d.reset_pin) || falling,"RESET changed away from falling CLK");
   require(ready==bool(d.ready) || falling,"READY changed away from falling CLK");
  }
  log<<half<<','<<unsigned(d.efi)<<','<<unsigned(d.cpu_clk)<<','<<unsigned(d.pclk)<<','
     <<unsigned(d.reset_pin)<<','<<unsigned(d.core_reset)<<','<<unsigned(d.ready)<<','
     <<unsigned(d.intr)<<','<<unsigned(d.nmi)<<','<<unsigned(d.test_busy)<<'\n';
 }
 void n(unsigned count){while(count--)step();}
 void next_fall(){unsigned f=falls;do step();while(falls==f);}
 void next_rise(){unsigned r=rises;do step();while(rises==r);}
 void running(){n(32);d.res_n=1;next_fall();for(unsigned i=0;i<10;i++)next_rise();require(!d.core_reset,"reset recovery did not end");}
};
int main(int argc,char**argv){try{
 require(argc==2,"need output directory");unsigned cases=0;
 for(unsigned phase=0;phase<6;phase++){
  {Bench b(std::string(argv[1])+"/clock-"+std::to_string(phase)+".csv");b.running();b.n(phase);
   unsigned high=0,phigh=0,r=b.rises;
   for(unsigned i=0;i<60;i++){b.step();high+=b.d.cpu_clk;phigh+=b.d.pclk;}
   require(high==20 && phigh==30 && b.rises-r==10,"CLK 1/3 duty, divide-three or PCLK half-frequency failure");
   b.d.csync=1;b.n(4);require(!b.d.cpu_clk && !b.d.pclk,"CSYNC did not inhibit divider");
   b.d.csync=0;b.n(18);cases++;}
  for(unsigned mode=0;mode<2;mode++)for(unsigned channel=0;channel<2;channel++)for(unsigned enabled=0;enabled<2;enabled++){
   std::string name="/ready-"+std::to_string(phase)+"-"+std::to_string(mode)+"-"+std::to_string(channel)+"-"+std::to_string(enabled)+".csv";
   Bench b(std::string(argv[1])+name);b.running();b.d.async_mode=mode;
   b.next_rise();b.n(phase);
   if(channel){b.d.rdy2=1;b.d.aen2=!enabled;}else{b.d.rdy1=1;b.d.aen1=!enabled;}
   b.n(18);require(bool(b.d.ready)==bool(enabled),"qualified RDY did not settle");
   b.d.rdy1=b.d.rdy2=0;b.next_fall();require(!b.d.ready,"inactive RDY did not clear READY");
   // Assert immediately after a CLK rising edge: two-stage mode must wait
   // for another rising edge before its falling-edge output can assert.
   b.next_rise();if(channel)b.d.rdy2=1;else b.d.rdy1=1;
   b.next_fall();require(bool(b.d.ready)==bool(enabled && mode),"ASYNC stage-selection latency");
   b.next_rise();b.next_fall();require(bool(b.d.ready)==bool(enabled),"two-stage RDY latency");cases++;
  }
  {Bench b(std::string(argv[1])+"/inputs-"+std::to_string(phase)+".csv");b.running();b.n(phase);
   b.d.intr_pin=b.d.nmi_pin=b.d.test_pin=1;
   b.next_rise();require(!b.d.intr && !b.d.nmi && !b.d.test_busy,"input bypassed first synchronizer");
   b.next_rise();require(b.d.intr && b.d.nmi && b.d.test_busy,"two-clock input pulse lost");
   b.d.intr_pin=b.d.nmi_pin=b.d.test_pin=0;
   b.next_rise();require(b.d.intr && b.d.nmi && b.d.test_busy,"input bypassed second synchronizer");
   b.next_rise();require(!b.d.intr && !b.d.nmi && !b.d.test_busy,"inputs failed to clear");
   b.d.res_n=0;b.next_fall();require(b.d.reset_pin && b.d.core_reset,"reset assertion not propagated");
   for(unsigned i=0;i<4;i++)b.next_rise();b.n(phase);b.d.res_n=1;b.next_fall();
   require(!b.d.reset_pin && b.d.core_reset,"reset deassertion/recovery boundary");
   for(unsigned i=0;i<9;i++){b.next_rise();require(b.d.core_reset,"recovery shorter than ten clocks");}
   b.next_rise();require(!b.d.core_reset,"recovery longer than ten clocks");cases++;
  }
 }
 std::cout<<"{\"passed\":true,\"cases\":"<<cases<<",\"EFI_Hz\":24000000,\"CLK_Hz\":8000000,\"PCLK_Hz\":4000000,\"analog_qualified\":false}\n";
 }catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}}
