# D30.X（自作。MPU が 68020 以上のときだけ、読み込んだプログラムを書き換えてから動かす）用の差分を、同じ大きさの実行ファイル 2 つから作る。
#   形：{位置 4 バイト、長さ 2 バイト、中身（奇数なら 0 を足す）}…、FFFFFFFF。再配置つきのロングは長さ 0 で 4 バイト
import struct
def relocs(x):
    t, d, b, r = struct.unpack('>4I', x[12:28]); p = 64 + t + d; e = p + r; pos = 0; out = set()
    while p < e:
        w = x[p] << 8 | x[p + 1]; p += 2
        if w == 1: w = struct.unpack('>I', x[p:p + 4])[0]; p += 4
        pos += w; out.add(pos & ~1)
    return out, t + d
def make(old, new, extra=()):
    """extra：自作の書き換え [(位置, 中身)…] を足す"""
    ro, n = relocs(old)
    if len(old) != len(new) or old[:2] != b'HU' or relocs(new)[0] != ro or old[64 + n:] != new[64 + n:]: raise ValueError
    a, b = old[64:64 + n], new[64:64 + n]; done = set(); recs = []; i = 0
    for r in sorted(ro):
        if a[r:r + 4] != b[r:r + 4]: recs.append((r, 0, b[r:r + 4])); done.update(range(r, r + 4))
    while i < n:
        if i in done or a[i] == b[i]: i += 1; continue
        j = i
        while j < n and j not in done and a[j] != b[j]: j += 1
        recs.append((i, j - i, b[i:j])); i = j
    recs += [(o, len(c), c) for o, c in extra]
    return b''.join(struct.pack('>IH', o, k) + c + bytes(len(c) & 1) for o, k, c in recs) + b'\xff\xff\xff\xff'
