#!/usr/bin/env python3
"""スマホの「メルカリ写真」アプリで選んだ写真の背景を白くする依頼を、Mac が受けて返す（2026-12-07）。
値下げの見張り（nesage_queue.py claim）が、待っている間に自分で呼ぶ。Claude は通らない（写真を Mac の Vision で白くして返すだけ）。
ユーザーが選んだ写真なので、寄りの写真かどうかの判定はしない（全部白くする。主役が見つからない写真は「できなかった」と返す）。
  python3 wb_job.py        依頼があれば1件やる（無ければ NONE）
"""
import base64, json, os, subprocess, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import whitebg

API = 'https://nobisyop.vercel.app/api/shitagaki'
KEY = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/key.txt')).read().strip()
WORK = os.path.expanduser('~/Documents/nobushop_mail/whitebg_jobs/')


def call(method, body=None, qs=''):
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def main():
    j = call('POST', {'action': 'wbclaim'}).get('job')
    if not j:
        print('NONE'); return
    wid, count = j['id'], int(j['count'])
    d = WORK + wid + '/'; os.makedirs(d, exist_ok=True)
    exe = whitebg.binary()
    got = 0
    try:
        for n in range(1, count + 1):
            src, out = d + 'src_%02d.jpg' % n, d + 'out_%02d.jpg' % n
            open(src, 'wb').write(base64.b64decode(call('GET', None, '?wbsrc=1&wid=%s&n=%d' % (wid, n))['data']))
            r = subprocess.run([exe, src, out], capture_output=True, text=True, timeout=120)
            if r.stdout.startswith('OK') and os.path.exists(out):
                call('POST', {'action': 'wbresult', 'wid': wid, 'n': n, 'ok': 1, 'data': base64.b64encode(open(out, 'rb').read()).decode()})
                got += 1
            else:
                call('POST', {'action': 'wbresult', 'wid': wid, 'n': n, 'ok': 0})
        call('POST', {'action': 'wbfinish', 'wid': wid, 'status': 'done', 'note': '%d枚中 %d枚を白くしました' % (count, got)})
        print('WB %s %d/%d' % (wid, got, count))
    except Exception as e:  # noqa: BLE001
        try:
            call('POST', {'action': 'wbfinish', 'wid': wid, 'status': 'failed', 'note': ('白抜きの途中で止まりました：%s' % e)[:150]})
        except Exception:
            pass
        print('WB ERROR %s' % e)
    # 写真は Mac にも残さない（スマホで見比べて使う。元はスマホにある）
    for f in os.listdir(d):
        try: os.remove(d + f)
        except OSError: pass
    try: os.rmdir(d)
    except OSError: pass


if __name__ == '__main__':
    main()
