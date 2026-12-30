# X68000 の実行ファイル（.X）の再配置表を半分ほどに詰める。ディスクの空きが足りないときに使う。
# 再配置表の間隔（1 個 2 バイト）を 1 バイトにして本体の後ろに置き、小さな起動プログラム（自作）が、読み込まれたあとで番地を合わせてから元の入口へ飛ぶ。
# 本体（テキストとデータ）は 1 バイトも変えない。
import struct
#  起動の流れ：後始末の 16 バイトをスタックに積む → レジスタを保存 → 表を読んで番地を足す → 68020 以上ならキャッシュを消す → 後始末（表と自分を 0 にして元の入口へ）
def stub(E, table, end):
    """E：入口の位置、table：表の位置、end：表と起動プログラムの終わり（どれも本体の先頭から）"""
    a = bytearray(); lab = {}; fix = []
    def w(h): a.extend(bytes.fromhex(h))
    def br(op, l): fix.append((len(a), l)); a.extend(bytes([op, 0]))
    w('2F3C7FFF4ED4' '2F3C62FA4CDF' '2F3C4298B3C8')                      # 後始末：clr.l (a0)+ / cmpa.l a0,a1 / bhi / movem.l (sp)+,d0-d7/a0-a6 / jmp (a4)
    w('48E7FFFE')                                                        # movem.l d0-d7/a0-a6,-(sp)
    p = len(a); w('41FA%04X' % ((-p - 2) & 0xffff)); w('D1FC%08X' % (-E & 0xffffffff))   # lea 自分の先頭(pc),a0 / adda.l #-E,a0      a0 = 本体の先頭
    w('2F480030')                                                        # move.l a0,48(sp)      a4 を元の入口に（元の入口は本体の先頭）
    w('2208' '2448' '2248'); w('D3FC%08X' % table)                       # d1 = a2 = 本体の先頭、a1 = 表
    lab['loop'] = len(a); w('7000' '1019'); br(0x67, 'esc')              # moveq #0,d0 / move.b (a1)+,d0 / beq.s esc
    lab['do'] = len(a); w('D5C0' 'D392'); br(0x60, 'loop')               # adda.l d0,a2 / add.l d1,(a2) / bra.s loop
    lab['esc'] = len(a); w('1019' 'E148' '1019' '4A40'); br(0x66, 'do')         # 0 のあとは 2 バイトの間隔。それも 0 なら終わり
    w('203C00000082' '43F900000CBC' '4E4F' '4A00'); br(0x67, 'nc')       # IOCS _B_BPEEK($CBC)＝MPU の種類。68000 なら 0
    w('203C000000AC' '7203' '4E4F')                                      # IOCS _SYS_STAT(3)：キャッシュを消す
    lab['nc'] = len(a); w('206F0030' '2248'); w('D1FC%08X' % table); w('D3FC%08X' % end); w('4EEF003C')   # a0〜a1 を消す範囲にして、スタックの後始末へ
    for q, l in fix: a[q + 1] = (lab[l] - q - 2) & 0xff
    return bytes(a)
def pack(x):
    assert x[:2] == b'HU' and x[64:66] != b'\x60\x26'
    base, entry, t, d, b, r, s = struct.unpack('>7I', x[4:32]); assert base == 0 and entry == 0 and s == 0 and len(x) == 64 + t + d + r
    rel = x[64 + t + d:]; o = bytearray()
    for i in range(0, r, 2):
        v = rel[i] << 8 | rel[i + 1]; assert v > 1 and not v & 1
        o += bytes([v]) if v < 256 else bytes([0, v >> 8, v & 255])
    o += bytes(3); o += bytes(len(o) & 1); T = t + d; E = T + len(o); assert not T & 1
    n = len(stub(E, T, 0)); pad = -(len(o) + n) % 4; L = len(o) + n + pad; st = stub(E, T, T + L) + bytes(pad); assert b > L
    h = bytearray(x[:64]); struct.pack_into('>7I', h, 4, 0, E, t, d + L, b - L, 0, 0)
    return bytes(h) + x[64:64 + T] + bytes(o) + st
