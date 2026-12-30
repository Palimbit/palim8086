// SPDX-License-Identifier: GPL-3.0-or-later
// External devices latch ADDRESS ONLY through ALE/AD/BHE. They read/write
// exclusively through 8288 commands and AD. Logical probes are assertions,
// never stimulus; this detects a disconnected or incorrectly decoded pin bus.
#include "Vpalim8086_maximum.h"
#include "verilated.h"
#include <array>
#include <vector>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
static void require(bool ok,const char* message){if(!ok)throw std::runtime_error(message);}
struct Bench {
    VerilatedContext ctx;
    Vpalim8086_maximum d{&ctx};
    std::vector<unsigned char> ram=std::vector<unsigned char>(1<<20),io=std::vector<unsigned char>(65536,255);
    unsigned ticks=0,address=0,lanes=0,waits=0,delay=0,retirements=0,transfers=0,acks=0;
    unsigned read_cycles=0,write_cycles=0,io_reads=0,io_writes=0,qs_first=0,qs_next=0,qs_empty=0;
    unsigned address_latches=0,grant0=0,grant1=0,owned_clocks=0;
    bool latched=false,late_ready_rise=false,late_ready_injected=false,direct=false;unsigned last_phase=0;
    std::ofstream log;
    explicit Bench(unsigned w,const std::string& path,bool use_direct=false):delay(w),direct(use_direct),log(path) {
        d.clk=1;d.reset=1;d.prefetch_enable=0;d.start=0;d.state_load=0;d.run=0;d.intr=0;d.nmi=0;d.test_busy=0;
        d.ready=0;d.ready_direct=direct;d.ad_in=0;d.rq0_n=1;d.rq1_n=1;
        for(unsigned i=0;i<7;i++) d.initial_state[i]=0;
        d.eval();tick();d.reset=0;tick();
    }
    unsigned reg(unsigned n)const{return (d.architectural_state[n/2]>>((n%2)*16))&65535;}
    void tick(){
        const unsigned phase=d.phase;
        if(!d.reset && phase==1 && d.bus_owned){
            require(d.ale,"T1 without ALE");waits=delay;
            if(d.bus_kind!=5){
                require(d.ad_oe==65535 && d.a_status_oe && d.bhe_status_oe,"address not driven");
                address=(unsigned(d.a_status_out)<<16)|d.ad_out;
                lanes=((address&1)?0:1)|(d.bhe_status_out?0:2);
                require(address==d.bus_address && lanes==d.bus_lanes,"physical address/lane mismatch");
                latched=true;address_latches++;
            }else {
                require(d.ad_oe==0,"INTA must float AD");
                require(bool(d.bhe_status_out)==bool(acks),"first INTA must assert BHE in T1");
                require(bool(d.lock_n)==(acks==0),"INTA LOCK T1 boundary");
            }
        }
        bool sample=phase==3 || phase==4;
        d.ready=sample && waits==0;
        if(sample && waits)waits--;
        const bool inject=late_ready_rise && !late_ready_injected && phase==3;
        if(inject)d.ready=0;
        // With ready_direct the value at the rising edge counts, so a READY that
        // rises after the falling edge still completes this transfer.
        const bool sampled_ready=d.ready || (inject && direct);
        d.clk=0;d.eval();require(!d.ale,"ALE must fall during T1 low half");
        if(inject){d.ready=1;d.eval();late_ready_injected=true;}
        if(!d.reset && d.bus_owned && d.bus_kind==5 && phase>=2 && phase<=4)
            require(bool(d.lock_n)==bool(acks),"INTA LOCK must span first T2 to second T2");
        const bool memr=!d.mrdc_n,ior=!d.iorc_n,intack=!d.inta_n;
        const bool memw=!d.mwtc_n,iow=!d.iowc_n;
        require(unsigned(memr)+ior+intack+memw+iow<=1,"overlapping 8288 commands");
        if(!d.reset && !d.bus_owned){
            require(d.ad_oe==0 && !d.a_status_oe && !d.bhe_status_oe && !d.status_oe && !d.lock_oe,"outputs driven while granted");
            require(!d.den && d.mrdc_n && d.mwtc_n && d.amwc_n && d.iorc_n && d.iowc_n && d.aiowc_n && d.inta_n,"8288 command while granted");
            owned_clocks++;
        }
        if(!d.reset && d.bus_owned && phase>=2 && phase<=4){
            require(d.den,"transceivers not enabled");
            require((d.a_status_out&12)==unsigned(reg(13)&0x200?4:0),"bad IF/S6 status");
        }
        // External device decode uses only command pins. A disconnected
        // command or a low/high lane error changes guest state, not the oracle.
        d.ad_in=0;
        if(memr || ior){
            require(latched,"read without a latched address");require(d.ad_oe==0,"read bus contention");
            auto& storage=ior?io:ram;unsigned mask=ior?65535:1048575;
            unsigned base=address&~1U;
            d.ad_in=storage[base&mask]|(unsigned(storage[(base+1)&mask])<<8);
        }else if(intack){require(d.ad_oe==0,"INTA contention");d.ad_in=0x20;}
        if(sample && sampled_ready && d.bus_owned){
            require(memr || ior || intack || memw || iow,"T3 completed without an external command");
            transfers++;
            if(memr)read_cycles++;
            if(ior)io_reads++;
            if(intack)acks++;
            if(memw || iow){
                require(latched && d.ad_oe==65535 && d.dt_r,"write data not driven");
                auto& storage=iow?io:ram;unsigned mask=iow?65535:1048575;
                for(unsigned i=0;i<2;i++)if(lanes&(1U<<i))storage[((address&~1U)+i)&mask]=(d.ad_out>>(i*8))&255;
                if(memw)write_cycles++;else io_writes++;
            }
        }
        const unsigned old_address=d.bus_address,old_lanes=d.bus_lanes,old_data=d.bus_data;
        d.eval();ctx.timeInc(1);d.clk=1;d.eval();ctx.timeInc(1);ticks++;
        if(!d.reset && sample){
            require(d.phase==(sampled_ready?5:4),direct?"READY/Tw state transition (direct READY)":"READY/Tw state transition (falling-edge sample)");
            if(!sampled_ready)require(d.bus_address==old_address && d.bus_lanes==old_lanes && d.bus_data==old_data,"payload changed in Tw");
        }
        if(d.retired)retirements++;
        if(d.rq0_drive_low)grant0++;
        if(d.rq1_drive_low)grant1++;
        if(d.qs==1)qs_first++;
        if(d.qs==3)qs_next++;
        if(d.qs==2)qs_empty++;
        log<<"{\"tick\":"<<ticks<<",\"phase\":"<<unsigned(d.phase)<<",\"state\":"<<unsigned(d.eu_state)
           <<",\"address\":"<<unsigned(d.bus_address)<<",\"AD\":"<<unsigned(d.ad_out)<<",\"OE\":"<<unsigned(d.ad_oe)
           <<",\"status\":"<<unsigned(d.status)<<",\"QS\":"<<unsigned(d.qs)<<",\"owned\":"<<unsigned(d.bus_owned)
           <<",\"ready\":"<<unsigned(d.ready)<<",\"lock_n\":"<<unsigned(d.lock_n)<<"}\n";
        last_phase=phase;
    }
    void load(const std::vector<unsigned>& program,unsigned flags=0xf202,unsigned sp=0x8000){
        std::array<unsigned,14> r{0x1234,0,0xffff,0,sp,0,0,0,0x4000,0x1000,0x3000,0x2000,0,flags};
        for(unsigned i=0;i<7;i++)d.initial_state[i]=r[2*i]|(r[2*i+1]<<16);
        for(unsigned i=0;i<program.size();i++)ram[0x10000+i]=program[i];
        require(d.load_ready,"load not ready");d.state_load=1;tick();d.state_load=0;tick();d.prefetch_enable=1;
    }
    void one(){unsigned n=retirements;d.start=1;tick();d.start=0;for(unsigned i=0;i<4000 && retirements==n;i++)tick();require(retirements==n+1,"instruction did not retire");require(!d.unsupported,"unsupported instruction");}
    void until(unsigned state){for(unsigned i=0;i<4000;i++){if(d.eu_state==state)return;tick();}throw std::runtime_error("state watchdog");}
    void pulse(unsigned n){if(n)d.rq1_n=0;else d.rq0_n=0;tick();if(n)d.rq1_n=1;else d.rq0_n=1;}
    void wait_grant(unsigned n){for(unsigned i=0;i<4000;i++){if(n?grant1:grant0)return;tick();}throw std::runtime_error("grant watchdog");}
    void release(unsigned n){
        for(unsigned i=0;i<3;i++)tick();pulse(n);
        require(!d.bus_owned,"missing dead clock after returned bus");
        for(unsigned i=0;i<3;i++)tick();
    }
};
int main(int argc,char**argv){
    try{
        require(argc==2,"need trace directory");unsigned cases=0;
        for(unsigned wait:{0U,1U,7U}){
            std::string base=std::string(argv[1])+"/pins-"+std::to_string(wait);
            {Bench b(wait,base+"-ready-edge.jsonl");b.load({0xb8,0x78,0x56,0x90});b.late_ready_rise=true;
             b.one();require(b.late_ready_injected && b.reg(0)==0x5678,"READY edge sweep did not execute");cases++;
             // Same program with ready_direct: the late rise completes the transfer at once.
             Bench c(wait,base+"-ready-direct-edge.jsonl",true);c.load({0xb8,0x78,0x56,0x90});c.late_ready_rise=true;
             c.one();require(c.late_ready_injected && c.reg(0)==0x5678,"direct READY edge did not execute");
             // The latched path first sees that rise one clock later, or after the programmed waits.
             require(c.ticks+(wait?wait:1U)==b.ticks && c.transfers==b.transfers,"direct READY must accept the late rise in the same clock");cases++;
             // With a READY that is stable before the falling edge both paths take the same clocks.
             Bench e(wait,base+"-ready-latched-stable.jsonl");e.load({0xb8,0x78,0x56,0x90});e.one();
             Bench f(wait,base+"-ready-direct-stable.jsonl",true);f.load({0xb8,0x78,0x56,0x90});f.one();
             require(f.reg(0)==0x5678 && f.ticks==e.ticks && f.transfers==e.transfers,"direct READY changed a stable transfer");cases++;}
            {Bench b(wait,base+"-memory-io.jsonl");b.load({0xa3,0xff,0xff,0xb8,0,0,0xa1,0xff,0xff,0xef,0xed,0xe6,0x20,0xe4,0x20,0x90});
             b.one();require(b.ram[0x2ffff]==0x34 && b.ram[0x20000]==0x12,"odd memory segment wrap");
             b.one();b.one();require(b.reg(0)==0x1234,"physical memory readback");
             b.one();require(b.io[65535]==0x34 && b.io[0]==0x12,"odd IO wrap");
             b.one();require(b.reg(0)==0x1234,"physical IO readback");b.one();b.one();require(b.reg(0)==0x1234,"immediate IO");
             require(b.write_cycles==2 && b.io_writes==3 && b.io_reads==3 && b.qs_first>=7 && b.qs_next>=7,"coverage counts");cases++;}
            {Bench b(wait,base+"-arbitration.jsonl");b.load({0xb8,0x78,0x56,0x90});
             b.d.start=1;b.tick();b.d.start=0;while(b.d.phase!=2)b.tick();
             b.d.rq0_n=0;b.d.rq1_n=0;b.tick();b.d.rq0_n=1;b.d.rq1_n=1;b.wait_grant(0);
             require(b.grant1==0,"RQ0 must outrank RQ1");for(unsigned i=0;i<12;i++)b.tick();
             b.release(0);b.wait_grant(1);require(b.grant0==1 && b.grant1==1,"lost pending RQ1");b.release(1);
             for(unsigned i=0;i<3000 && !b.retirements;i++)b.tick();require(b.reg(0)==0x5678 && b.retirements==1,"EU/queue resume after grant");cases++;}
            for(unsigned prefix:{0xf0U,0xf1U}) {Bench b(wait,base+"-locked-rmw-"+std::to_string(prefix)+".jsonl");b.load({prefix,0x01,0x06,0x01,0x01,0x90});b.ram[0x20101]=1;
             b.d.start=1;b.tick();b.d.start=0;while(!(b.d.bus_kind==1 && b.d.phase==2))b.tick();b.pulse(0);
             for(unsigned i=0;i<4000 && !b.retirements;i++){require(b.grant0==0,"grant inside LOCK RMW");b.tick();}
             require(b.ram[0x20101]==0x35 && b.ram[0x20102]==0x12,"locked word update");b.wait_grant(0);b.release(0);cases++;}
            for(unsigned arrival:{1U,2U,3U,4U,5U}){
             if(arrival==4 && wait==0)continue;
             Bench b(wait,base+"-request-phase"+std::to_string(arrival)+".jsonl");b.load({0xa1,0x00,0x01,0x90});
             b.d.start=1;b.tick();b.d.start=0;
             for(unsigned i=0;i<4000 && !(b.d.bus_kind==1 && b.d.phase==arrival);i++)b.tick();
             require(b.d.bus_kind==1 && b.d.phase==arrival,"request phase watchdog");
             b.pulse(0);
             if(arrival==5)require(b.grant0==0,"new request in T4 granted at same T4");
             if(arrival==3 || arrival==4){
                 while(b.d.phase!=5)b.tick();require(b.grant0==0,"late request granted before T4");
                 b.tick();require(b.grant0==0,"request after T2 granted at same T4");
             }
             b.wait_grant(0);require(b.d.ad_oe==0,"grant must float AD");
             b.release(0);for(unsigned i=0;i<4000 && !b.retirements;i++)b.tick();
             require(b.reg(0)==0,"odd word read resumes after arbitration");cases++;
            }
            {Bench b(wait,base+"-interrupt.jsonl");b.load({0xf4,0x90});b.ram[0x80]=0x10;b.ram[0x83]=0x50;
             b.one();require(b.d.halted,"HLT did not halt");for(unsigned i=0;i<8;i++)b.tick();require(b.d.status==3,"HALT maximum-mode status");
             b.d.intr=1;bool asked=false,released=false;for(unsigned i=0;i<4000 && !b.d.interrupt_taken;i++){
                 if(!asked && b.acks==1){b.pulse(0);asked=true;}b.d.start=1;b.tick();
                 if(b.acks<2)require(b.grant0==0,"grant between INTA cycles");
                 if(b.grant0 && !released){b.release(0);released=true;}
             }
             require(b.acks==2 && b.reg(9)==0x5000 && b.reg(12)==0x10 && b.reg(4)==0x7ffa,"physical INTA/vector/stack");
             require(b.ram[0x37ffa]==1,"HLT saved next IP");cases++;}
        }
        std::cout<<"{\"passed\":true,\"cases\":"<<cases<<",\"latencies\":[0,1,7],\"physical_hardware\":false}\n";
    }catch(const std::exception&e){std::cerr<<e.what()<<'\n';return 1;}
}
