#!/usr/bin/env python3
"""「やること」の時間が来たら iPhone へ知らせる見張り（2027-01-02）。値下げの見回り（nesage_queue.py claim）が起こす。
30秒おきに見て、70分で終わる（次の見回りがまた起こす）。動くのは1つだけ。

  python3 todo_watch.py --once   … 1回だけ見る
"""
import fcntl, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import todo
LOCK = os.path.expanduser('~/Documents/nobushop_mail/nesage/todo_watch.lock')


def once():
    g = todo.call(qs='?due=1')
    due = g.get('due') or []
    import nesage_push
    if g.get('brk'):   # 休憩の終わり。アプリが閉じている時のための通知（開いていれば、アプリが音楽を鳴らす）
        nesage_push.api('POST', {'action': 'note', 'title': '🎵 休憩おわり。はじめましょう', 'body': '押すと、次にやることが出ます', 'page': 'yaru'})
        r = nesage_push.send_all()
        if '送った 1' in r:
            todo.call({'action': 'told', 'brk': g['brk']})
        print(r, '休憩')
        if due:
            time.sleep(8)   # 1つ目の一言を読み終わってから
    if not due:
        return g.get('wait') or 0
    title = '⏰ ' + (due[0]['time'].lstrip('0') if due[0]['time'] >= '01' else due[0]['time']) + ' ' + due[0]['text'][:40]
    body = 'ほか%d件：' % (len(due) - 1) + '、'.join(x['text'][:20] for x in due[1:4]) if len(due) > 1 else '押すと、やることリストが開きます'
    nesage_push.api('POST', {'action': 'note', 'title': title, 'body': body, 'page': 'yaru'})
    r = nesage_push.send_all()
    if '送った 1' in r:
        todo.call({'action': 'told', 'ids': [x['id'] for x in due]})
    print(r, len(due))
    return g.get('wait') or 0


if __name__ == '__main__':
    if '--once' in sys.argv:
        once(); sys.exit()
    f = open(LOCK, 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit()
    end = time.time() + 70 * 60
    while time.time() < end:
        wait = 0
        try:
            wait = once()
        except Exception as e:  # noqa: BLE001  つながらない時は次の回で
            print('todo_watch:', e, file=sys.stderr)
        time.sleep(wait + 1 if 0 < wait < 30 else 30)   # 休憩の終わりが近い時は、ちょうどに見る
