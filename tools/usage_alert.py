"""Claude の使用量が 50%・70%・90% を超えたら iPhone へ通知する（2026-12-30 ユーザー「使いすぎてからじゃ遅い」「50％でも知りたい」）。

nesage_queue.py usage（Mac の見回りが10分おきに動かす）から呼ばれる。単体では使わない。
- 同じ枠（5時間・1週間）で、同じ段階の通知は1回だけ。枠が戻ったら（戻る時刻が変わったら）また最初から。
- 一度に2段階超えた時は、上の段階だけ知らせる。
- 通知を送れなかった時は控えを書かないので、次の見回りでもう一度送る。
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone

LEVELS = (50, 70, 90)
STATE = os.path.expanduser('~/Documents/nobushop_mail/nesage/usage_alert.json')
JST = timezone(timedelta(hours=9))


def _time(iso):
    try:
        return datetime.fromisoformat(str(iso).replace('Z', '+00:00'))
    except ValueError:
        return None


def _same_window(a, b):
    # 戻る時刻は読むたびに1秒ほどずれることがある
    a, b = _time(a), _time(b)
    return bool(a and b) and abs((a - b).total_seconds()) < 600


def _name(label):
    if '5-hour' in label:
        return '5時間の枠'
    return '1週間の枠' if 'all' in label else '1週間の枠（%s）' % label.split('·')[-1].strip()


def _when(iso):
    t = _time(iso)
    if not t:
        return ''
    t = (t + timedelta(seconds=30)).astimezone(JST)
    return '%d/%d(%s) %d:%02d に戻ります' % (t.month, t.day, '月火水木金土日'[t.weekday()], t.hour, t.minute)


def check(windows, send, path=STATE):
    """windows: [{'label','pct','resetsAt'}]。send(title, body) は送れた件数の文を返す。戻り値は送った題（送らなければ None）"""
    try:
        old = json.load(open(path))
    except (OSError, ValueError):
        old = {}
    new, hits = dict(old), []
    for w in windows:
        lab, pct, reset = w['label'], float(w['pct']), w.get('resetsAt') or ''
        prev = old.get(lab) or {}
        done = prev.get('level', 0) if _same_window(prev.get('resetsAt'), reset) else 0
        level = max([x for x in LEVELS if pct >= x], default=0)
        new[lab] = {'resetsAt': reset, 'level': max(done, level)}
        if level > done:
            hits.append((pct, _name(lab), _when(reset)))
    title = None
    if hits:
        hits.sort(reverse=True)
        title = 'Claude の使用量：%sが %d%%' % (hits[0][1], round(hits[0][0]))
        body = '／'.join('%s %d%%（%s）' % (n, round(p), t) for p, n, t in hits)
        if not re.search(r'送った [1-9]', str(send(title, body))):
            return None
    with open(path + '.tmp', 'w') as f:
        json.dump(new, f, ensure_ascii=False, indent=1)
    os.replace(path + '.tmp', path)
    return title
