#!/usr/bin/env python3
"""八村塁の試合の30分前に「きょう出るか」を調べて iPhone に知らせる、定期タスク（hachimura-game-check）用の道具（2026-12-18）。
ユーザー「試合日程のアラームの時に今日出るのかも調べて、通知で送って」。

試合の予定は Mac のカレンダー「職場」の「🏀八村塁 …」（ナゲッツ移籍後は「🏀八村塁 ナゲッツ …」）から読む。
カレンダーを直せば、知らせる時刻もそれに合わせて動く。

  python3 hachimura_watch.py now            … 今から100分以内に始まる試合（無ければ NONE）
  python3 hachimura_watch.py next           … 次に知らせる時刻（試合の30分前。今から3分より後の物）を fireAt の形で
  python3 hachimura_watch.py send 題 本文   … iPhone に通知（値下げ&出品アプリに届く。合言葉は中で読むだけ）
  python3 hachimura_watch.py due            … 「下書きの見回り」（10分おき）が毎回呼ぶ。5〜50分後に始まる、まだ知らせていない試合が
                                              あれば GAME で始まる1行（知らせた印も付ける）、無ければ NONE。カレンダーは6時間に1回だけ読む
（2026-12-18 変更：自分で次の予約を入れる形は、自動実行では予約の変更に許可が要って止まったため、
  10分おきに動いている見回りに相乗りする形にした）
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
CAL = '職場'
PREFIX = '🏀八村塁'

SCRIPT = '''with timeout of 90 seconds
tell application "Calendar"
set out to ""
set evs to (every event of calendar "%s" whose summary starts with "%s" and start date > ((current date) - 3 * hours) and start date < ((current date) + 40 * days))
repeat with e in evs
set d to start date of e
set out to out & (year of d) & "-" & ((month of d) as integer) & "-" & (day of d) & "-" & (hours of d) & "-" & (minutes of d) & "|" & (summary of e) & "|" & (location of e) & linefeed
end repeat
return out
end tell
end timeout''' % (CAL, PREFIX)


def games():
    subprocess.run(['open', '-g', '-a', 'Calendar'])
    out = ''
    for _ in range(3):
        r = subprocess.run(['osascript', '-e', SCRIPT], capture_output=True, text=True)
        if r.returncode == 0:
            out = r.stdout
            break
        time.sleep(5)
    else:
        sys.exit('カレンダーを読めませんでした: ' + r.stderr.strip()[:200])
    gs = []
    for line in out.splitlines():
        p = line.split('|')
        if len(p) < 2:
            continue
        y, mo, d, h, mi = (int(x) for x in p[0].split('-'))
        gs.append((datetime(y, mo, d, h, mi, tzinfo=JST), p[1].strip(), (p[2] if len(p) > 2 else '').strip()))
    return sorted(gs)


STATE = os.path.expanduser('~/Documents/nobushop_mail/hachimura')


def cached_games():
    os.makedirs(STATE, exist_ok=True)
    f = os.path.join(STATE, 'games.json')
    try:
        if time.time() - os.path.getmtime(f) < 6 * 3600:
            return [(datetime.fromisoformat(a), b, c) for a, b, c in json.load(open(f))]
    except Exception:
        pass
    gs = games()
    json.dump([(a.isoformat(), b, c) for a, b, c in gs], open(f, 'w'), ensure_ascii=False)
    return gs


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'now'
    now = datetime.now(JST)
    if cmd == 'now':
        hit = [g for g in games() if now - timedelta(minutes=10) <= g[0] <= now + timedelta(minutes=100)]
        if not hit:
            print('NONE')
            return
        st, title, loc = hit[0]
        print('試合: %s　日本時間 %d/%d %s 開始（あと%d分）　会場 %s' % (title.replace(PREFIX, '').strip(), st.month, st.day, st.strftime('%H:%M'),
                                                         max(0, int((st - now).total_seconds() // 60)), loc or '不明'))
    elif cmd == 'next':
        for st, title, _ in games():
            fire = st - timedelta(minutes=30)
            if fire > now + timedelta(minutes=3):
                print(fire.isoformat(timespec='seconds'))
                print('（次の試合: %s　%d/%d %s 開始）' % (title.replace(PREFIX, '').strip(), st.month, st.day, st.strftime('%H:%M')))
                return
        print('NONE（40日以内に試合の予定がありません）')
    elif cmd == 'due':
        sent_f = os.path.join(STATE, 'notified.json')
        try:
            sent = json.load(open(sent_f))
        except Exception:
            sent = []
        for st, title, loc in cached_games():
            key = st.isoformat()
            if now + timedelta(minutes=5) <= st <= now + timedelta(minutes=50) and key not in sent:
                sent.append(key)
                json.dump(sent[-100:], open(sent_f, 'w'))
                print('GAME 試合: %s　日本時間 %d/%d %s 開始（あと%d分）　会場 %s' % (title.replace(PREFIX, '').strip(), st.month, st.day,
                      st.strftime('%H:%M'), int((st - now).total_seconds() // 60), loc or '不明'))
                return
        print('NONE')
    elif cmd == 'send':
        title = sys.argv[2] if len(sys.argv) > 2 else '🏀八村塁'
        body = sys.argv[3] if len(sys.argv) > 3 else ''
        sys.path.insert(0, os.path.expanduser('~/.claude/hooks'))
        import phone_notify
        n = phone_notify.send(title, body)
        print('通知を送った', n)
    else:
        sys.exit('使い方: now / next / due / send 題 本文')


if __name__ == '__main__':
    main()
