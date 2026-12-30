# SPDX-License-Identifier: GPL-3.0-or-later
"""Configurable external build tools; no downloads or hardware access."""
import os,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ENV=dict(os.environ)
toolbin=os.environ.get('PALIM_TOOLCHAIN_BIN')
if toolbin:
    base=Path(toolbin).resolve();paths=[str(base)]
    shell=base.parent.parent/'usr/bin'
    if os.name=='nt' and shell.is_dir():paths.append(str(shell))
    ENV['PATH']=os.pathsep.join(paths+[ENV.get('PATH','')])
def prefix(variable,tool):
    if os.environ.get(variable):return Path(os.environ[variable]).resolve()
    found=shutil.which(tool,path=ENV.get('PATH'))
    return Path(found).resolve().parent.parent if found else Path('/unconfigured/'+tool)
VL=prefix('PALIM_VERILATOR_HOME','verilator')
IV=prefix('PALIM_IVERILOG_HOME','iverilog')
QB=Path(os.environ.get('PALIM_QUARTUS_BIN','/unconfigured/quartus'))
MAKE=os.environ.get('PALIM_MAKE') or shutil.which('mingw32-make' if os.name=='nt' else 'make',path=ENV.get('PATH')) or 'make'
ENV['VERILATOR_ROOT']=(VL/'share/verilator').as_posix()
CXXFLAGS='-std=c++20 -DVL_TIME_CONTEXT'+(' -D_GLIBCXX_USE_CXX11_ABI=0' if os.name=='nt' else '')
def executable(stem):return stem+('.exe' if os.name=='nt' else '')
