// /api/data – サーバーサイドSupabaseプロキシ
// クライアントはSupabaseに直接アクセスしない構造にすることで
// iOS Safari の CORS / Load failed 問題を完全に解消する

import { createHash } from 'node:crypto';
import { gzipSync } from 'node:zlib';

// 大きい JSON は、受け手が gzip を受け取れる時だけ関数の中で縮めて返す（2026-12-09：全件の読み込みが1回約7MBで、
// Vercel の転送量〔関数→配信網〕の無料枠を使い切りかけた。縮めると約1/4〜1/5）。受け取れない受け手にはそのまま返す
function sendJsonZ(req, res, obj) {
  const body = JSON.stringify(obj);
  const ae = String((req.headers && req.headers['accept-encoding']) || '');
  if (body.length > 20000 && /\bgzip\b/.test(ae)) {
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    res.setHeader('Content-Encoding', 'gzip');
    res.setHeader('Vary', 'Accept-Encoding');
    return res.status(200).end(gzipSync(body, { level: 6 }));
  }
  return res.json(obj);
}

const SB_URL = process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL || '';
const SB_KEY = process.env.SUPABASE_ANON_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || '';
// ★ 同期トークン認証: Vercel環境変数 SYNC_TOKEN を設定すると有効になる
// 未設定の間は従来どおり動作する（後方互換・デプロイ直後にアプリが壊れない）
const SYNC_TOKEN = process.env.SYNC_TOKEN || '';

let _timings = null; // GET中だけ配列。Server-Timing用
async function sbFetch(path, options = {}) {
  const _t0 = Date.now();
  try { return await sbFetchInner(path, options); }
  finally { if (_timings) _timings.push(`${path.split('?')[0].replace(/[^a-z_]/g,'')}${_timings.length};dur=${Date.now() - _t0}`); }
}
async function sbFetchInner(path, options = {}) {
  const url = `${SB_URL}/rest/v1/${path}`;
  const resp = await fetch(url, {
    ...options,
    headers: {
      'apikey': SB_KEY,
      'Authorization': `Bearer ${SB_KEY}`,
      'Content-Type': 'application/json',
      'Accept': 'application/json',
      ...(options.headers || {}),
    },
  });
  const text = await resp.text();
  if (!resp.ok) throw new Error(`[${resp.status}] ${text.slice(0, 300)}`);
  return text ? JSON.parse(text) : null;
}


// ★ Anthropic APIキーはサーバー側(app_settings id='secrets')にだけ置く。GETでは絶対に返さない
// - default 設定行にはキーを書かない（POSTで必ず除去）
// - 旧データ(default にキーが残っている)は、secrets へ書き写して検証してから default から消す（移行）
const SECRETS_ID = 'secrets';
const sbUpsertSetting = (id, data) => sbFetch('app_settings', {
  method: 'POST',
  headers: { 'Prefer': 'resolution=merge-duplicates,return=minimal' },
  body: JSON.stringify([{ id, data }]),
});
async function readSecretKey() {
  const r = await sbFetch(`app_settings?select=k:data->>anthropicApiKey&id=eq.${SECRETS_ID}`);
  return (Array.isArray(r) && r[0] && typeof r[0].k === 'string') ? r[0].k : '';
}
// secrets にキーを保存し、読み戻して一致を確認する（一致しなければ例外）
async function saveSecretKey(key) {
  await sbUpsertSetting(SECRETS_ID, { anthropicApiKey: key });
  const back = await readSecretKey();
  if (back !== key) throw new Error('secrets の保存確認に失敗しました');
}
// 設定からキー関連(apiKey / hasApiKey)を除いたコピー
function stripKeyFields(s) {
  if (!s || typeof s !== 'object') return s;
  const { apiKey, hasApiKey, ...rest } = s;
  return rest;
}

// ★ 分割取得
// 在庫869点を一度にSELECTすると写真base64で30MBになり、Supabase側が
// statement timeout (57014) で落ちて「同期失敗」になる。
// 200件ずつに割って取得すれば1クエリが軽くなり落ちない。
// ★ 逐次で回すこと。並列に投げるとSupabase側が競合して statement timeout (57014) になる
// pageSize=200 が実測で最速（150だと往復が増えて遅く、無制限だとtimeoutする）
async function sbFetchPaged(path, pageSize = 200) {
  const sep = path.includes('?') ? '&' : '?';
  const all = [];
  for (let offset = 0; offset <= 100000; offset += pageSize) {
    const page = await sbFetch(`${path}${sep}limit=${pageSize}&offset=${offset}`);
    if (!Array.isArray(page) || page.length === 0) break;
    all.push(...page);
    if (page.length < pageSize) break;
  }
  return all;
}

// base64が欠けた写真を、Supabaseに保存済みの値で補う
async function preservePhotoData(rows) {
  if (!rows?.length) return rows;
  const needIds = rows
    .filter(r => (r?.data?.photos || []).some(p => p && (!p.thumbDataUrl || !p.medDataUrl)))
    .map(r => r.id);
  if (!needIds.length) return rows;

  let saved = new Map();
  try {
    // 20件ずつ（写真base64を含む行を一度に大量に引かない）
    const prev = [];
    for (let i = 0; i < needIds.length; i += 20) {
      const ids = needIds.slice(i, i + 20).map(id => `"${id}"`).join(',');
      const part = await sbFetch(`inventory?select=id,data&id=in.(${ids})`);
      if (Array.isArray(part)) prev.push(...part);
    }
    saved = new Map(prev.map(r => [
      r.id,
      new Map((r.data?.photos || []).map(p => [p.id, p])),
    ]));
  } catch(e) {
    // 取得できなければ補完をあきらめる（保存自体は続行する）
    console.warn('[api/data] 写真base64の補完に失敗:', e.message);
    return rows;
  }

  return rows.map(r => {
    const old = saved.get(r.id);
    if (!old || !Array.isArray(r.data?.photos)) return r;
    return {
      ...r,
      data: {
        ...r.data,
        photos: r.data.photos.map(p => {
          if (!p || (p.thumbDataUrl && p.medDataUrl)) return p;
          const o = old.get(p.id);
          if (!o) return p;
          return {
            ...p,
            ...(!p.thumbDataUrl && o.thumbDataUrl ? { thumbDataUrl: o.thumbDataUrl } : {}),
            ...(!p.medDataUrl   && o.medDataUrl   ? { medDataUrl:   o.medDataUrl   } : {}),
          };
        }),
      },
    };
  });
}

// ★ 古い書き込みガード用の補助関数
// 時刻を数値化（updatedAt → createdAt の順・不正値は0）
function tsOf(x) {
  const v = x && (x.updatedAt || x.createdAt);
  const t = v ? Date.parse(v) : NaN;
  return Number.isNaN(t) ? 0 : t;
}

// 保存済み行の updatedAt/createdAt だけを軽量に取得（写真base64は取らない）
// ids は分割して問い合わせる（URLが長くなりすぎないように）
async function fetchStoredStamps(table, ids) {
  const map = new Map();
  for (let i = 0; i < ids.length; i += 100) {
    const chunk = ids.slice(i, i + 100).map(id => `"${id}"`).join(',');
    const rows = await sbFetch(`${table}?select=id,updatedAt:data->>updatedAt,createdAt:data->>createdAt&id=in.(${chunk})`);
    for (const r of (Array.isArray(rows) ? rows : [])) map.set(r.id, { updatedAt: r.updatedAt, createdAt: r.createdAt });
  }
  return map;
}

// 保存済みの墓標（削除済みID → 削除時刻）を取得
async function fetchStoredTombstones() {
  const rows = await sbFetch('app_settings?select=d:data->_deletedIds&id=eq.default');
  const d = Array.isArray(rows) && rows[0] ? rows[0].d : null;
  return (d && typeof d === 'object' && !Array.isArray(d)) ? d : {};
}

// 墓標を和集合にする（同じIDは新しい時刻を採用）
function mergeTombstones(a, b) {
  const out = { ...(a || {}) };
  for (const [id, t] of Object.entries(b || {})) {
    const cur = out[id];
    if (!cur || (Date.parse(t) || 0) > (Date.parse(cur) || 0)) out[id] = t;
  }
  return out;
}

// ★ まとめ買いの表紙 settings.bundleCovers（bundleGroup → 表紙）
// settings は丸ごと上書き保存なので、端末が bundleCovers を持たない/古い状態で送ると表紙が消える。
// 墓標と同様に、保存済みと送信分をキーごとにマージする（クライアントの mergeBundleCovers/pickCover と同じ規則）
async function fetchStoredBundleCovers() {
  const rows = await sbFetch('app_settings?select=b:data->bundleCovers&id=eq.default');
  const b = Array.isArray(rows) && rows[0] ? rows[0].b : null;
  return (b && typeof b === 'object' && !Array.isArray(b)) ? b : {};
}
const COVER_RANK = { manual: 3, splitOrigin: 2, firstMember: 1 };
function pickCover(a, b) {
  if (!a) return b;
  if (!b) return a;
  const ra = COVER_RANK[a.source] || 0, rb = COVER_RANK[b.source] || 0;
  let w = a, l = b;
  if (ra !== rb) { if (rb > ra) { w = b; l = a; } }
  else {
    const ta = Date.parse(a.setAt) || 0, tb = Date.parse(b.setAt) || 0;
    if (a.source === 'manual' ? tb > ta : tb < ta) { w = b; l = a; }
  }
  if (!w.thumbDataUrl && l.thumbDataUrl && l.photoId === w.photoId) return { ...w, thumbDataUrl: l.thumbDataUrl };
  return w;
}
function mergeBundleCovers(a, b) {
  const out = {};
  for (const k of new Set([...Object.keys(a || {}), ...Object.keys(b || {})])) {
    const v = pickCover((a || {})[k], (b || {})[k]);
    if (v) out[k] = v;
  }
  return out;
}

// ★ 表紙サムネイル(base64)は settings 行に入れず、専用行 app_settings id='coverThumbs' に置く（2026-10-30）
//   data = { "<bundleGroupId>": "data:image/jpeg;base64,...", ... }（約1.3MB）
//   settings の保存のたびにこの重い行を書き直さないため。変わったキーだけ更新する。
//   署名(sig)は小さい別行 id='coverThumbsMeta' に置き、GETで安く返す（重い行を毎回読まない）
const COVER_THUMBS_ID = 'coverThumbs';
const COVER_META_ID = 'coverThumbsMeta';
const isThumb = (v) => typeof v === 'string' && v.startsWith('data:image');
const thumbsSig = (t) => 'c1:' + createHash('md5').update(JSON.stringify(Object.keys(t).sort().map(k => [k, t[k]]))).digest('hex');
async function readCoverThumbsRow() {
  // 行が無いときは空。通信エラーは例外のまま（呼び出し側で「消さない」判断をする）
  const rows = await sbFetch(`app_settings?select=data&id=eq.${COVER_THUMBS_ID}`);
  const d = Array.isArray(rows) && rows[0] ? rows[0].data : null;
  return (d && typeof d === 'object' && !Array.isArray(d)) ? d : {};
}
// upserts: {group: thumb} / removals: [group]。変わるものがあるときだけ書く。書いたら true
async function writeCoverThumbs(upserts, removals) {
  const cur = await readCoverThumbsRow();
  const next = { ...cur };
  let changed = false;
  for (const [k, v] of Object.entries(upserts || {})) {
    if (isThumb(v) && next[k] !== v) { next[k] = v; changed = true; }
  }
  for (const k of (removals || [])) {
    if (Object.prototype.hasOwnProperty.call(next, k)) { delete next[k]; changed = true; }
  }
  if (!changed) return false;
  await sbUpsertSetting(COVER_THUMBS_ID, next);
  await sbUpsertSetting(COVER_META_ID, { sig: thumbsSig(next), n: Object.keys(next).length });
  return true;
}

// ★ 古い端末の状態でクラウドの新しいデータを上書きしないためのガード
// - 保存済みより古い（updatedAt/createdAt が小さい）行は書かない
// - 墓標（削除済み）にあるIDは書かない
// 戻り値: { rows: 書いてよい行, skipped: 破棄したID }
// ガード自体が失敗したら全件書く（保存をブロックしない）
async function guardRows(table, rows, tombstones, skipped) {
  if (!rows?.length) return rows;
  try {
    const stored = await fetchStoredStamps(table, rows.map(r => r.id));
    return rows.filter(r => {
      if (tombstones && Object.prototype.hasOwnProperty.call(tombstones, r.id)) { skipped.push(r.id); return false; }
      const st = stored.get(r.id);
      if (st && tsOf(r.data) < tsOf(st)) { skipped.push(r.id); return false; }
      return true;
    });
  } catch(e) {
    console.warn(`[api/data] ${table} の古い書き込みガードに失敗（全件保存します）:`, e.message);
    return rows;
  }
}

export default async function handler(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, X-Sync-Token');
  res.setHeader('Cache-Control', 'no-store');

  if (req.method === 'OPTIONS') { res.status(200).end(); return; }

  // ★ 認証チェック（SYNC_TOKEN 設定時のみ）
  if (SYNC_TOKEN && req.headers['x-sync-token'] !== SYNC_TOKEN) {
    res.status(401).json({ ok: false, error: '認証エラー: 設定タブで同期トークンを入力してください' });
    return;
  }

  if (!SB_URL || !SB_KEY) {
    res.status(500).json({ ok: false, error: 'Supabase env vars not set on server' });
    return;
  }

  try {
    // ── GET: 全データ取得 ──────────────────────────────────────
    if (req.method === 'GET') {
      // ★ 写真base64を一括で引かない設計（2026-10-07）
      //  - 既定は常に軽量（写真は id/thumbId と hasThumb/hasMed の有無フラグだけ）。
      //    ツール（tools/*.py）が ?light なしで呼んでも30MBを引かない
      //  - 写真の復元は ?photoIds=<商品id,...>（最大20件）でその商品だけ取得
      //  - どうしても全件base64が要るときだけ ?full=1（通常は使わない）
      //  - DBに `light` 列があればそれを読む（data列の巨大TOASTに触らない）。無ければ従来の読み方に自動で戻る
      // ★ 変更チェック（?sig=1）: Supabase側の関数 nobushop_sig()（SQLは tools/sql/nobushop_sig.sql）が
      //   在庫(light)・売上・設定4行の内容ハッシュだけを返す（数百バイト）。
      //   中身が1バイトでも変われば署名が変わる。関数が無い/失敗のときは sig:null（クライアントは必ず全件取得に戻る）
      if (req.query?.sig === '1') {
        try {
          const r = await sbFetch('rpc/nobushop_sig', { method: 'POST', body: '{}' });
          const sig = 'r1:' + createHash('md5').update(JSON.stringify(r)).digest('hex');
          res.json({ ok: true, sig, n: { inventory: r?.inv?.n ?? null, sales: r?.sales?.n ?? null } });
        } catch(e) {
          res.json({ ok: true, sig: null, reason: String(e.message || e).slice(0, 120) });
        }
        return;
      }

      // ★ 表紙サムネイル専用の取得（?coverThumbs=1）。settings には入っていない
      if (req.query?.coverThumbs === '1') {
        const t = await readCoverThumbsRow();
        res.json({ ok: true, coverThumbs: t, coverThumbsSig: thumbsSig(t), n: Object.keys(t).length });
        return;
      }

      // ★ 紐付け直前の最新確認（?check=1&saleIds=a&itemIds=b&proposalIds=c・読み取り専用・各最大10件）
      //   端末が古いまま「これで紐付け」を押して二重/誤紐付けにならないよう、その行だけをid指定で引く（軽量）。
      //   itemSales: 指定した在庫に紐付いている売上（無関係の売上に既に紐付いていないか）。取れなければ null
      if (req.query?.check === '1') {
        const ids10 = (v) => String(v || '').split(',').map(x => x.trim().replace(/"/g, '')).filter(Boolean).slice(0, 10);
        const inList = (a) => a.map(id => `"${id}"`).join(',');
        const saleIds = ids10(req.query.saleIds), itemIds = ids10(req.query.itemIds), proposalIds = ids10(req.query.proposalIds);
        const out = { ok: true, check: true, sales: [], inventory: [], itemSales: null, claudeProposals: [] };
        if (saleIds.length) {
          const rows = await sbFetch(`sales?select=id,data&id=in.(${inList(saleIds)})`);
          out.sales = (Array.isArray(rows) ? rows : []).map(r => ({ ...r.data, id: r.id }));
        }
        if (itemIds.length) {
          let rows;
          try { rows = await sbFetch(`inventory?select=id,light&id=in.(${inList(itemIds)})`); if ((rows || []).some(r => !r.light)) throw new Error('no light'); }
          catch(e) { rows = (await sbFetch(`inventory?select=id,data&id=in.(${inList(itemIds)})`)).map(r => ({ id: r.id, light: { ...r.data, photos: undefined } })); }
          out.inventory = (Array.isArray(rows) ? rows : []).map(r => ({ ...r.light, id: r.id }));
          try {
            const ls = await sbFetch(`sales?select=id,data&data->>inventoryId=in.(${inList(itemIds)})`);
            out.itemSales = (Array.isArray(ls) ? ls : []).map(r => ({ id: r.id, inventoryId: r.data?.inventoryId, needsLink: r.data?.needsLink }));
          } catch(e) { out.itemSales = null; }
        }
        if (proposalIds.length) {
          const cp = await sbFetch('app_settings?select=data&id=eq.claudeProposals', { headers: { 'Accept': 'application/vnd.pgrst.object+json' } }).catch(() => null);
          const want = new Set(proposalIds);
          // open は写真が重いので要点だけ。承認/却下済みは写真なしで小さいのでそのまま返す
          out.claudeProposals = ((cp?.data && Array.isArray(cp.data.list)) ? cp.data.list : []).filter(x => x && want.has(x.id))
            .map(x => x.status === 'open' ? { id: x.id, type: x.type, status: x.status, saleId: x.saleId, updatedAt: x.updatedAt } : x);
        }
        res.json(out);
        return;
      }

      const full = req.query?.full === '1';
      const photoIds = String(req.query?.photoIds || '').split(',').map(x => x.trim()).filter(Boolean).slice(0, 20);
      const lightenItem = (item) => (full || !Array.isArray(item.photos)) ? item
        : { ...item, photos: item.photos.map(p => ({ id: p.id, thumbId: p.thumbId, hasThumb: !!p.thumbDataUrl, hasMed: !!p.medDataUrl })) };

      if (photoIds.length) {
        const ids = photoIds.map(id => `"${id.replace(/"/g, '')}"`).join(',');
        const rows = await sbFetch(`inventory?select=id,data&id=in.(${ids})`);
        res.json({ ok: true, photos: true, inventory: (Array.isArray(rows) ? rows : []).map(r => ({ ...r.data, id: r.id })) });
        return;
      }

      const loadInventory = async () => {
        if (full) return (await sbFetchPaged('inventory?select=id,data,created_at&order=created_at.asc,id.asc')).map(r => ({ ...r.data, id: r.id }));
        // light列が使えれば小さい列だけ読む。無い(400)・失敗なら従来どおり
        try {
          const rows = await sbFetchPaged('inventory?select=id,light,created_at&order=created_at.asc,id.asc', 1000);
          const need = rows.filter(r => !r.light).map(r => r.id);
          const fill = new Map();
          for (let i = 0; i < need.length; i += 20) {
            const ids = need.slice(i, i + 20).map(id => `"${id}"`).join(',');
            const part = await sbFetch(`inventory?select=id,data&id=in.(${ids})`);
            for (const r of (Array.isArray(part) ? part : [])) fill.set(r.id, r.data);
          }
          return rows.map(r => r.light ? { ...r.light, id: r.id } : lightenItem({ ...(fill.get(r.id) || {}), id: r.id }));
        } catch(e) {
          // 列が無い(400)ときだけ従来方式へ。タイムアウト等のときは重い取り直しをせずそのままエラーにする（DBに追い打ちしない）
          if (!/\[400\]/.test(e.message)) throw e;
          return (await sbFetchPaged('inventory?select=id,data,created_at&order=created_at.asc,id.asc')).map(r => lightenItem({ ...r.data, id: r.id }));
        }
      };

      // ★ 独立したクエリは並列で投げる（設定3行は1クエリにまとめる）
      _timings = [];
      const _tAll = Date.now();
      const [inv, sales, cfgRows] = await Promise.all([
        loadInventory(),
        sbFetchPaged('sales?select=id,data,created_at&order=created_at.asc,id.asc', 500),
        sbFetch('app_settings?select=id,data&id=in.(default,receipts,storePending,secrets,coverThumbsMeta)').catch(() => null),
      ]);
      const _cfg = new Map((Array.isArray(cfgRows) ? cfgRows : []).map(r => [r.id, r.data]));
      const cfg = { data: _cfg.get('default') };
      // ★ APIキー: secrets を優先。default に旧キーが残っていれば移行（書き写し→検証→default から除去）
      const legacyKey = (typeof cfg.data?.apiKey === 'string') ? cfg.data.apiKey.trim() : '';
      let secretKey = (typeof _cfg.get('secrets')?.anthropicApiKey === 'string') ? _cfg.get('secrets').anthropicApiKey : '';
      if (cfg.data && Object.prototype.hasOwnProperty.call(cfg.data, 'apiKey')) {
        try {
          if (!secretKey && legacyKey) { await saveSecretKey(legacyKey); secretKey = legacyKey; }
          if (secretKey || !legacyKey) {
            // 直前に最新のdefault行を読み直して、キーだけ除いて書き戻す（他の変更を巻き込まない）
            const fresh = await sbFetch('app_settings?select=data&id=eq.default', { headers: { 'Accept': 'application/vnd.pgrst.object+json' } });
            if (fresh?.data && Object.prototype.hasOwnProperty.call(fresh.data, 'apiKey')) {
              await sbUpsertSetting('default', stripKeyFields(fresh.data));
            }
          }
        } catch(e) { console.warn('[api/data] APIキー移行に失敗（次回再試行）:', e.message); }
      }
      const hasApiKey = !!(secretKey || legacyKey);
      const rcp = { data: _cfg.get('receipts') };
      const sp = { data: _cfg.get('storePending') };
      res.setHeader('Server-Timing', `total;dur=${Date.now() - _tAll}, ` + _timings.join(', '));
      _timings = null;

      // ★ Claudeの確認待ち（id=claudeProposals・小さい）
      const cp = await sbFetch('app_settings?select=data&id=eq.claudeProposals', {
        headers: { 'Accept': 'application/vnd.pgrst.object+json' },
      }).catch(() => null);

      // 表紙サムネイルは settings に含めない（旧データに残っていても除いて返す）。署名だけ添える
      let settingsOut = cfg?.data ? { ...stripKeyFields(cfg.data), hasApiKey } : null;
      if (settingsOut && settingsOut.bundleCovers && typeof settingsOut.bundleCovers === 'object') {
        const bc = {};
        for (const [k, v] of Object.entries(settingsOut.bundleCovers)) {
          if (v && typeof v === 'object') { const { thumbDataUrl, ...rest } = v; bc[k] = rest; } else bc[k] = v;
        }
        settingsOut = { ...settingsOut, bundleCovers: bc };
      }
      const _meta = _cfg.get('coverThumbsMeta');
      sendJsonZ(req, res, {
        ok: true,
        light: !full,
        coverThumbsSig: (_meta && typeof _meta.sig === 'string') ? _meta.sig : null,
        inventory: inv,
        sales:     (Array.isArray(sales) ? sales : []).map(r => ({ ...r.data, id: r.id })),
        settings:  settingsOut,
        receipts:  (rcp?.data && Array.isArray(rcp.data.list)) ? rcp.data.list : [],
        storePending: (sp?.data && Array.isArray(sp.data.list)) ? sp.data.list : [],
        claudeProposals: (cp?.data && Array.isArray(cp.data.list)) ? cp.data.list : [],
      });

    // ── POST: 差分保存（upsert / delete）──────────────────────
    } else if (req.method === 'POST') {
      const { invUpsert, invDelete, salesUpsert, salesDelete, settings, receipts, storePendingUpsert, proposalsUpsert, coverThumbsUpsert } = req.body || {};
      const ops = [];

      const skipped = [];

      // ★ 古い書き込みガード（墓標 + updatedAt 比較）
      // 取得に失敗したら従来どおり全件書く
      let tombstones = null;
      if (invUpsert?.length || salesUpsert?.length || settings !== undefined) {
        try { tombstones = await fetchStoredTombstones(); }
        catch(e) { console.warn('[api/data] 墓標の取得に失敗（ガードなしで続行）:', e.message); }
      }
      const guardedInv   = await guardRows('inventory', invUpsert, tombstones, skipped);
      const guardedSales = await guardRows('sales', salesUpsert, tombstones, skipped);

      // ★ 写真base64の消失防止
      // light モードで受け取ったデータをそのまま書き戻すと、保存済みの
      // thumbDataUrl / medDataUrl（写真の3重バックアップの1つ）が消えてしまう。
      // base64が欠けている写真は、保存済みの値をサーバー側で埋め直す。
      // hasThumb/hasMed はGET時にサーバーが付ける表示用フラグ。保存データに混ぜない
      const stripFlags = (rows) => (rows || []).map(r => (Array.isArray(r?.data?.photos) && r.data.photos.some(p => p && ('hasThumb' in p || 'hasMed' in p)))
        ? { ...r, data: { ...r.data, photos: r.data.photos.map(p => { if (!p) return p; const { hasThumb, hasMed, ...rest } = p; return rest; }) } } : r);
      const invRows = stripFlags(await preservePhotoData(stripFlags(guardedInv)));
      const salesRows = guardedSales;

      if (invRows?.length)
        ops.push(sbFetch('inventory', {
          method: 'POST',
          headers: { 'Prefer': 'resolution=merge-duplicates,return=minimal' },
          body: JSON.stringify(invRows),
        }));
      if (invDelete?.length) {
        const ids = invDelete.map(id => `"${id}"`).join(',');
        ops.push(sbFetch(`inventory?id=in.(${ids})`, { method: 'DELETE' }));
      }
      if (salesRows?.length)
        ops.push(sbFetch('sales', {
          method: 'POST',
          headers: { 'Prefer': 'resolution=merge-duplicates,return=minimal' },
          body: JSON.stringify(salesRows),
        }));
      if (salesDelete?.length) {
        const ids = salesDelete.map(id => `"${id}"`).join(',');
        ops.push(sbFetch(`sales?id=in.(${ids})`, { method: 'DELETE' }));
      }
      if (settings !== undefined) {
        // ★ 墓標(_deletedIds)は保存済みと送信分の和集合にする（クライアントが消せないように）
        // 墓標を取得できなかった場合は従来どおりそのまま書く
        let settingsData = settings;
        if (tombstones && settings && typeof settings === 'object') {
          const merged = mergeTombstones(tombstones, settings._deletedIds);
          if (Object.keys(merged).length) settingsData = { ...settings, _deletedIds: merged };
        }
        // ★ 表紙(bundleCovers)も保存済みとキーごとにマージ（取得に失敗したら送信分のまま）
        //   サムネイル(thumbDataUrl)は settings 行に残さず coverThumbs 行へ移す。
        //   移せなかったとき(書き込み失敗)はサムネイルを消さず settings に残す（データを失わない）
        if (settingsData && typeof settingsData === 'object') {
          try {
            const storedCovers = await fetchStoredBundleCovers();
            const mc = mergeBundleCovers(storedCovers, settingsData.bundleCovers);
            if (Object.keys(mc).length) {
              const ups = {}, rem = [];
              for (const [k, v] of Object.entries(mc)) {
                if (v && isThumb(v.thumbDataUrl)) ups[k] = v.thumbDataUrl;
                else if (v && storedCovers[k] && storedCovers[k].photoId !== v.photoId) rem.push(k); // 表紙の写真が変わりサムネイル未提供 → 古いサムネイルを捨てる
              }
              let moved = true;
              if (Object.keys(ups).length || rem.length) {
                try { await writeCoverThumbs(ups, rem); }
                catch(e) { moved = false; console.warn('[api/data] coverThumbs の保存に失敗（サムネイルは settings に残します）:', e.message); }
              }
              const covers = {};
              for (const [k, v] of Object.entries(mc)) {
                if (v && typeof v === 'object' && !moved) covers[k] = v;
                else if (v && typeof v === 'object') { const { thumbDataUrl, ...rest } = v; covers[k] = rest; }
                else covers[k] = v;
              }
              settingsData = { ...settingsData, bundleCovers: covers };
            }
          } catch(e) { console.warn('[api/data] bundleCovers の取得に失敗（マージなしで続行）:', e.message); }
        }
        // ★ APIキー: 空/未指定では何も消さない。新しい値だけ secrets へ。default には絶対に書かない
        const incomingKey = (settings && typeof settings === 'object' && typeof settings.apiKey === 'string') ? settings.apiKey.trim() : '';
        if (incomingKey) {
          const cur = await readSecretKey().catch(() => null);
          if (cur !== incomingKey) await saveSecretKey(incomingKey);
        } else {
          // 旧データに備える: secrets が空で default にキーが残っていれば、default を上書きする前に secrets へ退避
          const cur = await readSecretKey().catch(() => null);
          if (cur === '') {
            const lg = await sbFetch('app_settings?select=k:data->>apiKey&id=eq.default').catch(() => null);
            const lk = (Array.isArray(lg) && lg[0] && typeof lg[0].k === 'string') ? lg[0].k.trim() : '';
            if (lk) await saveSecretKey(lk);
          }
        }
        settingsData = stripKeyFields(settingsData);
        ops.push(sbFetch('app_settings', {
          method: 'POST',
          headers: { 'Prefer': 'resolution=merge-duplicates,return=minimal' },
          body: JSON.stringify([{ id: 'default', data: settingsData }]),
        }));
      }
      // ★ レシートを保存（list 全体を上書き保存）
      if (receipts !== undefined)
        ops.push(sbFetch('app_settings', {
          method: 'POST',
          headers: { 'Prefer': 'resolution=merge-duplicates,return=minimal' },
          body: JSON.stringify([{ id: 'receipts', data: { list: receipts } }]),
        }));

      // ★ 店舗仕入れ未入力: 保存済みの行を読み、id単位で updatedAt の新しい方を採用してから書く（端末・ツール同時書き込みで消し合わない）
      if (Array.isArray(storePendingUpsert) && storePendingUpsert.length) {
        const cur = await sbFetch('app_settings?select=data&id=eq.storePending', {
          headers: { 'Accept': 'application/vnd.pgrst.object+json' },
        }).catch(() => null);
        const map = new Map(((cur?.data && Array.isArray(cur.data.list)) ? cur.data.list : []).filter(x => x && x.id).map(x => [x.id, x]));
        const ts = (x) => { const t = new Date(x?.updatedAt || 0).getTime(); return isNaN(t) ? 0 : t; };
        for (const e of storePendingUpsert) {
          if (!e || !e.id) continue;
          const ex = map.get(e.id);
          if (!ex || ts(e) >= ts(ex)) map.set(e.id, e);
        }
        ops.push(sbFetch('app_settings', {
          method: 'POST',
          headers: { 'Prefer': 'resolution=merge-duplicates,return=minimal' },
          body: JSON.stringify([{ id: 'storePending', data: { list: Array.from(map.values()) } }]),
        }));
      }

      // ★ Claudeの確認待ち: storePending と同じく id 単位で updatedAt の新しい方を採用
      if (Array.isArray(proposalsUpsert) && proposalsUpsert.length) {
        const cur = await sbFetch('app_settings?select=data&id=eq.claudeProposals', {
          headers: { 'Accept': 'application/vnd.pgrst.object+json' },
        }).catch(() => null);
        const map = new Map(((cur?.data && Array.isArray(cur.data.list)) ? cur.data.list : []).filter(x => x && x.id).map(x => [x.id, x]));
        const ts = (x) => { const t = new Date(x?.updatedAt || 0).getTime(); return isNaN(t) ? 0 : t; };
        for (const e of proposalsUpsert) {
          if (!e || !e.id) continue;
          const ex = map.get(e.id);
          if (!ex || ts(e) >= ts(ex)) map.set(e.id, e);
        }
        ops.push(sbFetch('app_settings', {
          method: 'POST',
          headers: { 'Prefer': 'resolution=merge-duplicates,return=minimal' },
          body: JSON.stringify([{ id: 'claudeProposals', data: { list: Array.from(map.values()) } }]),
        }));
      }

      // ★ 表紙サムネイルだけの書き込み（移行ツール用・クライアントの直接送信用）
      if (coverThumbsUpsert && typeof coverThumbsUpsert === 'object' && !Array.isArray(coverThumbsUpsert) && Object.keys(coverThumbsUpsert).length) {
        await writeCoverThumbs(coverThumbsUpsert, []);
      }

      await Promise.all(ops);
      if (skipped.length) console.warn(`[api/data] 古い/削除済みの書き込みを ${skipped.length} 件スキップ:`, skipped.slice(0, 20).join(','));
      res.json({ ok: true, skipped });

    } else {
      res.status(405).json({ error: 'Method not allowed' });
    }
  } catch(e) {
    console.error('[api/data] error:', e.message);
    res.status(500).json({ ok: false, error: e.message });
  }
}
