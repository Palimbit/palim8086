// SPDX-License-Identifier: GPL-3.0-or-later
// 8086 bus interface unit: prefetch queue, code fetches and operand transfers
// in T1-T4 bus states. Queue/operand scheduling is compared with SST; the
// pin-level maximum-mode bus is in palim8086_maximum.
// bus_hold stops new cycles; it does not cut short the one in progress. The
// 8086 grants no bus request between the two cycles of a word at an odd
// address or of an interrupt acknowledge: bus_atomic marks the first case, and
// bus_lock at the CPU tops the second. If bus_hold is raised there anyway, the
// second cycle of the word runs when it falls and the first is not repeated.
module palim8086_biu (
    input wire clk, reset,
    input wire prefetch_enable, bus_hold,
    input wire [1:0] op_segment_status,
    output reg [1:0] bus_segment_status,
    output wire bus_atomic,
    output wire launch_valid,
    output wire [2:0] launch_kind,
    input wire redirect,
    input wire [15:0] redirect_cs, redirect_ip,
    input wire code_segment_load,
    input wire [15:0] code_segment_data,
    input wire eu_take,
    output wire eu_valid,
    output wire [7:0] eu_byte,
    output wire [2:0] queue_count,
    output wire [47:0] queue_contents,
    output reg [15:0] code_cs, consume_ip, fetch_ip,

    input wire op_valid, op_reserve,
    output wire op_ready,
    input wire op_write, op_io, op_word, op_inta,
    input wire [15:0] op_segment, op_offset,
    input wire [15:0] op_data,
    output reg response_valid,
    input wire response_ready, response_early_ready,
    output wire response_early, fetch_completing,
    output wire [15:0] response_early_data,
    output reg [15:0] response_data,

    output wire bus_valid,
    output wire bus_cancel,
    output reg [2:0] bus_kind,  // 0=CODE, 1=MEMR, 2=MEMW, 3=IOR, 4=IOW, 5=INTA
    output reg [19:0] bus_address,
    output reg [1:0] bus_lanes, // bit0=D7:0/even, bit1=D15:8/odd
    output reg [15:0] bus_data,
    output reg [2:0] phase,    // 0=idle, 1=T1, 2=T2, 3=T3, 4=Tw, 5=T4
    input wire bus_complete,
    input wire [15:0] bus_read_data
);
    localparam [2:0] IDLE=0, T1=1, T2=2, T3=3, TW=4, T4=5;
    reg [1:0] saved_segment_status;
    reg pending, saved_write, saved_io, saved_word, saved_inta;
    reg [15:0] saved_segment, saved_offset;
    reg [15:0] saved_data;
    reg more_half, second_half, fetch_poison;
    reg [7:0] first_byte;
    reg prefetch_room;
    reg pending_delay;
    reg [1:0] prefetch_delay;
    wire room_now=(4'd6 - {1'b0,queue_count}) >= {2'b0,fetch_size};
    wire fetching = bus_kind == 0;
    wire transfer = (phase == T3 || phase == TW) && bus_complete;
    wire [1:0] fetch_size = fetch_ip[0] ? 2'd1 : 2'd2;
    wire [1:0] received_size = bus_lanes == 3 ? 2'd2 : 2'd1;
    wire [1:0] push_count = transfer && fetching && !fetch_poison && !redirect ? received_size : 2'd0;
    wire [15:0] push_data = bus_lanes == 2 ? {8'b0,bus_read_data[15:8]} : bus_read_data;
    wire queue_push_ready;
    wire [7:0] received_byte = bus_lanes == 2 ? bus_read_data[15:8] : bus_read_data[7:0];
    wire [15:0] next_offset = saved_offset + 16'd1;
    wire [19:0] operand_address = saved_io ? {4'b0,saved_offset} :
        ({4'b0,saved_segment} << 4) + {4'b0,saved_offset};
    wire [19:0] next_operand_address = saved_io ? {4'b0,next_offset} :
        ({4'b0,saved_segment} << 4) + {4'b0,next_offset};

    assign bus_atomic=more_half || second_half;
    // Pending second cycle of a split word: in T4 of the first, or later if
    // bus_hold kept the bus idle.
    wire launch_split=!fetching && more_half;
    wire launch_operand=pending && !pending_delay;
    wire launch_fetch=!redirect && !(op_valid && op_ready) && prefetch_enable && prefetch_room && room_now && prefetch_delay==0;
    assign launch_valid=!reset && !bus_hold && (phase==IDLE || phase==T4) && (launch_split || launch_operand || launch_fetch);
    assign launch_kind=launch_split ? bus_kind : launch_operand ?
        (saved_inta ? 3'd5 : saved_io ? (saved_write ? 3'd4 : 3'd3) : (saved_write ? 3'd2 : 3'd1)) : 3'd0;
    assign fetch_completing=transfer && fetching && !fetch_poison && !redirect;
    assign response_early=transfer && !fetching && !more_half;
    assign response_early_data=second_half ? {received_byte,first_byte} :
        (saved_word ? bus_read_data : {8'b0,received_byte});
    assign op_ready = !reset && !pending && !response_valid;
    assign bus_valid = !reset && phase != IDLE && phase != T4;
    assign bus_cancel = reset;
    palim8086_queue queue (
        .clk(clk), .reset(reset), .flush(redirect),
        .push_count(push_count), .push_data(push_data), .push_ready(queue_push_ready),
        .take(eu_take), .valid(eu_valid), .data(eu_byte),
        .count(queue_count), .contents(queue_contents)
    );

    always @(posedge clk) begin
        if (reset) begin
            saved_segment_status<=0;bus_segment_status<=0;pending_delay<=0;prefetch_delay<=0;prefetch_room<=0;phase <= IDLE; pending <= 0; response_valid <= 0; response_data <= 0;
            code_cs <= 16'hffff; consume_ip <= 0; fetch_ip <= 0;
            bus_kind <= 0; bus_address <= 0; bus_lanes <= 0; bus_data <= 0;
            saved_write <= 0; saved_io <= 0; saved_word <= 0; saved_inta <= 0;
            saved_segment <= 0; saved_offset <= 0; saved_data <= 0;
            more_half <= 0; second_half <= 0; fetch_poison <= 0; first_byte <= 0;
        end else begin
            if(code_segment_load) code_cs<=code_segment_data;
            if(pending_delay) pending_delay<=0;
            if(prefetch_delay!=0) prefetch_delay<=prefetch_delay-2'd1;
            // Reserve the prefetch decision one edge before launch. An operand
            // reservation can prevent that decision, but cannot undo it later.
            prefetch_room<=room_now && prefetch_enable && !redirect && !op_reserve && !op_valid && prefetch_delay==0;
            if (response_valid && response_ready) response_valid <= 0;
            if (op_valid && op_ready) begin
                pending <= 1;pending_delay<=phase==T4;
                saved_write <= op_write; saved_io <= op_io; saved_word <= op_word; saved_inta <= op_inta;
                saved_segment_status<=op_segment_status;saved_segment <= op_segment; saved_offset <= op_offset;
                saved_data <= op_data;
            end
            if (eu_take && eu_valid) consume_ip <= consume_ip + 16'd1;
            if (redirect) begin
                prefetch_delay<=0;
                code_cs <= redirect_cs; consume_ip <= redirect_ip; fetch_ip <= redirect_ip;
                // The poison flag stays set through any number of redirects
                // until the next fetch launches, so a stale fetch never
                // reaches the queue.
                if (phase != IDLE && fetching) fetch_poison <= 1;
            end
            case (phase)
                IDLE,T4: begin
                    if(bus_hold) phase<=IDLE;
                    else if (launch_split) begin
                        phase <= T1; more_half <= 0; second_half <= 1;
                        bus_address <= next_operand_address; bus_lanes <= 1;
                        bus_data <= {8'b0,saved_data[15:8]};
                    end else if (pending && !pending_delay) begin
                        phase <= T1;
                        bus_segment_status<=saved_segment_status;
                        bus_kind <= saved_inta ? 3'd5 : saved_io ? (saved_write ? 3'd4 : 3'd3) : (saved_write ? 3'd2 : 3'd1);
                        bus_address <= saved_inta ? 20'b0 : operand_address;
                        bus_lanes <= saved_inta ? 2'd1 : saved_offset[0] ? 2'd2 : (saved_word ? 2'd3 : 2'd1);
                        bus_data <= saved_offset[0] ? {saved_data[7:0],8'b0} : saved_data;
                        more_half <= !saved_inta && saved_word && saved_offset[0]; second_half <= 0;
                    end else if (!redirect && !(op_valid && op_ready) && prefetch_enable && prefetch_room && room_now && prefetch_delay==0) begin
                        phase <= T1; bus_kind <= 0;bus_segment_status<=2'b10; more_half <= 0; second_half <= 0;
                        bus_address <= ({4'b0,(code_segment_load ? code_segment_data : code_cs)} << 4) + {4'b0,fetch_ip};
                        bus_lanes <= fetch_ip[0] ? 2'd2 : 2'd3; bus_data <= 0;
                        fetch_ip <= fetch_ip + {14'b0,fetch_size}; fetch_poison <= 0;
                    end else phase<=IDLE;
                end
                T1: phase <= T2;
                T2: phase <= T3;
                T3, TW: begin
                    if (bus_complete) begin
                        phase <= T4;
                        // Sample occupancy before the completing queue write.
                        if(fetching && queue_count>2 && !redirect) prefetch_delay<=2;
                        if (!fetching) begin
                            if (more_half) first_byte <= received_byte;
                            else begin
                                second_half<=0;
                                pending <= 0; response_valid <= !response_early_ready;
                                response_data <= second_half ? {received_byte,first_byte} :
                                                 (saved_word ? bus_read_data : {8'b0,received_byte});
                            end
                        end
                    end else phase <= TW;
                end
                default: phase <= IDLE;
            endcase
        end
    end
`ifndef SYNTHESIS
    always @(posedge clk) begin
        if (!reset && push_count != 0 && !queue_push_ready)
            $fatal(1,"BIU completed fetch without reserved queue room");
        if (!reset && queue_count > 6) $fatal(1,"BIU queue overflow");
    end
`endif
endmodule
