#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""メルカリの「5%値下げリスト」のページ（public/nesage.html）を作り直す。読むだけ・クラウドには触らない。
  python3 tools/make_nesage_page.py
もとデータ：~/Documents/nobushop_mail/listings/nesage_items.json
  （組み込みブラウザで読んだ出品者一覧・新しい順の並びのまま。items = [{id, price, title, fur, dropped?}]。0番がいちばん上）
ページの中身：出品が古い順（一覧の下にある物から）に、今の値段 → 5%引きの値段を出す。
  ボタンを押すと新しい値段をコピーして、その商品の編集画面（メルカリ）を開く。値段の入力と「変更する」はユーザーが押す。
  このページはメルカリを操作しない（2026-11-30：自動で値段を変える形は、アカウントの利用制限のおそれがあるので作らない）。
5%引きの値段：今の値段×0.95 を、1万円以上は100円単位・1万円未満は10円単位で切り捨て（必ず5%以上の値下げになる）。
  2026-11-30 の実験：5.0〜5.2%の値下げ5点が、5点とも「新しい順」の一番上に上がった。5%未満は138点中13点だけ。
「済み」の印はその端末にだけ覚える（無くても動く）。
作り直したら git add public/nesage.html → commit → push で公開。
"""
import json, os, re

SRC = os.path.expanduser('~/Documents/nobushop_mail/listings/nesage_items.json')
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'public', 'nesage.html')


def new_price(p):
    x = int(p * 95 // 100)
    unit = 100 if p >= 10000 else 10
    x = x // unit * unit
    return max(x, 300)   # メルカリの最低価格は300円


d = json.load(open(SRC, encoding='utf-8'))
items = []
for k, v in enumerate(d['items']):
    p = int(v['price'])
    n = new_price(p)
    if n >= p:
        continue   # これ以上下げられない物は出さない
    it = {'i': v['id'], 't': re.sub(r'\s+', ' ', v.get('title') or '').strip(), 'p': p, 'n': n, 'f': 1 if v.get('fur') else 0, 'k': k}
    if v.get('dropped'):
        dd = v['dropped']
        it['d'] = str(int(dd[5:7])) + '/' + str(int(dd[8:10]))
    assert (p - n) * 100 >= p * 5, (v['id'], p, n)   # 必ず5%以上
    items.append(it)
data = json.dumps({'at': d.get('scannedAt') or '', 'items': items}, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')

HTML = r'''<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
<title>5%値下げリスト</title>
<style>
:root{--bg:#f2f2f7;--card:#fff;--ink:#111;--sub:#6b7280;--line:#e5e7eb;--accent:#e84040;--chip:#fff;--chipOn:#1e293b;--chipOnInk:#fff;--ok:#16a34a}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#1b1e25;--ink:#f3f4f6;--sub:#9ca3af;--line:#2c313c;--chip:#1b1e25;--chipOn:#f3f4f6;--chipOnInk:#111;--ok:#4ade80}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Hiragino Sans","Noto Sans JP",sans-serif;-webkit-text-size-adjust:100%}
header{position:sticky;top:0;z-index:5;background:var(--bg);padding:calc(10px + env(safe-area-inset-top)) 16px 10px;border-bottom:1px solid var(--line)}
.top{display:flex;align-items:baseline;justify-content:space-between;gap:8px}
h1{font-size:20px;margin:0}
.back{font-size:14px;color:var(--accent);text-decoration:none;font-weight:700;white-space:nowrap}
.note{font-size:12px;color:var(--sub);margin:4px 0 8px;line-height:1.5}
.chips{display:flex;gap:8px;margin-bottom:8px}
.chip{flex:1;min-height:40px;border-radius:10px;border:1.5px solid var(--line);background:var(--chip);color:var(--ink);font-size:14px;font-weight:700}
.chip.on{background:var(--chipOn);color:var(--chipOnInk);border-color:var(--chipOn)}
.chip.sm{font-size:12.5px;min-height:36px}
#q{width:100%;min-height:42px;border-radius:10px;border:1.5px solid var(--line);background:var(--card);color:var(--ink);font-size:16px;padding:6px 12px}
main{padding:8px 16px calc(40px + env(safe-area-inset-bottom));max-width:720px;margin:0 auto}
.card{display:flex;gap:12px;background:var(--card);border-radius:14px;padding:10px;margin-bottom:10px;border:1px solid var(--line)}
.card.done{opacity:.55}
.ph{flex:0 0 84px;width:84px;height:84px;border-radius:10px;overflow:hidden;background:var(--line);display:block}
.ph img{width:100%;height:100%;object-fit:cover;display:block}
.body{flex:1;min-width:0}
.t{font-size:13.5px;font-weight:700;line-height:1.4;word-break:break-all;-webkit-user-select:text;user-select:text}
.no{display:inline-block;min-width:1.6em;margin-right:6px;font-size:12px;font-weight:800;color:var(--sub);font-variant-numeric:tabular-nums}
.pr{margin:6px 0 2px;font-size:13px;color:var(--sub);font-variant-numeric:tabular-nums}
.pr b{color:var(--accent);font-size:20px;font-weight:800;margin-left:2px}
.pr s{color:var(--sub)}
.sub{font-size:12px;color:var(--sub);margin-bottom:8px}
.btns{display:flex;gap:8px;margin-top:6px}
.btn{flex:1;min-height:44px;border-radius:10px;border:1.5px solid var(--line);background:var(--card);color:var(--ink);font-size:12.5px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;text-decoration:none;padding:4px 6px;text-align:center}
.btn.go{background:var(--accent);border-color:var(--accent);color:#fff;font-size:14px}
.btn.ok.on{background:var(--ok);border-color:var(--ok);color:#fff}
.tag{display:inline-block;font-size:11px;font-weight:700;color:#166534;background:#dcfce7;border-radius:6px;padding:1px 6px;margin-bottom:4px}
#toast{position:fixed;left:50%;bottom:calc(24px + env(safe-area-inset-bottom));transform:translateX(-50%);background:rgba(17,17,17,.9);color:#fff;padding:10px 16px;border-radius:99px;font-size:14px;max-width:86vw;opacity:0;transition:opacity .2s;pointer-events:none;z-index:9;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#toast.on{opacity:1}
.empty{color:var(--sub);text-align:center;padding:40px 0;font-size:14px}
.more{width:100%;min-height:46px;border-radius:12px;border:1.5px solid var(--line);background:var(--card);color:var(--ink);font-size:14px;font-weight:700;margin:6px 0 20px}
</style>
</head>
<body>
<header>
  <div class="top"><h1>5%値下げリスト <span id="cnt" style="font-size:14px;color:var(--sub);font-weight:600"></span></h1><a class="back" href="/">← アプリへ</a></div>
  <div class="note" id="note"></div>
  <div class="chips">
    <button class="chip on" data-f="fur">毛皮</button>
    <button class="chip" data-f="other">毛皮以外</button>
    <button class="chip" data-f="all">すべて</button>
  </div>
  <div class="chips">
    <button class="chip sm on" id="todo">まだの物だけ</button>
    <button class="chip sm" id="rev">新しい出品から</button>
  </div>
  <input id="q" type="search" placeholder="タイトルでしぼる" autocomplete="off">
</header>
<main id="list"></main>
<div id="toast"></div>
<script id="data" type="application/json">__DATA__</script>
<script>
(function(){
  var D = JSON.parse(document.getElementById('data').textContent);
  var KEY = 'nesage-done-' + D.at;   // 読み直した版ごとに「済み」をやり直す
  var done = {};
  try { done = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { done = {}; }
  function save(){ try { localStorage.setItem(KEY, JSON.stringify(done)); } catch (e) {} }
  var mode = 'fur', q = '', todoOnly = true, rev = false, shown = 40;
  var list = document.getElementById('list'), toastEl = document.getElementById('toast'), tm;
  document.getElementById('note').textContent = D.at + ' 時点 ／ 赤いボタンで新しい値段をコピーして編集画面を開きます。値段を貼り付けて「変更する」を押してください ／ 値段は必ず5%以上の値下げになるよう切り捨て';
  function toast(s){ toastEl.textContent = s; toastEl.className = 'on'; clearTimeout(tm); tm = setTimeout(function(){ toastEl.className = ''; }, 2200); }
  function copy(text){
    function fb(){ var ta = document.createElement('textarea'); ta.value = text; ta.style.cssText = 'position:fixed;opacity:0;top:0;left:0;width:1px;height:1px'; document.body.appendChild(ta); ta.focus(); ta.select(); var ok = false; try { ok = document.execCommand('copy'); } catch(e){} document.body.removeChild(ta); return ok; }
    if (navigator.clipboard && navigator.clipboard.writeText) { return navigator.clipboard.writeText(text).then(function(){ return true; }, function(){ return fb(); }); }
    return Promise.resolve(fb());
  }
  function el(tag, cls, text){ var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function isDone(x){ return !!(x.d || done[x.i]); }
  function yen(n){ return '¥' + n.toLocaleString(); }
  function render(){
    var kw = q.trim().toLowerCase();
    var base = D.items.filter(function(x){
      if (mode === 'fur' && !x.f) return false;
      if (mode === 'other' && x.f) return false;
      if (kw && x.t.toLowerCase().indexOf(kw) < 0) return false;
      return true;
    });
    var nDone = base.filter(isDone).length;
    var rows = base.filter(function(x){ return !(todoOnly && isDone(x)); });
    rows.sort(function(a, b){ return rev ? a.k - b.k : b.k - a.k; });   // 既定は、一覧の下にある物（出品が古い物）から
    document.getElementById('cnt').textContent = '済み ' + nDone + ' / ' + base.length + '点';
    list.textContent = '';
    if (!rows.length) { list.appendChild(el('div', 'empty', todoOnly && base.length ? '全部済みです' : '当てはまる出品がありません')); return; }
    var frag = document.createDocumentFragment();
    rows.slice(0, shown).forEach(function(x, idx){
      var dn = isDone(x);
      var card = el('div', 'card' + (dn ? ' done' : ''));
      var a = el('a', 'ph'); a.href = 'https://jp.mercari.com/item/' + x.i; a.target = '_blank'; a.rel = 'noopener noreferrer';
      var img = document.createElement('img'); img.loading = 'lazy'; img.alt = ''; img.src = 'https://static.mercdn.net/thumb/item/webp/' + x.i + '_1.jpg'; a.appendChild(img); card.appendChild(a);
      var body = el('div', 'body');
      if (x.d) body.appendChild(el('div', 'tag', x.d + ' に値下げ済み'));
      var tt = el('div', 't'); tt.appendChild(el('span', 'no', (idx + 1) + '.')); tt.appendChild(document.createTextNode(x.t)); body.appendChild(tt);
      var pr = el('div', 'pr'); pr.appendChild(el('s', null, yen(x.p))); pr.appendChild(document.createTextNode(' → ')); pr.appendChild(el('b', null, yen(x.n))); body.appendChild(pr);
      body.appendChild(el('div', 'sub', '−' + (x.p - x.n).toLocaleString() + '円（' + ((x.p - x.n) / x.p * 100).toFixed(1) + '%）／上から ' + (x.k + 1) + ' 番目'));
      var go = el('a', 'btn go', '💴 ' + x.n.toLocaleString() + ' をコピー → 編集へ'); go.href = 'https://jp.mercari.com/sell/edit/' + x.i; go.target = '_blank'; go.rel = 'noopener noreferrer';
      go.addEventListener('click', function(){ copy(String(x.n)).then(function(ok){ toast(ok ? '📋 ' + x.n.toLocaleString() + ' をコピーしました' : 'コピーできませんでした。値段は ' + x.n.toLocaleString() + ' です'); }); });
      var r1 = el('div', 'btns'); r1.appendChild(go); body.appendChild(r1);
      var b1 = el('button', 'btn', '📋 タイトル'); b1.addEventListener('click', function(){ copy(x.t).then(function(ok){ toast(ok ? '📋 タイトルをコピーしました' : 'コピーできませんでした'); }); });
      var b2 = el('button', 'btn ok' + (dn ? ' on' : ''), x.d ? '✓ 値下げ済み' : dn ? '✓ 済み（戻す）' : '✓ 済みにする');
      if (x.d) b2.disabled = true;
      else b2.addEventListener('click', function(){ if (done[x.i]) delete done[x.i]; else done[x.i] = 1; save(); render(); });
      var r2 = el('div', 'btns'); r2.appendChild(b1); r2.appendChild(b2); body.appendChild(r2);
      card.appendChild(body); frag.appendChild(card);
    });
    list.appendChild(frag);
    if (rows.length > shown) { var m = el('button', 'more', 'つづきを見る（あと ' + (rows.length - shown) + '点）'); m.addEventListener('click', function(){ shown += 40; render(); }); list.appendChild(m); }
  }
  Array.prototype.forEach.call(document.querySelectorAll('.chip[data-f]'), function(c){
    c.addEventListener('click', function(){ mode = c.getAttribute('data-f'); shown = 40; Array.prototype.forEach.call(document.querySelectorAll('.chip[data-f]'), function(o){ o.className = 'chip' + (o === c ? ' on' : ''); }); render(); window.scrollTo(0, 0); });
  });
  var todoBtn = document.getElementById('todo'), revBtn = document.getElementById('rev');
  todoBtn.addEventListener('click', function(){ todoOnly = !todoOnly; todoBtn.className = 'chip sm' + (todoOnly ? ' on' : ''); shown = 40; render(); });
  revBtn.addEventListener('click', function(){ rev = !rev; revBtn.className = 'chip sm' + (rev ? ' on' : ''); shown = 40; render(); window.scrollTo(0, 0); });
  document.getElementById('q').addEventListener('input', function(e){ q = e.target.value; shown = 40; render(); });
  render();
})();
</script>
</body>
</html>
'''
open(OUT, 'w', encoding='utf-8').write(HTML.replace('__DATA__', data))
fur = sum(x['f'] for x in items)
dn = sum(1 for x in items if x.get('d'))
print(f'{OUT} を作りました：{len(items)}点（毛皮 {fur}点・毛皮以外 {len(items) - fur}点・値下げ済み {dn}点）／{d.get("scannedAt")} 時点／{os.path.getsize(OUT):,} バイト')
