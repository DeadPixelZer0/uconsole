import ctypes as c
lib=c.CDLL('/usr/lib/aarch64-linux-gnu/plymouth/script.so')
lib.script_parse_file.restype=c.c_void_p
assert lib.script_parse_file(b'theme/darksecklabz.script')
print('Plymouth parser passed')
