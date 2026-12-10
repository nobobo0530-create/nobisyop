#!/usr/bin/env python3
"""メルカリの出品を、金額だけ変えてラクマへ出す時の道具（2026-12-07 ユーザー要望「メルカリのを金額だけ変えて、コピー出品」）。
値下げ予約アプリの「ラクマへ出す」タブと、見回り（mercari-nesage-poll）の rakuma.md から使う。売上管理アプリのデータには触らない。

  python3 rakuma_list.py flags
      メルカリの出品一覧（予約アプリが持っている物）を、ラクマの今の出品と照らし、
      「ラクマに出ている=1／出ていない=0」の印を予約アプリへ送る。ラクマの出品は読み直す（約1分）。
  python3 rakuma_list.py mgmtjs / mgmtread / mgmtsave <ファイル>   flags が NEED_MGMT を出した時、管理番号を商品ページで読んで控え、判定をやり直す
  python3 rakuma_list.py readjs
      メルカリの商品ページで動かす JavaScript を出す。題名・値段・写真の枚数・カテゴリ・状態・ブランド・サイズの短い要約が戻り、
      1秒後に同じタブがラクマの出品画面へ移る（題名と説明文は、移る先のアドレスの # に載せて運ぶ。Claude の手を通さないので写しまちがいが無い）。
  python3 rakuma_list.py prep <メルカリid> <ラクマの値段>
      ~/Documents/nobushop_mail/rakuma_list/<id>/m.json（readjs の戻り値を Write でそのまま保存した物）を読み、
      写真を同じフォルダに保存し、ラクマの出品画面に入れる JavaScript（fill.js）を作って出す。
      もうラクマに同じ題名の出品がある時は DUP、メルカリで売れていれば SOLD と出して止まる。
"""
import difflib, io, json, os, re, subprocess, sys, unicodedata, urllib.request

B = os.path.expanduser('~/Documents/nobushop_mail/')
D = B + 'rakuma_list/'
API = 'https://nobisyop.vercel.app/api/nesage'
UA = {'User-Agent': 'Mozilla/5.0'}
norm = lambda t: re.sub(r'[^0-9a-zぁ-んァ-ヶ一-龥]', '', unicodedata.normalize('NFKC', t or '').lower())


def api(method, body=None, qs=''):
    key = open(B + 'nesage/key.txt').read().strip()
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:
        sys.exit('ERROR %s' % e)


def mg_tokens(t):
    """管理番号の文字から番号を拾う（「260918 261029」のように2つ並ぶ物もある）"""
    return set(re.findall(r'\d{5,6}[a-z]?(?:-[0-9a-z]+)*', unicodedata.normalize('NFKC', str(t or '')).lower()))


def r_tokens(v):
    d = unicodedata.normalize('NFKC', v.get('description') or '')
    out = set()
    for line in re.findall(r'管理番号[::]?\s*([^\n]+)', d):
        out |= mg_tokens(line)
    return out or mg_tokens(v.get('mgmtNo'))


ATTR = [r'総丈\s*(\d{2,3})', r'着丈\s*(\d{2,3})', r'(\d{1,2})号']


def conflict(t1, t2):
    """題名の 総丈・着丈・号数 が両方にあって違う＝別の物"""
    a, b = unicodedata.normalize('NFKC', t1 or ''), unicodedata.normalize('NFKC', t2 or '')
    for rx in ATTR:
        x, y = set(re.findall(rx, a)), set(re.findall(rx, b))
        if x and y and not (x & y):
            return True
    return False


class Matcher:
    """メルカリの1点が、もうラクマに出ているかを見る。
    2026-12-07：題名と1枚目の写真だけで見ていて、題名を変え写真も撮り直した物（バーバリーのワンショルダー、ブルーフォックスのブルゾン）を
    「ラクマに無い」と出してしまい、二重に出品した。管理番号も見るようにし、迷う物は「出ている」側に倒す（出さない方が安全）。"""

    def __init__(self, R):
        from PIL import Image
        self.R = R
        self.nt = {h: norm(v['title']) for h, v in R.items()}
        self.tk = {h: r_tokens(v) for h, v in R.items()}
        self.rv = {}
        for h in R:
            try:
                self.rv[h] = Image.open(B + 'rakuma_snap/img/' + h + '.jpg').convert('RGB').resize((24, 24))
            except Exception:
                pass

    def find(self, title, mgmt, mv, skip=()):
        """(理由, ラクマの出品, 新しい決まりで見つけたか) を返す。出ていなければ ('', None, False)。skip のラクマの出品は見ない"""
        from PIL import ImageChops, ImageStat
        nt = norm(title)
        if skip:
            full = (self.nt, self.tk, self.rv, self.R)
            self.nt = {h: v for h, v in self.nt.items() if h not in skip}
            self.rv = {h: v for h, v in self.rv.items() if h not in skip}
            self.R = {h: v for h, v in self.R.items() if h not in skip}
            try:
                return self.find(title, mgmt, mv)
            finally:
                self.nt, self.tk, self.rv, self.R = full
        for h, k in self.nt.items():
            if k == nt:
                return '同じ題名', h, False
        ratio = {h: difflib.SequenceMatcher(None, nt, k).ratio() for h, k in self.nt.items()}
        dist = {h: sum(ImageStat.Stat(ImageChops.difference(mv, v)).mean) / 3 for h, v in self.rv.items()} if mv is not None else {}
        bh = max(ratio, key=ratio.get, default=None)
        if bh and ratio[bh] >= 0.85:
            return '題名がほぼ同じ', bh, False
        dh = min(dist, key=dist.get, default=None)
        if dh and dist[dh] < 10:
            return '写真が同じ', dh, False
        mt = mg_tokens(mgmt)
        best = None
        for h in self.R:
            if conflict(title, self.R[h]['title']):
                continue
            r, d = ratio[h], dist.get(h, 999)
            if mt and (mt & self.tk[h]) and (r >= 0.6 or d < 25):
                sc = (2, r)
            elif r >= 0.7 and d < 25:
                sc = (1, r)
            else:
                continue
            if best is None or sc > best[0]:
                best = (sc, h)
        if best:
            return ('管理番号が同じで、題名か写真が近い' if best[0][0] == 2 else '題名と写真が近い'), best[1], True
        return '', None, False


def tdist(a, b):
    from PIL import ImageChops, ImageStat
    if a is None or b is None:
        return 999
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def bought_day(mg):
    """管理番号の頭の6桁（仕入れた日 YYMMDD）→ '2026-12-04'。読めなければ ''"""
    m = re.match(r'\s*(\d{2})(\d{2})(\d{2})', unicodedata.normalize('NFKC', str(mg or '')).lstrip('】]：: '))
    if not m or not (1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31):
        return ''
    d = '20%s-%s-%s' % m.groups()
    # 打ちまちがい（12/9 バーバリー トートの「291008」＝2029年）で、ありえない先の日付になる物は使わない
    import datetime
    return d if '2024-01-01' <= d <= datetime.date.today().isoformat() else ''


def find_dated(M, title, mg, mv, skip=()):
    """M.find と同じ。ただし、仕入れた日（管理番号の頭6桁）より前からラクマに出ている出品は同じ物ではありえないので除いて探し直す（題名がまったく同じ時は別）"""
    skip = set(skip)
    why, h, n = M.find(title, mg, mv, skip=skip) if skip else M.find(title, mg, mv)
    bought = bought_day(mg)
    while why and why != '同じ題名' and bought and (M.R[h].get('firstSeen') or '9')[:10] < bought:
        skip.add(h)
        why, h, n = M.find(title, mg, mv, skip=skip)
    return (why, h, n) if why else ('', None, False)


def judge(M, items, MG=None):
    """メルカリの出品ぜんぶを見て {id: (印, 理由, ラクマの出品)} を返す。印：1＝ラクマに出ている／0＝出ていない／'sim'＝似た出品はあるが、別の物らしい。
    2026-12-09 ユーザー「ラクマに出すのが、実際の数より少ない。似たようなものは反映されてない」：
    ラクマの1つの出品に、メルカリの似た物（パステルクロスミンク 総丈77 と 76、ロシアリス グレー系 など）が何点もまとめて「出ている」にされていた。
    ラクマの出品に同じ題名のメルカリの出品がほかにあり、写真もそれと違う時は、別の物として一覧に出す（似た出品があると注意を付ける）。
    メルカリに同じ物を2つ出している時（写真がほぼ同じ）は、今までどおり「出ている」のまま。似た物どうしで1つのラクマを取り合う時は、一番近い1点だけ「出ている」。"""
    MG = MG if MG is not None else mercari_mgmt()
    vec = {x['id']: thumb_vec(x['id']) for x in items}
    # 仕入れた日（管理番号の頭の6桁）より前からラクマに出ている物は、同じ物ではありえない。除いて探す（find_dated）
    # （12/9 サファイアミンク 総丈77 ¥29,800 は 12/4 の仕入れなのに、10/30 以前からラクマにある似た別のコートと同じ扱いになっていた）
    raw = {x['id']: find_dated(M, x['title'], MG.get(x['id'], ''), vec[x['id']]) for x in items}
    owners = {}  # ラクマの出品 → 題名がまったく同じメルカリの出品
    for x in items:
        why, h, _ = raw[x['id']]
        if why == '同じ題名':
            owners.setdefault(h, []).append(x['id'])
    fuzzy = {}  # ラクマの出品 → 題名が同じではないが近いメルカリの出品（近い順）
    for x in items:
        why, h, _ = raw[x['id']]
        if why and why != '同じ題名':
            fuzzy.setdefault(h, []).append(x)
    out = {}
    for x in items:
        why, h, new = raw[x['id']]
        out[x['id']] = (1 if why else 0, why, h)
    taken = set(owners)
    for h, xs in fuzzy.items():
        own = owners.get(h, [])
        nh = M.nt[h]
        xs.sort(key=lambda x: -difflib.SequenceMatcher(None, norm(x['title']), nh).ratio())
        for i, x in enumerate(xs):
            if own:
                same = any(tdist(vec[x['id']], vec[o]) < 10 for o in own)  # メルカリに同じ物を2つ出している
                if not same:
                    out[x['id']] = ('sim', raw[x['id']][0], h)
            elif i > 0 and tdist(vec[x['id']], vec[xs[0]['id']]) >= 10:
                out[x['id']] = ('sim', raw[x['id']][0], h)
    # 別の物と決める前に、ほかのラクマの出品（同じ管理番号で題名か写真が近い物など）にもう出ていないか、取られた出品を除いてもう一度見る
    # （12/9 グッチ バンブー ¥30,000 は、ラクマの別の題名 ¥28,000 に同じ管理番号 261005 で出ていた）
    for x in items:
        if out[x['id']][0] == 'sim':
            # 12/10：ここでも仕入れ日の決まりを使う（使っていなかったので、サファイアミンク 総丈77 が10/30からの別のコートに戻っていた）
            why2, h2, _ = find_dated(M, x['title'], MG.get(x['id'], ''), vec[x['id']], skip=taken | {out[x['id']][2]})
            if why2:
                out[x['id']] = (1, why2, h2)
    return out


def thumb_vec(mid):
    from PIL import Image
    p = D + 'thumbs/' + mid + '.jpg'
    try:
        os.makedirs(D + 'thumbs', exist_ok=True)
        if not os.path.exists(p):
            b = urllib.request.urlopen(urllib.request.Request('https://static.mercdn.net/thumb/item/webp/%s_1.jpg' % mid, headers=UA), timeout=20).read()
            Image.open(io.BytesIO(b)).convert('RGB').save(p)
        return Image.open(p).convert('RGB').resize((24, 24))
    except Exception:
        return None


def mercari_mgmt():
    """メルカリの出品一覧の控えにある管理番号（id → 番号）。新しい出品は入っていないことがある"""
    try:
        out = {k: v.get('mgmt') or '' for k, v in json.load(open(B + 'listings/mercari_items.json'))['items'].items()}
    except Exception:
        out = {}
    try:  # 控えに無い新しい出品の番号（商品ページで読んだ物。2026-12-09）
        out.update({k: v for k, v in json.load(open(D + 'mgmt_extra.json')).items() if v and not out.get(k)})
    except Exception:
        pass
    return out


def rakuma_now(refresh=True):
    """ラクマの出品（いま一覧に出ている物。売り切れ表示も含む）"""
    if refresh:
        subprocess.run([sys.executable, os.path.dirname(os.path.abspath(__file__)) + '/rakuma_snapshot.py'], capture_output=True, timeout=600)
    R0 = json.load(open(B + 'rakuma_snap/items.json'))
    last = max(v.get('lastSeen', '') for v in R0.values())
    return {h: v for h, v in R0.items() if v.get('lastSeen') == last and not v.get('missing')}, last


def cmd_flags():
    items = api('GET', None, '?items=1').get('items') or []
    if not items:
        sys.exit('ERROR メルカリの出品一覧が空です（先に一覧を新しくする）')
    R, last = rakuma_now()
    M = Matcher(R)
    J = judge(M, items)
    flags, sims, held = {}, {}, []
    for x in items:
        f, why, h = J[x['id']]
        flags[x['id']] = 1 if f == 1 else 0
        if f == 'sim':
            sims[x['id']] = ('ラクマに似た出品あり：¥%s %s' % (R[h].get('price'), R[h]['title']))[:120]
        elif f == 1 and why != '同じ題名':
            held.append('%s\n   メルカリ ¥%s %s\n   ラクマ   ¥%s %s\n' % (why, x['price'], x['title'], R[h].get('price'), R[h]['title']))
    r = api('POST', {'action': 'rk', 'flags': flags, 'sims': sims})
    open(D + 'held.txt', 'w').write('ラクマに似た出品があるので、「ラクマに無い物」から外した物（%s に調べた）\n\n' % last + '\n'.join(held))
    no = [x for x in items if flags.get(x['id']) == 0]
    print('OK' if r.get('ok') else r, 'メルカリ', len(items), '点 / ラクマに無い', len(no), '点（うち似た出品あり', len(sims), '点）/ 似た出品があるので外した', len(held), '点 / ラクマの読み直し', last)
    for x in sorted(no, key=lambda x: -(x.get('created') or 0))[:10]:
        print('  ', x['price'], x['title'][:40])
    # 管理番号がまだ分からないのに「ラクマにある」「似た出品あり」とした物。番号が無いと仕入れ日の決まりが効かず、
    # 似た別の物と取り違える（12/9 サファイアミンク）。商品ページで読む（mgmtjs → mgmtread → mgmtsave）
    MG = mercari_mgmt()
    try:
        tried = set(json.load(open(D + 'mgmt_extra.json')))
    except Exception:
        tried = set()
    need = [x['id'] for x in sorted(items, key=lambda x: -(x.get('created') or 0))
            if not MG.get(x['id']) and x['id'] not in tried and (J[x['id']][0] == 'sim' or (J[x['id']][0] == 1 and J[x['id']][1] != '同じ題名'))]
    json.dump(need[:60], open(D + 'need_mgmt.json', 'w'))
    print('NEED_MGMT', len(need[:60]), '点（管理番号を商品ページで読む。0 なら不要）')


MGMTJS = r"""(()=>{if(location.host!=='jp.mercari.com')return JSON.stringify({error:'PAGE メルカリのページではありません'});
if(window.__mgrun&&!window.__mgrun.done)return JSON.stringify({started:true,already:true});
const ids=__IDS__;const R=window.__mgrun={done:false,mg:{},n:0,err:''};
(async()=>{try{for(const id of ids){
  const f=document.createElement('iframe');f.style.cssText='width:1000px;height:800px;position:fixed;left:-3000px;top:0';f.src='/item/'+id;document.body.appendChild(f);
  let v=null;for(let k=0;k<25&&v===null;k++){await new Promise(r=>setTimeout(r,700));try{const d=f.contentDocument;const e=d.querySelector('[data-testid="description"]');
   if(e&&e.innerText.trim()){const m=e.innerText.match(/管理番号[：:\s]*([0-9A-Za-z\-]+)/);v=m?m[1]:'';}else if(d.body&&/該当する商品は削除|ページが見つかりません/.test(d.body.innerText||''))v='';}catch(e){}}
  f.remove();R.n++;if(v!==null)R.mg[id]=v;await new Promise(r=>setTimeout(r,800));}
}catch(e){R.err=String(e&&e.message||e);}R.done=true;})();
return JSON.stringify({started:true,count:ids.length});})()"""

MGMTREAD = r"""(()=>{const R=window.__mgrun;if(!R)return JSON.stringify({error:'まだ始まっていません'});return JSON.stringify({done:R.done,n:R.n,err:R.err,mg:R.mg});})()"""


def cmd_mgmtsave(path):
    d = json.load(open(path))
    if isinstance(d, str):
        d = json.loads(d)
    if not d.get('done'):
        sys.exit('ERROR まだ読み終わっていません')
    try:
        ex = json.load(open(D + 'mgmt_extra.json'))
    except Exception:
        ex = {}
    got = {k: str(v).strip() for k, v in (d.get('mg') or {}).items() if re.match(r'^m\d{6,}$', k)}
    for k, v in got.items():
        if v or k not in ex:
            ex[k] = v  # 番号の無い出品は '' で控え、次からは読みに行かない
    json.dump(ex, open(D + 'mgmt_extra.json', 'w'), ensure_ascii=False, indent=1)
    print('番号を控えました：%d点（番号あり %d点）。続けて判定をやり直します' % (len(got), sum(1 for v in got.values() if v)))
    cmd_flags()


READJS = r"""(()=>{const q=s=>document.querySelector(s);const tx=s=>((q(s)||{}).innerText||'').trim();const id=location.pathname.split('/item/')[1];const n=new Set([...document.querySelectorAll('img')].map(i=>i.src.split('?')[0]).filter(s=>s.indexOf('/item/detail/orig/photos/'+id+'_')>0)).size;const m={id,title:((q('h1')||{}).innerText||'').trim(),price:Number(tx('[data-testid="price"]').replace(/[^0-9]/g,'')),desc:tx('[data-testid="description"]').replace(/\r\n/g,'\n').replace(/\r/g,'\n'),photos:n,cat:[...document.querySelectorAll('[data-testid="item-detail-category"] a')].map(a=>a.innerText.trim()),cond:tx('[data-testid="商品の状態"]').split('\n')[0],brand:tx('[data-testid="ブランド"]'),size:tx('[data-testid="商品のサイズ"]'),sold:/売り切れ/.test(tx('[data-testid="checkout-button-container"]'))};const ok=!!(m.title&&m.desc&&n&&!m.sold);if(ok)setTimeout(()=>{location.href='https://fril.jp/item/new#nb='+encodeURIComponent(JSON.stringify({id:m.id,t:m.title,d:m.desc}))},1200);return JSON.stringify({id:m.id,title:m.title,price:m.price,descLen:m.desc.length,photos:n,cat:m.cat,cond:m.cond,brand:m.brand,size:m.size,sold:m.sold,mgmt:((m.desc.match(/管理番号[：:\s]*([0-9A-Za-z\- 　]+)/)||[])[1]||'').trim(),next:ok?'ラクマの出品画面へ移ります':'移りません'})})()"""

STATUS = {'新品、未使用': '5', '未使用に近い': '4', '目立った傷や汚れなし': '6', 'やや傷や汚れあり': '3', '傷や汚れあり': '2', '全体的に状態が悪い': '1'}
# メルカリのカテゴリ名 → ラクマのカテゴリ名（違う物だけ。あとは「・」を「/」に替えて同じ名前を探す）
CATMAP = {
    'リュック・バックパック': 'リュック/バックパック', 'ボディバッグ・ウエストポーチ': 'ボディバッグ/ウエストポーチ',
    'ジャケット・アウター': 'ジャケット/アウター', '毛皮・ファーコート': '毛皮/ファーコート', '小物': 'ファッション小物',
    'セカンドバッグ・クラッチバッグ': 'クラッチバッグ',
}


def size_map(s):
    s = unicodedata.normalize('NFKC', s or '').upper().replace(' ', '')
    if not s:
        return ''
    if 'FREE' in s or 'フリー' in s:
        return 'FREE / ONESIZE'
    for k, v in (('XXS', '~XS'), ('XS', '~XS'), ('SS', '~XS'), ('2XL', 'XXL~'), ('3L', 'XXL~'), ('3XL', 'XXL~'), ('4L', 'XXL~'), ('XXL', 'XXL~'), ('XL', 'XL'), ('LL', 'XL')):
        if s.startswith(k):
            return v
    return s[0] if s[0] in 'SML' else ''


def cmd_prep(mid, rprice):
    d = D + mid + '/'
    os.makedirs(d, exist_ok=True)
    m = json.load(open(d + 'm.json'))  # readjs の戻り値（短い要約）を Write で保存した物
    assert m.get('id') == mid, 'm.json の id が違う'
    if not (m.get('title') and m.get('photos')):
        sys.exit('ERROR 題名か写真の枚数が読めていません（商品ページを開き直して readjs をもう一度）')
    if m.get('sold'):
        print('SOLD メルカリでもう売れています'); return
    R, last = rakuma_now(refresh=False)
    M = Matcher(R)
    # 一覧を作る時と同じ judge で決める（2026-12-10 ユーザー「もう出ているってなってたけど、出てないのかなりある」：
    # ここだけ M.find をそのまま使っていて、仕入れ日より前からラクマにある似た別の出品（デミバフミンク 総丈74、パステルミンク 13号 など4点）を
    # 「もう出ている」と止めていた。一覧では「ラクマに無い」と出ていた物）
    mg = m.get('mgmt') or mercari_mgmt().get(mid, '')
    items = api('GET', None, '?items=1').get('items') or []
    if any(x['id'] == mid for x in items):
        MG = mercari_mgmt()
        if m.get('mgmt'):
            MG[mid] = m['mgmt']
        f, why, h = judge(M, items, MG)[mid]
        if f == 'sim':
            # 一覧で「似た出品あり（別の物らしい）」と注意を付けて見せ、ユーザーが選んだ物は出す（2026-12-09）
            print('SIM ラクマに似た出品はあるが別の物と判断（%s）：¥%s %s' % (why, R[h].get('price'), R[h]['title'][:40]))
            why = ''
        elif f == 0:
            why = ''
    else:
        why, h, _ = find_dated(M, m['title'], mg, thumb_vec(mid))
    if why:
        print('DUP もうラクマに出ている物のようです（%s）：¥%s %s' % (why, R[h].get('price'), R[h]['title'][:40])); return
    rprice = int(rprice)
    assert 300 <= rprice <= 9999999
    if m.get('price') and rprice * 2 < int(m['price']):
        print('PRICE ラクマの値段（¥%d）が、今のメルカリの値段（¥%d）の半分より安い' % (rprice, int(m['price']))); return
    title = m['title'].strip()[:65]
    note = []
    paths = []
    for n in range(1, min(int(m['photos']), 20) + 1):
        p = d + '%02d.jpg' % n
        if not os.path.exists(p):
            open(p, 'wb').write(urllib.request.urlopen(urllib.request.Request('https://static.mercdn.net/item/detail/orig/photos/%s_%d.jpg' % (mid, n), headers=UA), timeout=40).read())
        paths.append(p)
    cat = [CATMAP.get(c, c.replace('・', '/')) for c in m['cat'] if c != 'ファッション']
    st = STATUS.get(m.get('cond', ''), '')
    size = size_map(m.get('size'))
    brand = (m.get('brand') or '').strip()
    J = lambda x: json.dumps(x, ensure_ascii=False)
    js = ("await (async()=>{const sl=ms=>new Promise(r=>setTimeout(r,ms));"
          "const set=(el,v)=>{if(!el)return false;el.focus();const pr=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(pr,'value').set.call(el,v);el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur();return true};"
          "const ID=%s,ST=%s,P=%s,CAT=%s,BR=%s,SZ=%s;const out={};"
          "let nb=null;try{nb=JSON.parse(decodeURIComponent((location.hash||'').replace(/^#nb=/,'')))}catch(e){}"
          "if(!nb||nb.id!==ID||!nb.t||!nb.d)return JSON.stringify({error:'NOHASH 題名と説明文が届いていません（メルカリの商品ページで readjs を動かして移ってきた画面で動かす）'});"
          "const T=nb.t.trim().slice(0,65);let DSC=nb.d.trim();out.cut='';"
          "if(DSC.length>1000){const L=DSC.split('\\n');if(L[0].indexOf('We offer')===0){DSC=L.slice(1).join('\\n').replace(/^\\n+/,'');out.cut='先頭の英語1行を外した';}}"
          "if(DSC.length>1000){DSC=DSC.replace(/\\n{3,}/g,'\\n\\n');out.cut+=' 空行を詰めた';}"
          "if(DSC.length>1000)return JSON.stringify({error:'LONG 説明文が'+DSC.length+'文字（ラクマは1000文字まで）'});"
          "set(document.querySelector('input[name=itemName]'),T);set(document.querySelector('textarea[name=detail]'),DSC);if(ST)set(document.querySelector('select[name=status]'),ST);"
          # カテゴリ
          "out.cat=await (async()=>{document.querySelector('button[name=category]').click();await sl(1300);let root=document.querySelector('[role=dialog]');if(!root)return 'no dialog';"
          "for(let k=0;k<CAT.length;k++){const nm=CAT[k];if(k<CAT.length-1){const b=[...root.querySelectorAll('button')].find(b=>b.innerText.trim()===nm);if(!b)return 'NG '+nm+' が無い。候補: '+[...root.querySelectorAll('button')].map(b=>b.innerText.trim()).slice(0,40).join(',');if(b.getAttribute('aria-expanded')!=='true'){b.click();await sl(900);}root=b.closest('.chakra-accordion__item');}"
          "else{const lv=[...root.querySelectorAll('div')].filter(e=>e.children.length===0&&!e.closest('button')&&e.innerText.trim());const leaf=lv.find(e=>e.innerText.trim()===nm);if(!leaf)return 'NG '+nm+' が無い。候補: '+lv.map(e=>e.innerText.trim()).join(',');leaf.click();await sl(1300);}}"
          "return document.querySelector('button[name=category]').innerText.trim()})();"
          # サイズ（欄が出るカテゴリだけ）
          "const sb=document.querySelector('button[name=size]');if(sb){if(SZ){sb.click();await sl(1200);const d=document.querySelector('[role=dialog]');const e=d&&[...d.querySelectorAll('*')].find(e=>e.children.length===0&&e.innerText&&e.innerText.trim()===SZ);if(e){let t=e;while(t&&getComputedStyle(t).cursor!=='pointer')t=t.parentElement;(t||e).click();await sl(1000);}}out.size=document.querySelector('button[name=size]').innerText.trim();}else out.size='欄なし';"
          # ブランド
          "if(BR){const bb=[...document.querySelector('input[name=itemName]').closest('form').querySelectorAll('button')].find(b=>!b.name&&b.innerText.trim()==='指定なし');if(bb){bb.click();await sl(1300);const d=document.querySelector('[role=dialog]');const i=d&&d.querySelector('input');if(i){set(i,BR);await sl(2000);const e=[...d.querySelectorAll('*')].find(e=>e.children.length===0&&e.tagName!=='INPUT'&&e.innerText&&e.innerText.trim().toLowerCase()===BR.toLowerCase());if(e){let t=e;while(t&&getComputedStyle(t).cursor!=='pointer')t=t.parentElement;(t||e).click();await sl(1200);out.brand=BR;}else{out.brand='NG 候補: '+[...d.querySelectorAll('*')].filter(e=>e.children.length===0&&e.innerText&&e.innerText.trim()).map(e=>e.innerText.trim()).slice(2,14).join(',');}}}}else out.brand='なし';"
          "set(document.querySelector('input[name=sellPrice]'),String(P));await sl(900);"
          "const g=s=>document.querySelector(s);const tmp=[...document.querySelectorAll('img')].filter(i=>i.src.indexOf('/tmp_img/')>0).length;"
          "return JSON.stringify({title:T.slice(0,30),name:g('input[name=itemName]').value===T,desc:g('textarea[name=detail]').value===DSC,descLen:g('textarea[name=detail]').value.length,status:g('select[name=status]').value,price:g('input[name=sellPrice]').value,photos:tmp,carriage:g('select[name=carriage]').value,area:g('select[name=deliveryArea]').value,...out,dialog:!!document.querySelector('[role=dialog]')})})()"
          ) % (J(mid), J(st), rprice, J(cat), J(brand), J(size))
    open(d + 'fill.js', 'w').write(js)
    json.dump({'id': mid, 'title': title, 'mercari': m.get('price'), 'rakuma': rprice, 'photos': paths, 'cat': cat, 'status': st, 'size': size, 'brand': brand},
              open(d + 'plan.json', 'w'), ensure_ascii=False, indent=1)
    print(json.dumps({'title': title, 'rakuma': rprice, 'photos': paths, 'cat': ' > '.join(cat), 'status': st, 'size': size or '（なし）', 'brand': brand}, ensure_ascii=False))
    print('--- 下の JavaScript を、写真を入れた後のラクマ出品画面で1回動かす（%sfill.js にも保存）---' % d)
    print(js)


if __name__ == '__main__':  # ほかの道具（yahoo_relist.py）から読み込まれた時は、何も動かさない
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'flags':
        cmd_flags()
    elif cmd == 'readjs':
        print(READJS)
    elif cmd == 'mgmtjs':
        print(MGMTJS.replace('__IDS__', json.dumps(json.load(open(D + 'need_mgmt.json')))))
    elif cmd == 'mgmtread':
        print(MGMTREAD)
    elif cmd == 'mgmtsave':
        cmd_mgmtsave(sys.argv[2])
    elif cmd == 'prep':
        cmd_prep(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
