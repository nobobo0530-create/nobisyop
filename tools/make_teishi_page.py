#!/usr/bin/env python3
"""メルカリで「公開停止中」のまま再出品していない物の一覧ページ（public/teishi.html）を作る。読み取り専用。
元データ: ~/Documents/nobushop_mail/listings/pause_1129/final.json（final.py が作る）と mercari_mypage_1129.json"""
import json,os,pickle,html
B=os.path.expanduser('~/Documents/nobushop_mail/'); D=B+'listings/pause_1129/'
F=json.load(open(D+'final.json'))
my=json.load(open(B+'listings/mercari_mypage_1129.json')); P={x['id']:x for x in my['stopped']}
R0=json.load(open(B+'rakuma_snap/items.json')); res=pickle.load(open(D+'res2.pkl','rb'))
hide=F['hide']; notes=F['notes']; cands=F['cands']
vis=lambda L:sorted([i for i in L if i not in hide],key=lambda i:-P[i]['price'])
def anote(i):
    r=R0.get((res.get(i) or {}).get('rl_h')) or {}
    base='ラクマでは販売中（¥{:,}）'.format(int(r['price'])) if (res.get(i) or {}).get('rl') and r.get('price') else 'ラクマでは販売中'
    return base+(' ／ '+notes[i] if notes.get(i) else '')
def card(i,note):
    x=P[i]; cs=''
    if cands.get(i):
        cs='<div class="cs"><div class="cl">似ている物</div>'+''.join('<div class="c"><img loading="lazy" src="%s" alt=""><div><b>%s</b><br>%s</div></div>'%(html.escape(c['img']),html.escape(c['label']),html.escape(c['title'][:44])) for c in cands[i])+'</div>'
    return ('<div class="card"><div class="row"><span class="ph"><img loading="lazy" src="https://static.mercdn.net/thumb/item/webp/%s_1.jpg" alt=""></span>'
            '<div class="body"><div class="t">%s</div><div class="meta"><b>¥%s</b><span>%sに出品</span></div><div class="nt">%s</div></div></div>%s</div>')%(i,html.escape(x['title']),format(x['price'],','),html.escape(x['when']),html.escape(note),cs)
def sec(title,ids,desc,nf):
    return '<h2><span>%s</span><span>%d点</span></h2><p class="note">%s<br>止めた時の値段の合計：¥%s</p>%s'%(title,len(ids),desc,format(sum(P[i]['price'] for i in ids),','),''.join(card(i,nf(i)) for i in ids))
A=vis(F['A']); Bn=vis(F['B']); Q=vis(F['Q'])
B1=[i for i in Bn if P[i]['when']!='半年以上前']; B2=[i for i in Bn if P[i]['when']=='半年以上前']
bn=lambda i:notes.get(i) or '今の出品にも売上にも見当たりません'
qn=lambda i:notes.get(i) or ('下の物と似ていて、同じ物か決められませんでした' if cands.get(i) else '似た物があり、決められませんでした')
page='''<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex"><title>メルカリ 停止中の見直し</title><style>
:root{--bg:#f2f2f7;--card:#fff;--ink:#111;--sub:#6b7280;--line:#e5e7eb;--accent:#e84040}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#1b1e25;--ink:#f3f4f6;--sub:#9ca3af;--line:#2c313c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Hiragino Sans","Noto Sans JP",sans-serif;-webkit-text-size-adjust:100%%}
header{position:sticky;top:0;z-index:5;background:var(--bg);padding:calc(10px + env(safe-area-inset-top)) 16px 10px;border-bottom:1px solid var(--line)}
h1{font-size:19px;margin:0}.note{font-size:12.5px;color:var(--sub);margin:4px 0 10px;line-height:1.5}
main{padding:8px 16px calc(40px + env(safe-area-inset-bottom));max-width:720px;margin:0 auto}
h2{font-size:15px;margin:22px 0 4px;display:flex;justify-content:space-between}
.card{display:flex;gap:12px;background:var(--card);border-radius:14px;padding:10px;margin-bottom:10px;border:1px solid var(--line)}
.ph{flex:0 0 96px;width:96px;height:96px;border-radius:10px;overflow:hidden;background:var(--line);display:block}.ph img{width:100%%;height:100%%;object-fit:cover;display:block}
.body{flex:1;min-width:0}.t{font-size:14px;font-weight:700;line-height:1.4;word-break:break-all;-webkit-user-select:text;user-select:text}
.meta{font-size:12px;color:var(--sub);margin:4px 0;display:flex;gap:10px;flex-wrap:wrap}.meta b{color:var(--accent);font-size:14px}.nt{font-size:12px;color:var(--sub)}
.sum{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;font-size:13.5px;line-height:1.7;margin-top:10px}
.card{display:block}.row{display:flex;gap:12px}
.cs{margin-top:8px;padding-top:8px;border-top:1px dashed var(--line)}.cl{font-size:11px;color:var(--sub);margin-bottom:4px}
.c{display:flex;gap:8px;align-items:center;font-size:11.5px;color:var(--sub);margin-bottom:6px;line-height:1.4}.c img{flex:0 0 60px;width:60px;height:60px;object-fit:cover;border-radius:8px;background:var(--line)}.c b{color:var(--ink)}
</style></head><body><header><h1>メルカリ 停止中の見直し</h1><div class="note">%s 時点。値段は停止した時のメルカリの値段です。</div></header><main>
<div class="sum">停止中 <b>%d件</b> の内訳<br>・売れている（消してよい）：%d件<br>・今メルカリで販売中（古い方が残っているだけ）：%d件<br>・再出品もれの候補（下の①②）：<b>%d点</b><br>・決められなかった物（下の③）：%d点<br><span style="color:var(--sub);font-size:12px">同じ物の出品が2つ止まっている物は、1点に数えています。</span></div>
%s%s%s%s</main></body></html>'''%(my['at'],len(P),F['sold'],F['rel'],len(A)+len(Bn),len(Q),
 sec('① ラクマには出ている・メルカリに無い',A,'まだ売れていません。メルカリで再開してよい物です。',anote),
 sec('② どこにも出ていない（この半年に出品）',B1,'今の出品・売上・ラクマ・ヤフオクと、写真と名前で見比べて見当たらなかった物です。売上の記録がそろっている時期なので、手元にあれば再出品もれです。',bn),
 sec('② どこにも出ていない（半年以上前に出品）',B2,'同じく見当たらなかった物です。ただし今年2月より前にラクマ・ヤフオクで売れた物は記録が無いため、混ざっている可能性があります。',bn),
 sec('③ 似た物があって決められない',Q,'毛皮と黒いナイロンバッグが中心です。似ている物の写真を下に並べたので、同じ物かどうか見てください。同じなら再出品は不要です。',qn))
open(os.path.join(os.path.dirname(__file__),'..','public','teishi.html'),'w').write(page)
print('A',len(A),'B1',len(B1),sum(P[i]['price'] for i in B1),'B2',len(B2),sum(P[i]['price'] for i in B2),'Q',len(Q),'sold',F['sold'],'rel',F['rel'],'total',len(P))
