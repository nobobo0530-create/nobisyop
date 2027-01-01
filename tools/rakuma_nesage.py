#!/usr/bin/env python3
"""ラクマの値下げ（値下げ&出品アプリの「値下げ」→「ラクマ」。2026-12-08 ユーザー「ラクマもメルカリと同様に、値下げする機能欲しい」）。

  python3 rakuma_nesage.py push         ラクマで今出品中の一覧（rakuma_snap/items.json の最新）をアプリへ送る
  python3 rakuma_nesage.py push --dry   送らずに点数だけ見る
  python3 rakuma_nesage.py fill <新しい値段>   ラクマの編集画面で値段の欄に入れる JavaScript を出す（Mac の手順 rakuma_nesage.md で使う）

一覧は rakuma_snapshot.py（朝晩チェックの棚卸しで動く）の結果を使う。先にそれを動かしておく。
first は「初めて一覧で見た日時」。記録は 2026-10-30 15:15 から始まったので、それより前から出ている物も 10/30 になる。
upd は商品ページの「○日前」（最後に更新した日。値下げ・編集で新しくなる）から出した日時（秒）。ut はその文字のまま。
（2026-12-08 ユーザー「出品した日じゃなくて、前回の更新した日が何日前かを記載して欲しい」。商品ページを1点ずつ読む。2027-01-01〜 控えを使い回し、1回60点まで）
このスクリプトはラクマにも売上管理アプリにも書き込まない。合言葉はこのスクリプトの中だけで使う。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_gate  # noqa: E402,F401  ヤフオク・ラクマ・メルカリは1ページずつ・間をあけて読む（読みすぎよけ 2027-01-01）
from datetime import datetime

B = os.path.expanduser('~/Documents/nobushop_mail/')
SNAP = B + 'rakuma_snap/items.json'
API = 'https://nobisyop.vercel.app/api/nesage'


def api(body):
    key = open(B + 'nesage/key.txt').read().strip()
    req = urllib.request.Request(API, method='POST', headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                                 data=json.dumps(body).encode())
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:  # noqa: BLE001
        sys.exit('ERROR %s' % e)


def ep(s):
    try:
        return int(datetime.strptime(s, '%Y-%m-%d %H:%M').timestamp())
    except Exception:  # noqa: BLE001
        return 0


UNIT = {'分': 60, '時間': 3600, '日': 86400, 'か月': 30 * 86400, 'ヶ月': 30 * 86400, 'ケ月': 30 * 86400, '年': 365 * 86400}
UPD_RE = re.compile(r'</svg>\s*(?:約\s*)?(\d+)\s*(分|時間|日|か月|ヶ月|ケ月|年)前\s*</div>')


def page_upd(h):
    """商品ページの「○日前」→ (日時の秒, 文字)。読めなければ (0, '')"""
    for k in range(2):
        try:
            req = urllib.request.Request('https://item.fril.jp/' + h, headers={'User-Agent': 'Mozilla/5.0'})
            s = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')
            m = UPD_RE.search(s)
            time.sleep(0.4)
            if not m:
                return 0, ''
            n, u = int(m.group(1)), m.group(2)
            # ラクマのウェブの「○日前」は四捨五入、ラクマのアプリは切り捨てらしい（12/8 ユーザーの画面3点：ウェブ10日＝アプリ9日、ウェブ4ヶ月＝アプリ3ヶ月、ウェブ5日＝アプリ5日）。
            # 正確な日時はページに無いので、ウェブの数のまま日時にし、アプリの画面で「4〜5日前」のように幅で見せる
            return int(time.time()) - n * UNIT[u], '%d%s前' % (n, u)
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return 0, ''


def ago(upd, now):
    """更新した日時（秒）→ ラクマのページと同じ形の「○日前」"""
    d = max(0, now - upd)
    for u, k in (('年', 365 * 86400), ('ヶ月', 30 * 86400), ('日', 86400), ('時間', 3600)):
        if d >= k:
            return '%d%s前' % (round(d / k), u)
    return '%d分前' % max(1, round(d / 60))


def cmd_push(dry):
    d = json.load(open(SNAP))
    last = max(v.get('lastSeen', '') for v in d.values())
    out = []
    for h, v in d.items():
        if v.get('lastSeen') != last or v.get('missing') or str(v.get('soldSeen')) in ('True', 'true', '1') or v.get('soldSeen') is True:
            continue
        try:
            price = int(str(v.get('price') or '0').replace(',', ''))
        except ValueError:
            continue
        img = v.get('imageUrl') or ''
        out.append({'id': h, 'title': (v.get('title') or '')[:120], 'price': price,
                    'thumb': img if img.startswith('https://') else '', 'first': ep(v.get('firstSeen') or ''),
                    'mgmt': (v.get('mgmtNo') or '')[:40]})
    if dry:
        print('ラクマ出品中 %d点（一覧 %s）' % (len(out), last))
        return
    # 更新日（「○日前」）は、値段が変わらなければ変わらない。1点ずつの控えを使い、読むのは「新しい物・値段が変わった物・30日たった物」だけ、1回60点まで
    # （2027-01-01 まで毎回 約580点の商品ページを全部読んでいた。読みすぎで止められないように直した）
    cp = B + 'rakuma_snap/upd_cache.json'
    try:
        cache = json.load(open(cp))
    except Exception:  # noqa: BLE001
        cache = {}
    now = int(time.time())
    need = [x for x in out if (cache.get(x['id']) or {}).get('price') != x['price'] or not cache[x['id']].get('upd') or now - (cache[x['id']].get('at') or 0) > 30 * 86400]
    need.sort(key=lambda x: (cache.get(x['id']) or {}).get('at') or 0)
    try:
        for x in need[:60]:
            u, t = page_upd(x['id'])
            if u:
                cache[x['id']] = {'price': x['price'], 'upd': u, 'at': now}
            else:
                cache.setdefault(x['id'], {})['at'] = now
    except site_gate.SiteHold as e:
        print(e)
    for x in out:
        x['upd'] = (cache.get(x['id']) or {}).get('upd') or 0
        x['ut'] = ago(x['upd'], now) if x['upd'] else ''
    live = {x['id'] for x in out}
    json.dump({k: v for k, v in cache.items() if k in live}, open(cp + '.tmp', 'w'))
    os.replace(cp + '.tmp', cp)
    print('商品ページを読んだ物 %d点（残り %d点は次の回）' % (min(60, len(need)), max(0, len(need) - 60)))
    print('更新日を読めた物 %d / %d点' % (sum(1 for x in out if x['upd']), len(out)))
    # 値段の記録（12/8 ラクマの新着順に上がる下げ幅を、前回の値段からの合計で調べるため）。値段が変わった時だけ足す
    hp = B + 'rakuma_snap/price_hist.json'
    try:
        hist = json.load(open(hp))
    except Exception:  # noqa: BLE001
        hist = {}
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M')
    for x in out:
        hh = hist.setdefault(x['id'], [])
        if not hh or hh[-1][1] != x['price']:
            hh.append([stamp, x['price'], x.get('ut', '')])
    json.dump(hist, open(hp + '.tmp', 'w'), ensure_ascii=False)
    os.replace(hp + '.tmp', hp)
    r = api({'action': 'ritems', 'items': out})
    print('送りました：ラクマ出品中 %d点（一覧 %s）' % (r.get('n', 0), last))


# ラクマの編集画面（React）で値段の欄に入れる。値段の欄は「販売価格」の近くの数字の入力欄
FILL = r"""(()=>{const v=%d;
const ins=[...document.querySelectorAll('input')].filter(i=>i.offsetParent&&/price/i.test((i.name||'')+(i.id||'')+(i.getAttribute('placeholder')||'')));
if(ins.length!==1)return JSON.stringify({error:'PRICE 値段の欄が見つかりません（'+ins.length+'個）'});
const i=ins[0],before=i.value;const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
set.call(i,String(v));i.dispatchEvent(new Event('input',{bubbles:true}));i.dispatchEvent(new Event('change',{bubbles:true}));i.blur();
return JSON.stringify({before:before,after:i.value,name:i.name||i.id});})()"""


if __name__ == '__main__':
    c = sys.argv[1] if len(sys.argv) > 1 else ''
    if c == 'push':
        cmd_push('--dry' in sys.argv)
    elif c == 'fill' and len(sys.argv) > 2 and sys.argv[2].isdigit():
        print(FILL % int(sys.argv[2]))
    else:
        print(__doc__)
