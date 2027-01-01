"""クラウド取得の共通部品（Supabase転送量・Disk IOの節約）。
- 同じ実行内では1回しか GET しない（2回目以降はメモリのコピーを返す）
- 読むだけの調査は get_cloud(max_age=600) で、10分以内に誰かが取った内容をファイルから使い回せる（2026-10-30 Disk IO枯渇でUnhealthyになった対策）。
  書き込み前の重複チェックなどは既定（max_age=0＝必ず取り直す）のまま使う
- ?full=1 は絶対に使わない（既定の軽量版のみ）
- 自分で POST した後は invalidate() を呼ぶ（次の get_cloud は取り直す。ファイルの使い回しも消す）
- 失敗時は間隔をあけて最大3回まで（すぐ何度も叩くとDBに追い打ちになる）
"""
import gzip, json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_gate  # noqa: E402,F401  ヤフオク・ラクマ・メルカリは1ページずつ・間をあけて読む（読みすぎよけ 2027-01-01）

API = 'https://nobisyop.vercel.app/api/data'
CACHE_FILE = '/tmp/nobushop_cloud_cache.json'
CACHE_TTL = 600
_cache = None


def get_cloud(retries=3, timeout=120, wait=20, max_age=0):
    global _cache
    if _cache is not None:
        return _cache
    try:
        if max_age and time.time() - os.path.getmtime(CACHE_FILE) < max_age:
            with open(CACHE_FILE) as fh:
                _cache = json.load(fh)
                return _cache
    except (OSError, ValueError):
        pass
    for attempt in range(retries):
        try:
            # gzip で受け取る（2026-12-09。サーバーの中で縮めて送れるので、Vercel の転送量が約1/4〜1/5になる）
            req = urllib.request.Request(API, headers={'Accept-Encoding': 'gzip'})
            with urllib.request.urlopen(req, timeout=timeout) as fh:
                raw = fh.read()
                if fh.headers.get('Content-Encoding') == 'gzip':
                    raw = gzip.decompress(raw)
                _cache = json.loads(raw)
            try:
                with open(CACHE_FILE + '.tmp', 'w') as fh:
                    json.dump(_cache, fh, ensure_ascii=False)
                os.replace(CACHE_FILE + '.tmp', CACHE_FILE)
            except OSError:
                pass
            return _cache
        except Exception as e:
            print(f'  取得リトライ {attempt + 1}: {e}', file=sys.stderr)
            if attempt < retries - 1:
                time.sleep(wait * (attempt + 1))
    raise SystemExit('クラウドから取得できませんでした')


def recent_only(rows):
    """2026-12-22 に Seller Book から移した昔の取引（2023〜2025年に終わった物）を除く。
    題名が短く、今の出品と「似ている」と当たりやすいので、売れ残り・二重売れ・相場の照らし合わせでは使わない"""
    return [x for x in rows or [] if x.get('importBatch') != 'sb1222']


def invalidate():
    global _cache
    _cache = None
    try:
        os.remove(CACHE_FILE)
    except OSError:
        pass
