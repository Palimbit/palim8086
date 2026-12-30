// SPDX-License-Identifier: GPL-3.0-or-later
// Early firmware boundary probe; no peripheral emulation or system wiring.
#define PALIM8086_LAB_NO_MAIN
#include "cpu_isolated_test.cpp"
#include <fstream>
#include <iterator>
#include "pc1512_early_board.hpp"

struct Boundary {std::string reason;};
struct BootLab:Lab {
    bool stop_writes;
    EarlyBoard* board;
    std::vector<std::array<unsigned,6>> accesses;
    BootLab(unsigned wait,unsigned async,bool writes,const std::vector<unsigned char>& image,EarlyBoard* fixture=nullptr)
      :Lab(wait,async,0,0,&image),stop_writes(writes),board(fixture){}
    void external_write(bool is_io,unsigned a,unsigned value)override{
        if(board && is_io)board->write(a,value);
    }
    void external_access(unsigned now)override{
        auto r=state();accesses.push_back({now,address,lanes,clocks,r[9],r[12]});
        if(now==3)throw Boundary{"unmodeled_INTA"};
        if(board && (now==2 || now==5)){
            // Validate all active lanes before providing any input byte.
            for(unsigned lane=0;lane<2;lane++)if(lanes&(1U<<lane)){
                unsigned a=((address&~1U)+lane)&65535;
                if(now==2 ? !board->can_read(a) : !board->can_write(a))throw Boundary{"unmodeled_IO"};
            }
            if(now==2)for(unsigned lane=0;lane<2;lane++)if(lanes&(1U<<lane)){
                unsigned a=((address&~1U)+lane)&65535;io[a]=board->read(a);
            }
        }else if(now==2 || (now==5 && stop_writes))throw Boundary{"unmodeled_IO"};
        if(now==1 || now==4){
            for(unsigned lane=0;lane<2;lane++)if(lanes&(1U<<lane)){
                unsigned a=((address&~1U)+lane)&1048575;
                if(a>=0xfc000){if(now==4)throw Boundary{"ROM_write"};}
                else if(a>=0x80000)throw Boundary{"unmapped_memory"};
            }
        }
    }
    std::string boot(unsigned budget){
        auto r=state();need(r[9]==0xffff && r[12]==0,"not at physical reset vector");
        need(!d.state_load && d.queue_count==0,"boot must begin without state or queue injection");
        expected_queue.clear();epoch=fetch_epoch=0;tracking=true;d.prefetch_enable=1;d.run=1;
        unsigned until=clocks+budget;
        try{
            while(clocks<until){step();if(d.halted)return "HLT";}
        }catch(const Boundary& stop){return stop.reason;}
        return "watchdog";
    }
};
int main(int argc,char**argv){
    try{
        need(argc==7 || argc==9 || argc==10,"expected image wait async policy clock_budget RAM_fill [links printer_upper [NVR_fixture]]");
        unsigned wait=std::stoul(argv[2]),async=std::stoul(argv[3]),budget=std::stoul(argv[5]),fill=std::stoul(argv[6]);
        need(wait<=64 && async<=1 && budget>=1 && budget<=4000000 && fill<=255,"invalid boot configuration");
        std::string policy=argv[4];need(policy=="first-IO" || policy=="first-read" || policy=="early-board" || policy=="early-nvr","invalid boundary policy");
        need((policy=="early-board" && argc==9) || (policy=="early-nvr" && argc==10) || ((policy=="first-IO" || policy=="first-read") && argc==7),"wrong explicit fixture inputs");
        EarlyBoard board(argc>=9?std::stoul(argv[7]):0,argc>=9?std::stoul(argv[8]):0);
        if(policy=="early-nvr"){
            std::ifstream nvr_stream(argv[9],std::ios::binary);need(bool(nvr_stream),"cannot open NVR fixture");
            std::vector<unsigned char> nvr((std::istreambuf_iterator<char>(nvr_stream)),{});need(nvr.size()==64,"NVR fixture must have64bytes");
            std::copy(nvr.begin(),nvr.end(),board.nvr.begin());board.nvr_enabled=true;
        }
        std::ifstream stream(argv[1],std::ios::binary);need(bool(stream),"cannot open ROM");
        std::vector<unsigned char> rom((std::istreambuf_iterator<char>(stream)),{});need(rom.size()==16384,"ROM must have 16384 bytes");
        std::vector<unsigned char> image(1<<20,255);std::fill(image.begin(),image.begin()+0x80000,fill);
        std::copy(rom.begin(),rom.end(),image.begin()+0xfc000);
        BootLab lab(wait,async,policy=="first-IO",image,argc>=9?&board:nullptr);auto reset_state=lab.state();
        std::string reason=lab.boot(budget);
        std::cout<<"{\"schema\":\"pc1512-early-ROS-pin-observation-v1\",\"stop\":\""<<reason<<"\",\"reset_regs\":";
        registers_json(reset_state);std::cout<<",\"regs\":";registers_json(lab.state());
        std::cout<<",\"clocks\":"<<lab.clocks<<",\"queue_checks\":"<<lab.queue_checks<<",\"retired\":"<<lab.retire.size()
          <<",\"memory_writes\":"<<lab.mem_writes<<",\"IO_writes\":"<<lab.io_writes<<",\"IO_reads\":"<<lab.io_reads
          <<",\"retire\":[";
        for(unsigned i=0;i<lab.retire.size();i++){if(i)std::cout<<',';registers_json(lab.retire[i]);}
        std::cout<<"],\"accesses\":[";
        for(unsigned i=0;i<lab.accesses.size();i++){
            if(i)std::cout<<',';std::cout<<'[';for(unsigned j=0;j<6;j++)std::cout<<(j?",":"")<<lab.accesses[i][j];std::cout<<']';
        }
        std::cout<<"],\"completed_operand_bytes\":[";
        for(unsigned i=0;i<lab.bytes.size();i++){
            auto b=lab.bytes[i];std::cout<<(i?",":"")<<'['<<b[0]<<','<<b[1]<<','<<b[2]<<']';
        }
        std::cout<<"],\"state_load_used\":false,\"POST_qualified\":false,\"outputs_are_recording_only\":"<<(!lab.board && !lab.stop_writes?"true":"false")
          <<",\"early_board\":{\"enabled\":"<<(lab.board?"true":"false")<<",\"links\":"<<board.links<<",\"printer_upper\":"<<board.printer_inputs
          <<",\"reads\":"<<board.reads<<",\"writes\":"<<board.writes<<",\"nmi_enable\":"<<board.nmi_enabled()<<",\"fdc_select\":"<<board.fdc_select
          <<",\"fdc_reset\":"<<board.fdc_reset()<<",\"fdc_dma_irq_gate\":"<<board.fdc_dma_irq_gate()<<",\"motor0\":"<<board.motor0_selected()
          <<",\"motor1\":"<<board.motor1_selected()<<",\"uart_MCR_record\":"<<board.uart_mcr_record
          <<",\"NVR_fixture_enabled\":"<<board.nvr_enabled<<",\"RTC_index\":"<<board.rtc_index<<",\"effects\":[";
        for(unsigned i=0;i<board.effects.size();i++){
            std::cout<<(i?",":"")<<'[';for(unsigned j=0;j<8;j++)std::cout<<(j?",":"")<<board.effects[i][j];std::cout<<']';
        }
        std::cout<<"]}}\n";
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 2;}
}
