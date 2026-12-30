# セーブデータなどで中身が変わったディスクに、ファイル単位でパッチを当てる部品。
#
# patch030.py は、ふつうはディスク全体の md5 で見分け、確かめ済みのイメージとバイト単位で同じものを組み立てる。
# ゲームがディスクにセーブデータなどを書くと md5 が変わるので、そのときはここで、ディスクの中のファイルを 1 つずつ比べる。
#   ・プログラムと、パッチが触るファイルは、全部もとのまま
#   ・違うのは、それ以外のファイル（セーブデータなど）が少しだけ
# なら同じディスクとみなし、パッチが触るファイルだけを書き換える。ほかのファイルには触らない。
# 書いたあとに読み直し、書き換えたファイルが確かめ済みのものと同じで、ほかのファイルが元のままのときだけ、結果を返す。
import hashlib, struct
import x68fs
h8 = lambda b: hashlib.md5(bytes(b)).hexdigest()[:8]
EXE = ('X', 'R', 'SYS', 'BAT', 'Z', 'O', 'RX', 'LX', 'EXE', 'COM', 'DRV')

def isprog(path, b):
    """プログラムか（違っていたら別の版とみなすもの）"""
    n = path.rsplit('/', 1)[-1]
    if ('.' in n and n.rsplit('.', 1)[1].upper() in EXE) or bytes(b[:2]) in (b'HU', b'\x60\x1a'): return True
    b = bytes(b); k = i = 0                             # 名前では分からないもの：サブルーチンの終わりの命令（rts）が多ければプログラム
    while True:
        i = b.find(b'\x4e\x75', i)
        if i < 0: break
        k += not i & 1; i += 2 - (i & 1)
    return k >= 8 and k * 10000 >= len(b) * 3

def files(im):
    return {e[0].upper(): im.read(e[0]) for e in im.walk() if not e[1] & 0x18}

def compare(sig, have, touched=()):
    """sig：{パス: [ハッシュ, プログラムか]}。違うファイルの一覧を返す。別のディスクなら None"""
    diff = []; data = 0
    for p, (h, prog) in sig.items():
        data += not prog
        g = have.get(p)
        if g == h: continue
        if g is None or prog or p in touched: return None
        diff.append(p)
    return diff if len(diff) <= max(2, data * 15 // 100) and len(sig) - len(diff) >= 3 else None

def after(sig, f):
    """当てたあとのファイルの一覧"""
    s = {p: v for p, v in sig.items() if p not in f['del']}
    for o in f['out']: s[o['path']] = [o['md5'][:8], 1]
    return s

class Cannot(Exception): pass

def content(o, src, mat):
    """書き換えたあとのファイルの中身を作る"""
    b = bytearray(o['size'])
    for at, k, off, n in o['runs']:
        s = mat(k[2:]) if k[:2] == 'm:' else src[k[2:]]
        b[at:at + n] = s[off:off + n]
    for at, hx in o['edits']: b[at:at + len(hx) // 2] = bytes.fromhex(hx)
    if hashlib.md5(b).hexdigest() != o['md5']: raise Cannot('組み立てた %s が合わない' % o['path'])
    return bytes(b)

def movedir(im, p, want, keep):
    """フォルダを別の場所へ動かす。親の項目と、中の「.」・下のフォルダの「..」も直す"""
    h = im.find(p); old = im.chain(h[2])
    for c in old: im.fput(c, 0)
    fr = im.free(); new = want if len(want) == len(old) and set(want) <= set(fr) else [c for c in fr if c not in keep][:len(old)]
    if len(new) < len(old): raise Cannot('ディスクの空きが足りない')
    data = [bytes(im.d[im.coff(c):im.coff(c) + im.csz]) for c in old]
    for i, c in enumerate(new): im.d[im.coff(c):im.coff(c) + im.csz] = data[i]; im.fput(c, new[i + 1] if i + 1 < len(new) else im.END)
    struct.pack_into('<H', im.d, h[0] + 26, new[0])
    for s in im.dirslots(new[0]):
        e = im.d[s:s + 32]
        if e[0] == 0: break
        if e[0] == 0xE5: continue
        if e[:11] == b'.          ': struct.pack_into('<H', im.d, s + 26, new[0])
        elif e[11] & 0x10 and e[:2] != b'..':
            for t in im.dirslots(struct.unpack_from('<H', im.d, s + 26)[0]):
                if im.d[t:t + 11] == b'..         ': struct.pack_into('<H', im.d, t + 26, new[0]); break

def apply(path, f, boot, mat):
    """path のイメージに手順 f を当てた本体を返す。boot：当てたあとの起動セクタ（1024 バイト）"""
    im = x68fs.Img(path); src = files(im); new = {o['path']: content(o, src, mat) for o in f['out']}
    # items：置き直すファイル [パス, 中身, 確かめ済みのイメージでの場所, ディレクトリの項目]。書き換えるもののほか、場所を空けるために動かすものも含む
    items = [[o['path'], new[o['path']], o['chain'], bytes.fromhex(o['ent']), o['slot']] for o in f['out']]
    dirs = []; hs = {c for o in f['out'] if o['path'] == 'HUMAN.SYS' for c in o['chain']}
    for e in list(im.walk()):
        p = e[0].upper().rstrip('/')
        if p in new or p in f['del']: continue
        h = im.find(p); ch = im.chain(h[2]) if h[2] else []
        if e[1] & 0x10:
            if p in f['mvd'] or hs & set(ch): dirs.append((p, f['mvd'].get(p, [])))
        elif p in f['mv'] or hs & set(ch):
            m = f['mv'].get(p, []); n = (h[3] + im.csz - 1) // im.csz
            items.append([p, src[p], m if len(m) == n else [], bytes(im.d[h[0]:h[0] + 32]), h[0]])
    for p in [i[0] for i in items] + f['del']:          # 前の中身の場所を空ける
        h = im.find(p)
        for c in im.chain(h[2]) if h and h[2] else []: im.fput(c, 0)
        if h and p in f['del']: im.d[h[0]] = 0xE5
    keep = {c for i in items for c in i[2]} | hs
    own = {c for e in im.walk() for h in [im.find(e[0].rstrip('/'))] if h and h[2] for c in im.chain(h[2])}
    for c in keep:                                      # 「使用中」の印だけがあって、どのファイルのものでもない場所は空きとして使う
        if c not in own: im.fput(c, 0)
    for p, want in dirs: movedir(im, p, want, keep)
    slot = {i[0]: h[0] for i in items for h in [im.find(i[0])] if h}
    free = set(im.free()); late = []; put = {}
    for i in items:                                     # 確かめ済みのイメージと同じ場所が空いていれば、そこへ置く
        n = (len(i[1]) + im.csz - 1) // im.csz
        if len(i[2]) == n and set(i[2]) <= free: put[i[0]] = i[2]; free -= set(i[2])
        else: late.append((i, n))
    pool = [c for c in sorted(free) if c not in keep] + [c for c in sorted(free) if c in keep]
    for i, n in late:
        if i[0] == 'HUMAN.SYS': raise Cannot('HUMAN.SYS を置く場所が使われている')
        if len(pool) < n: raise Cannot('ディスクの空きが足りない')
        put[i[0]] = pool[:n]; pool = pool[n:]
    for p, b, _, ent, want in items:
        ch = put[p]
        for i, c in enumerate(ch):
            u = im.coff(c); im.d[u:u + im.csz] = b[i * im.csz:(i + 1) * im.csz].ljust(im.csz, b'\0'); im.fput(c, ch[i + 1] if i + 1 < len(ch) else im.END)
        s = slot.get(p)
        if s is None:
            up = p.rsplit('/', 1)[0] if '/' in p else ''; h = im.find(up) if up else None
            if up and h is None: raise Cannot('フォルダ %s が無い' % up)
            sl = im.dirslots(h[2] if h else 0); z = [x for x in sl if im.d[x] in (0, 0xE5)]
            if not z: raise Cannot('ディレクトリに空きが無い')
            end = next((x for x in sl if im.d[x] == 0), None)
            s = want if want in z and (end is None or sl.index(want) <= sl.index(end)) else z[0]
        e = bytearray(ent); struct.pack_into('<H', e, 26, ch[0] if ch else 0); struct.pack_into('<I', e, 28, len(b)); im.d[s:s + 32] = e
    im.d[:1024] = boot
    # 読み直して確かめる
    got = files(im); want = {p: b for p, b in src.items() if p not in f['del']}; want.update(new)
    if got != want: raise Cannot('書いた結果が合わない')
    used = [c for e in im.walk() for h in [im.find(e[0].rstrip('/'))] if h and h[2] for c in im.chain(h[2])]
    if len(used) != len(set(used)): raise Cannot('ディスクの使用状況の表が壊れている')
    return bytes(im.d)
