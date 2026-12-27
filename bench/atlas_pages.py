"""Limited decoder for the hash-checked ATLAS prefixes in fetch.py only.

Supports the Compact headers, PLAIN / dictionary values and level streams
in the selected Snappy-compressed v1 data pages. All other uses unsupported.
"""
import ctypes
from ctypes.util import find_library
import io
import struct

import numpy as np


def check(ok,reason='unexpected ATLAS encoding'):
    if not ok:
        raise ValueError(reason)


class Compact:
    def __init__(self,buf):
        self.buf = io.BytesIO(buf)

    def exact(self,n):
        check(0<=n<=1<<22)
        r = self.buf.read(n)
        check(len(r)==n,'end of page')
        return r

    def byte(self):
        return self.exact(1)[0]

    def vint(self):
        value = 0
        for shift in range(0,70,7):
            b = self.byte()
            value |= (b&127)<<shift
            if not b&128:
                return value
        raise ValueError('bad variable-length integer')

    def integer(self):
        q = self.vint()
        return (q>>1)^-(q&1)

    def read(self,typ=12,depth=0):
        check(depth<=28,'unexpected nesting')
        if typ in (1,2):
            return typ==1
        if typ==3:
            return self.byte()
        if typ in (4,5,6):
            return self.integer()
        if typ==7:
            return struct.unpack('<d',self.exact(8))[0]
        if typ==8:
            return self.exact(self.vint())
        if typ in (9,10):
            spec = self.byte()
            size = spec>>4
            if size==15:
                size = self.vint()
            check(size<=20000)
            return [self.read(spec&15,depth+1) for _ in range(size)]
        if typ==11:
            size = self.vint()
            header = self.byte() if size else 0
            check(size<=20000)
            return [(self.read(header>>4,depth+1),self.read(header&15,depth+1))
                    for _ in range(size)]
        if typ==12:
            v = {}
            k = 0
            while True:
                spec = self.byte()
                field = spec&15
                if field==0:
                    return v
                k = k+(spec>>4) if spec>>4 else self.integer()
                v[k] = self.read(field,depth+1)
        raise ValueError('unknown compact type')


def metadata(footer):
    check(footer[-4:]==b'PAR1')
    length = int.from_bytes(footer[-8:-4],'little')
    check(1<=length<=len(footer)-8)
    d = Compact(footer[-8-length:-8]).read()
    check(len(d[4])==1,'expected one row group')
    return {c[3][3][0].decode():c[3] for c in d[4][0][1]}


def uncompress(data,n):
    check(0<n<=8<<20 and 0<len(data)<(8<<20))
    lib = find_library('snappy')
    if not lib:
        raise RuntimeError('install libsnappy (on Debian/Ubuntu, libsnappy1v5)')
    unpack = ctypes.CDLL(lib).snappy_uncompress
    unpack.argtypes = [ctypes.c_char_p,ctypes.c_size_t,ctypes.c_void_p,
                       ctypes.POINTER(ctypes.c_size_t)]
    unpack.restype = ctypes.c_int
    dst = ctypes.create_string_buffer(n)
    size = ctypes.c_size_t(n)
    check(unpack(data,len(data),dst,ctypes.byref(size))==0 and size.value==n,
          'decompression failed')
    return dst.raw


def runs(data,w,n):
    """RLE / bit-packed hybrid stream without the four-byte length prefix."""
    check(0<=w<=31 and 0<=n<3000000)
    arr = np.empty(n,np.uint32)
    d = Compact(data)
    offset = 0
    while offset<n:
        code = d.vint()
        count = code>>1
        check(count>0,'empty run')
        if code&1:
            check(count<(n+8)//8+1)
            buf = d.exact(count*w)+b'\0'*8
            idx = np.arange(min(count*8,n-offset),dtype=np.int64)*w
            base = idx>>3
            v = np.zeros(len(idx),np.uint64)
            raw = np.frombuffer(buf,np.uint8)
            for j in range((w+14)//8):
                v |= raw[base+j].astype(np.uint64)<<(j*8)
            arr[offset:offset+len(idx)] = (v>>(idx&7).astype(np.uint64))&((1<<w)-1)
            offset += len(idx)
        else:
            check(count<=n+7-offset)
            arr[offset:offset+count] = int.from_bytes(d.exact((w+7)//8),'little')
            offset += count
    check(d.buf.tell()==len(data))
    return arr


def plain(code,buf,n):
    check(0<=n<3000000)
    if code==6:
        result = []
        d = Compact(buf)
        for _ in range(n):
            length = int.from_bytes(d.exact(4),'little')
            result.append(d.exact(length).decode())
        check(d.buf.tell()==len(buf))
        return np.array(result,dtype=object)
    if code==0:
        check(8*len(buf)>=n)
        return np.unpackbits(np.frombuffer(buf,np.uint8),bitorder='little')[:n].astype(bool)
    check(code==4 and len(buf)==n*4)
    return np.frombuffer(buf,'<f4')


def levels(raw,max_level,n):
    k = int.from_bytes(raw[:4],'little')
    return runs(raw[4:4+k],max_level.bit_length(),n),raw[4+k:]


def decode(data,offset,col):
    code = col[1]
    repeats = (len(col[3])-1)//2
    check(col[4]==1 and repeats in (0,2))
    pos = col.get(11,col[9])-offset
    check(pos>=0)
    end = pos+col[7]
    values,rep = [],[]
    table = None
    while pos<end and pos<len(data)-128:
        d = Compact(data[pos:pos+2048])
        ph = d.read()
        pos += d.buf.tell()
        if pos+ph[3]>len(data):
            break
        raw = uncompress(data[pos:pos+ph[3]],ph[2])
        pos += ph[3]
        if ph[1]==2:
            check(ph[7][2]==0)
            table = plain(code,raw,ph[7][1])
            continue
        check(ph[1]==0)
        n,encoding = ph[5][1],ph[5][2]
        if repeats:
            row,raw = levels(raw,repeats,n)
            rep.append(row)
        defined,raw = levels(raw,2*repeats+1,n)
        check(np.all(defined==2*repeats+1),'unexpected null values')
        if encoding==8:
            check(table is not None)
            values.append(table[runs(raw[1:],raw[0],n)])
        else:
            check(encoding==0)
            values.append(plain(code,raw,n))
    check(values,'no complete page')
    return np.concatenate(values),np.concatenate(rep) if rep else None
