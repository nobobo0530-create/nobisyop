// /api/yahoo-photos – ヤフオクの仕入れページの写真を取る（読むだけ）
//   GET ?aid=オークションID → { ok, title, imgs: [url…] }
//   GET ?img=写真のURL      → 写真そのもの（auctions.c.yimg.jp だけ。アプリ内で縮めて在庫の写真にするため）
// まとめ買いを分けた商品に、1点ずつの写真を入れ直す時に使う（2026-12-05 ユーザー要望）

const SYNC_TOKEN = process.env.SYNC_TOKEN || '';
const UA = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';

// ---- 採寸の読み取り（項目名が書いてある数字だけ。順番が書いていない「28×19×11」は読まない）----
const WORDS = /cm|ｃｍ|㎝|センチ|丈|身幅|肩幅|袖|胸|サイズ|ｻｲｽﾞ|号|タテ|ヨコ|マチ|縦|横|高さ|幅|持ち手|ハンドル|ショルダー|ストラップ|W\s*[:：]?\s*約?\d|H\s*[:：]?\s*約?\d|D\s*[:：]?\s*約?\d/;
const NOISE = /同梱|返品|発送|着払|トルソー|管理番号|古物|サイズ感|誤差|地域|^\d+サイズ$|事業所|領収書|配送/;
const LABELS = [
  // [項目, 名前の形]。先に書いた物を優先（「脇下からの袖丈」は袖丈ではないので読まない）
  ['totalLength', /総丈/], ['length', /着丈|^丈$/], ['chest', /身幅|脇下幅/], ['shoulder', /肩幅/],
  ['sleeve', /^(?!.*脇).*袖丈/], ['yuki', /裄丈|ゆき丈|ユキ丈/],
  ['h', /^(縦|タテ|高さ|H)$/i], ['w', /^(横|ヨコ|幅|W)$/i], ['d', /^(マチ|奥行き?|D)$/i],
  ['handle', /持ち手|ハンドル/], ['strap', /ショルダー|ストラップ/],
];
const z2h = s => String(s).replace(/[０-９．：Ａ-Ｚａ-ｚ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0)).replace(/ｃｍ|㎝|センチ/g, 'cm').replace(/[ｘＸxX＊*]/g, '×');
const keyOf = lab => { const l = lab.replace(/[\s　・:：()（）【】\[\]約]/g, ''); for (const [k, re] of LABELS) if (re.test(l)) return k; return null; };
function readSize(desc, title) {
  let txt = String(desc).replace(/<br\s*\/?>|<\/(div|p|tr|li|td|th)>/gi, '\n').replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&#(\d+);/g, (_, n) => String.fromCharCode(n));
  const lines = txt.split(/[\n\r]+/).map(x => x.replace(/[ \t　]+/g, ' ').trim()).filter(x => x && x.length < 220 && WORDS.test(x) && !NOISE.test(x)).slice(0, 30);
  const out = {};
  const put = (k, v, unit) => {
    let n = parseFloat(v); if (!(n > 0)) return;
    if (unit === 'mm' && n > 250) n = n / 10;      // 本当に mm の時だけ cm に（「約38×68 mm」のような書き間違いはそのまま cm）
    if (!(n > 0 && n < 250) || out[k]) return;
    out[k] = String(Math.round(n * 10) / 10);
  };
  const lot = /まとめ|\d+点|セット|\d+着/.test(title);
  if (!lot) for (const raw of lines) {
    const s = z2h(raw);
    const unit = /mm/.test(s) && !/cm/.test(s) ? 'mm' : 'cm';
    // ① 「肩幅×着丈×身幅×袖丈：約38×68×48×50」「W×H×D：35×28×10」（名前と数字が同じ数）
    const m1 = s.match(/([^\s:：]+(?:×[^\s:：]+)+)\s*[:：]?\s*約?\s*(\d+(?:\.\d+)?(?:\s*(?:cm|mm)?\s*×\s*約?\s*\d+(?:\.\d+)?)+)/);
    if (m1) {
      const labs = m1[1].split('×'), vals = m1[2].split('×').map(x => x.replace(/[^\d.]/g, ''));
      const ks = labs.map(keyOf);
      if (labs.length === vals.length && ks.every(Boolean)) { ks.forEach((k, i) => put(k === 'strap' ? 'strapMax' : k, vals[i], unit)); continue; }
    }
    // ② 「着丈 約68cm」「縦25cm 横29cm マチ10cm」「H18.5cm×W31cm×D11cm」
    const re = /(総丈|着丈|身幅|脇下幅|肩幅|脇下からの袖丈|袖丈|裄丈|ゆき丈|ユキ丈|縦|タテ|高さ|横|ヨコ|マチ|奥行き?|持ち手(?:の長さ)?|ハンドル(?:の長さ)?|ショルダー(?:の長さ)?|ストラップ(?:の長さ)?|(?<![A-Za-z])[WHD](?![A-Za-z]))\s*(?:[（(][^）)]{0,20}[）)])?\s*[:：]?\s*(?:最長|最大)?\s*約?\s*(\d+(?:\.\d+)?)(?:\s*[〜~～\-]\s*(\d+(?:\.\d+)?))?/g;
    let m;
    while ((m = re.exec(s))) {
      const k = keyOf(m[1]); if (!k) continue;
      if (k === 'strap') { if (m[3]) { put('strapMin', m[2], unit); put('strapMax', m[3], unit); } else put('strapMax', m[2], unit); continue; }
      if (m[3]) continue;   // 「63〜64」のような幅のある数字は入れない
      put(k, m[2], unit);
    }
  }
  return { sizeLines: lines.slice(0, 12), parsed: out, lot };
}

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
    if (req.query && req.query.size) {
      // 出品文の画面の「実寸」用（2026-12-05）：説明文から採寸の行を拾い、項目名がはっきり書いてある数字だけ読む
      const desc = Object.keys(it).filter(k => /escription/.test(k)).map(k => typeof it[k] === 'string' ? it[k] : Array.isArray(it[k]) ? it[k].join(' ') : '').join('\n');
      const seller = JSON.stringify(it.seller || {});
      res.status(200).json({ ok: true, title: it.title || '', ...readSize(desc, it.title || ''), sheet: /エルミ/.test(seller) && imgs.length ? imgs[imgs.length - 1] : '' });
      return;
    }
    res.status(200).json({ ok: true, title: it.title || '', imgs });
  } catch (e) {
    console.error('[api/yahoo-photos] error:', e.message);
    res.status(500).json({ error: e.message });
  }
}
