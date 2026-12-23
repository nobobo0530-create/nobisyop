// /api/shitagaki – 「メルカリ下書き」アプリ（public/shitagaki/）の受け口（2026-12-06 ユーザー要望）
// スマホで選んだ出品写真を一時的に預かり、Mac の Claude が取りに来て、在庫を探し・出品文を入れ・メルカリの下書きに保存する。
// 売上管理アプリのデータとは別の行（app_settings id='shitagaki' と 'shitagakiP_<依頼id>_<番号>'）だけを読み書きする。
// 合言葉は値下げ予約アプリと同じ（x-nesage-key の SHA-256）。
//   POST {action:'photo', rid, n, data}  … 写真1枚（JPEG の base64。1枚ずつ送る）
//   POST {action:'submit', rid, count, memo, price, measure?} … 送り終わったら依頼にする（measure＝スマホで入れた実寸。2026-12-15）
//   GET                                  … 依頼の一覧
//   GET ?photo=1&rid=&n=                 … 写真1枚（Mac が取りに来る）
//   GET ?push=1                          … 通知の宛先（Mac が送る）
//   POST claim / finish / purge / cancel / pushSub / pushDel
//   POST {action:'pick', id, itemId}      … スマホで選んだ仕入れ（'none' = どれでもない）。決めきれなかった時の候補でも、検索で選んだ在庫でも、結びつけ済みの選び直しでもよい（2026-12-07）
//   GET ?invq=<言葉>                      … 在庫の検索（売れていない物だけ・最大20件・新しい仕入れ順。写真は小さい1枚）
//   POST {action:'picked', id, result, note} … Mac が選ばれた仕入れに結びつけ終わった
// 背景の白抜き（2026-12-07 ユーザー「写真を選んだ後、白抜きする写真も選んでから、白抜きした画像を見れるように」）
//   スマホ：POST wbphoto {wid,n,data} → POST wbsubmit {wid,count} → GET ?wb=<wid>（進み具合）→ GET ?wbres=1&wid=&n= → POST wbpurge {wid}
//   Mac   ：POST wbclaim → GET ?wbsrc=1&wid=&n= → POST wbresult {wid,n,ok,data} → POST wbfinish {wid,status,note}
//   ChatGPT で白抜き（実験。2026-12-14）：スマホが wbsubmit に gpt:true を付ける（3枚まで）→ その依頼は Mac の白抜き（Vision）は取らず、
//   値下げの見回り（Claude）が wbclaim {gpt:true} で取り、ChatGPT に頼んだ絵を wbresult で返す。待ちの数は gptWaiting
//   できた下書きの写真を呼び戻す（2026-12-23 ユーザー「作成後にも、写真の明るさとか編集できるように。編集して再保存」）：スマホが wbsubmit に ed:<下書きの依頼id> を付ける
//   （写真は送らない）→ Mac が手元に残している写真をそのまま wbresult で返す → スマホで直して、写真の入れ替え（replaceOf）で送る
//   行は app_settings 'whitebg'（依頼の一覧）と 'wbP_<wid>_<n>'（元の写真）・'wbR_<wid>_<n>'（白くした写真）。見終わったら消す

import { createHash } from 'node:crypto';

const SB_URL = process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL || '';
const SB_KEY = process.env.SUPABASE_ANON_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || '';
const KEY_HASH = 'c6cbfbbaaea6b0ce70c97bd7dcf12c50fecc3c96de54e41650906d8a80876b37';
const ROW = 'shitagaki';
const PUSH_ROW = 'shitagakiPush';
const KEEP = 40;
const MAX_PHOTOS = 20;
const MAX_B64 = 3_000_000; // 1枚の上限（base64の文字数）。アプリ側で長辺1600pxに縮めるので、ふつうは 0.3〜0.8MB

async function sb(path, options = {}) {
  const resp = await fetch(`${SB_URL}/rest/v1/${path}`, {
    ...options,
    headers: { apikey: SB_KEY, Authorization: `Bearer ${SB_KEY}`, 'Content-Type': 'application/json', Accept: 'application/json', ...(options.headers || {}) },
  });
  const text = await resp.text();
  if (!resp.ok) throw new Error(`[${resp.status}] ${text.slice(0, 200)}`);
  return text ? JSON.parse(text) : null;
}
const upsert = (id, data) => sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id, data }]) });
async function getRow(id) {
  const r = await sb(`app_settings?select=data&id=eq.${encodeURIComponent(id)}`);
  return (Array.isArray(r) && r[0] && r[0].data) || {};
}
async function load() {
  const d = await getRow(ROW);
  return { jobs: Array.isArray(d.jobs) ? d.jobs : [], macSeenAt: d.macSeenAt || null };
}
async function save(d) {
  d.jobs = d.jobs.slice(0, KEEP);
  await upsert(ROW, d);
}
const photoId = (rid, n) => `shitagakiP_${rid}_${n}`;
// 写真の行を空にする（消せない設定でも中身は残さない）
async function purgePhotos(rid, count) {
  try { await sb(`app_settings?id=like.${encodeURIComponent('shitagakiP_' + rid + '_')}*`, { method: 'DELETE', headers: { Prefer: 'return=minimal' } }); } catch (e) { /* 消せない時は下で空にする */ }
  for (let n = 0; n <= (Number(count) || 0); n++) { try { await upsert(photoId(rid, n), {}); } catch (e) {} }
}
const nowIso = () => new Date().toISOString();
const WB_ROW = 'whitebg';
const okWid = (s) => /^w[0-9a-z]{6,14}$/.test(String(s || ''));
const wbId = (k, wid, n) => `wb${k}_${wid}_${n}`;
async function wbLoad() { const d = await getRow(WB_ROW); return { jobs: Array.isArray(d.jobs) ? d.jobs : [], hotAt: d.hotAt || null }; }
// スマホの写真アプリが開いている（写真を入れた・選んだ）間は、Mac が数秒おきに見に来る（2026-12-07。白抜きを早く返すため）
const WB_HOT_MS = 15 * 60 * 1000;
const wbIsHot = (w) => !!(w.hotAt && Date.now() - new Date(w.hotAt) < WB_HOT_MS);
async function wbSave(d) { d.jobs = d.jobs.slice(0, 30); await upsert(WB_ROW, d); }
async function wbPurge(wid, count, which) {
  for (const k of which) {
    try { await sb(`app_settings?id=like.${encodeURIComponent('wb' + k + '_' + wid + '_')}*`, { method: 'DELETE', headers: { Prefer: 'return=minimal' } }); } catch (e) {
      for (let n = 1; n <= (Number(count) || MAX_PHOTOS); n++) { try { await upsert(wbId(k, wid, n), {}); } catch (e2) {} }
    }
  }
}
const b64ok = (data) => /^[A-Za-z0-9+/=]+$/.test(data.slice(0, 200)) && data.length >= 1000 && data.length <= MAX_B64;
const okRid = (s) => /^d[0-9a-z]{6,14}$/.test(String(s || ''));
// 結びつけた仕入れ（売上管理アプリの在庫）の中身。スマホの画面に「仕入れ」の欄として出す
// 売る写真の控え（JPEG・小さい物だけ。20KB まで）
// 二重出品の警告の相手（メルカリの出品か下書きの住所だけ。2026-12-10）
const okDupUrl = (u) => { const s = String(u || ''); return /^https:\/\/jp\.mercari\.com\/(item\/m\d{8,}|sell\/draft\/\d+)$/.test(s) ? s : ''; };
const okThumb = (t) => { const s = String(t || ''); return s.length <= 20000 && /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(s) ? s : ''; };
const cleanInv = (v) => {
  if (!v || typeof v !== 'object') return null;
  const t = (x, n) => String(x == null ? '' : x).slice(0, n);
  const thumb = t(v.thumb, 80000);
  return { id: t(v.id, 80), name: t(v.name, 120), store: t(v.store, 60), date: t(v.date, 10), cost: Number(v.cost) || 0, itemCost: Number(v.itemCost) || 0, ship: Number(v.ship) || 0,
    pay: t(v.pay, 40), mgmtNo: t(v.mgmtNo, 40), listDate: t(v.listDate, 10), status: t(v.status, 20), arrived: !!v.arrived,
    url: /^https:\/\//.test(String(v.url || '')) ? t(v.url, 200) : '', thumb: /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(thumb) ? thumb : '' };
};

// 在庫の検索（2026-12-07 ユーザー「違ってた場合に、他の仕入れの選択もできて」）。light 列（写真なしの小さい控え）だけを引く。
// 写真は結果の最大20件の先頭1枚（約30KB）だけ別に引く。売れた在庫（状態が売却済み・または売上に紐付いている）は出さない
const inList = (a) => a.map(id => `"${String(id).replace(/"/g, '')}"`).join(',');
const soldIdsOf = async (ids) => {
  if (!ids.length) return new Set();
  const ls = await sb(`sales?select=iid:data->>inventoryId&data->>inventoryId=in.(${inList(ids)})`);
  return new Set((Array.isArray(ls) ? ls : []).map(r => r.iid).filter(Boolean));
};
const invRow = (r, sold) => {
  const l = r.light || {};
  const t = (x, n) => String(x == null ? '' : x).slice(0, n);
  return { id: r.id, name: t(l.productName, 120), date: t(l.purchaseDate, 10), cost: Number(l.purchasePrice) || 0, status: sold ? '売却済み' : (l.status === 'listed' ? '出品中' : '未出品'),
    mgmtNo: t(l.mgmtNo, 40), brand: t(l.brand, 40) };
};
async function searchInv(raw) {
  const words = String(raw || '').replace(/[,()*\\"%:]/g, ' ').split(/[\s　]+/).filter(Boolean).slice(0, 5).map(w => w.slice(0, 30));
  if (!words.length) return [];
  const fields = ['productName', 'brand', 'mgmtNo', 'mgmtNoPrev'];
  const conds = words.map(w => { const e = encodeURIComponent(w); return `or(${fields.map(f => `light->>${f}.ilike.*${e}*`).join(',')})`; });
  conds.push('or(light->>status.is.null,light->>status.neq.sold)');
  const rows = await sb(`inventory?select=id,light&and=(${conds.join(',')})&order=light->>purchaseDate.desc.nullslast&limit=30`);
  const list = (Array.isArray(rows) ? rows : []);
  const sold = await soldIdsOf(list.map(r => r.id));
  const out = list.filter(r => !sold.has(r.id)).slice(0, 20);
  const res = out.map(r => invRow(r, false));
  if (res.length) {
    try {
      const ph = await sb(`inventory?select=id,th:data->photos->0->>thumbDataUrl&id=in.(${inList(res.map(r => r.id))})`);
      const m = new Map((Array.isArray(ph) ? ph : []).map(r => [r.id, r.th]));
      for (const r of res) { const th = String(m.get(r.id) || ''); r.thumb = /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(th) && th.length < 80000 ? th : ''; }
    } catch (e) { /* 写真が引けなくても検索結果は返す */ }
  }
  return res;
}
// この在庫に結びつけてよいか（あって、売れていない）。よければ行を返す
async function pickableInv(id) {
  const rows = await sb(`inventory?select=id,light&id=eq.${encodeURIComponent(id)}`);
  const r = Array.isArray(rows) && rows[0];
  if (!r) return { ok: false, error: 'その仕入れが見つかりません' };
  if ((r.light || {}).status === 'sold' || (await soldIdsOf([id])).size) return { ok: false, error: 'その仕入れはもう売れています' };
  return { ok: true, row: r };
}

export const config = { api: { bodyParser: { sizeLimit: '4mb' } } };

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  let body = req.body;
  if (typeof body === 'string') { try { body = JSON.parse(body); } catch (e) { body = {}; } }
  req.body = body || {};
  const key = String(req.headers['x-nesage-key'] || (req.method === 'POST' && req.body.key) || '');
  if (!key || createHash('sha256').update(key).digest('hex') !== KEY_HASH) return res.status(401).json({ ok: false, error: '合言葉が違います' });
  try {
    if (req.method === 'GET') {
      const q = req.query || {};
      if (q.invq !== undefined) return res.status(200).json({ ok: true, items: await searchInv(q.invq) });
      if (q.push) return res.status(200).json({ ok: true, subs: (await getRow(PUSH_ROW)).subs || [] });
      if (q.wb) {
        if (!okWid(q.wb)) return res.status(400).json({ ok: false, error: '指定が違います' });
        const j = (await wbLoad()).jobs.find(x => x.id === q.wb);
        if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
        return res.status(200).json({ ok: true, job: j, macSeenAt: (await load()).macSeenAt });
      }
      if (q.wbres || q.wbsrc) {
        const n = Number(q.n);
        if (!okWid(q.wid) || !(n >= 1 && n <= MAX_PHOTOS)) return res.status(400).json({ ok: false, error: '写真の指定が違います' });
        const p = await getRow(wbId(q.wbres ? 'R' : 'P', q.wid, n));
        if (!p.data) return res.status(404).json({ ok: false, error: '写真がありません' });
        return res.status(200).json({ ok: true, data: p.data });
      }
      // スマホで大きく見る写真（一覧とは別の行。2026-12-12）
      if (q.big) {
        if (!okRid(q.big) || !/^[si]$/.test(String(q.k || ''))) return res.status(400).json({ ok: false, error: '指定が違います' });
        const p = await getRow(photoId(q.big, 'b' + q.k));
        if (!p.data) return res.status(404).json({ ok: false, error: '写真がありません' });
        res.setHeader('Cache-Control', 'private, max-age=3600');
        return res.status(200).json({ ok: true, data: p.data });
      }
      if (q.photo) {
        if (!okRid(q.rid) || !(Number(q.n) >= 0 && Number(q.n) <= MAX_PHOTOS)) return res.status(400).json({ ok: false, error: '写真の指定が違います' });
        const p = await getRow(photoId(q.rid, Number(q.n)));
        if (!p.data) return res.status(404).json({ ok: false, error: '写真がありません' });
        return res.status(200).json({ ok: true, data: p.data });
      }
      const wbl = await wbLoad();
      const wbw = wbl.jobs.filter(j => j.status === 'waiting' && !j.gpt).length;
      const gptw = wbl.jobs.filter(j => j.status === 'waiting' && j.gpt).length;
      // Mac の白抜き見張り用の軽い問い合わせ（下書きの行は読まない）
      if (q.wbq) return res.status(200).json({ ok: true, wbWaiting: wbw, gptWaiting: gptw, wbHot: wbIsHot(wbl) });
      // Mac の見張り（15秒おき）用：下書きの待ちがあるかだけ（2026-12-09。丸ごとだと1回約270KB）
      if (q.poll) {
        const jobs = ((await load()).jobs || []).filter(j => j.status === 'waiting' || j.pickState === 'waiting')
          .map(j => ({ id: j.id, status: j.status, pickState: j.pickState || null, createdAt: j.createdAt || null, pickAt: (j.pick && j.pick.at) || null }));
        return res.status(200).json({ ok: true, jobs, wbWaiting: wbw, gptWaiting: gptw, wbHot: wbIsHot(wbl), now: nowIso() });
      }
      return res.status(200).json({ ok: true, ...(await load()), wbWaiting: wbw, gptWaiting: gptw, wbHot: wbIsHot(wbl), now: nowIso() });
    }
    if (req.method !== 'POST') return res.status(405).json({ ok: false });
    const b = req.body || {};

    if (b.action === 'pushSub' || b.action === 'pushDel') {
      let subs = (await getRow(PUSH_ROW)).subs || [];
      const s = b.sub || {};
      const endpoint = String(s.endpoint || b.endpoint || '');
      if (!/^https:\/\//.test(endpoint)) return res.status(400).json({ ok: false, error: '通知の宛先が読めません' });
      subs = subs.filter(x => x.endpoint !== endpoint);
      if (b.action === 'pushSub') {
        if (!(s.keys && s.keys.p256dh && s.keys.auth)) return res.status(400).json({ ok: false, error: '通知の宛先が読めません' });
        subs.unshift({ endpoint: endpoint.slice(0, 600), keys: { p256dh: String(s.keys.p256dh).slice(0, 200), auth: String(s.keys.auth).slice(0, 100) }, at: nowIso() });
        subs = subs.slice(0, 5);
      }
      await upsert(PUSH_ROW, { subs });
      return res.status(200).json({ ok: true, n: subs.length });
    }
    if (b.action === 'photo') {
      const n = Number(b.n);
      const data = String(b.data || '').replace(/^data:image\/\w+;base64,/, '');
      // 番号0は採寸の物差し用の白抜き前の写真（出品には使わない。2026-12-10）
      if (!okRid(b.rid) || !(n >= 0 && n <= MAX_PHOTOS)) return res.status(400).json({ ok: false, error: '写真の番号が違います' });
      if (!/^[A-Za-z0-9+/=]+$/.test(data.slice(0, 200)) || data.length < 1000 || data.length > MAX_B64) return res.status(400).json({ ok: false, error: '写真が読めないか、大きすぎます' });
      await upsert(photoId(b.rid, n), { data, at: nowIso() });
      return res.status(200).json({ ok: true });
    }

    if (/^wb/.test(String(b.action || ''))) {
      const n = Number(b.n);
      if (b.action === 'wbphoto' || b.action === 'wbresult') {
        if (!okWid(b.wid) || !(n >= 1 && n <= MAX_PHOTOS)) return res.status(400).json({ ok: false, error: '写真の番号が違います' });
        const data = String(b.data || '').replace(/^data:image\/\w+;base64,/, '');
        if (b.action === 'wbresult' && !b.ok) { await upsert(wbId('R', b.wid, n), { none: 1, at: nowIso() }); }
        else {
          if (!b64ok(data)) return res.status(400).json({ ok: false, error: '写真が読めないか、大きすぎます' });
          await upsert(wbId(b.action === 'wbphoto' ? 'P' : 'R', b.wid, n), { data, at: nowIso() });
        }
        if (b.action === 'wbresult') {
          const w = await wbLoad(); const j = w.jobs.find(x => x.id === b.wid);
          // Mac は何枚か同時に返すので、進み具合は Mac が数えた枚数（done）で受ける。できなかった写真の一覧は wbfinish でまとめて受ける
          const dn = Number(b.done) || n;
          if (j && dn > (Number(j.done) || 0)) { j.done = Math.min(dn, Number(j.count) || dn); if (!b.ok && b.done == null) j.none = (j.none || []).concat([n]).slice(0, MAX_PHOTOS); await wbSave(w); }
        }
        return res.status(200).json({ ok: true });
      }
      const w = await wbLoad();
      const j = w.jobs.find(x => x.id === b.wid);
      if (b.action === 'wbhot') {
        w.hotAt = nowIso();
        await wbSave(w);
        return res.status(200).json({ ok: true });
      }
      if (b.action === 'wbsubmit') {
        let count = Number(b.count), ed = '';
        if (b.ed) {
          // できた下書きの写真を Mac から呼び戻す。写真を入れ替えた下書きは、いちばん新しい入れ替えの写真
          const js = (await load()).jobs, t = js.find(x => x.id === String(b.ed));
          if (!t || t.status !== 'done' || t.replaceOf) return res.status(400).json({ ok: false, error: 'その下書きが見つかりません' });
          const reps = js.filter(x => x.replaceOf === t.id);
          if (reps.some(x => x.status === 'waiting' || x.status === 'running')) return res.status(409).json({ ok: false, error: 'いま写真を入れ替え中です。終わってからやり直してください' });
          const src = reps.filter(x => x.status === 'done').sort((x, y) => (x.createdAt < y.createdAt ? 1 : -1))[0] || t;
          ed = src.id; count = Number(src.count);
        }
        if (!okWid(b.wid) || !(count >= 1 && count <= MAX_PHOTOS)) return res.status(400).json({ ok: false, error: '写真の枚数が違います' });
        if (j) return res.status(409).json({ ok: false, error: 'もう受け付けています' });
        const gpt = b.gpt === true && !ed;
        if (gpt && count > 3) return res.status(400).json({ ok: false, error: 'ChatGPT の白抜きは1回に3枚までです' });
        w.jobs.unshift({ id: b.wid, count, status: 'waiting', done: 0, createdAt: nowIso(), ...(gpt ? { gpt: true } : {}), ...(ed ? { ed } : {}) });
        w.hotAt = nowIso();
        await wbSave(w);
        return res.status(200).json({ ok: true });
      }
      if (b.action === 'wbclaim') {
        const now = Date.now();
        // 10分たっても終わらない「白抜き中」と、2時間たっても見に来ない依頼は止まった扱い（写真も消す）
        for (const x of w.jobs) {
          if ((x.status === 'running' && now - new Date(x.startedAt) > (x.gpt ? 25 : 10) * 60 * 1000) || (x.status === 'waiting' && now - new Date(x.createdAt) > 120 * 60 * 1000)) {
            x.status = 'failed'; x.finishedAt = nowIso(); x.note = '途中で止まりました。もう一度押してください';
            await wbPurge(x.id, x.count, ['P']);
          }
        }
        // 呼び戻したのにスマホが受け取らなかった下書きの写真は、1時間で消す（ふつうは受け取った時に wbpurge で消える）
        for (const x of w.jobs) {
          if (x.ed && !x.purged && x.finishedAt && now - new Date(x.finishedAt) > 60 * 60 * 1000) { x.purged = true; await wbPurge(x.id, x.count, ['R']); }
        }
        const wantGpt = b.gpt === true;   // ChatGPT の依頼は Claude の見回りだけが取る。Mac の白抜き（Vision）には渡さない
        const due = w.jobs.filter(x => x.status === 'waiting' && !!x.gpt === wantGpt).sort((x, y) => (x.createdAt > y.createdAt ? 1 : -1))[0];
        if (due) { due.status = 'running'; due.startedAt = nowIso(); }
        await wbSave(w);
        return res.status(200).json({ ok: true, job: due || null });
      }
      if (b.action === 'wbfinish') {
        if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
        j.status = b.status === 'failed' ? 'failed' : 'done'; j.finishedAt = nowIso(); j.note = String(b.note || '').slice(0, 200);
        if (Array.isArray(b.none)) j.none = b.none.map(Number).filter(x => x >= 1 && x <= MAX_PHOTOS).slice(0, MAX_PHOTOS);
        j.done = Number(j.count) || j.done;
        await wbSave(w);
        await wbPurge(j.id, j.count, ['P']);
        return res.status(200).json({ ok: true });
      }
      if (b.action === 'wbpurge') {
        if (!okWid(b.wid)) return res.status(400).json({ ok: false, error: '見つかりません' });
        await wbPurge(b.wid, j ? j.count : MAX_PHOTOS, ['P', 'R']);
        if (j && (j.status === 'waiting' || j.status === 'running')) { j.status = 'cancelled'; j.finishedAt = nowIso(); }
        else if (j && j.ed) j.purged = true;
        await wbSave(w);
        return res.status(200).json({ ok: true });
      }
      return res.status(400).json({ ok: false, error: '不明な操作' });
    }

    const d = await load();
    const find = id => d.jobs.find(j => j.id === id);

    if (b.action === 'submit') {
      const count = Number(b.count);
      if (!okRid(b.rid) || !(count >= 1 && count <= MAX_PHOTOS)) return res.status(400).json({ ok: false, error: '写真の枚数が違います' });
      if (find(b.rid)) return res.status(409).json({ ok: false, error: 'もう受け付けています' });
      // 写真1枚だけの下書きは、スマホで「このまま送る」を押した時（few）だけ受け付ける。
      // スマホが写真を受け取りそこねて、1枚だけの下書きが2回できた（2026-12-13、2026-12-17）
      if (count === 1 && !b.few && !b.replaceOf) return res.status(400).json({ ok: false, error: '写真が1枚しか届いていません。下書き作成の画面に戻って「下書きに保存」をもう一度押してください' });
      const j = { id: b.rid, count, status: 'waiting', createdAt: nowIso(),
        memo: String(b.memo || '').slice(0, 200), price: Math.max(0, Math.round(Number(b.price) || 0)) || null };
      // 売る写真の1枚目（小さい控え）。一覧で仕入れの写真と見比べるため（2026-12-10 ユーザー「販売する方の画像の一枚目も見せて」）
      const th = okThumb(b.thumb); if (th) j.thumb = th;
      if (b.ref) j.ref = 1;   // 白抜き前の写真（番号0）を添えた
      if (b.few) j.few = 1;   // 写真が足りないのを分かって送った
      // 実寸（2026-12-15 ユーザー「洋服・バッグ・小物でタッチすると総丈などが出てきて、数字だけ入れれる形に」）。
      // 形は売上管理アプリの item.measure と同じ（type と数字の文字列）。Mac が出品文の採寸に入れ、在庫にも残す
      if (b.measure && typeof b.measure === 'object') {
        const MK = { '洋服': ['totalLength', 'length', 'chest', 'shoulder', 'sleeve', 'yuki'], 'バッグ': ['h', 'w', 'd', 'handle', 'strapMax'], '小物類': ['h', 'w', 'd'] };
        const t = String(b.measure.type || '');
        if (MK[t]) {
          const m = { type: t };
          for (const k of MK[t]) {
            const v = Number(String(b.measure[k] == null ? '' : b.measure[k]).replace(/[^0-9.]/g, ''));
            if (v > 0 && v < 1000) m[k] = String(Math.round(v * 10) / 10);
          }
          if (Object.keys(m).length > 1) j.measure = m;
        }
      }
      // 前に作った下書きの写真を入れ替える（2026-12-10 ユーザー「白抜きし忘れて下書き保存したものを、白抜きし直して保存し直してもらいたい。自分でどの下書きか指定して」）
      if (b.replaceOf) {
        const t = find(String(b.replaceOf));
        if (!t || t.status !== 'done' || t.replaceOf) return res.status(400).json({ ok: false, error: '入れ替える下書きが見つかりません' });
        j.replaceOf = t.id;
        j.replaceTitle = String((t.result && (t.result.title || t.result.item)) || '').slice(0, 80);
      }
      d.jobs.unshift(j);
      await save(d);
      return res.status(200).json({ ok: true, job: j });
    }
    if (b.action === 'cancel') {
      const j = find(b.id);
      if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
      if (j.status !== 'waiting') return res.status(409).json({ ok: false, error: 'もう始まっているので取り消せません' });
      j.status = 'cancelled'; j.finishedAt = nowIso();
      await save(d);
      await purgePhotos(j.id, j.count);
      return res.status(200).json({ ok: true });
    }
    // うまくいかなかった依頼を、写真を残したまま待ちに戻す（2026-12-12 ユーザー「できずになったものを、やり直せるように」）
    if (b.action === 'retry') {
      const j = find(b.id);
      if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
      if (j.status !== 'failed') return res.status(409).json({ ok: false, error: 'うまくいかなかった下書きだけ、やり直せます' });
      if (!j.photosKept || j.photosGone) return res.status(410).json({ ok: false, error: '写真がもう無いので、写真を選び直してください' });
      j.prevNote = j.note || ''; j.retries = (j.retries || 0) + 1;
      j.status = 'waiting'; j.note = ''; delete j.result; delete j.finishedAt; delete j.startedAt; j.linkedId = ''; j.photosKept = false;
      await save(d);
      return res.status(200).json({ ok: true, job: j });
    }
    // ここから下は Mac 側
    if (b.action === 'claim') {
      d.macSeenAt = nowIso();
      const now = Date.now();
      // 2時間たっても終わらない「作成中」は止まった扱い
      d.jobs.forEach(j => { if (j.status === 'running' && now - new Date(j.startedAt) > 120 * 60 * 1000) { j.status = 'failed'; j.finishedAt = nowIso(); j.photosKept = true; j.note = '途中で止まりました（Mac の許可待ち・Chrome の不具合など）'; } });
      // 失敗の写真は、やり直せるように3日だけ残す。過ぎたら消す（1回に1件）
      const stale = d.jobs.find(j => j.status === 'failed' && j.photosKept && now - new Date(j.finishedAt || 0) > 3 * 86400 * 1000);
      if (stale) { stale.photosKept = false; stale.photosGone = true; try { await purgePhotos(stale.id, stale.count); } catch (e) { /* 次の回にまた試さない（印は付けた） */ } }
      const running = d.jobs.find(j => j.status === 'running');
      const due = d.jobs.filter(j => j.status === 'waiting').sort((x, y) => (x.createdAt > y.createdAt ? 1 : -1))[0];
      if (due && !running) { due.status = 'running'; due.startedAt = nowIso(); }
      await save(d);
      return res.status(200).json({ ok: true, job: due && !running ? due : null, running: running || null });
    }
    if (b.action === 'finish') {
      const j = find(b.id);
      if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
      j.status = b.status === 'failed' ? 'failed' : 'done';
      j.finishedAt = nowIso();
      const r = b.result || {};
      j.result = {
        title: String(r.title || '').slice(0, 80), item: String(r.item || '').slice(0, 120), mgmtNo: String(r.mgmtNo || '').slice(0, 40),
        price: Number(r.price) || 0, purchasePrice: Number(r.purchasePrice) || 0, sure: !!r.sure, others: String(r.others || '').slice(0, 300),
        linked: !!r.linked, itemId: String(r.itemId || '').slice(0, 80), inv: cleanInv(r.inv),
        dup: String(r.dup || '').slice(0, 300), dupUrl: okDupUrl(r.dupUrl), dupChecked: String(r.dupChecked || '').slice(0, 200),
        cands: (Array.isArray(r.cands) ? r.cands : []).slice(0, 5).map(c => ({ id: String(c.id || '').slice(0, 80), name: String(c.name || '').slice(0, 80), cost: Number(c.cost) || 0, date: String(c.date || '').slice(0, 10) })).filter(c => c.id),
      };
      j.linkedId = r.linked ? String(r.itemId || '').slice(0, 80) : '';
      j.note = String(b.note || '').slice(0, 400);
      await save(d);
      // 失敗の時は写真を残す（スマホの「やり直す」で、写真を選び直さずに再開できる。2026-12-12）。3日たつと claim が消す
      if (j.status === 'failed' && b.purge !== true && !j.replaceOf) { j.photosKept = true; await save(d); }
      else if (b.purge !== false) await purgePhotos(j.id, j.count);
      return res.status(200).json({ ok: true });
    }
    if (b.action === 'pick') {
      const j = find(b.id);
      if (!j || j.status !== 'done') return res.status(404).json({ ok: false, error: '見つかりません' });
      const itemId = String(b.itemId || '').slice(0, 80);
      if (!itemId) return res.status(400).json({ ok: false, error: '選んだ仕入れが読めません' });
      if (j.pickState === 'waiting') return res.status(409).json({ ok: false, error: 'いま結びつけ中です。終わってからやり直してください' });
      // 今結びついている在庫（Mac が外せるように控える）。まだ決まっていない依頼や、どれでもない を選んだ後は無し
      const prev = j.linkedId || ((j.result && j.result.linked) ? 'unknown' : '');   // 'unknown' = 古い依頼で在庫のidを控えていない（Mac は link.json で外す）
      if (itemId === prev) return res.status(400).json({ ok: false, error: 'もうその仕入れに結びついています' });
      if (itemId !== 'none') {
        const chk = await pickableInv(itemId);
        if (!chk.ok) return res.status(400).json({ ok: false, error: chk.error });
      }
      j.pick = { itemId, at: nowIso(), prevItemId: prev }; j.pickState = 'waiting'; j.pickNote = '';
      await save(d);
      return res.status(200).json({ ok: true });
    }
    // Mac から、前の依頼に売る写真の控えを足す（スマホが古くて送らなかった依頼のため）
    if (b.action === 'jbig') {
      const j = find(b.id);
      if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
      const data = String(b.data || '').replace(/^data:image\/\w+;base64,/, '');
      if (!/^[si]$/.test(String(b.k || '')) || !/^[A-Za-z0-9+/=]+$/.test(data) || data.length < 1000 || data.length > 200000) return res.status(400).json({ ok: false, error: '写真の形が違います' });
      await upsert(photoId(j.id, 'b' + b.k), { data, at: nowIso() });
      j.big = { ...(j.big || {}), [b.k]: nowIso() };
      await save(d);
      return res.status(200).json({ ok: true });
    }
    if (b.action === 'jthumb') {
      const j = find(b.id);
      if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
      const th = okThumb(b.thumb);
      if (!th) return res.status(400).json({ ok: false, error: '写真の形が違います' });
      j.thumb = th;
      await save(d);
      return res.status(200).json({ ok: true });
    }
    if (b.action === 'picked') {
      const j = find(b.id);
      if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
      const r = b.result || {};
      j.result = Object.assign({}, j.result || {}, {
        item: String(r.item || '').slice(0, 120), mgmtNo: String(r.mgmtNo || '').slice(0, 40), purchasePrice: Number(r.purchasePrice) || 0,
        sure: !!r.sure, linked: !!r.linked, itemId: String(r.itemId || '').slice(0, 80), inv: cleanInv(r.inv),
        dup: String(r.dup || '').slice(0, 300), dupUrl: okDupUrl(r.dupUrl), dupChecked: String(r.dupChecked || '').slice(0, 200),
      });
      if (r.linked) j.linkedId = String(r.itemId || (j.pick && j.pick.itemId) || '').slice(0, 80); else if (b.status !== 'failed') j.linkedId = '';
      j.pickState = b.status === 'failed' ? 'failed' : 'done';
      j.pickedAt = nowIso();   // 通知を押した時に、どの下書きの知らせか分かるように（2026-12-10）
      j.pickNote = String(b.note || '').slice(0, 300);
      await save(d);
      return res.status(200).json({ ok: true });
    }
    // 失敗・取り消しの依頼を一覧から外す（試しの依頼の片づけ用。できた下書きは外さない）
    if (b.action === 'drop') {
      const j = find(b.id);
      if (!j) return res.status(404).json({ ok: false, error: '見つかりません' });
      if (j.status !== 'failed' && j.status !== 'cancelled') return res.status(400).json({ ok: false, error: '失敗・取り消しの依頼だけ外せます' });
      d.jobs = d.jobs.filter(x => x.id !== j.id);
      await save(d);
      return res.status(200).json({ ok: true });
    }
    if (b.action === 'purge') {
      // 依頼にする前に送るのをやめた写真も消せるように、依頼が無い時は20枚分を消す
      if (!okRid(b.id)) return res.status(400).json({ ok: false, error: '見つかりません' });
      const j = find(b.id);
      await purgePhotos(b.id, j ? j.count : MAX_PHOTOS);
      return res.status(200).json({ ok: true });
    }
    return res.status(400).json({ ok: false, error: '不明な操作' });
  } catch (e) {
    return res.status(500).json({ ok: false, error: String(e.message || e).slice(0, 200) });
  }
}
