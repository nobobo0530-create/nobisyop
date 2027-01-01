#!/usr/bin/env python3
"""ヤフオク・ラクマ・メルカリの「読みすぎ」よけの門（2027-01-01）。

なぜ：1/1 の朝、一覧の作り直しと点検が重なり、ヤフオクの商品ページを1〜2分で約200回読んだ。直後から商品ページが
「ご覧になろうとしているページは現在表示できません」（500）になり、ユーザーの Mac の画面でも開けなくなった（12/21 の朝も同じ）。
ユーザー「アカウント停止にはなりたくないから、変なことはしないで」「メルカリ、ラクマも気をつけた方いいかもね」。

決まり（import しただけで、urllib での読み込み全部に効く。写真のサーバーは対象外）
  1. 同じサイトは、いつでも1ページずつ。別々の作業が同時に動いても、順番待ちにする（同時に読まない）
  2. 1ページごとに間をあける（ヤフオク 3〜4.5秒・ラクマ 2〜3秒・メルカリ 5〜7秒）
  3. 403・429・5xx・999 が1回でも出たら、そのサイトは3時間休む。やり直さない（24時間以内にまた出たら12時間）
  4. 1時間に読む数の上限。超えたらその作業はそこで終わる
休み中は SiteHold（SystemExit の仲間）で作業ごと終わる。普通の except Exception では握りつぶされない。

  python3 site_gate.py status                       … 今の様子（サイトは見に行かない）
  python3 site_gate.py hold yahoo "2027-01-02 06:00" 理由   … その時刻まで休む
  python3 site_gate.py trip mercari 理由             … Chrome の画面でエラーや「アクセスが集中」を見た時。3時間休む
  python3 site_gate.py clear yahoo                  … 休みを終える
"""
import fcntl
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DIR = os.path.expanduser('~/Documents/nobushop_mail/site_gate/')
SITES = {
    'yahoo': {'name': 'ヤフオク', 'hosts': ('auctions.yahoo.co.jp',), 'gap': (3.0, 4.5), 'hour': 150},
    'rakuma': {'name': 'ラクマ', 'hosts': ('item.fril.jp', 'fril.jp', 'www.fril.jp'), 'gap': (2.0, 3.0), 'hour': 400},
    'mercari': {'name': 'メルカリ', 'hosts': ('jp.mercari.com', 'api.mercari.jp'), 'gap': (5.0, 7.0), 'hour': 60},
}
BAD = {403, 429, 999}


class SiteHold(SystemExit):
    """サイトが休み中（または今エラーが出て休みに入った）"""


def site_of(url):
    h = (urllib.parse.urlparse(url).hostname or '').lower()
    for k, v in SITES.items():
        if h in v['hosts'] or (k == 'yahoo' and h.endswith('.auctions.yahoo.co.jp')):
            return k
    return None


def _path(site):
    return DIR + site + '.json'


def _load(site):
    try:
        with open(_path(site)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(site, j):
    os.makedirs(DIR, exist_ok=True)
    tmp = _path(site) + '.%d.tmp' % os.getpid()
    with open(tmp, 'w') as f:
        json.dump(j, f, ensure_ascii=False)
    os.replace(tmp, _path(site))


def held(site):
    """休み中なら {'until','reason'}、そうでなければ None"""
    j = _load(site)
    return j if time.time() < (j.get('until') or 0) else None


def text(site):
    j = held(site)
    return '' if not j else '%sは %s まで休み中（%s）' % (SITES[site]['name'], time.strftime('%m/%d %H:%M', time.localtime(j['until'])), j.get('reason') or '')


def require(site):
    """作業の最初に呼ぶ。休み中なら何もせずに終わる"""
    if held(site):
        raise SiteHold('HOLD %s。サイトは見に行っていません。やり直し・別の方法での読み込み・通知はしないで、ここで終わってください' % text(site))


def hold(site, until, reason):
    j = _load(site)
    j['until'] = max(until, j.get('until') or 0)
    j['reason'] = reason
    _save(site, j)


def trip(site, reason):
    j = _load(site)
    again = time.time() - (j.get('tripAt') or 0) < 24 * 3600
    j['tripAt'] = time.time()
    _save(site, j)
    hold(site, time.time() + (12 if again else 3) * 3600, reason)


_real = urllib.request.urlopen


def _urlopen(url, *a, **k):
    u = url if isinstance(url, str) else url.full_url
    site = site_of(u)
    if not site:
        return _real(url, *a, **k)
    os.makedirs(DIR, exist_ok=True)
    with open(DIR + site + '.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)  # 同じサイトは1つずつ（別の作業とも重ならない）
        require(site)
        j = _load(site)
        now = time.time()
        log = [t for t in (j.get('log') or []) if now - t < 3600]
        if len(log) >= SITES[site]['hour']:
            raise SiteHold('HOLD %sは、この1時間に %d ページ読んだので、ここで止めます（続きは時間をあけて）' % (SITES[site]['name'], len(log)))
        wait = (log[-1] if log else 0) + random.uniform(*SITES[site]['gap']) - now
        if wait > 0:
            time.sleep(wait)
        code = None
        try:
            return _real(url, *a, **k)
        except urllib.error.HTTPError as e:
            code = e.code
            if code in BAD or 500 <= code < 600:
                trip(site, 'エラー %d が出たので自動で休み' % code)
                raise SiteHold('HOLD %sが %d を返したので、すぐやめました。%s' % (SITES[site]['name'], code, text(site)))
            raise
        finally:
            j = _load(site)  # trip の後の中身を読み直して、時刻だけ足す
            j['log'] = log + [time.time()]
            _save(site, j)


if not getattr(urllib.request, '_nb_gate', False):
    urllib.request.urlopen = _urlopen
    urllib.request._nb_gate = True


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a or a[0] == 'status':
        for s in SITES:
            n = len([t for t in (_load(s).get('log') or []) if time.time() - t < 3600])
            print(text(s) or '%sは読んでよい' % SITES[s]['name'], '／この1時間に %d ページ' % n)
    elif a[0] == 'hold':
        hold(a[1], time.mktime(time.strptime(a[2], '%Y-%m-%d %H:%M')), ' '.join(a[3:]))
        print(text(a[1]))
    elif a[0] == 'trip':
        trip(a[1], ' '.join(a[2:]))
        print(text(a[1]))
    elif a[0] == 'clear':
        j = _load(a[1]); j.pop('until', None); _save(a[1], j)
        print('OK', a[1])
    else:
        sys.exit(__doc__)
