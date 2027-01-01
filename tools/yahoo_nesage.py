#!/usr/bin/env python3
"""ヤフオクの値下げ（値下げ&出品アプリの「値下げ」→「ヤフオク」。2026-12-19 ユーザー「ヤフオクの値下げ機能も欲しい。メルカリの値段と比較できるように」）。
お手本はラクマの値下げ（rakuma_nesage.py）。手順書：~/.claude/scheduled-tasks/mercari-nesage-poll/yahoo_nesage.md。

  python3 yahoo_nesage.py push         ヤフオクで今出品中の一覧（公開の出品者ページ）を読み、同じ物のメルカリの値段を横に付けて、アプリへ送る
  python3 yahoo_nesage.py push --dry   送らずに、点数と、メルカリの値段の付き方（1点ずつ）を見る
  python3 yahoo_nesage.py fill <オークションID> <新しい現在価格(定額は即決価格)> <新しい即決価格(なし・定額は0)> <予約の時の値段> <予約の時の即決価格> <auction|buynow>
      ヤフオクの「オークションの編集」画面で、値段の欄だけに入れる JavaScript を出す（何も押さない。Mac の手順 yahoo_nesage.md で使う）
  python3 yahoo_nesage.py look <オークションID>
      公開の商品ページを読み、今の値段・即決価格・入札数・終了日時を1行で出す（値下げできたかの確かめ。読むだけ）

一覧のもと：ヤフオク＝公開の出品者ページ（ログイン不要・読むだけ。yahoo_new.py の yahoo_live と同じ読み方）。管理番号は説明文から（yahoo_new/ylive_mgmt.json の控えを使い回す）。
メルカリの値段＝値下げ&出品アプリが持っているメルカリの出品一覧（?items=1。値下げの結果も重ねてある、いちばん新しい値段）。管理番号は listings/mercari_items.json と rakuma_list/mgmt_extra.json。
メルカリとの照らし方（迷う物は「不明」にする。間違った値段を出すより良い）：
  1) 管理番号が同じ（日付と仕入れ値まである番号）で、写真か題名も近い
  2) 管理番号の日付だけが同じで、写真がかなり近いか題名がかなり近い
  3) 管理番号が無い・合わない時は、1枚目の写真がほぼ同じで題名も重なる
  当てはまる物が2つ以上あって、1つに決められない時は「不明」。総丈・着丈・号数が食い違う物は別の物。
このスクリプトはヤフオクにも売上管理アプリにも書き込まない。合言葉はこのスクリプトの中だけで使う。
"""
import difflib
import hashlib
import html
import io
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import site_gate  # noqa: E402,F401  ヤフオク・ラクマ・メルカリは1ページずつ・間をあけて読む（読みすぎよけ 2027-01-01）
B = os.path.expanduser('~/Documents/nobushop_mail/')
D = B + 'yahoo_nesage/'
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15'}
YID = re.compile(r'^[a-z]?\d{8,12}$')


def load(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


def norm(t):
    return re.sub(r'[^0-9a-zぁ-んァ-ヶ一-龥]', '', unicodedata.normalize('NFKC', t or '').lower())


def nmg(m):
    return re.sub(r'^[Dd]', '', (m or '').strip().strip('-'))


# ---------- ヤフオクの出品中（公開の出品者ページ。読むだけ） ----------
def seller_items():
    import listings_audit as LA
    import yahoo_sold_watch as YW
    out, seen, b = [], set(), 1
    while True:
        nd = LA.next_data(YW.get(LA.YAHOO_SELLER + ('?fixed=0&b=%d&n=50&select=23&mode=3' % b if b > 1 else '')))
        lst = nd['props']['pageProps']['initialState']['search']['items']['listing']
        for it in lst['items']:
            if it.get('auctionId') and it['auctionId'] not in seen:
                seen.add(it['auctionId'])
                out.append(it)
        total = lst.get('totalResultsAvailable', 0)
        if len(lst['items']) < 50 or b + 50 > total:
            break
        b += 50
    return out, total


def mgmt_map(aids):
    """{オークションID: 管理番号}。控え（yahoo_new/ylive_mgmt.json・listings/yahoo_items.json）に無い物だけ商品ページの説明文を読む"""
    import listings_audit as LA
    import yahoo_sold_watch as YW
    cp = B + 'yahoo_new/ylive_mgmt.json'
    cache = load(cp, {})
    old = load(B + 'listings/yahoo_items.json', {}).get('items') or {}
    out, n = {}, 0
    for aid in aids:
        m = cache.get(aid) or (old.get(aid) or {}).get('mgmt')
        if m is None and n < 100:
            try:
                nd = LA.next_data(YW.get('https://auctions.yahoo.co.jp/jp/auction/' + aid))
                desc = nd['props']['pageProps']['initialState']['item']['detail']['item'].get('descriptionHtml', '')
                m = LA.extract_mgmt(html.unescape(re.sub(r'<[^>]+>', '\n', desc))) or ''
                n += 1
            except Exception:  # noqa: BLE001
                m = ''
        out[aid] = m or ''
        cache[aid] = out[aid]
    os.makedirs(os.path.dirname(cp), exist_ok=True)
    json.dump(cache, open(cp + '.tmp', 'w'), ensure_ascii=False)
    os.replace(cp + '.tmp', cp)
    return out


def yvec(url):
    """ヤフオクの1枚目の写真 → 24x24（控えのファイルを使い回す）"""
    from PIL import Image
    if not url:
        return None
    p = D + 'thumbs/' + hashlib.md5(url.encode()).hexdigest()[:16] + '.jpg'
    try:
        if not os.path.exists(p):
            os.makedirs(D + 'thumbs', exist_ok=True)
            b = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20).read()
            Image.open(io.BytesIO(b)).convert('RGB').save(p)
        return Image.open(p).convert('RGB').resize((24, 24))
    except Exception:  # noqa: BLE001
        return None


def pdist(a, b):
    from PIL import ImageChops, ImageStat
    if a is None or b is None:
        return 999
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


SPLIT = re.compile(r'[\s　◎○●★☆✨【】\[\]()（）/／・,、。!！?？~〜～|｜:：+＋&＆#＃"\'「」『』]+')


def cover(mtitle, ytitle):
    """メルカリの題名の言葉が、ヤフオクの題名にどれだけ入っているか（字数の割合 0〜1）。ヤフオクの題名は長く足してあるので、こちらで見る"""
    ny = norm(ytitle)
    toks = [norm(t) for t in SPLIT.split(unicodedata.normalize('NFKC', mtitle or ''))]
    toks = [t for t in toks if len(t) >= 2]
    tot = sum(len(t) for t in toks)
    return (sum(len(t) for t in toks if t in ny) / tot) if tot else 0.0


def mkey(m):
    """管理番号 → ('F', 仕入れ日, 仕入れ値)（日付と値段まである番号）／('D', 仕入れ日)（日付だけ）／None"""
    import listings_audit as LA
    p = LA.parse_mgmt(nmg(m)) if nmg(m) else None
    if not p or not p.get('pdate'):
        return None
    return ('F', p['pdate'], p['price']) if p['kind'] == 'full' and p.get('price') else ('D', p['pdate'])


def match_all(yitems, mitems, MG, verbose=False):
    """{オークションID: {'id':メルカリid,'price','title','how'} または {'how':'不明の理由'}}"""
    import rakuma_list as RL
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex:
        mv = dict(zip([x['id'] for x in mitems], ex.map(RL.thumb_vec, [x['id'] for x in mitems])))
        yv = dict(zip([y['id'] for y in yitems], ex.map(yvec, [y['thumb'] for y in yitems])))
    mk = {x['id']: mkey(MG.get(x['id'])) for x in mitems}
    out = {}
    for y in yitems:
        yk = mkey(y.get('mgmt'))
        cands = []
        for x in mitems:
            if RL.conflict(x['title'], y['title']):
                continue
            d = pdist(yv.get(y['id']), mv.get(x['id']))
            c = cover(x['title'], y['title'])
            k = mk.get(x['id'])
            how = ''
            if yk and k and yk[0] == 'F' and k == yk and (d < 25 or c >= 0.4):
                how = '管理番号が同じ'
            elif yk and k and yk[1] == k[1] and (d < 12 or (c >= 0.7 and d < 30)):
                how = '管理番号の日付が同じで、写真か題名が近い'
            elif d < 8 and c >= 0.3:
                how = '写真がほぼ同じ'
            elif c >= 0.9 and d < 20:
                how = '題名と写真が近い'
            if how:
                cands.append((d, -c, x, how))
        cands.sort(key=lambda t: (t[0], t[1]))
        if not cands:
            out[y['id']] = {'how': '同じ物がメルカリの出品中に見つかりません'}
        elif len(cands) == 1 or (cands[0][0] < 10 and cands[1][0] >= 20) or len({c[2]['price'] for c in cands}) == 1 and all(pdist(mv.get(c[2]['id']), mv.get(cands[0][2]['id'])) < 10 for c in cands):
            d, _, x, how = cands[0]
            out[y['id']] = {'id': x['id'], 'price': x['price'], 'title': x['title'], 'how': how, 'd': round(d, 1)}
        else:
            out[y['id']] = {'how': '似た物が%d点あり、1つに決められません' % len(cands), 'cands': [c[2]['id'] for c in cands[:4]]}
        if verbose:
            r = out[y['id']]
            print('  %s ¥%s %s → %s' % (y['id'], y['price'], y['title'][:28], ('メルカリ ¥%s %s（%s・写真差%s）' % (r['price'], r['title'][:22], r['how'], r['d'])) if r.get('id') else ('不明：' + r['how'])))
    return out


def build(verbose=False):
    raw, total = seller_items()
    items = []
    for it in raw:
        aid = it['auctionId']
        fixed = bool(it.get('isFixedPrice'))
        cur = int(it.get('price') or 0)
        buy = int(it.get('buyNowPrice') or 0)
        prev = int(it.get('lastInitPriceNoTax') or 0)
        init = int(it.get('initPriceNoTax') or 0)
        items.append({'id': aid, 'title': it.get('title') or '', 'mode': 'buynow' if fixed else 'auction',
                      'price': buy if fixed else cur, 'start': init if not fixed else buy, 'buy': 0 if fixed else buy,
                      'bids': int(it.get('bidCount') or 0), 'watch': int(it.get('watchCount') or 0),
                      'end': (it.get('endTime') or '')[:19], 'thumb': (it.get('imageUrl') or '').split('?')[0],
                      'prev': prev if prev and prev != init else 0})
    mg = mgmt_map([x['id'] for x in items])
    for x in items:
        x['mgmt'] = nmg(mg.get(x['id']))[:40]
    import rakuma_list as RL
    app = RL.api('GET', None, '?items=1')
    mitems = app.get('items') or []
    if len(mitems) < 50:
        sys.exit('ERROR メルカリの出品一覧が少なすぎます（%d点）。先に一覧を新しくする' % len(mitems))
    MG = RL.mercari_mgmt()
    M = match_all(items, mitems, MG, verbose=verbose)
    for x in items:
        r = M.get(x['id']) or {}
        if r.get('id'):
            x['mid'], x['mprice'], x['mhow'] = r['id'], int(r['price']), r['how']
        else:
            x['mhow'] = r.get('how', '不明')
    return items, total, app.get('at')


def cmd_push(dry):
    items, total, mat = build(verbose=dry)
    n_m = sum(1 for x in items if x.get('mid'))
    n_b = sum(1 for x in items if x['bids'])
    head = 'ヤフオク出品中 %d点（出品者ページの件数 %d）・入札あり %d点・メルカリの値段が付いた %d点・不明 %d点（メルカリの一覧 %s）' % (
        len(items), total, n_b, n_m, len(items) - n_m, mat)
    os.makedirs(D, exist_ok=True)
    json.dump({'at': datetime.now().strftime('%Y-%m-%d %H:%M'), 'items': items}, open(D + 'items.json', 'w'), ensure_ascii=False, indent=1)
    if len(items) != total:
        print('※ 出品者ページの件数（%d）と読めた点数（%d）が違います' % (total, len(items)))
    if dry:
        print(head)
        return
    # 値段の記録（値下げの前後を後で見られるように）。値段が変わった時だけ足す
    hp = D + 'price_hist.json'
    hist = load(hp, {})
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M')
    for x in items:
        hh = hist.setdefault(x['id'], [])
        if not hh or hh[-1][1] != x['price'] or hh[-1][2] != x['buy']:
            hh.append([stamp, x['price'], x['buy']])
    json.dump(hist, open(hp + '.tmp', 'w'), ensure_ascii=False)
    os.replace(hp + '.tmp', hp)
    import rakuma_list as RL
    r = RL.api('POST', {'action': 'yditems', 'items': items, 'total': total, 'mAt': mat or ''})
    print('送りました：' + head + '（アプリに %s点）' % r.get('n'))


# ヤフオクの「オークションの編集」（/sell/jp/show/updateauction?aID=…）で、値段の欄だけに入れる。何も押さない。
# 2026-12-19 に画面で確かめた形：オークション＝「現在価格」StartPrice と「即決価格」BidOrBuyPrice の2つ（即決なしの物は BidOrBuyPrice が空）。
# 定額＝欄は BidOrBuyPrice の1つだけ（見出しは「現在価格」）。salesmode は隠れた欄（auction／buynow）。「確認する」は input.Button--proceed。
FILL = r"""(()=>{const ID=%s,NP=%d,NB=%d,P0=%d,B0=%d,MODE=%s;
const f=document.forms.auction;const q=n=>f?f.querySelector('[name="'+n+'"]'):null;const v=n=>{const e=q(n);return e?e.value:null};
if(location.pathname!=='/sell/jp/show/updateauction'||!f)return JSON.stringify({error:'PAGE オークションの編集の画面ではありません（'+location.pathname+'）'});
if(v('aID')!==ID)return JSON.stringify({error:'ID 画面のオークションIDが予約と違います（'+v('aID')+'）'});
if(v('mode')!=='update')return JSON.stringify({error:'MODE 編集の画面ではありません（mode='+v('mode')+'）'});
const sm=v('salesmode');if(sm!==MODE)return JSON.stringify({error:'SALESMODE 出品の形が予約と違います（'+sm+'）'});
const sp=q('StartPrice'),bb=q('BidOrBuyPrice');const num=e=>e&&e.value!==''?Number(String(e.value).replace(/[^0-9]/g,'')):0;
const before={start:num(sp),buy:num(bb)};
if(MODE==='auction'){if(!sp||sp.offsetParent===null)return JSON.stringify({error:'FORM 現在価格の欄がありません',before});
 if(before.start!==P0)return JSON.stringify({error:'CHANGED 今の現在価格が予約の時と違います（今 '+before.start+'）',before});
 if(before.buy!==B0)return JSON.stringify({error:'CHANGED 今の即決価格が予約の時と違います（今 '+before.buy+'）',before});
 if(!(NP>=1000&&NP<=P0&&NP*2>=P0))return JSON.stringify({error:'PRICE 新しい現在価格がおかしいです',before});
 if(B0>0&&!(NB>NP&&NB<=B0&&NB*2>=B0))return JSON.stringify({error:'BUY 新しい即決価格がおかしいです（現在価格より高く・今以下）',before});
 if(B0===0&&NB!==0)return JSON.stringify({error:'BUY 即決価格の無い物に即決価格は付けません',before});
 if(NP===P0&&NB===B0)return JSON.stringify({error:'SAME 値段が今と同じです',before});
}else{if(sp&&sp.offsetParent!==null)return JSON.stringify({error:'FORM 定額のはずが現在価格の欄があります',before});
 if(!bb||bb.offsetParent===null)return JSON.stringify({error:'FORM 値段の欄がありません',before});
 if(before.buy!==P0)return JSON.stringify({error:'CHANGED 今の値段が予約の時と違います（今 '+before.buy+'）',before});
 if(!(NP>=300&&NP<P0&&NP*2>=P0))return JSON.stringify({error:'PRICE 新しい値段がおかしいです',before});}
const set=(el,x)=>{el.focus();Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,String(x));el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur();};
if(MODE==='auction'){set(sp,NP);if(B0>0)set(bb,NB);}else set(bb,NP);
const after={start:num(sp),buy:num(bb)};const btn=[...document.querySelectorAll('input.Button--proceed')].filter(e=>e.value==='確認する'&&e.offsetParent!==null);
return JSON.stringify({ok:(MODE==='auction'?(after.start===NP&&after.buy===(B0>0?NB:0)):after.buy===NP),title:(v('Title')||'').slice(0,40),before,after,closeEarly:v('CloseEarly'),confirmButtons:btn.length});})()"""


def cmd_look(aid):
    import listings_audit as LA
    import yahoo_sold_watch as YW
    try:
        nd = LA.next_data(YW.get('https://auctions.yahoo.co.jp/jp/auction/' + aid))
        it = nd['props']['pageProps']['initialState']['item']['detail']['item']
    except Exception as e:  # noqa: BLE001
        print(json.dumps({'error': '商品ページが読めません（%s）' % str(e)[:60]}, ensure_ascii=False))
        return
    # 2026-12-19 に商品ページで確かめた項目：price＝現在価格、bidorbuy＝即決価格（定額は price と同じ）、initPrice＝開始価格、
    # lastInitPrice＝値下げ前の開始価格（ヤフオクが「値下げ」として覚えている）、bids＝入札数、status＝open／closed
    keys = ('price', 'bidorbuy', 'initPrice', 'lastInitPrice', 'bids', 'endTime', 'status', 'isFleaMarket', 'title')
    out = {k: it.get(k) for k in keys if k in it}
    out['title'] = (out.get('title') or '')[:40]
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    c = sys.argv[1] if len(sys.argv) > 1 else ''
    if c:
        site_gate.require('yahoo')
    if c == 'push':
        cmd_push('--dry' in sys.argv)
    elif c == 'fill' and len(sys.argv) >= 8 and YID.match(sys.argv[2]) and all(a.isdigit() for a in sys.argv[3:7]) and sys.argv[7] in ('auction', 'buynow'):
        a = sys.argv
        print(FILL % (json.dumps(a[2]), int(a[3]), int(a[4]), int(a[5]), int(a[6]), json.dumps(a[7])))
    elif c == 'look' and len(sys.argv) > 2 and YID.match(sys.argv[2]):
        cmd_look(sys.argv[2])
    else:
        print(__doc__)
