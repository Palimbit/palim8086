// SPDX-License-Identifier: GPL-3.0-or-later
// Pin-level front end of the CPU: palim8284 clock, reset and READY
// generation and the palim8086_inputs synchronizers.
module palim8086_frontend (
    input wire efi,power_reset,csync,res_n,rdy1,rdy2,aen1,aen2,async_mode,
    input wire intr_pin,nmi_pin,test_pin,
    output wire cpu_clk,pclk,reset_pin,ready,core_reset,intr,nmi,test_busy
);
    palim8284 clock_generator (
        .efi(efi),.power_reset(power_reset),.csync(csync),.res_n(res_n),
        .rdy1(rdy1),.rdy2(rdy2),.aen1(aen1),.aen2(aen2),.async_mode(async_mode),
        .cpu_clk(cpu_clk),.pclk(pclk),.reset_out(reset_pin),.ready(ready)
    );
    palim8086_inputs inputs (
        .clk(cpu_clk),.reset_pin(reset_pin),.intr_pin(intr_pin),.nmi_pin(nmi_pin),.test_pin(test_pin),
        .core_reset(core_reset),.intr(intr),.nmi(nmi),.test_busy(test_busy)
    );
endmodule
