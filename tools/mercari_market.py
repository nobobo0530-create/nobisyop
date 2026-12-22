#!/usr/bin/env python3
"""メルカリの出品中の物に「相場」を付けて、値下げ&出品アプリの再出品タブへ送る道具
（2026-12-11 ユーザー「相場から見て安くなっているものも、再出品候補に出して。メルカリで」）。

  python3 mercari_market.py            相場を出して、予約アプリへ送る
  python3 mercari_market.py --dry-run  送らずに、「相場より安い」に入る物だけ表示する

相場の出し方：
  - 比べる相手は、この店で今までに売れた物（売上の題名。メルカリとラクマ。ヤフオク・まとめ売りは除く）。
  - 同じ「種類」の物だけと比べる。毛皮は 毛皮の種類（ミンク・フォックス…）×形（ロング・ミドル・ショート・ベスト・ストール）、
    それ以外は ブランド×形（トート・ショルダー・長財布…）。「○○襟×△△」は本体の△△で見る。2種の毛皮の組み合わせは比べない。
  - その中から題名が近い順に最大8点（近さ0.3未満は使わない）。3点に満たなければ相場は付けない。
  - 送るのは、その8点の売れた値段の真ん中（m）と、低め（lo＝下から4分の1）と、点数（n）。
  - アプリは、今の値段が lo より下で、かつ m の7割以下の物を「相場より安い」に出す（今の値段で毎回判断する）。
  - 題名に「訳あり・ジャンク・難あり・千切れ・破れ」がある物は、安いのに理由があるので相場を付けない。

決まり：読むのは売上（クラウドの控え）と予約アプリの出品一覧だけ。売上管理アプリには書き込まない。
"""
import json
import os
import re
import statistics
import sys
import difflib
import unicodedata
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
B = os.path.expanduser('~/Documents/nobushop_mail/')
API = 'https://nobisyop.vercel.app/api/nesage'

BRANDS = [
    ('louisvuitton', r'ルイヴィトン|ルイ ヴィトン|ヴィトン|LOUIS ?VUITTON|\bLV\b'), ('chanel', r'シャネル|CHANEL'),
    ('hermes', r'エルメス|HERMES'), ('gucci', r'グッチ|GUCCI'), ('prada', r'プラダ|PRADA'), ('fendi', r'フェンディ|FENDI'),
    ('burberry', r'バーバリー|BURBERRY|Burberry'), ('coach', r'コーチ|COACH|Coach'), ('celine', r'セリーヌ|CELINE|Celine'),
    ('dior', r'ディオール|Dior|DIOR'), ('ysl', r'サンローラン|SAINT ?LAURENT|YSL|イヴ'), ('bottega', r'ボッテガ|BOTTEGA'),
    ('loewe', r'ロエベ|LOEWE'), ('cartier', r'カルティエ|Cartier|CARTIER'), ('mcm', r'\bMCM\b'), ('vivienne', r'ヴィヴィアン|Vivienne'),
    ('ferragamo', r'フェラガモ|Ferragamo'), ('givenchy', r'ジバンシ|GIVENCHY'), ('balenciaga', r'バレンシアガ|BALENCIAGA'),
    ('miumiu', r'ミュウミュウ|MIU ?MIU'), ('cdg', r'ギャルソン|COMME'), ('margiela', r'マルジェラ|MARGIELA|MM6'),
    ('versace', r'ヴェルサーチ|VERSACE'), ('chloe', r'クロエ|Chloe|CHLOE'), ('tory', r'トリーバーチ|TORY'),
]
FUR = [  # 上から先に当てる
    ('sable', r'セーブル|SABLE'), ('chinchilla', r'チンチラ'), ('lynx', r'リンクス'), ('skunk', r'スカンク'),
    ('fox', r'フォックス|FOX'), ('rabbit', r'ラビット|レッキス|REX'), ('weasel', r'ウィーゼル|イタチ'),
    ('racoon', r'ラクーン|タヌキ'), ('persian', r'ペルシャ|カラクール|アストラカン'), ('nutria', r'ヌートリア'), ('mink', r'ミンク|MINK'),
]
FURKIND = [('vest', r'ベスト|ジレ'), ('stole', r'ストール|ショール|マフラー|ティペット|襟巻|ケープ|ポンチョ'), ('hat', r'帽子|ハット'),
           ('bagfur', r'バッグ')]
KIND = [('wallet_l', r'長財布'), ('wallet', r'財布|ウォレット|コインケース|カードケース|キーケース'),
        ('backpack', r'リュック|バックパック'), ('boston', r'ボストン|スピーディ'), ('clutch', r'クラッチ|セカンドバッグ'),
        ('pouch', r'ポーチ|バニティ'), ('tote', r'トート'), ('shoulder', r'ショルダー|ポシェット'), ('hand', r'ハンドバッグ|バッグ'),
        ('coat', r'コート|ダウン'), ('jacket', r'ジャケット|ブルゾン|ジャンパー|スカジャン|ライダース'), ('knit', r'ニット|セーター|カーディガン'),
        ('shirt', r'シャツ|ブラウス'), ('onepiece', r'ワンピース|ドレス'), ('case', r'ケース')]
FLAW = r'訳あり|ジャンク|難あり|千切れ|破れ|ダメージ大'


def nf(t):
    return unicodedata.normalize('NFKC', t or '')


def norm(t):
    return re.sub(r'[^0-9a-zぁ-んァ-ヶ一-龥]', '', nf(t).lower())


def kind_key(t):
    t = nf(t)
    if re.search(r'まとめ|\d点', t):
        return None
    body = re.sub(r'^.*?襟[×xX]', '', t) if re.search(r'襟[×xX]', t) else t   # 「○○襟×△△」は本体の△△で見る
    body = re.sub(r'\S*襟(付き)?', '', body)
    if re.search(r'ムートン', body):
        fur = 'mouton'
    else:
        hits = [k for k, r in FUR if re.search(r, body, re.I)]
        if len(hits) >= 2 and '×' in body:
            return None   # 2種の毛皮の組み合わせは、比べる相手がいない
        fur = hits[0] if hits else None
    if fur and re.search(r'ファー|毛皮|コート|ジャケット|ベスト|ストール|ミンク|フォックス|セーブル', t):
        fk = next((k for k, r in FURKIND if re.search(r, t)), None)
        if not fk:
            m = re.search(r'[総着]丈\s*(\d{2,3})', t)
            L = int(m.group(1)) if m else None
            if L:
                fk = 'long' if L >= 90 else ('short' if L < 70 else 'mid')
            else:
                fk = 'long' if re.search(r'(?<!セミ)ロング', t) else ('short' if re.search(r'ジャケット|ショート', t) else 'mid')
        return ('fur', fur, fk)
    br = next((k for k, r in BRANDS if re.search(r, t)), None)
    kd = next((k for k, r in KIND if re.search(r, t)), None)
    return ('brand', br, kd) if br and kd else None


def market(items, sales):
    pool = {}
    for s in sales:
        if s['pl'] == 'ヤフオク' or not s['p']:
            continue
        k = kind_key(s['t'])
        if k:
            pool.setdefault(k, []).append(s)
    out = {}
    for x in items:
        if re.search(FLAW, nf(x.get('title'))):
            continue
        k = kind_key(x.get('title'))
        if not k or k not in pool:
            continue
        nt = norm(x['title'])
        sc = sorted(((difflib.SequenceMatcher(None, nt, norm(s['t'])).ratio(), s) for s in pool[k]), key=lambda o: -o[0])
        cs = [s for r, s in sc if r >= 0.3][:8]
        if len(cs) < 3:
            continue
        ps = sorted(c['p'] for c in cs)
        out[x['id']] = {'m': int(statistics.median(ps)), 'lo': int(ps[len(ps) // 4]), 'n': len(ps),
                        'ex': [[c['p'], c['pl'], c['t'][:40]] for c in cs[:3]]}
    return out


def cheap(x, mk):
    return mk and x.get('price', 0) < mk['lo'] and x.get('price', 0) <= mk['m'] * 0.7


def main():
    dry = '--dry-run' in sys.argv
    key = open(B + 'nesage/key.txt').read().strip()
    r = urllib.request.Request(API + '?items=1', headers={'x-nesage-key': key})
    items = json.loads(urllib.request.urlopen(r, timeout=60).read()).get('items') or []
    if not items:
        sys.exit('ERROR 出品一覧が読めませんでした')
    import cloud_get
    c = cloud_get.get_cloud(max_age=600)
    sales = []
    for s in cloud_get.recent_only(c.get('sales')):
        t = s.get('mailTitle') or s.get('productName')
        if t and s.get('salePrice'):
            sales.append({'t': t, 'p': int(s['salePrice']), 'pl': s.get('platform') or ''})
    mk = market(items, sales)
    hits = sorted((x for x in items if cheap(x, mk.get(x['id']))), key=lambda x: x['price'] / mk[x['id']]['m'])
    if dry:
        for x in hits:
            m = mk[x['id']]
            print('%3d%%  今 %6d  相場 %6d（低め %6d・%d点）  %s' % (x['price'] * 100 / m['m'], x['price'], m['m'], m['lo'], m['n'], x['title'][:40]))
        print('相場を付けた %d点 / 出品 %d点。相場より安い %d点（送っていません）' % (len(mk), len(items), len(hits)))
        return
    send = {k: {kk: v[kk] for kk in ('m', 'lo', 'n')} for k, v in mk.items()}
    req = urllib.request.Request(API, method='POST', headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                                 data=json.dumps({'action': 'mrextra', 'market': send}).encode())
    res = json.loads(urllib.request.urlopen(req, timeout=60).read())
    json.dump({'at': c.get('_at'), 'market': mk}, open(B + 'listings/market_last.json', 'w'), ensure_ascii=False, indent=0)
    print('送りました：相場を付けた %d点（相場より安い %d点）' % (res.get('market', 0), len(hits)))


if __name__ == '__main__':
    main()
