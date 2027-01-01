#!/usr/bin/env python3
"""メルカリに出している物を、ヤフオクへ「新しく」出品する道具（値下げ&出品アプリの「ヤフオク新規」。2026-12-16 ユーザー要望）。
手順書：~/.claude/scheduled-tasks/mercari-nesage-poll/yahoo_new.md。出品そのものは Claude in Chrome が画面で行う。
売上管理アプリ（在庫・売上）には書き込まない。メルカリ・ラクマには何も押さない（読むだけ）。

  python3 yahoo_new.py list [--dry] [--send]
      候補の一覧を作る（もと＝予約アプリが持つメルカリの出品中の物）。外す物：今ヤフオクに出品中／売上の記録にある／在庫が売却済み／
      ラクマで売り切れ／新規出品の予約で済んだ物／管理番号が読めない物（迷う物は出さない）。
      結果は ~/Documents/nobushop_mail/yahoo_new/ynitems.json（[{id,title,price,thumb,mgmt,cat}]）。
      --send で `nesage_queue.py ynitems <ファイル>` を動かす（その命令がまだ無ければ送らずに知らせる）。--dry は外した理由の一覧も出す。
  python3 yahoo_new.py check <メルカリid>
      出す直前の確かめ。OK か STOP <理由>。ヤフオクの出品数（YR live）・売上・在庫・今ヤフオクに出ていないか・ラクマで売り切れていないか。
      OK の時は LOOK <メルカリの商品ページ> が出る（Chrome で開き、売り切れ・削除・公開停止でないかを見る）。
  python3 yahoo_new.py readjs
      メルカリの商品ページで動かす JavaScript。題名・説明文（#の言葉は消した物）・写真の枚数・カテゴリ・状態・ブランド・サイズ・売り切れかの要約が戻り、
      1秒後に同じタブがヤフオクの出品画面（#nb=… 付き）へ移る（説明文は Claude を通さずに運ぶ）。
  python3 yahoo_new.py prep <メルカリid> <ヤフオクの題名> <auction|buynow|both> <開始or即決価格> <即決価格(both のみ。他は0)> <終了日 YYYY-MM-DD> <終了の時 0-23> [カテゴリID] [--ship=b120 など送料の記号（SHIP）]
      m.json（readjs の戻り値を Write で保存した物）を読み、写真を ~/Documents/nobushop_mail/yahoo_new/<id>/ に保存し、ヤフオクの画面に入れる JavaScript（fill.js）を出す。
  python3 yahoo_new.py done <メルカリid> <ヤフオクの商品ID>   出せた物を控える（次の一覧から外す）
"""
import difflib
import io
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import site_gate  # noqa: E402,F401  ヤフオク・ラクマ・メルカリは1ページずつ・間をあけて読む（読みすぎよけ 2027-01-01）
B = os.path.expanduser('~/Documents/nobushop_mail/')
D = B + 'yahoo_new/'
YD = B + 'yahoo_relist/'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15'}
YLIMIT = 100
YLOW = 1000          # 開始価格がこれより安いオークションは出さない（1円スタート禁止）
PHOTO_SAME = 10      # 写真の差がこれより小さければ同じ写真
TITLE_MAX = 65
HASHTAG = re.compile(r'[#＃][^\s#＃]+')   # 説明文の「#〜」の言葉（ヤフオクでは名前が違うので消す）
FUR_WORDS = re.compile(r'毛皮|ファー|ミンク|フォックス|リス|チンチラ|ラビット|ムートン|セーブル|ベスト')
BAG_WORDS = re.compile(r'バッグ|トート|ショルダー|リュック|ボストン|ポーチ|財布|ウォレット|クラッチ|ハンド|バケツ|サコッシュ')


def load(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


def norm(t):
    return re.sub(r'[^0-9a-zぁ-んァ-ヶ一-龥]', '', unicodedata.normalize('NFKC', t or '').lower())


def nmg(m):
    return re.sub(r'^[Dd]', '', (m or '').strip().strip('-'))


def page(url):
    """公開ページを読む → (status, 本文)。404 でも本文を返す"""
    try:
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30)
            return r.status, r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode('utf-8', 'replace')
    except Exception:  # noqa: BLE001
        return 0, ''


def vec_url(u):
    """写真のアドレス → 24x24 の小さい絵。取れなければ None"""
    try:
        from PIL import Image
        b = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=20).read()
        return Image.open(io.BytesIO(b)).convert('RGB').resize((24, 24))
    except Exception:  # noqa: BLE001
        return None


def vecs_cached(known):
    """{商品ID: {thumb}} → {商品ID: 小さい絵}。一度読めた写真は yahoo_new/vec_cache.json に控えて読み直さない
    （2026-12-28 ユーザー「出品の間隔は10〜20秒くらい」：1点ごとに約90枚を読み直して30秒かかっていた）。
    読めなかった写真は控えず、もう1回だけ読み直す。写真を替えるとアドレスも変わるので、古い絵と比べることはない"""
    import base64
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    path = D + 'vec_cache.json'
    c = load(path, {})
    if not isinstance(c, dict):
        c = {}
    pics = {}
    need = []
    for u in dict.fromkeys(v['thumb'] for v in known.values() if v['thumb']):
        try:
            pics[u] = Image.frombytes('RGB', (24, 24), base64.b64decode(c[u]))
        except Exception:  # noqa: BLE001
            need.append(u)
    for _ in range(2):
        if not need:
            break
        with ThreadPoolExecutor(4) as ex:
            got = list(zip(need, ex.map(vec_url, need)))
        pics.update({u: p for u, p in got if p is not None})
        need = [u for u, p in got if p is None]
    for u, p in pics.items():
        c.pop(u, None)
        c[u] = base64.b64encode(p.tobytes()).decode()
    try:
        os.makedirs(D, exist_ok=True)
        tmp = path + '.%d.tmp' % os.getpid()
        with open(tmp, 'w') as f:
            json.dump(dict(list(c.items())[-1500:]), f)
        os.replace(tmp, path)
    except OSError:
        pass
    return {a: pics.get(v['thumb']) for a, v in known.items() if v['thumb']}


def pdist(a, b):
    if a is None or b is None:
        return 999
    from PIL import ImageChops, ImageStat
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


# ---------- 今ヤフオクに出ている物（公開の出品者ページ。読むだけ） ----------
def yahoo_live():
    """{商品ID: {title, price, thumb, mgmt}}。管理番号は説明文から（一度読んだ物は yahoo_new/ylive_mgmt.json に控えて読み直さない）"""
    import listings_audit as LA
    import yahoo_sold_watch as YW
    out, b = {}, 1
    while True:
        nd = LA.next_data(YW.get(LA.YAHOO_SELLER + ('?fixed=0&b=%d&n=50&select=23&mode=3' % b if b > 1 else '')))
        lst = nd['props']['pageProps']['initialState']['search']['items']['listing']
        for it in lst['items']:
            out[it['auctionId']] = {'title': it['title'], 'price': it.get('buyNowPrice') or it.get('price'),
                                    'thumb': (it.get('imageUrl') or '').split('?')[0], 'mgmt': ''}
        if len(lst['items']) < 50 or b + 50 > lst.get('totalResultsAvailable', 0):
            break
        b += 50
    cache = load(D + 'ylive_mgmt.json', {})
    seen_old = (load(B + 'listings/yahoo_items.json', {}).get('items') or {})
    n = 0
    for aid, v in out.items():
        m = cache.get(aid) or (seen_old.get(aid) or {}).get('mgmt')
        if m is None and n < 100:
            try:
                nd = LA.next_data(YW.get('https://auctions.yahoo.co.jp/jp/auction/' + aid))
                desc = nd['props']['pageProps']['initialState']['item']['detail']['item'].get('descriptionHtml', '')
                import html
                m = LA.extract_mgmt(html.unescape(re.sub(r'<[^>]+>', '\n', desc))) or ''
                n += 1
            except Exception:  # noqa: BLE001
                m = ''
        v['mgmt'] = m or ''
        cache[aid] = v['mgmt']
    os.makedirs(D, exist_ok=True)
    json.dump(cache, open(D + 'ylive_mgmt.json', 'w'), ensure_ascii=False)
    return out


def yahoo_ended():
    """落札者なしで終わったヤフオクの出品（再出品の一覧の控え。候補も外した物も）。2026-12-16 ユーザー「出品中の物も新規出品に入ってきてる、二重出品になる」：
    終わった物は「再出品」で出す物なので、新規出品の候補からは外す（あとで再出品されると二重になる）"""
    d = load(YD + 'items.json', {})
    out = {}
    for x in d.get('items') or []:
        out['ended:' + x['id']] = {'title': x.get('title', ''), 'thumb': (x.get('thumb') or '').split('?')[0], 'mgmt': x.get('mgmt', '')}
    for k, v in (d.get('out') or {}).items():
        for x in v:
            out.setdefault('ended:' + x['id'], {'title': x.get('title', ''), 'thumb': '', 'mgmt': x.get('mgmt', '')})
    return out


def yahoo_hit(x, m, vx, known, kv):
    """今出ている物・終わった物のどれかと同じ物か → 当たった物の題名（無ければ ''）。
    管理番号が同じで写真が同じ／写真がほぼ同じ／題名がほぼ同じ／（写真の無い控えは）管理番号が同じで題名が似ている"""
    for a, v in known.items():
        d = pdist(vx, kv.get(a))
        same_m = bool(m) and nmg(v.get('mgmt')) == m
        r = difflib.SequenceMatcher(None, norm(x['title']), norm(v['title'])).ratio()
        if (same_m and d < PHOTO_SAME) or d < 4 or r >= 0.9 or (same_m and not v.get('thumb') and r >= 0.6):
            return v['title'] or a
    return ''


def guard():
    """在庫・売上（クラウド。10分使い回し。読むだけ）"""
    import cloud_get
    c = cloud_get.get_cloud(max_age=600)
    bad = ('cancel', 'cancelled', 'canceled', 'returned')
    sales = [x for x in cloud_get.recent_only(c['sales']) if str(x.get('mailStatus') or '').lower() not in bad]
    return cloud_get.recent_only(c['inventory']), sales


def stock_verdict(mid, mgmt, title, inv, sales):
    """売れていないか（在庫・売上）→ ('ok'|'sold'|'amb', 理由)。迷う物は amb"""
    import listings_audit as LA
    m = nmg(mgmt)
    pm = LA.parse_mgmt(m) if m else None
    bare = mid[1:] if mid.startswith('m') else mid
    for x in sales:
        pid = str(x.get('platformId') or '')
        if pid and pid in (mid, bare, 'm' + bare):
            return 'sold', '売上の記録に同じメルカリの商品番号があります（%s %s）' % (x.get('platform'), x.get('saleDate'))
    cand = [i for i in inv if nmg(i.get('mgmtNo')) == m or nmg(i.get('mgmtNoPrev')) == m] if m else []
    how = '管理番号が同じ'
    if not cand and pm and pm.get('kind') == 'full':
        cand = [i for i in inv if LA.inv_key(i) == (pm['pdate'], pm['price'])]
        how = '仕入れ日と仕入れ値が同じ'
    if cand:
        sold = [i for i in cand if i.get('status') == 'sold']
        if sold and len(sold) == len(cand):
            return 'sold', '在庫が売却済みです（%s：%d点とも売れています）' % (how, len(cand))
        if sold:
            return 'amb', '在庫を1つに決められません（%s：%d点のうち %d点が売れています）' % (how, len(cand), len(sold))
    ids = {i['id'] for i in cand}
    for x in sales:
        iid = x.get('inventoryId')
        if iid and ids and iid in ids:
            return 'sold', '売上の記録に、同じ在庫の売上があります（%s %s）' % (x.get('platform'), x.get('saleDate'))
        if iid and not ids:
            it = next((i for i in inv if i['id'] == iid), None)
            om = nmg((it or {}).get('mgmtNo'))
            if om and m and om == m and pm and pm.get('kind') == 'full':
                return 'sold', '売上の記録に、同じ管理番号の売上があります（%s %s）' % (x.get('platform'), x.get('saleDate'))
        nm = x.get('mailTitle') or x.get('productName') or ''
        if title and LA.title_sim(title, nm) >= 0.8:
            return 'amb', '題名がよく似た売上があります（%s %s「%s」）' % (x.get('platform'), x.get('saleDate'), nm[:24])
    return 'ok', ('在庫は売れていません（%s：%d点）' % (how, len(cand))) if cand else '在庫に同じ管理番号の物は無い'


def rakuma_verdict(items, mgmt_of, vecs, only=None):
    """ラクマで売り切れた物 → {メルカリid: 理由}。ラクマの出品の控え（rakuma_snap）と、題名・管理番号・写真で照らし、
    見つかった物のラクマの商品ページを今読んで SOLD OUT かを見る（読むだけ）"""
    import rakuma_list as RL
    from concurrent.futures import ThreadPoolExecutor
    R, last = RL.rakuma_now(refresh=False)
    M = RL.Matcher(R)
    hit = {}
    for x in items:
        if only is not None and x['id'] not in only:
            continue
        why, h, _ = RL.find_dated(M, x['title'], mgmt_of.get(x['id'], ''), vecs.get(x['id']))
        if why:
            hit[x['id']] = (why, h)

    def one(t):
        mid, (why, h) = t
        v = R[h]
        if v.get('soldSeen') in (True, 'True'):
            return mid, 'ラクマで売り切れ（控え）'
        st, body = page(v.get('url') or ('https://item.fril.jp/' + h))
        if st == 200 and body and ('SOLD OUT' in body or '購入に進む' not in body):
            return mid, 'ラクマで売り切れ（ページ）'
        return mid, None
    out = {}
    with ThreadPoolExecutor(4) as ex:
        for mid, v in ex.map(one, list(hit.items())):
            if v:
                out[mid] = v
    return out, last, hit


def cat_of(it, fur):
    t = it['title']
    if fur or FUR_WORDS.search(t):
        return '毛皮'
    if BAG_WORDS.search(t):
        return 'バッグ・小物'
    return '衣類'


def cmd_list(dry=False, send=False):
    import rakuma_list as RL
    app = RL.api('GET', None, '?items=1')
    items = app.get('items') or []
    if len(items) < 50:
        sys.exit('ERROR メルカリの出品一覧が少なすぎます（%d点）。先に一覧を新しくする' % len(items))
    MG = RL.mercari_mgmt()
    mj = load(B + 'listings/mercari_items.json', {}).get('items') or {}
    done = load(D + 'done.json', {})
    out = {'新規出品の予約で済んだ': [], '管理番号が読めない': [], '今ヤフオクに出品中': [], '売上の記録にある': [],
           '在庫が売却済み': [], '売れた物かもしれない': [], 'ラクマで売り切れ': []}
    cand = []
    for x in items:
        if x['id'] in done:
            out['新規出品の予約で済んだ'].append(x); continue
        if not nmg(MG.get(x['id'])):
            out['管理番号が読めない'].append(x); continue
        cand.append(x)
    # 今ヤフオクに出ている物：管理番号が同じで写真が同じ（差10未満）／写真がほぼ同じ（差4未満）／題名がほぼ同じ
    live = yahoo_live()
    ended = yahoo_ended()
    out['ヤフオクで終わった物（再出品で出す）'] = []
    lv = {a: vec_url(v['thumb']) for a, v in list(live.items()) + list(ended.items()) if v['thumb']}
    vecs = {x['id']: RL.thumb_vec(x['id']) for x in cand}
    rest = []
    for x in cand:
        m = nmg(MG.get(x['id']))
        if yahoo_hit(x, m, vecs.get(x['id']), live, lv):
            out['今ヤフオクに出品中'].append(x)
        elif yahoo_hit(x, m, vecs.get(x['id']), ended, lv):
            out['ヤフオクで終わった物（再出品で出す）'].append(x)
        else:
            rest.append(x)
    inv, sales = guard()
    rest2 = []
    for x in rest:
        st, why = stock_verdict(x['id'], MG.get(x['id']), x['title'], inv, sales)
        if st == 'sold':
            out['在庫が売却済み' if '在庫' in why and '売上' not in why else '売上の記録にある'].append(x)
        elif st == 'amb':
            out['売れた物かもしれない'].append(x)
        else:
            rest2.append(x)
    sold_rk, last, _ = rakuma_verdict(rest2, MG, vecs)
    final = []
    for x in rest2:
        if x['id'] in sold_rk:
            out['ラクマで売り切れ'].append(x)
        else:
            final.append(x)
    send_items = []
    for x in final:
        send_items.append({'id': x['id'], 'title': x['title'], 'price': x['price'], 'thumb': x.get('thumb') or '',
                           'mgmt': nmg(MG.get(x['id'])), 'cat': cat_of(x, (mj.get(x['id']) or {}).get('fur'))})
    os.makedirs(D, exist_ok=True)
    json.dump(send_items, open(D + 'ynitems.json', 'w'), ensure_ascii=False, indent=1)
    json.dump({k: [{'id': x['id'], 'title': x['title'], 'price': x['price']} for x in v] for k, v in out.items()},
              open(D + 'ynitems_out.json', 'w'), ensure_ascii=False, indent=1)
    print('メルカリの出品中 %d点 → ヤフオクに新しく出せる候補 %d点（外した物：%s）'
          % (len(items), len(final), '・'.join('%s %d点' % (k, len(v)) for k, v in out.items() if v) or 'なし'))
    print('  ラクマの控えの時刻 %s ／ 今ヤフオクに出ている物 %d点を読みました' % (last, len(live)))
    if dry:
        for k, v in out.items():
            for x in v[:6]:
                print('  [%s] ¥%s %s' % (k, x['price'], x['title'][:36]))
    if send:
        r = subprocess.run([sys.executable, HERE + '/nesage_queue.py', 'ynitems', D + 'ynitems.json'], capture_output=True, text=True)
        print((r.stdout + r.stderr).strip()[-300:] or '（送りました）')
        if 'ynitems' in r.stdout + r.stderr and r.returncode != 0:
            print('※ nesage_queue.py に ynitems がまだ無いようです。ファイル ' + D + 'ynitems.json は作りました')


def cmd_check(mid):
    # 動いている途中でユーザーが終了日時を変えた時：ブラウザに持たせた JavaScript の日時も直すまで、次の1点へ進ませない（2026-12-29）
    ov = load(D + 'end_override.json', {})
    if mid in (ov.get('ids') or []) and not os.path.exists(D + 'end_override.ok'):
        f, t = ov['from'], ov['to']
        print('STOP（一時停止。この商品は飛ばさない）ユーザーが終了日時を %s %s時台 に変更しました（元は %s %s時台）。ブラウザの sessionStorage／localStorage と自作の道具に固定で入れた「%s」「%s」を「%s」「%s」へ直し（入力と確認画面の照合の両方）、'
              '直したら touch %send_override.ok を動かして、同じ商品の check からやり直してください。値段・送料・点数は変えません' % (t[0], t[1], f[0], f[1], f[0], f[1], t[0], t[1], D)); return
    lv = load(YD + 'live.json', {})
    if not lv or time.time() - (lv.get('at') or 0) > 3 * 3600:
        print('STOP 出品中の点数を先に数えてください（ヤフオクの「出品中」の画面の「○件」を読み、python3 yahoo_relist.py live <点数>）'); return
    if lv['n'] >= YLIMIT:
        print('STOP ヤフオクの出品が上限の%d点です（今 %d点）' % (YLIMIT, lv['n'])); return
    if mid in load(D + 'done.json', {}):
        print('STOP もうヤフオクに新しく出した物です'); return
    import rakuma_list as RL
    items = RL.api('GET', None, '?items=1').get('items') or []
    x = next((i for i in items if i['id'] == mid), None)
    if not x:
        print('STOP 予約アプリのメルカリ出品一覧に無い物です（売り切れ・取り下げのおそれ）'); return
    MG = RL.mercari_mgmt()
    mg = MG.get(mid, '')
    if not nmg(mg):
        print('STOP 管理番号が読めません'); return
    live = yahoo_live()
    ended = yahoo_ended()
    vx = RL.thumb_vec(mid)
    kv = vecs_cached({**live, **ended})
    t = yahoo_hit(x, nmg(mg), vx, live, kv)
    if t:
        print('STOP 今ヤフオクに同じ物が出ています（%s）' % t[:30]); return
    t = yahoo_hit(x, nmg(mg), vx, ended, kv)
    if t:
        print('STOP ヤフオクで前に出して終わった物です。新規ではなく再出品で出してください（%s）' % t[:30]); return
    inv, sales = guard()
    st, why = stock_verdict(mid, mg, x['title'], inv, sales)
    if st != 'ok':
        print('STOP ' + why); return
    sold_rk, _, _ = rakuma_verdict([x], MG, {mid: vx}, only={mid})
    if mid in sold_rk:
        print('STOP ' + sold_rk[mid]); return
    print('OK ' + why)
    print('LOOK https://jp.mercari.com/item/' + mid)


# 素材・動物の言葉（言いかえをまとめた組）。ヤフオクの題名に、メルカリの題名・説明文に無い素材を書かないため（2026-12-22 ナイロンのバッグの題名に「キャンバス」と入った）
MATS = ['キャンバス|canvas', 'ナイロン|nylon', 'デニム|denim', 'ベルベット|ベロア|ビロード|velvet|velour', 'スエード|スウェード|suede', 'エナメル|パテント|patent', 'PVC|コーティング|coated',
        'ウール|wool', 'カシミヤ|カシミア|cashmere', 'シルク|silk', 'コットン|cotton', 'リネン|linen', 'ポリエステル|polyester', 'ジャージー|jersey', 'サテン|satin', 'ツイード|tweed',
        'ムートン|シープ|(?<![ァ-ヶー])ラム|mouton|shearling|lamb', '(?<!ス)カーフ|calf', 'パイソン|python', 'クロコ|croc', 'リザード|lizard', 'オーストリッチ|ostrich',
        'ミンク|mink', 'フォックス|fox(?!ey)|狐', 'ラクーン|raccoon', 'ラビット|rabbit', 'チンチラ|chinchilla', 'セーブル|sable', 'ウィーゼル|weasel', '(?<![ァ-ヶー])リス|アンリス|squirrel']


def mats_in(t):
    return [g for g in MATS if re.search(g, t or '', re.I)]


READJS = (r"""(()=>{const q=s=>document.querySelector(s);const tx=s=>((q(s)||{}).innerText||'').trim();"""
          r"""if(location.host!=='jp.mercari.com'||location.pathname.indexOf('/item/')!==0)return JSON.stringify({error:'PAGE メルカリの商品ページではありません'});"""
          r"""const id=location.pathname.split('/item/')[1];"""
          r"""const n=new Set([...document.querySelectorAll('img')].map(i=>i.src.split('?')[0]).filter(s=>s.indexOf('/item/detail/orig/photos/'+id+'_')>0)).size;"""
          r"""const raw=tx('[data-testid="description"]').replace(/\r\n/g,'\n').replace(/\r/g,'\n');"""
          r"""const tags=raw.match(/[#＃][^\s#＃]+/g)||[];"""
          r"""let d=raw.replace(/[#＃][^\s#＃]+/g,'').split('\n').map(l=>l.replace(/[ \t　]+$/,'')).join('\n').replace(/\n{3,}/g,'\n\n').trim();"""
          r"""const m={id,title:((q('h1')||{}).innerText||'').trim(),price:Number(tx('[data-testid="price"]').replace(/[^0-9]/g,'')),"""
          r"""photos:n,cat:[...document.querySelectorAll('[data-testid="item-detail-category"] a')].map(a=>a.innerText.trim()),"""
          r"""cond:tx('[data-testid="商品の状態"]').split('\n')[0],brand:tx('[data-testid="ブランド"]'),size:tx('[data-testid="商品のサイズ"]'),"""
          r"""sold:/売り切れ/.test(tx('[data-testid="checkout-button-container"]'))};"""
          r"""const mats=@@MATS@@.filter(g=>new RegExp(g,'i').test(m.title+'\n'+d));"""
          r"""const ok=!!(m.title&&d&&n&&!m.sold);"""
          r"""if(ok)setTimeout(()=>{location.href='https://auctions.yahoo.co.jp/sell/jp/show/submit?category=0#nb='+encodeURIComponent(JSON.stringify({id:m.id,d:d}))},1200);"""
          r"""return JSON.stringify({id:m.id,title:m.title,price:m.price,descLen:d.length,rawLen:raw.length,removedTags:tags,photos:n,cat:m.cat,cond:m.cond,brand:m.brand,size:m.size,sold:m.sold,mats,"""
          r"""mgmt:((d.match(/管理番号[：:\s]*([0-9A-Za-z\- 　]+)/)||[])[1]||'').trim(),head:d.slice(0,80),next:ok?'ヤフオクの出品画面へ移ります':'移りません'})})()""").replace('@@MATS@@', json.dumps(MATS, ensure_ascii=False))

# メルカリの状態 → ヤフオクの istatus
STATUS = {'新品、未使用': 'new', '未使用に近い': 'used10', '目立った傷や汚れなし': 'used20', 'やや傷や汚れあり': 'used40',
          '傷や汚れあり': 'used60', '全体的に状態が悪い': 'used80'}


# 送料（2026-12-22 ユーザー「基本相手負担でサイズを選べる。送料無料ならネコポス・ゆうパケットなど」）。
# 記号 → (負担, 配送のチェックの末尾, その hidden の name, itemsize)。画面のつくりは yahoo_new/shipping_form_1222.md
_L, _S, _N, _Y, _P = 'is_yahuneko_taqbin_ship', 'is_yahuneko_taqbin_compact_ship', 'is_yahuneko_nekoposu_ship', 'is_jp_yupacket_official_ship', 'is_jp_yupacket_plus_official_ship'
SHIP = {'b60': ('buyer', 'l', _L, '1'), 'b80': ('buyer', 'l', _L, '3'), 'b100': ('buyer', 'l', _L, '4'), 'b120': ('buyer', 'l', _L, '5'),
        'b140': ('buyer', 'l', _L, '7'), 'b160': ('buyer', 'l', _L, '8'), 'bs': ('buyer', 's', _S, ''), 'bn': ('buyer', 'n', _N, ''), 'by': ('buyer', 'yupacket', _Y, ''),
        'fn': ('seller', 'n', _N, ''), 'fy': ('seller', 'yupacket', _Y, ''), 'fp': ('seller', 'yupacket_plus', _P, ''), 'fs': ('seller', 's', _S, ''), 'fl': ('seller', 'l', _L, '')}
SHIPJS = ("out.ship=await (async()=>{const S=%s;const sh=document.querySelector('#auc_shipping_who');if(!sh)return 'NG 送料負担の欄がない';"
          "sh.value=S[0];sh.dispatchEvent(new Event('change',{bubbles:true}));await sl(700);"
          "for(const e of document.querySelectorAll('input[id^=ship_delivery_][type=checkbox]'))if(e.checked&&!e.disabled&&e.id!=='ship_delivery_'+S[1]){e.click();await sl(150)}"
          "const c=document.getElementById('ship_delivery_'+S[1]);if(!c||c.disabled)return 'NG 配送方法が選べない';if(!c.checked)c.click();await sl(500);"
          "if(S[3])for(const [k,v] of [['size',S[3]],['weight','1']]){const e=document.getElementById('ship_delivery_'+S[1]+'_'+k+'_select');if(!e||!e.offsetParent)return 'NG サイズの欄がない';e.value=v;e.dispatchEvent(new Event('change',{bubbles:true}));await sl(300)}"
          "const v=n=>(document.querySelector('[name=\"'+n+'\"]')||{}).value||'';const on=[...document.querySelectorAll('input[type=hidden]')].filter(e=>/^is_.*_ship$/.test(e.name)&&e.value==='yes').map(e=>e.name);"
          "return (v('shipping')===S[0]&&on.length===1&&on[0]===S[2]&&(!S[3]||v('itemsize')===S[3]))?'OK':'NG '+JSON.stringify([v('shipping'),on,v('itemsize')])})();")


def cmd_prep(mid, title, mode, p1, p2, ymd, hour, catid='', ship=''):
    d = D + mid + '/'
    os.makedirs(d, exist_ok=True)
    m = load(d + 'm.json', None)
    if not m or m.get('id') != mid:
        sys.exit('ERROR m.json がありません（readjs の戻り値を %sm.json に Write でそのまま保存する）' % d)
    if m.get('sold'):
        print('SOLD メルカリでもう売れています'); return
    title = unicodedata.normalize('NFKC', title).strip() if False else title.strip()
    if '#' in title or '＃' in title:
        sys.exit('ERROR 題名に # は入れません')
    if ship and ship not in SHIP:
        sys.exit('ERROR 送料の記号が読めません（%s）' % ship)
    if (ship or 'b').startswith('b') and re.search(r'送料\s*(無料|込)', title):
        sys.exit('ERROR 落札者負担なので、題名に「送料無料・送料込み」は入れません')
    if isinstance(m.get('mats'), list):  # 前の形の m.json（mats なし）は見ない
        bad = [re.sub(r'\(\?.*?\)', '', g).split('|')[0] for g in mats_in(title) if g not in m['mats'] and g not in mats_in(m.get('title'))]
        if bad:
            sys.exit('ERROR 題名の素材「%s」が、メルカリの題名・説明文に出てきません。書いてある素材に直す（写真の見た目で素材を決めない）' % '・'.join(bad))
    if len(title) > TITLE_MAX:
        sys.exit('ERROR 題名が %d字です（65字まで）' % len(title))
    assert mode in ('auction', 'buynow', 'both')
    p1, p2, hour = int(p1), int(p2), int(hour)
    # 動いている途中で、ユーザーが終了日時を変えた時（2026-12-29）：end_override.json の from と同じ日時なら to に差し替える
    ov = load(D + 'end_override.json', {})
    if mid in (ov.get('ids') or []) and [ymd, hour] == ov.get('from'):
        ymd, hour = ov['to'][0], int(ov['to'][1])
        print('※ 終了日時はユーザーの変更で %s %d時台にしました（予約の元の日時ではなくこちらが正しい。直さないこと）' % (ymd, hour))
    assert re.fullmatch(r'\d{4}-\d{2}-\d{2}', ymd) and 0 <= hour <= 23
    if mode in ('auction', 'both') and p1 < YLOW:
        print('ONEYEN 開始価格が%d円より安いので出しません（1円スタートは出さない）' % YLOW); return
    if mode == 'buynow' and p1 < 300:
        print('PRICE 即決価格が安すぎます'); return
    if mode == 'both' and p2 < p1:
        print('BUY 即決価格が開始価格より安いので止めました'); return
    if m.get('price') and (p2 if mode == 'both' else p1) * 2 < int(m['price']):
        print('PRICE ヤフオクの値段が、今のメルカリの値段（¥%d）の半分より安い。打ちまちがいのおそれ' % int(m['price'])); return
    paths = []
    for n in range(1, min(int(m['photos']), 10) + 1):
        p = d + '%02d.jpg' % n
        if not os.path.exists(p):
            open(p, 'wb').write(urllib.request.urlopen(urllib.request.Request('https://static.mercdn.net/item/detail/orig/photos/%s_%d.jpg' % (mid, n), headers=UA), timeout=40).read())
        paths.append(p)
    st = STATUS.get(m.get('cond', ''), '')
    J = lambda x: json.dumps(x, ensure_ascii=False)  # noqa: E731
    sm, sp, sb = ('auction', p1, 0) if mode == 'auction' else ('buynow', p1, p1) if mode == 'buynow' else ('auction', p1, p2)
    js = ("await (async()=>{const sl=ms=>new Promise(r=>setTimeout(r,ms));"
          "const set=(el,v)=>{if(!el)return false;el.focus();const pr=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;Object.getOwnPropertyDescriptor(pr,'value').set.call(el,String(v));el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur();return true};"
          "const ID=%s,T=%s,ST=%s,MODE=%s,SP=%d,SB=%d,YMD=%s,H=%s;const q=n=>document.querySelector('[name=\"'+n+'\"]');const out={};"
          "const mo=document.querySelector('#js-CampaignPRModal_submit');if(mo&&mo.offsetParent!==null)mo.click();"
          "let nb=null;try{if(/^#nb=/.test(location.hash)){sessionStorage.setItem('ynNb',decodeURIComponent(location.hash.replace(/^#nb=/,'')));history.replaceState(null,'',location.pathname+location.search);}nb=JSON.parse(sessionStorage.getItem('ynNb')||'null')}catch(e){}"
          "if(!nb||nb.id!==ID||!nb.d)return JSON.stringify({error:'NOHASH 説明文が届いていません（メルカリの商品ページで readjs を動かして移ってきた画面で動かす）'});"
          "if(/[#＃]\\S/.test(nb.d))return JSON.stringify({error:'TAG 説明文に # の言葉が残っています'});"
          "set(q('Title'),T);if(ST)set(q('istatus'),ST);"
          "out.descMode=await (async()=>{const f=document.querySelector('#rteEditorComposition0');const w=q('Description_plain');const h=q('Description');"
          "const html=nb.d.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').split('\\n').join('<br>');"
          "try{const dd=f.contentDocument;dd.body.innerHTML=html;dd.body.dispatchEvent(new Event('input',{bubbles:true}));dd.body.dispatchEvent(new Event('keyup',{bubbles:true}));await sl(400);return 'rte'}catch(e){return 'NG '+e}})();"
          "set(q('StartPrice'),SP);set(q('BidOrBuyPrice'),SB?SB:'');"
          "const Y=q('ClosingYMD'),Tm=q('ClosingTime');if(![...Y.options].some(o=>o.value===YMD))return JSON.stringify({error:'NODATE 終了日 '+YMD+' が選べません。選べるのは '+Y.options[0].value+'〜'+Y.options[Y.options.length-1].value});"
          "set(Y,YMD);set(Tm,H);"
          "const sm=[...document.querySelectorAll('[name=salesmode]')].find(e=>e.value===MODE);if(sm&&!sm.checked){sm.click();await sl(500);set(q('StartPrice'),SP);set(q('BidOrBuyPrice'),SB?SB:'');}"
          "/*SHIP*/"
          "const fw=nb.d.match(/送料\\s*(無料|込)[^\\n]{0,20}/);if(fw)out.freeWord=fw[0];"
          "const g=n=>{const e=q(n);return e?e.value:''};"
          "return JSON.stringify({title:g('Title')===T,titleLen:T.length,status:g('istatus'),mode:(document.querySelector('[name=salesmode]:checked')||{}).value,start:g('StartPrice'),buynow:g('BidOrBuyPrice'),ymd:g('ClosingYMD'),hour:g('ClosingTime'),"
          "photos:[...document.querySelectorAll('[name^=ImageFullPath]')].filter(e=>e.value).length,category:g('category'),...out,dialog:!!document.querySelector('[role=dialog]')})})()"
          ) % (J(mid), J(title), J(st), J(sm), sp, sb, J(ymd), J(str(hour)))
    js = js.replace('/*SHIP*/', SHIPJS % J(list(SHIP[ship])) if ship else '')
    open(d + 'fill.js', 'w').write(js)
    json.dump({'id': mid, 'title': title, 'titleLen': len(title), 'mode': mode, 'p1': p1, 'p2': p2, 'ymd': ymd, 'hour': hour, 'photos': paths,
               'cat': m.get('cat'), 'status': st, 'brand': m.get('brand'), 'size': m.get('size'), 'categoryId': catid, 'ship': ship},
              open(d + 'plan.json', 'w'), ensure_ascii=False, indent=1)
    print(J({'title': title, 'len': len(title), 'mode': mode, 'start/buy': [sp, sb], 'end': '%s %d時台' % (ymd, hour), 'photos': paths,
             'mercariCat': ' > '.join(m.get('cat') or []), 'status': st, 'brand': m.get('brand'), 'size': m.get('size')}))
    if ship:
        w, _, h, z = SHIP[ship]
        print('送料 %s：確認画面で shipping=%s・配送は %s だけ%s' % (ship, w, h, '・itemsize=%s・itemweight=1' % z if z else '（itemsize は見なくてよい）'))
    print('--- 下の JavaScript を、写真・カテゴリ・配送を入れた後のヤフオク出品画面で1回動かす（%sfill.js にも保存）---' % d)
    print(js)


def cmd_done(mid, aid):
    done = load(D + 'done.json', {})
    done[mid] = {'aid': aid, 'at': datetime.now().strftime('%Y-%m-%d %H:%M')}
    os.makedirs(D, exist_ok=True)
    json.dump(done, open(D + 'done.json', 'w'), ensure_ascii=False, indent=1)
    lv = load(YD + 'live.json', {})
    if lv:
        lv['n'] = int(lv.get('n') or 0) + 1
        json.dump(lv, open(YD + 'live.json', 'w'))
        print('ヤフオクの出品中 %d点（あと %d点）' % (lv['n'], max(0, YLIMIT - lv['n'])))
    print('控えました（新規出品済み %d点）' % len(done))
    # 値下げ&出品アプリの「結果」で、出し終わった物から順に商品ページを開けるように知らせる（2026-12-28）。
    # 送れなくても出品と控えには影響しない。次の1点の時に、最近の分をまとめて送り直す
    try:
        from nesage_push import api
        recent = sorted(done.items(), key=lambda t: t[1].get('at', ''))[-60:]
        api('POST', {'action': 'yndone', 'done': {k: {'aid': v['aid'], 'at': v['at'].replace(' ', 'T') + ':59+09:00'} for k, v in recent}})
    except BaseException as e:  # noqa: BLE001
        print('アプリへの知らせは送れませんでした（出品はできています）:', str(e)[:80])
    from yahoo_relist import rest
    rest()  # 次の1点まで30秒前後あける（2027-01-01 ユーザー「重くならないように」）


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd and cmd != 'done':
        site_gate.require('yahoo')
    if cmd == 'list':
        cmd_list(dry='--dry' in sys.argv, send='--send' in sys.argv)
    elif cmd == 'check':
        cmd_check(sys.argv[2])
    elif cmd == 'readjs':
        print(READJS)
    elif cmd == 'prep':
        a = [x for x in sys.argv[2:] if not x.startswith('--ship=')]
        cmd_prep(*a[:8], **{'ship': x[7:] for x in sys.argv[2:] if x.startswith('--ship=')})
    elif cmd == 'done':
        cmd_done(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
