// SPDX-License-Identifier: GPL-3.0-or-later
// 8086 execution unit with continuous execution and per-instruction clocks.
// ALU, transfers, stack/control, interrupts and REP strings.
// See verification/8086/eu-interface.json for supported forms and limitations.
module palim8086_eu (
    input wire clk, reset, load_state, start, run, intr, nmi, test_busy,
    input wire [223:0] initial_state,
    output reg [223:0] architectural_state,
    output wire idle,
    output reg retired, unsupported, halted, interrupt_taken,
    output reg [1:0] interrupt_kind,
    output reg [7:0] unsupported_opcode,
    output wire [7:0] debug_state,
    input wire queue_valid,
    input wire [2:0] queue_count,
    input wire [7:0] queue_byte,
    input wire [15:0] consume_ip,
    output wire queue_take, queue_first,
    output wire operand_valid, operand_reserve,
    input wire operand_ready,
    output wire operand_write, operand_word, operand_inta, operand_io,
    output wire operand_lock,
    output wire code_segment_load,
    output wire [15:0] code_segment_data,
    output wire [1:0] operand_segment_status,
    output reg [15:0] operand_segment, operand_offset, operand_data,
    input wire response_valid, response_early, bus_idle, bus_tail, fetch_completing,
    input wire [15:0] response_early_data,
    output wire response_early_ready,
    input wire [15:0] response_data,
    output wire response_ready,
    output wire redirect,
    output reg [15:0] target_cs, target_ip
);
    localparam [7:0] STOP=0, DECODE=1, MODRM=2, DISP8=3,
        DISP_LO=4, DISP_HI=5, IMM8=6, IMM_LO=7, IMM_HI=8,
        MOFFS_LO=9, MOFFS_HI=10, READ_REQ=11, READ_WAIT=12,
        ADD_EXEC=13, WRITE_REQ=14, WRITE_WAIT=15,
        JUMP_REL=16, FAR_IP_LO=17, FAR_IP_HI=18, FAR_CS_LO=19,
        FAR_CS_HI=20, BRANCH=21, ADDRESS_READY=22, MOV_EXEC=23,
        SPUSH_SETUP=24, SPUSH_REQ=25, SPUSH_WAIT=26,
        SPOP_SETUP=27, SPOP_REQ=28, SPOP_WAIT=29,
        INDIRECT_EXEC=30, FAR_READ_REQ=31, FAR_READ_WAIT=32,
        IVT_SETUP=33, IVT_IP_REQ=34, IVT_IP_WAIT=35, IVT_CS_REQ=36, IVT_CS_WAIT=37,
        INTA1_REQ=38, INTA1_WAIT=39, INTA2_REQ=40, INTA2_WAIT=41,
        STRING_BEGIN=42, STRING_SRC_REQ=43, STRING_SRC_WAIT=44,
        STRING_DST_REQ=45, STRING_DST_WAIT=46, STRING_WRITE_REQ=47,
        STRING_WRITE_WAIT=48, STRING_ALU=49, STRING_FINISH=50, STRING_BOUNDARY=51, PREFIX_WAIT=52, MICRO_WAIT=53, JCC_FINISH=54, JCC_DRAIN=55, BRANCH_FILL=56, FINISH=57, REDIRECT_CONTINUE=58, FAR_DRAIN=59, INT_DRAIN=60, NEAR_DRAIN=61, CALL_DRAIN=62, FAR_CALL_DRAIN=63,
        EXT_BEGIN=64, EXT_COMMIT=65, SHIFT_STEP=66, MUL_STEP=67, DIV_STEP=68,
        POINTER_REQ=69, POINTER_WAIT=70, IO_REQ=71, IO_WAIT=72, BCD_EXEC=73, WAIT_TEST=74, HALT_DRAIN=75, EVENT_DRAIN=76, ESC_FINISH=77, INTA_GAP=78,
        WAIT_RESTART=79, WAIT_REFETCH=80;
    localparam [3:0] PUSH_GP=0, POP_GP=1, POP_MEMORY=2, CALL_NEAR=3,
        CALL_FAR=4, RETURN_NEAR=5, RETURN_FAR=6, PUSH_FLAGS=7, POP_FLAGS=8,
        PUSH_SEGMENT=9, POP_SEGMENT=10, INTERRUPT_RETURN=11, INTERRUPT_ENTER=12;
    reg [3:0] stack_mode;
    reg [1:0] stack_step;
    reg [15:0] stack_value, stack_return_ip, stack_adjust, pop_segment, pop_offset;
    reg pop_instruction, indirect_instruction;
    reg [2:0] indirect_kind;
    reg [1:0] stack_segment_register;
    // On the NMOS 8086 the interrupt shadow after a MOV or POP to a segment
    // register applies to ES/DS as well as SS (Intel1979 2.6 p2-24);
    // ss_shadow is that gate for every segment register.
    reg nmi_last,nmi_pending,trap_pending,sampled_tf,suppress_tf,ss_shadow,sti_shadow,external_interrupt;
    reg [7:0] interrupt_vector;
    reg [1:0] repeat_mode;
    // A retirement and the next decode can share an edge. The old prefix
    // expires for that new instruction, while an explicitly decoded prefix
    // and all active REP elements retain their normal behavior.
    wire [1:0] decode_repeat_mode=(retired && run) ? 2'd0 : repeat_mode;
    wire string_compare=opcode[2] && opcode[1];
    wire [15:0] string_delta=alu_word ? 16'd2 : 16'd1;
    wire [15:0] string_step=flags[10] ? (alu_word ? 16'hfffe:16'hffff):string_delta;
    wire trap_requested=trap_pending || (retired && sampled_tf && !suppress_tf);
    function automatic condition(input [3:0] code,input oflag,cflag,zflag,sflag,pflag);
        reg result;
        begin
            case(code[3:1])
                0:result=oflag;
                1:result=cflag;
                2:result=zflag;
                3:result=cflag || zflag;
                4:result=sflag;
                5:result=pflag;
                6:result=sflag^oflag;
                default:result=zflag || (sflag^oflag);
            endcase
            condition=result^code[0];
        end
    endfunction
    wire [15:0] completed_data=response_early && response_early_ready ? response_early_data : response_data;
    // Actual queue-write events distinguish reader/bus handoff clocks.
    // These flags never depend on a test identifier or expected result.
    reg code_seen, immediate_high_even, immediate_low_collision;
    reg redirected;
    reg [7:0] redirect_next;
    task automatic redirect_to(input [7:0] next_state);
        begin state<=REDIRECT_CONTINUE;redirect_next<=next_state;end
    endtask
    wire final_push=redirected && (stack_mode==CALL_NEAR ||
        (stack_mode==CALL_FAR && stack_step==1) || (stack_mode==INTERRUPT_ENTER && stack_step==2));
    reg buffered_opcode_valid;
    reg [7:0] buffered_opcode;
    reg [15:0] buffered_ip;
    // A finishing store can read the next opcode while committing its result.
    // Decode on the following edge sees the committed registers, never stale data.
    wire [7:0] decode_byte=buffered_opcode_valid ? buffered_opcode : queue_byte;
    wire [15:0] decode_ip=buffered_opcode_valid ? buffered_ip : consume_ip;
    wire finish_write=(state==IO_WAIT && opcode[1]) || state==WRITE_WAIT || (state==SPUSH_WAIT &&
        (stack_mode==PUSH_GP || stack_mode==PUSH_FLAGS || stack_mode==PUSH_SEGMENT || final_push));
    wire finish_moffs=state==READ_WAIT && (opcode==8'ha0 || opcode==8'ha1 || opcode==8'hd7);
    assign response_early_ready=run && (state==IO_WAIT || state==POINTER_WAIT || (state==FAR_READ_WAIT && indirect_kind==5) || finish_write || finish_moffs || (state==SPOP_WAIT && (stack_mode==POP_GP || stack_mode==POP_SEGMENT || stack_mode==POP_FLAGS || ((stack_mode==RETURN_FAR || stack_mode==INTERRUPT_RETURN) && stack_step==1))));
    wire read_ahead=run && finish_write && response_early &&
        !external_interrupt && !nmi_pending && !(intr && flags[9]) && !(sampled_tf && !suppress_tf);
    assign queue_first=(state==DECODE && !buffered_opcode_valid) || read_ahead;
    reg [7:0] state, timing_next;
    reg [9:0] timing_left;
    task automatic wait_clocks(input [7:0] next_state,input [9:0] clocks);
        begin if(clocks==0) state<=next_state;else begin state<=MICRO_WAIT;timing_next<=next_state;timing_left<=clocks-10'd1;end end
    endtask
    function automatic [3:0] ea_clocks(input [2:0] rm);
        begin case(rm)
            0,3:ea_clocks=7;
            1,2:ea_clocks=8;
            default:ea_clocks=5;
        endcase end
    endfunction
    reg [15:0] gpr[0:7]; // AX CX DX BX SP BP SI DI
    reg [15:0] segment[0:3]; // ES CS SS DS
    reg [15:0] ip, flags, base_offset, pending_flags;
    reg [7:0] opcode, low_byte;
    reg [15:0] source_value, destination_value;
    reg [2:0] destination_register;
    reg memory_destination, override_valid;
    reg direct_address;
    reg alu_instruction, alu_word, suppress_write, preserve_carry;
    reg group_immediate, group_test, group_incdec;
    reg [2:0] alu_operation;
    // Extension engine (shifts, MUL, DIV, AAM). Arithmetic uses one bit per iteration,
    // with no synthesised divider or multiplication table.
    reg [2:0] extension_mode;
    localparam [2:0] EXT_NONE=0, EXT_UNARY=1, EXT_SHIFT=2, EXT_MATH=3, EXT_POINTER=4;
    reg io_instruction,lock_prefix,escape_instruction;
    reg [1:0] memory_segment_status;
    reg [7:0] event_next;
    reg [7:0] shift_left;
    reg [31:0] math_acc, math_shift, math_quotient;
    reg [15:0] math_remainder;
    reg [15:0] math_factor;
    reg [31:0] math_multiplicand;
    reg [5:0] math_left;
    reg math_negative, remainder_negative, math_signed, math_aam;
    wire accumulator_sign=alu_word ? gpr[0][15] : gpr[0][7];
    wire multiplier_sign=alu_word ? destination_value[15] : destination_value[7];
    wire dividend_sign=alu_word ? gpr[2][15] : gpr[0][15];
    wire [31:0] raw_dividend=alu_word ? {gpr[2],gpr[0]} : {16'b0,gpr[0]};
    wire [31:0] positive_dividend=indirect_kind[0] && dividend_sign ?
        (alu_word ? -raw_dividend : {16'b0,16'b0-gpr[0]}) : raw_dividend;
    wire [15:0] positive_divisor=indirect_kind[0] && multiplier_sign ?
        (alu_word ? -destination_value : {8'b0,8'b0-destination_value[7:0]}) : destination_value;
    wire [15:0] dividend_high=alu_word ? positive_dividend[31:16] : {8'b0,positive_dividend[15:8]};
    wire [5:0] signed_multiply_setup=6'd10+((accumulator_sign^multiplier_sign) ? 6'd11 : 6'd0)+
        (accumulator_sign && !multiplier_sign ? 6'd3 : 6'd0)+(accumulator_sign && multiplier_sign ? 6'd1 : 6'd0)-
        (!accumulator_sign && destination_value==(alu_word ? 16'h8000 : 16'h0080) ? 6'd1 : 6'd0);
    wire multiplication_overflow=math_signed ?
        (alu_word ? multiplication_sum>(math_negative ? 32'h8000 : 32'h7fff) : multiplication_sum>(math_negative ? 32'h80 : 32'h7f)) :
        (alu_word ? multiplication_sum[31:16]!=0 : multiplication_sum[31:8]!=0);
    wire division_carry=alu_word ? division_trial[16] : division_trial[8];
    wire [5:0] signed_divide_setup=6'd10-(multiplier_sign ? 6'd1 : 6'd0)+(dividend_sign ? 6'd4 : 6'd0);
    reg [15:0] extension_result, extension_flags;
    wire [15:0] unary_result=indirect_kind==2 ? ~destination_value : -destination_value;
    reg [15:0] unary_flags;
    always @* begin
        unary_flags=flags;
        if(indirect_kind==3) begin
            unary_flags[0]=destination_value!=0;unary_flags[2]=~^unary_result[7:0];
            unary_flags[4]=destination_value[3:0]!=0;unary_flags[6]=destination_value==0;
            unary_flags[7]=alu_word ? unary_result[15] : unary_result[7];
            unary_flags[11]=destination_value==(alu_word ? 16'h8000 : 16'h0080);
        end
    end
    wire [16:0] division_trial={math_remainder,math_quotient[31]};
    wire division_bit=division_trial >= {1'b0,math_factor};
    wire [31:0] division_quotient={math_quotient[30:0],division_bit};
    wire [15:0] division_remainder=division_bit ? division_trial[15:0]-math_factor : division_trial[15:0];
    wire [31:0] multiplication_sum=math_acc+(math_shift[0] ? math_multiplicand : 32'b0);
    wire [31:0] multiplication_negated=-multiplication_sum;
    // Word reads use all three index bits. Byte reads share the same
    // AX/CX/DX/BX selector and use the high index bit to choose a half.
    wire [2:0] gpr_read_address_a=state==DECODE ? decode_byte[2:0] :
                                    {alu_word && queue_byte[2],queue_byte[1:0]};
    wire [15:0] gpr_read_a=gpr[gpr_read_address_a];
    wire [15:0] gpr_read_b=gpr[{alu_word && queue_byte[5],queue_byte[4:3]}];
    wire [7:0] gpr_read_byte_a=queue_byte[2] ? gpr_read_a[15:8] : gpr_read_a[7:0];
    wire [7:0] gpr_read_byte_b=queue_byte[5] ? gpr_read_b[15:8] : gpr_read_b[7:0];
    wire inline_shift=state==MODRM && queue_valid && extension_mode==EXT_SHIFT && !opcode[1] && queue_byte[7:6]==3;
    wire [15:0] shift_input=inline_shift ? (alu_word ? gpr_read_a : {8'b0,gpr_read_byte_a}) : destination_value;
    wire [2:0] shift_kind=inline_shift ? queue_byte[5:3] : indirect_kind;
    function automatic [3:0] popcount8(input [7:0] value);
        begin popcount8=0;for(integer n=0;n<8;n=n+1)popcount8=popcount8+{3'b0,value[n]};end
    endfunction
    reg [15:0] shifted_value,shifted_flags;
    reg shift_carry;
    always @* begin
        shifted_value=shift_input;shift_carry=flags[0];shifted_flags=flags;
        case(shift_kind)
            0:begin shift_carry=alu_word ? shift_input[15] : shift_input[7];shifted_value=alu_word ? {shift_input[14:0],shift_carry} : {8'b0,shift_input[6:0],shift_carry};end
            1:begin shift_carry=shift_input[0];shifted_value=alu_word ? {shift_carry,shift_input[15:1]} : {8'b0,shift_carry,shift_input[7:1]};end
            2:begin shift_carry=alu_word ? shift_input[15] : shift_input[7];shifted_value=alu_word ? {shift_input[14:0],flags[0]} : {8'b0,shift_input[6:0],flags[0]};end
            3:begin shift_carry=shift_input[0];shifted_value=alu_word ? {flags[0],shift_input[15:1]} : {8'b0,flags[0],shift_input[7:1]};end
            4:begin shift_carry=alu_word ? shift_input[15] : shift_input[7];shifted_value=shift_input<<1;end
            // Observed undocumented SETMO / SETMOC; kept distinct from SAL.
            6:begin shift_carry=0;shifted_value=alu_word ? 16'hffff : 16'h00ff;end
            5:begin shift_carry=shift_input[0];shifted_value=shift_input>>1;end
            7:begin shift_carry=shift_input[0];shifted_value=alu_word ? {shift_input[15],shift_input[15:1]} : {8'b0,shift_input[7],shift_input[7:1]};end
        endcase
        if(!alu_word) shifted_value[15:8]=0;
        shifted_flags[0]=shift_carry;
        // OF is defined only for a one-bit count. Carry and SZP follow every
        // real iteration; counts are never masked to five bits on an 8086.
        if(shift_kind==1 || shift_kind==3)
            shifted_flags[11]=alu_word ? shifted_value[15]^shifted_value[14] : shifted_value[7]^shifted_value[6];
        else if(shift_kind==5) shifted_flags[11]=alu_word ? shift_input[15] : shift_input[7];
        else if(shift_kind==7) shifted_flags[11]=0;
        else shifted_flags[11]=(alu_word ? shifted_value[15] : shifted_value[7])^shift_carry;
        // AF is undefined in Intel's documents. The chips clear it, except
        // that a left shift leaves the carry out of bit 3; rotates keep it.
        if(shift_kind>=4) begin
            shifted_flags[4]=shift_kind==4 && shift_input[3];
            shifted_flags[2]=~^shifted_value[7:0];shifted_flags[6]=shifted_value==0;
            shifted_flags[7]=alu_word ? shifted_value[15] : shifted_value[7];
        end
    end
    task automatic divide_error;
        begin interrupt_vector<=0;interrupt_kind<=0;stack_return_ip<=consume_ip;
            alu_word<=1;state<=IVT_SETUP;end
    endtask
    reg mov_immediate, segment_load, effective_address_only, exchange;
    reg [2:0] exchange_register;
    reg [1:0] override_segment;

    wire apply_segment_override=override_valid && !(retired && run);
    wire [15:0] data_segment=apply_segment_override ? segment[override_segment] : segment[3];
    wire [15:0] stack_segment=apply_segment_override ? segment[override_segment] : segment[2];
    function automatic [15:0] address_base(input [2:0] code,input [15:0] bx,bp,si,di);
        begin
            // Select the two base/index operands, then add them in one adder.
            // The clocks of the effective address do not depend on this.
            if(!code[2])address_base=(code[1] ? bp:bx)+(code[0] ? di:si);
            else case(code[1:0])
                0:address_base=si;1:address_base=di;
                2:address_base=bp;default:address_base=bx;
            endcase
        end
    endfunction
    wire inline_alu=state==IMM_HI && queue_valid && alu_instruction && !memory_destination && (!group_immediate || !fetch_completing);
    wire [15:0] alu_source=(inline_alu || (state==IMM_HI && queue_valid && alu_instruction && !memory_destination)) ? {queue_byte,low_byte} : source_value;
    task automatic commit_alu(input [15:0] next_ip);
        begin
            if(!suppress_write) begin
                if(alu_word) gpr[destination_register]<=alu_result;
                else if(destination_register[2]) gpr[{1'b0,destination_register[1:0]}][15:8]<=alu_result[7:0];
                else gpr[{1'b0,destination_register[1:0]}][7:0]<=alu_result[7:0];
            end
            flags<=arithmetic_flags;ip<=next_ip;retired<=1;state<=run ? DECODE : STOP;
        end
    endtask
    wire subtracting=alu_operation==3 || alu_operation==5 || alu_operation==7;
    wire logical_operation=alu_operation==1 || alu_operation==4 || alu_operation==6;
    wire carry_input=(alu_operation==2 || alu_operation==3) && flags[0];
    // Shared add/subtract chain. In 17-bit modular arithmetic inversion of
    // the full zero-extended operand preserves the original borrow bit too.
    wire [16:0] sum = {1'b0,destination_value}+
        ({1'b0,alu_source}^{17{subtracting}})+{16'b0,(carry_input^subtracting)};
    reg [15:0] alu_result;
    always @* begin
        case(alu_operation)
            1:alu_result=destination_value | alu_source;
            4:alu_result=destination_value & alu_source;
            6:alu_result=destination_value ^ alu_source;
            default:alu_result=sum[15:0];
        endcase
    end
    wire destination_sign=alu_word ? destination_value[15] : destination_value[7];
    wire source_sign=alu_word ? alu_source[15] : alu_source[7];
    wire result_sign=alu_word ? alu_result[15] : alu_result[7];
    reg [15:0] arithmetic_flags;
    always @* begin
        arithmetic_flags=flags;
        arithmetic_flags[0]=preserve_carry ? flags[0] : (logical_operation ? 1'b0 : (alu_word ? sum[16] : sum[8]));
        arithmetic_flags[2]=~^alu_result[7:0];
        // AF is architecturally undefined for logical operations; choose zero.
        arithmetic_flags[4]=logical_operation ? 1'b0 : destination_value[4]^alu_source[4]^alu_result[4];
        arithmetic_flags[6]=alu_word ? alu_result==0 : alu_result[7:0]==0;
        arithmetic_flags[7]=result_sign;
        arithmetic_flags[11]=logical_operation ? 1'b0 :
            ((destination_sign^source_sign^!subtracting) & (destination_sign^result_sign));
    end
    assign idle=state==STOP;
    assign debug_state=state;
    wire boundary_interrupt=run && retired && !ss_shadow &&
        (nmi_pending || (intr && flags[9] && !sti_shadow) || trap_requested);
    assign queue_take=!boundary_interrupt && !reset && !load_state && !unsupported &&
        ((state==DECODE && !buffered_opcode_valid) || read_ahead || state==MODRM || state==DISP8 || state==DISP_LO || state==DISP_HI ||
         state==IMM8 || state==IMM_LO || state==IMM_HI || state==MOFFS_LO || state==MOFFS_HI ||
         state==JUMP_REL || state==FAR_IP_LO || state==FAR_IP_HI || state==FAR_CS_LO || state==FAR_CS_HI);
    wire address_reads=!(mov_immediate || effective_address_only || pop_instruction ||
        (extension_mode==EXT_NONE && !escape_instruction && !alu_instruction && memory_destination && !exchange && !indirect_instruction));
    wire flow_drain=state==HALT_DRAIN || state==EVENT_DRAIN || state==WAIT_RESTART ||
        (state==WAIT_REFETCH && queue_valid) || state==CALL_DRAIN || state==FAR_CALL_DRAIN || state==NEAR_DRAIN ||
        (state==MICRO_WAIT && timing_next==CALL_DRAIN) ||
        (indirect_instruction && (indirect_kind==4 || indirect_kind==2) && state==INDIRECT_EXEC) ||
        ((opcode==8'he9 || opcode==8'heb) && (state==JCC_DRAIN || (state==MICRO_WAIT && timing_next==JCC_DRAIN))) ||
        (opcode==8'hea && (state==FAR_DRAIN || (state==MICRO_WAIT && timing_next==FAR_DRAIN)));
    // Reservations stop new prefetch decisions, while committed cycles drain.
    // Far transfers change CS/IP before the last stack cycle; do not flush twice.
    wire stack_reserve=
        (state==MODRM && queue_valid && pop_instruction && queue_byte[7:6]==3 && consume_ip[0]) ||
        (state==SPUSH_SETUP && stack_mode==CALL_FAR && !redirected) ||
        ((stack_mode==RETURN_FAR || stack_mode==INTERRUPT_RETURN) && stack_step>0 &&
         (state==SPOP_SETUP || (state==MICRO_WAIT && timing_next==SPOP_REQ))) ||
        (stack_mode==INTERRUPT_RETURN && stack_step==2 &&
         (state==REDIRECT_CONTINUE || state==SPOP_SETUP || state==SPOP_REQ ||
          (state==MICRO_WAIT && timing_next==SPOP_REQ))) ||
        ((stack_mode==CALL_NEAR || stack_mode==CALL_FAR) && !redirected &&
         state==MICRO_WAIT && timing_next==REDIRECT_CONTINUE) ||
        (stack_mode==CALL_FAR && !redirected && state==SPUSH_WAIT) ||
        (state==SPOP_WAIT && (stack_mode==RETURN_NEAR || stack_mode==RETURN_FAR ||
         (stack_mode==INTERRUPT_RETURN && (stack_step!=2 || (!response_early && !response_valid))))) ||
        (state==MICRO_WAIT && timing_next==SPUSH_REQ && stack_mode==CALL_FAR && !redirected) ||
        (state==SPOP_SETUP && (!pop_instruction || !memory_destination) &&
         stack_mode!=RETURN_FAR && stack_mode!=INTERRUPT_RETURN);
    wire branch_reserve=
        ((state==JCC_DRAIN || (state==MICRO_WAIT && timing_next==JCC_DRAIN)) &&
         (opcode==8'he0 || opcode==8'he1 || opcode==8'he3) && (code_seen || fetch_completing)) ||
        (state==MICRO_WAIT && ((timing_next==JUMP_REL && timing_left==0 &&
         opcode>=8'he0 && opcode<=8'he3 && (queue_valid || fetch_completing)) || timing_next==BRANCH)) ||
        (state==JUMP_REL && opcode==8'heb && (queue_valid || fetch_completing)) ||
        // A taken conditional jump (70-7F, and the 60-6F aliases folded onto
        // them) suspends prefetching like the other relative jumps. Only the
        // first wait clock stays open: the 80C86 traces still start one code
        // fetch two clocks after the displacement is read (SST 74, full queue).
        // Later fetches would only be flushed, so this term keeps a short
        // queue from being refilled before the redirect.
        ((state==JCC_DRAIN || (state==MICRO_WAIT && timing_next==JCC_DRAIN && timing_left<=1)) &&
         opcode[7:4]==4'h7) ||
        // Do not reserve the bus while the displacement itself is starved.
        // Otherwise E8/E9 with only its low byte queued waits forever for HI.
        (((state==IMM_LO && (queue_count>=2 || fetch_completing)) ||
          (state==IMM_HI && (queue_valid || fetch_completing))) &&
         (opcode==8'he8 || opcode==8'he9)) ||
        (state==FAR_CS_HI && opcode==8'hea && (queue_valid || fetch_completing));
    wire io_reserve=(state==DECODE && (buffered_opcode_valid || queue_valid) && decode_byte>=8'hec && decode_byte<=8'hef && !decode_byte[1]) ||
        (io_instruction && ((state==IMM8 && (queue_valid || fetch_completing)) || state==MICRO_WAIT && timing_next==IO_REQ && (!opcode[1] || timing_left<=1)));
    wire data_reserve=io_reserve || (state==MOFFS_HI && !opcode[1] && (queue_valid || fetch_completing)) || (state==ADDRESS_READY && address_reads) ||
        (state==MICRO_WAIT && ((timing_left<=1 && timing_next==WRITE_REQ) ||
         (timing_left==0 && (timing_next==SPOP_REQ ||
          (timing_next==ADDRESS_READY && address_reads) || timing_next==READ_REQ))));
    wire inta_reserve=state==INTA1_REQ || state==INTA1_WAIT || state==INTA_GAP || state==INTA2_REQ || state==INTA2_WAIT;
    assign operand_reserve=flow_drain || stack_reserve || branch_reserve || data_reserve || inta_reserve;
    assign operand_lock=lock_prefix || (exchange && memory_destination && !retired) ||
        state==INTA1_REQ || state==INTA1_WAIT || state==INTA_GAP || state==INTA2_REQ || state==INTA2_WAIT;
    // Undocumented CS loads use the segment datapath, without a branch/flush.
    // Existing queued bytes and an already launched CODE read remain valid.
    wire pop_cs=state==SPOP_WAIT && stack_mode==POP_SEGMENT && stack_segment_register==1 &&
        (response_valid || (response_early && response_early_ready));
    wire mov_cs_register=state==MODRM && queue_valid && opcode==8'h8e &&
        queue_byte[7:6]==3 && queue_byte[4:3]==1;
    wire mov_cs_memory=state==MOV_EXEC && segment_load && destination_register[1:0]==1;
    assign code_segment_load=!reset && !load_state && (pop_cs || mov_cs_register || mov_cs_memory);
    assign code_segment_data=pop_cs ? completed_data : mov_cs_register ? gpr_read_a : source_value;
    wire stack_access=state==SPUSH_REQ || state==SPOP_REQ;
    assign operand_segment_status=operand_io || operand_inta || state==IVT_IP_REQ || state==IVT_CS_REQ ? 2'b10 :
        stack_access ? 2'b01 : memory_segment_status;
    assign operand_io=io_instruction && (state==IO_REQ || state==IO_WAIT);
    assign operand_valid=!reset && !load_state && (state==POINTER_REQ || state==IO_REQ || state==READ_REQ || state==WRITE_REQ || state==SPUSH_REQ || state==SPOP_REQ || state==FAR_READ_REQ || state==IVT_IP_REQ || state==IVT_CS_REQ || state==INTA1_REQ || state==INTA2_REQ || state==STRING_SRC_REQ || state==STRING_DST_REQ || state==STRING_WRITE_REQ);
    assign operand_write=(state==IO_REQ && opcode[1]) || state==WRITE_REQ || state==SPUSH_REQ || state==STRING_WRITE_REQ;
    assign operand_inta=state==INTA1_REQ || state==INTA2_REQ;
    assign operand_word=alu_word && !operand_inta;
    assign response_ready=!reset && !load_state && (state==POINTER_WAIT || state==IO_WAIT || state==READ_WAIT || state==WRITE_WAIT || state==SPUSH_WAIT || state==SPOP_WAIT || state==FAR_READ_WAIT || state==IVT_IP_WAIT || state==IVT_CS_WAIT || state==INTA1_WAIT || state==INTA2_WAIT || state==STRING_SRC_WAIT || state==STRING_DST_WAIT || state==STRING_WRITE_WAIT);
    assign redirect=!reset && !load_state && ((state==BRANCH && !redirected) || state==REDIRECT_CONTINUE);
    integer i;
    always @* begin
        architectural_state=224'b0;
        for(integer n=0;n<8;n=n+1) architectural_state[n*16 +: 16]=gpr[n];
        for(integer n=0;n<4;n=n+1) architectural_state[(n+8)*16 +: 16]=segment[n];
        architectural_state[192 +: 16]=ip;
        architectural_state[208 +: 16]=flags;
    end
    always @(posedge clk) begin
        retired<=0;interrupt_taken<=0;
        if(retired && !halted) lock_prefix<=0;
        nmi_last<=nmi;
        if(nmi && !nmi_last) nmi_pending<=1;
        if(retired && sampled_tf && !suppress_tf) trap_pending<=1;
        if(read_ahead && queue_valid) begin
            buffered_opcode_valid<=1;buffered_opcode<=queue_byte;buffered_ip<=consume_ip;
        end
        if(retired && run) begin
            code_seen<=0;immediate_high_even<=0;immediate_low_collision<=0;redirected<=0;
            override_valid<=0;alu_instruction<=0;suppress_write<=0;preserve_carry<=0;
            extension_mode<=EXT_NONE;io_instruction<=0;lock_prefix<=0;escape_instruction<=0;group_immediate<=0;group_test<=0;group_incdec<=0;mov_immediate<=0;
            segment_load<=0;effective_address_only<=0;exchange<=0;pop_instruction<=0;
            indirect_instruction<=0;stack_step<=0;stack_adjust<=0;repeat_mode<=0;
            sampled_tf<=flags[8];suppress_tf<=0;ss_shadow<=0;sti_shadow<=0;
        end
        if(fetch_completing) code_seen<=1;
        if(reset) begin
            code_seen<=0;immediate_high_even<=0;immediate_low_collision<=0;redirected<=0;redirect_next<=STOP;buffered_opcode_valid<=0;buffered_opcode<=0;buffered_ip<=0;timing_next<=STOP;timing_left<=0;state<=STOP; unsupported<=0; unsupported_opcode<=0;
            halted<=0;interrupt_taken<=0;interrupt_kind<=0;nmi_last<=0;nmi_pending<=0;trap_pending<=0;
            sampled_tf<=0;suppress_tf<=0;ss_shadow<=0;sti_shadow<=0;external_interrupt<=0;interrupt_vector<=0;repeat_mode<=0;
            for(i=0;i<8;i=i+1) gpr[i]<=0; // cleared for determinism; the 8086 leaves them undefined
            for(i=0;i<4;i=i+1) segment[i]<=0;
            segment[1]<=16'hffff;ip<=0;flags<=16'hf002;
            memory_segment_status<=3;event_next<=STOP;extension_result<=0;extension_flags<=0;shift_left<=0;math_acc<=0;math_shift<=0;math_quotient<=0;math_remainder<=0;math_factor<=0;math_multiplicand<=0;math_left<=0;math_negative<=0;remainder_negative<=0;math_signed<=0;math_aam<=0;
            opcode<=0;low_byte<=0;source_value<=0;destination_value<=0;
            alu_instruction<=0;alu_word<=0;suppress_write<=0;preserve_carry<=0;
            extension_mode<=EXT_NONE;io_instruction<=0;lock_prefix<=0;escape_instruction<=0;group_immediate<=0;group_test<=0;group_incdec<=0;alu_operation<=0;
            mov_immediate<=0;segment_load<=0;effective_address_only<=0;exchange<=0;exchange_register<=0;
            stack_mode<=0;stack_step<=0;stack_value<=0;stack_return_ip<=0;stack_adjust<=0;
            pop_segment<=0;pop_offset<=0;pop_instruction<=0;indirect_instruction<=0;indirect_kind<=0;stack_segment_register<=0;
            destination_register<=0;memory_destination<=0;override_valid<=0;override_segment<=0;
            direct_address<=0;base_offset<=0;pending_flags<=0;operand_segment<=0;operand_offset<=0;operand_data<=0;
            target_cs<=0;target_ip<=0;
        end else if(load_state) begin
            for(i=0;i<8;i=i+1) gpr[i]<=initial_state[i*16 +: 16];
            for(i=0;i<4;i=i+1) segment[i]<=initial_state[(i+8)*16 +: 16];
            ip<=initial_state[192 +: 16];flags<=(initial_state[208 +: 16]&16'h0fd5)|16'hf002;
            code_seen<=0;immediate_high_even<=0;immediate_low_collision<=0;redirected<=0;buffered_opcode_valid<=0;state<=STOP;unsupported<=0;unsupported_opcode<=0;override_valid<=0;
            halted<=0;nmi_pending<=0;trap_pending<=0;sampled_tf<=0;suppress_tf<=0;ss_shadow<=0;sti_shadow<=0;external_interrupt<=0;
        end else begin
            case(state)
                REDIRECT_CONTINUE:begin
                    segment[1]<=target_cs;ip<=target_ip;redirected<=1;buffered_opcode_valid<=0;state<=redirect_next;
                end
                FINISH:begin ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;end
                // A code queue write can occupy the far-pointer reader handoff.
                MICRO_WAIT:if(fetch_completing && timing_next==FAR_READ_REQ && indirect_kind==5) timing_left<=timing_left;else if(timing_left==0) state<=timing_next;else timing_left<=timing_left-10'd1;
                // Taken short branches drain the outstanding code cycle before
                // redirect. A newly filled empty queue has a reader handoff clock.
                FAR_DRAIN:if(bus_idle) state<=BRANCH;
                INT_DRAIN:if(bus_idle) wait_clocks(IVT_SETUP,1);
                NEAR_DRAIN:if(bus_tail) state<=BRANCH;
                CALL_DRAIN:if(bus_idle) wait_clocks(REDIRECT_CONTINUE,2);
                FAR_CALL_DRAIN:if(bus_idle) state<=SPUSH_SETUP;
                JCC_DRAIN:if(bus_idle) wait_clocks(BRANCH,2);
                // A retired taken branch is also an interrupt boundary.
                // Honor it before the queue-fill cycle consumes retired; e.g.
                // STI / JMP / CLI must service a pending INTR before CLI.
                BRANCH_FILL:if(boundary_interrupt) begin
                    code_seen<=0;immediate_high_even<=0;immediate_low_collision<=0;
                    redirected<=0;buffered_opcode_valid<=0;state<=STOP;
                end else if(queue_valid) state<=DECODE;
                JCC_FINISH:begin ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;end
                STOP:if((start || run || halted) && !unsupported) begin
                    if(!ss_shadow && (nmi_pending || (intr && flags[9] && !sti_shadow) || trap_requested)) begin
                        halted<=0;external_interrupt<=1;alu_word<=1;stack_step<=0;stack_return_ip<=ip;
                        sampled_tf<=0;suppress_tf<=1;
                        if(nmi_pending) begin interrupt_vector<=2;nmi_pending<=0;interrupt_kind<=2;event_next<=IVT_SETUP;state<=EVENT_DRAIN;end
                        else if(intr && flags[9] && !sti_shadow) begin interrupt_kind<=3;event_next<=INTA1_REQ;state<=EVENT_DRAIN;end
                        else begin interrupt_vector<=1;trap_pending<=0;interrupt_kind<=1;event_next<=IVT_SETUP;state<=EVENT_DRAIN;end
                    end else if(!halted && (start || run)) begin
                    code_seen<=0;immediate_high_even<=0;immediate_low_collision<=0;redirected<=0;sampled_tf<=flags[8];suppress_tf<=0;ss_shadow<=0;sti_shadow<=0;repeat_mode<=0;
                    state<=DECODE;override_valid<=0;alu_instruction<=0;suppress_write<=0;
                    preserve_carry<=0;extension_mode<=EXT_NONE;io_instruction<=0;lock_prefix<=0;escape_instruction<=0;group_immediate<=0;group_test<=0;group_incdec<=0;
                    mov_immediate<=0;segment_load<=0;effective_address_only<=0;exchange<=0;
                    pop_instruction<=0;indirect_instruction<=0;stack_step<=0;stack_adjust<=0;
                    end
                end
                HALT_DRAIN:if(bus_idle) begin halted<=1;retired<=1;state<=STOP;end
                EVENT_DRAIN:if(bus_idle) state<=event_next;
                WAIT_RESTART:if(bus_idle) begin
                    target_cs<=segment[1];target_ip<=stack_return_ip;redirect_to(WAIT_REFETCH);
                end
                WAIT_REFETCH:if(queue_valid) begin
                    // Intel's extra WAIT fetch is a real CODE transfer before
                    // interrupt entry, not a synthetic queue byte or retirement.
                    redirected<=0;state<=EVENT_DRAIN;
                end
                WAIT_TEST:begin
                    if(!test_busy) state<=FINISH;
                    else if(nmi_pending || (intr && flags[9] && !sti_shadow)) begin
                        // WAIT is restartable: saved IP still names its prefix.
                        external_interrupt<=1;alu_word<=1;stack_step<=0;stack_return_ip<=ip;
                        sampled_tf<=0;suppress_tf<=1;
                        if(nmi_pending) begin nmi_pending<=0;interrupt_vector<=2;interrupt_kind<=2;event_next<=IVT_SETUP;end
                        else begin interrupt_kind<=3;event_next<=INTA1_REQ;end
                        state<=WAIT_RESTART;
                    end
                    // Busy WAIT retests TEST and interrupt requests at five-
                    // clock intervals (Intel1979 2.5, WAIT and TEST). The four
                    // intermediate clocks do not consume instruction bytes.
                    else wait_clocks(WAIT_TEST,4);
                end
                ESC_FINISH:state<=FINISH;
                PREFIX_WAIT:state<=DECODE;
                DECODE:if(boundary_interrupt) begin code_seen<=0;immediate_high_even<=0;immediate_low_collision<=0;redirected<=0;buffered_opcode_valid<=0;state<=STOP;end else if(buffered_opcode_valid || queue_valid) begin
                    buffered_opcode_valid<=0;
                    casez(decode_byte)
                        8'hf0,8'hf1:begin lock_prefix<=1;state<=PREFIX_WAIT;end
                        8'hf2,8'hf3:begin repeat_mode<=decode_byte[0] ? 2'd2 : 2'd1;state<=PREFIX_WAIT;end
                        8'h26,8'h2e,8'h36,8'h3e:begin override_valid<=1;override_segment<=decode_byte[4:3];state<=PREFIX_WAIT;end
                        8'b00???0??,8'h84,8'h85,8'h86,8'h87,8'h88,8'h89,8'h8a,8'h8b,8'h8c,8'h8d,8'h8e:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0] || decode_byte==8'h8c || decode_byte==8'h8e;state<=MODRM;
                            segment_load<=decode_byte==8'h8e;effective_address_only<=decode_byte==8'h8d;
                            exchange<=decode_byte[7:1]==7'h43;
                            alu_instruction<=!decode_byte[7] || decode_byte[7:1]==7'h42;
                            alu_operation<=decode_byte[7] ? 3'd4 : decode_byte[5:3];
                            suppress_write<=decode_byte[5:3]==7 || decode_byte[7:1]==7'h42;
                        end
                        8'ha4,8'ha5,8'ha6,8'ha7,8'haa,8'hab,8'hac,8'had,8'hae,8'haf:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0];alu_operation<=5;
                            if(decode_repeat_mode!=0 && gpr[1]==0) wait_clocks(FINISH,5);
                            else if(decode_repeat_mode!=0) wait_clocks(STRING_BEGIN,decode_byte[3:1]==3'b011 ? 10'd10 : decode_byte[3:1]==3'b111 ? 10'd11 : 10'd9);
                            else wait_clocks(STRING_BEGIN,decode_byte[3:1]==3'b111 ? 10'd4 : 10'd2);
                        end
                        8'hc6,8'hc7:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0];mov_immediate<=1;state<=MODRM;
                        end
                        8'h80,8'h81,8'h82,8'h83,8'hf6,8'hf7:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0];alu_instruction<=1;
                            group_immediate<=1;group_test<=decode_byte[7:1]==7'h7b;state<=MODRM;
                        end
                        8'hd0,8'hd1,8'hd2,8'hd3:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0];extension_mode<=EXT_SHIFT;state<=MODRM;
                        end
                        8'hc4,8'hc5:begin opcode<=decode_byte;alu_word<=1;extension_mode<=EXT_POINTER;state<=MODRM;end
                        8'h98:begin gpr[0][15:8]<={8{gpr[0][7]}};state<=FINISH;end
                        8'h99:begin gpr[2]<={16{gpr[0][15]}};wait_clocks(FINISH,gpr[0][15] ? 10'd4 : 10'd3);end
                        8'h27,8'h2f,8'h37,8'h3f:begin opcode<=decode_byte;state<=BCD_EXEC;end
                        8'hd4,8'hd5:begin opcode<=decode_byte;wait_clocks(IMM8,1);end
                        8'hd6:begin gpr[0][7:0]<={8{flags[0]}};wait_clocks(FINISH,flags[0] ? 10'd2 : 10'd1);end
                        8'hd7:begin opcode<=decode_byte;alu_word<=0;operand_segment<=data_segment;memory_segment_status<=apply_segment_override ? (override_segment==0 ? 2'b00 : override_segment==1 ? 2'b10 : override_segment==2 ? 2'b01 : 2'b11) : 2'b11;
                            operand_offset<=gpr[3]+{8'b0,gpr[0][7:0]};wait_clocks(READ_REQ,5);end
                        8'he4,8'he5,8'he6,8'he7,8'hec,8'hed,8'hee,8'hef:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0];io_instruction<=1;operand_segment<=0;
                            operand_offset<=gpr[2];operand_data<=gpr[0];
                            if(decode_byte[3]) wait_clocks(IO_REQ,decode_byte[1] ? 10'd3 : 10'd2);else wait_clocks(IMM8,1);
                        end
                        8'h8f:begin opcode<=decode_byte;alu_word<=1;pop_instruction<=1;state<=MODRM;end
                        8'hfe,8'hff:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0];alu_instruction<=1;
                            group_incdec<=1;preserve_carry<=1;state<=MODRM;
                        end
                        8'b0100????:begin
                            opcode<=decode_byte;alu_word<=1;alu_instruction<=1;preserve_carry<=1;
                            alu_operation<=decode_byte[3] ? 3'd5 : 3'd0;
                            destination_register<=decode_byte[2:0];destination_value<=gpr_read_a;
                            source_value<=1;memory_destination<=0;state<=ADD_EXEC;
                        end
                        8'b00???10?,8'ha8,8'ha9:begin
                            opcode<=decode_byte;destination_register<=0;memory_destination<=0;
                            alu_word<=decode_byte[0];alu_instruction<=1;
                            alu_operation<=decode_byte[7] ? 3'd4 : decode_byte[5:3];
                            suppress_write<=decode_byte[7] || decode_byte[5:3]==7;
                            destination_value<=decode_byte[0] ? gpr[0] : {8'b0,gpr[0][7:0]};
                            wait_clocks(decode_byte[0] ? IMM_LO : IMM8,1);
                        end
                        8'h90,8'h91,8'h92,8'h93,8'h94,8'h95,8'h96,8'h97:begin
                            gpr[0]<=gpr_read_a;gpr[decode_byte[2:0]]<=gpr[0];
                            ip<=decode_ip+16'd1;wait_clocks(FINISH,1);
                        end
                        8'ha0,8'ha1,8'ha2,8'ha3:begin
                            opcode<=decode_byte;alu_word<=decode_byte[0];operand_segment<=data_segment;memory_segment_status<=apply_segment_override ? (override_segment==0 ? 2'b00 : override_segment==1 ? 2'b10 : override_segment==2 ? 2'b01 : 2'b11) : 2'b11;wait_clocks(MOFFS_LO,1);
                        end
                        8'hb0,8'hb1,8'hb2,8'hb3,8'hb4,8'hb5,8'hb6,8'hb7:begin
                            opcode<=decode_byte;destination_register<=decode_byte[2:0];wait_clocks(IMM8,1);
                        end
                        8'hb8,8'hb9,8'hba,8'hbb,8'hbc,8'hbd,8'hbe,8'hbf:begin
                            opcode<=decode_byte;destination_register<=decode_byte[2:0];wait_clocks(IMM_LO,1);
                        end
                        8'b01010???:begin
                            opcode<=decode_byte;alu_word<=1;stack_mode<=PUSH_GP;
                            stack_value<=decode_byte[2:0]==4 ? gpr[4]-16'd2 : gpr_read_a;state<=SPUSH_SETUP;
                        end
                        8'b01011???:begin
                            opcode<=decode_byte;alu_word<=1;stack_mode<=POP_GP;
                            destination_register<=decode_byte[2:0];state<=SPOP_SETUP;
                        end
                        8'h06,8'h0e,8'h16,8'h1e:begin
                            opcode<=decode_byte;alu_word<=1;stack_mode<=PUSH_SEGMENT;
                            stack_value<=segment[decode_byte[4:3]];state<=SPUSH_SETUP;
                        end
                        8'h07,8'h0f,8'h17,8'h1f:begin
                            opcode<=decode_byte;alu_word<=1;stack_mode<=POP_SEGMENT;
                            stack_segment_register<=decode_byte[4:3];state<=SPOP_SETUP;
                        end
                        8'hcc,8'hce:begin
                            opcode<=decode_byte;alu_word<=1;interrupt_kind<=0;
                            if(decode_byte==8'hcc || flags[11]) begin
                                interrupt_vector<=decode_byte==8'hcc ? 8'd3 : 8'd4;
                                stack_return_ip<=decode_ip+16'd1;wait_clocks(IVT_SETUP,decode_byte==8'hce ? 10'd9 : 10'd8);
                            end else begin ip<=decode_ip+16'd1;wait_clocks(FINISH,2);end
                        end
                        8'hcd:begin opcode<=decode_byte;alu_word<=1;interrupt_kind<=0;wait_clocks(IMM8,1);end
                        8'hcf:begin opcode<=decode_byte;alu_word<=1;stack_mode<=INTERRUPT_RETURN;state<=SPOP_SETUP;end
                        8'h9b:begin opcode<=decode_byte;state<=WAIT_TEST;end
                        8'hd8,8'hd9,8'hda,8'hdb,8'hdc,8'hdd,8'hde,8'hdf:begin
                            opcode<=decode_byte;alu_word<=1;escape_instruction<=1;state<=MODRM;
                        end
                        8'hf4:begin opcode<=decode_byte;ip<=decode_ip+16'd1;state<=HALT_DRAIN;end
                        8'hf5,8'hf8,8'hf9,8'hfa,8'hfb,8'hfc,8'hfd:begin
                            case(decode_byte)
                                8'hf5:flags[0]<=!flags[0];
                                8'hf8:flags[0]<=0;
                                8'hf9:flags[0]<=1;
                                8'hfa:flags[9]<=0;
                                8'hfb:begin flags[9]<=1;sti_shadow<=1;end
                                8'hfc:flags[10]<=0;
                                8'hfd:flags[10]<=1;
                                default:begin end
                            endcase
                            ip<=decode_ip+16'd1;state<=FINISH;
                        end
                        8'h9c:begin opcode<=decode_byte;alu_word<=1;stack_mode<=PUSH_FLAGS;stack_value<=flags;state<=SPUSH_SETUP;end
                        8'h9d:begin opcode<=decode_byte;alu_word<=1;stack_mode<=POP_FLAGS;state<=SPOP_SETUP;end
                        8'h9e:begin flags<=(flags&16'hff2a)|({8'b0,gpr[0][15:8]}&16'h00d5);ip<=decode_ip+16'd1;wait_clocks(FINISH,2);end
                        8'h9f:begin gpr[0][15:8]<=flags[7:0];ip<=decode_ip+16'd1;state<=FINISH;end
                        8'hc0,8'hc2,8'hc8,8'hca:begin opcode<=decode_byte|8'h02;alu_word<=1;stack_mode<=decode_byte[3] ? RETURN_FAR : RETURN_NEAR;wait_clocks(IMM_LO,1);end
                        8'hc1,8'hc3,8'hc9,8'hcb:begin opcode<=decode_byte|8'h02;alu_word<=1;stack_mode<=decode_byte[3] ? RETURN_FAR : RETURN_NEAR;state<=SPOP_SETUP;end
                        8'he8,8'he9:begin opcode<=decode_byte;alu_word<=1;wait_clocks(IMM_LO,1);end
                        8'b011?????,8'he0,8'he1,8'he2,8'he3,8'heb:begin opcode<=decode_byte[7:5]==3'b011 ? decode_byte|8'h10 : decode_byte;target_cs<=segment[1];wait_clocks(JUMP_REL,(decode_byte>=8'he0 && decode_byte<=8'he3) ? 10'd3 : 10'd1);end
                        8'hea,8'h9a:begin opcode<=decode_byte;alu_word<=1;wait_clocks(FAR_IP_LO,1);end
                        default:begin unsupported<=1;unsupported_opcode<=decode_byte;state<=STOP;end
                    endcase
                end
                MODRM:if(queue_valid) begin
                    direct_address<=queue_byte[7:6]==0 && queue_byte[2:0]==6;
                    exchange_register<=queue_byte[2:0];
                    indirect_kind<=opcode==8'hff && queue_byte[5:3]==7 ? 3'd6 : queue_byte[5:3];
                    if(opcode==8'hff && queue_byte[5:3]>=2) begin
                        indirect_instruction<=1;preserve_carry<=0;alu_instruction<=0;
                    end
                    destination_register<=extension_mode==EXT_SHIFT || group_immediate || group_incdec || mov_immediate || pop_instruction ? queue_byte[2:0] :
                        ((opcode[1] || effective_address_only || extension_mode==EXT_POINTER) ? queue_byte[5:3] : queue_byte[2:0]);
                    memory_destination<=queue_byte[7:6]!=3 && (extension_mode==EXT_SHIFT || group_immediate || group_incdec || mov_immediate || exchange || pop_instruction || (!opcode[1] && extension_mode!=EXT_POINTER));
                    source_value<=group_incdec ? 16'd1 : (alu_word ? gpr_read_b : {8'b0,gpr_read_byte_b});
                    destination_value<=alu_word ? gpr_read_b : {8'b0,gpr_read_byte_b};
                    if(opcode==8'h8c) source_value<=segment[queue_byte[4:3]];
                    if(group_immediate) begin
                        alu_operation<=group_test ? 3'd4 : queue_byte[5:3];
                        suppress_write<=group_test || queue_byte[5:3]==7;
                    end
                    if(group_test && queue_byte[5:3]>=2) begin
                        extension_mode<=queue_byte[5:3]<4 ? EXT_UNARY : EXT_MATH;
                        group_immediate<=0;alu_instruction<=0;suppress_write<=0;
                    end
                    if(extension_mode==EXT_SHIFT) shift_left<=opcode[1] ? gpr[1][7:0] : 8'd1;
                    if(group_incdec) alu_operation<=queue_byte[3] ? 3'd5 : 3'd0;
                    if((effective_address_only && queue_byte[7:6]==3) || (extension_mode==EXT_POINTER && queue_byte[7:6]==3) || (group_incdec && queue_byte[5:4]!=0 && opcode!=8'hff) || (opcode==8'hff && (queue_byte[5:3]==3 || queue_byte[5:3]==5) && queue_byte[7:6]==3)) begin
                        unsupported<=1;unsupported_opcode<=opcode;state<=STOP;
                    end else if(queue_byte[7:6]==3) begin
                        if(escape_instruction) begin ip<=consume_ip+16'd1;retired<=1;state<=run ? DECODE : STOP;end
                        else if(pop_instruction) begin stack_mode<=POP_GP;state<=SPOP_SETUP;end
                        else if(opcode==8'hff && queue_byte[5:3]>=2) begin
                            source_value<=queue_byte[2:0]==4 && queue_byte[5:3]>=6 ? gpr[4]-16'd2 : gpr_read_a;
                            state<=INDIRECT_EXEC;
                        end else begin
                        if(extension_mode==EXT_SHIFT || group_immediate || group_incdec || mov_immediate || !opcode[1])
                            destination_value<=alu_word ? gpr_read_a : {8'b0,gpr_read_byte_a};
                        else source_value<=alu_word ? gpr_read_a : {8'b0,gpr_read_byte_a};
                        if(opcode>=8'h88 && opcode<=8'h8e && opcode!=8'h8d) begin
                            if(opcode==8'h8c) gpr[queue_byte[2:0]]<=segment[queue_byte[4:3]];
                            else if(opcode==8'h8e) begin
                                segment[queue_byte[4:3]]<=gpr_read_a;
                                ss_shadow<=1;suppress_tf<=1;
                            end
                            else if(alu_word) gpr[opcode[1] ? queue_byte[5:3] : queue_byte[2:0]]<=(opcode[1] ? gpr_read_a : gpr_read_b);
                            else if(opcode[1] ? queue_byte[5] : queue_byte[2])
                                gpr[{1'b0,(opcode[1] ? queue_byte[4:3] : queue_byte[1:0])}][15:8]<=(opcode[1] ? gpr_read_byte_a : gpr_read_byte_b);
                            else gpr[{1'b0,(opcode[1] ? queue_byte[4:3] : queue_byte[1:0])}][7:0]<=(opcode[1] ? gpr_read_byte_a : gpr_read_byte_b);
                            ip<=consume_ip+16'd1;retired<=1;state<=run ? DECODE : STOP;
                        end else if(inline_shift) begin
                            if(alu_word) gpr[queue_byte[2:0]]<=shifted_value;
                            else if(queue_byte[2]) gpr[{1'b0,queue_byte[1:0]}][15:8]<=shifted_value[7:0];
                            else gpr[{1'b0,queue_byte[1:0]}][7:0]<=shifted_value[7:0];
                            flags<=shifted_flags;ip<=consume_ip+16'd1;retired<=1;state<=run ? DECODE : STOP;
                        end else if(extension_mode==EXT_SHIFT || (group_test && queue_byte[5:3]>=2)) state<=EXT_BEGIN;
                        else if(exchange) wait_clocks(MOV_EXEC,1);
                        else if(group_test) wait_clocks(alu_word ? IMM_LO : IMM8,1);
                        else state<=group_immediate || mov_immediate ? ((alu_word && opcode!=8'h83) ? IMM_LO : IMM8) : (alu_instruction ? ADD_EXEC : MOV_EXEC);
                        end
                    end
                    else begin
                        memory_segment_status<=apply_segment_override ? (override_segment==0 ? 2'b00 : override_segment==1 ? 2'b10 : override_segment==2 ? 2'b01 : 2'b11) :
                            (queue_byte[2:0]==2 || queue_byte[2:0]==3 || (queue_byte[2:0]==6 && queue_byte[7:6]!=0)) ? 2'b01 : 2'b11;
                        operand_segment<=queue_byte[2:0]==2 || queue_byte[2:0]==3 ||
                            (queue_byte[2:0]==6 && queue_byte[7:6]!=0) ? stack_segment : data_segment;
                        base_offset<=queue_byte[7:6]==0 && queue_byte[2:0]==6 ? 16'b0 :
                            address_base(queue_byte[2:0],gpr[3],gpr[5],gpr[6],gpr[7]);
                        if(queue_byte[7:6]==1) wait_clocks(DISP8,{6'd0,ea_clocks(queue_byte[2:0])}-10'd2);
                        else if(queue_byte[7:6]==2) wait_clocks(DISP_LO,{6'd0,ea_clocks(queue_byte[2:0])}-10'd2);
                        else if(queue_byte[2:0]==6) wait_clocks(DISP_LO,1);
                        else begin
                            operand_offset<=address_base(queue_byte[2:0],gpr[3],gpr[5],gpr[6],gpr[7]);
                            wait_clocks(ADDRESS_READY,{6'd0,ea_clocks(queue_byte[2:0])}-10'd2);
                        end
                    end
                end
                DISP8:if(queue_valid) begin operand_offset<=base_offset+{{8{queue_byte[7]}},queue_byte};wait_clocks(ADDRESS_READY,3);end
                DISP_LO:if(queue_valid) begin low_byte<=queue_byte;state<=DISP_HI;end
                // Word displacement assembly overlaps a code-queue write except
                // for its final handoff clock. This schedule is inferred from SST;
                // it has not been measured on an NMOS part.
                DISP_HI:if(queue_valid) begin operand_offset<=base_offset+{queue_byte,low_byte};wait_clocks(ADDRESS_READY,direct_address ? 10'd1 : (fetch_completing && !effective_address_only && !mov_immediate && !pop_instruction && opcode!=8'h8c ? 10'd3 : 10'd2));end
                ADDRESS_READY:begin
                    if(pop_instruction) begin
                        pop_segment<=operand_segment;pop_offset<=operand_offset;stack_mode<=POP_MEMORY;state<=SPOP_SETUP;
                    end else if(mov_immediate) begin if(alu_word) wait_clocks(IMM_LO,1);else wait_clocks(IMM8,1);end
                    else if(effective_address_only) begin source_value<=operand_offset;state<=MOV_EXEC;end
                    else if(extension_mode==EXT_NONE && !escape_instruction && !alu_instruction && memory_destination && !exchange && !indirect_instruction) begin operand_data<=source_value;wait_clocks(WRITE_REQ,opcode==8'h8c ? 10'd3 : 10'd4);end
                    else state<=READ_REQ;
                end
                IMM8:if(queue_valid) begin
                    if(io_instruction) begin operand_offset<={8'b0,queue_byte};wait_clocks(IO_REQ,opcode[1] ? 10'd4 : 10'd2);end
                    else if(opcode==8'hd4 || opcode==8'hd5) begin source_value<={8'b0,queue_byte};state<=BCD_EXEC;end
                    else if(opcode==8'hcd) begin interrupt_vector<=queue_byte;stack_return_ip<=consume_ip+16'd1;wait_clocks(INT_DRAIN,3);end
                    else if(mov_immediate) begin
                        source_value<={8'b0,queue_byte};operand_data<={8'b0,queue_byte};if(memory_destination) wait_clocks(WRITE_REQ,alu_word ? 10'd2 : 10'd3);else state<=MOV_EXEC;
                    end else if(alu_instruction) begin
                        source_value<=opcode==8'h83 ? {{8{queue_byte[7]}},queue_byte} : {8'b0,queue_byte};
                        if(memory_destination && suppress_write) wait_clocks(ADD_EXEC,1);else state<=ADD_EXEC;
                    end
                    else begin
                        if(destination_register[2]) gpr[{1'b0,destination_register[1:0]}][15:8]<=queue_byte;
                        else gpr[{1'b0,destination_register[1:0]}][7:0]<=queue_byte;
                        ip<=consume_ip+16'd1;state<=FINISH;
                    end
                end
                IMM_LO:if(queue_valid) begin immediate_low_collision<=fetch_completing; low_byte<=queue_byte;state<=IMM_HI;end
                IMM_HI:if(queue_valid) begin
                    immediate_high_even<=!consume_ip[0];
                    if(opcode==8'he8 || opcode==8'he9) begin
                        target_cs<=segment[1];target_ip<=consume_ip+16'd1+{queue_byte,low_byte};
                        if(opcode==8'he8) begin stack_mode<=CALL_NEAR;stack_value<=consume_ip+16'd1;redirect_next<=SPUSH_SETUP;wait_clocks(CALL_DRAIN,1);end
                        else wait_clocks(JCC_DRAIN,1);
                    end else if(opcode==8'hc2 || opcode==8'hca) begin stack_adjust<={queue_byte,low_byte};state<=SPOP_SETUP;end
                    else if(mov_immediate) begin source_value<={queue_byte,low_byte};operand_data<={queue_byte,low_byte};if(!memory_destination && opcode==8'hc7 && !fetch_completing) begin gpr[destination_register]<={queue_byte,low_byte};ip<=consume_ip+16'd1;retired<=1;state<=run ? DECODE : STOP;end else if(memory_destination) wait_clocks(WRITE_REQ,immediate_low_collision ? 10'd3 : 10'd2);else state<=MOV_EXEC;end
                    else if(alu_instruction) begin source_value<={queue_byte,low_byte};if(inline_alu) commit_alu(consume_ip+16'd1);else state<=ADD_EXEC;end
                    else begin gpr[destination_register]<={queue_byte,low_byte};ip<=consume_ip+16'd1;retired<=1;state<=run ? DECODE : STOP;end
                end
                MOFFS_LO:if(queue_valid) begin low_byte<=queue_byte;state<=MOFFS_HI;end
                MOFFS_HI:if(queue_valid) begin
                    operand_offset<={queue_byte,low_byte};
                    operand_data<=opcode[0] ? gpr[0] : {8'b0,gpr[0][7:0]};
                    wait_clocks(opcode[1] ? WRITE_REQ : READ_REQ,opcode[1] ? 10'd2 : 10'd1);
                end
                READ_REQ:if(operand_ready) state<=READ_WAIT;
                READ_WAIT:if(response_valid || (response_early && response_early_ready)) begin
                    if(escape_instruction) state<=FINISH;
                    else if(extension_mode==EXT_POINTER) begin
                        source_value<=response_data;operand_offset<=operand_offset+16'd2;wait_clocks(POINTER_REQ,4);
                    end else if(extension_mode!=EXT_NONE) begin destination_value<=alu_word ? response_data : {8'b0,response_data[7:0]};state<=EXT_BEGIN;end
                    else if(indirect_instruction) begin
                        if(indirect_kind==3 || indirect_kind==5) begin
                            target_ip<=response_data;operand_offset<=operand_offset+16'd2;wait_clocks(FAR_READ_REQ,indirect_kind==5 ? 10'd4 : 10'd3);
                        end else begin source_value<=response_data;state<=INDIRECT_EXEC;end
                    end else if(exchange) begin destination_value<=response_data;operand_data<=source_value;wait_clocks(WRITE_REQ,6);end
                    else if(alu_instruction) begin
                        if(memory_destination) destination_value<=alu_word ? response_data : {8'b0,response_data[7:0]};
                        else source_value<=alu_word ? response_data : {8'b0,response_data[7:0]};
                        if(group_immediate || mov_immediate) wait_clocks((alu_word && opcode!=8'h83) ? IMM_LO : IMM8,1);
                        else if(suppress_write || !memory_destination) wait_clocks(ADD_EXEC,1);
                        else state<=ADD_EXEC;
                    end
                    else if(opcode[7:4]==4'h8) begin source_value<=response_data;state<=MOV_EXEC;end
                    else begin
                        if(alu_word) gpr[0]<=response_early ? response_early_data : response_data;
                        else gpr[0][7:0]<=response_early ? response_early_data[7:0] : response_data[7:0];
                        ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;
                    end
                end
                POINTER_REQ:if(operand_ready) state<=POINTER_WAIT;
                POINTER_WAIT:if(response_valid || response_early && response_early_ready) begin
                    gpr[destination_register]<=source_value;segment[opcode[0] ? 3 : 0]<=completed_data;ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;
                end
                IO_REQ:if(operand_ready) state<=IO_WAIT;
                IO_WAIT:if(response_valid || response_early && response_early_ready) begin
                    if(!opcode[1]) begin if(alu_word) gpr[0]<=completed_data;else gpr[0][7:0]<=completed_data[7:0];end
                    ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;
                end
                EXT_BEGIN:begin
                    extension_flags<=flags;
                    if(extension_mode==EXT_UNARY) begin
                        extension_result<=unary_result;extension_flags<=unary_flags;
                        if(memory_destination) state<=EXT_COMMIT;
                        else begin
                            if(alu_word) gpr[destination_register]<=unary_result;
                            else if(destination_register[2]) gpr[{1'b0,destination_register[1:0]}][15:8]<=unary_result[7:0];
                            else gpr[{1'b0,destination_register[1:0]}][7:0]<=unary_result[7:0];
                            flags<=unary_flags;ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;
                        end
                    end else if(extension_mode==EXT_SHIFT) begin
                        if(shift_left==0) begin extension_result<=destination_value;wait_clocks(EXT_COMMIT,memory_destination ? 10'd7 : 10'd3);end
                        else if(opcode[1]) wait_clocks(SHIFT_STEP,memory_destination ? 10'd10 : 10'd6);
                        else state<=SHIFT_STEP;
                    end else begin
                        math_aam<=0;math_signed<=indirect_kind[0];
                        math_negative<=indirect_kind[0] && ((alu_word ? gpr[0][15] : gpr[0][7]) ^ (alu_word ? destination_value[15] : destination_value[7]));
                        remainder_negative<=indirect_kind[0] && (alu_word ? gpr[2][15] : gpr[0][15]);
                        math_factor<=indirect_kind[0] && (alu_word ? destination_value[15] : destination_value[7]) ? (alu_word ? -destination_value : {8'b0,8'b0-destination_value[7:0]}) : destination_value;
                        if(!indirect_kind[1]) begin
                            math_acc<=0;math_left<=alu_word ? 6'd16 : 6'd8;
                            math_shift<=indirect_kind[0] && (alu_word ? gpr[0][15] : gpr[0][7]) ? (alu_word ? {16'b0,16'b0-gpr[0]} : {24'b0,8'b0-gpr[0][7:0]}) : (alu_word ? {16'b0,gpr[0]} : {24'b0,gpr[0][7:0]});
                            math_multiplicand<=indirect_kind[0] && (alu_word ? destination_value[15] : destination_value[7]) ? (alu_word ? {16'b0,16'b0-destination_value} : {24'b0,8'b0-destination_value[7:0]}) : {16'b0,destination_value};
                            wait_clocks(MUL_STEP,10'd17+(indirect_kind[0] ? {4'b0,signed_multiply_setup} : 10'd0));
                        end else if(positive_divisor==0 || dividend_high>=positive_divisor) begin
                            interrupt_vector<=0;interrupt_kind<=0;stack_return_ip<=consume_ip;alu_word<=1;
                            wait_clocks(IVT_SETUP,10'd14+(indirect_kind[0] ? {4'b0,signed_divide_setup} : 10'd0));
                        end
                        else begin
                            math_left<=alu_word ? 6'd16 : 6'd8;math_remainder<=dividend_high;
                            math_quotient<=alu_word ? {positive_dividend[15:0],16'b0} : {positive_dividend[7:0],24'b0};
                            math_negative<=indirect_kind[0] && ((alu_word ? gpr[2][15] : gpr[0][15]) ^ (alu_word ? destination_value[15] : destination_value[7])) ^ (indirect_kind[0] && repeat_mode!=0);
                            wait_clocks(DIV_STEP,10'd12+(indirect_kind[0] ? {4'b0,signed_divide_setup} : 10'd0));
                        end
                    end
                end
                SHIFT_STEP:begin
                    destination_value<=shifted_value;flags<=shifted_flags;
                    shift_left<=shift_left-8'd1;
                    if(shift_left==1) begin extension_result<=shifted_value;extension_flags<=shifted_flags;state<=EXT_COMMIT;end
                    else wait_clocks(SHIFT_STEP,3);
                end
                MUL_STEP:begin
                    math_acc<=multiplication_sum;math_shift<=math_shift>>1;math_multiplicand<=math_multiplicand<<1;
                    math_left<=math_left-6'd1;
                    if(math_left==1) begin
                        if(alu_word) begin gpr[0]<=math_negative ? multiplication_negated[15:0] : multiplication_sum[15:0];gpr[2]<=math_negative ? multiplication_negated[31:16] : multiplication_sum[31:16];end
                        else gpr[0]<=math_negative ? multiplication_negated[15:0] : multiplication_sum[15:0];
                        flags[0]<=multiplication_overflow;flags[11]<=multiplication_overflow;
                        wait_clocks(FINISH,10'd5+{9'b0,math_shift[0]}+{9'b0,!multiplication_overflow});
                    end else wait_clocks(MUL_STEP,math_shift[0] ? 10'd6 : 10'd5);
                end
                DIV_STEP:begin
                    math_remainder<=division_remainder;math_quotient<=division_quotient;math_left<=math_left-6'd1;
                    if(math_left==1) begin
                        if(math_aam) begin
                            gpr[0]<={division_quotient[7:0],division_remainder[7:0]};
                            flags[2]<=~^division_remainder[7:0];flags[6]<=division_remainder[7:0]==0;flags[7]<=division_remainder[7];wait_clocks(FINISH,10'd7+{9'b0,division_bit}-{9'b0,division_carry}+(division_bit ? 10'd2 : 10'd0));
                        // 8086 IDIV rejects magnitude 80h/8000h even for a
                        // negative quotient (Intel 1979 table 2-9, SST cases).
                        end else if(division_quotient > (math_signed ? (alu_word ? 32'h7fff : 32'h7f) : (alu_word ? 32'hffff : 32'hff))) begin
                            interrupt_vector<=0;interrupt_kind<=0;stack_return_ip<=consume_ip;alu_word<=1;
                            wait_clocks(IVT_SETUP,10'd16+{9'b0,division_bit}-{9'b0,division_carry}+(division_bit ? 10'd2 : 10'd0));
                        end
                        else begin
                            if(alu_word) begin gpr[0]<=math_negative ? -division_quotient[15:0] : division_quotient[15:0];gpr[2]<=remainder_negative ? -division_remainder[15:0] : division_remainder[15:0];end
                            else begin gpr[0][7:0]<=math_negative ? -division_quotient[7:0] : division_quotient[7:0];gpr[0][15:8]<=remainder_negative ? -division_remainder[7:0] : division_remainder[7:0];end
                            wait_clocks(FINISH,10'd7+{9'b0,division_bit}-{9'b0,division_carry}+(division_bit ? 10'd2 : 10'd0)+(math_signed ? 10'd11 : 10'd0));
                        end
                    end else wait_clocks(DIV_STEP,10'd7+{9'b0,division_bit}-{9'b0,division_carry});
                end
                EXT_COMMIT:begin
                    if(memory_destination) begin operand_data<=extension_result;pending_flags<=extension_flags;alu_instruction<=1;if(extension_mode==EXT_UNARY) wait_clocks(WRITE_REQ,2);else if(!opcode[1]) wait_clocks(WRITE_REQ,1);else state<=WRITE_REQ;end
                    else begin
                        if(alu_word) gpr[destination_register]<=extension_result;
                        else if(destination_register[2]) gpr[{1'b0,destination_register[1:0]}][15:8]<=extension_result[7:0];
                        else gpr[{1'b0,destination_register[1:0]}][7:0]<=extension_result[7:0];
                        flags<=extension_flags;state<=FINISH;
                    end
                end
                BCD_EXEC:begin : decimal_adjust
                    reg [15:0] adjusted;
                    reg adjust_low,adjust_high;
                    adjusted=gpr[0];adjust_low=gpr[0][3:0]>9 || flags[4];
                    // Observed AF-dependent 8086 threshold, unlike later x86.
                    adjust_high=gpr[0][7:0]>(flags[4] ? 8'h9f : 8'h99) || flags[0];
                    case(opcode)
                        8'h27,8'h2f:begin
                            if(adjust_low) adjusted[7:0]=opcode[3] ? adjusted[7:0]-8'd6 : adjusted[7:0]+8'd6;
                            if(adjust_high) adjusted[7:0]=opcode[3] ? adjusted[7:0]-8'h60 : adjusted[7:0]+8'h60;
                            flags[4]<=adjust_low;flags[0]<=adjust_high;
                        end
                        8'h37,8'h3f:begin
                            if(adjust_low) begin
                                adjusted[7:0]=opcode[3] ? adjusted[7:0]-8'd6 : adjusted[7:0]+8'd6;
                                adjusted[15:8]=opcode[3] ? adjusted[15:8]-8'd1 : adjusted[15:8]+8'd1;
                            end
                            adjusted[7:4]=0;flags[4]<=adjust_low;flags[0]<=adjust_low;
                        end
                        8'hd5:begin adjusted={8'b0,gpr[0][7:0]+gpr[0][15:8]*source_value[7:0]};end
                        default:begin end
                    endcase
                    if(opcode==8'hd4) begin
                        if(source_value==0) begin flags[2]<=1;flags[6]<=1;flags[7]<=0;interrupt_vector<=0;interrupt_kind<=0;stack_return_ip<=consume_ip;alu_word<=1;wait_clocks(IVT_SETUP,11);end
                        else begin math_aam<=1;math_factor<=source_value;math_quotient<={gpr[0][7:0],24'b0};math_remainder<=0;math_left<=8;wait_clocks(DIV_STEP,8);end
                    end else begin
                        gpr[0]<=adjusted;
                        if(opcode!=8'h37 && opcode!=8'h3f) begin flags[2]<=~^adjusted[7:0];flags[6]<=adjusted[7:0]==0;flags[7]<=adjusted[7];end
                        if(opcode==8'hd5) wait_clocks(FINISH,10'd54+{6'b0,popcount8(source_value[7:0])});
                        else if(opcode==8'h37 || opcode==8'h3f) wait_clocks(FINISH,adjust_low ? 10'd5 : 10'd6);
                        else wait_clocks(FINISH,1);
                    end
                end
                ADD_EXEC:begin
                    if(suppress_write) begin flags<=arithmetic_flags;ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;end
                    else if(memory_destination) begin
                        operand_data<=alu_result;pending_flags<=arithmetic_flags;wait_clocks(WRITE_REQ,group_incdec ? 10'd3 : group_immediate ? ((opcode==8'h81 && immediate_high_even) ? 10'd1 : 10'd3) : 10'd4);
                    end else begin
                        if(alu_word) gpr[destination_register]<=alu_result;
                        else if(destination_register[2]) gpr[{1'b0,destination_register[1:0]}][15:8]<=alu_result[7:0];
                        else gpr[{1'b0,destination_register[1:0]}][7:0]<=alu_result[7:0];
                        flags<=arithmetic_flags;ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;
                    end
                end
                MOV_EXEC:begin
                    if(segment_load) begin
                        segment[destination_register[1:0]]<=source_value;
                        ss_shadow<=1;suppress_tf<=1;
                    end
                    else if(alu_word) gpr[destination_register]<=source_value;
                    else if(destination_register[2]) gpr[{1'b0,destination_register[1:0]}][15:8]<=source_value[7:0];
                    else gpr[{1'b0,destination_register[1:0]}][7:0]<=source_value[7:0];
                    if(exchange) begin
                        if(alu_word) gpr[exchange_register]<=destination_value;
                        else if(exchange_register[2]) gpr[{1'b0,exchange_register[1:0]}][15:8]<=destination_value[7:0];
                        else gpr[{1'b0,exchange_register[1:0]}][7:0]<=destination_value[7:0];
                    end
                    ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;
                end
                WRITE_REQ:if(operand_ready) state<=WRITE_WAIT;
                WRITE_WAIT:if(response_valid || (response_early && response_early_ready)) begin
                    if(alu_instruction) flags<=pending_flags;
                    if(exchange) begin
                        if(alu_word) gpr[destination_register]<=destination_value;
                        else if(destination_register[2]) gpr[{1'b0,destination_register[1:0]}][15:8]<=destination_value[7:0];
                        else gpr[{1'b0,destination_register[1:0]}][7:0]<=destination_value[7:0];
                    end
                    ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;
                end
                JUMP_REL:if(queue_valid) begin
                    target_ip<=consume_ip+16'd1+{{8{queue_byte[7]}},queue_byte};
                    if(opcode[7:4]==4'h7) begin
                        if(condition(opcode[3:0],flags[11],flags[0],flags[6],flags[7],flags[2])) wait_clocks(JCC_DRAIN,3);
                        else state<=JCC_FINISH;
                    end else if(opcode>=8'he0 && opcode<=8'he3) begin
                        if(opcode!=8'he3) gpr[1]<=gpr[1]-16'd1;
                        if(opcode==8'he3 ? gpr[1]==0 : (gpr[1]!=1 && (opcode==8'he2 || (opcode==8'he1 ? flags[6] : !flags[6])))) begin if(opcode==8'he0 || opcode==8'he1 || opcode==8'he3) wait_clocks(JCC_DRAIN,3);else wait_clocks(BRANCH,5);end
                        else state<=JCC_FINISH;
                    end else wait_clocks(JCC_DRAIN,2);
                end
                FAR_IP_LO:if(queue_valid) begin low_byte<=queue_byte;state<=FAR_IP_HI;end
                FAR_IP_HI:if(queue_valid) begin target_ip<={queue_byte,low_byte};state<=FAR_CS_LO;end
                FAR_CS_LO:if(queue_valid) begin low_byte<=queue_byte;state<=FAR_CS_HI;end
                FAR_CS_HI:if(queue_valid) begin
                    target_cs<={queue_byte,low_byte};
                    if(opcode==8'h9a) begin
                        stack_mode<=CALL_FAR;stack_return_ip<=consume_ip+16'd1;stack_value<=segment[1];state<=FAR_CALL_DRAIN;
                    end else wait_clocks(FAR_DRAIN,1);
                end
                INDIRECT_EXEC:begin
                    target_cs<=segment[1];target_ip<=source_value;
                    if(indirect_kind==6) begin stack_mode<=PUSH_GP;stack_value<=source_value;state<=SPUSH_SETUP;end
                    else if(indirect_kind==2) begin stack_mode<=CALL_NEAR;stack_value<=consume_ip;redirect_next<=SPUSH_SETUP;wait_clocks(CALL_DRAIN,1);end
                    else state<=NEAR_DRAIN;
                end
                FAR_READ_REQ:if(operand_ready) state<=FAR_READ_WAIT;
                FAR_READ_WAIT:if(response_valid || (response_early && response_early_ready)) begin
                    target_cs<=completed_data;
                    if(indirect_kind==3) begin
                        stack_mode<=CALL_FAR;stack_return_ip<=consume_ip;stack_value<=segment[1];state<=SPUSH_SETUP;
                    end else state<=BRANCH;
                end
                SPUSH_SETUP:begin
                    operand_segment<=segment[2];operand_offset<=gpr[4]-16'd2;operand_data<=stack_value;wait_clocks(SPUSH_REQ,redirected ? 10'd2 :
                        stack_mode==CALL_FAR ? (indirect_instruction ? 10'd3 : 10'd1) :
                        stack_mode==INTERRUPT_ENTER ? (stack_step==0 ? 10'd1 : 10'd3) : (indirect_instruction && !memory_destination) ? (override_valid ? 10'd2 : consume_ip[0] ? 10'd3 : 10'd4) :
                        indirect_instruction && memory_destination ? 10'd3 : 10'd4);
                end
                SPUSH_REQ:if(operand_ready) state<=SPUSH_WAIT;
                SPUSH_WAIT:if(response_valid || (response_early && response_early_ready)) begin
                    gpr[4]<=gpr[4]-16'd2;
                    if(final_push) begin
                        ip<=target_ip;segment[1]<=target_cs;
                        if(external_interrupt) begin interrupt_taken<=1;external_interrupt<=0;state<=STOP;end
                        else begin retired<=1;state<=run ? DECODE : STOP;end
                    end else if(stack_mode==INTERRUPT_ENTER && stack_step<2) begin
                        stack_step<=stack_step+2'd1;stack_value<=stack_step==0 ? segment[1] : stack_return_ip;
                        if(stack_step==1) begin redirect_next<=SPUSH_SETUP;wait_clocks(REDIRECT_CONTINUE,2);end
                        else state<=SPUSH_SETUP;
                    end else if(stack_mode==CALL_FAR && stack_step==0) begin
                        stack_step<=1;stack_value<=stack_return_ip;redirect_next<=SPUSH_SETUP;wait_clocks(REDIRECT_CONTINUE,2);
                    end else if(stack_mode==CALL_NEAR || stack_mode==CALL_FAR || stack_mode==INTERRUPT_ENTER) state<=BRANCH;
                    else begin ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;end
                end
                SPOP_SETUP:begin operand_segment<=segment[2];operand_offset<=gpr[4];wait_clocks(SPOP_REQ,(pop_instruction && memory_destination) ? 10'd2 : ((stack_mode==RETURN_FAR || stack_mode==INTERRUPT_RETURN) && stack_step==0 && opcode!=8'hca) ? 10'd3 : ((stack_mode==RETURN_FAR || stack_mode==INTERRUPT_RETURN) && stack_step==1) ? 10'd2 : 10'd1);end
                SPOP_REQ:if(operand_ready) state<=SPOP_WAIT;
                SPOP_WAIT:if(response_valid || (response_early && response_early_ready)) begin
                    gpr[4]<=gpr[4]+16'd2;
                    case(stack_mode)
                        POP_MEMORY:begin operand_segment<=pop_segment;operand_offset<=pop_offset;operand_data<=completed_data;wait_clocks(WRITE_REQ,3);end
                        RETURN_NEAR:begin target_cs<=segment[1];target_ip<=completed_data;gpr[4]<=gpr[4]+16'd2+stack_adjust;if(opcode==8'hc2) wait_clocks(BRANCH,1);else state<=BRANCH;end
                        INTERRUPT_RETURN:begin
                            if(stack_step==0) begin target_ip<=completed_data;stack_step<=1;state<=SPOP_SETUP;end
                            else if(stack_step==1) begin target_cs<=completed_data;stack_step<=2;redirect_to(SPOP_SETUP);end
                            else begin flags<=(completed_data&16'h0fd5)|16'hf002;sti_shadow<=completed_data[9];state<=BRANCH;end
                        end
                        RETURN_FAR:begin
                            if(stack_step==0) begin target_ip<=completed_data;stack_step<=1;state<=SPOP_SETUP;end
                            else begin target_cs<=completed_data;gpr[4]<=gpr[4]+16'd2+stack_adjust;state<=BRANCH;end
                        end
                        default:begin
                            if(stack_mode==POP_FLAGS) flags<=(completed_data&16'h0fd5)|16'hf002;
                            else if(stack_mode==POP_SEGMENT) begin
                                segment[stack_segment_register]<=completed_data;
                                ss_shadow<=1;suppress_tf<=1;
                            end
                            else gpr[destination_register]<=completed_data;
                            if(opcode==8'h8f) state<=FINISH;
                            else begin ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;end
                        end
                    endcase
                end
                STRING_BEGIN:begin
                    if(repeat_mode!=0 && gpr[1]==0) begin ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;end
                    else if(opcode==8'haa || opcode==8'hab) begin
                        operand_segment<=segment[0];memory_segment_status<=0;operand_offset<=gpr[7];operand_data<=gpr[0];state<=STRING_WRITE_REQ;
                    end else if(opcode==8'hae || opcode==8'haf) begin
                        destination_value<=alu_word ? gpr[0] : {8'b0,gpr[0][7:0]};
                        operand_segment<=segment[0];memory_segment_status<=0;operand_offset<=gpr[7];state<=STRING_DST_REQ;
                    end else begin operand_segment<=data_segment;memory_segment_status<=apply_segment_override ? (override_segment==0 ? 2'b00 : override_segment==1 ? 2'b10 : override_segment==2 ? 2'b01 : 2'b11) : 2'b11;operand_offset<=gpr[6];if(string_compare && repeat_mode==0 && bus_idle && !code_seen) wait_clocks(STRING_SRC_REQ,1);else state<=STRING_SRC_REQ;end
                end
                STRING_SRC_REQ:if(operand_ready) state<=STRING_SRC_WAIT;
                STRING_SRC_WAIT:if(response_valid) begin
                    if(opcode==8'hac || opcode==8'had) begin
                        if(alu_word) gpr[0]<=response_data;else gpr[0][7:0]<=response_data[7:0];
                        wait_clocks(STRING_FINISH,repeat_mode!=0 ? 10'd4 : 10'd1);
                    end else begin
                        operand_segment<=segment[0];memory_segment_status<=0;operand_offset<=gpr[7];
                        if(opcode==8'ha4 || opcode==8'ha5) begin operand_data<=response_data;wait_clocks(STRING_WRITE_REQ,1);end
                        else begin destination_value<=alu_word ? response_data : {8'b0,response_data[7:0]};wait_clocks(STRING_DST_REQ,2);end
                    end
                end
                STRING_DST_REQ:if(operand_ready) state<=STRING_DST_WAIT;
                STRING_DST_WAIT:if(response_valid) begin source_value<=alu_word ? response_data : {8'b0,response_data[7:0]};state<=STRING_ALU;end
                STRING_ALU:begin flags<=arithmetic_flags;state<=STRING_FINISH;end
                STRING_WRITE_REQ:if(operand_ready) state<=STRING_WRITE_WAIT;
                STRING_WRITE_WAIT:if(response_valid) state<=STRING_FINISH;
                STRING_FINISH:begin
                    if(!opcode[3] || opcode==8'hac || opcode==8'had) gpr[6]<=gpr[6]+string_step;
                    if(opcode!=8'hac && opcode!=8'had) gpr[7]<=gpr[7]+string_step;
                    if(repeat_mode!=0) gpr[1]<=gpr[1]-16'd1;
                    if(repeat_mode!=0 && gpr[1]!=1 && (!string_compare || (repeat_mode==2 ? flags[6] : !flags[6]))) state<=STRING_BOUNDARY;
                    else if(opcode==8'hac || opcode==8'had || repeat_mode==0 && !string_compare) begin ip<=consume_ip;retired<=1;state<=run ? DECODE : STOP;end
                    // A comparison that already stops repetition does not pay
                    // the extra CX-exhaustion clock, even when both end together.
                    else if(string_compare && repeat_mode!=0)
                        wait_clocks(FINISH,gpr[1]==1 && (repeat_mode==2 ? flags[6] : !flags[6]) ? 10'd2 : 10'd1);
                    else state<=FINISH;
                end
                STRING_BOUNDARY:begin
                    if(nmi_pending || (intr && flags[9]) || sampled_tf) begin
                        // NMOS remembers only the prefix immediately before
                        // the one-byte string primitive, not the whole chain
                        // (Intel1979 2.7 p2-42 and AP-67 pA-27).
                        external_interrupt<=1;alu_word<=1;stack_step<=0;stack_return_ip<=consume_ip-16'd2;suppress_tf<=1;sampled_tf<=0;
                        if(nmi_pending) begin interrupt_vector<=2;nmi_pending<=0;interrupt_kind<=2;event_next<=IVT_SETUP;state<=EVENT_DRAIN;end
                        else if(intr && flags[9]) begin interrupt_kind<=3;state<=INTA1_REQ;end
                        else begin interrupt_vector<=1;interrupt_kind<=1;state<=IVT_SETUP;end
                    end else if(opcode==8'hac || opcode==8'had) state<=STRING_BEGIN;
                    else wait_clocks(STRING_BEGIN,string_compare ? (opcode[3] ? 10'd5 : 10'd4) : 10'd1);
                end
                IVT_SETUP:begin
                    operand_segment<=0;operand_offset<={6'b0,interrupt_vector,2'b0};alu_word<=1;state<=IVT_IP_REQ;
                end
                IVT_IP_REQ:if(operand_ready) state<=IVT_IP_WAIT;
                IVT_IP_WAIT:if(response_valid) begin target_ip<=response_data;operand_offset<=operand_offset+16'd2;wait_clocks(IVT_CS_REQ,1);end
                IVT_CS_REQ:if(operand_ready) state<=IVT_CS_WAIT;
                IVT_CS_WAIT:if(response_valid) begin
                    target_cs<=response_data;stack_mode<=INTERRUPT_ENTER;stack_step<=0;stack_value<=flags;
                    flags[9:8]<=0;state<=SPUSH_SETUP;
                end
                INTA1_REQ:if(operand_ready) state<=INTA1_WAIT;
                // Three idle clocks is the typical example in Intel 1979
                // figure 4-19, not a universal NMOS/stepping guarantee.
                INTA1_WAIT:if(response_valid) state<=INTA_GAP;
                INTA_GAP:state<=INTA2_REQ;
                INTA2_REQ:if(operand_ready) state<=INTA2_WAIT;
                INTA2_WAIT:if(response_valid) begin interrupt_vector<=response_data[7:0];state<=IVT_SETUP;end
                BRANCH:begin
                    buffered_opcode_valid<=0;
                    segment[1]<=target_cs;ip<=target_ip;state<=run && !external_interrupt ? BRANCH_FILL : STOP;
                    if(external_interrupt) begin interrupt_taken<=1;external_interrupt<=0;end
                    else retired<=1;
                end
                default:begin unsupported<=1;state<=STOP;end
            endcase
        end
    end
endmodule
