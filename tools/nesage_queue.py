#!/usr/bin/env python3
"""値下げ予約アプリ（/nesage-yoyaku/）の予約を Mac から扱う。売上管理アプリのデータには触らない。

  python3 nesage_queue.py claim
      時間が来た「待ち」の予約があれば「実行中」にして JSON を1行出す（{"id":..,"count":..,"at":..}）。
      選んだ商品の予約なら "mode":"pick","items":[{"id","title","price"}] も付く。
      コメントだけの予約なら "kind":"comment" が付く（値下げはしない）。
      予約が無く、アプリから「一覧を新しくする」が押されていれば REFRESH と出す。無ければ NONE。どちらでも「Mac が見に来た時刻」が記録される。
  python3 nesage_queue.py finish <予約id> <結果のJSONファイル>
      結果ファイル: {"status":"done"|"failed","note":"...","results":[{"title","before","after","comment":true,"top":false}]}
  python3 nesage_queue.py items <一覧のJSONファイル>
      Chrome で読んだ出品一覧を予約アプリへ送る（選んで値下げする時の候補になる）。
  python3 nesage_queue.py show
      予約の一覧を見る（読むだけ）。

合言葉は ~/Documents/nobushop_mail/nesage/key.txt（リポジトリには入れない）。
"""
import json, os, sys, urllib.request

API = 'https://nobisyop.vercel.app/api/nesage'
KEY = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/key.txt')).read().strip()


def call(method, body=None):
    req = urllib.request.Request(API, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=40).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:
        sys.exit('ERROR %s' % e)


cmd = sys.argv[1] if len(sys.argv) > 1 else 'show'
if cmd == 'claim':
    r = call('POST', {'action': 'claim'})
    x = r.get('reservation')
    if x:
        out = {'id': x['id'], 'count': x['count'], 'at': x['at']}
        if 'comment' in x:
            out['comment'] = x['comment']  # 空文字＝コメントをつけない。{値段} を新しい値段（3桁区切り）に置き換える
        if x.get('kind') == 'comment':
            out['kind'] = 'comment'  # 値下げはしない。コメントだけ書く
        if x.get('items'):
            out['mode'] = 'pick'; out['items'] = x['items']
        print(json.dumps(out, ensure_ascii=False))
    elif r.get('running'):
        print('NONE（実行中の予約があります: %s）' % r['running']['id'])
    elif r.get('refresh'):
        print('REFRESH')
    else:
        print('NONE')
elif cmd == 'finish':
    rid, path = sys.argv[2], sys.argv[3]
    b = json.load(open(path))
    r = call('POST', {'action': 'finish', 'id': rid, 'status': b.get('status', 'done'), 'note': b.get('note', ''), 'results': b.get('results', [])})
    print('OK' if r.get('ok') else r)
elif cmd == 'items':
    # 出品一覧を予約アプリへ送る。ファイル: [{"id","title","price","updated","created","thumb","tag"}]
    r = call('POST', {'action': 'items', 'items': json.load(open(sys.argv[2]))})
    print('OK', r.get('n')) if r.get('ok') else print(r)
else:
    r = call('GET')
    print('Mac が最後に見た時刻:', r.get('macSeenAt'))
    for x in r.get('reservations', []):
        print(x['id'], x['at'], x['count'], '点', x['status'], len(x.get('results') or []), x.get('note', ''))
