#!/usr/bin/env python3
"""メルカリ再出品タブの候補を足す道具（2026-12-08 ユーザー「出品停止に入ってるけど、まだどのフリマアプリでも売れてない
ものを候補に入れておいて欲しい。あと、ウォッチが大量についてるものを候補に入れておいて20以上とか」）。

  python3 mercari_extra.py likesjs            いいねの数を数える JavaScript を出す（いいね順の検索ページで動かす。裏で動き出す）
  python3 mercari_extra.py likesread          数え終わったかを読む JavaScript を出す（done:true になるまで10秒おきに動かす）
  python3 mercari_extra.py likes <ファイル>   数えた結果（likesread の戻り値をそのまま保存した物）をアプリへ送る
  python3 mercari_extra.py paused             公開停止中でどこでも売れていない物（~/Documents/nobushop_mail/listings/pause_1208/paused.json）をアプリへ送る
  python3 mercari_extra.py pcheck <id>        公開停止中の候補を再出品する直前に、売れていないかを見る（OK / STOP）

いいね順の検索ページ：https://jp.mercari.com/search?seller_id=349187028&status=on_sale&sort=num_likes&order=desc
  （検索の結果には、いいねの数が入っていない。商品ページを上から順に開いて数え、20未満が3つ続いたら止める）

決まり：合言葉はこのスクリプトの中だけで使う。売上管理アプリ（在庫・売上）には書き込まない。
"""
import json
import os
import re
import sys
import difflib
import unicodedata
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.expanduser('~/Documents/nobushop_mail/')
PAUSED = B + 'listings/pause_1208/paused.json'
API = 'https://nobisyop.vercel.app/api/nesage'
LK = 20

LIKESJS = r"""(()=>{if(!/^\/search/.test(location.pathname))return JSON.stringify({error:'PAGE 検索のページではありません'});
if(window.__lkrun&&!window.__lkrun.done)return JSON.stringify({started:true,already:true});
const R=window.__lkrun={done:false,likes:{},n:0,err:''};
(async()=>{try{
 const seen=[];for(let k=0;k<6;k++){[...document.querySelectorAll('a[href*="/item/m"]')].forEach(a=>{const m=(a.getAttribute('href')||'').match(/\/item\/(m\d+)/);if(m&&seen.indexOf(m[1])<0)seen.push(m[1]);});
  if(seen.length>=80)break;window.scrollTo(0,document.body.scrollHeight);await new Promise(r=>setTimeout(r,1500));}
 let low=0;for(const id of seen){if(low>=3||R.n>=80)break;
  const f=document.createElement('iframe');f.style.cssText='width:1000px;height:800px;position:fixed;left:-3000px;top:0';f.src='/item/'+id;document.body.appendChild(f);
  let v=null;for(let k=0;k<25&&v===null;k++){await new Promise(r=>setTimeout(r,700));try{const b=f.contentDocument.querySelector('[data-testid="icon-heart-button"]');if(b){const m=(b.parentElement.innerText||'').match(/^\s*(\d+)/);v=m?+m[1]:0;}}catch(e){}}
  f.remove();R.n++;if(v===null)continue;if(v>0)R.likes[id]=v;low=v<"""+str(LK)+r"""?low+1:0;}
 if(!seen.length)R.err='商品が読めません';
}catch(e){R.err=String(e&&e.message||e);}R.done=true;})();
return JSON.stringify({started:true});})()"""

LIKESREAD = r"""(()=>{const R=window.__lkrun;if(!R)return JSON.stringify({error:'まだ始まっていません'});return JSON.stringify({done:R.done,n:R.n,err:R.err,likes:R.likes});})()"""


def api(body):
    key = open(B + 'nesage/key.txt').read().strip()
    req = urllib.request.Request(API, method='POST', headers={'Content-Type': 'application/json', 'x-nesage-key': key},
                                 data=json.dumps(body).encode())
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:  # noqa: BLE001
        sys.exit('ERROR %s' % e)


def norm(t):
    return re.sub(r'[^0-9a-zぁ-んァ-ヶ一-龥]', '', unicodedata.normalize('NFKC', t or '').lower())


def cmd_likes(path):
    d = json.load(open(path))
    if isinstance(d, str):
        d = json.loads(d)
    if d.get('err') or not d.get('done'):
        sys.exit('ERROR 数え終わっていないか、読めませんでした（%s）' % (d.get('err') or 'done=false'))
    lk = {k: int(v) for k, v in (d.get('likes') or {}).items() if re.match(r'^m\d{6,}$', k)}
    r = api({'action': 'mrextra', 'likes': lk})
    print('送りました：いいねを数えた %d点（%d以上は %d点）' % (r.get('likes', 0), LK, sum(1 for v in lk.values() if v >= LK)))


def cmd_paused():
    d = json.load(open(PAUSED))
    items = [{k: x[k] for k in ('id', 'title', 'price', 'created', 'thumb', 'note')} for x in d['items']]
    r = api({'action': 'mrextra', 'paused': items})
    print('送りました：公開停止中の候補 %d点' % r.get('paused', 0))


def cmd_pcheck(mid):
    """公開停止中の候補を再出品する直前の確かめ。12/8 に「どこでも売れていない」と確かめた後に売れていないか"""
    d = json.load(open(PAUSED))
    x = next((y for y in d['items'] if y['id'] == mid), None)
    if not x:
        print('STOP 公開停止中の候補の一覧にありません'); return
    # ラクマに出ている物：ラクマの最新の一覧で、売れた・消えたになっていないか
    if x.get('rk'):
        R0 = json.load(open(B + 'rakuma_snap/items.json'))
        last = max(v.get('lastSeen', '') for v in R0.values())
        v = R0.get(x['rk']) or {}
        if v.get('soldSeen'):
            print('STOP ラクマで売れています'); return
        if v.get('lastSeen') != last or v.get('missing'):
            print('STOP ラクマの出品が無くなっています（売れたかもしれません）'); return
    # 12/8 より後の売上に、名前の近い物がないか
    sys.path.insert(0, HERE)
    import cloud_get
    c = cloud_get.get_cloud(max_age=600)
    t = norm(x['title'])
    for s in c.get('sales') or []:
        s = s.get('data', s)
        when = str(s.get('date') or s.get('soldAt') or s.get('createdAt') or '')
        if when < '2026-12-08':
            continue
        raw = s.get('mailTitle') or s.get('productName') or ''
        if re.search(r'まとめ|\d点', raw):
            # まとめ売りは題名から中身が分からない（12/8 に3点がまとめ売りの中で売れていた）。中身を確かめるまで出さない
            print('STOP 12/8 より後に、まとめ売り（%s）が売れています。中身を確かめてから出してください' % raw[:30]); return
        st = norm(raw)
        if st and difflib.SequenceMatcher(None, t, st).ratio() >= 0.7:
            print('STOP 12/8 より後に、名前の近い物が売れています（%s）' % (s.get('mailTitle') or s.get('productName'))[:40]); return
    print('OK 公開停止中の候補（12/8 にどこでも売れていないと確かめた物。その後の売上・ラクマにも見当たりません）')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'likesjs':
        print(LIKESJS)
    elif cmd == 'likesread':
        print(LIKESREAD)
    elif cmd == 'likes':
        cmd_likes(sys.argv[2])
    elif cmd == 'paused':
        cmd_paused()
    elif cmd == 'pcheck':
        cmd_pcheck(sys.argv[2])
    else:
        print(__doc__)
