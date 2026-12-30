// SPDX-License-Identifier: GPL-3.0-or-later
#include "Vpalim8086_minimal.h"
#include "verilated.h"
#include <array>
#include <cstdint>
#include <iostream>
int main(int argc,char** argv) {
    VerilatedContext context;
    context.commandArgs(argc,argv);
    Vpalim8086_minimal dut{&context};
    uint32_t reset,enable,load,start,complete,data,intr,nmi,run,test_busy,bus_hold;
    std::array<uint32_t,14> regs{};
    while(std::cin>>reset>>enable>>load>>start>>complete>>data>>intr>>nmi>>run>>test_busy>>bus_hold) {
        for(auto& value:regs) if(!(std::cin>>value)) return 2;
        dut.clk=0;dut.reset=reset;dut.prefetch_enable=enable;dut.state_load=load;dut.start=start;
        dut.test_busy=test_busy;dut.bus_hold=bus_hold;dut.run=run;dut.intr=intr;dut.nmi=nmi;dut.bus_complete=complete;dut.bus_read_data=data;
        for(unsigned i=0;i<7;i++) dut.initial_state[i]=regs[2*i]|(regs[2*i+1]<<16);
        dut.eval();
        const unsigned consumed=dut.queue_take && dut.queue_valid;
        const unsigned first=dut.queue_first;
        const unsigned byte=dut.queue_byte;
        context.timeInc(1);dut.clk=1;dut.eval();context.timeInc(1);
        std::cout<<unsigned(dut.queue_valid)<<' '<<unsigned(dut.queue_byte)<<' '<<unsigned(dut.queue_count)<<' '
            <<uint64_t(dut.queue_contents)<<' '<<unsigned(dut.code_cs)<<' '<<unsigned(dut.consume_ip)<<' '
            <<unsigned(dut.fetch_ip)<<' '<<unsigned(dut.queue_take)<<' '<<unsigned(dut.redirect_active)<<' '
            <<unsigned(dut.redirect_cs)<<' '<<unsigned(dut.redirect_ip)<<' '<<unsigned(dut.load_ready)<<' '
            <<unsigned(dut.idle)<<' '<<unsigned(dut.retired)<<' '<<unsigned(dut.unsupported)<<' '
            <<unsigned(dut.unsupported_opcode)<<' '<<unsigned(dut.eu_state)<<' '<<unsigned(dut.halted)<<' '<<unsigned(dut.interrupt_taken)<<' '<<unsigned(dut.interrupt_kind)<<' '<<unsigned(dut.bus_valid)<<' '
            <<unsigned(dut.bus_cancel)<<' '<<unsigned(dut.bus_kind)<<' '<<unsigned(dut.bus_address)<<' '
            <<unsigned(dut.bus_lanes)<<' '<<unsigned(dut.bus_data)<<' '<<unsigned(dut.phase)<<' '<<consumed<<' '<<first<<' '<<byte;
        for(unsigned i=0;i<14;i++) std::cout<<' '<<((dut.architectural_state[i/2]>>((i%2)*16))&65535U);
        std::cout<<'\n'<<std::flush;
    }
    dut.final();return 0;
}
