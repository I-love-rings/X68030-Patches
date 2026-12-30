# -*- coding: utf-8 -*-
"""BFD（東出浩一氏の BdifSet：bdif.x が作る差分）を Python だけで当てる。標準ライブラリのみ。

    import bup
    for e in bup.entries(bfd): print(e['old'], e['osize'], '->', e['new'], e['nsize'])
    new = bup.apply(old, bfd)                 # 先頭の項目を当てる
    new = bup.apply(old, bfd, name='FOO.X')   # 旧ファイル名で項目を選ぶ
    new = bup.apply(old, bfd, index=2, strict=False)   # 元の CRC が違っても当てる

コマンド：python bup.py <差分.BFD>                     … 中身の一覧
          python bup.py <差分.BFD> <元> <出力> [番号]   … 当てて書き出す（-f を付けると元の CRC を見ない）

形式は BFD形式.md を参照。bup.x v1.2 rel.2 の動きに合わせてある。
"""
import struct, sys

HEAD = 0x50          # 見出しの長さ


class BFDError(Exception):
    pass


def _table():
    t = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
        t.append(c)
    return t


_T = _table()


def crc16(data, c=0):
    """CRC-16/XMODEM（多項式 $1021、初期値 0、上位ビットから、反転なし）"""
    t = _T
    for x in data:
        c = ((c << 8) & 0xFFFF) ^ t[(c >> 8) ^ x]
    return c


def _name(b):
    return b.split(b'\0')[0].decode('cp932', 'replace')


def entries(bfd):
    """BFD に並んでいる項目の見出しを、辞書の並びで返す"""
    o = 0
    r = []
    while o + HEAD <= len(bfd) and bfd[o:o + 2] == b'BD':
        e = {'off': o, 'ver': bfd[o + 2], 'flag': bfd[o + 3], 'reverse': bool(bfd[o + 3] & 1),
             'old': _name(bfd[o + 4:o + 26]), 'new': _name(bfd[o + 26:o + 48])}
        (e['osize'], e['nsize'], e['oattr'], e['nattr'], od, ot, nd, nt,
         e['ocrc'], e['ncrc'], e['dsize'], e['dcrc'], e['block']) = struct.unpack('>IIBBHHHHHHIHI', bfd[o + 48:o + HEAD])
        e['odt'] = (ot, od)          # (時刻, 日付)。Human68k（MS-DOS）の形式
        e['ndt'] = (nt, nd)
        r.append(e)
        if e['dsize'] < HEAD:
            break
        o += e['dsize']
    return r


def _pick(bfd, index, name):
    es = entries(bfd)
    if not es:
        raise BFDError('BFD ではない（先頭が BD でない）')
    if name is not None:
        for e in es:
            if e['old'].upper() == name.upper():
                return e
        raise BFDError('旧ファイル名 %s の項目がない' % name)
    if not 0 <= index < len(es):
        raise BFDError('項目 %d がない（%d 個）' % (index, len(es)))
    return es[index]


def check_diff(bfd, e):
    """差分そのものの CRC（見出しの CRC 欄を 0 にして、項目全体を計算する）が合っているか。
    版が 1 でない差分には CRC が入っていないので、bup.x と同じく調べない"""
    if e['ver'] != 1:
        return True
    b = bytearray(bfd[e['off']:e['off'] + e['dsize']])
    b[0x4A:0x4C] = b'\0\0'
    return crc16(b) == e['dcrc']


def patch(old, entry, reverse=False):
    """1 項目分のバイト列 entry（見出しを含む）を old に当てる。検査はしない。
    reverse=True は逆向き（新 → 旧）。逆差分情報の入った差分（見出しの +3 のビット 0）だけで使える。"""
    block = entry[0x4F]
    if block >= 0x80:
        raise BFDError('比較サイズが 128 以上の差分には対応していない')      # bup.x は符号つきの 1 バイトとして読む
    hasrev = entry[3] & 1
    if reverse and not hasrev:
        raise BFDError('逆差分情報は存在しません')
    # 命令列は 4 ビットずつ（各バイトの下位、上位の順）。上位 4 ビットが $F のバイトで終わり、その次からデータ列
    c = HEAD
    while True:
        if c >= len(entry):
            raise BFDError('命令列の終わりがない')
        if entry[c] & 0xF0 == 0xF0:
            break
        c += 1
    d = c + 1                       # データ列の位置
    p = 0                           # 元ファイルの位置
    out = bytearray()
    buf = bytearray(256)            # bup.x の作業用の 256 バイト（読み込みが足りないときは前の中身が残る）
    sign = -1 if reverse else 1

    def read(n):
        nonlocal p
        s = old[p:p + n]
        buf[:len(s)] = s
        p += len(s)

    def data(n):
        nonlocal d
        if d + n > len(entry):
            raise BFDError('データ列が足りない')
        s = entry[d:d + n]
        d += n
        return s

    def step(op):
        nonlocal p, d
        if op == 0:                                   # 素通し：比較サイズ分をそのまま写す
            read(block)
            out.extend(buf[:block])
        elif op in (2, 5):                            # 置換：元の各バイトにデータを足す（逆向きは引く）
            n = data(1)[0] if op == 2 else 256
            read(n)
            s = data(n)
            for i in range(n):
                buf[i] = (buf[i] + sign * s[i]) & 0xFF
            out.extend(buf[:n])
        elif op in (1, 4, 3, 6):                      # 1・4＝削除、3・6＝挿入（4 と 6 は 256 バイト固定）
            n = data(1)[0] if op in (1, 3) else 256
            if (op in (1, 4)) != reverse:             # 元を読み飛ばす
                p += n
                if hasrev:
                    data(n)                           # 逆向き用に入っている「消したバイト」は使わない
            else:                                     # データをそのまま書く
                out.extend(data(n))
        elif op == 15:
            return True
        else:
            raise BFDError('未知の命令 %X' % op)
        return False

    i = HEAD
    while True:
        if i >= len(entry):
            raise BFDError('命令列が途中で終わっている')
        b = entry[i]
        i += 1
        if step(b & 15) or step(b >> 4):
            break
    want = struct.unpack_from('>I', entry, 0x30 if reverse else 0x34)[0]
    if len(out) != want:
        raise BFDError('差分情報に誤りがありました（出力 %d バイト、見出しは %d バイト）' % (len(out), want))
    return bytes(out)


def apply(old, bfd, index=0, name=None, strict=True, reverse=False):
    """old に BFD の 1 項目を当てた結果を返す。
    index（0 始まり）か name（旧ファイル名。大文字小文字は区別しない）で項目を選ぶ。
    strict=True：元の大きさと CRC、差分の CRC、結果の CRC が合わなければ BFDError。
    strict=False：元の CRC（と大きさ）と結果の CRC が合わなくても当てて返す。差分そのものが壊れているときは BFDError。"""
    e = _pick(bfd, index, name)
    if e['off'] + e['dsize'] > len(bfd):
        raise BFDError('差分ファイルが途中で切れている')
    if not check_diff(bfd, e):
        raise BFDError('差分データの CRC が違います')
    a, b = ('n', 'o') if reverse else ('o', 'n')
    if strict:
        if len(old) != e[a + 'size']:
            raise BFDError('ファイル長が違います（%d バイト、差分は %d バイト用）' % (len(old), e[a + 'size']))
        if crc16(old) != e[a + 'crc']:
            raise BFDError('元ファイルの CRC が違います（%04X、差分は %04X 用）' % (crc16(old), e[a + 'crc']))
    new = patch(old, bfd[e['off']:e['off'] + e['dsize']], reverse)
    if strict and crc16(new) != e[b + 'crc']:
        raise BFDError('結果の CRC が違います')
    return new


def _dt(dt):
    t, d = dt
    return '%04d-%02d-%02d %02d:%02d:%02d' % ((d >> 9) + 1980, d >> 5 & 15, d & 31, t >> 11, t >> 5 & 63, (t & 31) * 2)


if __name__ == '__main__':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except AttributeError:
        pass
    a = [x for x in sys.argv[1:] if x != '-f']
    force = '-f' in sys.argv[1:]
    if len(a) not in (1, 3, 4):
        print(__doc__)
        sys.exit(2)
    bfd = open(a[0], 'rb').read()
    if len(a) == 1:
        for i, e in enumerate(entries(bfd)):
            print('%2d %-22s %8d %s CRC %04X -> %-22s %8d %s CRC %04X  差分 %d バイト%s%s' % (
                i, e['old'], e['osize'], _dt(e['odt']), e['ocrc'], e['new'], e['nsize'], _dt(e['ndt']), e['ncrc'], e['dsize'],
                '・逆差分あり' if e['reverse'] else '', '' if check_diff(bfd, e) else '・差分の CRC が違う'))
    else:
        old = open(a[1], 'rb').read()
        try:
            new = apply(old, bfd, index=int(a[3]) if len(a) > 3 else 0, strict=not force)
        except BFDError as x:
            print('エラー：%s' % x)
            sys.exit(1)
        open(a[2], 'wb').write(new)
        print('%s（%d バイト）を書き出した' % (a[2], len(new)))
