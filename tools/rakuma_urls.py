#!/usr/bin/env python3
"""ラクマの「写真の番号 → 商品ページ」の対応表 public/rakuma_urls.json を作る（2026-12-22 ユーザー「売れた商品画面に飛ぶタブは作れない？」）。
ラクマの売上に残る番号は注文番号で、商品ページの番号ではない。売上の photoUrl（img.fril.jp/img/<番号>/）と、
rakuma_snapshot.py の控え（写真と商品ページの両方がある）をつないで引けるようにする。クラウドには書き込まない（読むだけ）。

  python3 tools/rakuma_urls.py          # 売上にある物だけ、まだ表に無い物のページを1回ずつ開いて確かめて足す（1.5秒おき）
新しい表は git に入れて公開すると、アプリに出る。開けない（404）ページは表に入れない（アプリは題名での検索に切り替わる）。
"""
import json, os, re, sys, time, urllib.request, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from cloud_get import get_cloud
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_gate  # noqa: E402,F401  ヤフオク・ラクマ・メルカリは1ページずつ・間をあけて読む（読みすぎよけ 2027-01-01）
SNAP = os.path.expanduser('~/Documents/nobushop_mail/rakuma_snap/items.json')
OUT = os.path.join(HERE, '..', 'public', 'rakuma_urls.json')
DEAD = os.path.expanduser('~/Documents/nobushop_mail/rakuma_snap/urls_dead.json')
IMG = re.compile(r'img\.fril\.jp/img/(\d+)/')


def load(p):
    return json.load(open(p)) if os.path.exists(p) else {}


def main():
    m, snap, dead = load(OUT), {}, load(DEAD)
    for v in json.load(open(SNAP)).values():
        g = IMG.search(json.dumps(v))
        if g and re.fullmatch(r'[0-9a-f]{32}', v.get('hash') or ''):
            snap[g.group(1)] = v['hash']
    want = set()
    for s in get_cloud(max_age=86400)['sales']:
        g = IMG.search(s.get('photoUrl') or '')
        if g and 'ラクマ' in (s.get('platform') or ''):
            want.add(g.group(1))
    todo = [i for i in sorted(want) if i in snap and i not in m and i not in dead]
    bad = 0
    for n, i in enumerate(todo):
        try:
            r = urllib.request.urlopen(urllib.request.Request('https://item.fril.jp/' + snap[i], headers={'User-Agent': 'Mozilla/5.0'}), timeout=25)
            h = r.read().decode('utf8', 'ignore'); bad = 0
            if '/img/%s/' % i in h:
                m[i] = snap[i]
            else:
                dead[i] = 'photo'
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                dead[i] = e.code; bad = 0
            else:
                bad += 1
        except Exception:
            bad += 1
        if bad >= 3:
            print('続けて読めないので止めました'); break
        time.sleep(1.5)
    json.dump(m, open(OUT, 'w'), separators=(',', ':'), sort_keys=True)
    json.dump(dead, open(DEAD, 'w'))
    print('ラクマの売上（写真あり）%d件：商品ページが引ける %d件・開けない %d件・控えに無い %d件' % (len(want), len(want & set(m)), len(want & set(dead)), len([i for i in want if i not in snap])))


main()
