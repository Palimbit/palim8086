// SPDX-License-Identifier: GPL-3.0-or-later
`timescale 1ns/1ps
module cpu_queue_tb;
    reg clk=0; always #5 clk=~clk;
    reg reset=1,flush=0,take=0;
    reg [1:0] push_count=0;
    reg [15:0] push_data=0;
    wire push_ready,valid;
    wire [7:0] data;
    wire [2:0] count;
    wire [47:0] contents;
    palim8086_queue dut(.*);
    reg [7:0] expected[0:20031];
    integer head=0,tail=0,size=0,cycles=0,pushes=0,pops=0,discarded=0;
    integer full_six=0,exchange=0,rejected=0,i,j;
    reg [31:0] random_state=32'h6b17cc80;
    always @(posedge clk) begin
        cycles=cycles+1;
        if(reset || flush) begin discarded=discarded+size;head=0;tail=0;size=0;end
        else begin
            if(count !== size || valid !== (size!=0)) $fatal(1,"QUEUE occupancy/valid");
            if(push_ready !== (push_count <= 2 && push_count <= 6-size+(take && valid)))
                $fatal(1,"QUEUE capacity is not six usable bytes");
            for(j=0;j<size;j=j+1)
                if(contents[j*8 +: 8] !== expected[head+j]) $fatal(1,"QUEUE ordering snapshot");
            if(size==6) full_six=full_six+1;
            if(size==5 && take && push_count==2 && push_ready) exchange=exchange+1;
            if(take && valid) begin
                if(data!==expected[head]) $fatal(1,"QUEUE wrong consumed byte");
                head=head+1;size=size-1;pops=pops+1;
            end
            if(push_count!=0) begin
                if(push_ready) begin
                    expected[tail]=push_data[7:0];tail=tail+1;size=size+1;pushes=pushes+1;
                    if(push_count==2) begin expected[tail]=push_data[15:8];tail=tail+1;size=size+1;pushes=pushes+1;end
                end else rejected=rejected+1;
            end
        end
    end
    initial begin
        repeat(3) @(negedge clk);reset=0;
        for(i=0;i<3;i=i+1) begin push_count=2;push_data=16'(i*2+1) | (16'(i*2+2)<<8);@(negedge clk);end
        push_count=0;repeat(3) @(negedge clk);
        if(count!=6) $fatal(1,"QUEUE six-byte fill failed");
        take=1;@(negedge clk);push_count=2;push_data=16'hbbaa;@(negedge clk);
        for(i=0;i<12000;i=i+1) begin
            random_state=random_state*32'd1664525+32'd1013904223;
            take=random_state[7];push_count=2'(random_state[15:14]%3);push_data=random_state[31:16];
            flush=(i==1000 || i==4000 || i==8000);reset=(i==6000);
            @(negedge clk);
        end
        reset=0;flush=0;push_count=0;take=1;
        repeat(8) @(negedge clk);
        if(full_six<10 || exchange<10 || rejected<10 || count!=0) $fatal(1,"QUEUE coverage missing");
        if(pushes != pops+discarded) $fatal(1,"QUEUE byte conservation");
        $display("PASS cpu_queue cycles=%0d pushes=%0d pops=%0d discarded=%0d full6=%0d exchange=%0d rejected=%0d",cycles,pushes,pops,discarded,full_six,exchange,rejected);
        $finish;
    end
endmodule
