#!/usr/bin/env python3
"""「やること」アプリ（/nesage-yoyaku/yaru/）を Mac から読む・足す（2027-01-02）。

  python3 todo.py list                               … 残っている物
  python3 todo.py add 2027-01-02 10:00 "文" [rep]    … 1件足す（時間なしは -。rep は daily weekday weekly monthly）
  python3 todo.py done <id>                          … 済みにする
"""
import json, os, sys, urllib.request
API = 'https://nobisyop.vercel.app/api/todo'


def call(body=None, qs=''):
    key = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/key.txt')).read().strip()
    q = urllib.request.Request(API + qs, method='POST' if body else 'GET', headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                               data=json.dumps(body).encode() if body else None)
    return json.loads(urllib.request.urlopen(q, timeout=30).read())


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['add'] and len(a) >= 4:
        r = call({'action': 'add', 'items': [{'date': a[1], 'time': '' if a[2] == '-' else a[2], 'text': a[3], 'rep': a[4] if len(a) > 4 else ''}]})
    elif a[:1] == ['done'] and len(a) == 2:
        r = call({'action': 'done', 'id': a[1], 'done': True})
    elif a[:1] == ['list']:
        r = call()
    else:
        sys.exit(__doc__)
    for x in sorted((x for x in r['items'] if not x.get('doneAt')), key=lambda x: (x['date'], x['time'] or '99')):
        print(x['id'], x['date'], x['time'] or '--:--', x['rep'], x['text'])
