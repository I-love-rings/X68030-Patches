#!/usr/bin/env python3
# X68030 対応パッチ集：フォルダの中の X68000 のフロッピーイメージを調べ、対応しているものに X68030 対応パッチを当てる。
#
#   python patch030.py <イメージのフォルダ>                    パッチを当てる（元のイメージは「名前.bak」を足して残す）
#   python patch030.py <イメージのフォルダ> --dry-run          調べるだけ（何も書き換えない）
#   python patch030.py <イメージのフォルダ> --materials <材料のフォルダ>   材料の置き場を指定する（既定はこのスクリプトの隣の「材料」）
#   python patch030.py --list                                 対応しているイメージと、要る材料の一覧
#   python patch030.py <イメージのフォルダ> --restore          .bak から元に戻す
#
# 必要なもの：Python 3.8 以上（追加のライブラリは要らない）。
# このパッチ集には、ゲーム本体・Human68k・ドライバは入っていない。要るものは利用者が「材料」フォルダに置く（README を参照）。
# 他の方が作ったパッチは、配布が認められているものだけを「同梱パッチ」フォルダに入れてある。
import sys, os, io, json, gzip, hashlib, argparse, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import x68fs, lzh, lzx, lzpack, d30p, bup, relpack, float2p030, byfile
EXT = ('.dim', '.xdf', '.hdm', '.2hd')
VIRUS = bytes.fromhex('43f900002000323c9070243c03000001263c00000400')      # 起動セクタ感染型ウイルスの印
md5 = lambda b: hashlib.md5(bytes(b)).hexdigest()

def split(path):
    """(見出し, 本体)。.dim は先頭 256 バイトが見出し"""
    b = open(path, 'rb').read()
    if path.lower().endswith('.dim') and b[0xAB:0xB6] == b'DIFC HEADER': return b[:256], b[256:]
    return b'', b

class Materials:
    """材料フォルダの中のファイルと、ディスクイメージの中のファイル・起動セクタを、md5 で引けるようにする"""
    def __init__(self, folder, want, sizes=()):
        self.by = {}; want = set(want); self.sizes = set(sizes)
        if not os.path.isdir(folder): return
        for r, ds, fs in os.walk(folder):
            for f in fs:
                p = os.path.join(r, f)
                try:
                    if os.path.getsize(p) > 64 << 20: continue
                    b = open(p, 'rb').read()
                except OSError: continue
                self.by.setdefault(md5(b), b)
                if f.lower().endswith('.lzh'): self.archive(b)
                if f.lower().endswith('.zip'): self.zip(b)
                if not f.lower().endswith(EXT): continue
                try:
                    im = x68fs.Img(p)
                    self.by.setdefault(md5(im.d[:1024]), bytes(im.d[:1024]))
                    for n, a, s, d in im.walk():
                        if a & 0x18 or s > 4 << 20: continue
                        c = im.read(n)
                        self.by.setdefault(md5(c), c)
                        if n.lower().endswith('.lzh'): self.archive(c)
                except Exception: pass
        self.by = {k: v for k, v in self.by.items() if k in want}
    def archive(self, b):
        """LZH 書庫の中のファイル（大きさが材料と同じものだけ展開する）"""
        try:
            for name, osize, info in lzh.members(b):
                if osize in self.sizes:
                    try: c = lzh.extract(b, info); self.by.setdefault(md5(c), c)
                    except Exception: pass
        except Exception: pass
    def zip(self, b):
        """ZIP 書庫の中のファイル"""
        try:
            with zipfile.ZipFile(io.BytesIO(b)) as z:
                for i in z.infolist():
                    if i.file_size in self.sizes:
                        c = z.read(i); self.by.setdefault(md5(c), c)
                    elif i.filename.lower().endswith('.lzh') and i.file_size < 8 << 20: self.archive(z.read(i))
        except Exception: pass

class Patcher:
    def __init__(self, data, mats):
        self.D = data; self.M = mats; self.U = data['unit']; self.cache = {}; self.DER = data.get('derived', {}); self.GEN = data['generated']; self.img = None; self.own = None; self.others = {}
        self.gsize = {data['materials'][m]['size'] for m in self.GEN.values()}
    def open(self, path):
        """これから当てるイメージ。他の方の差分（BFD）は、このイメージの中のファイルに当てる"""
        self.img = path
        for k in [k for k in self.cache if k in self.DER or k in self.GEN]: del self.cache[k]
        self.own = None
    def inside(self, m):
        """材料フォルダに無い材料が、当てるイメージの中にもとから入っていれば、それを使う"""
        if self.own is None:
            self.own = {}
            try:
                im = x68fs.Img(self.img)
                for n, a, s, d in im.walk():
                    if not a & 0x18 and s in self.gsize: c = im.read(n); self.own[md5(c)] = c
            except Exception: pass
        return self.own.get(m['md5'])
    def mat(self, mid):
        if mid in self.cache: return self.cache[mid]
        if mid in self.DER:
            e = self.DER[mid]; b = None
            if e.get('make') in ('relpack', 'lzpack'):          # イメージの中のプログラムの再配置表を詰めたもの、圧縮したもの（ディスクの空きが足りないとき）
                try:
                    b = {'relpack': relpack, 'lzpack': lzpack}[e['make']].pack(x68fs.Img(self.img).read(e['from']))
                    if md5(b) != e['md5']: b = None
                except Exception: b = None
                self.cache[mid] = b; return b
            if e.get('make') == 'copy':             # 同じ作品の別のディスクに入っている同じ名前のファイルを、そのまま使うもの
                try:
                    b = x68fs.Img(self.others[e['disk']]).read(e['from'])
                    if md5(b) != e['md5']: b = None
                except Exception: b = None
                self.cache[mid] = b; return b
            bfd = self.mat(e['bfd'])
            if bfd is not None:
                try:
                    # 差分を当てる元のファイルは、ふつうはこのイメージの中。別のディスクにあるときは、同じフォルダからそのディスクを探す
                    src = self.others.get(e['disk']) if e.get('disk') else self.img
                    b = x68fs.Img(src).read(e['from'])
                    if e.get('unlzx'): b = lzx.unpack(b)          # LZX で圧縮されたプログラムは、展開してから当てる
                    a = b; b = bup.apply(b, bfd, index=e['index'], strict=False)
                    if 'd30' in e: b = d30p.make(a, b, [(o, bytes.fromhex(h)) for o, h in e['d30']])          # 起動のときに当てる差分の形にする
                    if md5(b) != e['md5']: b = None
                except Exception: b = None
        elif mid in self.D['generated']:
            m = self.D['materials'][self.D['generated'][mid]]          # 材料を自作の差分で書き換えたもの（float2p）
            src = self.M.by.get(m['md5']) or self.inside(m)
            b = None if src is None else bytes(float2p030.patch(src))
        else:
            b = self.M.by.get(self.D['materials'][mid]['md5'])
        self.cache[mid] = b; return b
    def missing(self, rec):
        out = []
        for m in rec['mats']:
            if self.mat(m) is None:
                if m in self.DER and 'bfd' not in self.DER[m]: out.append(('@' if self.DER[m].get('disk') and self.DER[m]['disk'] not in self.others else '!') + m); continue
                base = self.DER[m]['bfd'] if m in self.DER else self.D['generated'].get(m, m)
                if m in self.DER and self.DER[m].get('disk') and self.DER[m]['disk'] not in self.others: base = '@' + m          # 元のファイルがあるディスクが見つからない
                elif m in self.DER and self.mat(base) is not None: base = '!' + m          # 差分はあるのに当たらない
                out.append(base)
        return sorted(set(out))
    def apply(self, rec, body):
        U = self.U; out = bytearray(len(body))
        for i, k, o, n, ln in rec['runs']:
            d = i * U
            if k == 'o': out[d:d + n * U] = body[o:o + n * U]
            elif k == 'z': pass
            else:
                kind, mid = k.split(':', 1); b = self.mat(mid)
                if n > 1 or ln == U: out[d:d + n * U] = b[o:o + n * U]
                else:
                    out[d:d + ln] = b[o:o + ln]
                    if kind == 'mo': out[d + ln:d + U] = body[d + ln:d + U]
        for off, hx in rec['edits']:
            b = bytes.fromhex(hx); out[off:off + len(b)] = b
        return bytes(out)

def load():
    return json.load(gzip.open(os.path.join(HERE, 'patches.json.gz'), 'rt', encoding='utf-8'))

class Near:
    """全体の md5 が合わないディスクを、中のファイルで見分ける（セーブデータを書いたものなど）"""
    def __init__(self, D):
        self.old = []; self.done = []; seen = set()
        for name, rec in D['disks'].items():
            for r in [rec] + rec.get('alts', []):
                f = r.get('f'); t = r['orig_tail']; sig = D.get('sigs', {}).get(t)
                if not f or not sig: continue
                touched = {o['path'] for o in f['out']} | set(f['del'])
                if t not in seen: seen.add(t); self.old.append((name, t, sig, touched))
                self.done.append((name, byfile.after(sig, f), {o['path'] for o in f['out']}))
    def look(self, path, size):
        """('元', 名前, 元の印, 変わっていたファイル)、('済', 名前, None, …)、または None"""
        try: have0 = byfile.files(x68fs.Img(path))
        except Exception: return None
        have = {p: byfile.h8(b) for p, b in have0.items()}; best = None
        for kind, rows in (('元', self.old), ('済', self.done)):
            for row in rows:
                name, t, sig, touched = row if kind == '元' else (row[0], None, row[1], row[2])
                d = byfile.compare(sig, have, touched)
                if d is None: continue
                more = [p for p in have if p not in sig]
                if any(byfile.isprog(p, have0[p]) for p in more): continue          # 知らないプログラムが増えているものは、別の版とみなす
                if best is None or len(d) + len(more) < len(best[3]): best = (kind, name, t, sorted(d + more))
        return best

def images(folder):
    for r, ds, fs in os.walk(folder):
        for f in sorted(fs):
            if f.lower().endswith(EXT): yield os.path.join(r, f)

def main():
    if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(errors='replace')
    ap = argparse.ArgumentParser(description='X68030 対応パッチ集')
    ap.add_argument('folder', nargs='?'); ap.add_argument('--materials', default=os.path.join(HERE, '材料'))
    ap.add_argument('--dry-run', action='store_true'); ap.add_argument('--list', action='store_true'); ap.add_argument('--restore', action='store_true')
    a = ap.parse_args(); D = load()
    if a.list:
        for name, rec in D['disks'].items():
            ms = [D['materials'][D.get('derived', {}).get(m, {}).get('bfd') or D['generated'].get(m, m)] for m in rec['mats'] if not D.get('derived', {}).get(m, {}).get('make')]
            ms = sorted({m['src'] for m in ms if not m.get('bundled')})
            print('%s\n    分類：%s\n    材料：%s' % (name, rec['kind'], '、'.join(ms) or 'なし'))
        return 0
    if not a.folder or not os.path.isdir(a.folder): ap.error('イメージのフォルダを指定してください')
    if a.restore:
        n = 0
        for r, ds, fs in os.walk(a.folder):
            for f in fs:
                if f.lower().endswith('.bak') and f[:-4].lower().endswith(EXT):
                    p = os.path.join(r, f); q = p[:-4]
                    if a.dry_run: print('戻せる：', q); continue
                    if os.path.exists(q): os.remove(q)
                    os.rename(p, q); n += 1; print('戻した：', q)
        print('%d 個を元に戻しました' % n); return 0
    recs = [r for rec in D['disks'].values() for r in [rec] + rec.get('alts', [])]          # alts：同じディスクの別の状態と、材料が無いときの代わり
    by_orig = {}
    for r in recs: by_orig.setdefault(r['orig_tail'], []).append(r)
    by_new = {k for r in recs for k in [r['new_tail']] + r.get('old_tails', [])}          # old_tails：前の版のパッチ集で当てたもの
    stale = {k for r in recs for k in r.get('stale', [])}          # stale：もっと前の版で当てたもので、そのまま更新できないもの
    want = {m['md5'] for m in D['materials'].values()}
    near = Near(D)
    sizes = {m['size'] for m in D['materials'].values()}; M = Materials(a.materials, want, sizes)
    M.by.update(Materials(os.path.join(HERE, '同梱パッチ'), want, sizes).by)          # 配布が認められていて、このパッチ集に入れてあるもの
    P = Patcher(D, M)
    done = skip = lack = 0; need = {}
    # 別のディスクの中のファイルを使うタイトルのために、フォルダの中のイメージを中身で引けるようにしておく
    cross = {k: e['disk'] for e in D.get('derived', {}).values() if e.get('disk') for k in (e['disk'], e.get('disk_new'))}      # 当てたあとのディスクでもよいもの：disk_new
    if cross:
        for p in images(a.folder):
            try: k = md5(split(p)[1][1024:])
            except OSError: continue
            if k in cross: P.others.setdefault(cross[k], p)
    for p in images(a.folder):
        try: head, body = split(p)
        except OSError as e: print('読めない：', p, e); continue
        key = md5(body[1024:])
        if key in by_new and key not in by_orig: print('適用済み：', p); skip += 1; continue
        if key in stale and key not in by_orig: print('前の版のパッチが当たっています。控え（.bak）から元に戻して、当て直してください：', p); skip += 1; continue
        cand = [r for r in by_orig.get(key, []) if r['len'] == len(body)]; hit = None
        if not cand:
            hit = near.look(p, len(body))
            if hit is None: continue
            memo = '（中身が少し変わったディスク。%s）' % ('変わっていたファイル：' + '、'.join(hit[3][:8]) + (' ほか' if len(hit[3]) > 8 else '') if hit[3] else 'ファイルは元と同じ')
            if hit[0] == '済': print('適用済み：%s%s' % (p, memo)); skip += 1; continue
            cand = [r for r in by_orig[hit[2]] if r.get('f') and r['len'] == len(body)]
            if not cand: continue
        P.open(p); rec = next((r for r in cand if not P.missing(r)), cand[0]); miss = P.missing(rec)          # 材料がそろう最初の手順を使う
        if rec is not cand[0] and not miss: print('float2p が無いので、3.02 の FLOAT2.X を使います：', p)
        far = [m[1:] for m in miss if m.startswith('@')]
        if far: print('同じフォルダに「%s」の元のイメージが要ります（当てません）：%s' % ('」「'.join(sorted({P.DER[m]['disk_name'] for m in far})), p)); lack += 1; continue
        if any(m.startswith('!') for m in miss): print('差分が当たらない（イメージの中のファイルが、差分の対象の版と違います）：', p); continue
        if miss:
            lack += 1; print('材料が足りない：%s\n    %s' % (p, '、'.join(sorted({D['materials'][m]['src'] for m in miss}))))
            for m in miss: need[m] = D['materials'][m]
            continue
        new = P.apply(rec, body)
        if rec.get('byf') and not hit: hit = ('', '', key, []); memo = '（ファイル単位）'          # 組み立てた結果の md5 を持たない手順
        if hit:          # ファイル単位で当てる
            try: new = byfile.apply(p, rec['f'], new[:1024], P.mat)
            except byfile.Cannot as e: print('当てられない：%s%s\n    %s' % (p, memo, e)); continue
        elif md5(new[1024:]) != rec['new_tail']: print('組み立てた結果が合わない（当てません）：', p); continue
        keep_boot = new[:1024] == body[:1024]
        if keep_boot and VIRUS in body[:0x3000]: print('注意：起動セクタにウイルスの印があります（このパッチは起動セクタを書き換えません）：', p)
        if a.dry_run: print('当てられる：', p + (memo if hit else '')); done += 1; continue
        bak = p + '.bak'
        if os.path.exists(bak) and not rec.get('up'): print('控え %s がもうあるので、当てません' % bak); continue
        tmp = p + '.tmp'
        with open(tmp, 'wb') as f: f.write(head + new)
        if not os.path.exists(bak): os.rename(p, bak)
        os.replace(tmp, p)          # up：前の版のパッチを当てたディスクの更新。最初に残した控え（元のディスク）はそのまま使う
        print('当てた：%s（元は %s）%s' % (p, os.path.basename(bak), '\n    ' + memo + (' 変わっていたファイルは、そのまま残しました' if hit[3] else '') if hit else '')); done += 1
    print('\n%s %d 個、適用済み %d 個、材料が足りない %d 個' % ('当てられる' if a.dry_run else '当てた', done, skip, lack))
    if need:
        print('\n足りない材料（「材料」フォルダに置いてください。ファイル名は問いません。ディスクイメージや LZH・ZIP の書庫のままでも構いません）：')
        for m in need.values(): print('  %s（%s、%d バイト、md5 %s）' % (m['src'], m['name'], m['size'], m['md5']))
    return 0

if __name__ == '__main__':
    sys.exit(main())
