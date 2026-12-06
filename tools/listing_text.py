#!/usr/bin/env python3
"""売上管理アプリ（public/js/app.js）と同じ決まりで、出品文と管理番号を Mac で作る（2026-12-06 メルカリ下書きアプリ用）。
app.js から必要な関数をそのまま切り出し、Mac の JavaScript（osascript -l JavaScript）で動かす。node は不要。
アプリ側の出品文を直せば、ここも自動で同じになる。

  from listing_text import build
  build(item, inventory, list_date='2026-12-06', divisor=100) -> {'mgmtNo':..., 'text':..., 'listDate':...}

  python3 listing_text.py <在庫id> [出品日]   … 試しに出す（読むだけ）
"""
import json, os, re, subprocess, sys, tempfile

APP = os.path.expanduser('~/nobushop-pwa/public/js/app.js')
NAMES = ['getHashtag', 'generateMgmtNo', 'mgmtNoParts', 'mgmtSiblingSuffix', 'mgmtNoDedupe', 'isLotItem', 'lotMgmtNo', 'mgmtNoFor', 'mgmtNoAfterChange',
         'MEASURE_TYPES', 'MEASURE_CLOTH_FIELDS', 'MEASURE_BAG_FIELDS', 'measureIsCloth', 'measureTypeFromCategory', 'cleanMeasureNum', 'getMeasure',
         'measureStrapText', 'measureEntries', 'LD_STATES', 'LD_CLOTH_LABEL', 'ldDefaults', 'buildListingText']


def _extract():
    src = open(APP, encoding='utf-8').read()
    out = []
    for n in NAMES:
        m = re.search(r'^const %s = ' % re.escape(n), src, re.M)
        if not m:
            raise SystemExit('app.js に %s が見つかりません（アプリの作りが変わった）' % n)
        nxt = re.compile(r'^(?:const |let |var |function |class |// =====)', re.M).search(src, m.end())
        out.append(src[m.start():nxt.start() if nxt else len(src)].rstrip())
    return '\n'.join(out)


def build(item, inventory, list_date, divisor=100, over=None, keep_existing=True):
    """在庫1点の出品文と、その出品日での管理番号。keep_existing=True なら、すでに出品日がある物（ラクマに出している等）は、その日と番号のまま。
    keep_existing=False なら、いつも list_date で出品日と管理番号を作り直す（下書きアプリ。2026-12-06 ユーザー「管理番号の出品日は、これをした日でいい」）。
    over … 出品文の選択の上書き（{'color':'黒系','sizeTag':'13号','state':'b','stateNote':'…'}。写真を見て Claude が決めた物）。アプリで選んだ控え（listingDraft）より後に効く"""
    lib = _extract()
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
        json.dump({'item': item, 'inv': [{k: x.get(k) for k in ('id', 'mgmtNo', 'purchaseDate', 'purchasePrice', 'splitOrigin', 'bundleGroup', 'bundleLabel', 'createdAt', 'lotNo', 'lotBranch')} for x in inventory],
                   'listDate': list_date, 'divisor': divisor, 'over': over or {}, 'keepExisting': bool(keep_existing)}, f, ensure_ascii=False)
        inp = f.name
    js = lib + r'''
ObjC.import('Foundation');
var IN = JSON.parse($.NSString.stringWithContentsOfFileEncodingError(%s, $.NSUTF8StringEncoding, null).js);
var it = IN.item, keep = !!(IN.keepExisting && it.listDate && String(it.listDate).trim());
var ld = keep ? it.listDate : IN.listDate;
var mg = keep ? (it.mgmtNo || mgmtNoAfterChange(it, it, IN.divisor, IN.inv)) : mgmtNoAfterChange(it, Object.assign({}, it, {listDate: ld}), IN.divisor, IN.inv);
if (!mg) mg = it.mgmtNo || '';
var d = Object.assign(ldDefaults(it), IN.over || {}); d.mgmtNo = mg;
JSON.stringify({mgmtNo: mg, listDate: ld, keptListDate: keep, text: buildListingText(it, d, 'mercari')});
''' % json.dumps(inp)
    try:
        r = subprocess.run(['osascript', '-l', 'JavaScript', '-e', js], capture_output=True, text=True, timeout=60)
    finally:
        os.unlink(inp)
    if r.returncode != 0:
        raise SystemExit('出品文を作れませんでした: ' + r.stderr[:300])
    return json.loads(r.stdout)


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cloud_get
    d = cloud_get.get_cloud(max_age=600)
    it = next((x for x in d['inventory'] if x['id'] == sys.argv[1]), None)
    if not it:
        raise SystemExit('在庫が見つかりません')
    from datetime import date
    r = build(it, d['inventory'], sys.argv[2] if len(sys.argv) > 2 else date.today().isoformat(), (d.get('settings') or {}).get('priceSplitDivisor') or 100)
    print(r['mgmtNo'], r['listDate'], '（出品日はそのまま）' if r['keptListDate'] else '')
    print(r['text'])
