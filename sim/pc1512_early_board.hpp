// SPDX-License-Identifier: GPL-3.0-or-later
// Bounded fixture from Amstrad TR1 sections1.3,1.6.3,1.10.3,1.12,1.13.
// Only printer inputs and initial output latches. No full UART or765 model.
struct EarlyBoard {
    unsigned links,printer_inputs,nmi_control=0,fdc_select=0,uart_mcr_record=0;
    unsigned reads=0,writes=0;
    bool nvr_enabled=false,printer_enabled=true;
    unsigned rtc_index=0;
    std::array<unsigned char,64> nvr{};
    std::vector<std::array<unsigned,8>> effects;
    EarlyBoard(unsigned options,unsigned printer):links(options),printer_inputs(printer){
        need(options<=7 && printer<=248 && !(printer&7),"invalid early-board inputs");
    }
    bool can_read(unsigned port)const{
        unsigned p=port&1023;return (printer_enabled && p==0x379) || (nvr_enabled && p==0x71 && (rtc_index==0x0d || rtc_index>=0x14));
    }
    bool can_write(unsigned port)const{
        unsigned p=port&1023;return p==0xa0 || p==0x3f2 || p==0x3fc || (nvr_enabled && p==0x70);
    }
    unsigned read(unsigned port){
        need(can_read(port),"unmodeled early-board input");reads++;
        return (port&1023)==0x379 ? printer_inputs|links : nvr[rtc_index];
    }
    void write(unsigned port,unsigned value){
        need(can_write(port),"unmodeled early-board output");writes++;
        switch(port&1023){
            case 0xa0:nmi_control=value&128;break;
            case 0x3f2:fdc_select=value&63;break;
            case 0x3fc:uart_mcr_record=value;break; // record only; no UART effects
            case 0x70:rtc_index=value&63;break;
        }
        effects.push_back({port&1023,value,unsigned(nmi_enabled()),fdc_select,unsigned(fdc_reset()),
                           unsigned(fdc_dma_irq_gate()),unsigned(motor0_selected()),unsigned(motor1_selected())});
    }
    bool nmi_enabled()const{return nmi_control!=0;}
    bool fdc_reset()const{return !(fdc_select&4);}
    bool fdc_dma_irq_gate()const{return fdc_select&8;}
    bool motor0_selected()const{return (fdc_select&3)==0 && (fdc_select&16);}
    bool motor1_selected()const{return (fdc_select&3)==1 && (fdc_select&32);}
};
