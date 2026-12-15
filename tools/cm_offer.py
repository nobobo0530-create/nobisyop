#!/usr/bin/env python3
"""メルカリのコメントの返事案と、希望額（値下げ依頼）の期限の知らせ（2026-12-15 ユーザー要望。試し）。

ユーザー「コメントが来たら内容を考えて、返事用の内容を考える機能が欲しい。1時間以内くらいでできればいい」
     「希望額が来たら、期限の残り1時間になったら通知欲しい。時間ギリギリまで他サイトで売れるかも含めて悩みたい」
     「勝手に実行はしないで。コメント勝手に送ったり、希望額のやつOKにしたりはしないで」
→ メルカリには読むだけ。返事を書く・希望額の「売る／売らない」を押すのはユーザー。Mac は返事の案を値下げ&出品アプリに出し、通知するだけ。

  python3 cm_offer.py due            … 前に見てから60分たっていれば CMCHECK と出す（nesage_queue.py claim が使う）
  python3 cm_offer.py js notif|item|offer … Chrome で動かす読むだけの JavaScript を出す（手順は scheduled-tasks/mercari-nesage-poll/comments.md）
  python3 cm_offer.py seen           … もうアプリに入っているコメント・希望額の id（同じ物の返事案を作り直さないため）
  python3 cm_offer.py push <file>    … {"comments":[…],"offers":[…]} をアプリへ入れる。新しいコメントがあればスマホに1回知らせる。期限の見張りも起こす
  python3 cm_offer.py done-check     … 見た時刻だけ記録する（新しい物が無かった時）
  python3 cm_offer.py alarm          … 裏で動く見張り。希望額の期限の60分前になったらスマホに知らせる（1つだけ動く。待つ物が無くなれば終わる）
  python3 cm_offer.py show           … 今アプリに入っている物
"""
import json, os, sys, time, fcntl, urllib.request
from datetime import datetime, timezone, timedelta

API = 'https://nobisyop.vercel.app/api/nesage'
KEY = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/key.txt')).read().strip()
BASE = os.path.expanduser('~/Documents/nobushop_mail/comment_offer')
LAST = os.path.join(BASE, 'last_check.txt')
LOCK = os.path.join(BASE, 'alarm.lock')
LOG = os.path.join(BASE, 'alarm.log')
EVERY = 60 * 60          # コメントを見に行く間隔（ユーザー「1時間以内くらい」）
BEFORE = 60 * 60         # 期限の何秒前に知らせるか
JST = timezone(timedelta(hours=9))
os.makedirs(BASE, exist_ok=True)


def call(method, body=None, qs=''):
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    return json.loads(urllib.request.urlopen(req, timeout=30).read())


def notify(title, body):
    """スマホの値下げ&出品アプリに一言を出す（phone_notify と同じ道筋：note を置いて、中身の無い知らせを送る）"""
    call('POST', {'action': 'note', 'title': title[:60], 'body': body[:160]})
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import nesage_push
    return nesage_push.send_all()


def mark_checked():
    open(LAST, 'w').write(str(time.time()))


def start_alarm():
    import subprocess
    subprocess.Popen([sys.executable, os.path.abspath(__file__), 'alarm'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, start_new_session=True)


def is_due():
    try:
        return time.time() - float(open(LAST).read().strip()) >= EVERY
    except Exception:
        return True


# ---- Chrome で動かす JavaScript（読むだけ。クリック・入力・送信はしない） ----
JS_NOTIF = r"""(() => {
  // お知らせ（https://jp.mercari.com/notifications）。開いて3秒待ってから。新しい順・相対時刻だけ
  const out = { comments: [], offers: [] };
  document.querySelectorAll('main a').forEach(a => {
    const h = a.getAttribute('href') || '', t = (a.innerText || '').replace(/\s+/g, ' ').trim();
    const ago = (t.match(/(\d+)(秒|分|時間|日)前/) || [''])[0];
    let m;
    if (/コメントしました/.test(t) && (m = h.match(/^\/item\/(m\d+)/))) out.comments.push({ item: m[1], text: t.slice(0, 80), ago });
    else if (/値下げ依頼/.test(t) && (m = h.match(/^\/item\/(m\d+)\/desired_price/))) out.offers.push({ item: m[1], offer: Number(((t.match(/¥([\d,]+)/) || [])[1] || '0').replace(/,/g, '')), text: t.slice(0, 80), ago });
  });
  const uniq = a => a.filter((x, i) => a.findIndex(y => y.item === x.item) === i);
  out.comments = uniq(out.comments); out.offers = uniq(out.offers);
  return JSON.stringify(out);
})()"""

JS_ITEM = r"""(() => {
  // 商品ページ（https://jp.mercari.com/item/m…）。コメントは古い順。出品者（自分）のコメントには「報告する」が無い
  const q = s => document.querySelector(s);
  const og = p => (q('meta[property="' + p + '"]') || {}).content || '';
  const txt = el => el ? (el.innerText || '').trim() : '';
  const comments = [...document.querySelectorAll('[data-testid="ds4-comment"]')].map(c => {
    const all = c.innerText || '';
    const at = (all.match(/(\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}:\d{2})/) || [])[1] || '';
    const body = txt(c.querySelector('[data-testid="message-body"]')) || all;
    return { who: (all.split('\n')[0] || '').trim().slice(0, 40), text: body.slice(0, 600), at, mine: !/報告する/.test(all) };
  });
  return JSON.stringify({
    item: (location.pathname.match(/m\d+/) || [''])[0],
    title: txt(q('[data-testid="name"] h1')) || txt(q('h1')) || og('og:title'),
    price: Number((txt(q('[data-testid="price"]')).match(/[\d,]+/) || ['0'])[0].replace(/,/g, '')),
    thumb: og('og:image'),
    desc: (txt(q('[data-testid="description"]')) || og('og:description')).slice(0, 3000),
    commentTitle: txt(q('[data-testid="comment-section-title"]')),
    comments
  });
})()"""

JS_OFFER = r"""(() => {
  // 希望額の画面（https://jp.mercari.com/item/m…/desired_price「依頼一覧」）。「売る」「売らない」は絶対に押さない
  const q = s => document.querySelector(s);
  const box = q('[data-testid="aggregated-price-offer-list"]');
  const t = box ? box.innerText : '';
  const list = [];
  const re = /希望価格\s*¥\s*([\d,]+)[\s\S]*?回答期限[：:]\s*(\d{4})年(\d{1,2})月(\d{1,2})日\s*(\d{1,2}):(\d{2})/g;
  let m;
  while ((m = re.exec(t))) list.push({ offer: Number(m[1].replace(/,/g, '')), deadline: m[2] + '-' + m[3].padStart(2, '0') + '-' + m[4].padStart(2, '0') + 'T' + m[5].padStart(2, '0') + ':' + m[6] + ':00+09:00' });
  const who = [...(box ? box.querySelectorAll('a[href^="/user/profile/"]') : [])].map(a => (a.innerText || '').trim().split('\n')[0].slice(0, 40));
  list.forEach((x, i) => { x.who = who[i] || ''; });
  return JSON.stringify({
    item: (location.pathname.match(/m\d+/) || [''])[0],
    title: ((q('[data-testid="item-label"]') || {}).innerText || '').trim().slice(0, 80),
    price: Number((((q('[data-testid="price"]') || {}).innerText || '').match(/[\d,]+/) || ['0'])[0].replace(/,/g, '')),
    thumb: ((q('img') || {}).src || ''),
    list, raw: t.slice(0, 400)
  });
})()"""


def jst_ms(iso):
    return datetime.fromisoformat(iso).timestamp()


def alarm():
    lf = open(LOCK, 'w')
    try:
        fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)   # 1つだけ動く
    except OSError:
        return
    log = lambda s: open(LOG, 'a').write('%s %s\n' % (datetime.now(JST).strftime('%m/%d %H:%M:%S'), s))
    t_end = time.time() + 30 * 3600
    data, got = None, 0
    log('見張りを始めました')
    while time.time() < t_end:
        if not data or time.time() - got > 600:       # アプリの一覧は10分ごとに読み直す（済みにした物を知るため）
            try:
                data, got = call('GET', None, '?cm=1'), time.time()
            except Exception as e:
                log('読めませんでした %s' % e); time.sleep(60); continue
        now = time.time()
        wait = [o for o in data.get('offers', []) if not o.get('done') and not o.get('alarmAt') and o.get('deadline') and jst_ms(o['deadline']) > now]
        if not wait:
            log('待つ希望額が無いので終わります'); return
        fire = [o for o in wait if jst_ms(o['deadline']) - now <= BEFORE]
        if fire:
            for o in fire:
                left = int((jst_ms(o['deadline']) - now) // 60)
                dl = datetime.fromisoformat(o['deadline']).astimezone(JST).strftime('%H:%M')
                try:
                    notify('希望額の期限まで あと%d分（%s）' % (left, dl),
                           '¥{:,}の希望（今 ¥{:,}）「{}」'.format(o.get('offer', 0), o.get('price', 0), o.get('title', '')[:30]))
                    call('POST', {'action': 'cmadd', 'alarmed': [o['id']]})
                    log('知らせました %s ¥%s 期限%s' % (o.get('title', '')[:20], o.get('offer'), dl))
                except Exception as e:
                    log('知らせられませんでした %s' % e)
                time.sleep(25)    # 続けて送ると1つにまとまるため少し空ける
            data = None
            continue
        time.sleep(60)


cmd = sys.argv[1] if len(sys.argv) > 1 else 'show'
if cmd == 'due':
    print('CMCHECK' if is_due() else 'NOTDUE')
elif cmd == 'js':
    print({'notif': JS_NOTIF, 'item': JS_ITEM, 'offer': JS_OFFER}[sys.argv[2]])
elif cmd == 'seen':
    d = call('GET', None, '?cm=1')
    print(json.dumps({'comments': [c['id'] for c in d.get('comments', [])], 'offers': [o['id'] for o in d.get('offers', [])]}, ensure_ascii=False))
elif cmd == 'push':
    b = json.load(open(sys.argv[2], encoding='utf-8'))
    before = call('GET', None, '?cm=1')
    old = {c['id'] for c in before.get('comments', [])}
    oldo = {o['id'] for o in before.get('offers', [])}
    r = call('POST', {'action': 'cmadd', 'comments': b.get('comments', []), 'offers': b.get('offers', []), 'checked': True})
    print('入れました', r)
    mark_checked()
    newc = [c for c in b.get('comments', []) if c.get('id') not in old]
    newo = [o for o in b.get('offers', []) if o.get('id') not in oldo]
    if newc:
        try:
            print(notify('コメントの返事案ができました（%d件）' % len(newc), '「%s」ほか。値下げ&出品アプリの「コメント」で見られます' % newc[0].get('title', '')[:24]
                         if len(newc) > 1 else '「%s」。値下げ&出品アプリの「コメント」で見られます' % newc[0].get('title', '')[:30]))
        except Exception as e:
            print('通知は送れませんでした:', e)
    print('新しいコメント %d件・新しい希望額 %d件' % (len(newc), len(newo)))
    start_alarm()
elif cmd == 'done-check':
    mark_checked(); start_alarm(); print('OK')
elif cmd == 'alarm':
    alarm()
elif cmd == 'show':
    d = call('GET', None, '?cm=1')
    print('見た時刻:', d.get('checkedAt'))
    for c in d.get('comments', []):
        print('C', '済' if c.get('done') else '未', c['id'], c.get('title', '')[:24], '|', c.get('text', '')[:40].replace('\n', ' '), '→', c.get('reply', '')[:40].replace('\n', ' '))
    for o in d.get('offers', []):
        print('O', '済' if o.get('done') else '未', o['id'], o.get('title', '')[:24], '¥%s/¥%s' % (o.get('offer'), o.get('price')), '期限', o.get('deadline'), '知らせ済' if o.get('alarmAt') else '')
else:
    sys.exit(__doc__)
