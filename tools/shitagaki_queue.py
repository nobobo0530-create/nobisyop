#!/usr/bin/env python3
"""メルカリ下書きアプリ（/shitagaki/）の依頼を Mac から扱う（2026-12-06）。手順書は ~/.claude/scheduled-tasks/mercari-nesage-poll/shitagaki.md

  python3 shitagaki_queue.py claim
      「待ち」の依頼があれば「作成中」にして JSON を1行出す（{"id","count","memo","price"}。スマホで実寸を入れた時は "measure" も）。無ければ NONE。
  python3 shitagaki_queue.py photos <依頼id>
      写真を ~/Documents/nobushop_mail/shitagaki/<依頼id>/01.jpg … に保存して、パスを1行ずつ出す。
  python3 shitagaki_queue.py cands <依頼id> <言葉> [<言葉> …] [--cat 毛皮|バッグ|衣類|小物]
      在庫から候補を探す（売却済みは除く。未出品を先に）。上位を1行ずつ出し、写真を並べた見比べ用の画像を作る
      （左＝送られた1枚目、右＝候補の在庫の写真に番号）。--more で次の20件。
  python3 shitagaki_queue.py photomatch <依頼id> [--days 60]
      送られた1枚目と、売れていない在庫の写真（2枚目まで）を写真の形で照らす。差 0〜4 は同じ写真（ユーザーが在庫の2枚目に実物の写真を入れている）。cands より先に。
  python3 shitagaki_queue.py titles <言葉> [<言葉> …]
      今までのメルカリの題名から、似た物を出す（題名の書き方の見本）。
  python3 shitagaki_queue.py text <依頼id> <在庫id> [--color 黒系] [--size 13号] [--state a|b|c|d] [--note 気になる点] [--measure 総丈=80,身幅=50,肩幅=42,袖丈=58]
      売上管理アプリと同じ決まりで出品文と管理番号を作り、<依頼id>/text.txt に保存（読むだけ）。値段の目安も出す。
      --measure は写真から測った採寸の目安。空欄の項目だけ「約○cm」にして、目安の注意書きを1行足す（在庫には書かない）。
      --tag は品質表示タグの毛皮の表記（例 兎毛皮）。毛皮は text・textfree とも「種名：○○」を自動で入れる。
  python3 shitagaki_queue.py textfree <依頼id> --name 品名 [--brand ブランド] [--reading 読み] [--cat 衣類|毛皮|バッグ|小物] [--gender レディース]
                                      [--color ベージュ系] [--size フリー] [--material 素材] [--state a|b|c|d] [--note 気になる点] [--measure 総丈=88,…]
      仕入れが見つからない時の出品文。管理番号は今日の日付だけ（例 261214）。在庫には書かない（2026-12-14 ユーザー指定）。
  python3 shitagaki_queue.py sizeguess --cat 毛皮 --size 11号
      表記サイズごとの、在庫の採寸のよくある値（写真で測る時の物差し）。
  python3 shitagaki_queue.py link <依頼id> <在庫id>
      text で作った出品日（今日）と管理番号を在庫に書き込み、出品中にする（売れた物には書かない。前の管理番号は mgmtNoPrev に残す）。
  python3 shitagaki_queue.py unlink <依頼id>
      前に link で結びつけた在庫を元に戻す（出品日・管理番号・状態・前の管理番号だけ。<依頼id>/backup_inv.json の値に。
      今の管理番号が link で書いた物のままの時だけ。違う時は警告だけ出して書かない）。スマホで選び直された時、新しく結びつける前にやる。
  python3 shitagaki_queue.py picks
      スマホで「どの仕入れか」を選んだ依頼を出す（{"id","itemId","prevItemId"}。itemId が none なら結びつけない。prevItemId があれば先に unlink）。
  python3 shitagaki_queue.py picked <依頼id> <結果のJSONファイル>
      選ばれた仕入れに結びつけ終わったことを返す（{"status":"done"|"failed","note","result":{"item","mgmtNo","purchasePrice","sure":true,"linked":true}}）。
  python3 shitagaki_queue.py finish <依頼id> <結果のJSONファイル>
      結果ファイル: {"status":"done"|"failed","note":"…","result":{"title","item","mgmtNo","price","purchasePrice","sure":true,"linked":true,"cands":[{"id","name","cost","date"}]}}
      決めきれない時は sure=false・linked=false で cands に候補（2〜5点）を入れる。スマホに選ぶボタンが出る。
      送ったあと、スマホのアプリへ通知し、預かっていた写真を消す。
  python3 shitagaki_queue.py merjs --ref "題名" <言葉…>
      二重出品の確かめ（手順書 4-2）。メルカリ販売中の一覧から、言葉に当たり題名が近い出品を取り出す JavaScript を出す（Chrome で1ページずつ）。
  python3 shitagaki_queue.py merall
      販売中の一覧を全部読む JavaScript を出す（見回り1回につき1度。shitagaki/_mer_all.txt に Write。30分まで使い回す）。
  python3 shitagaki_queue.py dupcheck <依頼id> <在庫id> [--title 題名] [--words ミンク,EMBA]
      同じ仕入れの別の下書き・同じ管理番号の出品を警告し、似た出品6件の写真ぜんぶと送られた写真を並べた dup.jpg を作る（mer_now.txt を使う）。
  python3 shitagaki_queue.py dupzoom <依頼id> <m番号 か 依頼id>
      1つの相手と送られた写真を大きく並べる（タグ・製造番号を読み比べるため）。
  python3 shitagaki_queue.py show
合言葉は ~/Documents/nobushop_mail/nesage/key.txt（値下げ予約と同じ。リポジトリには入れない）。
"""
import base64, json, os, re, sys, time, urllib.request
from datetime import date, datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
API = 'https://nobisyop.vercel.app/api/shitagaki'
DATA_API = 'https://nobisyop.vercel.app/api/data'
KEY = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/key.txt')).read().strip()
BASE = os.path.expanduser('~/Documents/nobushop_mail/shitagaki')


def call(method, body=None, qs=''):
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:
        sys.exit('ERROR %s' % e)


def jdir(rid):
    if not re.fullmatch(r'd[0-9a-z]{6,14}', rid):
        sys.exit('依頼idが違います')
    p = os.path.join(BASE, rid)
    os.makedirs(p, exist_ok=True)
    return p


def cloud(max_age=600):
    import cloud_get
    return cloud_get.get_cloud(max_age=max_age)


def inv_card(iid):
    """結びつけた在庫（売上管理アプリの仕入れ）を、スマホの画面に出す形にする（写真は小さく）。"""
    import cloud_get, io
    cloud_get.invalidate()
    it = next((x for x in cloud_get.get_cloud()['inventory'] if x['id'] == iid), None)
    if not it:
        return None
    thumb = ''
    try:
        sys.path.insert(0, os.path.expanduser('~/Documents/nobushop_mail'))
        import match_photo as MP
        from PIL import Image
        fs = MP.inv_thumbs([iid]).get(iid) or []
        if fs:
            im = Image.open(fs[0]).convert('RGB'); im.thumbnail((220, 220))
            b = io.BytesIO(); im.save(b, 'JPEG', quality=72)
            thumb = 'data:image/jpeg;base64,' + base64.b64encode(b.getvalue()).decode()
    except Exception as e:
        print('仕入れの写真を付けられませんでした:', e)
    url = ''
    if it.get('yahooAuctionId'):
        url = 'https://page.auctions.yahoo.co.jp/jp/auction/' + it['yahooAuctionId']
    st = {'unlisted': '未出品', 'listed': '出品中', 'sold': '売却済み'}.get(it.get('status'), it.get('status') or '')
    num = lambda v: int(float(v or 0)) if str(v or '').replace('.', '', 1).isdigit() else 0
    return {'id': it['id'], 'name': it.get('productName') or '', 'store': (it.get('purchaseStore') or '') + ('（ヤフオク）' if it.get('purchaseStoreType') == 'yahoo' else ''),
            'date': it.get('purchaseDate') or '', 'cost': num(it.get('purchasePrice')), 'itemCost': num(it.get('itemPriceTaxIn')), 'ship': num(it.get('shippingTaxIn')),
            'pay': it.get('paymentMethod') or '', 'mgmtNo': it.get('mgmtNo') or '', 'listDate': it.get('listDate') or '', 'status': st,
            'arrived': bool(it.get('arrivedAt')), 'url': url, 'thumb': thumb}


def send_thumb(rid, to=None):
    """~/Documents/nobushop_mail/shitagaki/<id>/01.jpg から 200px の控えを作って依頼（to があればその依頼）に足す。失敗しても止めない"""
    import base64, subprocess, tempfile
    src = os.path.join(os.path.expanduser('~/Documents/nobushop_mail/shitagaki'), rid, '01.jpg')
    if not os.path.exists(src):
        return '01.jpg なし'
    try:
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, 't.jpg')
            for q in ('60', '45', '30'):
                subprocess.run(['sips', '-Z', '200', '-s', 'format', 'jpeg', '-s', 'formatOptions', q, src, '--out', out],
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                data = 'data:image/jpeg;base64,' + base64.b64encode(open(out, 'rb').read()).decode()
                if len(data) <= 20000:
                    r = call('POST', {'action': 'jthumb', 'id': to or rid, 'thumb': data})
                    return 'OK' if r.get('ok') else str(r)
        return '大きすぎ'
    except BaseException as e:  # noqa: BLE001
        return 'できず: %s' % e


def trim_black_bands(im):
    """スクショの上下の黒い帯（ほぼ黒の行が続く所。画面の「3 / 10」やボタンもここに写る）を切り落とす（2026-12-12）。
    写真の部分＝白っぽい画素が一定以上ある行。その外側がどの行も4割以上暗い時だけ切る。帯が無い写真・暗い背景の写真は変えない。"""
    from PIL import Image
    g = im.convert('L'); w, h = g.size
    if h < 200:
        return im
    bright = g.point(lambda v: 255 if v > 200 else 0).resize((1, h), Image.BOX)
    dark = g.point(lambda v: 255 if v < 60 else 0).resize((1, h), Image.BOX)
    content = [y for y in range(h) if bright.getpixel((0, y)) >= 255 * 0.3]
    if not content:
        return im
    top, bot = content[0], content[-1] + 1
    if min([dark.getpixel((0, y)) for y in range(0, max(0, top - 4))] or [255]) < 255 * 0.4:
        top = 0
    if min([dark.getpixel((0, y)) for y in range(min(h, bot + 4), h)] or [255]) < 255 * 0.4:
        bot = h
    if (top + (h - bot)) < h * 0.06 or (bot - top) < h * 0.3:
        return im
    return im.crop((0, top, w, bot))


def _big_b64(src, limit=140000, trim=False):
    """長辺800px・画質80前後の大きい写真（base64。limit 文字以内。超えたら画質を下げる）。trim=True なら先に上下の黒い帯を切る"""
    import base64, io
    from PIL import Image
    im = Image.open(src).convert('RGB')
    if trim:
        im = trim_black_bands(im)
    im.thumbnail((800, 800))
    for q in (80, 72, 64, 55):
        b = io.BytesIO(); im.save(b, 'JPEG', quality=q, optimize=True)
        data = base64.b64encode(b.getvalue()).decode()
        if len(data) <= limit:
            return data
    return None


def send_big(rid, to=None):
    """スマホで大きく見る用の写真を、依頼とは別の行に送る（一覧の重さは変わらない）。売る写真＝01.jpg、仕入れの写真＝結びつけた在庫の写真（med）。2026-12-12"""
    out = []
    src = os.path.join(os.path.expanduser('~/Documents/nobushop_mail/shitagaki'), rid, '01.jpg')
    try:
        if os.path.exists(src):
            d = _big_b64(src)
            if d:
                r = call('POST', {'action': 'jbig', 'id': to or rid, 'k': 's', 'data': d})
                out.append('売る写真 %s（%dKB）' % ('OK' if r.get('ok') else r, len(d) * 3 // 4 // 1024))
        lp = os.path.join(os.path.expanduser('~/Documents/nobushop_mail/shitagaki'), rid, 'link.json')
        if os.path.exists(lp):
            iid = json.load(open(lp)).get('itemId')
            if iid and iid != 'none':
                sys.path.insert(0, os.path.expanduser('~/Documents/nobushop_mail'))
                import match_photo as MP
                fs = MP.inv_thumbs([iid]).get(iid) or []
                if fs:
                    d = _big_b64(fs[0], trim=True)
                    if d:
                        r = call('POST', {'action': 'jbig', 'id': to or rid, 'k': 'i', 'data': d})
                        out.append('仕入れの写真 %s（%dKB）' % ('OK' if r.get('ok') else r, len(d) * 3 // 4 // 1024))
    except BaseException as e:  # noqa: BLE001
        out.append('できず: %s' % e)
    return ' / '.join(out) or '写真なし'


def attach_inv(rid, res):
    """結びつけ済みなら、結果に仕入れの中身を足す"""
    if res.get('linked') and not res.get('inv'):
        lp = os.path.join(BASE, rid, 'link.json')
        if os.path.exists(lp):
            lk = json.load(open(lp))
            res['itemId'] = lk['itemId']
            c = inv_card(lk['itemId'])
            if c:
                res['inv'] = c
    return res


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        v = args[i + 1] if i + 1 < len(args) else default
        del args[i:i + 2]
        return v
    return default


def norm(s):
    s = str(s or '').lower()
    s = s.translate(str.maketrans('ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ０１２３４５６７８９',
                                  'abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyz0123456789'))
    return s


# 同じ意味の言葉（どれか1つが在庫の名前にあれば当たり）
_S = [['黒', 'ブラック', 'black'], ['白', 'ホワイト', 'white'], ['茶', 'ブラウン', 'brown'], ['灰', 'グレー', 'gray', 'grey'], ['ベージュ', 'beige'],
      ['フォックス', 'fox', '狐'], ['ミンク', 'mink'], ['セーブル', 'セーブル', 'sable', 'ロシアンセーブル'], ['ラビット', 'rabbit', 'レッキス', 'ウサギ'],
      ['チンチラ', 'chinchilla'], ['ラクーン', 'raccoon', 'タヌキ'], ['リス', 'squirrel'], ['コーチ', 'coach'], ['グッチ', 'gucci'], ['プラダ', 'prada'],
      ['ルイヴィトン', 'ヴィトン', 'louis vuitton', 'vuitton', 'lv'], ['シャネル', 'chanel'], ['エルメス', 'hermes'], ['フェンディ', 'fendi'], ['セリーヌ', 'celine'],
      ['バーバリー', 'burberry'], ['ディオール', 'dior'], ['サンローラン', 'saint laurent', 'ysl'], ['バレンシアガ', 'balenciaga'], ['ロエベ', 'loewe']]
SYN = {}
for g in _S:
    g = [norm(x) for x in g]
    for x in g:
        SYN[x] = g

# 採寸の目安（2026-12-10 ユーザー「採寸がないものは、サイズ大体で記載できる？床置きのタイル幅が15cmなのを参考に」）
EST_LABELS = ['総丈', '着丈', '身幅', '肩幅', '袖丈', 'ゆき丈', 'タテ', 'ヨコ', 'マチ', '持ち手', 'ショルダー']
EST_NOTE = '※採寸は写真から測った目安です。数cmの誤差があります。'


def parse_estimate(s):
    """'着丈=70,身幅=50' → {'着丈': 70, '身幅': 50}。項目名は出品文と同じ言い方"""
    if not s:
        return {}
    out = {}
    for part in re.split(r'[,、\s]+', s.strip()):
        if not part:
            continue
        k, _, v = part.partition('=')
        k = k.strip().replace('裄丈', 'ゆき丈')
        if k not in EST_LABELS or not re.fullmatch(r'\d{1,3}(?:\.\d)?', v.strip()):
            sys.exit('--measure の書き方が違います：%s（例：着丈=70,身幅=50。項目は %s）' % (part, '・'.join(EST_LABELS)))
        out[k] = round(float(v))
    return out


def fill_estimate(text, est):
    """出品文の空欄「着丈　cm」だけを「着丈　約70cm」にする。入っている数字は変えない。入れた時は目安の注意書きを1行足す"""
    lines = text.split('\n')
    last = -1
    for i, l in enumerate(lines):
        m = re.fullmatch(r'(%s)　cm' % '|'.join(map(re.escape, EST_LABELS)), l.strip())
        if m and m.group(1) in est:
            lines[i] = '%s　約%dcm' % (m.group(1), est[m.group(1)])
            last = i
    if last < 0:
        print('※採寸の空欄が無いので、目安は入れていません')
        return text
    j = last
    while j + 1 < len(lines) and re.match(r'(%s)　' % '|'.join(map(re.escape, EST_LABELS)), lines[j + 1].strip()):
        j += 1
    lines.insert(j + 1, EST_NOTE)
    return '\n'.join(lines)


# 毛皮の「種名」（2026-12-24）。ラビットのジャケットが「種の保存法の登録が要る動物のおそれ」でメルカリに消され、24時間の利用制限になった。
# 11/22 の削除（種類の無い「リアルファー」）と同じ理由。メルカリの案内は「商品説明等に種名を記載」。
# 下の種類は、種の保存法施行令の別表（e-Gov、2026-12-24 に確認）に載っていない物だけ。チンチラ・ヤマネコ類などは載っているので自動では書かない。
SPECIES = [(r'ラビット|RABBIT|レッキス|兎|ウサギ', 'ウサギ（ラビット）'), (r'ミンク|MINK', 'ミンク'),
           (r'フォックス|FOX|狐|キツネ', 'キツネ（フォックス）'), (r'コリンスキー', 'シベリアイタチ（コリンスキー）'),
           (r'ウィーゼル|WEASEL|イタチ', 'イタチ（ウィーゼル）'), (r'(?<!ク)リス(?!チャン|タル|マス|ト)', 'リス'),
           (r'ラクーン|アライグマ', 'アライグマ（ラクーン）'), (r'タヌキ|狸', 'タヌキ'), (r'スカンク', 'スカンク'),
           (r'セーブル(?!ミンク)', 'クロテン（セーブル）'),
           (r'ムートン|(?<![ァ-ヶー])ラム(?![ァ-ヶー])|ベビーラム|アストラカン|カラクル|羊', 'ヒツジ')]
SPECIES_STOP = r'チンチラ|キンキラ|オセロット|ヒョウ(?!柄)|レオパード(?!柄)|ジャガー|チーター|トラ(?=毛皮|皮)|オオカミ|ウルフ|リンクス|アザラシ|シール(?=ファー|スキン)|カワウソ|オッター|ビクーニャ'


def add_species(text, it, tag=''):
    """毛皮の出品文の品名の下に「種名：○○」を入れる。種類が分からない・登録が要るかもしれない動物は入れずに知らせる"""
    src = ' '.join(str(it.get(k) or '') for k in ('productName', 'material')) + ' ' + (tag or '')
    if '種名：' in text or re.search(r'フェイク|エコファー', src):
        return text
    if it.get('category') != '毛皮' and not re.search(r'ファー|毛皮|FUR', src, re.I):
        return text
    if re.search(SPECIES_STOP, src):
        print('⚠️ 種の保存法の登録が要るかもしれない動物の名前があります。種名は入れていません。note の最初に「⚠️ 動物の種類の確認が要ります。まだ出品しないでください」と書く')
        return text
    names = [n for pat, n in SPECIES if re.search(pat, src, re.I)]
    if not names:
        print('⚠️ 毛皮の動物の種類が分かりません。note の最初に「⚠️ 動物の種類が分からないので、このまま出すと消されるおそれがあります」と書く')
        return text
    add = '種名：' + '、'.join(names) + (('\n品質表示タグの表記：' + tag) if tag else '') + '\n※種の保存法で登録が必要な種ではありません。'
    m = re.search(r'\n+○状態', text)
    if not m:
        print('⚠️ 種名を入れる場所が見つかりません')
        return text
    print('種名を入れました:', '、'.join(names))
    return text[:m.start()] + '\n\n' + add + text[m.start():]


def with_job_measure(rid, d, it):
    """スマホで入れた実寸（2026-12-15 ユーザー「サイズは測ったから、数字だけ入れれる形に」）を在庫の採寸より優先して使う。
    戻り値は (採寸を入れた在庫の写し, 実寸があったか)。measure.json に残し、link が在庫にも書く"""
    jm = None
    try:
        jj = next((x for x in call('GET').get('jobs', []) if x['id'] == rid), None)
        jm = (jj or {}).get('measure')
    except SystemExit:
        pass
    if not jm:
        return it, False
    base = it.get('measure') if isinstance(it.get('measure'), dict) else {}
    jm = dict(jm)
    if jm.get('type') == '洋服' and (base.get('type') == '毛皮類' or it.get('category') == '毛皮'):
        jm['type'] = '毛皮類'
    if jm.get('type') != base.get('type'):
        base = {}   # 種類が違う時は在庫の採寸を混ぜない
    jm = {**base, **jm}
    json.dump(jm, open(os.path.join(d, 'measure.json'), 'w'), ensure_ascii=False)
    print('実寸（スマホで入力）:', '・'.join('%s=%s' % (k, v) for k, v in jm.items() if k != 'type'), '（%s）目安は入れません' % jm.get('type'))
    return {**it, 'measure': jm}, True


cmd = sys.argv[1] if len(sys.argv) > 1 else 'show'
args = sys.argv[2:]

# 白抜き・写真の呼び戻しの受け取り役を起こしておく（2026-12-24。値下げの見回りだけが起こしていて、長い値下げの間に切れた）。動いていれば時間がのびるだけ
try:
    import subprocess
    subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'whitebg', 'wb_watch.py'), '--stay'],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
except Exception:
    pass

if cmd == 'wait':
    # 下書き専用の見回り（2026-12-15 ユーザー「はい」＝値下げと同時に下書きを作る）。
    # 待ちの依頼（下書き・スマホで仕入れが選ばれた）が出るまで15秒おきに見る。出たら DRAFT、時間切れなら NONE
    import time
    # 既定は7分（2026-12-18）。9分だと見回り1回が10分近くかかり、次の予定時刻に前の回がまだ動いていて、
    # 毎回「実行されませんでした。現在実行中です」と画面に出ていた
    limit = float(sys.argv[2]) if len(sys.argv) > 2 else 420
    end = time.time() + limit
    while True:
        try:
            g = call('GET', qs='?poll=1')
            if any(j.get('status') == 'waiting' or j.get('pickState') == 'waiting' for j in g.get('jobs', [])):
                print('DRAFT'); sys.exit(0)
        except SystemExit:
            raise
        except Exception:
            pass
        if time.time() + 15 > end:
            print('NONE'); sys.exit(0)
        time.sleep(15)

if cmd == 'claim':
    r = call('POST', {'action': 'claim'})
    j = r.get('job')
    if j:
        out = {k: j.get(k) for k in ('id', 'count', 'memo', 'price')}
        if j.get('few'):   # 写真が足りない・1枚だけと分かってスマホで送った（2026-12-17）
            out['few'] = 1
        if j.get('measure'):   # スマホで入れた実寸（2026-12-15）。text が出品文に入れ、link が在庫にも残す。目安は測らない
            out['measure'] = j['measure']
        if j.get('replaceOf'):   # 写真の入れ替え（手順書 1-2。在庫は探さない）
            out.update({'replaceOf': j['replaceOf'], 'replaceTitle': j.get('replaceTitle', ''), 'do': '手順書の 1-2（写真の入れ替え）だけ。新しい下書きは作らない'})
        print(json.dumps(out, ensure_ascii=False))
    elif r.get('running'):
        print('NONE（作成中の依頼があります: %s）' % r['running']['id'])
    else:
        print('NONE')

elif cmd == 'photos':
    rid = args[0]; d = jdir(rid)
    j = next((x for x in call('GET').get('jobs', []) if x['id'] == rid), None)
    if not j:
        sys.exit('依頼が見つかりません')
    for n in range(1, int(j['count']) + 1):
        f = os.path.join(d, '%02d.jpg' % n)
        if not (os.path.exists(f) and os.path.getsize(f) > 1000):
            p = call('GET', None, '?photo=1&rid=%s&n=%d' % (rid, n))
            open(f, 'wb').write(base64.b64decode(p['data']))
        print(f)
    if j.get('ref'):
        # 白抜き前の写真（採寸の物差し用。出品の写真には使わない。2026-12-10）。パスは「採寸用:」を付けて別に出す
        f = os.path.join(d, 'ref.jpg')
        try:
            if not (os.path.exists(f) and os.path.getsize(f) > 1000):
                p = call('GET', None, '?photo=1&rid=%s&n=0' % rid)
                open(f, 'wb').write(base64.b64decode(p['data']))
            print('採寸用（白抜き前・出品には使わない）:', f)
        except SystemExit as e:
            print('採寸用の写真を取れませんでした:', e)
    if not os.path.exists(os.path.join(d, 'ref.jpg')):
        # スマホから採寸用が届かなかった時（2026-12-24）：Mac に2日だけ残した白抜き前の写真から、依頼の前3時間の物を並べる
        import glob, time
        try:
            t = datetime.fromisoformat(j['createdAt'].replace('Z', '+00:00')).timestamp()
        except Exception:
            t = time.time()
        ks = sorted(f for f in glob.glob(os.path.expanduser('~/Documents/nobushop_mail/whitebg_src/*.jpg')) if t - 3 * 3600 < os.path.getmtime(f) < t + 60)[-24:]
        if ks:
            from PIL import Image, ImageDraw
            s = Image.new('RGB', (6 * 330, (len(ks) + 5) // 6 * 350), 'white'); dr = ImageDraw.Draw(s)
            for i, f in enumerate(ks):
                im = Image.open(f).convert('RGB'); im.thumbnail((320, 320)); x, y = i % 6 * 330, i // 6 * 350
                s.paste(im, (x, y + 20)); dr.text((x + 4, y + 4), str(i + 1), fill='red')
            o = os.path.join(d, 'floor.jpg'); s.save(o, quality=85)
            print('採寸用が届いていません。白抜き前の控え（ほかの品物も混ざる。同じ品物の写真だけ使う）:', o)
            for i, f in enumerate(ks):
                print('  %d %s' % (i + 1, f))
        else:
            print('採寸用も、白抜き前の控えもありません')

elif cmd == 'cands':
    rid = args[0]; d = jdir(rid); args = args[1:]
    cat = opt(args, '--cat'); more = '--more' in args
    if more:
        args.remove('--more')
    words = [norm(w) for w in args if w.strip()]
    data = cloud()
    sold_ids = {s.get('inventoryId') for s in data['sales'] if s.get('inventoryId')}
    rows = []
    for it in data['inventory']:
        if it.get('status') == 'sold' or it['id'] in sold_ids:
            continue
        if cat and it.get('category') != cat:
            continue
        hay = norm(' '.join(str(it.get(k) or '') for k in ('productName', 'brand', 'brandReading', 'category', 'color', 'colorDisplay', 'sizeTag', 'size', 'material', 'mgmtNo', 'notes')))
        hit = sum(1 for w in words if any(v in hay for v in SYN.get(w, [w])))
        if words and not hit:
            continue
        score = hit * 10 + (5 if it.get('status') == 'unlisted' else 0) + (3 if it.get('arrivedAt') else 0) + (2 if not it.get('listDate') else 0)
        rows.append((score, it.get('purchaseDate') or '', it))
    rows.sort(key=lambda x: (x[0], x[1]), reverse=True)   # 言葉の当たりが多い順、同じなら新しく仕入れた順
    rows = rows[20:40] if more else rows[:20]
    print('候補 %d 件（%s）' % (len(rows), '21〜40件目' if more else '上位20件'))
    for n, (sc, _, it) in enumerate(rows, 1):
        st = {'unlisted': '未出品', 'listed': '出品中'}.get(it.get('status'), it.get('status'))
        print('[%d] %s | %s | 仕入れ¥%s %s | %s | 管理番号 %s | %s%s' % (
            n, it['id'], (it.get('productName') or '')[:60], f"{int(it.get('purchasePrice') or 0):,}", it.get('purchaseDate') or '', st,
            it.get('mgmtNo') or '-', it.get('sizeTag') or it.get('size') or '', '・届いた' if it.get('arrivedAt') else ''))
    if rows:
        sys.path.insert(0, os.path.expanduser('~/Documents/nobushop_mail'))
        import match_photo as MP
        from PIL import Image, ImageDraw
        th = MP.inv_thumbs([it['id'] for _, _, it in rows], {it['id']: it.get('updatedAt') for _, _, it in rows})   # 直された在庫は写真を取り直す（2枚目に実物の写真が入ることがある）
        cell = 300; cols = 4
        cells = []
        for n, (_, _, it) in enumerate(rows, 1):
            fs = th.get(it['id']) or [None]
            for f in fs[:2]:
                cells.append((n, it, f))
        R = max(2, -(-len(cells) // cols))
        im = Image.new('RGB', (cell * (cols + 1), cell * R + 10), 'white'); dr = ImageDraw.Draw(im); F = MP._font(15)
        y0 = 0
        for k in (1, 2):
            f = os.path.join(d, '%02d.jpg' % k)
            if os.path.exists(f):
                a = Image.open(f).convert('RGB'); a.thumbnail((cell - 4, cell - 24)); im.paste(a, (2, y0 + 22))
                dr.text((4, y0 + 2), '送られた写真 %d' % k, fill='red', font=F)
                y0 += cell
        for i, (n, it, f) in enumerate(cells):
            x = cell * (1 + i % cols); y = cell * (i // cols)
            if f:
                a = Image.open(f).convert('RGB'); a.thumbnail((cell - 4, cell - 40)); im.paste(a, (x + 2, y + 36))
            dr.text((x + 2, y + 2), '[%d] ¥%s' % (n, f"{int(it.get('purchasePrice') or 0):,}"), fill='blue', font=F)
            dr.text((x + 2, y + 18), (it.get('productName') or '')[:20], fill='black', font=F)
        out = os.path.join(d, 'cands%s.jpg' % ('2' if more else ''))
        im.save(out, quality=82)
        print('見比べ用の画像:', out)

elif cmd == 'merjs':
    # 二重出品の確認（2026-12-10 ユーザー「仕入れに紐付けるタイミングで2出品になっていないか確認。似たような物が多いからタグなど細かい部分まで」）
    # メルカリの「販売中」の一覧（1ページ120件・新しい順）を Chrome で開き、この JavaScript で、言葉に当たり題名が近い出品の上位8件だけを取り出す。
    ref = opt(args, '--ref', '') or ''
    words = [w for w in args if w.strip()]
    if not words:
        sys.exit('使い方: merjs --ref "題名か在庫の品名" 言葉…（言葉は動物の種類・ブランドなど。どれか1つに当たる出品だけ見る）')
    print('開く住所（1ページ目から順に。TOTAL が120未満のページで終わり）:')
    for n in range(6):
        print('  https://jp.mercari.com/search?seller_id=349187028&status=on_sale&sort=created_time&order=desc' + ('' if n == 0 else '&page_token=v1%%3A%d' % n))
    print('各ページで: 開いて computer の scroll を1回（下へ3）→ 下の JavaScript を javascript_tool で1回。')
    print('全ページの戻り値の行（TOTAL の行は除く）をまとめて <依頼id>/mer_now.txt に Write する（当たりが0件なら空のファイル）。')
    print('----- JavaScript -----')
    print("""document.body.style.zoom='0.12'; await new Promise(r=>setTimeout(r,3000));
const W=%s, REF=%s, nz=s=>(s||'').normalize('NFKC').toLowerCase().replace(/[\\s◎✨☆★【】()（）・!！]+/g,'');
const bg=s=>{const o={};for(let i=0;i<s.length-1;i++)o[s.slice(i,i+2)]=1;return o;}, R=bg(nz(REF));
const dice=t=>{const b=bg(nz(t));let n=0,a=0;for(const k in b){a++;if(R[k])n++;}const r=Object.keys(R).length;return (a+r)?2*n/(a+r):0;};
const seen={}, out=[]; let total=0;
document.querySelectorAll('[data-testid=item-cell] a[href^="/item/"]').forEach(a=>{const m=(a.getAttribute('href')||'').match(/(m\\d{8,})/); if(!m||seen[m[1]])return; seen[m[1]]=1; total++;
 const t=((a.querySelector('[data-testid=thumbnail-item-name]')||{}).textContent||'').trim(); const p=((a.innerText||'').match(/[\\d,]{3,}/)||[''])[0].replace(/,/g,'');
 if(W.some(w=>nz(t).includes(nz(w)))) out.push([dice(t),m[1]+'\\t'+p+'\\t'+t.slice(0,50)]);});
out.sort((x,y)=>y[0]-x[0]);
'TOTAL '+total+'\\n'+out.slice(0,8).map(x=>x[1]).join('\\n')""" % (json.dumps(words, ensure_ascii=False), json.dumps(ref, ensure_ascii=False)))

elif cmd == 'merall':
    # 二重出品の確かめを速くする（2026-12-10 ユーザー「紐付けの精度はかなり良いけど、時間かかり過ぎ」）。
    # 販売中の一覧を、見回り1回につき1度だけ全部読み、_mer_all.txt に置いて続きの依頼で使い回す（30分まで）。
    print('開く住所（1ページ目から順に。TOTAL が120未満のページで終わり）:')
    for n in range(6):
        print('  https://jp.mercari.com/search?seller_id=349187028&status=on_sale&sort=created_time&order=desc' + ('' if n == 0 else '&page_token=v1%%3A%d' % n))
    print('各ページで: 開いて computer の scroll を1回（下へ3）→ 下の JavaScript を javascript_tool で1回。')
    print('全ページの戻り値の行（TOTAL の行は除く）をまとめて %s に Write する。' % os.path.join(BASE, '_mer_all.txt'))
    print('----- JavaScript -----')
    print("""document.body.style.zoom='0.12'; await new Promise(r=>setTimeout(r,3000));
const seen={}, out=[];
document.querySelectorAll('[data-testid=item-cell] a[href^="/item/"]').forEach(a=>{const m=(a.getAttribute('href')||'').match(/(m\\d{8,})/); if(!m||seen[m[1]])return; seen[m[1]]=1;
 const t=((a.querySelector('[data-testid=thumbnail-item-name]')||{}).textContent||'').trim().replace(/\\s+/g,' '); const p=((a.innerText||'').match(/[\\d,]{3,}/)||[''])[0].replace(/,/g,'');
 out.push(m[1]+'\\t'+p+'\\t'+t.slice(0,60));});
'TOTAL '+out.length+'\\n'+out.join('\\n')""")

elif cmd in ('dupcheck', 'dupzoom'):
    # dupcheck <依頼id> <在庫id> : 二重出品の候補を集め、写真を全部並べた見比べ画像を作る（dup.jpg）
    # dupzoom <依頼id> <m番号 か 依頼id> : 1つの候補と、送られた写真を大きく並べる（タグ・ラベル・金具を読むため。dupz_<相手>.jpg）
    import io, concurrent.futures as CF, difflib, unicodedata
    from PIL import Image, ImageDraw
    sys.path.insert(0, os.path.expanduser('~/Documents/nobushop_mail'))
    import match_photo as MP
    rid = args[0]; d = jdir(rid)
    UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15'}
    PH = os.path.join(BASE, '_dup_photos'); os.makedirs(PH, exist_ok=True)

    def mer_photos(mid, upto=10):
        fs = []
        for i in range(1, upto + 1):
            f = os.path.join(PH, '%s_%d.jpg' % (mid, i))
            if not os.path.exists(f):
                try:
                    b = urllib.request.urlopen(urllib.request.Request('https://static.mercdn.net/item/detail/orig/photos/%s_%d.jpg' % (mid, i), headers=UA), timeout=20).read()
                    if len(b) < 500:
                        break
                    open(f, 'wb').write(b)
                except Exception:
                    break
            fs.append(f)
        return fs

    def job_photos(jid):
        jd = os.path.join(BASE, jid)
        return [os.path.join(jd, '%02d.jpg' % i) for i in range(1, 11) if os.path.exists(os.path.join(jd, '%02d.jpg' % i))]

    def sent():
        return job_photos(rid)

    def nz(t):
        return re.sub(r'[\s◎✨☆★【】\[\]()（）・!！]+', ' ', unicodedata.normalize('NFKC', str(t or '')).lower()).strip()

    def strip_board(fs, cell, label, color, F):
        row = Image.new('RGB', (cell * max(1, len(fs)), cell + 26), 'white'); dr = ImageDraw.Draw(row)
        dr.text((4, 4), label, fill=color, font=F)
        for i, f in enumerate(fs):
            try:
                a = Image.open(f).convert('RGB'); a.thumbnail((cell - 4, cell - 4)); row.paste(a, (i * cell + 2, 26))
                dr.text((i * cell + 4, 28), str(i + 1), fill='red', font=F)
            except Exception:
                pass
        return row

    def stack(rows, out):
        W = max(r.width for r in rows); H = sum(r.height + 8 for r in rows)
        im = Image.new('RGB', (W, H), (235, 235, 235)); y = 0
        for r in rows:
            im.paste(r, (0, y)); y += r.height + 8
        im.save(out, quality=84)
        print('見比べ用の画像:', out)

    if cmd == 'dupzoom':
        other = args[1]; F = MP._font(18); cell = 300
        ofs = mer_photos(other) if other.startswith('m') else job_photos(other)
        if not ofs:
            sys.exit('相手の写真が取れません: ' + other)
        sf = sent(); rows = []
        for k in range(0, max(len(sf), len(ofs)), 5):
            if sf[k:k + 5]:
                rows.append(strip_board(sf[k:k + 5], cell, '送られた写真 %d〜' % (k + 1), 'red', F))
            if ofs[k:k + 5]:
                rows.append(strip_board(ofs[k:k + 5], cell, ('メルカリ出品 ' if other.startswith('m') else '別の下書き ') + other + ' の写真 %d〜' % (k + 1), 'blue', F))
        stack(rows, os.path.join(d, 'dupz_%s.jpg' % other))
        sys.exit(0)

    iid = args[1]
    data = cloud()
    it = next((x for x in data['inventory'] if x['id'] == iid), None)
    if not it:
        sys.exit('在庫が見つかりません: ' + iid)
    warns = []
    # (1) 同じ仕入れに結びついた、別の下書き
    jobs = call('GET').get('jobs', [])
    same_jobs = [x for x in jobs if x['id'] != rid and not x.get('replaceOf') and x.get('status') == 'done'
                 and (x.get('linkedId') == iid or (x.get('result') or {}).get('itemId') == iid)]
    for x in same_jobs:
        warns.append('同じ仕入れの下書きがもう1つあります：%s（%s 作成）' % ((x.get('result') or {}).get('title') or '題名なし', (x.get('createdAt') or '')[:10]))
    # (2) 今のメルカリ販売中（merjs で取った mer_now.txt）と、前に読んだ一覧（管理番号つき）
    now = {}
    mp = os.path.join(d, 'mer_now.txt')
    if os.path.exists(mp):
        for ln in open(mp, encoding='utf-8'):
            p = ln.rstrip('\n').split('\t')
            if len(p) >= 3 and re.fullmatch(r'm\d{8,}', p[0]):
                now[p[0]] = {'title': p[2], 'price': int(p[1] or 0) if p[1].isdigit() else 0}
    else:
        # 見回りで1度だけ読んだ販売中の全部（merall）を使う。--words の言葉のどれかが題名にある物だけ（merjs と同じしぼり方）
        ap = os.path.join(BASE, '_mer_all.txt')
        words = [nz(w) for w in re.split(r'[,、]', opt(args, '--words', '') or '') if w.strip()]
        if os.path.exists(ap) and time.time() - os.path.getmtime(ap) <= 30 * 60:
            for ln in open(ap, encoding='utf-8'):
                p = ln.rstrip('\n').split('\t')
                if len(p) >= 3 and re.fullmatch(r'm\d{8,}', p[0]) and (not words or any(w in nz(p[2]) for w in words)):
                    now[p[0]] = {'title': p[2], 'price': int(p[1] or 0) if p[1].isdigit() else 0}
            print('販売中の一覧：%s（%d分前に読んだ物）から %d 件' % (ap, (time.time() - os.path.getmtime(ap)) // 60, len(now)))
        else:
            print('注意：今の販売中を読んでいません（_mer_all.txt が無いか30分より古い。merall で読み直す）。前に読んだ一覧だけで見ます')
    old = {}
    try:
        old = json.load(open(os.path.expanduser('~/Documents/nobushop_mail/listings/mercari_items.json')))['items']
    except Exception:
        pass
    def ident(m):   # 出品日を除いた「どの現物か」の部分（まとめ買いは 親番号-枝番、ほかは 仕入れ日＋仕入れ値）
        p = str(m or '').split('-')
        if len(p) >= 2 and re.search(r'[A-Za-z]', p[0]):
            return p[0] + '-' + p[1]
        return p[0] + '|' + '-'.join(p[-2:]) if len(p) >= 4 else str(m or '')
    mg = {ident(m) for m in (it.get('mgmtNo'), it.get('mgmtNoPrev')) if m}
    cands = {}
    for mid, v in old.items():
        om = v.get('mgmt') or ''
        if om and ident(om) in mg:
            cands[mid] = dict(title=v.get('title', ''), price=v.get('price', 0), why='管理番号が同じ（%s）' % om, score=100, live=mid in now)
    key = nz(' '.join(str(it.get(k) or '') for k in ('productName', 'brand', 'color', 'colorDisplay', 'sizeTag')))
    res_t = opt(args, '--title', '') or ''
    for mid, v in now.items():
        sc = difflib.SequenceMatcher(None, key + ' ' + nz(res_t), nz(v['title'])).ratio() * 100
        if mid not in cands:
            cands[mid] = dict(title=v['title'], price=v['price'], why='題名が近い（%d）' % sc, score=sc, live=True)
        else:
            cands[mid]['live'] = True
    top = sorted(cands.items(), key=lambda kv: -kv[1]['score'])[:6]
    for mid, v in top:
        if v['score'] >= 100 and v['live']:
            warns.append('この仕入れの管理番号で、メルカリに出品中です：%s ¥%s' % (v['title'], f"{v['price']:,}"))
    # (3) 見比べ用の画像（送られた写真ぜんぶ ↔ 候補の出品の写真ぜんぶ ↔ 同じ仕入れの下書き）
    F = MP._font(15); cell = 150
    with CF.ThreadPoolExecutor(4) as ex:
        phs = dict(zip([m for m, _ in top], ex.map(mer_photos, [m for m, _ in top])))
    rows = [strip_board(sent(), cell, '送られた写真（今回の下書き）', 'red', F)]
    print('在庫：%s（仕入れ ¥%s・%s・管理番号 %s）' % (it.get('productName'), f"{int(it.get('purchasePrice') or 0):,}", it.get('purchaseDate'), it.get('mgmtNo') or '-'))
    print('候補（メルカリ販売中・上から近い順）:')
    for n, (mid, v) in enumerate(top, 1):
        print('  [%d] %s ¥%s %s | %s%s | 写真%d枚' % (n, mid, f"{v['price']:,}", v['title'], v['why'], '' if v['live'] else '（今の販売中には無い＝売れた・止めた）', len(phs.get(mid) or [])))
        rows.append(strip_board(phs.get(mid) or [], cell, '[%d] %s ¥%s %s' % (n, mid, f"{v['price']:,}", v['title'][:40]), 'blue', F))
    for x in same_jobs:
        fs = job_photos(x['id'])
        print('  [下書き] %s %s | 写真%d枚' % (x['id'], (x.get('result') or {}).get('title', ''), len(fs)))
        rows.append(strip_board(fs, cell, '[下書き %s] %s' % (x['id'], ((x.get('result') or {}).get('title') or '')[:40]), 'purple', F))
    stack(rows, os.path.join(d, 'dup.jpg'))
    json.dump({'warns': warns, 'cands': [{'id': m, 'title': v['title'], 'price': v['price'], 'why': v['why'], 'live': v['live']} for m, v in top]},
              open(os.path.join(d, 'dupcheck.json'), 'w'), ensure_ascii=False)
    print('警告:' if warns else '警告：なし（写真で見比べて決める）')
    for w in warns:
        print('  ⚠️ ' + w)

elif cmd == 'titles':
    words = [norm(w) for w in args]
    li = json.load(open(os.path.expanduser('~/Documents/nobushop_mail/listings/mercari_items.json')))['items']
    out = [(v.get('title') or '', v.get('price')) for v in li.values() if all(w in norm(v.get('title')) for w in words)]
    for t, p in out[:15]:
        print('¥%s  %s' % (f'{int(p or 0):,}', t))
    print('（%d 件中 %d 件）' % (len(out), min(15, len(out))))

elif cmd == 'sizeguess':
    # 表記サイズごとの採寸のよくある値（在庫の採寸の真ん中の値）。写真で測る時の物差しにする
    import statistics, unicodedata
    cat = opt(args, '--cat', '毛皮'); tag = opt(args, '--size', '')
    want = re.search(r'\d+', unicodedata.normalize('NFKC', tag))
    F = {'totalLength': '総丈', 'length': '着丈', 'chest': '身幅', 'shoulder': '肩幅', 'sleeve': '袖丈', 'yuki': 'ゆき丈',
         'h': 'タテ', 'w': 'ヨコ', 'd': 'マチ', 'handle': '持ち手'}
    old = {'length': 'sizeM1', 'chest': 'sizeM2', 'shoulder': 'sizeM3', 'sleeve': 'sizeM4'}
    vals = {}
    for it in cloud()['inventory']:
        if it.get('category') != cat:
            continue
        t = re.search(r'\d+', unicodedata.normalize('NFKC', str(it.get('sizeTag') or '')))
        if want and (not t or t.group() != want.group()):
            continue
        m = it.get('measure') or {}
        for k in F:
            try:
                x = float(str(m.get(k) or it.get(old.get(k, '-')) or '').replace('cm', ''))
            except ValueError:
                continue
            if 5 < x < 160:
                vals.setdefault(k, []).append(x)
    print('%s %s のよくある採寸（在庫の真ん中の値・いちばん小さい〜大きい・点数）' % (cat, tag or '全部'))
    for k, v in vals.items():
        print('  %s　約%dcm（%d〜%d・%d点）' % (F[k], statistics.median(v), min(v), max(v), len(v)))
    if not vals:
        print('  採寸の入った在庫がありません')

elif cmd == 'text':
    rid, iid = args[0], args[1]; d = jdir(rid); rest = args[2:]
    over = {}
    for flag, k in (('--color', 'color'), ('--size', 'sizeTag'), ('--state', 'state'), ('--note', 'stateNote')):
        v = opt(rest, flag)
        if v:
            over[k] = v
    est = parse_estimate(opt(rest, '--measure'))
    data = cloud()
    it = next((x for x in data['inventory'] if x['id'] == iid), None)
    if not it:
        sys.exit('在庫が見つかりません')
    it, had = with_job_measure(rid, d, it)
    if had:
        est = {}   # 実寸があるので目安は入れない
    import listing_text
    r = listing_text.build(it, data['inventory'], date.today().isoformat(), (data.get('settings') or {}).get('priceSplitDivisor') or 100, over, keep_existing=False)
    if est:
        r['text'] = fill_estimate(r['text'], est)
    r['text'] = add_species(r['text'], it, opt(rest, '--tag') or '')
    open(os.path.join(d, 'text.txt'), 'w').write(r['text'])
    json.dump({'itemId': iid, 'mgmtNo': r['mgmtNo'], 'listDate': r['listDate'], 'kept': r['keptListDate']}, open(os.path.join(d, 'link.json'), 'w'), ensure_ascii=False)
    print('管理番号:', r['mgmtNo'], '／出品日:', r['listDate'], '（前からの出品日のまま）' if r['keptListDate'] else '')
    print('在庫:', it.get('productName'), '／仕入れ ¥%s' % f"{int(it.get('purchasePrice') or 0):,}", '／状態:', it.get('status'))
    print('売上管理アプリの値段:', it.get('listPrice') or 'なし')
    print('出品文:', os.path.join(d, 'text.txt'), '（%d 文字）' % len(r['text']))
    no_measure = '（採寸を入れてください）' in r['text'] or '総丈　cm' in r['text'] or 'タテ　cm' in r['text']
    if '（色味を入れる）' in r['text'] or no_measure:
        print('※出品文に空欄あり：' + '・'.join(x for x in ('色' if '（色味を入れる）' in r['text'] else '', '採寸（項目名と cm だけ入れてある）' if no_measure else '') if x))

elif cmd == 'photomatch':
    # 送られた1枚目（白抜き前の ref.jpg があればそれ）と、売れていない在庫の写真（2枚目まで）を、写真の形そのもので照らす（2026-12-14）。
    # ユーザーが在庫の2枚目に自分で撮った実物の写真を入れ、その同じ写真を出品の1枚目にする。言葉で探すと名前が「まとめて WEASEL 9点…」「ROTINY」
    # のように品物と合わず、4件とも見落とした（ユーザー「しいれもとあるのに、むすびついてない」）。差が 0〜4 ならほぼ同じ写真。
    rid = args[0]; d = jdir(rid)
    src = os.path.join(d, 'ref.jpg') if os.path.exists(os.path.join(d, 'ref.jpg')) else os.path.join(d, '01.jpg')
    if not os.path.exists(src):
        sys.exit('写真がありません（先に photos）')
    from PIL import Image
    def dh(p):
        im = Image.open(p).convert('L').resize((9, 8)); px = list(im.getdata())
        return [px[r * 9 + k] > px[r * 9 + k + 1] for r in range(8) for k in range(8)]
    data = cloud()
    days = int(opt(args[1:], '--days') or 60)
    since = (datetime.now(timezone.utc).timestamp() - days * 86400)
    def upd(it):
        try:
            return datetime.fromisoformat(str(it.get('updatedAt') or '').replace('Z', '+00:00')).timestamp()
        except Exception:
            return 0
    pool = [it for it in data['inventory'] if it.get('status') != 'sold' and len(it.get('photos') or []) >= 2 and upd(it) >= since]
    sys.path.insert(0, os.path.expanduser('~/Documents/nobushop_mail'))
    import match_photo as MP
    th = MP.inv_thumbs([it['id'] for it in pool], {it['id']: it.get('updatedAt') for it in pool})
    h0 = dh(src); res = []
    for it in pool:
        for k, f in enumerate(th.get(it['id']) or []):
            try:
                res.append((sum(a != b for a, b in zip(h0, dh(f))), k + 1, it))
            except Exception:
                pass
    res.sort(key=lambda r: r[0])
    print('写真で照らした在庫 %d 点（売れていない・写真2枚以上・%d日以内に直された物）' % (len(pool), days))
    for dist, k, it in res[:5]:
        print('差 %2d %s | %d枚目 | %s | %s | 仕入れ¥%s %s | %s | 管理番号 %s' % (dist, 'ほぼ同じ写真' if dist <= 4 else ('似ている' if dist <= 10 else ''), k, it['id'],
              (it.get('productName') or '')[:50], f"{int(it.get('purchasePrice') or 0):,}", it.get('purchaseDate') or '', it.get('status'), it.get('mgmtNo') or '-'))
    if not res or res[0][0] > 4:
        print('ほぼ同じ写真の在庫はありません。ふだんどおり cands で探す')

elif cmd == 'textfree':
    # 仕入れが見つからない時の出品文（2026-12-14 ユーザー「仕入れの結びつきできなかったら、管理番号はその日の日付だけ入れて、そのほかはきちんと記載して」）
    # 在庫には何も書かない。管理番号は今日の日付だけ（例 261214）。link.json は作らない。
    rid = args[0]; d = jdir(rid); rest = args[1:]
    name = opt(rest, '--name')
    if not name:
        sys.exit('--name（題名と同じ品名）が要ります')
    it = {'id': 'free_' + rid, 'productName': name, 'brand': opt(rest, '--brand') or '', 'brandReading': opt(rest, '--reading') or '',
          'category': opt(rest, '--cat') or '衣類', 'gender': opt(rest, '--gender') or 'レディース',
          'color': opt(rest, '--color') or '', 'sizeTag': opt(rest, '--size') or '', 'size': opt(rest, '--size') or '',
          'material': opt(rest, '--material') or '', 'purchaseDate': date.today().isoformat(), 'purchasePrice': 0, 'status': 'unlisted'}
    over = {}
    for flag, k in (('--color', 'color'), ('--size', 'sizeTag'), ('--state', 'state'), ('--note', 'stateNote')):
        v = opt(rest, flag)
        if v:
            over[k] = v
    est = parse_estimate(opt(rest, '--measure'))
    it, had = with_job_measure(rid, d, it)
    if had:
        est = {}
    import listing_text
    r = listing_text.build(it, [], date.today().isoformat(), 100, over, keep_existing=False)
    mg = date.today().strftime('%y%m%d')
    t = re.sub(r'管理番号：.*$', '管理番号：' + mg, r['text'].rstrip())
    if '管理番号：' not in t:
        t += '\n\n管理番号：' + mg
    if est:
        t = fill_estimate(t, est)
    t = add_species(t, it, opt(rest, '--tag') or '')
    open(os.path.join(d, 'text.txt'), 'w').write(t)
    print('管理番号:', mg, '（仕入れ無し・今日の日付だけ。在庫には書いていません）')
    print('出品文:', os.path.join(d, 'text.txt'), '（%d 文字）' % len(t))
    no_measure = '総丈　cm' in t or 'タテ　cm' in t
    if '（色味を入れる）' in t or no_measure:
        print('※出品文に空欄あり：' + '・'.join(x for x in ('色' if '（色味を入れる）' in t else '', '採寸' if no_measure else '') if x))

elif cmd == 'link':
    rid, iid = args[0], args[1]; d = jdir(rid)
    lk = json.load(open(os.path.join(d, 'link.json')))
    if lk['itemId'] != iid:
        sys.exit('text で作った在庫と違います')
    import cloud_get
    cloud_get.invalidate()
    data = cloud_get.get_cloud()   # 書き込む前は必ず取り直す
    it = next((x for x in data['inventory'] if x['id'] == iid), None)
    if not it:
        sys.exit('在庫が見つかりません')
    if it.get('status') == 'sold':
        sys.exit('売れた在庫なので書き込みません')
    # text の後にスマホで仕入れ値などを直していると、text で作った管理番号が古くなる（2026-12-08 ミンク ベージュ：
    # 仕入れ値を ¥4,400 に直した2分後に結びつけ、古い ¥3,533 の番号 …-35-33 が入った）。書く直前の在庫で作り直して比べる
    import listing_text
    fresh = listing_text.build(it, data['inventory'], lk['listDate'], (data.get('settings') or {}).get('priceSplitDivisor') or 100, None, keep_existing=False)['mgmtNo']
    if fresh and fresh != lk['mgmtNo']:
        tp = os.path.join(d, 'text.txt')
        if os.path.exists(tp):
            t = open(tp, encoding='utf-8').read()
            open(tp, 'w', encoding='utf-8').write(t.replace(lk['mgmtNo'], fresh))
        print('注意：在庫の中身が text の後に変わっていたので、管理番号を %s → %s に作り直しました。text.txt も直しました。'
              '下書きの説明文がもう入っていれば、filljs（値段0・題名 -）で入れ直して「上書き保存する」を押すこと' % (lk['mgmtNo'], fresh))
        lk['mgmtNo'] = fresh
        json.dump(lk, open(os.path.join(d, 'link.json'), 'w'), ensure_ascii=False)
    bk = os.path.join(d, 'backup_inv.json')
    json.dump(it, open(bk, 'w'), ensure_ascii=False)
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    rec = {**it, 'listDate': lk['listDate'], 'mgmtNo': lk['mgmtNo'], 'status': 'listed', 'updatedAt': now}
    if it.get('mgmtNo') and it['mgmtNo'] != lk['mgmtNo'] and not it.get('mgmtNoPrev'):
        rec['mgmtNoPrev'] = it['mgmtNo']
    # スマホで入れた実寸を在庫にも残す（売上管理アプリの採寸と同じ形。旧項目 sizeM1〜4 も applyMeasure と同じ並びで）
    mp = os.path.join(d, 'measure.json')
    if os.path.exists(mp):
        m = json.load(open(mp, encoding='utf-8'))
        cl = m.get('type') in ('洋服', '毛皮類')
        v = [m.get('length'), m.get('chest'), m.get('shoulder'), m.get('sleeve')] if cl else [m.get('h'), m.get('w'), m.get('d'), m.get('strapMax') or m.get('strapMin')]
        rec.update({'measure': m, 'sizeM1': v[0] or '', 'sizeM2': v[1] or '', 'sizeM3': v[2] or '', 'sizeM4': v[3] or ''})
        print('在庫に実寸も入れます:', '・'.join('%s=%s' % (k, x) for k, x in m.items() if k != 'type'))
    req = urllib.request.Request(DATA_API, method='POST', data=json.dumps({'invUpsert': [{'id': iid, 'data': rec}]}).encode(), headers={'Content-Type': 'application/json'})
    r = json.loads(urllib.request.urlopen(req, timeout=60).read())
    cloud_get.invalidate()
    print('書き込みました' if not r.get('error') else r, '（控え %s）' % bk, '出品日', lk['listDate'], '管理番号', lk['mgmtNo'], '出品中にしました', '（前の番号 %s）' % it.get('mgmtNo') if it.get('mgmtNo') and it.get('mgmtNo') != lk['mgmtNo'] else '')

elif cmd == 'unlink':
    # 選び直された時、前に結びつけた在庫を元に戻す（2026-12-07）。書くのは 出品日・管理番号・状態・前の管理番号 の4つだけ
    rid = args[0]; d = jdir(rid)
    lp, bk = os.path.join(d, 'link.json'), os.path.join(d, 'backup_inv.json')
    if not os.path.exists(lp) or not os.path.exists(bk):
        print('外す物はありません（結びつけの記録が無い）')
        sys.exit(0)
    lk = json.load(open(lp)); old = json.load(open(bk))
    iid = lk['itemId']
    if old.get('id') != iid:
        sys.exit('控えと結びつけの記録の在庫が違います。何も書いていません')
    import cloud_get
    cloud_get.invalidate()
    data = cloud_get.get_cloud()
    it = next((x for x in data['inventory'] if x['id'] == iid), None)
    if not it:
        sys.exit('在庫が見つかりません。何も書いていません')
    if it.get('status') == 'sold':
        print('警告：もう売れた在庫なので戻しません（%s）' % (it.get('productName') or ''))
        sys.exit(0)
    if (it.get('mgmtNo') or '') != lk['mgmtNo']:
        print('警告：今の管理番号 %s は、結びつけで書いた %s と違います（アプリで直された可能性）。戻さず、何も書いていません' % (it.get('mgmtNo'), lk['mgmtNo']))
        sys.exit(0)
    keys = ('listDate', 'mgmtNo', 'status', 'mgmtNoPrev')
    if os.path.exists(os.path.join(d, 'measure.json')):   # link でスマホの実寸も書いた時は、採寸も前に戻す（2026-12-15）
        keys += ('measure', 'sizeM1', 'sizeM2', 'sizeM3', 'sizeM4')
    rec = dict(it)
    for k in keys:
        if k in old:
            rec[k] = old[k]
        else:
            rec.pop(k, None)
    rec['updatedAt'] = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    cp = os.path.join(d, 'backup_before_unlink.json')   # 戻す前の在庫の控え
    json.dump(it, open(cp, 'w'), ensure_ascii=False)
    req = urllib.request.Request(DATA_API, method='POST', data=json.dumps({'invUpsert': [{'id': iid, 'data': rec}]}).encode(), headers={'Content-Type': 'application/json'})
    r = json.loads(urllib.request.urlopen(req, timeout=60).read())
    cloud_get.invalidate()
    if r.get('error'):
        print(r)
        sys.exit(1)
    # 2回外さないよう、使い終わった控えは名前を変える
    os.rename(bk, os.path.join(d, 'backup_inv_undone_%s.json' % int(time.time())))
    print('戻しました：%s（控え %s）' % (it.get('productName') or '', cp))
    for k in keys:
        print('  %s: %s → %s' % (k, it.get(k) or '-', rec.get(k) or '-'))

elif cmd == 'picks':
    r = call('GET')
    n = 0
    for x in r.get('jobs', []):
        if x.get('pickState') == 'waiting' and x.get('pick'):
            n += 1
            print(json.dumps({'id': x['id'], 'itemId': x['pick'].get('itemId'), 'prevItemId': x['pick'].get('prevItemId') or '', 'title': (x.get('result') or {}).get('title')}, ensure_ascii=False))
    if not n:
        print('NONE')

elif cmd == 'picked':
    rid, path = args[0], args[1]
    b = json.load(open(path))
    r = call('POST', {'action': 'picked', 'id': rid, 'status': b.get('status', 'done'), 'note': b.get('note', ''), 'result': attach_inv(rid, b.get('result', {}))})
    print('OK' if r.get('ok') else r)
    if r.get('ok'):
        print('大きい写真:', send_big(rid))
    if r.get('ok'):
        try:
            import nesage_push
            print(nesage_push.send_all(API))
        except Exception as e:
            print('通知は送れませんでした:', e)

elif cmd == 'filljs':
    # メルカリの出品・下書き画面の 商品名・説明・価格 を1回で入れる JavaScript を出す（2026-12-07 速くするため）。
    # 使い方: Q filljs <id> <値段|0> <題名|->   値段0・題名 - の欄は入れない。説明は text.txt。
    rid, price, title = args[0], int(args[1] or 0), ' '.join(args[2:])
    desc = open(os.path.join(jdir(rid), 'text.txt')).read()
    T = None if title in ('', '-') else title
    js = ("(async()=>{const set=(el,v)=>{if(!el)return false;el.focus();"
          "const pr=el.tagName==='TEXTAREA'?HTMLTextAreaElement.prototype:HTMLInputElement.prototype;"
          "Object.getOwnPropertyDescriptor(pr,'value').set.call(el,v);"
          "el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));el.blur();return true};"
          "const T=%s,D=%s,P=%s;"
          "const n=document.querySelector('input[name=name]'),d=document.querySelector('textarea[name=description]'),p=document.querySelector('input[data-testid=price-text-input]');"
          "if(T!==null)set(n,T);set(d,D);if(P)set(p,String(P));"
          "await new Promise(r=>setTimeout(r,800));"
          "return {name:T===null?'skip':!!n&&n.value===T,desc:!!d&&d.value===D,price:P?(!!p&&p.value.replace(/[^0-9]/g,'')===String(P)):'skip',descLen:d?d.value.length:0,want:D.length}})()"
          ) % (json.dumps(T, ensure_ascii=False), json.dumps(desc, ensure_ascii=False), price or 0)
    open(os.path.join(jdir(rid), 'fill.js'), 'w').write(js)
    print(js)

elif cmd == 'repinfo':
    # 写真の入れ替えの依頼（replaceOf あり）：入れ替える下書きの住所と結果を出す（2026-12-10）。Q repinfo <入れ替え先の依頼id>
    td = jdir(args[0])
    u = os.path.join(td, 'draft_url.txt')
    print(json.dumps({'draftUrl': open(u).read().strip() if os.path.exists(u) else '',
                      'result': json.load(open(os.path.join(td, 'result.json'))).get('result', {}) if os.path.exists(os.path.join(td, 'result.json')) else {}}, ensure_ascii=False))

elif cmd == 'repfinish':
    # 写真の入れ替えが終わった：Q repfinish <id> <入れ替え先の依頼id> [done|failed] [一言]
    rid, tid = args[0], args[1]
    st = args[2] if len(args) > 2 else 'done'
    note = args[3] if len(args) > 3 else ('写真を入れ替えて、下書きを上書き保存しました' if st == 'done' else '写真を入れ替えられませんでした')
    tr = os.path.join(jdir(tid), 'result.json')
    res = json.load(open(tr)).get('result', {}) if os.path.exists(tr) else {}
    res = {k: res.get(k) for k in ('title', 'item', 'mgmtNo', 'price', 'purchasePrice') if res.get(k) is not None}
    r = call('POST', {'action': 'finish', 'id': rid, 'status': 'failed' if st == 'failed' else 'done', 'note': note, 'result': res})
    print('OK' if r.get('ok') else r)
    if r.get('ok') and st != 'failed':
        print('入れ替え先の一覧の写真:', send_thumb(rid, tid)); print('大きい写真:', send_big(rid, tid))
        try:
            import nesage_push
            print(nesage_push.send_all(API))
        except Exception as e:
            print('通知は送れませんでした:', e)

elif cmd == 'thumb':
    # 売る写真の1枚目の控えを依頼に足す（一覧で仕入れの写真と見比べるため。2026-12-10）。Q thumb <id> [<id> …]
    for rid in args:
        print(rid, send_thumb(rid)); print(rid, send_big(rid))

elif cmd == 'finish':
    rid, path = args[0], args[1]
    b = json.load(open(path))
    r = call('POST', {'action': 'finish', 'id': rid, 'status': b.get('status', 'done'), 'note': b.get('note', ''), 'result': attach_inv(rid, b.get('result', {}))})
    print('OK' if r.get('ok') else r)
    if r.get('ok'):
        print('大きい写真:', send_big(rid)); print('売る写真の控え:', send_thumb(rid))   # スマホが古くて控えを送らなかった依頼のため（あれば上書き）
    if r.get('ok'):
        try:
            import nesage_push
            print(nesage_push.send_all(API))
        except Exception as e:
            print('通知は送れませんでした:', e)

else:
    r = call('GET')
    print('Mac が最後に見た時刻:', r.get('macSeenAt'))
    for x in r.get('jobs', []):
        print(x['id'], x.get('createdAt'), x['count'], '枚', x['status'], x.get('memo', ''), json.dumps(x.get('result') or {}, ensure_ascii=False)[:120], x.get('note', ''))
