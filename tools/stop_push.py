#!/usr/bin/env python3
"""売れた物が、ほかのサイトにまだ出ている時の「出品停止の候補」を、値下げ&出品アプリへ送る
（2026-12-08 ユーザー「売れた商品が出たら、他の二つのフリマアプリから出品停止候補出して欲しい。値下げアプリに入れるといいかも」）。

  python3 stop_push.py            いちばん新しい棚卸しの結果（listings/audit_*.json）から候補を作って送る
  python3 stop_push.py --dry-run  送らずに、候補だけ表示する

元になるのは listings_audit.py の結果：
  ・売れたのに出品中（管理番号・題名が売上と合う）
  ・写真が売上と同じ出品
出品を止める・消すのはユーザー。このスクリプトは候補を見せるだけ（どのサイトにも書き込まない。売上管理アプリにも書き込まない）。
写真を並べて別の物と確かめた候補は listings/stop_ignore.json に入れると、次から出ない。
合言葉はこのスクリプトの中だけで使う。
"""
import glob
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
B = os.path.expanduser('~/Documents/nobushop_mail/')
LDIR = B + 'listings/'
API = 'https://nobisyop.vercel.app/api/nesage'
SITE = {'メルカリ': 'mercari', 'ラクマ': 'rakuma', 'ヤフオク': 'yahoo', 'mercari': 'mercari', 'rakuma': 'rakuma', 'yahoo': 'yahoo'}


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


def thumb(site, lid):
    try:
        import photo_match as pm
        ph = pm.listing_photos(site, lid, 1)
        u = ph[0] if ph else ''
        if isinstance(u, tuple):
            u = u[0]
        return u if str(u).startswith('https://') else ''
    except Exception:  # noqa: BLE001
        return ''


def main():
    dry = '--dry-run' in sys.argv
    fs = sorted(glob.glob(LDIR + 'audit_*.json'), key=os.path.getmtime)
    if not fs:
        sys.exit('ERROR 棚卸しの結果がありません（listings_audit.py を先に動かす）')
    d = json.load(open(fs[-1]))
    at = d.get('generatedAt') or datetime.fromtimestamp(os.path.getmtime(fs[-1])).strftime('%Y-%m-%d %H:%M')

    sales_by_id, sales_by_inv, sold_self = {}, {}, set()
    try:
        import cloud_get
        c = cloud_get.get_cloud(max_age=600)
        for s in c.get('sales') or []:
            s = s.get('data', s)
            sales_by_id[s.get('id')] = s
            if s.get('inventoryId'):
                sales_by_inv.setdefault(s['inventoryId'], s)
            if s.get('platformId'):
                sold_self.add((SITE.get(s.get('platform'), ''), str(s['platformId'])))
    except Exception as e:  # noqa: BLE001
        print('（売上の取引の状態は読めませんでした：%s）' % e, file=sys.stderr)

    # 売れた出品そのものの管理番号（題名だけで当たった候補が、同じ型の別の物でないかを見る。12/8 にルイヴィトンのポーチで別の1点が混ざった）
    import listings_audit as la
    mer = {}
    try:
        mer = json.load(open(LDIR + 'mercari_items.json')).get('items') or {}
    except Exception:  # noqa: BLE001
        pass
    rk = {}
    try:
        rk = json.load(open(B + 'rakuma_snap/items.json'))
    except Exception:  # noqa: BLE001
        pass
    yh = {}
    try:
        yh = json.load(open(LDIR + 'yahoo_items.json')).get('items') or {}
    except Exception:  # noqa: BLE001
        pass

    def sold_mgmt(sale):
        full = sales_by_id.get(sale.get('saleId')) or {}
        pid, site = str(sale.get('platformId') or full.get('platformId') or ''), SITE.get(sale.get('platform') or full.get('platform'), '')
        m = full.get('listingMgmtNo') or ''
        if not m and site == 'mercari':
            m = (mer.get(pid) or {}).get('mgmt') or ''
        if not m and site == 'rakuma':
            m = next((v.get('mgmtNo') for v in rk.values() if pid and str(v.get('itemId') or '') == pid), '') or ''
        if not m and site == 'yahoo':
            m = (yh.get(pid) or {}).get('mgmt') or ''
        return la.parse_mgmt(m) if m else None

    def unit_cmp(a, b):
        """same：同じ物か分からない・同じ／diff：両方そろった番号が違う＝別の物／weak：番号の形が違う（別の物かもしれない）"""
        if not a or not b or a['kind'] == 'odd' or b['kind'] == 'odd':
            return 'same'
        if (a['kind'], a['pdate'], a['price']) == (b['kind'], b['pdate'], b['price']):
            return 'same'
        return 'diff' if a['kind'] == b['kind'] else 'weak'

    # 写真を並べて「別の物」と確かめた候補（listings/stop_ignore.json：{"rakuma:xxxx": "理由", ...}）。次からは出さない
    try:
        ignore = json.load(open(LDIR + 'stop_ignore.json'))
    except Exception:  # noqa: BLE001
        ignore = {}

    out, seen, dropped = [], set(), []

    def add(L, basis, sale):
        site = SITE.get(L.get('platform'))
        lid = str(L.get('id') or '')
        if not site or not lid or (site, lid) in seen:
            return
        if site + ':' + lid in ignore:
            return
        if (site, lid) in sold_self:
            return   # 売れた出品そのもの（一覧の控えが売れる前の物）
        if basis == 'title' and sale and sale.get('saleId'):
            u = unit_cmp(la.parse_mgmt(L.get('mgmt') or ''), sold_mgmt(sale))
            if u == 'diff':
                dropped.append(L.get('title') or '')
                return   # 題名は似ているが、管理番号が違う＝同じ型の別の物
            if u == 'weak':
                basis = 'weak'   # 二重売れを見落とさないよう出しておくが、「別の物かも」と書く
        seen.add((site, lid))
        sl = {}
        if sale:
            full = sales_by_id.get(sale.get('saleId')) or {}
            sl = {'site': SITE.get(sale.get('platform'), ''), 'date': sale.get('saleDate') or '',
                  'title': (sale.get('title') or full.get('productName') or '')[:120],
                  'price': int(sale.get('salePrice') or 0),
                  'thumb': full.get('photoUrl') if str(full.get('photoUrl') or '').startswith('https://') else '',
                  'open': 1 if full.get('mailStatus') == 'open' else 0}
        out.append({'id': site + ':' + lid, 'site': site, 'lid': lid, 'title': (L.get('title') or '')[:120],
                    'price': int(L.get('price') or 0), 'url': L.get('url') or '', 'thumb': thumb(site, lid),
                    'mgmt': L.get('mgmt') or '', 'basis': basis, 'sale': sl})

    for a in d.get('A_soldButListed') or []:
        ev = [e for e in a.get('evidence') or [] if e.get('saleId')]
        inv = next((e for e in a.get('evidence') or [] if e.get('type') == '在庫が売却済み'), None)
        if not ev and inv and sales_by_inv.get(inv.get('inventoryId')):
            f = sales_by_inv[inv['inventoryId']]
            ev = [{'saleId': f.get('id'), 'platform': f.get('platform'), 'saleDate': f.get('saleDate'), 'platformId': f.get('platformId'),
                   'title': f.get('mailTitle') or f.get('productName'), 'salePrice': f.get('salePrice')}]
        sale = ev[0] if ev else ({'title': inv.get('name'), 'saleDate': (inv.get('soldAt') or '')[:10]} if inv else None)
        add(a, 'mgmt' if a.get('basis') == '管理番号' else 'title', sale)
    for a in d.get('Aprime_photoMatch') or []:
        add(a, 'photo', a.get('sale'))

    for x in out:
        s = x['sale']
        print('- [%s] %s ¥%s ← 売れた：%s %s ¥%s（%s）' % (x['site'], x['title'][:40], '{:,}'.format(x['price']),
                                                       s.get('site', '?'), s.get('date', ''), '{:,}'.format(s.get('price') or 0), x['basis']))
    for t in dropped:
        print('（外した：題名は似ているが管理番号が違う）%s' % t[:40])
    if dry:
        print('候補 %d点（送っていません。棚卸し %s）' % (len(out), at))
        return
    r = api({'action': 'stop', 'items': out, 'at': at})
    print('送りました：出品停止の候補 %d点（棚卸し %s）' % (r.get('n', 0), at))


if __name__ == '__main__':
    main()
