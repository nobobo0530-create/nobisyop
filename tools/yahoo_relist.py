#!/usr/bin/env python3
"""ヤフオクの再出品（値下げ予約アプリの「ヤフオク」タブ。2026-12-07 ユーザー要望）。

落札者なしで終わった出品を、アプリで選んだ値段・終了日・終了時刻で再出品するための道具。
出品そのものは Claude in Chrome が画面で行う（手順書：~/.claude/scheduled-tasks/mercari-nesage-poll/yahoo.md）。

  python3 yahoo_relist.py recv                 一覧の受け取り口を開く（15分で自分で閉じる。前に受け取った分は消す）
  python3 yahoo_relist.py listjs               「出品終了分（落札者なし）」の1ページ目で動かす JavaScript を出す
                                               （その画面の行を読み、受け取り口へ画面ごと移って渡す。Claude を通さないので長くても切れない。
                                                 2ページ目からは eval(sessionStorage.getItem('nbY')) だけで同じ物が動く）
  python3 yahoo_relist.py list                 受け取った分をまとめ、予約アプリへ送る（再出品済みの物は除く）
  python3 yahoo_relist.py fill <id> <値段> <終了日 YYYY-MM-DD> <終了の時 0-23>
                                               再出品の画面（/sell/jp/show/resubmit?aID=<id>）で動かす JavaScript を出す（入れるだけ。押さない）
  python3 yahoo_relist.py check <id> <管理番号>  在庫が売れていないかを見る（OK / STOP）。管理番号が無い時は「-」
  python3 yahoo_relist.py done <id> <新しいid>   再出品できた物を控える（次の一覧から外す）

決まり：
  - 合言葉は、このスクリプトの中だけで使う。出す JavaScript やファイルには書かない。
  - クラウド（在庫）は cloud_get.get_cloud(max_age=600) を使い回す。書き込みはしない。
  - 個人情報は読まない・残さない（一覧の行は 商品ID・題名・値段・終了日時・写真 だけ）。
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.expanduser('~/Documents/nobushop_mail/')
D = B + 'yahoo_relist/'
RECV = D + 'recv/'
PORT = 38917
API = 'https://nobisyop.vercel.app/api/nesage'
YID = re.compile(r'^[a-z]?\d{8,12}$')  # 数字だけの番号もある


def api(method, body=None, qs=''):
    key = open(B + 'nesage/key.txt').read().strip()
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:  # noqa: BLE001
        sys.exit('ERROR %s' % e)


def load(path, default):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return default


# ---------- 受け取り口（この Mac の中だけ。127.0.0.1） ----------
PAGE = b"""<!doctype html><meta charset="utf-8"><title>nobushop receiver</title><body>...
<script>
var d=''; try{ d=decodeURIComponent(location.hash.slice(1)); }catch(e){}
fetch('/save',{method:'POST',body:d}).then(function(r){return r.text();}).then(function(t){document.body.textContent=t;},function(e){document.body.textContent='NG '+e;});
</script>"""


def serve():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    state = {'last': time.time()}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype='text/plain; charset=utf-8'):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            state['last'] = time.time()
            if self.path.split('?')[0] == '/r':
                self._send(200, PAGE, 'text/html; charset=utf-8')
            else:
                self._send(404, b'not found')

        def do_POST(self):
            state['last'] = time.time()
            if self.path != '/save':
                return self._send(404, b'not found')
            try:
                n = int(self.headers.get('Content-Length') or 0)
                if n > 3_000_000:
                    return self._send(413, b'too large')
                j = json.loads(self.rfile.read(n).decode('utf-8'))
                page = int(j.get('page') or 0)
                rows = []
                for r in j.get('rows') or []:
                    if not (isinstance(r, dict) and YID.match(str(r.get('id') or ''))):
                        continue
                    th = str(r.get('thumb') or '').split('?')[0]
                    rows.append({'id': r['id'], 'title': str(r.get('title') or '')[:200], 'price': int(r.get('price') or 0),
                                 'end': str(r.get('end') or '')[:20], 'thumb': th[:400] if th.startswith('https://') else ''})
                if not (1 <= page <= 40) or not rows:
                    return self._send(400, 'NG 読めた行がありません'.encode())
                os.makedirs(RECV, exist_ok=True)
                json.dump({'page': page, 'from': int(j.get('from') or 0), 'to': int(j.get('to') or 0), 'total': int(j.get('total') or 0),
                           'rows': rows, 'at': time.time()}, open(RECV + 'page_%02d.json' % page, 'w'), ensure_ascii=False)
                self._send(200, ('受け取りました：%dページ目 %d行' % (page, len(rows))).encode())
            except Exception as e:  # noqa: BLE001
                self._send(400, ('NG %s' % e).encode())

    srv = HTTPServer(('127.0.0.1', PORT), H)
    srv.timeout = 5
    while time.time() - state['last'] < 900:
        srv.handle_request()


def cmd_recv():
    os.makedirs(RECV, exist_ok=True)
    for f in os.listdir(RECV):
        if f.startswith('page_'):
            os.remove(RECV + f)
    try:
        urllib.request.urlopen('http://127.0.0.1:%d/r' % PORT, timeout=3).read()
        print('OK 受け取り口は開いています（前に受け取った分は消しました）')
        return
    except Exception:  # noqa: BLE001
        pass
    subprocess.Popen([sys.executable, os.path.abspath(__file__), '_serve'], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(20):
        time.sleep(0.3)
        try:
            urllib.request.urlopen('http://127.0.0.1:%d/r' % PORT, timeout=3).read()
            print('OK 受け取り口を開きました（15分で自分で閉じます）')
            return
        except Exception:  # noqa: BLE001
            continue
    sys.exit('ERROR 受け取り口が開けませんでした')


LISTJS = (
    r"""(()=>{const as=[...document.querySelectorAll('a')].filter(a=>a.innerText.trim()==='再出品'&&/resubmit\?aID=/.test(a.href));const rows=as.map(a=>{let li=a;"""
    r"""for(let i=0;i<8&&li&&!li.querySelector('img');i++)li=li.parentElement;if(!li)return null;const txt=li.innerText;"""
    r"""const id=(a.href.match(/aID=(\w+)/)||[])[1];"""
    r"""const tl=[...li.querySelectorAll('a')].map(x=>x.innerText.trim()).filter(t=>t&&t!=='再出品').sort((x,y)=>y.length-x.length)[0]||'';"""
    r"""const pr=(txt.replace(tl,'').match(/([\d,]+)円/)||[])[1];const en=txt.match(/(\d{1,2})\/(\d{1,2}) (\d{1,2}):(\d{2}) 終了/)||[];const im=li.querySelector('img');"""
    r"""return {id,title:tl,price:pr?Number(pr.replace(/,/g,'')):0,end:en.length?[en[1],en[2],en[3],en[4]].join(' '):'',thumb:im?im.src.split('?')[0]:''}}).filter(Boolean);"""
    r"""const tot=document.body.innerText.match(/(\d+)〜(\d+)件\/(\d+)件/)||[];const page=Number(new URLSearchParams(location.search).get('page')||1);"""
    r"""const data={page,from:Number(tot[1]||0),to:Number(tot[2]||0),total:Number(tot[3]||0),rows};const ok=location.pathname==='/my/closed'&&rows.length>0;"""
    r"""if(ok)setTimeout(()=>{location.href='http://127.0.0.1:__PORT__/r#'+encodeURIComponent(JSON.stringify(data))},800);"""
    r"""return JSON.stringify({page,rows:rows.length,from:data.from,to:data.to,total:data.total,first:rows[0]?rows[0].title.slice(0,20):'',next:ok?'受け取り口へ移ります':'移りません（画面が違うか、行がありません）'})})()"""
).replace('__PORT__', str(PORT))


def end_iso(s, now=None):
    """'12 7 0 42' → '2026-12-07T00:42'（年は、今から見て先の日付にならないように決める）"""
    now = now or datetime.now()
    try:
        mo, da, h, mi = [int(x) for x in s.split()]
        d = datetime(now.year, mo, da, h, mi)
        if d > now + timedelta(days=1):
            d = datetime(now.year - 1, mo, da, h, mi)
        return d.strftime('%Y-%m-%dT%H:%M')
    except Exception:  # noqa: BLE001
        return ''


def cmd_list():
    pages = sorted(f for f in os.listdir(RECV) if f.startswith('page_')) if os.path.isdir(RECV) else []
    if not pages:
        sys.exit('ERROR 受け取った一覧がありません（recv → 出品終了分の画面で listjs を動かす）')
    P = [json.load(open(RECV + f)) for f in pages]
    total = max(p['total'] for p in P)
    rows, seen = [], set()
    for p in P:
        for r in p['rows']:
            if r['id'] not in seen:
                seen.add(r['id']); rows.append(r)
    got = [p['page'] for p in P]
    need = (total + 49) // 50 if total else len(P)
    if sorted(got) != list(range(1, need + 1)) or (total and len(rows) < total - 2):
        sys.exit('ERROR ページが足りません（全部で %d件・%dページのはず。受け取ったのは %s ページ・%d件）。足りないページを読み直す' % (total, need, got, len(rows)))
    done = load(D + 'relisted.json', {})
    # 同じ題名が、今ヤフオクに出ている／ヤフオクで落札された物は外す（もう出し直した物・売れた物。記録は yahoo_sold_watch.py の控え）
    seen = load(B + 'listings/yahoo_seen.json', {})
    live = {v.get('title') for v in seen.values() if v.get('state') == 'active'}
    back = load(B + 'returned_aids.json', {})  # 落札の後で取り消し・返品になった物（売れていないので、外さない）
    sold = {v.get('title') for k, v in seen.items() if v.get('state') == 'sold' and k not in back}
    out_live = [r for r in rows if r['title'] in live]
    out_sold = [r for r in rows if r['title'] in sold and r['title'] not in live]
    skip = {r['id'] for r in out_live + out_sold}
    items = [{'id': r['id'], 'title': r['title'], 'price': r['price'], 'end': end_iso(r['end']), 'thumb': r['thumb']}
             for r in rows if r['id'] not in done and r['id'] not in skip]
    items.sort(key=lambda x: x['end'], reverse=True)
    json.dump({'at': datetime.now().strftime('%Y-%m-%d %H:%M'), 'items': items}, open(D + 'items.json', 'w'), ensure_ascii=False, indent=1)
    r = api('POST', {'action': 'yitems', 'items': items})
    print('落札者なしで終わった物 %d点 → 予約アプリへ %s点 送りました（外した物：再出品済み %d点・今ヤフオクに同じ題名で出品中 %d点・ヤフオクで落札済みの題名 %d点）'
          % (len(rows), r.get('count'), sum(1 for x in rows if x['id'] in done), len(out_live), len(out_sold)))
    for x in out_sold:
        print('  落札済みの題名のため外した: %s' % x['title'][:50])
    for x in items[:5]:
        print('  %s 終了  ¥%s  %s' % (x['end'][5:].replace('T', ' '), format(x['price'], ','), x['title'][:40]))


def cmd_fill(aid, price, ymd, hour):
    assert YID.match(aid), '商品IDの形が違う'
    price, hour = int(price), int(hour)
    assert 1 <= price <= 9999999 and 0 <= hour <= 23 and re.fullmatch(r'\d{4}-\d{2}-\d{2}', ymd)
    J = lambda x: json.dumps(x, ensure_ascii=False)  # noqa: E731
    js = ("(()=>{const ID=%s,P=%d,YMD=%s,H=%s;"
          "if(location.pathname!=='/sell/jp/show/resubmit'||new URLSearchParams(location.search).get('aID')!==ID)return JSON.stringify({error:'PAGE 再出品の画面ではありません'});"
          "const m=document.querySelector('#js-CampaignPRModal_submit');if(m&&m.offsetParent!==null)m.click();"
          "const q=n=>document.querySelector('[name=\"'+n+'\"]');"
          "const set=(el,v)=>{const pr=el.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype;el.focus();Object.getOwnPropertyDescriptor(pr,'value').set.call(el,String(v));el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur()};"
          "const num=e=>e&&e.value?Number(String(e.value).replace(/[^0-9]/g,'')):0;"
          "const mode=(document.querySelector('[name=salesmode]:checked')||{}).value||'';const S=q('StartPrice'),Bq=q('BidOrBuyPrice'),Y=q('ClosingYMD'),T=q('ClosingTime');"
          "if(!S||!Bq||!Y||!T||!q('Title'))return JSON.stringify({error:'FORM 入力欄が見つかりません'});"
          "const oldS=num(S),oldB=num(Bq);const old=mode==='buynow'?(oldB||oldS):oldS;"
          "if(old&&P*2<old)return JSON.stringify({error:'PRICE 新しい値段（'+P+'円）が前回（'+old+'円）の半分より安い'});"
          "if(![...Y.options].some(o=>o.value===YMD))return JSON.stringify({error:'NODATE 終了日 '+YMD+' が選べません。選べるのは '+Y.options[0].value+'〜'+Y.options[Y.options.length-1].value});"
          "let newB='';if(mode==='buynow'){set(Bq,P);set(S,P);newB=P;}else{set(S,P);if(oldB){newB=oldB+(P-oldS);if(newB<=P)newB=P;set(Bq,newB);}}"
          "set(Y,YMD);set(T,H);"
          "const desc=(q('Description')||{}).value||'';const mg=desc.replace(/<[^>]+>/g,'\\n').match(/管理番号\\s*[：:】]*\\s*[Dd]?([0-9][0-9A-Za-z\\-]*)/g);"
          "const fr=[...document.querySelectorAll('[name=featuredRadio]')].filter(e=>e.checked).map(e=>e.value).join(',');"
          "const err=[...document.querySelectorAll('[class*=rror]')].filter(e=>e.offsetParent!==null&&e.innerText.trim()).map(e=>e.innerText.trim().slice(0,40)).slice(0,3);"
          "return JSON.stringify({id:ID,title:q('Title').value.slice(0,30),mode:mode,before:old,start:S.value,buynow:Bq.value,oldBuynow:oldB,ymd:Y.value,hour:T.value,"
          "mgmt:mg?mg[mg.length-1].replace(/^管理番号\\s*[：:】]*\\s*[Dd]?/,''):'',featured:fr,autoRelist:(q('numResubmit')||{}).value||'',cpa:(q('cpaAmount')||{}).value||'',err:err})})()"
          ) % (J(aid), price, J(ymd), J(str(hour)))
    os.makedirs(D, exist_ok=True)
    print(js)


def cmd_check(aid, mgmt):
    sys.path.insert(0, HERE)
    import cloud_get
    import listings_audit as LA
    if aid in load(D + 'relisted.json', {}):
        print('STOP もう再出品した物です'); return
    if not mgmt or mgmt == '-':
        print('OK 管理番号が説明文に無いので、在庫とは照らせませんでした（そのまま進めてよい。結果に「在庫未照合」と書く）'); return
    inv = cloud_get.get_cloud(max_age=600)['inventory']
    cand = [i for i in inv if (i.get('mgmtNo') or '') == mgmt]
    how = '管理番号が同じ'
    if not cand:
        p = LA.parse_mgmt(mgmt)
        if p and p.get('kind') == 'full':
            cand = [i for i in inv if LA.inv_key(i) == (p['pdate'], p['price'])]
            how = '仕入れ日と仕入れ値が同じ'
        elif p and p.get('kind') == 'date':
            cand = [i for i in inv if LA.inv_key(i)[0] == p['pdate']]
            how = '仕入れ日が同じ'
    if not cand:
        print('OK 在庫に同じ管理番号の物が見つかりません（そのまま進めてよい。結果に「在庫未照合」と書く）'); return
    sold = [i for i in cand if i.get('status') == 'sold']
    if not sold:
        print('OK 在庫は売れていません（%s：%d点）' % (how, len(cand))); return
    if len(sold) == len(cand):
        print('STOP 在庫が売却済みです（%s：%d点とも売れています）' % (how, len(cand))); return
    print('STOP 在庫を1つに決められません（%s：%d点のうち %d点が売れています）。ヤフオクの画面から手で再出品を' % (how, len(cand), len(sold)))


def cmd_done(aid, newid):
    assert YID.match(aid) and (newid == '-' or YID.match(newid))
    done = load(D + 'relisted.json', {})
    done[aid] = {'new': None if newid == '-' else newid, 'at': datetime.now().strftime('%Y-%m-%d %H:%M')}
    os.makedirs(D, exist_ok=True)
    json.dump(done, open(D + 'relisted.json', 'w'), ensure_ascii=False, indent=1)
    print('控えました（再出品済み %d点）' % len(done))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'recv':
        cmd_recv()
    elif cmd == '_serve':
        serve()
    elif cmd == 'listjs':
        # 1ページ目で動かす形：中身をそのタブに覚えさせてから動かす。2ページ目からは eval(sessionStorage.getItem('nbY')) だけでよい
        print("sessionStorage.setItem('nbY',%s);eval(sessionStorage.getItem('nbY'))" % json.dumps(LISTJS, ensure_ascii=False))
    elif cmd == 'list':
        cmd_list()
    elif cmd == 'fill':
        cmd_fill(*sys.argv[2:6])
    elif cmd == 'check':
        cmd_check(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '-')
    elif cmd == 'done':
        cmd_done(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '-')
    else:
        print(__doc__)
