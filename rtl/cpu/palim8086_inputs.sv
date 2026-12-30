// SPDX-License-Identifier: GPL-3.0-or-later
// FPGA-safe input adapter, separate from the synchronous EU/BIU test contract.
// Two-stage synchronizers are an implementation policy, not a claim about the
// analog sampling aperture of any Intel stepping. NMI pulses must span >=2 CLK.
module palim8086_inputs #(
    parameter integer RECOVERY_CLOCKS=10
) (
    input wire clk,reset_pin,intr_pin,nmi_pin,test_pin,
    output wire core_reset,
    output reg intr,nmi,test_busy
);
    (* ASYNC_REG = "TRUE", altera_attribute = "-name SYNCHRONIZER_IDENTIFICATION FORCED" *) reg intr_first,nmi_first,test_first;
    reg [3:0] recovery;
    // Four bits: the simulation guard below rejects budgets outside 1..15.
    // recovery_active is a registered copy of (recovery!=0), so the reset that
    // fans out to the whole CPU comes from one flip-flop instead of a compare.
    // reset_pin still asserts reset directly and asynchronously.
    reg recovery_active;
    assign core_reset=reset_pin || recovery_active;
    always @(posedge clk or posedge reset_pin) begin
        if(reset_pin) begin
            recovery<=RECOVERY_CLOCKS[3:0];recovery_active<=1;intr_first<=0;nmi_first<=0;test_first<=0;
            intr<=0;nmi<=0;test_busy<=0;
        end else begin
            if(recovery!=0) recovery<=recovery-4'd1;
            recovery_active<=|recovery[3:1];
            intr_first<=intr_pin;nmi_first<=nmi_pin;test_first<=test_pin;
            intr<=intr_first;nmi<=nmi_first;test_busy<=test_first;
        end
    end
`ifndef SYNTHESIS
    initial if(RECOVERY_CLOCKS<1 || RECOVERY_CLOCKS>15) $fatal(1,"invalid reset recovery budget");
`endif
endmodule
