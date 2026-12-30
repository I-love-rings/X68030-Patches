# Human68k のフロッピーイメージ（.dim／生の 2HD）を読み書きする小さな道具。
#   python x68fs.py ls   <イメージ>
#   python x68fs.py x    <イメージ> <出力フォルダ>          全部取り出す
#   python x68fs.py get  <イメージ> <中のパス> <出力ファイル>
#   python x68fs.py put  <イメージ> <中のパス> <入力ファイル>   置き換え・追加（その場で書き換える）
#   python x68fs.py del  <イメージ> <中のパス>
import sys, struct, os


class Img:
    LIM = 0xFF0     # これ以上の FAT の値は「終わり」などの印
    END = 0xFFF     # 鎖の終わりに書く値
    def __init__(self, path):
        self.path = path
        b = open(path, 'rb').read()
        self.head = b''
        if path.lower().endswith('.dim'):
            assert b[0xAB:0xB6] == b'DIFC HEADER', 'DIM ではない'
            self.head, b = b[:256], b[256:]
        self.d = bytearray(b)
        d = self.d
        self.bps = struct.unpack('>H', d[0x12:0x14])[0]
        self.spc = d[0x14]; self.nfat = d[0x15]
        self.rsv = struct.unpack('>H', d[0x16:0x18])[0]
        self.nroot = struct.unpack('>H', d[0x18:0x1A])[0]
        self.total = struct.unpack('>H', d[0x1A:0x1C])[0]
        self.spf = d[0x1D]
        if self.bps not in (256, 512, 1024) or self.spc == 0 or self.nfat == 0:
            # PC 式（リトルエンディアン、$0B〜）の BPB を持つディスク（X68IPL30 など）
            self.bps = struct.unpack('<H', d[0x0B:0x0D])[0]
            self.spc = d[0x0D]; self.rsv = struct.unpack('<H', d[0x0E:0x10])[0]; self.nfat = d[0x10]
            self.nroot = struct.unpack('<H', d[0x11:0x13])[0]; self.total = struct.unpack('<H', d[0x13:0x15])[0]
            self.spf = struct.unpack('<H', d[0x16:0x18])[0]
        sig = bytes(d[2:12]); std = (1024, 1, 2, 1, 192, 1232, 2)
        if sig.startswith(b'2HDE'):
            # 2HDE（1 トラック 9 セクタ、1440 セクタ）。PC 式の BPB が $0C から始まる
            self.bps = struct.unpack('<H', d[0x0C:0x0E])[0]
            self.spc = d[0x0E]; self.rsv = struct.unpack('<H', d[0x0F:0x11])[0]; self.nfat = d[0x11]
            self.nroot = struct.unpack('<H', d[0x12:0x14])[0]; self.total = struct.unpack('<H', d[0x14:0x16])[0]
            self.spf = struct.unpack('<H', d[0x17:0x19])[0]
        elif sig == b'9SCFMT IPL' and (self.nfat, self.spf) == (3, 1):
            # 9SCFMT IPL v1.02 は「FAT 3 個 × 1 セクタ」と書くが、実際は 3 セクタの FAT が 1 個
            self.nfat, self.spf = 1, 3
        elif ((self.bps, self.spc, self.nfat, self.rsv, self.nroot, self.total, self.spf) != std and len(d) == 1261568
              and d[0x400:0x403] == d[0xC00:0xC03] and d[0x401:0x403] == b'\xff\xff' and d[0x400] >= 0xF0):
            # 起動セクタに BPB が無い（独自の起動プログラム）か壊れているが、並びは標準の 2HD（FAT 2 個 × 2 セクタ、ルート 192 個）
            self.bps, self.spc, self.nfat, self.rsv, self.nroot, self.total, self.spf = std; self.nobpb = True
        if self.bps not in (256, 512, 1024) or self.spc == 0 or self.nfat == 0 or self.nfat > 2 or self.spf == 0:
            raise ValueError('Human68k の BPB が無い')
        self.fat0 = self.rsv * self.bps
        self.root = (self.rsv + self.nfat * self.spf) * self.bps
        self.data = self.root + self.nroot * 32
        self.csz = self.spc * self.bps
        self.nclus = (len(d) - self.data) // self.csz

    def save(self, path=None):
        open(path or self.path, 'wb').write(self.head + bytes(self.d))

    def fget(self, c):
        o = self.fat0 + c * 3 // 2; v = self.d[o] | self.d[o + 1] << 8
        return (v >> 4) if c & 1 else (v & 0xFFF)

    def fput(self, c, v):
        for k in range(self.nfat):
            o = self.fat0 + k * self.spf * self.bps + c * 3 // 2
            if c & 1:
                self.d[o] = (self.d[o] & 0x0F) | ((v << 4) & 0xF0); self.d[o + 1] = v >> 4
            else:
                self.d[o] = v & 0xFF; self.d[o + 1] = (self.d[o + 1] & 0xF0) | (v >> 8)

    def chain(self, c):
        r = []
        while 2 <= c < self.LIM and len(r) < 70000:
            r.append(c); c = self.fget(c)
        return r

    def coff(self, c):
        return self.data + (c - 2) * self.csz

    def readchain(self, c, size=None):
        b = b''.join(bytes(self.d[self.coff(x):self.coff(x) + self.csz]) for x in self.chain(c))
        return b if size is None else b[:size]

    # ディレクトリは「エントリの置き場所（イメージ内の番地）の並び」で扱う
    def dirslots(self, c):
        if c == 0:
            return list(range(self.root, self.data, 32))
        r = []
        for x in self.chain(c):
            r += list(range(self.coff(x), self.coff(x) + self.csz, 32))
        return r

    @staticmethod
    def ename(e):
        n = (e[0:8] + e[12:22]).rstrip(b' \x00'); x = e[8:11].rstrip(b' \x00')
        if n[:1] == b'\x05':
            n = b'\xe5' + n[1:]
        s = n.decode('cp932', 'replace') + ('.' + x.decode('cp932', 'replace') if x else '')
        return s

    def entries(self, c):
        for o in self.dirslots(c):
            e = self.d[o:o + 32]
            if e[0] == 0:
                break
            if e[0] == 0xE5 or e[11] & 8:
                continue
            name = self.ename(e)
            if name in ('.', '..'):
                continue
            yield o, name, e[11], struct.unpack('<H', e[26:28])[0], struct.unpack('<I', e[28:32])[0], struct.unpack('<HH', e[22:26])

    def find(self, path):
        """(エントリの番地, 属性, 先頭クラスタ, 大きさ, 親ディレクトリのクラスタ)。無ければ None"""
        parts = [p for p in path.replace('\\', '/').split('/') if p]
        c = 0; hit = None
        for i, p in enumerate(parts):
            hit = None
            for o, name, attr, cl, size, _ in self.entries(c):
                if name.upper() == p.upper():
                    hit = (o, attr, cl, size, c); break
            if hit is None:
                return None
            if i < len(parts) - 1:
                c = hit[2]
        return hit

    def walk(self, c=0, pre='', _seen=None):
        _seen = set() if _seen is None else _seen
        for o, name, attr, cl, size, dt in self.entries(c):
            if attr & 0x10:
                yield pre + name + '/', attr, 0, dt
                if cl in _seen or cl == c or len(pre) > 200: continue      # 壊れたディレクトリ（自分自身を指すもの）はたどらない
                _seen.add(cl)
                yield from self.walk(cl, pre + name + '/', _seen)
            else:
                yield pre + name, attr, size, dt

    def read(self, path):
        h = self.find(path)
        if h is None:
            raise FileNotFoundError(path)
        return self.readchain(h[2], h[3])

    def free(self):
        return [c for c in range(2, self.nclus + 2) if self.fget(c) == 0]

    def stamp(self, path):
        """(時刻, 日付) の生の値。write の dt に渡せる"""
        h = self.find(path)
        return struct.unpack('<HH', self.d[h[0] + 22:h[0] + 26])

    def write(self, path, body, dt=None, attr=None):
        h = self.find(path)
        need = (len(body) + self.csz - 1) // self.csz
        if h:
            o, attr, cl, size, parent = h
            old = self.chain(cl)
        else:
            parts = [p for p in path.replace('\\', '/').split('/') if p]
            parent = 0
            if len(parts) > 1:
                ph = self.find('/'.join(parts[:-1]))
                if ph is None:
                    raise FileNotFoundError('/'.join(parts[:-1]))
                parent = ph[2]
            o = None
            for s in self.dirslots(parent):
                if self.d[s] in (0, 0xE5):
                    o = s; break
            if o is None:
                raise IOError('ディレクトリに空きが無い')
            n, _, x = parts[-1].partition('.')
            nb = n.encode('cp932'); xb = x.encode('cp932')
            ent = bytearray(32)
            ent[0:8] = nb[:8].ljust(8); ent[8:11] = xb[:3].ljust(3); ent[12:22] = nb[8:18].ljust(10, b'\0')
            ent[11] = 0x20
            struct.pack_into('<HH', ent, 22, 0x6000, 0x1F99)
            self.d[o:o + 32] = ent
            old = []
        cl = old[:need]
        if len(cl) < need:
            fr = self.free()
            if len(fr) < need - len(cl):
                raise IOError('空きが足りない')
            cl += fr[:need - len(cl)]
        for x in old[need:]:
            self.fput(x, 0)
        for i, x in enumerate(cl):
            self.d[self.coff(x):self.coff(x) + self.csz] = body[i * self.csz:(i + 1) * self.csz].ljust(self.csz, b'\0')
            self.fput(x, cl[i + 1] if i + 1 < need else self.END)
        struct.pack_into('<H', self.d, o + 26, cl[0] if cl else 0)
        struct.pack_into('<I', self.d, o + 28, len(body))
        if dt is not None:
            struct.pack_into('<HH', self.d, o + 22, *dt)
        if attr is not None:
            self.d[o + 11] = attr

    def delete(self, path):
        h = self.find(path)
        if h is None:
            raise FileNotFoundError(path)
        for x in self.chain(h[2]):
            self.fput(x, 0)
        self.d[h[0]] = 0xE5


def fmt_dt(dt):
    t, d = dt
    return '%04d-%02d-%02d %02d:%02d:%02d' % (1980 + (d >> 9), d >> 5 & 15, d & 31, t >> 11, t >> 5 & 63, (t & 31) * 2)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    cmd, path = sys.argv[1], sys.argv[2]
    im = Img(path)
    if cmd == 'ls':
        for name, attr, size, dt in im.walk():
            print('%8d  %s  %s' % (size, fmt_dt(dt), name))
        print('空き', len(im.free()) * im.csz)
    elif cmd == 'x':
        out = sys.argv[3]
        for name, attr, size, dt in im.walk():
            p = os.path.join(out, name.replace('/', os.sep))
            if name.endswith('/'):
                os.makedirs(p, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, 'wb').write(im.read(name))
    elif cmd == 'get':
        open(sys.argv[4], 'wb').write(im.read(sys.argv[3]))
    elif cmd == 'put':
        im.write(sys.argv[3], open(sys.argv[4], 'rb').read()); im.save()
    elif cmd == 'del':
        im.delete(sys.argv[3]); im.save()
