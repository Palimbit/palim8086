// SPDX-License-Identifier: GPL-3.0-or-later
// Pin-level CPU: the front end (8284 model and input synchronizers) and the
// maximum-mode CPU with its 8288 model. No board, memory or devices.
module palim8086_isolated #(parameter bit READY_PRE_SYNCHRONIZED=0,
                            parameter bit COMPACT_EXECUTION_UNIT=0) (
    input wire efi, power_reset, csync, res_n, rdy1, rdy2, aen1, aen2, async_mode,
    input wire intr_pin, nmi_pin, test_pin,
    // Use READY directly for the current transfer; see palim8086_maximum. Tie to 0 when unused.
    input wire ready_direct,
    output wire clk, pclk, reset_pin, reset, ready, intr, nmi, test_busy,
    input wire prefetch_enable, start, state_load, run,
    input wire [223:0] initial_state,
    output wire [223:0] architectural_state,
    output wire load_ready, idle, retired, unsupported, halted, interrupt_taken,
    output wire [1:0] interrupt_kind,
    output wire [7:0] unsupported_opcode, eu_state,
    input wire [15:0] ad_in,
    input wire rq0_n, rq1_n,
    output wire rq0_drive_low, rq1_drive_low,
    output wire bus_owned,
    output wire [15:0] ad_out,
    output wire [15:0] ad_oe,
    output wire [3:0] a_status_out,
    output wire a_status_oe, bhe_status_out, bhe_status_oe,
    output wire [2:0] status,
    output wire status_oe, lock_n, lock_oe, rd_n,
    output wire ale, den, dt_r,
    output wire mrdc_n, mwtc_n, amwc_n, iorc_n, iowc_n, aiowc_n, inta_n,
    output wire [1:0] qs,
    // Verification probes: never used as physical memory inputs.
    output wire [2:0] phase, bus_kind,
    output wire [19:0] bus_address,
    output wire [1:0] bus_lanes,
    output wire [15:0] bus_data,
    output wire queue_valid, queue_take, queue_first, redirect_active,
    output wire [7:0] queue_byte,
    output wire [2:0] queue_count,
    output wire [47:0] queue_contents
);
    palim8086_frontend frontend (
        .efi(efi),.power_reset(power_reset),.csync(csync),.res_n(res_n),
        .rdy1(rdy1),.rdy2(rdy2),.aen1(aen1),.aen2(aen2),.async_mode(async_mode),
        .intr_pin(intr_pin),.nmi_pin(nmi_pin),.test_pin(test_pin),
        .cpu_clk(clk),.pclk(pclk),.reset_pin(reset_pin),.ready(ready),
        .core_reset(reset),.intr(intr),.nmi(nmi),.test_busy(test_busy)
    );
    // RQ/GT are wired-AND active-low pins, including the CPU grant driver.
    palim8086_maximum #(.READY_PRE_SYNCHRONIZED(READY_PRE_SYNCHRONIZED),
                        .COMPACT_EXECUTION_UNIT(COMPACT_EXECUTION_UNIT)) maximum (
        .clk(clk),
        .reset(reset),
        .prefetch_enable(prefetch_enable),
        .start(start),
        .state_load(state_load),
        .run(run),
        .intr(intr),
        .nmi(nmi),
        .test_busy(test_busy),
        .initial_state(initial_state),
        .architectural_state(architectural_state),
        .load_ready(load_ready),
        .idle(idle),
        .retired(retired),
        .unsupported(unsupported),
        .halted(halted),
        .interrupt_taken(interrupt_taken),
        .interrupt_kind(interrupt_kind),
        .unsupported_opcode(unsupported_opcode),
        .eu_state(eu_state),
        .ready(ready),
        .ready_direct(ready_direct),
        .ad_in(ad_in),
        .rq0_n(rq0_n && !rq0_drive_low),
        .rq1_n(rq1_n && !rq1_drive_low),
        .rq0_drive_low(rq0_drive_low),
        .rq1_drive_low(rq1_drive_low),
        .bus_owned(bus_owned),
        .ad_out(ad_out),
        .ad_oe(ad_oe),
        .a_status_out(a_status_out),
        .a_status_oe(a_status_oe),
        .bhe_status_out(bhe_status_out),
        .bhe_status_oe(bhe_status_oe),
        .status(status),
        .status_oe(status_oe),
        .lock_n(lock_n),
        .lock_oe(lock_oe),
        .rd_n(rd_n),
        .ale(ale),
        .den(den),
        .dt_r(dt_r),
        .mrdc_n(mrdc_n),
        .mwtc_n(mwtc_n),
        .amwc_n(amwc_n),
        .iorc_n(iorc_n),
        .iowc_n(iowc_n),
        .aiowc_n(aiowc_n),
        .inta_n(inta_n),
        .qs(qs),
        .phase(phase),
        .bus_kind(bus_kind),
        .bus_address(bus_address),
        .bus_lanes(bus_lanes),
        .bus_data(bus_data),
        .queue_valid(queue_valid),
        .queue_take(queue_take),
        .queue_first(queue_first),
        .redirect_active(redirect_active),
        .queue_byte(queue_byte),
        .queue_count(queue_count),
        .queue_contents(queue_contents)
    );
`ifndef SYNTHESIS
    always @(posedge clk) if(!reset) begin
        if(queue_count>6) $fatal(1,"isolated queue capacity");
        if(rq0_drive_low && rq1_drive_low) $fatal(1,"two bus grants at once");
        if(!bus_owned && (ad_oe!=0 || a_status_oe || bhe_status_oe || status_oe || lock_oe))
            $fatal(1,"isolated pins driven without ownership");
    end
`endif
endmodule
