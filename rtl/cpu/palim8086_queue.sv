// SPDX-License-Identifier: GPL-3.0-or-later
// 8086 instruction prefetch queue: six bytes, up to two written by the BIU
// and one read by the EU per clock.
module palim8086_queue (
    input wire clk, reset, flush,
    input wire [1:0] push_count,
    input wire [15:0] push_data,
    output wire push_ready,
    input wire take,
    output wire valid,
    output wire [7:0] data,
    output reg [2:0] count,
    output reg [47:0] contents
);
    localparam integer DEPTH = 6;
    reg [7:0] bytes [0:DEPTH-1];
    reg [2:0] rd, wr;
    wire pop = take && valid;
    wire push = push_count != 0 && push_ready;
    function automatic [2:0] advance(input [2:0] pointer, input [1:0] amount);
        reg [3:0] sum;
        begin
            sum = {1'b0,pointer} + {2'b0,amount};
            advance = sum >= 4'(DEPTH) ? 3'(sum - 4'(DEPTH)) : sum[2:0];
        end
    endfunction
    assign valid = count != 0 && !reset && !flush;
    assign data = valid ? bytes[rd] : 8'b0;
    assign push_ready = !reset && !flush && push_count <= 2 &&
                        {2'b0,push_count} <= (4'(DEPTH) - {1'b0,count} + {3'b0,pop});
    integer index, slot;
    always @* begin
        contents = 48'b0;
        for (index=0; index<DEPTH; index=index+1) begin
            slot = int'(rd) + index;
            if (slot >= DEPTH) slot = slot - DEPTH;
            if (index < count) contents[index*8 +: 8] = bytes[slot];
        end
    end
    always @(posedge clk) begin
        if (reset || flush) begin
            rd <= 0; wr <= 0; count <= 0;
        end else begin
            if (pop) rd <= advance(rd, 1);
            if (push) begin
                bytes[wr] <= push_data[7:0];
                if (push_count == 2) bytes[advance(wr,1)] <= push_data[15:8];
                wr <= advance(wr,push_count);
            end
            count <= count + (push ? {1'b0,push_count} : 3'd0) - {2'b0,pop};
        end
    end
endmodule
