// SPDX-License-Identifier: GPL-3.0-or-later
// Digital EFI mode of an 8284-style clock/reset/READY front end. EFI is 3x
// CPU CLK; crystal oscillator, Schmitt thresholds and analog delays excluded.
// AEN inputs are active low; ASYNC high selects one stage, low selects two.
// power_reset clears the EFI divider synchronously and the READY/RESET stages
// asynchronously, as the device does; SYNCASYNCNET is waived for that reason.
// Model of the chip's pins, not a clock source for other logic: cpu_clk and
// pclk are registers clocked by EFI. A design that clocks the CPU with cpu_clk
// must declare it as a clock generated from EFI (edges 1, 3 and 7).
module palim8284 (
    /* verilator lint_off SYNCASYNCNET */
    input wire efi,power_reset,csync,res_n,rdy1,rdy2,aen1,aen2,async_mode,
    /* verilator lint_on SYNCASYNCNET */
    output reg cpu_clk,pclk,reset_out,ready
);
    reg [1:0] divider;
    (* ASYNC_REG = "TRUE", altera_attribute = "-name SYNCHRONIZER_IDENTIFICATION FORCED" *) reg ready_first;
    wire qualified=(rdy1 && !aen1) || (rdy2 && !aen2);
    always @(posedge efi) begin
        if(power_reset || csync) begin divider<=0;cpu_clk<=0;pclk<=0;end
        else begin
            divider<=divider==2 ? 2'd0 : divider+2'd1;
            cpu_clk<=divider==0;
            if(divider==0) pclk<=!pclk;
        end
    end
    always @(posedge cpu_clk or posedge power_reset) begin
        if(power_reset) ready_first<=0;
        else ready_first<=qualified;
    end
    always @(negedge cpu_clk or posedge power_reset) begin
        if(power_reset) begin ready<=0;reset_out<=1;end
        else begin
            ready<=qualified && (async_mode || ready_first);
            reset_out<=!res_n;
        end
    end
endmodule
