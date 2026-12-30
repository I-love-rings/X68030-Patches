# LZX（0.31 と 0.42 で確認）で圧縮された X68000 の実行ファイル（.X）を元に戻す。
# 圧縮ファイルの先頭にある展開プログラムの動きを読んで、同じ結果になるように Python で書いたもの。
import struct
class Bad(Exception): pass
def unpack(x):
    if x[:2] != b'HU' or x[68:72] != b'LZX ': raise Bad('LZX の圧縮ではない')
    t = x[64:]
    entry, total, data, bss, rsize = struct.unpack('>5I', t[0xE:0x22])          # 入口、全体（bss を含む）、データ、bss、再配置表の大きさ
    k = t.find(b'\x4d\xfb\xe8', 0x28, 0x100)                                    # lea 圧縮データの先頭(pc,a6.l),a6
    if k < 0: raise Bad('知らない版の LZX')
    p = k + 2 + struct.unpack('b', t[k + 3:k + 4])[0]
    size = total - bss; o = bytearray(); bits = n = 0
    def bit():
        nonlocal bits, n, p
        if n == 0: bits = t[p]; p += 1; n = 8
        n -= 1; return bits >> n & 1
    while True:
        if bit(): o.append(t[p]); p += 1; continue
        if bit():                                                               # 距離 13 ビット
            a, b = t[p], t[p + 1]; p += 2; d = (a << 5 | b >> 3) - 8192; c = b & 7
            if c: c += 2
            else:
                c = t[p]; p += 1
                if c == 0: break
                c += 1
        else:                                                                   # 距離 8 ビット、長さ 2〜5
            c = bit() << 1; c |= bit(); c += 2; d = t[p] - 256; p += 1
        if len(o) + d < 0: raise Bad('データが壊れている')
        for _ in range(c): o.append(o[d])
        if len(o) > size: raise Bad('大きさが合わない')
    o += bytes(size - len(o)); rel = bytearray()
    while len(rel) < rsize:                                                     # 再配置表：間隔を 7 ビットずつ持っている（最初の間隔は 0 のことがある）
        v = 0; c = t[p]; p += 1
        if c == 0 and rel: break
        while True:
            if c & 1: v = (v + (c >> 1) + 1) << 7; c = t[p]; p += 1
            else: v += c >> 1; break
        rel += struct.pack('>H', v) if v < 65536 else struct.pack('>HI', 1, v)
    if len(rel) != rsize: raise Bad('再配置表の大きさが合わない')
    h = bytearray(64); h[:4] = x[:4]; struct.pack_into('>7I', h, 4, 0, entry, size - data, data, bss, rsize, 0)
    return bytes(h) + bytes(o) + bytes(rel)
