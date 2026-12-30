// SPDX-License-Identifier: GPL-3.0-or-later
// 8288 bus controller in system-bus mode, as a digital sequencer. No BIU phase input:
// command setup is sampled from S2:S0 at CLK falling edges, and the return
// to passive terminates the command. CEN gates commands and AEN gates DEN.
// MCE/PDEN, IOB peripheral-bus mode and analog pad delays are out of scope.
// Model of the chip's pins, not a clock source: ale is combinational with CLK
// (high in the high half of T1) and must not clock other logic.
module palim8288 (
    input wire clk,reset,cen,aen,
    input wire [2:0] status,
    output wire ale,den,dt_r,
    output wire mrdc_n,mwtc_n,amwc_n,iorc_n,iowc_n,aiowc_n,inta_n,
    output reg [2:0] phase
);
    reg launch;
    reg [2:0] command;
    always @(negedge clk) begin
        if(reset) begin launch<=0;command<=7;end
        else begin
            launch<=cen && (phase==0 || phase==5) && status!=7 && status!=3;
            if(cen && (phase==0 || phase==5) && status!=7 && status!=3) command<=status;
        end
    end
    always @(posedge clk) begin
        if(reset) phase<=0;
        else case(phase)
            0,5:phase<=launch ? 3'd1 : 3'd0;
            1:phase<=2;
            2:phase<=3;
            3,4:phase<=status==7 ? 3'd5 : 3'd4;
            default:phase<=0;
        endcase
    end
    wire active=cen && !reset;
    wire early=phase==2 || phase==3 || phase==4;
    wire normal=phase==3 || phase==4;
    assign ale=active && phase==1 && clk;
    assign den=active && !aen && (early || phase==5);
    assign dt_r=command==2 || command==6;
    assign mrdc_n=!(active && (command==4 || command==5) && early);
    assign iorc_n=!(active && command==1 && early);
    assign amwc_n=!(active && command==6 && early);
    assign mwtc_n=!(active && command==6 && normal);
    assign aiowc_n=!(active && command==2 && early);
    assign iowc_n=!(active && command==2 && normal);
    assign inta_n=!(active && command==0 && early);
endmodule
