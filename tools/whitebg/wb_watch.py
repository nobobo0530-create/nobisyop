#!/usr/bin/env python3
"""白抜きの早い見張り（2026-12-07）。スマホの「メルカリ写真」アプリで写真を入れたり選んだりしている間（最後の操作から15分）だけ、
3秒おきに依頼を見て、来たらすぐ白くして返す。Claude は通らない。使っていない時は自分で終わる（Vercel の無料枠を使いすぎないため）。

値下げの見張り（nesage_queue.py claim）が「アプリが使われている」か「依頼が待っている」のを見つけた時に、裏で1つだけ起こす。
Claude が値下げや出品で手がふさがっている間も、これは動き続ける（前は Mac が別の仕事中だと数分待たせた）。

  python3 wb_watch.py        （ふつうは nesage_queue.py が起こす。2つ目は起動してもすぐ終わる）
"""
import fcntl
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wb_job  # noqa: E402

LOCK = os.path.expanduser('~/Documents/nobushop_mail/whitebg_jobs.lock')
FAST = 3          # アプリが使われている間に見に行く間隔（秒）
IDLE_EXIT = 90    # アプリが使われなくなってから、この秒数で終わる
MAX_LIFE = 3 * 3600


def main():
    f = open(LOCK, 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('ALREADY'); return
    t0 = last_hot = time.time()
    while time.time() - t0 < MAX_LIFE:
        try:
            g = wb_job.call('GET', None, '?wbq=1')
        except BaseException:  # noqa: BLE001  通信の失敗（sys.exit も含む）は少し待ってやり直す
            time.sleep(10); continue
        if g.get('wbHot') or g.get('wbWaiting'):
            last_hot = time.time()
        for _ in range(min(5, int(g.get('wbWaiting') or 0))):
            try:
                j = wb_job.call('POST', {'action': 'wbclaim'}).get('job')
            except BaseException:  # noqa: BLE001
                break
            if not j:
                break
            wb_job.run(j)
        if time.time() - last_hot > IDLE_EXIT:
            break
        time.sleep(FAST)
    print('END')


if __name__ == '__main__':
    main()
