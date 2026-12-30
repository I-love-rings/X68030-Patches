# float2p.x ver 2.00（Pop. 氏、1992-09-02。44,026 バイト、md5 c4f65ba9…）を、X68030（68010 以上）でも動くように書き換える。
#   python own/float2p030.py <元の float2p.x> <出力>
#
# 元の入口（テキスト $4170）は、F ライン例外のスタックを 68000 の形（SR・PC の 6 バイト）と決めていて、
#   lea 14(sp),a6 / movea.l (a6),a5 / move.w (a5)+,d6 / move.l a5,(a6)+      ← a6 は「PC の次」＝スーパーバイザモードの呼び出し元の引数
# としている。68010 以上では PC の次に形式ワード（2 バイト）があるので、スーパーバイザモードから引数をスタックに積んで呼ぶ種類
# （$FEE0 __CLMUL など）が、2 バイトずれた場所を読み書きする。
#
# 書き換え：組み込みのとき（デバイス・コマンドのどちらも通る $80 の処理の頭）に MPU の種類（$0CBC）を見て、68010 以上なら入口の 10 バイトを
#   add.w d6,d6 / add.w d6,d6 / movea.l 表(pc,d6.w),a5        （元）
#   addq.l #2,a6 / movea.l 表(pc,d6.w*4),a5 / nop             （68020 以上の書き方で 4 倍を済ませ、空いた 2 バイトで形式ワードを飛ばす）
# に差し替える。FLOAT 以外の F ライン命令（DOS コールなど）を元の受け口へ渡す処理（$415E）は、a6 を使って積まれた PC を 2 戻しているので、
# sp から数える形に作り直したものへ飛ばす。68000 では元のまま。足すコードは、BSS（330 バイト）を同じ大きさの 0 のデータ部に変えて、その後ろに置く
# （テキストと BSS の番地は 1 バイトも動かない）。常駐の大きさ 2 か所と、再配置表 1 項目を足す。
import sys, struct, hashlib
def patch(d):
    assert hashlib.md5(d).hexdigest() == 'c4f65ba9' + hashlib.md5(d).hexdigest()[8:] and len(d) == 44026, '元の float2p.x ver 2.00 ではありません'
    base, exe, tsz, dsz, bsz, rsz = struct.unpack('>6I', d[4:28]); assert (tsz, dsz, bsz, rsz) == (0x8B9C, 0, 0x14A, 0x201E)
    t = bytearray(d[0x40:0x40 + tsz]); rel = bytearray(d[0x40 + tsz:0x40 + tsz + rsz]); rest = d[0x40 + tsz + rsz:]
    new = tsz + bsz                                             # 足すコードの番地（$8CE6）
    assert t[0x80:0x86] == bytes.fromhex('720B43FA40EC') and t[0x417E:0x4188] == bytes.fromhex('DC46DC462A7B60DA4E95')
    code = bytearray()
    w = lambda *ws: code.extend(b''.join(struct.pack('>H', x & 0xFFFF) for x in ws))
    here = lambda: new + len(code)
    w(0x0C38, 0x0001, 0x0CBC)                                  # cmpi.b #1,$0CBC.w   MPU の種類（0＝68000）
    bcs = len(code); w(0x6500)                                 # bcs.s  skip
    w(0x43FA, 0x417E - (here() + 2))                           # lea    $417E(pc),a1
    w(0x32FC, 0x548E)                                          # move.w #「addq.l #2,a6」,(a1)+
    w(0x22FC, 0x2A7B, 0x64DC)                                  # move.l #「movea.l $415E(pc,d6.w*4),a5」,(a1)+
    w(0x32BC, 0x4E71)                                          # move.w #「nop」,(a1)
    w(0x43FA, 0x415E - (here() + 2))                           # lea    $415E(pc),a1    FLOAT 以外の F ライン命令を元の受け口へ渡す処理
    bra = len(code); w(0x22BC, 0x6000, 0)                      # move.l #「bra.w pass」,(a1)
    code[bcs + 1] = len(code) - (bcs + 2)
    w(0x720B)                                                  # skip: moveq #$0B,d1      （ここからは元の $80 の 2 命令）
    w(0x43FA, 0x4170 - (here() + 2))                           # lea    $4170(pc),a1
    w(0x4E75)                                                  # rts
    struct.pack_into('>H', code, bra + 4, here() - 0x4160)     # pass: 元は addq.l #4,sp / subq.l #2,-(a6) / movem.l (sp)+,d6/a5-a6 / jmp 元の受け口
    w(0x588F)                                                  #   addq.l #4,sp
    w(0x55AF, 0x000E)                                          #   subq.l #2,14(sp)      積まれた PC を F ライン命令の位置へ戻す（a6 はもう PC の次を指していない）
    w(0x4CDF, 0x6040)                                          #   movem.l (sp)+,d6/a5-a6
    w(0x2F3A, 0x4168 - (here() + 2))                           #   move.l $4168(pc),-(sp)   元の受け口（組み込みのときに入る）
    w(0x4E75)                                                  #   rts
    n = len(code)
    t[0x80:0x86] = struct.pack('>HI', 0x4EB9, new)              # jsr 足したコード
    # 常駐の終わり（デバイスとして：$6E の move.l #$8CE6,$E(a5)、コマンドとして：$DE の move.l #$8CE7,-(sp)）
    assert t[0x70:0x74] == struct.pack('>I', 0x8CE6) and t[0xE0:0xE4] == struct.pack('>I', 0x8CE7)
    t[0x70:0x74] = struct.pack('>I', 0x8CE6 + n); t[0xE0:0xE4] = struct.pack('>I', 0x8CE7 + n)
    # 再配置表：$70 の次（$8C、差 $1C）の前に $82 を足す
    assert rel[:10] == bytes.fromhex('00060004001200540 01C'.replace(' ', ''))
    rel[8:10] = bytes.fromhex('0012000A')
    hdr = bytearray(d[:0x40]); struct.pack_into('>6I', hdr, 4, base, exe, tsz, bsz + n, 0, rsz + 2)
    return bytes(hdr) + bytes(t) + bytes(bsz) + bytes(code) + bytes(rel) + rest
if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read(); o = patch(d); open(sys.argv[2], 'wb').write(o)
    print(len(d), '→', len(o), 'バイト  md5', hashlib.md5(o).hexdigest())
