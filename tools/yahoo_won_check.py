#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ヤフオクの落札一覧（Chrome・読むだけ）とアプリの在庫を、オークションIDで照らすための道具。
購入確認メールが届かない時でも、落札したのにアプリに無い仕入れを見つけられる（2026-12-02 作成）。

  python3 tools/yahoo_won_check.py js <保存先フォルダ> [--days 21]
      既定は直近21日ぶんだけ（台本が短くなり、Chrome に渡す時の写し間違いが減る）。
      全期間を見直す時は --days 0。
      アプリが知っているID（在庫・分割元・返品リスト・確認待ちの下書き）を1件5文字の印にして、
      Chrome の落札一覧で動かす台本を2つ書き出す。
        won_setup.js … 落札一覧（auctions.yahoo.co.jp/my/won）を開いたタブで1回だけ動かす
        won_page.js  … 各ページ（?page=1,2,…）を開くたびに動かす。アプリに無いIDだけが JSON で返る
      クラウドは保存済みの写し（10分以内）を使う。新しく全件を読むのは、写しが古い時の1回だけ。

  python3 tools/yahoo_won_check.py price <json>
      IDで見つからなかった行 [[id, "8/27", 14850], ...] を、金額（商品代）と日付で在庫と照らす。
      2026年8月の一括登録分などは在庫にIDが入っていないので、ここで「登録済み」と分かる。

読み方の注意
- 出力が「id,日付,金額;…」のような形だと、Chrome 側の安全装置に止められる。JSON の配列で返す。
- 1回の出力は1000文字ほどで切れる。アプリに無い行だけを返すのはそのため。
- 「取引ナビから購入手続きを行ってください」は未払い。支払い後に登録する。
- 金額と支払い方法は、取引ナビ https://buy.auctions.yahoo.co.jp/order/status?auctionId=<ID> の
  「お届け情報・お支払い情報などを確認する」を開いて読む（お届け先は取らない）。
"""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cloud_get
import site_gate

RET = os.path.expanduser('~/Documents/nobushop_mail/returned_aids.json')


def h(s):
    x = 7
    for c in s:
        x = (x * 31 + ord(c)) % 1000000007
    x %= 60466176
    o = ''
    for _ in range(5):
        o = '0123456789abcdefghijklmnopqrstuvwxyz'[x % 36] + o
        x //= 36
    return o


def known(d, since=None):
    ids = set()
    for i in d['inventory']:
        if since and str(i.get('purchaseDate') or '9999')[:10] < since:
            continue
        for a in (i.get('yahooAuctionId'), (i.get('splitOrigin') or {}).get('yahooAuctionId')):
            if a:
                ids.add(str(a).strip().lower())
    try:
        ids |= set(re.findall(r'[a-z]?\d{9,11}', json.dumps(json.load(open(RET))).lower()))
    except Exception:
        pass
    for p in d.get('claudeProposals') or []:
        if p.get('type') == 'purchaseDraft' and p.get('status') in ('open', 'held'):
            a = str((p.get('draft') or {}).get('yahooAuctionId') or '').strip().lower()
            if a:
                ids.add(a)
    return ids


PAGE_FN = r"""window.__nb=async()=>{await new Promise(r=>setTimeout(r,2500));const K=sessionStorage.getItem('nbK');const S=new Set();for(let i=0;i<K.length;i+=5)S.add(K.slice(i,i+5));const h=s=>{let x=7;for(const c of s)x=(x*31+c.charCodeAt(0))%1000000007;x%=60466176;return x.toString(36).padStart(5,'0')};const t=document.body.innerText;const body=t.slice(t.indexOf('件/'));const bl=body.split(/商品ID：/);const miss=[];let n=0,old=0,first='',last='';for(let k=0;k<bl.length-1;k++){const id=(bl[k+1].match(/^[a-z]?\d+/)||[])[0];const L=bl[k].split('\n').map(s=>s.trim()).filter(Boolean);const di=L.findIndex(s=>/^\d{1,2}\/\d{1,2} \d{1,2}:\d{2}$/.test(s));const dt=(L[di]||'');if(!first)first=dt;last=dt;n++;const D=sessionStorage.getItem('nbD');if(D&&!D.split('|').includes(dt.split(' ')[0])){old++;continue;}if(!S.has(h(id.toLowerCase()))){const pr=Number((L.slice(0,di).reverse().find(s=>/円$/.test(s))||'').replace(/[円,]/g,''));const all=L.join('/');const st=/支払いが完了/.test(all)?'paid':/購入手続きを行って/.test(all)?'unpaid':/別の商品でまとめて/.test(all)?'child':/この商品でまとめて/.test(all)?'parent':'-';const ti=(L.slice(0,di).filter(s=>s.length>15&&!/取引ナビ|評価|取引連絡|まとめて購入/.test(s)).pop()||'').slice(0,22);miss.push([id,dt.split(' ')[0],pr,st,ti]);}}window.__miss=miss;return JSON.stringify({pg:(t.match(/\d+〜\d+件\/\d+件/)||[''])[0],n,old,first,last,nMiss:miss.length,miss:miss.slice(0,9)});}"""


def cmd_js(outdir, days=21):
    import datetime
    d = cloud_get.get_cloud(max_age=600)
    since, dlist = None, ''
    if days:
        today = datetime.date.today()
        since = (today - datetime.timedelta(days=days)).isoformat()
        dlist = '|'.join('%d/%d' % (x.month, x.day) for x in (today - datetime.timedelta(days=k) for k in range(days + 1)))
    ids = known(d, since)
    s = ''.join(sorted({h(a) for a in ids}))
    os.makedirs(outdir, exist_ok=True)
    setup = "sessionStorage.setItem('nbK','%s'); sessionStorage.setItem('nbD','%s'); sessionStorage.setItem('nbF',%s); 'set '+sessionStorage.getItem('nbK').length" % (s, dlist, json.dumps(PAGE_FN, ensure_ascii=False))
    print('見る範囲: 落札日が直近 %s 日（それより古い行は old に数えるだけ）' % days if days else '見る範囲: 全期間')
    open(os.path.join(outdir, 'won_setup.js'), 'w', encoding='utf-8').write(setup)
    open(os.path.join(outdir, 'won_page.js'), 'w', encoding='utf-8').write("eval(sessionStorage.getItem('nbF')); await window.__nb()")
    print('アプリが知っているID', len(ids), '件 / 印', len(s), '文字')
    print('書き出し:', os.path.join(outdir, 'won_setup.js'), 'と won_page.js')
    print('アプリに無い行が10件以上のページは、続きを JSON.stringify(window.__miss.slice(9,18)) で読む')


def cmd_price(path):
    rows = json.load(open(path))
    d = cloud_get.get_cloud(max_age=600)
    inv = d['inventory']
    used = set()
    for r in rows:
        aid, md, price = r[0], r[1], int(r[2])
        m, dd = md.split('/')
        c = []
        for i in inv:
            if i['id'] in used or i.get('yahooAuctionId'):
                continue
            pd = str(i.get('purchaseDate') or '')
            if len(pd) < 10:
                continue
            gap = (int(pd[5:7]) - int(m)) * 31 + int(pd[8:10]) - int(dd)
            ip = i.get('itemPriceTaxIn') or (i.get('purchaseCost') or {}).get('itemPriceTaxIn')
            if ip == price and 0 <= gap <= 7:
                c.append(i)
        if c:
            x = c[0]
            used.add(x['id'])
            print('登録済みと見られる', aid, md, price, '=>', x.get('purchaseDate'), x.get('purchasePrice'), (x.get('productName') or '')[:36], '（候補%d件）' % len(c))
        else:
            print('★見つからない', aid, md, price, '（まとめ買いを分けた物・IDの読み違いも疑う）')


if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == 'js':
        site_gate.require('yahoo')
        cmd_js(sys.argv[2], int(sys.argv[sys.argv.index('--days') + 1]) if '--days' in sys.argv else 21)
    elif len(sys.argv) >= 3 and sys.argv[1] == 'price':
        cmd_price(sys.argv[2])
    else:
        print(__doc__)
