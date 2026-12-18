// unown/host/os_bridge.asm — Layer 2: Cross-OS Hydro FFI Bridge over std/os/{io,fs,vm}.asm
// Emits 0 bytes on import. Pin-safe (never touches abi.s5 / r15 / x28 / x18).

module_version 0, 1, 0

import "std/os/io.asm" as osio
import "std/os/fs.asm" as osfs
import "std/os/vm.asm" as osvm
import "std/alloc/seg.asm" as seg

// hydro: function read_fd(fd: i64, dst: *u8, len: usize): isize
contract read_fd
	inputs    abi.arg0, abi.arg1, abi.arg2
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 256
	stack_net 0
end

// hydro: function write_all(fd: i64, ptr: *const u8, len: usize): i64
contract write_all
	inputs    abi.arg0, abi.arg1, abi.arg2
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 256
	stack_net 0
end

// hydro: function file_size(path: *const u8): i64
contract file_size
	inputs    abi.arg0
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 320
	stack_net 0
end

// hydro: function read_file(path: *const u8, dst: *u8, limit: usize): isize
contract read_file
	inputs    abi.arg0, abi.arg1, abi.arg2
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 320
	stack_net 0
end

// hydro: function vm_alloc(size: usize): *u8
contract vm_alloc
	inputs    abi.arg0
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 128
	stack_net 0
end

// hydro: function vm_remap(ptr: *u8, old_size: usize, new_size: usize): *u8
contract vm_remap
	inputs    abi.arg0, abi.arg1, abi.arg2
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 192
	stack_net 0
end

// hydro: function vm_free(ptr: *u8, size: usize): i64
contract vm_free
	inputs    abi.arg0, abi.arg1
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 128
	stack_net 0
end

// hydro: function write_file(path: *const u8, src: *const u8, len: usize): i64
contract write_file
	inputs    abi.arg0, abi.arg1, abi.arg2
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 320
	stack_net 0
end

contract _host_alloc_pages
	inputs    abi.arg0, abi.arg1
	outputs   abi.ret0, abi.ret1
	clobbers  abi.volatile_gp, flags
	stack_max 128
	stack_net 0
end

contract _host_free_pages
	inputs    abi.arg0, abi.arg1, abi.arg2
	outputs   none
	clobbers  abi.volatile_gp, flags
	stack_max 128
	stack_net 0
end

// hydro: function host_seg_init(a: *seg.SegAlloc): bool
contract host_seg_init
	inputs    abi.arg0
	outputs   abi.ret0
	clobbers  abi.volatile, abi.syscall_clobbers, flags
	stack_max 384
	stack_net 0
end

region text, align=16

align 4
read_fd:
	do
		frame save abi.lr, align 16
			invoke osio.read
		end
	end
	ret

align 4
write_all:
	do
		frame save abi.lr, align 16
			invoke osio.write_all
		end
	end
	ret

align 4
file_size:
	do
		frame save abi.lr, align 16
			invoke osfs.file_size
		end
	end
	ret

align 4
read_file:
	do
		frame save abi.lr, align 16
			invoke osfs.read_file_buf
		end
	end
	ret

align 4
vm_alloc:
	do
		frame save abi.lr, align 16
			invoke osvm.alloc_rw
		end
	end
	ret

align 4
vm_remap:
	do
		frame save abi.lr, align 16
			invoke osvm.remap
		end
	end
	ret

align 4
vm_free:
	do
		frame save abi.lr, align 16
			invoke osvm.free
		end
	end
	ret

align 4
write_file:
	do
		frame save abi.lr, align 16
			invoke osfs.write_file_all
		end
	end
	ret

align 4
_host_alloc_pages:
	do
		let min_in @ abi.arg1
		let actual @ abi.s0
		let a0 @ abi.arg0
		let r0 @ abi.ret0, r1 @ abi.ret1
		let t0 @ abi.t0

		frame save abi.lr, abi.s0, align 16
			// Overflow guard before rounding up to 64 KiB boundary
			movi @t0, 0xFFFFFFFFFFFF0000
			if min_in >u t0 then
				r0 = 0
				r1 = 0
				goto .done
			end
			actual = min_in
			movi @t0, 65535
			actual += t0
			movi @t0, -65536
			actual &= t0
			movi @t0, 1048576
			if actual <u t0 then
				actual := t0
			end
			a0 := actual
			invoke osvm.alloc_rw
			if r0 == 0 then
				r1 = 0
			else
				r1 := actual
			end
			.done:
		end
	end
	ret

align 4
_host_free_pages:
	do
		let a0 @ abi.arg0, a1 @ abi.arg1, a2 @ abi.arg2
		frame save abi.lr, align 16
			a0 := a1
			a1 := a2
			invoke osvm.free
		end
	end
	ret

align 4
host_seg_init:
	do
		let a_in @ abi.arg0
		let a @ abi.s0
		let a0 @ abi.arg0, a1 @ abi.arg1, a2 @ abi.arg2, a3 @ abi.arg3
		let t0 @ abi.t0

		frame save abi.lr, abi.s0, locals(hooks: u8[24]), align 16
			a := a_in
			addr_stack @a3, frame.hooks
			t0 = 0
			mem64[a3 + seg.SegHooks.ctx] = t0
			addr.near @t0, _host_alloc_pages
			mem64[a3 + seg.SegHooks.alloc_pages] = t0
			addr.near @t0, _host_free_pages
			mem64[a3 + seg.SegHooks.free_pages] = t0
			a0 := a
			a1 = 0
			a2 = 0
			invoke seg.seg_init
		end
	end
	ret
end
