#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""元の値を直した時に、そこから作られる値が取り残されていないかを見る（読むだけ。2026-12-04 作成）。

きっかけ：9/30 に送料を均等に分け直した時、仕入れ値だけ変えて管理番号をそのままにした。
アプリは「番号の金額が今の仕入れ値と違う＝手で付けた番号」と見て、出品日を入れても番号を変えなかった。
同じ日に、売上側の仕入れ値が 0 のまま（在庫には後から金額が入った）で利益が多く出ていた売上も1件見つかった。

  python3 tools/derived_check.py            保存済みの写し（10分以内）を使う。古ければ全件を1回読む
  python3 tools/derived_check.py --cache    写しのファイルだけを読む（ほかの作業が全件を読んでいる時はこちら）

見る所
  1. 管理番号の金額・出品日が、今の仕入れ値・出品日と合っているか（売れていない物。出品中は数だけ）
  2. 分割したまとめの番号（親番号-枝番-出品日-金額）が今の値と合っているか
  3. 仕入れ値と、内訳の合計（purchaseCost.totalTaxIn）が合っているか
  4. 紐付いた売上の仕入れ値・利益が、在庫の仕入れ値と合っているか
  5. 送料が入っている売上の利益が、送料を引いてあるか
"""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cloud_get


def n(v):
    try:
        return int(round(float(v)))
    except Exception:
        return None


def ldpart(ld):
    """番号の出品日の所。2027年からは年も入れる（270102）。2026年までは MMDD、未出品は 0000（2027-01-02 ユーザー指定。アプリの generateMgmtNo と同じ）"""
    d = (ld or '').replace('-', '')[:8]
    return '0000' if not d else d[2:] if d >= '20270101' else d[4:]


def gen(pd, ld, p):
    return f"{pd.replace('-', '')[2:]}-{ldpart(ld)}-{p // 100}-{p % 100:02d}"


def main():
    if '--cache' in sys.argv:
        d = json.load(open('/tmp/nobushop_cloud_cache.json'))
    else:
        d = cloud_get.get_cloud(max_age=600)
    d = d.get('data', d)
    inv = d['inventory']
    by = {i['id']: i for i in inv}
    out = {'番号の金額か出品日が古い（直せる）': [], '番号が古い（出品中。ページに番号があるかもしれない）': [],
           '分割まとめの番号ずれ': [], '仕入れ値と内訳の合計が違う': [], '売上の仕入れ値が在庫と違う': [], '売上の利益が仕入れ値を引いていない': [],
           '売上の利益が送料を引いていない': [], '売上に結びついているのに在庫が売却済でない': []}
    for i in inv:
        p = n(i.get('purchasePrice'))
        if p is None:
            continue
        pc = i.get('purchaseCost') or {}
        if isinstance(pc, dict) and pc.get('totalTaxIn') is not None and n(pc.get('totalTaxIn')) != p:
            out['仕入れ値と内訳の合計が違う'].append((i.get('productName') or '')[:24] + f' ¥{p}／内訳 {pc.get("totalTaxIn")}')
        if i.get('status') == 'sold':
            continue
        no = i.get('mgmtNo') or ''
        nm = (i.get('productName') or '')[:24]
        if i.get('lotNo') and n(i.get('lotBranch')):
            ld = ldpart(i.get('listDate'))
            want = f"{i['lotNo']}-{n(i['lotBranch']):02d}-{ld}-{p // 100}-{p % 100:02d}"
            if no != want:
                out['分割まとめの番号ずれ'].append(f'{nm} {no} → {want}')
            continue
        pd = i.get('purchaseDate') or ''
        if not no or not pd or p <= 0:
            continue
        base = re.sub(r'-[A-Z]$', '', no)
        m = re.match(r'^(\d{6})-(\d{4}|\d{6})-\d+-\d{2,}$', base)
        if not m or m.group(1) != pd.replace('-', '')[2:]:
            continue  # 手で付けた番号・昔の形は見ない
        ld4 = (i.get('listDate') or '').replace('-', '')[4:]
        if m.group(2) not in ('0000', ld4, ldpart(i.get('listDate'))):
            continue  # 別の出品日が入った番号は、手で付けた物として見ない
        want = gen(pd, i.get('listDate'), p)
        if base == want:
            continue
        if i.get('status') == 'listed':
            # 出品中で金額が合っている 0000 の番号は、出品ページにその番号を書いてあるのでそのままでよい（2026-11-22 の決まり）。金額まで違う物だけ数える
            if base != gen(pd, '', p):
                out['番号が古い（出品中。ページに番号があるかもしれない）'].append(f'{nm} {no} → {want}')
        else:
            out['番号の金額か出品日が古い（直せる）'].append(f'{nm} {no} → {want}')
    for s in d['sales']:
        i = by.get(s.get('inventoryId') or '')
        if not i:
            continue
        ip = n(i.get('purchasePrice')) or 0
        nm = f"{s.get('saleDate')} {s.get('platform')} ¥{s.get('salePrice')} {(i.get('productName') or '')[:18]}"
        # 売れた在庫を編集で保存すると「出品中」に戻ることがあった（2026-12-14 追加。アプリは同じ日に直した）
        if i.get('status') != 'sold':
            out['売上に結びついているのに在庫が売却済でない'].append(f"{nm}（在庫の状態 {i.get('status')}）")
        if s.get('purchasePrice') is not None and n(s.get('purchasePrice')) != ip:
            out['売上の仕入れ値が在庫と違う'].append(f"{nm}（売上側 {s.get('purchasePrice')}／在庫 {ip}）")
        net, pr = n(s.get('netAmount')), n(s.get('profit'))
        if pr is not None and ip > 0:
            plain = round((n(s.get('salePrice')) or 0) * (1 - float(s.get('feeRate') or 0)) - (n(s.get('shipping')) or 0))
            if pr == plain or (net and pr == net):
                out['売上の利益が仕入れ値を引いていない'].append(f'{nm}（利益 {pr}／仕入れ値 {ip}）')
        # 送料が入っているのに利益から引かれていない（2026-12-13 追加。11/18〜22 に送料を後から入れた17件が ¥12,690 多く出ていた）
        sh = n(s.get('shipping')) or 0
        if pr is not None and sh > 0 and net is None and s.get('purchasePrice') is not None:
            price, rate, sp = n(s.get('salePrice')) or 0, float(s.get('feeRate') or 0), n(s.get('purchasePrice')) or 0
            fees = {round(price * rate), int(price * rate)}
            if s.get('fee') is not None:
                fees.add(n(s.get('fee')))
            if pr in {price - f - sp for f in fees} and pr not in {price - f - sh - sp for f in fees}:
                out['売上の利益が送料を引いていない'].append(f'{nm}（利益 {pr}／送料 {sh}）')
    bad = 0
    for k, v in out.items():
        print(f'{k}：{len(v)}件')
        for r in v[:15]:
            print('   ', r)
        if '出品中' not in k:
            bad += len(v)
    print('✓ 直す所なし' if bad == 0 else f'⚠ 直す所 {bad}件')


if __name__ == '__main__':
    main()
