// cli/unown.asm — Layer 3: Unown Standalone Host Executable Wrapper
// Zero libc; emits native ELF64 / Mach-O / PE32+ via std/host_exe.asm.

import "std/host_exe.asm" as host
import "std/os/io.asm" as osio
import "std/os/fs.asm" as osfs
import "std/os/vm.asm" as osvm
import "std/atomic.asm" as satom
import "std/os/sync.asm" as ossync
import "std/os/thread.asm" as osthr
import "std/alloc/seg.asm" as seg
import "std/ds/hashmap.asm" as hm
import "std/hash/fnv.asm" as fnv
import "std/mem.asm" as smem
import "std/fmt.asm" as sfmt
import "std/str.asm" as sstr

import "unown/host/os_bridge.asm" as host_os
import "build/asm/unown/core/hash.asm" as hsh
import "build/asm/unown/core/bignum.asm" as bignum
import "build/asm/unown/core/ast.asm" as ast
import "build/asm/unown/smt2/lexer.asm" as lexer
import "build/asm/unown/proof/drat.asm" as drat
import "build/asm/unown/proof/alethe.asm" as alethe
import "build/asm/unown/proof/fp_eval.asm" as fpeval
import "build/asm/unown/proof/dt_eval.asm" as dteval
import "build/asm/unown/proof/str_eval.asm" as streval
import "build/asm/unown/proof/auflia_eval.asm" as aeval
import "build/asm/unown/proof/model_check.asm" as mchk
import "build/asm/unown/sat/cdcl.asm" as cdcl
import "build/asm/unown/sat/inproc.asm" as inproc
import "build/asm/unown/sat/dimacs.asm" as dimacs
import "build/asm/unown/host/portfolio.asm" as portfolio
import "build/asm/unown/theory/euf.asm" as euf
import "build/asm/unown/theory/bus.asm" as tbus
import "build/asm/unown/theory/dt.asm" as tdt
import "build/asm/unown/theory/bv_blast.asm" as bvb
import "build/asm/unown/theory/fp_blast.asm" as fpb
import "build/asm/unown/theory/array.asm" as tarr
import "build/asm/unown/theory/simplex.asm" as tarith
import "build/asm/unown/theory/nla/poly.asm" as nlapoly
import "build/asm/unown/theory/str.asm" as tstr
import "build/asm/unown/theory/auflia.asm" as tauflia
import "build/asm/unown/theory/ufbv.asm" as tufbv
import "build/asm/unown/opt/omt.asm" as omt
import "build/asm/unown/opt/chc.asm" as chc
import "build/asm/unown/quant/quant.asm" as quant
import "build/asm/unown/smt2/session.asm" as smtsess
import "build/asm/unown/smt2/parser.asm" as smtparse
import "build/asm/cli/main.asm" as climain

org host.ORG_BASE

emit host.header_wx(entry=host._start, text_end=text_end, mem_end=mem_end)
emit host.start_main(entry_fn=main)

main:
	do
		tail_invoke climain.unown_main
	end

emit osio.text
emit osfs.text
emit osvm.text
emit satom.text
emit ossync.text
emit osthr.text
emit seg.text
emit hm.text
emit fnv.text
emit smem.text
emit sfmt.text
emit sstr.text
emit host_os.text

emit hsh.text
emit hsh.rodata
emit bignum.text
emit bignum.rodata
emit ast.text
emit lexer.text
emit drat.text
emit alethe.text
emit alethe.rodata
emit fpeval.text
emit dteval.text
emit dteval.rodata
emit streval.text
emit streval.rodata
emit aeval.text
emit aeval.rodata
emit mchk.text
emit cdcl.text
emit inproc.text
emit dimacs.text
emit portfolio.text
emit euf.text
emit tbus.text
emit tdt.text
emit bvb.text
emit fpb.text
emit tarr.text
emit tarr.rodata
emit tarith.text
emit nlapoly.text
emit nlapoly.rodata
emit tstr.text
emit tauflia.text
emit tufbv.text
emit tufbv.rodata
emit omt.text
emit omt.rodata
emit chc.text
emit quant.text
emit quant.rodata
emit smtsess.text
emit smtsess.rodata
emit smtparse.text
emit smtparse.rodata
emit climain.text
emit climain.rodata

align host.PAGE_SIZE
text_end:
emit host.footer
mem_end: