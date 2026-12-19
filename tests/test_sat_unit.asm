// tests/test_sat_unit.asm — Standalone Host Executable for M1 L1 SAT/DRAT Unit Tests

import "std/host_exe.asm" as host
import "std/os/io.asm" as osio
import "std/os/fs.asm" as osfs
import "std/os/vm.asm" as osvm
import "std/alloc/seg.asm" as seg
import "std/mem.asm" as smem
import "std/atomic.asm" as satom
import "std/fmt.asm" as sfmt

import "unown/host/os_bridge.asm" as host_os
import "build/asm/unown/proof/drat.asm" as drat
import "build/asm/unown/sat/cdcl.asm" as cdcl
import "build/asm/tests/test_sat_unit.asm" as tmain

org host.ORG_BASE

emit host.header_wx(entry=host._start, text_end=text_end, mem_end=mem_end)
emit host.start_main(entry_fn=main)

main:
	do
		tail_invoke tmain.test_main
	end

emit osio.text
emit osfs.text
emit osvm.text
emit seg.text
emit smem.text
emit satom.text
emit sfmt.text
emit host_os.text

emit drat.text
emit cdcl.text
emit tmain.text
emit tmain.rodata

align host.PAGE_SIZE
text_end:
emit host.footer
mem_end: