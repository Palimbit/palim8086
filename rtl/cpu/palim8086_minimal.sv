// SPDX-License-Identifier: GPL-3.0-or-later
// CPU-only composition. Verification load port is not a machine/firmware API.
// COMPACT_EXECUTION_UNIT=1 builds palim8086_eu_compact in place of palim8086_eu:
// the same execution unit in less logic, with the same results and clock
// schedule (docs/compact-execution-unit.md). The default is palim8086_eu.
module palim8086_minimal #(parameter bit COMPACT_EXECUTION_UNIT=0) (
    input wire clk, reset, prefetch_enable, start, state_load, run, intr, nmi, test_busy, bus_hold,
    input wire [223:0] initial_state,
    output wire [223:0] architectural_state,
    output wire load_ready, idle, retired, unsupported, halted, interrupt_taken,
    output wire [1:0] interrupt_kind,
    output wire [7:0] unsupported_opcode,
    output wire [7:0] eu_state,
    output wire queue_valid,
    output wire [7:0] queue_byte,
    output wire [2:0] queue_count,
    output wire [47:0] queue_contents,
    output wire [15:0] code_cs, consume_ip, fetch_ip,
    output wire queue_take, queue_first, redirect_active,
    output wire [15:0] redirect_cs, redirect_ip,
    output wire bus_valid, bus_cancel,
    output wire [2:0] bus_kind, phase,
    output wire bus_lock, bus_atomic,
    output wire launch_valid,
    output wire [2:0] launch_kind,
    output wire [1:0] bus_segment_status,
    output wire [19:0] bus_address,
    output wire [1:0] bus_lanes,
    output wire [15:0] bus_data,
    input wire bus_complete,
    input wire [15:0] bus_read_data
);
    wire response_early,response_early_ready,fetch_completing;
    wire [15:0] response_early_data;
    wire op_reserve,op_valid,op_ready,op_write,op_word,op_inta,op_io,response_valid,response_ready;
    wire [15:0] op_segment,op_offset,op_data,response_data,target_cs,target_ip;
    wire branch;
    wire [1:0] op_segment_status;
    wire code_segment_load;
    wire [15:0] code_segment_data;
    wire loading=state_load && load_ready;
    assign load_ready=!reset && idle && phase==0 && !response_valid;
    assign redirect_active=loading || branch;
    assign redirect_cs=loading ? initial_state[144 +: 16] : target_cs;
    assign redirect_ip=loading ? initial_state[192 +: 16] : target_ip;
    generate if(COMPACT_EXECUTION_UNIT) begin : compact
        palim8086_eu_compact eu (
            .clk(clk),.reset(reset),.bus_idle(phase==0),.bus_tail(phase==0 || phase==5),.load_state(loading),.start(start),.run(run),.intr(intr),.nmi(nmi),.test_busy(test_busy),.initial_state(initial_state),
            .architectural_state(architectural_state),.idle(idle),.retired(retired),.unsupported(unsupported),
            .unsupported_opcode(unsupported_opcode),.debug_state(eu_state),.halted(halted),.interrupt_taken(interrupt_taken),.interrupt_kind(interrupt_kind),
            .queue_valid(queue_valid),.queue_count(queue_count),.queue_byte(queue_byte),.consume_ip(consume_ip),.queue_take(queue_take),.queue_first(queue_first),
            .operand_reserve(op_reserve),.operand_valid(op_valid),.operand_ready(op_ready),.operand_write(op_write),.operand_word(op_word),.operand_inta(op_inta),.operand_io(op_io),.operand_lock(bus_lock),.operand_segment_status(op_segment_status),
            .operand_segment(op_segment),.operand_offset(op_offset),.operand_data(op_data),
            .code_segment_load(code_segment_load),.code_segment_data(code_segment_data),
            .fetch_completing(fetch_completing),.response_early(response_early),.response_early_ready(response_early_ready),.response_early_data(response_early_data),.response_valid(response_valid),.response_data(response_data),.response_ready(response_ready),
            .redirect(branch),.target_cs(target_cs),.target_ip(target_ip)
        );
    end else begin : standard
        palim8086_eu eu (
            .clk(clk),.reset(reset),.bus_idle(phase==0),.bus_tail(phase==0 || phase==5),.load_state(loading),.start(start),.run(run),.intr(intr),.nmi(nmi),.test_busy(test_busy),.initial_state(initial_state),
            .architectural_state(architectural_state),.idle(idle),.retired(retired),.unsupported(unsupported),
            .unsupported_opcode(unsupported_opcode),.debug_state(eu_state),.halted(halted),.interrupt_taken(interrupt_taken),.interrupt_kind(interrupt_kind),
            .queue_valid(queue_valid),.queue_count(queue_count),.queue_byte(queue_byte),.consume_ip(consume_ip),.queue_take(queue_take),.queue_first(queue_first),
            .operand_reserve(op_reserve),.operand_valid(op_valid),.operand_ready(op_ready),.operand_write(op_write),.operand_word(op_word),.operand_inta(op_inta),.operand_io(op_io),.operand_lock(bus_lock),.operand_segment_status(op_segment_status),
            .operand_segment(op_segment),.operand_offset(op_offset),.operand_data(op_data),
            .code_segment_load(code_segment_load),.code_segment_data(code_segment_data),
            .fetch_completing(fetch_completing),.response_early(response_early),.response_early_ready(response_early_ready),.response_early_data(response_early_data),.response_valid(response_valid),.response_data(response_data),.response_ready(response_ready),
            .redirect(branch),.target_cs(target_cs),.target_ip(target_ip)
        );
    end endgenerate
    palim8086_biu biu (
        .clk(clk),.reset(reset),.prefetch_enable(prefetch_enable && !unsupported && !halted),.bus_hold(bus_hold),.op_segment_status(op_segment_status),.bus_segment_status(bus_segment_status),.bus_atomic(bus_atomic),.launch_valid(launch_valid),.launch_kind(launch_kind),
        .redirect(redirect_active),.redirect_cs(redirect_cs),.redirect_ip(redirect_ip),
        .code_segment_load(code_segment_load),.code_segment_data(code_segment_data),
        .eu_take(queue_take),.eu_valid(queue_valid),.eu_byte(queue_byte),.queue_count(queue_count),
        .queue_contents(queue_contents),.code_cs(code_cs),.consume_ip(consume_ip),.fetch_ip(fetch_ip),
        .op_reserve(op_reserve),.op_valid(op_valid),.op_ready(op_ready),.op_write(op_write),.op_io(op_io),.op_inta(op_inta),.op_word(op_word),
        .op_segment(op_segment),.op_offset(op_offset),.op_data(op_data),
        .fetch_completing(fetch_completing),.response_early(response_early),.response_early_ready(response_early_ready),.response_early_data(response_early_data),.response_valid(response_valid),.response_ready(response_ready),.response_data(response_data),
        .bus_valid(bus_valid),.bus_cancel(bus_cancel),.bus_kind(bus_kind),.bus_address(bus_address),
        .bus_lanes(bus_lanes),.bus_data(bus_data),.phase(phase),.bus_complete(bus_complete),.bus_read_data(bus_read_data)
    );
endmodule
