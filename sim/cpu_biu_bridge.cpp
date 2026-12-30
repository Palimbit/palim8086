// SPDX-License-Identifier: GPL-3.0-or-later
// Numeric tick protocol, JSON and independent scoreboards remain in Python.
#include "Vpalim8086_biu.h"
#include "verilated.h"
#include <cstdint>
#include <iostream>
int main(int argc, char** argv) {
    VerilatedContext context;
    context.commandArgs(argc, argv);
    Vpalim8086_biu dut{&context};
    uint32_t reset, enable, redirect, cs, ip, take, valid, write, io, word;
    uint32_t segment, offset, data, response_ready, hold, complete, read_data;
    while (std::cin >> reset >> enable >> redirect >> cs >> ip >> take >> valid
           >> write >> io >> word >> segment >> offset >> data >> response_ready >> hold >> complete >> read_data) {
        dut.code_segment_load=0;dut.code_segment_data=0;
        dut.response_early_ready=0;dut.op_reserve=0;dut.op_inta=0;dut.bus_hold=hold;dut.op_segment_status=0;dut.clk=0;
        dut.reset=reset; dut.prefetch_enable=enable; dut.redirect=redirect;
        dut.redirect_cs=cs; dut.redirect_ip=ip; dut.eu_take=take;
        dut.op_valid=valid; dut.op_write=write; dut.op_io=io; dut.op_word=word;
        dut.op_segment=segment; dut.op_offset=offset; dut.op_data=data; dut.response_ready=response_ready;
        dut.bus_complete=complete; dut.bus_read_data=read_data;
        dut.eval(); context.timeInc(1);
        dut.clk=1; dut.eval(); context.timeInc(1);
        std::cout << unsigned(dut.eu_valid) << ' ' << unsigned(dut.eu_byte) << ' '
                  << unsigned(dut.queue_count) << ' ' << uint64_t(dut.queue_contents) << ' '
                  << unsigned(dut.code_cs) << ' ' << unsigned(dut.consume_ip) << ' ' << unsigned(dut.fetch_ip) << ' '
                  << unsigned(dut.op_ready) << ' ' << unsigned(dut.response_valid) << ' ' << unsigned(dut.response_data) << ' '
                  << unsigned(dut.bus_valid) << ' ' << unsigned(dut.bus_cancel) << ' ' << unsigned(dut.bus_kind) << ' '
                  << unsigned(dut.bus_address) << ' ' << unsigned(dut.bus_lanes) << ' ' << unsigned(dut.bus_data) << ' '
                  << unsigned(dut.phase) << '\n' << std::flush;
    }
    dut.final();
    return 0;
}
