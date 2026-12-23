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
KEEP_SRC = os.path.expanduser('~/Documents/nobushop_mail/whitebg_src/')


def call(method, body=None, qs=''):
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def main():
    j = call('POST', {'action': 'wbclaim'}).get('job')
    if not j:
        print('NONE'); return
    run(j)


def run_ed(j):
    """できた下書きの写真をスマホへ返す（2026-12-23。スマホで明るさなどを直して、同じ下書きに入れ直すため）。
    写真は ~/Documents/nobushop_mail/shitagaki/<依頼id>/01.jpg … にある物をそのまま送る。1枚でも欠けたら failed（足りないまま入れ直すと下書きの写真が減るため）"""
    from concurrent.futures import ThreadPoolExecutor
    import re
    import threading
    wid, count, rid = j['id'], int(j['count']), str(j['ed'])
    lock, sent = threading.Lock(), [0]
    try:
        if not re.fullmatch(r'd[0-9a-z]{6,14}', rid):
            raise ValueError('依頼の番号が違います')
        fs = [os.path.expanduser('~/Documents/nobushop_mail/shitagaki/%s/%02d.jpg' % (rid, n)) for n in range(1, count + 1)]
        if not all(os.path.exists(f) and os.path.getsize(f) > 1000 for f in fs):
            raise ValueError('Mac にこの下書きの写真が残っていません')

        def send(n):
            data = base64.b64encode(open(fs[n - 1], 'rb').read()).decode()
            with lock:
                sent[0] += 1; k = sent[0]
            call('POST', {'action': 'wbresult', 'wid': wid, 'n': n, 'ok': 1, 'done': k, 'data': data})
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(send, range(1, count + 1)))
        call('POST', {'action': 'wbfinish', 'wid': wid, 'status': 'done', 'none': [], 'note': '%d枚を返しました' % count})
        print('ED %s %s %d枚' % (wid, rid, count))
    except Exception as e:  # noqa: BLE001
        try:
            call('POST', {'action': 'wbfinish', 'wid': wid, 'status': 'failed', 'note': str(e)[:150]})
        except Exception:
            pass
        print('ED ERROR %s' % e)


def run(j):
    if j.get('ed'):
        return run_ed(j)
    global T0
    # 2026-12-07：受け取り・送り返しは4枚ずつ同時に、白くするのは1回の起動でまとめて（前は1枚ずつ順番で遅かった）
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import time as _t; T0 = _t.time()
    wid, count = j['id'], int(j['count'])
    d = WORK + wid + '/'; os.makedirs(d, exist_ok=True)
    exe = whitebg.binary()
    src = lambda n: d + 'src_%02d.jpg' % n  # noqa: E731
    out = lambda n: d + 'out_%02d.jpg' % n  # noqa: E731
    got, none, lock, sent = 0, [], threading.Lock(), [0]
    try:
        def fetch(n):
            open(src(n), 'wb').write(base64.b64decode(call('GET', None, '?wbsrc=1&wid=%s&n=%d' % (wid, n))['data']))
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(fetch, range(1, count + 1)))
        args = [exe]
        for n in range(1, count + 1):
            args += [src(n), out(n)]
        r = subprocess.run(args, capture_output=True, text=True, timeout=60 + 20 * count)
        lines = (r.stdout or '').splitlines()

        def send(n):
            ok = n - 1 < len(lines) and lines[n - 1].startswith('OK') and os.path.exists(out(n))
            if ok:
                data = base64.b64encode(open(out(n), 'rb').read()).decode()
                with lock:
                    sent[0] += 1; k = sent[0]
                call('POST', {'action': 'wbresult', 'wid': wid, 'n': n, 'ok': 1, 'done': k, 'data': data})
            return ok
        with ThreadPoolExecutor(4) as ex:
            oks = list(ex.map(send, range(1, count + 1)))
        got = sum(oks)
        none = [n for n, ok in zip(range(1, count + 1), oks) if not ok]
        call('POST', {'action': 'wbfinish', 'wid': wid, 'status': 'done', 'none': none, 'note': '%d枚中 %d枚を白くしました' % (count, got)})
        print('WB %s %d/%d' % (wid, got, count))
        try:   # かかった時間の控え（2026-12-14。遅いと言われた時に、どこで待ったかを見るため。写真は残さない）
            import time as _t
            open(os.path.expanduser('~/Documents/nobushop_mail/whitebg_jobs.log'), 'a').write('%s %s %d枚 白くした%d枚 Mac側%.1f秒 %s\n' % (
                _t.strftime('%m/%d %H:%M:%S'), wid, count, got, _t.time() - T0, ' / '.join(lines)[:200]))
        except Exception:
            pass
    except Exception as e:  # noqa: BLE001
        try:
            call('POST', {'action': 'wbfinish', 'wid': wid, 'status': 'failed', 'note': ('白抜きの途中で止まりました：%s' % e)[:150]})
        except Exception:
            pass
        print('WB ERROR %s' % e)
    # 白抜き前の写真は、採寸の控えとして2日だけ残す（2026-12-24。スマホから採寸用の写真が届かず、サイズが空の下書きができたため。
    # shitagaki_queue.py photos が、採寸用が無い依頼の時に並べて見せる）。白くした方は残さない
    try:
        import shutil
        os.makedirs(KEEP_SRC, exist_ok=True)
        for f in os.listdir(KEEP_SRC):
            if _t.time() - os.path.getmtime(KEEP_SRC + f) > 2 * 86400:
                os.remove(KEEP_SRC + f)
        for n in range(1, count + 1):
            if os.path.exists(src(n)):
                shutil.move(src(n), KEEP_SRC + '%s_%02d.jpg' % (wid, n))
    except Exception as e:  # noqa: BLE001
        print('採寸の控えを残せませんでした: %s' % e)
    for f in os.listdir(d):
        try: os.remove(d + f)
        except OSError: pass
    try: os.rmdir(d)
    except OSError: pass


if __name__ == '__main__':
    main()
