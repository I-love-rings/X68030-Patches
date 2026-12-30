# LZH 書庫（LHA）を読む小さな部品。-lh0-・-lh4-・-lh5-・-lh6-・-lh7- の展開ができる。自作（公開されている書式の説明をもとに書いたもの）。
#   members(data)          → [(名前, 元の大きさ, 情報)]
#   extract(data, 情報)    → 中身（CRC が合わなければ ValueError）
import struct

def _crc16(b):
    t = _crc16.t
    if t is None:
        t = []
        for i in range(256):
            c = i
            for _ in range(8): c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
            t.append(c)
        _crc16.t = t
    c = 0
    for x in b: c = (c >> 8) ^ t[(c ^ x) & 255]
    return c
_crc16.t = None

def members(d):
    out = []; p = 0; n = len(d)
    while p + 21 < n and d[p] != 0:
        if d[p + 2:p + 5] != b'-lh' and d[p + 2:p + 5] != b'-lz': break
        method = d[p + 2:p + 7].decode('ascii', 'replace'); psize, osize = struct.unpack_from('<II', d, p + 7); lv = d[p + 20]
        name = b''; dirn = b''
        if lv in (0, 1):
            hs = d[p] + 2; nl = d[p + 21]; name = d[p + 22:p + 22 + nl]; crc = struct.unpack_from('<H', d, p + 22 + nl)[0]; data = p + hs
            if lv == 1:
                q = p + hs - 2; ext = struct.unpack_from('<H', d, q)[0]; q += 2
                while ext:
                    t = d[q]; body = d[q + 1:q + ext - 2]
                    if t == 1: name = body
                    elif t == 2: dirn = body
                    data += ext; psize -= ext; q += ext; ext = struct.unpack_from('<H', d, q - 2)[0]
        elif lv == 2:
            hs = struct.unpack_from('<H', d, p)[0]; crc = struct.unpack_from('<H', d, p + 21)[0]; q = p + 24; ext = struct.unpack_from('<H', d, q)[0]; q += 2
            while ext:
                t = d[q]; body = d[q + 1:q + ext - 2]
                if t == 1: name = body
                elif t == 2: dirn = body
                q += ext; ext = struct.unpack_from('<H', d, q - 2)[0]
            data = p + hs
        else: break
        full = (dirn.replace(b'\xff', b'/') + name).decode('cp932', 'replace').replace('\\', '/')
        out.append((full, osize, (method, data, psize, osize, crc)))
        p = data + psize
    return out

class _Bits:
    def __init__(self, b): self.b = b; self.p = 0; self.v = 0; self.n = 0
    def get(self, k):
        while self.n < k:
            self.v = (self.v << 8) | (self.b[self.p] if self.p < len(self.b) else 0); self.p += 1; self.n += 8
        self.n -= k; r = (self.v >> self.n) & ((1 << k) - 1); self.v &= (1 << self.n) - 1; return r

def _table(lens):
    """符号の長さの並びから {(長さ, 符号): 記号} を作る"""
    t = {}; code = 0
    for ln in range(1, 17):
        for s, l in enumerate(lens):
            if l == ln: t[(ln, code)] = s; code += 1
        code <<= 1
    return t

def _dec(bs, t, single):
    if t is None: return single
    code = 0
    for ln in range(1, 17):
        code = (code << 1) | bs.get(1)
        s = t.get((ln, code))
        if s is not None: return s
    raise ValueError('LZH の符号が読めない')

def _lh5(src, osize, dicbit):
    bs = _Bits(src); out = bytearray(); NC = 510; NT = 19; NP = dicbit + 1; PBIT = 4 if NP <= 15 else 5
    def read_pt(nn, nbit, special):
        n = bs.get(nbit)
        if n == 0: return None, bs.get(nbit)
        lens = [0] * nn; i = 0
        while i < n and i < nn:
            c = bs.get(3)
            if c == 7:
                while bs.get(1): c += 1
            lens[i] = c; i += 1
            if i == special:
                for _ in range(bs.get(2)):
                    if i < nn: lens[i] = 0; i += 1
        return _table(lens), 0
    while len(out) < osize:
        blk = bs.get(16)
        pt, pts = read_pt(NT, 5, 3)
        n = bs.get(9)
        if n == 0: ct, cs = None, bs.get(9)
        else:
            lens = [0] * NC; i = 0
            while i < n:
                c = _dec(bs, pt, pts)
                if c <= 2:
                    c = 1 if c == 0 else (bs.get(4) + 3 if c == 1 else bs.get(9) + 20); i += c
                else: lens[i] = c - 2; i += 1
            ct, cs = _table(lens), 0
        pp, pps = read_pt(NP, PBIT, -1)
        for _ in range(blk):
            if len(out) >= osize: break
            c = _dec(bs, ct, cs)
            if c < 256: out.append(c)
            else:
                ln = c - 253; p = _dec(bs, pp, pps)
                if p > 1: p = (1 << (p - 1)) + bs.get(p - 1)
                s = len(out) - p - 1
                for k in range(ln): out.append(out[s + k] if s + k >= 0 else 0x20)
    return bytes(out[:osize])

def extract(d, info):
    method, data, psize, osize, crc = info; src = d[data:data + psize]
    if method in ('-lh0-', '-lz4-'): out = bytes(src[:osize])
    elif method in ('-lh4-', '-lh5-', '-lh6-', '-lh7-'): out = _lh5(src, osize, {'-lh4-': 12, '-lh5-': 13, '-lh6-': 15, '-lh7-': 16}[method])
    else: raise ValueError('対応していない圧縮法 ' + method)
    if _crc16(out) != crc: raise ValueError('LZH の CRC が合わない')
    return out
