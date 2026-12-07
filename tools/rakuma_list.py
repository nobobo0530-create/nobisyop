#!/usr/bin/env python3
"""メルカリの出品を、金額だけ変えてラクマへ出す時の道具（2026-12-07 ユーザー要望「メルカリのを金額だけ変えて、コピー出品」）。
値下げ予約アプリの「ラクマへ出す」タブと、見回り（mercari-nesage-poll）の rakuma.md から使う。売上管理アプリのデータには触らない。

  python3 rakuma_list.py flags
      メルカリの出品一覧（予約アプリが持っている物）を、ラクマの今の出品と照らし、
      「ラクマに出ている=1／出ていない=0」の印を予約アプリへ送る。ラクマの出品は読み直す（約1分）。
  python3 rakuma_list.py readjs
      メルカリの商品ページで動かす JavaScript を出す（題名・説明・写真・カテゴリ・状態・ブランド・サイズを読み、
      予約アプリの置き場へ送る。画面に戻るのは短い要約だけ）。
  python3 rakuma_list.py prep <メルカリid> <ラクマの値段>
      readjs が送った中身を受け取り、写真を ~/Documents/nobushop_mail/rakuma_list/<id>/ に保存し、
      ラクマの出品画面に入れる JavaScript（fill.js）を作って出す。
      もうラクマに同じ題名の出品がある時は DUP、メルカリで売れていれば SOLD、説明が長すぎれば LONG と出して止まる。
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


def rakuma_now(refresh=True):
    """ラクマの出品（いま一覧に出ている物。売り切れ表示も含む）"""
    if refresh:
        subprocess.run([sys.executable, os.path.dirname(os.path.abspath(__file__)) + '/rakuma_snapshot.py'], capture_output=True, timeout=600)
    R0 = json.load(open(B + 'rakuma_snap/items.json'))
    last = max(v.get('lastSeen', '') for v in R0.values())
    return {h: v for h, v in R0.items() if v.get('lastSeen') == last and not v.get('missing')}, last


def cmd_flags():
    from PIL import Image, ImageChops, ImageStat
    items = api('GET', None, '?items=1').get('items') or []
    if not items:
        sys.exit('ERROR メルカリの出品一覧が空です（先に一覧を新しくする）')
    R, last = rakuma_now()
    rn = {norm(v['title']): h for h, v in R.items()}
    flags, rest = {}, []
    for x in items:
        if norm(x['title']) in rn:
            flags[x['id']] = 1
        else:
            rest.append(x)
    os.makedirs(D + 'thumbs', exist_ok=True)
    vec = lambda p: Image.open(p).convert('RGB').resize((24, 24))
    rv = {}
    for h in R:
        try:
            rv[h] = vec(B + 'rakuma_snap/img/' + h + '.jpg')
        except Exception:
            pass
    for x in rest:
        p = D + 'thumbs/' + x['id'] + '.jpg'
        mv = None
        try:
            if not os.path.exists(p):
                b = urllib.request.urlopen(urllib.request.Request('https://static.mercdn.net/thumb/item/webp/%s_1.jpg' % x['id'], headers=UA), timeout=20).read()
                Image.open(io.BytesIO(b)).convert('RGB').save(p)
            mv = vec(p)
        except Exception:
            pass
        dist = min((sum(ImageStat.Stat(ImageChops.difference(mv, v)).mean) / 3 for v in rv.values()), default=999) if mv is not None else 999
        ratio = max((difflib.SequenceMatcher(None, norm(x['title']), k).ratio() for k in rn), default=0)
        flags[x['id']] = 1 if (dist < 10 or ratio >= 0.85) else 0
    r = api('POST', {'action': 'rk', 'flags': flags})
    no = [x for x in items if flags.get(x['id']) == 0]
    print('OK' if r.get('ok') else r, 'メルカリ', len(items), '点 / ラクマに無い', len(no), '点 / ラクマの読み直し', last)
    for x in sorted(no, key=lambda x: -(x.get('created') or 0))[:10]:
        print('  ', x['price'], x['title'][:40])


READJS = r"""(async()=>{await new Promise(r=>setTimeout(r,800));const q=s=>document.querySelector(s);const tx=s=>((q(s)||{}).innerText||'').trim();const id=location.pathname.split('/item/')[1];const imgs=[...new Set([...document.querySelectorAll('img')].map(i=>i.src.split('?')[0]).filter(s=>s.indexOf('/item/detail/orig/photos/'+id+'_')>0))].sort((a,b)=>Number(a.match(/_(\d+)\.jpg/)[1])-Number(b.match(/_(\d+)\.jpg/)[1]));window.__m={id,title:(q('h1')||{}).innerText||'',price:Number(tx('[data-testid="price"]').replace(/[^0-9]/g,'')),desc:tx('[data-testid="description"]'),imgs,cat:[...document.querySelectorAll('[data-testid="item-detail-category"] a')].map(a=>a.innerText.trim()),cond:tx('[data-testid="商品の状態"]').split('\n')[0],brand:tx('[data-testid="ブランド"]'),size:tx('[data-testid="商品のサイズ"]'),sold:/売り切れ/.test(tx('[data-testid="checkout-button-container"]'))};const m=window.__m;fetch('https://nobisyop.vercel.app/api/nesage',{method:'POST',mode:'no-cors',headers:{'Content-Type':'text/plain'},body:JSON.stringify({key:'__KEY__',action:'rkStash',m})});await new Promise(r=>setTimeout(r,1500));return JSON.stringify({id:m.id,title:m.title,price:m.price,descLen:m.desc.length,photos:m.imgs.length,cat:m.cat,cond:m.cond,brand:m.brand,size:m.size,sold:m.sold})})()"""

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
    # readjs が予約アプリの置き場へ送った中身を受け取る（Chrome の結果は長いと途中で切れるので、画面から直接送っている）
    m = api('GET', None, '?stash=' + mid).get('m')
    if not m:
        sys.exit('ERROR 商品ページの中身が届いていません（readjs をメルカリの商品ページで動かしてから）')
    json.dump(m, open(d + 'm.json', 'w'), ensure_ascii=False, indent=1)
    assert m.get('id') == mid, '届いた中身の id が違う'
    if not (m.get('title') and m.get('desc') and m.get('imgs')):
        sys.exit('ERROR 題名・説明・写真のどれかが読めていません（商品ページを開き直して readjs をもう一度）')
    if m.get('sold'):
        print('SOLD メルカリでもう売れています'); return
    R, last = rakuma_now(refresh=False)
    if norm(m['title']) in {norm(v['title']) for v in R.values()}:
        print('DUP もうラクマに同じ題名の出品があります'); return
    rprice = int(rprice)
    assert 300 <= rprice <= 9999999
    title = m['title'].strip()[:65]
    desc = m['desc'].replace('\r\n', '\n').replace('\r', '\n').strip()
    note = []
    if len(desc) > 1000:  # ラクマは1000文字まで。先頭の英語のあいさつ1行を外す
        lines = desc.split('\n')
        if lines and lines[0].startswith('We offer'):
            desc = '\n'.join(lines[1:]).lstrip('\n'); note.append('説明文が長いので先頭の英語1行を外した')
    if len(desc) > 1000:
        desc = re.sub(r'\n{3,}', '\n\n', desc); note.append('空行を詰めた')
    if len(desc) > 1000:
        print('LONG 説明文が %d 文字（ラクマは1000文字まで）' % len(desc)); return
    paths = []
    for n, u in enumerate(m['imgs'][:20], 1):
        p = d + '%02d.jpg' % n
        if not os.path.exists(p):
            open(p, 'wb').write(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40).read())
        paths.append(p)
    cat = [CATMAP.get(c, c.replace('・', '/')) for c in m['cat'] if c != 'ファッション']
    st = STATUS.get(m.get('cond', ''), '')
    size = size_map(m.get('size'))
    brand = (m.get('brand') or '').strip()
    J = lambda x: json.dumps(x, ensure_ascii=False)
    js = ("(async()=>{const sl=ms=>new Promise(r=>setTimeout(r,ms));"
          "const set=(el,v)=>{if(!el)return false;el.focus();const pr=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(pr,'value').set.call(el,v);el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur();return true};"
          "const T=%s,DSC=%s,ST=%s,P=%s,CAT=%s,BR=%s,SZ=%s;const out={};"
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
          "const g=s=>document.querySelector(s);const f=g('input[name=itemName]').closest('form');const tmp=[...f.querySelectorAll('img')].filter(i=>i.src.indexOf('/tmp_img/')>0).length;"
          "return JSON.stringify({name:g('input[name=itemName]').value===T,desc:g('textarea[name=detail]').value===DSC,descLen:g('textarea[name=detail]').value.length,status:g('select[name=status]').value,price:g('input[name=sellPrice]').value,photos:tmp,carriage:g('select[name=carriage]').value,area:g('select[name=deliveryArea]').value,...out,dialog:!!document.querySelector('[role=dialog]')})})()"
          ) % (J(title), J(desc), J(st), rprice, J(cat), J(brand), J(size))
    open(d + 'fill.js', 'w').write(js)
    json.dump({'id': mid, 'title': title, 'mercari': m.get('price'), 'rakuma': rprice, 'photos': paths, 'cat': cat, 'status': st, 'size': size, 'brand': brand, 'descLen': len(desc), 'note': note},
              open(d + 'plan.json', 'w'), ensure_ascii=False, indent=1)
    print(json.dumps({'title': title, 'rakuma': rprice, 'photos': paths, 'cat': ' > '.join(cat), 'status': st, 'size': size or '（なし）', 'brand': brand, 'descLen': len(desc), 'note': note}, ensure_ascii=False))
    print('--- 下の JavaScript を、写真を入れた後のラクマ出品画面で1回動かす（%sfill.js にも保存）---' % d)
    print(js)


cmd = sys.argv[1] if len(sys.argv) > 1 else ''
if cmd == 'flags':
    cmd_flags()
elif cmd == 'readjs':
    print(READJS.replace('__KEY__', open(B + 'nesage/key.txt').read().strip()))
elif cmd == 'prep':
    cmd_prep(sys.argv[2], sys.argv[3])
else:
    print(__doc__)
