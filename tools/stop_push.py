#!/usr/bin/env python3
"""売れた物が、ほかのサイトにまだ出ている時の「出品停止の候補」を、値下げ&出品アプリへ送る
（2026-12-08 ユーザー「売れた商品が出たら、他の二つのフリマアプリから出品停止候補出して欲しい。値下げアプリに入れるといいかも」）。

  python3 stop_push.py            いちばん新しい棚卸しの結果（listings/audit_*.json）から候補を作って送る
  python3 stop_push.py --dry-run  送らずに、候補だけ表示する

元になるのは listings_audit.py の結果：
  ・売れたのに出品中（管理番号・題名が売上と合う）
  ・写真が売上と同じ出品
出品を止める・消すのはユーザー。このスクリプトは候補を見せるだけ（どのサイトにも書き込まない。売上管理アプリにも書き込まない）。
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

    sales_by_id = {}
    try:
        import cloud_get
        c = cloud_get.get_cloud(max_age=600)
        for s in c.get('sales') or []:
            s = s.get('data', s)
            sales_by_id[s.get('id')] = s
    except Exception as e:  # noqa: BLE001
        print('（売上の取引の状態は読めませんでした：%s）' % e, file=sys.stderr)

    out, seen = [], set()

    def add(L, basis, sale):
        site = SITE.get(L.get('platform'))
        lid = str(L.get('id') or '')
        if not site or not lid or (site, lid) in seen:
            return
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
        sale = ev[0] if ev else ({'title': inv.get('name'), 'saleDate': (inv.get('soldAt') or '')[:10]} if inv else None)
        add(a, 'mgmt' if a.get('basis') == '管理番号' else 'title', sale)
    for a in d.get('Aprime_photoMatch') or []:
        add(a, 'photo', a.get('sale'))

    for x in out:
        s = x['sale']
        print('- [%s] %s ¥%s ← 売れた：%s %s ¥%s（%s）' % (x['site'], x['title'][:40], '{:,}'.format(x['price']),
                                                       s.get('site', '?'), s.get('date', ''), '{:,}'.format(s.get('price') or 0), x['basis']))
    if dry:
        print('候補 %d点（送っていません。棚卸し %s）' % (len(out), at))
        return
    r = api({'action': 'stop', 'items': out, 'at': at})
    print('送りました：出品停止の候補 %d点（棚卸し %s）' % (r.get('n', 0), at))


if __name__ == '__main__':
    main()
