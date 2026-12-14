#!/usr/bin/env python3
"""メルカリの再出品（値下げ予約アプリの「再出品」タブ。2026-12-07 ユーザー要望）。

今の出品を公開停止にして、同じ中身（写真・カテゴリー・状態・配送）を新しく出品し直すための道具。
題名は予約の新しい題名、値段は予約の新しい値段。説明文は、言葉は変えずに並びだけ少し変える。
出品そのものは Claude in Chrome が画面で行う（手順書：~/.claude/scheduled-tasks/mercari-nesage-poll/mrelist.md）。

  python3 mercari_relist.py readjs             編集の画面（/sell/edit/<id>）で動かす JavaScript を出す
                                               （今の出品の中身を、そのタブに覚えさせる。Claude を通さないので説明文が長くても切れない）
  python3 mercari_relist.py photos <id>        写真を Mac に取っておく（出品画面に入れる用）。1行目に枚数、続けて場所を1行ずつ出す
  python3 mercari_relist.py check <id> <管理番号>  ほかのサイトで売れていないかを見る（OK / STOP）。管理番号が無い時は「-」
  python3 mercari_relist.py prepjs             出品の画面（/sell/create）で、状態・配送の方法・ブランドを選ぶ JavaScript を出す（カテゴリーを選んだ後）
  python3 mercari_relist.py fill <予約id> <id>  出品の画面で、題名・説明文・値段・商品の特徴を入れる JavaScript を出す（入れるだけ。押さない）
  python3 mercari_relist.py verifyjs           出品の画面で、入った中身を確かめる JavaScript を出す
  python3 mercari_relist.py done <id> <新しいid>  再出品できた物を控える

決まり：
  - 合言葉は、このスクリプトの中だけで使う。出す JavaScript やファイルには書かない。
  - 売上管理アプリ（在庫・売上）には書き込まない。出品を消すこともしない（古い出品は公開停止まで）。
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
B = os.path.expanduser('~/Documents/nobushop_mail/')
D = B + 'mercari_relist/'
API = 'https://nobisyop.vercel.app/api/nesage'
MID = re.compile(r'^m\d{6,}$')
UA = {'User-Agent': 'Mozilla/5.0'}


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


# 編集の画面で読む。カテゴリー・状態・配送の方法は、画面の文字で持つ（出品の画面で同じ文字を選ぶ）
READJS = (
    r"""(()=>{const q=s=>document.querySelector(s);"""
    r"""const m=location.pathname.match(/^\/sell\/edit\/(m\d+)$/);"""
    r"""if(!m)return JSON.stringify({error:'PAGE 編集の画面ではありません'});"""
    r"""const N=q('input[name=name]'),D=q('textarea[name=description]'),P=q('input[name=price]');"""
    r"""if(!N||!D||!P||!N.value)return JSON.stringify({error:'FORM 入力欄が読めません'});"""
    r"""const near=h=>{const a=q('a[href*="'+h+'"]');if(!a)return[];let p=a.parentElement;"""
    r"""for(let i=0;i<4&&p.parentElement&&p.innerText.replace(/\s+/g,'').length<14;i++)p=p.parentElement;"""
    r"""return p.innerText.split('\n').map(s=>s.trim()).filter(Boolean)};"""
    r"""const skip=['変更する','選択してください','任意','必須'];"""
    r"""const cat=near('/sell/categories').slice(1).filter(s=>skip.indexOf(s)<0);"""
    r"""const cond=near('/sell/conditions').slice(1).filter(s=>skip.indexOf(s)<0)[0]||'';"""
    r"""const ship=near('/sell/shipping_methods').slice(1).filter(s=>skip.indexOf(s)<0)[0]||'';"""
    r"""const brand=near('/sell/brands').slice(1).filter(s=>skip.indexOf(s)<0)[0]||'';"""
    r"""const sel={},dyn=[];document.querySelectorAll('select[name]').forEach(s=>{sel[s.name]=s.value;"""
    r"""if(s.name.indexOf('dynamicAttributes')===0&&s.value)dyn.push(((s.selectedOptions[0]||{}).text||'').slice(0,12))});"""
    r"""const lt=(q('input[name=listingType]:checked')||{}).value||'';"""
    r"""const d=D.value.replace(/\r\n/g,'\n').replace(/\r/g,'\n');let nd=d,how='none';const L=d.split('\n');"""
    r"""const i=L.findIndex(x=>/^[#＃]/.test(x.trim()));"""
    r"""if(i>=0&&i+1<L.length&&/^[#＃]/.test(L[i+1].trim())&&L[i].trim()!==L[i+1].trim())"""
    r"""{const t=L[i];L[i]=L[i+1];L[i+1]=t;nd=L.join('\n');how='tags'}"""
    r"""else{const B=d.split(/\n{2,}/);const ok=s=>s&&!/管理番号/.test(s)&&!/^[【#＃]/.test(s.trim());"""
    r"""if(B.length>=3&&ok(B[0])&&ok(B[1])&&B[0]!==B[1]){const g=d.match(/\n{2,}/)[0];"""
    r"""nd=B[1]+g+B[0]+d.slice(B[0].length+g.length+B[1].length);how='head'}}"""
    r"""if(nd.length!==d.length)return JSON.stringify({error:'DESC 説明文の並べ替えで長さが変わりました'});"""
    r"""const mg=d.match(/管理番号\s*[：:】]*\s*[Dd]?([0-9][0-9A-Za-z\-]*)/g);"""
    r"""const ph=document.querySelectorAll('[data-testid=photo-upload]').length?"""
    r"""[...document.querySelectorAll('img')].filter(e=>/^data:image|^blob:|mercdn/.test(e.src)&&e.naturalWidth>60).length:0;"""
    r"""sessionStorage.setItem('nbMR',JSON.stringify({id:m[1],name:N.value,desc:d,ndesc:nd,how:how,price:P.value,"""
    r"""cat:cat,cond:cond,ship:ship,brand:brand,sel:sel,lt:lt}));"""
    r"""const sb=q('[data-testid=suspend-button]');"""
    r"""return JSON.stringify({id:m[1],title:N.value,price:Number(String(P.value).replace(/[^0-9]/g,'')),descLen:d.length,"""
    r"""descChange:how,cat:cat,cond:cond,ship:ship,brand:brand,attrs:dyn,payer:sel.shippingPayer,area:sel.shippingFromArea,"""
    r"""days:sel.shippingDuration,listingType:lt,photos:ph,suspend:sb?(sb.innerText||'').trim():'',"""
    r"""mgmt:mg?mg[mg.length-1].replace(/^管理番号\s*[：:】]*\s*[Dd]?/,''):''})})()"""
)

# 出品の画面で入れる。写真・カテゴリー・状態・配送の方法は、この前に画面で選んでおく
FILLJS = (
    r"""(()=>{const q=s=>document.querySelector(s);"""
    r"""if(location.pathname!=='/sell/create')return JSON.stringify({error:'PAGE 出品の画面ではありません'});"""
    r"""let M=null;try{M=JSON.parse(sessionStorage.getItem('nbMR')||'null')}catch(e){}"""
    r"""if(!M||M.id!==ID)return JSON.stringify({error:'NODATA 覚えさせた中身がありません（編集の画面で readjs から）'});"""
    r"""const set=(el,v)=>{const pr=el.tagName==='SELECT'?HTMLSelectElement.prototype:"""
    r"""(el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype);el.focus();"""
    r"""Object.getOwnPropertyDescriptor(pr,'value').set.call(el,String(v));"""
    r"""el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur()};"""
    r"""const N=q('input[name=name]'),D=q('textarea[name=description]'),P=q('input[name=price]');"""
    r"""if(!N||!D||!P)return JSON.stringify({error:'FORM 入力欄が見つかりません'});"""
    r"""const old=Number(String(M.price).replace(/[^0-9]/g,''));"""
    r"""if(old&&PRICE*2<old)return JSON.stringify({error:'PRICE 新しい値段（'+PRICE+'円）が今（'+old+'円）の半分より安い'});"""
    r"""const miss=[];Object.keys(M.sel).forEach(k=>{const s=q('select[name="'+k+'"]');"""
    r"""if(!s){if(M.sel[k])miss.push(k.slice(0,26));return}"""
    r"""if(s.value===M.sel[k])return;"""
    r"""if(![...s.options].some(o=>o.value===M.sel[k])){miss.push(k.slice(0,26));return}set(s,M.sel[k])});"""
    r"""if(M.lt){const r=q('input[name=listingType][value="'+M.lt+'"]');if(r&&!r.checked)r.click()}"""
    r"""set(N,TITLE);set(D,M.ndesc);set(P,PRICE);"""
    r"""return JSON.stringify({id:ID,title:N.value,price:P.value,descLen:D.value.length,descSame:D.value===M.ndesc,"""
    r"""descChange:M.how,miss:miss})})()"""
)

# 出品の画面で、状態・配送の方法・ブランドを選ぶ（カテゴリーを選んだ後に動かす。カテゴリーだけは画面を実際に押して選ぶ）
PREPJS = (
    r"""await (async()=>{const q=s=>document.querySelector(s);const W=ms=>new Promise(r=>setTimeout(r,ms));"""
    r"""if(location.pathname!=='/sell/create')return JSON.stringify({error:'PAGE 出品の画面ではありません'});"""
    r"""let M=null;try{M=JSON.parse(sessionStorage.getItem('nbMR')||'null')}catch(e){}"""
    r"""if(!M)return JSON.stringify({error:'NODATA 覚えさせた中身がありません（編集の画面で readjs から）'});"""
    r"""const near=h=>{const a=q('a[href*="'+h+'"]');if(!a)return[];let p=a.parentElement;"""
    r"""for(let i=0;i<4&&p.parentElement&&p.innerText.replace(/\s+/g,'').length<14;i++)p=p.parentElement;"""
    r"""return p.innerText.split('\n').map(s=>s.trim()).filter(Boolean)};"""
    r"""const skip=['変更する','選択してください','任意','必須'];"""
    r"""const cur=h=>near(h).slice(1).filter(s=>skip.indexOf(s)<0);const miss=[];"""
    r"""const first=e=>(e.innerText||'').trim().split('\n')[0].trim();"""
    r"""if(cur('/sell/categories').join('>')!==M.cat.join('>'))return JSON.stringify({error:'CAT カテゴリーが前と違います（先にカテゴリーを選ぶ）'});"""
    r"""if(M.cond&&cur('/sell/conditions')[0]!==M.cond){q('a[href*="/sell/conditions"]').click();await W(2500);"""
    r"""const a=[...document.querySelectorAll('a')].find(e=>first(e)===M.cond);if(a){a.click();await W(2500)}else miss.push('状態')}"""
    r"""if(location.pathname!=='/sell/create'){history.back();await W(2000)}"""
    r"""if(M.ship&&cur('/sell/shipping_methods')[0]!==M.ship){q('a[href*="/sell/shipping_methods"]').click();await W(2500);"""
    r"""const r=[...document.querySelectorAll('input[type=radio][name=selectedShippingMethod]')].find(r=>{let p=r.parentElement;"""
    r"""for(let i=0;i<5&&p&&!p.innerText.trim();i++)p=p.parentElement;return (p?p.innerText:'').split('\n')[0].trim()===M.ship});"""
    r"""const b=[...document.querySelectorAll('button')].find(b=>(b.innerText||'').trim()==='更新する');"""
    r"""if(r&&b){if(!r.checked)r.click();await W(600);b.click();await W(2500)}else miss.push('配送の方法')}"""
    r"""if(location.pathname!=='/sell/create'){history.back();await W(2000)}"""
    r"""if(M.brand&&cur('/sell/brands')[0]!==M.brand){q('a[href*="/sell/brands"]').click();await W(2500);"""
    r"""const si=[...document.querySelectorAll('input')].find(e=>e.placeholder==='ブランド名を検索');"""
    r"""if(si){si.focus();Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(si,M.brand);"""
    r"""si.dispatchEvent(new Event('input',{bubbles:true}));si.dispatchEvent(new Event('change',{bubbles:true}));await W(3000)}"""
    r"""const h=[...document.querySelectorAll('main a')].find(e=>first(e)===M.brand);if(h){h.click();await W(2500)}else miss.push('ブランド')}"""
    r"""if(location.pathname!=='/sell/create'){history.back();await W(2000)}"""
    r"""return JSON.stringify({path:location.pathname,cond:cur('/sell/conditions')[0]||'',ship:cur('/sell/shipping_methods')[0]||'',"""
    r"""brand:cur('/sell/brands')[0]||'',miss:miss})})()"""
)

VERIFYJS = (
    r"""(()=>{const q=s=>document.querySelector(s);"""
    r"""if(location.pathname!=='/sell/create')return JSON.stringify({error:'PAGE 出品の画面ではありません'});"""
    r"""let M=null;try{M=JSON.parse(sessionStorage.getItem('nbMR')||'null')}catch(e){}"""
    r"""if(!M)return JSON.stringify({error:'NODATA'});"""
    r"""const near=h=>{const a=q('a[href*="'+h+'"]');if(!a)return[];let p=a.parentElement;"""
    r"""for(let i=0;i<4&&p.parentElement&&p.innerText.replace(/\s+/g,'').length<14;i++)p=p.parentElement;"""
    r"""return p.innerText.split('\n').map(s=>s.trim()).filter(Boolean)};"""
    r"""const skip=['変更する','選択してください','任意','必須'];"""
    r"""const f=h=>near(h).slice(1).filter(s=>skip.indexOf(s)<0);"""
    r"""const cat=f('/sell/categories'),cond=f('/sell/conditions')[0]||'',ship=f('/sell/shipping_methods')[0]||'',"""
    r"""brand=f('/sell/brands')[0]||'';const bad=[];"""
    r"""Object.keys(M.sel).forEach(k=>{const s=q('select[name="'+k+'"]');if((s?s.value:'')!==M.sel[k])bad.push(k.slice(0,26))});"""
    r"""const lt=(q('input[name=listingType]:checked')||{}).value||'';"""
    r"""const ph=[...document.querySelectorAll('img')].filter(e=>/^data:image|^blob:|mercdn/.test(e.src)&&e.naturalWidth>60).length;"""
    r"""const b=q('[data-testid=list-item-button]');"""
    r"""const err=[...document.querySelectorAll('[class*=rror],[role=alert]')].filter(e=>e.offsetParent!==null&&e.innerText.trim())"""
    r""".map(e=>e.innerText.trim().slice(0,40)).slice(0,4);"""
    r"""return JSON.stringify({title:q('input[name=name]').value,price:q('input[name=price]').value,"""
    r"""descSame:q('textarea[name=description]').value===M.ndesc,catSame:cat.join('>')===M.cat.join('>'),cat:cat,"""
    r"""condSame:cond===M.cond,cond:cond,shipSame:ship===M.ship,ship:ship,brandSame:brand===M.brand,brand:brand,"""
    r"""selDiff:bad,ltSame:lt===M.lt,photos:ph,button:!!b&&!b.disabled&&b.offsetParent!==null,err:err})})()"""
)


def cmd_photos(mid):
    """写真を1枚目から順に取る（無くなる所まで。20枚まで）。1行目に枚数、続けて場所を1行ずつ出す"""
    assert MID.match(mid), '商品IDの形が違う'
    d = D + mid + '/'
    os.makedirs(d, exist_ok=True)
    paths = []
    for k in range(1, 21):
        p = d + '%02d.jpg' % k
        if not (os.path.exists(p) and os.path.getsize(p) > 2000):
            url = 'https://static.mercdn.net/item/detail/orig/photos/%s_%d.jpg' % (mid, k)
            try:
                b = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40).read()
            except urllib.error.HTTPError:
                break
            except Exception as e:  # noqa: BLE001
                sys.exit('ERROR 写真 %d枚目が取れません（%s）' % (k, e))
            if len(b) < 2000:
                break
            open(p, 'wb').write(b)
        paths.append(p)
    if not paths:
        sys.exit('ERROR 写真が1枚も取れません')
    print('PHOTOS %d' % len(paths))
    print('\n'.join(paths))


def cmd_check(mid, mgmt):
    if mid in load(D + 'relisted.json', {}):
        print('STOP もう再出品した物です'); return
    if mgmt in ('', '-'):
        print('OK 説明文に管理番号が無いので、在庫とは照らせませんでした（メルカリで出品中の物なので進めてよい）'); return
    sys.path.insert(0, HERE)
    import yahoo_relist as Y
    st, why, _look = Y.stock_state(mgmt, '', '')
    if st == 'sold':
        print('STOP ' + why)
    elif st == 'amb':
        print('STOP %s。メルカリの画面から手で出し直してください' % why)
    else:
        print('OK ' + (why if st == 'ok' else '在庫に同じ管理番号の物は見つかりませんでした（メルカリで出品中の物なので進めてよい）'))


def cmd_fill(rid, mid):
    assert MID.match(mid), '商品IDの形が違う'
    rv = next((r for r in (api('GET').get('reservations') or []) if str(r.get('id')) == str(rid)), None)
    if not rv or rv.get('kind') != 'mrelist':
        sys.exit('ERROR その予約が見つかりません')
    it = next((x for x in rv.get('items') or [] if x.get('id') == mid), None)
    if not it:
        sys.exit('ERROR 予約にその商品がありません')
    title, price = str(it.get('ntitle') or '').strip(), int(it.get('nprice') or 0)
    if not (1 <= len(title) <= 40 and 300 <= price <= 9999999):
        sys.exit('ERROR 予約の題名か値段が読めません')
    J = lambda x: json.dumps(x, ensure_ascii=False)  # noqa: E731
    print('(()=>{const ID=%s,TITLE=%s,PRICE=%d;return %s})()' % (J(mid), J(title), price, FILLJS))


def cmd_fillraw(mid, title, price):
    """予約を通さずに、題名と値段を直に渡す（ChatGPT 白抜きの実験用。2026-12-14）"""
    assert MID.match(mid), '商品IDの形が違う'
    title, price = str(title).strip(), int(price)
    if not (1 <= len(title) <= 40 and 300 <= price <= 9999999):
        sys.exit('ERROR 題名か値段が読めません')
    J = lambda x: json.dumps(x, ensure_ascii=False)  # noqa: E731
    print('(()=>{const ID=%s,TITLE=%s,PRICE=%d;return %s})()' % (J(mid), J(title), price, FILLJS))


def cmd_done(mid, newid):
    assert MID.match(mid) and (newid == '-' or MID.match(newid))
    done = load(D + 'relisted.json', {})
    done[mid] = {'new': None if newid == '-' else newid, 'at': datetime.now().strftime('%Y-%m-%d %H:%M')}
    os.makedirs(D, exist_ok=True)
    json.dump(done, open(D + 'relisted.json', 'w'), ensure_ascii=False, indent=1)
    print('控えました（再出品済み %d点）' % len(done))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'readjs':
        print(READJS)
    elif cmd == 'photos':
        cmd_photos(sys.argv[2])
    elif cmd == 'check':
        cmd_check(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '-')
    elif cmd == 'fill':
        cmd_fill(sys.argv[2], sys.argv[3])
    elif cmd == 'fillraw':
        cmd_fillraw(sys.argv[2], sys.argv[3], sys.argv[4])
    elif cmd == 'prepjs':
        print(PREPJS)
    elif cmd == 'verifyjs':
        print(VERIFYJS)
    elif cmd == 'done':
        cmd_done(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '-')
    else:
        print(__doc__)
