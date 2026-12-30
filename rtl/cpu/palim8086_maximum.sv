// SPDX-License-Identifier: GPL-3.0-or-later
// Synchronous 8086 maximum-mode bus shell and 8288 system-bus
// decoder. Explicit values/OEs allow simulation of contention before any pads
// are assigned. READY is already synchronous (8284/CDC remains external).
// Clock-state model, not an electrical or transistor timing replacement.
// READY_PRE_SYNCHRONIZED=1 is for a parent whose READY already belongs to this
// clock domain and is stable before the sampling edge (for example the READY
// output of palim8284): the CPU then uses it directly and saves one clock of
// latency. The default keeps the pin-latch behaviour.
// ready_direct selects the same direct path for individual transfers: while
// it is high READY is used directly, under the same conditions. Tie it to 0
// when unused.
// COMPACT_EXECUTION_UNIT is passed to palim8086_minimal.
module palim8086_maximum #(parameter bit READY_PRE_SYNCHRONIZED=0,
                           parameter bit COMPACT_EXECUTION_UNIT=0) (
    input wire clk, reset, prefetch_enable, start, state_load, run, intr, nmi, test_busy,
    input wire [223:0] initial_state,
    output wire [223:0] architectural_state,
    output wire load_ready, idle, retired, unsupported, halted, interrupt_taken,
    output wire [1:0] interrupt_kind,
    output wire [7:0] unsupported_opcode, eu_state,
    input wire ready, ready_direct,
    input wire [15:0] ad_in,
    input wire rq0_n, rq1_n,
    output reg rq0_drive_low, rq1_drive_low,
    output wire bus_owned,
    output wire [15:0] ad_out,
    output wire [15:0] ad_oe,
    output wire [3:0] a_status_out,
    output wire a_status_oe, bhe_status_out, bhe_status_oe,
    output wire [2:0] status,
    output wire status_oe, lock_n, lock_oe, rd_n,
    output wire ale, den, dt_r,
    output wire mrdc_n, mwtc_n, amwc_n, iorc_n, iowc_n, aiowc_n, inta_n,
    output reg [1:0] qs,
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
    wire bus_lock, bus_atomic;
    wire launch_valid;
    wire [2:0] launch_kind;
    wire [1:0] bus_segment_status;
    // CPU observation outputs that this composition does not consume. They stay
    // connected for hosts and verification; synthesis prunes them.
    /* verilator lint_off UNUSEDSIGNAL */
    wire bus_valid, bus_cancel;
    wire [15:0] code_cs,consume_ip,fetch_ip,redirect_cs,redirect_ip;
    /* verilator lint_on UNUSEDSIGNAL */
    reg held,held_by_one,release_armed,rq0_last,rq1_last,pending0,pending1;
    reg exchange_dead,late0,late1;
    wire request0=pending0 || (!rq0_n && rq0_last && !(held && !held_by_one));
    wire request1=pending1 || (!rq1_n && rq1_last && !(held && held_by_one));
    wire eligible0=request0 && !(phase==5 && (late0 || !pending0));
    wire eligible1=request1 && !(phase==5 && (late1 || !pending1));
    wire can_grant=!reset && !held && !exchange_dead && !bus_lock && !bus_atomic &&
        (phase==0 || phase==5) && (eligible0 || eligible1);
    wire hold_bus=held || exchange_dead || can_grant;
    assign bus_owned=!held && !exchange_dead && !reset;
    always @(posedge clk) begin
        rq0_last<=rq0_n;rq1_last<=rq1_n;
        rq0_drive_low<=0;rq1_drive_low<=0;
        if(reset) begin
            held<=0;held_by_one<=0;release_armed<=0;rq0_last<=1;rq1_last<=1;pending0<=0;pending1<=0;
            exchange_dead<=0;late0<=0;late1<=0;
        end else begin
            exchange_dead<=0;
            if(phase==0 || phase==1) begin late0<=0;late1<=0;end
            if(!rq0_n && rq0_last && !(held && !held_by_one)) begin pending0<=1;late0<=phase==3 || phase==4 || phase==5;end
            if(!rq1_n && rq1_last && !(held && held_by_one)) begin pending1<=1;late1<=phase==3 || phase==4 || phase==5;end
            if(can_grant) begin
                held<=1;held_by_one<=!eligible0;release_armed<=0;
                if(eligible0) begin pending0<=0;rq0_drive_low<=1;end
                else begin pending1<=0;rq1_drive_low<=1;end
            end else if(held) begin
                if(!rq0_drive_low && !rq1_drive_low && (held_by_one ? rq1_n : rq0_n)) release_armed<=1;
                if(release_armed && (held_by_one ? (!rq1_n && rq1_last) : (!rq0_n && rq0_last))) begin
                    held<=0;release_armed<=0;exchange_dead<=1;
                end
            end
        end
    end
    // READY is supplied synchronously by the external clock generator. Latch
    // on the falling edge; changes later in that half-cycle cannot complete
    // the current transfer retroactively. Data is still sampled at its end.
    reg ready_sampled;
    always @(negedge clk) begin
        if(reset) ready_sampled<=0;
        else ready_sampled<=ready;
    end
    wire effective_ready=(READY_PRE_SYNCHRONIZED || ready_direct) ? ready : ready_sampled;
    palim8086_minimal #(.COMPACT_EXECUTION_UNIT(COMPACT_EXECUTION_UNIT)) cpu (
        .clk(clk),.reset(reset),.prefetch_enable(prefetch_enable),.start(start),.state_load(state_load),
        .run(run),.intr(intr),.nmi(nmi),.test_busy(test_busy),.bus_hold(hold_bus),.initial_state(initial_state),
        .architectural_state(architectural_state),.load_ready(load_ready),.idle(idle),.retired(retired),
        .unsupported(unsupported),.halted(halted),.interrupt_taken(interrupt_taken),.interrupt_kind(interrupt_kind),
        .unsupported_opcode(unsupported_opcode),.eu_state(eu_state),.queue_valid(queue_valid),.queue_byte(queue_byte),
        .queue_count(queue_count),.queue_contents(queue_contents),.code_cs(code_cs),.consume_ip(consume_ip),.fetch_ip(fetch_ip),
        .queue_take(queue_take),.queue_first(queue_first),.redirect_active(redirect_active),.redirect_cs(redirect_cs),.redirect_ip(redirect_ip),
        .bus_valid(bus_valid),.bus_cancel(bus_cancel),.bus_kind(bus_kind),.phase(phase),.bus_address(bus_address),
        .bus_lanes(bus_lanes),.bus_data(bus_data),.bus_lock(bus_lock),.bus_atomic(bus_atomic),.bus_segment_status(bus_segment_status),
        .launch_valid(launch_valid),.launch_kind(launch_kind),
        .bus_complete(effective_ready && bus_owned),.bus_read_data(ad_in)
    );
    wire write_cycle=bus_kind==2 || bus_kind==4;
    wire read_cycle=bus_kind==0 || bus_kind==1 || bus_kind==3;
    wire address_time=phase==1;
    wire command_time=phase==2 || phase==3 || phase==4;
    wire active=bus_owned && !reset;
    // For INTA the CPU floats AD, including T1; no memory address is issued.
    assign ad_out=address_time ? bus_address[15:0] : bus_data;
    assign ad_oe=active && ((address_time && bus_kind!=5) ||
        (write_cycle && (command_time || phase==5))) ? 16'hffff : 16'h0000;
    assign a_status_out=address_time ? bus_address[19:16] : {1'b0,architectural_state[217],bus_segment_status};
    assign a_status_oe=active;
    reg second_inta,inta_pin_lock;
    always @(posedge clk) begin
        if(reset) begin second_inta<=0;inta_pin_lock<=0;end
        else begin
            if(bus_kind==5 && phase==1) inta_pin_lock<=!second_inta;
            if(bus_kind==5 && phase==5) second_inta<=!second_inta;
        end
    end
    assign bhe_status_out=address_time ? (bus_kind==5 && !second_inta ? 1'b0 : !bus_lanes[1]) : 1'b1;
    assign bhe_status_oe=active;
    assign status_oe=active;
    function automatic [2:0] status_code(input [2:0] kind);
        begin case(kind)
            0:status_code=4;
            1:status_code=5;
            2:status_code=6;
            3:status_code=1;
            4:status_code=2;
            default:status_code=0;
        endcase end
    endfunction
    // Announce the next command during the preceding T4/Ti. The external
    // 8288 can sample it on the falling edge before address/ALE appear in T1.
    assign status=!active ? 3'b111 : launch_valid ? status_code(launch_kind) :
        (phase==1 || phase==2 || ((phase==3 || phase==4) && !effective_ready)) ?
        status_code(bus_kind) : halted ? 3'b011 : 3'b111;
    wire inta_sequence=eu_state==38 || eu_state==39 || eu_state==40 || eu_state==41 || eu_state==78 || (bus_kind==5 && phase!=0);
    assign lock_n=!(inta_sequence ? inta_pin_lock : bus_lock);
    assign lock_oe=active;
    assign rd_n=!(active && read_cycle && command_time);
    wire [2:0] controller_phase;
    palim8288 controller (
        .clk(clk),.reset(reset),.cen(active),.aen(1'b0),.status(status),
        .ale(ale),.den(den),.dt_r(dt_r),.mrdc_n(mrdc_n),.mwtc_n(mwtc_n),.amwc_n(amwc_n),
        .iorc_n(iorc_n),.iowc_n(iowc_n),.aiowc_n(aiowc_n),.inta_n(inta_n),.phase(controller_phase)
    );
`ifndef SYNTHESIS
    always @(negedge clk) if(!reset && active && phase!=controller_phase)
        $fatal(1,"CPU status and independent 8288 phases diverged");
`endif
    always @(posedge clk) begin
        if(reset) qs<=0;
        else if(redirect_active) qs<=2'b10;
        else if(queue_take && queue_valid) qs<=queue_first ? 2'b01 : 2'b11;
        else qs<=0;
    end
endmodule
