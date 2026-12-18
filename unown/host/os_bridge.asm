// unown/host/os_bridge.asm — Layer 2: Cross-OS Hydro FFI Bridge over std/os/{io,fs,vm}.asm
// Emits 0 bytes on import. Pin-safe (never touches abi.s5 / r15 / x28 / x18).

module_version 0, 1, 0

import "std/os/io.asm" as osio
import "std/os/fs.asm" as osfs
import "std/os/vm.asm" as osvm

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
end
