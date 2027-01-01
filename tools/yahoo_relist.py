#!/usr/bin/env python3
"""ヤフオクの再出品（値下げ予約アプリの「ヤフオク」タブ。2026-12-07 ユーザー要望）。

落札者なしで終わった出品を、アプリで選んだ値段・終了日・終了時刻で再出品するための道具。
出品そのものは Claude in Chrome が画面で行う（手順書：~/.claude/scheduled-tasks/mercari-nesage-poll/yahoo.md）。

  python3 yahoo_relist.py recv                 一覧の受け取り口を開く（15分で自分で閉じる。前に受け取った分は消す）
  python3 yahoo_relist.py listjs               「出品終了分（落札者なし）」の画面で動かす JavaScript を出す
                                               （一覧と、1点ずつの現在価格・即決価格・管理番号を読む。1回に25点まで読むので、
                                                 left が 0 になるまで await eval(sessionStorage.getItem('nbY')) をくり返す。
                                                 読み終わると、受け取り口へ画面ごと移って渡す。Claude を通さないので長くても切れない）
  python3 yahoo_relist.py list                 受け取った分をまとめ、予約アプリへ送る（再出品済みの物は除く）
  python3 yahoo_relist.py fill <id> <値段> <終了日 YYYY-MM-DD> <終了の時 0-23> <即決価格。なしは 0>
                                               再出品の画面（/sell/jp/show/resubmit?aID=<id>）で動かす JavaScript を出す（入れるだけ。押さない）
  python3 yahoo_relist.py live <点数>   ヤフオクの「出品中」の画面で数えた今の出品数を控える（上限100点。3時間より古いと check が止まる）
  python3 yahoo_relist.py check <id> <管理番号>  売れていない物かを見る（OK / STOP。LOOK の行が出たら、その出品ページも見る）。管理番号が無い時は「-」
                                               値段：オークションは <値段>＝現在価格・<即決価格>＝即決（0 でなし）。定額は <値段> だけ使う
  python3 yahoo_relist.py done <id> <新しいid>   再出品できた物を控える（次の一覧から外す）

決まり：
  - 合言葉は、このスクリプトの中だけで使う。出す JavaScript やファイルには書かない。
  - クラウド（在庫）は cloud_get.get_cloud(max_age=600) を使い回す。書き込みはしない。
  - 個人情報は読まない・残さない（一覧の行は 商品ID・題名・値段・終了日時・写真 だけ）。
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import random  # noqa: E402
import site_gate  # noqa: E402,F401  ヤフオク・ラクマ・メルカリは1ページずつ・間をあけて読む（読みすぎよけ 2027-01-01）

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.expanduser('~/Documents/nobushop_mail/')
D = B + 'yahoo_relist/'
RECV = D + 'recv/'
PORT = 38917
API = 'https://nobisyop.vercel.app/api/nesage'
YID = re.compile(r'^[a-z]?\d{8,12}$')  # 数字だけの番号もある


def api(method, body=None, qs=''):
    key = open(B + 'nesage/key.txt').read().strip()
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:  # noqa: BLE001
        sys.exit('ERROR %s' % e)


def load(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


# ---------- 受け取り口（この Mac の中だけ。127.0.0.1） ----------
PAGE = b"""<!doctype html><meta charset="utf-8"><title>nobushop receiver</title><body>...
<script>
var d=''; try{ d=decodeURIComponent(location.hash.slice(1)); }catch(e){}
fetch('/save',{method:'POST',body:d}).then(function(r){return r.text();}).then(function(t){document.body.textContent=t;},function(e){document.body.textContent='NG '+e;});
</script>"""


def serve():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    state = {'last': time.time()}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype='text/plain; charset=utf-8'):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            state['last'] = time.time()
            if self.path.split('?')[0] == '/r':
                self._send(200, PAGE, 'text/html; charset=utf-8')
            else:
                self._send(404, b'not found')

        def do_POST(self):
            state['last'] = time.time()
            if self.path != '/save':
                return self._send(404, b'not found')
            try:
                n = int(self.headers.get('Content-Length') or 0)
                if n > 3_000_000:
                    return self._send(413, b'too large')
                j = json.loads(self.rfile.read(n).decode('utf-8'))
                page = int(j.get('page') or 0)
                rows = []
                for r in j.get('rows') or []:
                    if not (isinstance(r, dict) and YID.match(str(r.get('id') or ''))):
                        continue
                    th = str(r.get('thumb') or '').split('?')[0]
                    md = str(r.get('mode') or '')
                    rows.append({'id': r['id'], 'title': str(r.get('title') or '')[:200], 'price': int(r.get('price') or 0),
                                 'end': str(r.get('end') or '')[:20], 'thumb': th[:400] if th.startswith('https://') else '',
                                 'mode': md if md in ('auction', 'buynow', 'x') else '', 'start': int(r.get('start') or 0),
                                 'buy': int(r.get('buy') or 0), 'mgmt': str(r.get('mgmt') or '')[:60]})
                if not (1 <= page <= 40) or not rows:
                    return self._send(400, 'NG 読めた行がありません'.encode())
                os.makedirs(RECV, exist_ok=True)
                json.dump({'page': page, 'from': int(j.get('from') or 0), 'to': int(j.get('to') or 0), 'total': int(j.get('total') or 0),
                           'rows': rows, 'at': time.time()}, open(RECV + 'page_%02d.json' % page, 'w'), ensure_ascii=False)
                self._send(200, ('受け取りました：%dページ目 %d行' % (page, len(rows))).encode())
            except Exception as e:  # noqa: BLE001
                self._send(400, ('NG %s' % e).encode())

    srv = HTTPServer(('127.0.0.1', PORT), H)
    srv.timeout = 5
    while time.time() - state['last'] < 900:
        srv.handle_request()


def cmd_recv():
    os.makedirs(RECV, exist_ok=True)
    for f in os.listdir(RECV):
        if f.startswith('page_'):
            os.remove(RECV + f)
    try:
        urllib.request.urlopen('http://127.0.0.1:%d/r' % PORT, timeout=3).read()
        print('OK 受け取り口は開いています（前に受け取った分は消しました）')
        return
    except Exception:  # noqa: BLE001
        pass
    subprocess.Popen([sys.executable, os.path.abspath(__file__), '_serve'], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(20):
        time.sleep(0.3)
        try:
            urllib.request.urlopen('http://127.0.0.1:%d/r' % PORT, timeout=3).read()
            print('OK 受け取り口を開きました（15分で自分で閉じます）')
            return
        except Exception:  # noqa: BLE001
            continue
    sys.exit('ERROR 受け取り口が開けませんでした')


LISTJS = (
    r"""(async()=>{const sl=ms=>new Promise(r=>setTimeout(r,ms));"""
    r"""if(location.host!=='auctions.yahoo.co.jp')return JSON.stringify({error:'PAGE ヤフオクの画面ではありません'});"""
    r"""let rows=[],total=0;"""
    r"""for(let off=0;off<1000;off+=50){"""
    r"""const r=await fetch('/api/myauction/v1/myauction/items/closed?limit=50&offset='+off+'&sold=false',{credentials:'include'});"""
    r"""if(!r.ok)return JSON.stringify({error:'API '+r.status+'（ログインが切れていないか見る）'});"""
    r"""const j=await r.json();total=Number(j.totalResultsAvailable)||0;const it=j.items||[];"""
    r"""it.forEach(x=>rows.push({id:String(x.auctionId||''),title:String(x.title||''),price:Number(x.price)||0,"""
    r"""end:String(x.endTime||'').slice(0,16),thumb:String((x.image||{}).url||'').split('?')[0]}));"""
    r"""if(!it.length||rows.length>=total)break;await sl(2000);}"""
    r"""let C={};try{C=JSON.parse(localStorage.getItem('nbYD')||'{}')}catch(e){}"""
    r"""let X={};try{X=JSON.parse(sessionStorage.getItem('nbYX')||'{}')}catch(e){}"""
    r"""const need=rows.filter(r=>!C[r.id]&&!X[r.id]);let n=0,bad=0;"""
    r"""for(const r of need.slice(0,8)){"""
    r"""try{const q=await fetch('/sell/jp/show/resubmit?aID='+r.id,{credentials:'include'});"""
    r"""if(q.status===403||q.status===429||q.status>=500)return JSON.stringify({error:'HOLD ヤフオクが '+q.status+' を返しました。すぐやめて、やり直さない'});if(!q.ok){bad++;X[r.id]=1;if(bad>=3)break;continue;}"""
    r"""const d=new DOMParser().parseFromString(await q.text(),'text/html');const g=k=>((d.querySelector('[name="'+k+'"]')||{}).value)||'';"""
    r"""const sm=d.querySelector('[name=salesmode][checked]');"""
    r"""if(!d.querySelector('[name=StartPrice]')){bad++;X[r.id]=1;if(bad>=3)break;continue;}"""
    r"""const mg=g('Description').replace(/<[^>]+>/g,'\n').match(/管理番号\s*[：:】]*\s*[Dd]?([0-9][0-9A-Za-z\-]*)/g);"""
    r"""C[r.id]={m:sm?sm.value:'',s:Number(g('StartPrice').replace(/[^0-9]/g,''))||0,b:Number(g('BidOrBuyPrice').replace(/[^0-9]/g,''))||0,"""
    r"""g:mg?mg[mg.length-1].replace(/^管理番号\s*[：:】]*\s*[Dd]?/,''):''};n++;}catch(e){bad++;X[r.id]=1;if(bad>=3)break;}"""
    r"""await sl(3000+Math.random()*1500);}"""
    r"""const keep={};rows.forEach(r=>{if(C[r.id])keep[r.id]=C[r.id]});try{localStorage.setItem('nbYD',JSON.stringify(keep))}catch(e){}"""
    r"""try{sessionStorage.setItem('nbYX',JSON.stringify(X))}catch(e){}"""
    r"""const left=rows.filter(r=>!keep[r.id]&&!X[r.id]).length;"""
    r"""if(bad>=3)return JSON.stringify({error:'FORM 再出品の画面が続けて読めません（'+bad+'回）。少し待ってからやり直す',total,rows:rows.length,read:n,left});"""
    r"""if(left>0)return JSON.stringify({total,rows:rows.length,read:n,left,next:'もう一度、同じ物を動かす'});"""
    r"""rows.forEach(r=>{const c=keep[r.id]||{};r.mode=keep[r.id]?(c.m||''):'x';r.start=c.s||0;r.buy=c.b||0;r.mgmt=c.g||''});"""
    r"""const data={page:1,from:1,to:rows.length,total,rows};"""
    r"""setTimeout(()=>{location.href='http://127.0.0.1:__PORT__/r#'+encodeURIComponent(JSON.stringify(data))},800);"""
    r"""return JSON.stringify({total,rows:rows.length,read:n,left:0,unreadable:rows.filter(r=>r.mode==='x').length,next:'受け取り口へ移ります'})})()"""
).replace('__PORT__', str(PORT))


def end_iso(s, now=None):
    """'12 7 0 42' → '2026-12-07T00:42'（年は、今から見て先の日付にならないように決める）"""
    now = now or datetime.now()
    if re.match(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}', s or ''):
        return s[:16]
    try:
        mo, da, h, mi = [int(x) for x in s.split()]
        d = datetime(now.year, mo, da, h, mi)
        if d > now + timedelta(days=1):
            d = datetime(now.year - 1, mo, da, h, mi)
        return d.strftime('%Y-%m-%dT%H:%M')
    except Exception:  # noqa: BLE001
        return ''


_INV = None


def _norm_mgmt(m):
    return re.sub(r'^[Dd]', '', (m or '').strip().strip('-'))


_ACT = None
_ACT_ALL = None
_SALES = None
_LV = {}
_SV = {}


def _load_guard():
    """在庫・売上（クラウド。10分使い回し）と、メルカリ・ラクマの出品中の控えを読む"""
    global _INV, _ACT, _ACT_ALL, _SALES
    if _INV is not None:
        return
    sys.path.insert(0, HERE)
    import cloud_get
    import listings_audit as LA
    c = cloud_get.get_cloud(max_age=600)
    _INV = cloud_get.recent_only(c['inventory'])
    bad = ('cancel', 'cancelled', 'canceled', 'returned')
    _SALES = [x for x in cloud_get.recent_only(c['sales']) if str(x.get('mailStatus') or '').lower() not in bad]
    mer, _at = LA.load_mercari()
    try:
        rak = LA.load_rakuma(False)
    except (OSError, ValueError):
        rak = []
    _ACT = [x for x in mer + rak if x.get('mgmt')]
    _ACT_ALL = mer + rak  # 管理番号が無い出品も（写真だけで照らす用。2026-12-16）


YLIMIT = 100  # ヤフオクに同時に出せる上限（2026-12-07 ユーザー「出品は100点までしかできない」）
PHOTO_SAME = 10  # 写真の差がこれより小さければ同じ出品写真（同じ物は 0.2〜3.1、別の物は 28 以上だった。2026-12-07 の34点）


def _yphoto(aid):
    """ヤフオクの出品の1枚目（小さい写真）。一覧の控えのアドレスから取り、yahoo_relist/ythumb/ に置く。取れなければ None"""
    if not aid:
        return None
    try:
        from PIL import Image
        import io
        p = D + 'ythumb/' + aid + '.jpg'
        if not os.path.exists(p):
            u = ((load(D + 'items.json', {}).get('all') or {}).get(aid) or {}).get('thumb') or ''
            if not u and os.path.isdir(RECV):
                for f in sorted(os.listdir(RECV)):
                    if f.startswith('page_'):
                        u = next((r.get('thumb') or '' for r in json.load(open(RECV + f))['rows'] if r['id'] == aid), '')
                        if u:
                            break
            if not u.startswith('https://'):
                return None
            os.makedirs(D + 'ythumb', exist_ok=True)
            b = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20).read()
            Image.open(io.BytesIO(b)).convert('RGB').save(p)
        return Image.open(p).convert('RGB').resize((24, 24))
    except Exception:  # noqa: BLE001
        return None


def _lphoto(L):
    """メルカリ・ラクマの出品の1枚目。取れなければ None"""
    try:
        from PIL import Image
        u = L.get('url') or ''
        if 'mercari.com' in u:
            import rakuma_list as RL
            return RL.thumb_vec(u.rstrip('/').rsplit('/', 1)[1])
        return Image.open(B + 'rakuma_snap/img/' + u.rstrip('/').rsplit('/', 1)[1] + '.jpg').convert('RGB').resize((24, 24))
    except Exception:  # noqa: BLE001
        return None


def _pdist(a, b):
    if a is None or b is None:
        return 999
    from PIL import ImageChops, ImageStat
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def _listing_vec(L):
    u = L.get('url') or ''
    if u not in _LV:
        _LV[u] = _lphoto(L)
    return _LV[u]


def _sale_vec(x):
    """売上の写真（取れなければ None）。売上のphotoUrl／メルカリの商品ID／ラクマは出品の控えから題名で借りる。ヤフオクは公開の画像"""
    k = str(x.get('id'))
    if k in _SV:
        return _SV[k]
    v = None
    try:
        from PIL import Image
        import io
        pf, pid = x.get('platform'), str(x.get('platformId') or '')
        u = x.get('photoUrl') or ''
        if u.startswith('http'):
            p = D + 'sthumb/' + k[:60] + '.jpg'
            if not os.path.exists(p):
                os.makedirs(D + 'sthumb', exist_ok=True)
                b = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=15).read()
                Image.open(io.BytesIO(b)).convert('RGB').save(p)
            v = Image.open(p).convert('RGB').resize((24, 24))
        elif pf == 'メルカリ' and pid.startswith('m'):
            import rakuma_list as RL
            v = RL.thumb_vec(pid)
        elif pf == 'ラクマ':
            import photo_match as PM
            ph = PM.rakuma_photo_by_title(x.get('mailTitle') or x.get('productName') or '', 0.9)
            if ph and isinstance(ph[0], tuple):
                v = Image.open(ph[0][1]).convert('RGB').resize((24, 24))
        elif pf == 'ヤフオク' and pid:
            import photo_match as PM
            uu = PM.yahoo_image_url(pid)
            if uu:
                b = urllib.request.urlopen(urllib.request.Request(uu, headers={'User-Agent': 'Mozilla/5.0'}), timeout=15).read()
                v = Image.open(io.BytesIO(b)).convert('RGB').resize((24, 24))
    except Exception:  # noqa: BLE001
        v = None
    _SV[k] = v
    return v


def _photo_sold(title, aid, yv, LA):
    """題名が少しでも似た売上（上位6件）のうち、写真が同じ物があれば返す（2026-12-16：売れていないか確かめ直した41点のうち38点は、
    売上の写真が一覧の写真と同じ（差0〜2）だった。管理番号が日付だけの物は、在庫では売れたと分からない）"""
    if yv is None:
        return None
    cand = sorted(((LA.title_sim(title, x.get('mailTitle') or x.get('productName') or ''), x) for x in _SALES
                   if str(x.get('platformId') or '') != aid), key=lambda t: -t[0])[:6]
    for sc, x in cand:
        if sc < 0.45:
            break
        if _pdist(yv, _sale_vec(x)) < PHOTO_SAME:
            return x
    return None


def _photo_only_listing(title, yv, LA):
    """管理番号では確かめられない時の道具（2026-12-16）。今メルカリ・ラクマに出ている物で、1枚目の写真が同じ（差 PHOTO_SAME 未満）で、
    題名も似ている（0.5以上）物。見つかれば (出品, 写真の差) を返す。迷う物（写真が違う・題名が違う）は返さない"""
    if yv is None:
        return None
    best = None
    for L in _ACT_ALL:
        d = _pdist(yv, _listing_vec(L))
        if d < PHOTO_SAME and LA.title_sim(title, L['title']) >= 0.5 and (best is None or d < best[1]):
            best = (L, d)
    return best


def stock_state(mgmt, title='', aid=''):
    """売れていない物かを見る → ('ok'|'sold'|'amb'|'unk', 説明, 見に行く出品のURL か None)
    ok にするのは次のどちらかだけ：
      1) 在庫に同じ管理番号（または仕入れ日＋仕入れ値が同じ）の物があり、売れていない
      2) メルカリかラクマに、同じ管理番号・似た題名で今も出品中
    日付だけの管理番号は仕入れ日ではないので、在庫とは照らさない（2 だけで見る）。
    ok でも、題名がよく似た売上（在庫が別物と分かる物は除く）があれば止める。
    2026-12-07：2 は「写真も同じ」時だけ認める。日付だけの番号（260813-0816）は別の品と重なり、同じ番号の別のバーバリーが
    メルカリに出ていたため、ラクマで売れたバケツ型バッグを「出品中」と取り違えて一覧に出した（ユーザー「二重売れは絶対ダメ」）。
    写真で確かめられず在庫だけが根拠の時は、似た売上の基準も厳しくする（0.8 → 0.6）。迷う物は出さない側に倒す。"""
    _load_guard()
    import listings_audit as LA
    m = _norm_mgmt(mgmt if mgmt != '-' else '')
    pm = LA.parse_mgmt(m) if m else None
    why, cand = '', []
    if m:
        cand = [i for i in _INV if _norm_mgmt(i.get('mgmtNo')) == m or _norm_mgmt(i.get('mgmtNoPrev')) == m]
        how = '管理番号が同じ'
        if not cand and pm and pm.get('kind') == 'full':
            cand = [i for i in _INV if LA.inv_key(i) == (pm['pdate'], pm['price'])]
            how = '仕入れ日と仕入れ値が同じ'
        if cand:
            sold = [i for i in cand if i.get('status') == 'sold']
            if sold and len(sold) == len(cand):
                return 'sold', '在庫が売却済みです（%s：%d点とも売れています）' % (how, len(cand)), None
            if sold:
                return 'amb', '在庫を1つに決められません（%s：%d点のうち %d点が売れています）' % (how, len(cand), len(sold)), None
            why = '在庫は売れていません（%s：%d点）' % (how, len(cand))
    look, seen_photo = None, False
    if m:
        yv = _yphoto(aid)
        same = sorted(((_pdist(yv, _lphoto(L)), -LA.title_sim(title, L['title']), L) for L in _ACT if _norm_mgmt(L['mgmt']) == m),
                      key=lambda t: t[:2])
        if same and same[0][0] < PHOTO_SAME:
            look = same[0][2]['url']
            seen_photo = True
            if not why:
                why = '%sに同じ管理番号・同じ写真で出品中です' % same[0][2]['platform']
    yv0 = _yphoto(aid)
    if not why:
        # 2026-12-16：管理番号で確かめられない物は、写真と題名が同じ出品が今メルカリ・ラクマに出ているかで見る。
        # 売れた跡（売上の写真が同じ・題名がよく似た売上）が少しでもあれば出さない
        po = _photo_only_listing(title, yv0, LA)
        if not po:
            return 'unk', '売れていないか確かめられません（在庫にも、メルカリ・ラクマの出品中にも、同じ管理番号・同じ写真の物が見つからない）', None
        L, d = po
        sx = _photo_sold(title, aid, yv0, LA)
        if sx:
            return 'sold', '売上に同じ写真の物があります（%s %s）' % (sx.get('platform'), sx.get('saleDate')), None
        for x in _SALES:
            if str(x.get('platformId') or '') == aid:
                continue
            nm = x.get('mailTitle') or x.get('productName') or ''
            if LA.title_sim(title, nm) >= 0.6:
                return 'amb', '題名がよく似た売上があります（%s %s「%s」）' % (x.get('platform'), x.get('saleDate'), nm[:24]), None
        return 'ok', '%sに同じ写真・似た題名で出品中です（管理番号では確かめられず、写真で確認）' % L['platform'], L['url']
    sx = _photo_sold(title, aid, yv0, LA)
    if sx:
        return 'sold', '売上に同じ写真の物があります（%s %s）' % (sx.get('platform'), sx.get('saleDate')), None
    ids = {i['id'] for i in cand}
    since = ('20%s-%s-%s' % (pm['pdate'][:2], pm['pdate'][2:4], pm['pdate'][4:6])) if pm and pm.get('pdate') else ''
    for x in _SALES:
        if aid and str(x.get('platformId') or '') == aid:
            continue
        if since and (x.get('saleDate') or '9') < since:
            continue
        iid = x.get('inventoryId')
        if iid and ((ids and iid not in ids) or not ids):
            it = next((i for i in _INV if i['id'] == iid), None)
            om = _norm_mgmt((it or {}).get('mgmtNo'))
            if (ids and iid not in ids) or (om and om != m):
                continue  # 別の在庫の売上と分かっている
        nm = x.get('mailTitle') or x.get('productName') or ''
        if title and LA.title_sim(title, nm) >= (0.8 if seen_photo else 0.6):
            return 'amb', '題名がよく似た売上があります（%s %s「%s」）' % (x.get('platform'), x.get('saleDate'), nm[:24]), None
    return 'ok', why, look


YLOW = 1000
ONEYEN_RX = r'(?<![0-9０-９,，.])[1１]\s*円\s*(スタ|[〜~～])|(?<![0-9０-９,，.])[1１]\s*スタ(?!イ)|(?<![0-9０-９,，.])[1１]円出品'
ONEYEN = re.compile(ONEYEN_RX)


def low_start(r):
    """1円スタートなど、安く始まるオークション。2026-12-07 ユーザー「1円スタートのものは自分で判断して出品する。
    間違えて出品しちゃわないようにして。入札されたら売らないといけないから」→ 一覧に出さない・予約でも受けない・出す直前にも止める"""
    return r.get('mode') == 'auction' and (int(r.get('start') or 0) < YLOW or bool(ONEYEN.search(r.get('title') or '')))


def still_relisted(done, aid, end):
    """再出品した物が、まだ出ている（＝一覧に出さない）か。再出品しても商品IDは変わらないので、控えにあるだけでは決めない。
    控えた時刻より後に、また落札者なしで終わっていれば、もう一度出せる物（2026-12-14：12/7〜9 に再出品した83点が 12/13 に終わったのに、一覧に出なかった）"""
    d = done.get(aid)
    if not d:
        return False
    e = (end or '').replace('T', ' ')[:16]
    return not (e and e > (d.get('at') or ''))


def _page(url):
    """公開ページを読む → (status, 本文)。404 でも本文を返す。読めなければ (0, '')"""
    try:
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15'}), timeout=30)
            return r.status, r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode('utf-8', 'replace')
    except Exception:  # noqa: BLE001
        return 0, ''


def cross_sold_ids(triples):
    """[(ヤフオクID, 同じ物の他サイトの出品URL, 売れていないと見た理由)] → {ヤフオクID: 'sold'|'gone'}（販売中・読めなかった物は入れない）
    ラクマ：ページに SOLD OUT がある／「購入に進む」が無い → sold。ページが無い（404）で、根拠がその出品だけだった時 → gone（確かめられない側へ）。
    メルカリ：その出品の商品IDが売上の記録にあれば sold。"""
    _load_guard()
    pids = {str(x.get('platformId') or '') for x in _SALES} | {str(x.get('id') or '').replace('mail_mercari_', '') for x in _SALES}
    snap = load(B + 'rakuma_snap/items.json', {})
    lim = (datetime.now() - timedelta(minutes=90)).strftime('%Y-%m-%d %H:%M')
    fresh = {h for h, v in snap.items() if (v.get('lastSeen') or '') >= lim and not v.get('soldSeen') and not v.get('missing')}
    res, todo = {}, []
    for aid, look, why in triples:
        if not look:
            continue
        lid = look.rstrip('/').split('/')[-1]
        if 'mercari.com' in look:
            if lid in pids:
                res[aid] = 'sold'
        elif 'fril.jp' in look:
            if lid in pids:
                res[aid] = 'sold'
            elif lid in fresh:
                pass  # ラクマの一覧を読んだばかりで、販売中と分かっている（出す直前には、その1点のページを今読む）
            else:
                todo.append((aid, look, why))

    def one(t):
        aid, look, why = t
        st, body = _page(look)
        if st == 200 and body:
            return aid, ('sold' if ('SOLD OUT' in body or '購入に進む' not in body) else None)
        if st == 404:
            return aid, ('gone' if 'ラクマに' in why else None)
        return aid, None
    for t in todo:
        aid, v = one(t)
        if v:
            res[aid] = v
    print('  他サイトの出品ページ：ラクマ %d点を読みました（売り切れ %d点・ページ無し %d点）' % (len(todo), sum(1 for v in res.values() if v == 'sold'), sum(1 for v in res.values() if v == 'gone')))
    return res


STATES = D + 'states.json'


def page_state1(aid):
    """商品ページを1つだけ今読む（出す直前の確かめ用）→ 'open'|'closed'|'cancelled'|None"""
    st, body = _page('https://auctions.yahoo.co.jp/jp/auction/' + aid)
    m = re.search(r'"status"\s*:\s*"(open|closed|cancelled)"', body or '')
    return m.group(1) if m else None


def page_states(items, limit=20):
    """[{'id','end'}] → {商品ID: 'open'|'closed'|'cancelled'}（分からない物は入れない）。
    2026-12-20 ユーザー「再出品のタブに入ってるけど、今出品されてるから、これは値下げだね。再出品は、以前出品してたけど、今出品されてないもの」
    2027-01-01 読みすぎよけ：今出品中かどうかは、出品者ページ（1〜2回の読み込み）だけで分かる。商品ページを読むのは、
    この終了日時でまだ一度も見ていない物だけ・1回20点まで（取り消しの見分けとウォッチ数。結果は states.json・watch.json に控える）"""
    import yahoo_sold_watch as YW
    cur = YW.current_listing()
    YW.save_watch(cur)
    sj, wj = load(STATES, {}), load(YW.WATCH, {})
    res, todo = {}, []
    for x in items:
        aid, end = x['id'], (x.get('end') or '')[:16]
        c = sj.get(aid) or {}
        if aid in cur:
            res[aid] = 'open'
        elif c.get('end') == end and c.get('st'):
            res[aid] = c['st']
        else:
            todo.append((aid, end))
    now = datetime.now().strftime('%Y-%m-%d %H:%M')
    try:
        for aid, end in todo[:limit]:
            st, body = _page('https://auctions.yahoo.co.jp/jp/auction/' + aid)
            m = re.search(r'"status"\s*:\s*"(open|closed|cancelled)"', body or '')
            w = re.search(r'"watchListNum":(\d+)', body or '')
            if m:
                res[aid] = m.group(1)
                if m.group(1) != 'open':
                    sj[aid] = {'st': m.group(1), 'end': end, 'at': now}
            if w:
                wj[aid] = {'n': int(w.group(1)), 'at': now}
    finally:
        os.makedirs(D, exist_ok=True)
        json.dump(sj, open(STATES, 'w'), ensure_ascii=False, indent=0)
        json.dump(wj, open(YW.WATCH, 'w'), ensure_ascii=False, indent=0)
    print('  ヤフオクの商品ページ：%d点を読みました（控えを使った物 %d点・残り %d点は次の回）' % (min(limit, len(todo)), len(items) - len(todo), max(0, len(todo) - limit)))
    return res


def cmd_prune(dry=False):
    """送ってある一覧から、今出品中・取り消しの物を外して送り直す（一覧そのものは作り直さない）"""
    j = load(D + 'items.json', {})
    items = j.get('items') or []
    stv = page_states(items)
    gone = [x for x in items if stv.get(x['id']) in ('open', 'cancelled')]
    keep = [x for x in items if stv.get(x['id']) not in ('open', 'cancelled')]
    out = j.get('out') or {}
    out.setdefault('今ヤフオクに出品中', [])
    out.setdefault('出品を取り消した物', [])
    for x in gone:
        k = '今ヤフオクに出品中' if stv[x['id']] == 'open' else '出品を取り消した物'
        out[k].append({'id': x['id'], 'title': x['title'], 'mgmt': x.get('mgmt')})
    print('一覧 %d点のうち、今出品中 %d点・取り消し %d点・読めず %d点 → 残り %d点' % (
        len(items), sum(1 for x in gone if stv[x['id']] == 'open'), sum(1 for x in gone if stv[x['id']] == 'cancelled'),
        sum(1 for x in items if x['id'] not in stv), len(keep)))
    for x in gone:
        print('  外す：%s  %s' % (stv[x['id']], x['title'][:40]))
    if dry or not gone:
        return
    j['items'], j['out'] = keep, out
    json.dump(j, open(D + 'items.json', 'w'), ensure_ascii=False, indent=1)
    total = len((j.get('all') or {})) or len(items)
    cnt = api('POST', {'action': 'yitems', 'items': keep, 'partial': True,
                       'sum': {'total': total, 'out': {k: len(v) for k, v in out.items() if v}}}).get('count')
    print('予約アプリへ %s点を送り直しました' % cnt)


def cmd_list(dry=False):
    pages = sorted(f for f in os.listdir(RECV) if f.startswith('page_')) if os.path.isdir(RECV) else []
    if not pages:
        sys.exit('ERROR 受け取った一覧がありません（recv → ヤフオクの画面で listjs を動かす）')
    P = [json.load(open(RECV + f)) for f in pages]
    total = max(p['total'] for p in P)
    rows, got = [], set()
    for p in P:
        for r in p['rows']:
            if r['id'] not in got:
                got.add(r['id']); rows.append(r)
    if total and len(rows) < total - 2:
        sys.exit('ERROR 件数が足りません（全部で %d件のはず。受け取ったのは %d件）。listjs をもう一度' % (total, len(rows)))
    done = load(D + 'relisted.json', {})
    # 同じ題名が、今ヤフオクに出ている／ヤフオクで落札された物は外す（もう出し直した物・売れた物。記録は yahoo_sold_watch.py の控え）
    seen = load(B + 'listings/yahoo_seen.json', {})
    live = {v.get('title') for v in seen.values() if v.get('state') == 'active'}
    back = load(B + 'returned_aids.json', {})  # 落札の後で取り消し・返品になった物（売れていないので、外さない）
    soldt = {v.get('title') for k, v in seen.items() if v.get('state') == 'sold' and k not in back}
    items, out = [], {'再出品済み': [], '今ヤフオクに同じ題名で出品中': [], 'ヤフオクで落札済みの題名': [], '在庫が売却済み': [], '売れた物かもしれない': [],
                       '売れていないか確かめられない': [], '再出品の画面が開けない': [], '1円スタートなど（自分で出品する物）': []}
    for r in rows:
        if still_relisted(done, r['id'], end_iso(r['end'])):
            out['再出品済み'].append(r); continue
        if r['title'] in live:
            out['今ヤフオクに同じ題名で出品中'].append(r); continue
        if r['title'] in soldt:
            out['ヤフオクで落札済みの題名'].append(r); continue
        if r.get('mode') == 'x':
            out['再出品の画面が開けない'].append(r); continue
        if low_start(r):
            out['1円スタートなど（自分で出品する物）'].append(r); continue
        st, why, _look = stock_state(r.get('mgmt'), r['title'], r['id'])
        r['_look'], r['_why'] = _look, why
        if st == 'sold':
            out['在庫が売却済み'].append(r); continue
        if st == 'amb':
            out['売れた物かもしれない'].append(r); continue
        if st == 'unk':
            out['売れていないか確かめられない'].append(r); continue
        items.append({'id': r['id'], 'title': r['title'], 'price': r['price'], 'end': end_iso(r['end']), 'thumb': r['thumb'],
                      'mode': r.get('mode') or '', 'start': r.get('start') or 0, 'buy': r.get('buy') or 0})
    # 他サイトで売り切れた物は出さない（2026-12-14 ユーザー「他サイトで、売り切れたものは表示しないように」）。
    # 同じ物のラクマの出品ページを今読み、SOLD OUT なら外す。メルカリは売上の記録（商品ID）と照らす（ページは Python では読めない）。
    byid = {r['id']: r for r in rows}
    sold_ids = cross_sold_ids([(x['id'], byid[x['id']].get('_look'), byid[x['id']].get('_why') or '') for x in items])
    for k in ('他サイトで売り切れ',):
        out.setdefault(k, [])
    keep = []
    for x in items:
        v = sold_ids.get(x['id'])
        if v == 'sold':
            out['他サイトで売り切れ'].append(byid[x['id']])
        elif v == 'gone':
            out['売れていないか確かめられない'].append(byid[x['id']])
        else:
            keep.append(x)
    items = keep
    # 今ヤフオクに出ている物・取り消した物は外す（2026-12-20。出品中の控え yahoo_seen は古いことがある）
    stv = page_states(items)
    for k in ('今ヤフオクに出品中', '出品を取り消した物'):
        out.setdefault(k, [])
    keep = []
    for x in items:
        v = stv.get(x['id'])
        if v == 'open':
            out['今ヤフオクに出品中'].append(byid[x['id']])
        elif v == 'cancelled':
            out['出品を取り消した物'].append(byid[x['id']])
        else:
            keep.append(x)
    items = keep
    # ウォッチ数：終わった物からは読めないので、出品中のうちに控えた最後の数を付ける（控えは yahoo_sold_watch.save_watch。ここでも今の出品を1回読んで控える）
    try:
        import yahoo_sold_watch as YW
        wj = load(YW.WATCH, {})
        for x in items:
            w = wj.get(x['id'])
            if w and isinstance(w.get('n'), int):
                x['watch'] = w['n']; x['watchAt'] = w.get('at') or ''
    except Exception as e:  # noqa: BLE001
        print('（ウォッチ数は付けられませんでした：%s）' % e)
    # 同じ物のメルカリの今の値段（2026-12-21 ユーザー「メルカリの現価格もわかるようにして欲しい。比較して出品したい」）。
    # 値下げタブと同じ照らし方（yahoo_nesage.match_all：管理番号・写真・題名）。1つに決められない物は付けない（アプリでは「不明」）
    try:
        import rakuma_list as RL
        import yahoo_nesage as YN
        mitems = RL.api('GET', None, '?items=1').get('items') or []
        if len(mitems) < 50:
            raise RuntimeError('メルカリの出品一覧が少なすぎます（%d点）' % len(mitems))
        M = YN.match_all([{'id': x['id'], 'title': x['title'], 'thumb': x['thumb'], 'mgmt': byid[x['id']].get('mgmt')} for x in items],
                         mitems, RL.mercari_mgmt())
        for x in items:
            r = M.get(x['id']) or {}
            if r.get('id'):
                x['mid'], x['mprice'] = r['id'], int(r['price'])
        print('メルカリの値段が付いた物 %d点／%d点' % (sum(1 for x in items if x.get('mid')), len(items)))
    except Exception as e:  # noqa: BLE001  付けられなくても一覧は送る
        print('（メルカリの値段は付けられませんでした：%s）' % e)
    items.sort(key=lambda x: x['end'], reverse=True)
    os.makedirs(D, exist_ok=True)
    json.dump({'at': datetime.now().strftime('%Y-%m-%d %H:%M'), 'items': items,
               'all': {x['id']: {'title': x['title'], 'mgmt': x.get('mgmt') or '', 'thumb': x.get('thumb') or '', 'end': end_iso(x['end'])} for x in rows},
               'out': {k: [{'id': x['id'], 'title': x['title'], 'mgmt': x.get('mgmt')} for x in v] for k, v in out.items()}},
              open(D + 'items.json', 'w'), ensure_ascii=False, indent=1)
    cnt = len(items)
    if not dry:
        cnt = api('POST', {'action': 'yitems', 'items': items,
                           'sum': {'total': len(rows), 'out': {k: len(v) for k, v in out.items() if v}}}).get('count')
    print('落札者なしで終わった物 %d点 → 予約アプリへ %s点 %s（外した物：%s）'
          % (len(rows), cnt, '送る予定（試し）' if dry else '送りました', '・'.join('%s %d点' % (k, len(v)) for k, v in out.items() if v) or 'なし'))
    md = {'auction': 0, 'buynow': 0, '': 0}
    for x in items:
        md[x['mode']] += 1
    print('  内わけ：オークション %d点（うち即決つき %d点）・定額 %d点・形が読めなかった物 %d点'
          % (md['auction'], sum(1 for x in items if x['mode'] == 'auction' and x['buy']), md['buynow'], md['']))
    for x in items[:3]:
        print('  %s 終了  ¥%s  %s' % (x['end'][5:].replace('T', ' '), format(x['price'], ','), x['title'][:40]))


def cmd_fill(aid, price, ymd, hour, nbuy='0'):
    assert YID.match(aid), '商品IDの形が違う'
    price, hour, nbuy = int(price), int(hour), int(nbuy)
    assert 1 <= price <= 9999999 and 0 <= hour <= 23 and re.fullmatch(r'\d{4}-\d{2}-\d{2}', ymd)
    assert 0 <= nbuy <= 9999999, '即決価格の形が違う'
    J = lambda x: json.dumps(x, ensure_ascii=False)  # noqa: E731
    js = ("(()=>{const ID=%s,P=%d,YMD=%s,H=%s,NB=%d,LOW=%d,RX=%s;"
          "if(location.pathname!=='/sell/jp/show/resubmit'||new URLSearchParams(location.search).get('aID')!==ID)return JSON.stringify({error:'PAGE 再出品の画面ではありません'});"
          "const m=document.querySelector('#js-CampaignPRModal_submit');if(m&&m.offsetParent!==null)m.click();"
          "const q=n=>document.querySelector('[name=\"'+n+'\"]');"
          "const set=(el,v)=>{const pr=el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;el.focus();Object.getOwnPropertyDescriptor(pr,'value').set.call(el,String(v));el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur()};"
          "const num=e=>e&&e.value?Number(String(e.value).replace(/[^0-9]/g,'')):0;"
          "const mode=(document.querySelector('[name=salesmode]:checked')||{}).value||'';const S=q('StartPrice'),Bq=q('BidOrBuyPrice'),Y=q('ClosingYMD'),T=q('ClosingTime');"
          "if(!S||!Bq||!Y||!T||!q('Title'))return JSON.stringify({error:'FORM 入力欄が見つかりません'});"
          "const oldS=num(S),oldB=num(Bq);const old=mode==='buynow'?(oldB||oldS):oldS;"
          "if(old&&P*2<old)return JSON.stringify({error:'PRICE 新しい値段（'+P+'円）が前回（'+old+'円）の半分より安い'});"
          "if(![...Y.options].some(o=>o.value===YMD))return JSON.stringify({error:'NODATE 終了日 '+YMD+' が選べません。選べるのは '+Y.options[0].value+'〜'+Y.options[Y.options.length-1].value});"
          "if(mode!=='buynow'&&mode!=='auction')return JSON.stringify({error:'FORM 出品の形（オークション／定額）が読めません'});"
          "if(mode==='auction'&&NB&&NB<P)return JSON.stringify({error:'BUY 即決価格（'+NB+'円）が現在価格（'+P+'円）より安い'});"
          "if(mode==='auction'&&(P<LOW||oldS<LOW||new RegExp(RX).test(q('Title').value)))return JSON.stringify({error:'ONEYEN 1円スタートなど、安く始まるオークションです（前回 '+oldS+'円・今回 '+P+'円）。このアプリからは出しません'});"
          "if(mode==='buynow'){set(Bq,P);set(S,P);}else{set(S,P);set(Bq,NB?NB:'');}"
          "set(Y,YMD);set(T,H);"
          "const desc=(q('Description')||{}).value||'';const mg=desc.replace(/<[^>]+>/g,'\\n').match(/管理番号\\s*[：:】]*\\s*[Dd]?([0-9][0-9A-Za-z\\-]*)/g);"
          "const fr=[...document.querySelectorAll('[name=featuredRadio]')].filter(e=>e.checked).map(e=>e.value).join(',');"
          "const err=[...document.querySelectorAll('[class*=rror]')].filter(e=>e.offsetParent!==null&&e.innerText.trim()).map(e=>e.innerText.trim().slice(0,40)).slice(0,3);"
          "return JSON.stringify({id:ID,title:q('Title').value.slice(0,30),mode:mode,before:old,start:S.value,buynow:Bq.value,oldBuynow:oldB,ymd:Y.value,hour:T.value,"
          "mgmt:mg?mg[mg.length-1].replace(/^管理番号\\s*[：:】]*\\s*[Dd]?/,''):'',featured:fr,autoRelist:(q('numResubmit')||{}).value||'',cpa:(q('cpaAmount')||{}).value||'',err:err})})()"
          ) % (J(aid), price, J(ymd), J(str(hour)), nbuy, YLOW, J(ONEYEN_RX))
    os.makedirs(D, exist_ok=True)
    print(js)


def cmd_live(n):
    """ヤフオクの「出品中」の画面で数えた今の出品数を控え、予約アプリにも送る"""
    n = int(n)
    assert 0 <= n <= 5000
    os.makedirs(D, exist_ok=True)
    json.dump({'n': n, 'at': time.time()}, open(D + 'live.json', 'w'))
    api('POST', {'action': 'ylive', 'n': n})
    print('出品中 %d点（上限 %d点）。あと %d点まで出せます' % (n, YLIMIT, max(0, YLIMIT - n)))


def cmd_check(aid, mgmt):
    """出す直前の確かめ。題名は一覧の控えから取る。管理番号は、再出品の画面から読んだ物（無ければ控え）"""
    if still_relisted(load(D + 'relisted.json', {}), aid, ((load(D + 'items.json', {}).get('all') or {}).get(aid) or {}).get('end')):
        print('STOP もう再出品した物です'); return
    _st = page_state1(aid)
    if _st is None:
        print('STOP ヤフオクのページが読めず、今の状態を確かめられません'); return
    if _st in ('open', 'cancelled'):
        print('STOP %s' % ('今ヤフオクに出品中です（値下げの方で扱う物）' if _st == 'open' else '出品を取り消した物です')); return
    lv = load(D + 'live.json', {})
    if not lv or time.time() - (lv.get('at') or 0) > 3 * 3600:
        print('STOP 出品中の点数を先に数えてください（ヤフオクの「出品中」の画面の「○件」を読み、YR live <点数>）'); return
    if lv['n'] >= YLIMIT:
        print('STOP ヤフオクの出品が上限の%d点です（今 %d点）。これ以上は出せません' % (YLIMIT, lv['n'])); return
    info = (load(D + 'items.json', {}).get('all') or {}).get(aid)
    if not info:
        print('STOP 一覧の控えに無い物です（一覧を新しくしてから）'); return
    if mgmt in ('', '-'):
        mgmt = info.get('mgmt') or ''
    st, why, look = stock_state(mgmt, info.get('title') or '', aid)
    if st == 'ok':
        print('OK ' + why)
        if look:
            print('LOOK ' + look)
    elif st == 'sold':
        print('STOP ' + why)
    else:
        print('STOP %s。ヤフオクの画面から手で再出品を' % why)


def rest():
    """1点出すごとの休み（2027-01-01 ユーザー「重くならないように」）。手順書の10〜20秒に足して、次の1点まで30秒前後あける"""
    w = random.uniform(12, 18)
    print('休み %d秒' % round(w), flush=True)
    time.sleep(w)


def cmd_done(aid, newid):
    assert YID.match(aid) and (newid == '-' or YID.match(newid))
    done = load(D + 'relisted.json', {})
    done[aid] = {'new': None if newid == '-' else newid, 'at': datetime.now().strftime('%Y-%m-%d %H:%M')}
    os.makedirs(D, exist_ok=True)
    json.dump(done, open(D + 'relisted.json', 'w'), ensure_ascii=False, indent=1)
    print('控えました（再出品済み %d点）' % len(done))
    lv = load(D + 'live.json', {})
    if lv:
        lv['n'] = int(lv.get('n') or 0) + 1
        json.dump(lv, open(D + 'live.json', 'w'))
        print('ヤフオクの出品中 %d点（あと %d点）' % (lv['n'], max(0, YLIMIT - lv['n'])))
    # 予約アプリの一覧からも、その場で外す（2026-12-07：途中で止まって結果が届かず、出し終えた10点が一覧に残った）
    try:
        key = open(B + 'nesage/key.txt').read().strip()
        req = urllib.request.Request(API, method='POST', headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                                     data=json.dumps({'action': 'ydone', 'ids': [aid], 'listed': 1}).encode())
        n = json.loads(urllib.request.urlopen(req, timeout=30).read()).get('count')
        print('予約アプリの一覧からも外しました（残り %s点）' % n)
    except Exception as e:  # noqa: BLE001  出品は済んでいるので、ここで止めない（次の一覧の更新で外れる）
        print('予約アプリの一覧からは外せませんでした（%s）。出品は済んでいます。そのまま次へ' % str(e)[:60])
    rest()


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd in ('recv', 'listjs', 'list', 'prune', 'fill', 'check'):
        site_gate.require('yahoo')
    if cmd == 'recv':
        cmd_recv()
    elif cmd == '_serve':
        serve()
    elif cmd == 'listjs':
        # 1回目に動かす形：中身をそのタブに覚えさせてから動かす。2回目からは await eval(sessionStorage.getItem('nbY')) だけでよい
        print("sessionStorage.setItem('nbY',%s);await eval(sessionStorage.getItem('nbY'))" % json.dumps(LISTJS, ensure_ascii=False))
    elif cmd == 'list':
        cmd_list(dry='--dry' in sys.argv)
    elif cmd == 'prune':
        cmd_prune(dry='--dry' in sys.argv)
    elif cmd == 'fill':
        cmd_fill(*sys.argv[2:7])
    elif cmd == 'check':
        cmd_check(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '-')
    elif cmd == 'live':
        cmd_live(sys.argv[2])
    elif cmd == 'done':
        cmd_done(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '-')
    else:
        print(__doc__)
