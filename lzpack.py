# X68000 の実行ファイル（.X）を圧縮する。ディスクの空きが足りないときに使う。圧縮のしかた（LZSS）も、頭に付ける展開プログラムも自作。
# 読み込まれると、圧縮データを後ろ（bss の中）へ写し、元の位置へ展開し、番地を合わせ、使った所を 0 に戻してから、元の入口へ飛ぶ。メモリは元と同じだけ使う。
#   データ：1 バイトの印（上のビットから、1＝そのまま 1 バイト、0＝前の所の写し）と中身のくり返し。
#   写し：距離 12 ビット＋（長さ−3）4 ビット。長さの欄が 15 なら、次の 1 バイトを足す。距離 0 は終わり
import struct
def lzss(d):
    n = len(d); tab = {}; toks = []; i = 0
    def put(k):
        if k + 3 <= n: tab.setdefault(d[k:k + 3], []).append(k)
    def find(k):
        best = 0; at = 0
        for q in reversed(tab.get(d[k:k + 3], ())[-256:]):
            if k - q > 4095: break
            m = 3; e = min(273, n - k)
            while m < e and d[q + m] == d[k + m]: m += 1
            if m > best: best, at = m, k - q
            if m == e: break
        return best, at
    while i < n:
        m, o = find(i); put(i)
        if m >= 3 and i + 1 < n:
            m2, _ = find(i + 1)
            if m2 > m + 1: m = 0                                       # 次の位置のほうが長ければ、ここはそのまま出す
        if m >= 3:
            l = m - 3; w = o << 4 | min(l, 15); toks.append((0, bytes([w >> 8, w & 255]) + (bytes([l - 15]) if l >= 15 else b'')))
            for k in range(i + 1, i + m): put(k)
            i += m
        else: toks.append((1, d[i:i + 1])); i += 1
    toks.append((0, b'\0\0')); out = bytearray()
    for k in range(0, len(toks), 8):
        g = toks[k:k + 8]; out.append(sum(b << 7 - j for j, (b, _) in enumerate(g))); out += b''.join(c for _, c in g)
    return bytes(out)
def stub(E, L, H, T, Z, entry):
    """E：展開プログラムの位置（圧縮データの長さ）、L：写す長さ、H：写す先、T：元の本体の長さ（＝番地表の位置）、Z：0 に戻す終わり、entry：元の入口"""
    a = bytearray(); lab = {}; fix = []
    def w(h): a.extend(bytes.fromhex(h))
    def br(op, l): fix.append((len(a), l)); a.extend(bytes([op, 0]) + (bytes(2) if op == 0x61 else b''))          # bsr は 16 ビット
    def here(l): lab[l] = len(a)
    w('2F3C7FFF4ED4' '2F3C62FA4CDF' '2F3C4298B3C8')                      # 後始末をスタックに置く：clr.l (a0)+ / cmpa.l a0,a1 / bhi / movem.l (sp)+,d0-d7/a0-a6 / jmp (a4)
    w('48E7FFFE')                                                        # movem.l d0-d7/a0-a6,-(sp)
    p = len(a); w('41FA%04X' % (-p - 2 & 0xffff)); w('D1FC%08X' % (-E & 0xffffffff)); w('2648')      # a3 = 本体の先頭
    w('2248' 'D3FC%08X' % H); w('2C49'); w('203C%08X' % (L // 4))        # a1 = a6 = 写す先、d0 = ロングの数
    here('cp'); w('22D8' '5380'); br(0x66, 'cp')                         # move.l (a0)+,(a1)+ / subq.l #1,d0 / bne.s cp
    br(0x61, 'fl')                                                       # bsr.s fl
    c = len(a); w('49EE0000' 'D9FC%08X' % (E + c + 12)); w('4ED4')       # lea 0(a6),a4 / adda.l #,a4 / jmp (a4)      写した先の続きへ
    assert len(a) == c + 12
    w('2A4B')                                                            # movea.l a3,a5
    here('l0'); w('1C1E' '7A07')                                         # move.b (a6)+,d6 / moveq #7,d5
    here('l1'); w('DC06'); br(0x64, 'm'); w('1ADE'); br(0x60, 'n')       # add.b d6,d6 / bcc.s m / move.b (a6)+,(a5)+ / bra.s n
    here('m'); w('7600' '161E' 'E14B' '161E' '780F' 'C843' 'E84B'); br(0x67, 'end')      # d3 = 語、d4 = 下 4 ビット、d3 >>= 4
    w('0C44000F'); br(0x66, 's'); w('7400' '141E' 'D842')                # cmpi.w #15,d4 / bne.s s / d4 += 次の 1 バイト
    here('s'); w('5444' '204D' '90C3')                                   # addq.w #2,d4 / movea.l a5,a0 / suba.w d3,a0
    here('k'); w('1AD8' '51CC'); w('FFFC')                               # move.b (a0)+,(a5)+ / dbra d4,k
    here('n'); w('51CD%04X' % (lab['l1'] - len(a) - 2 & 0xffff)); br(0x60, 'l0')         # dbra d5,l1 / bra.s l0
    here('end'); w('204B' 'D1FC%08X' % entry); w('2F480030' '220B' '244B' '224B'); w('D3FC%08X' % T)      # 48(sp)（a4）= 元の入口、d1 = a2 = 先頭、a1 = 番地表
    here('r'); w('7000' '1019'); br(0x67, 'esc')
    here('do'); w('D5C0' 'D392'); br(0x60, 'r')                          # adda.l d0,a2 / add.l d1,(a2)
    here('esc'); w('1019' 'E148' '1019' '4A40'); br(0x66, 'do')
    br(0x61, 'fl')
    w('204B' '224B'); w('D1FC%08X' % T); w('D3FC%08X' % Z); w('4EEF003C')      # a0〜a1 を 0 に戻す範囲にして、スタックの後始末へ
    here('fl'); w('203C00000082' '43F900000CBC' '4E4F' '4A00'); br(0x67, 'x')  # MPU が 68000 ならそのまま戻る
    w('203C000000AC' '7203' '4E4F')                                      # IOCS _SYS_STAT(3)：キャッシュを消す
    here('x'); w('4E75')
    for q, l in fix:
        v = lab[l] - q - 2
        if a[q] == 0x61: a[q + 2:q + 4] = struct.pack('>h', v); continue
        assert -128 <= v < 128 and v; a[q + 1] = v & 0xff
    return bytes(a)
def pack(x):
    t, d, b, r, s = struct.unpack('>5I', x[12:32]); base, entry = struct.unpack('>2I', x[4:12]); T = t + d
    assert x[:2] == b'HU' and base == 0 and s == 0 and len(x) == 64 + T + r and not T & 1
    rel = x[64 + T:]; o = bytearray()
    i = 0
    while i < r:
        v = rel[i] << 8 | rel[i + 1]; i += 2; assert v != 1 and not v & 1          # 65536 以上離れた番地は扱わない
        o += bytes([v]) if 0 < v < 256 else bytes([0, v >> 8, v & 255])
    if o[:3] == b'\0\0\0': raise ValueError
    o += bytes(3); c = lzss(x[64:64 + T] + bytes(o)); c += bytes(len(c) & 1); E = len(c); H = (T + len(o) + 3) & ~3
    n = len(stub(E, 0, H, T, 0, entry)); L = (E + n + 3) & ~3; Z = H + L; assert b >= Z - T + 4 and L <= H
    st = stub(E, L, H, T, Z, entry) + bytes(L - E - n); h = bytearray(x[:64]); struct.pack_into('>7I', h, 4, 0, E, L, 0, T + b - L, 0, 0)
    return bytes(h) + c + st
