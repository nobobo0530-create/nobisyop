// /api/yahoo-photos – ヤフオクの仕入れページの写真を取る（読むだけ）
//   GET ?aid=オークションID → { ok, title, imgs: [url…] }
//   GET ?img=写真のURL      → 写真そのもの（auctions.c.yimg.jp だけ。アプリ内で縮めて在庫の写真にするため）
// まとめ買いを分けた商品に、1点ずつの写真を入れ直す時に使う（2026-12-05 ユーザー要望）

const SYNC_TOKEN = process.env.SYNC_TOKEN || '';
const UA = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';

export default async function handler(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, X-Sync-Token');
  if (req.method === 'OPTIONS') { res.status(200).end(); return; }
  if (req.method !== 'GET') { res.status(405).json({ error: 'Method not allowed' }); return; }
  if (SYNC_TOKEN && req.headers['x-sync-token'] !== SYNC_TOKEN) {
    res.status(401).json({ error: '認証エラー' }); return;
  }
  const { aid, img } = req.query || {};
  try {
    if (img) {
      let u;
      try { u = new URL(String(img)); } catch (_) { res.status(400).json({ error: 'URLが正しくありません' }); return; }
      if (u.protocol !== 'https:' || !/(^|\.)yimg\.jp$/.test(u.hostname)) { res.status(400).json({ error: 'ヤフオクの写真だけ取れます' }); return; }
      const r = await fetch(u.toString(), { headers: { 'User-Agent': UA } });
      if (!r.ok) { res.status(r.status).json({ error: `写真を取れませんでした（${r.status}）` }); return; }
      const buf = Buffer.from(await r.arrayBuffer());
      res.setHeader('Content-Type', r.headers.get('content-type') || 'image/jpeg');
      res.setHeader('Cache-Control', 'public, max-age=86400');
      res.status(200).send(buf);
      return;
    }
    const id = String(aid || '').trim();
    if (!/^[a-z]?\d{6,}$/i.test(id)) { res.status(400).json({ error: 'オークションIDが正しくありません' }); return; }
    const r = await fetch('https://auctions.yahoo.co.jp/jp/auction/' + id, { headers: { 'User-Agent': UA, 'Accept-Language': 'ja' } });
    if (!r.ok) { res.status(200).json({ ok: false, error: `仕入れページを開けませんでした（${r.status}）` }); return; }
    const page = await r.text();
    const m = page.match(/<script id="__NEXT_DATA__"[^>]*>([\s\S]*?)<\/script>/);
    if (!m) { res.status(200).json({ ok: false, error: '仕入れページの形が読めませんでした' }); return; }
    const nd = JSON.parse(m[1]);
    const it = nd?.props?.pageProps?.initialState?.item?.detail?.item || {};
    const imgs = (it.img || []).map(x => x && x.image).filter(Boolean);
    res.setHeader('Cache-Control', 'no-store');
    res.status(200).json({ ok: true, title: it.title || '', imgs });
  } catch (e) {
    console.error('[api/yahoo-photos] error:', e.message);
    res.status(500).json({ error: e.message });
  }
}
