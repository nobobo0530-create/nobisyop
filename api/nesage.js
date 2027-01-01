// /api/nesage – 「値下げ予約」アプリ（public/nesage-yoyaku/）の予約置き場
// 売上管理アプリのデータとは別の行 app_settings id='nesage' だけを読み書きする。
// 合言葉（x-nesage-key）の SHA-256 が合う時だけ動く。
// 実際の値下げは Mac の Claude が Chrome で行う（~/nobushop-pwa/tools/nesage_queue.py が予約を取りに来る）。

import { createHash } from 'node:crypto';

const SB_URL = process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL || '';
const SB_KEY = process.env.SUPABASE_ANON_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || '';
const KEY_HASH = 'c6cbfbbaaea6b0ce70c97bd7dcf12c50fecc3c96de54e41650906d8a80876b37';
const ROW = 'nesage';
const ITEMS_ROW = 'nesageItems'; // Mac が読んだ出品一覧（選んで値下げする時の候補）
const YITEMS_ROW = 'nesageYItems'; // Mac が読んだ、ヤフオクで落札者なしで終わった物の一覧（再出品の候補）
const YNITEMS_ROW = 'nesageYnItems'; // Mac が読んだ、メルカリに出している物のうち、ヤフオクに新しく出せる物の一覧（ヤフオク新規出品の候補。2026-12-16）
const YNDONE_ROW = 'nesageYnDone'; // ヤフオク新規出品で、出し終わった物 {メルカリid: {aid, at}}。予約が終わる前でも、出せた物から順に商品ページを開けるように（2026-12-28 ユーザー「出品済みのものはタイトル押したらページに飛ぶように」）。予約の行とは分けて、書き込みがぶつからないようにする
const RITEMS_ROW = 'nesageRItems'; // Mac が読んだ、ラクマで今出品中の一覧（ラクマの値下げの候補）
const RID = /^[0-9a-f]{32}$/;
const YDITEMS_ROW = 'nesageYdItems'; // Mac が読んだ、ヤフオクで今出品中の一覧（ヤフオクの値下げの候補。同じ物のメルカリの値段つき。2026-12-19）
const YDSOON = 90; // 終了までこれ（分）より短い物は値下げしない（ヤフオクは残り1時間を切ると編集できない）
const TPL_ROW = 'nesageTpl';   // コメントの候補（値下げ用5つ・コメントだけ用5つ）。予約の行とは分けて、書き込みがぶつからないようにする
const MREXTRA_ROW = 'nesageMrExtra'; // メルカリ再出品の候補を足す物：いいねの数（likes）と、公開停止中でどこでも売れていない物（paused）。2026-12-08 ユーザー要望
const STOP_ROW = 'nesageStop'; // 売れた物が、ほかのサイトにまだ出ている時の「出品停止の候補」（Mac の stop_push.py が送る）。2026-12-08 ユーザー要望
const STOPID = /^(mercari|rakuma|yahoo):[A-Za-z0-9]{6,40}$/;
const STOPDONE_ROW = 'nesageStopDone'; // 「出品停止にする」で Mac が止められた物 {id: {at, how}}。候補の一覧とは別の行（候補は棚卸しのたびに置き換わるため）
async function loadStopDone() {
  try {
    const r = await sb(`app_settings?select=data&id=eq.${STOPDONE_ROW}`);
    const d = (Array.isArray(r) && r[0] && r[0].data) || {};
    return d.done && typeof d.done === 'object' ? d.done : {};
  } catch (e) { return {}; }
}
async function addStopDone(list) { // list: [{id, how}]
  const done = await loadStopDone();
  list.forEach(x => { if (STOPID.test(x.id)) done[x.id] = { at: nowIso(), how: String(x.how || '').slice(0, 60) }; });
  const keys = Object.keys(done).sort((a, b) => (done[b].at > done[a].at ? 1 : -1)).slice(0, 300);
  const keep = {}; keys.forEach(k => { keep[k] = done[k]; });
  await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: STOPDONE_ROW, data: { done: keep } }]) });
}
const PICK_KINDS = ['rakuma', 'yahoo', 'ynew', 'mrelist', 'stop', 'rnesage', 'ynesage']; // 商品を選んで入れる予約（時刻の重なりを見ない・6時間まで待つ）
const HIDE_ROW = 'nesageHide'; // 出品の一覧から外した物（タブごとの商品ID）。2026-12-07 ユーザー「一覧から削除もできるようにしたい」
const YLIMIT = 100; // ヤフオクに同時に出せる上限（2026-12-07 ユーザー「出品は100点までしかできない」）
const YNSHIP = ['b60', 'b80', 'b100', 'b120', 'b140', 'b160', 'bs', 'bn', 'by', 'fn', 'fy', 'fp', 'fs', 'fl'];  // ヤフオク新規出品の送料（b＝落札者負担・f＝送料無料。画面の YNSHB/YNSHF・tools/yahoo_new.py の SHIP と同じ。2026-12-22）
const YLOW = 1000;  // ヤフオク：これより安く始まるオークション（1円スタートなど）は、このアプリからは出さない（2026-12-07 ユーザー「1円スタートのものは自分で判断して出品する。間違えて出品しないように」）
// メルカリのコメントの返事案と、希望額（値下げ依頼）の一覧（2026-12-15 ユーザー「コメントが来たら返事用の内容を考える機能」「希望額の期限の残り1時間で通知」。試し）。
// Mac が読んで入れる（cmadd）。スマホは見る（?cm=1）・「返事した／済み」にする（cmdone）だけ。メルカリへの送信・希望額の「売る」は Mac もアプリもしない
const CM_ROW = 'nesageCm';
async function loadCm() {
  const r = await sb(`app_settings?select=data&id=eq.${CM_ROW}`);
  const d = (Array.isArray(r) && r[0] && r[0].data) || {};
  return { comments: Array.isArray(d.comments) ? d.comments : [], offers: Array.isArray(d.offers) ? d.offers : [], checkedAt: d.checkedAt || null };
}
const saveCm = d => sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: CM_ROW, data: d }]) });
const cmStr = (v, n) => String(v == null ? '' : v).slice(0, n);
const cmUrl = u => /^https:\/\/jp\.mercari\.com\/item\/m\d{6,14}(\/desired_price)?$/.test(String(u || '')) ? String(u) : '';
const NOTE_ROW = 'claudeNote'; // Claude（Mac）からスマホへの一言（許可待ち・終わった）。通知はこのアプリの宛先へ送り、sw.js がここを読んで出す（2026-12-07）
const USAGE_ROW = 'claudeUsage'; // Claude の利用上限（5時間・1週間）。Mac の見回りが get_usage を読んで送る。スマホで見づらいため（2026-12-16 ユーザー要望）
const PUSH_ROW = 'nesagePush'; // スマホの通知の宛先（ホーム画面の値下げ予約アプリが登録する）。送るのは Mac（nesage_queue.py finish）
const KEEP = 40;       // 残す予約の数
const MAX_COUNT = 100;  // 1回の予約の上限

async function sb(path, options = {}) {
  const resp = await fetch(`${SB_URL}/rest/v1/${path}`, {
    ...options,
    headers: { apikey: SB_KEY, Authorization: `Bearer ${SB_KEY}`, 'Content-Type': 'application/json', Accept: 'application/json', ...(options.headers || {}) },
  });
  const text = await resp.text();
  if (!resp.ok) throw new Error(`[${resp.status}] ${text.slice(0, 200)}`);
  return text ? JSON.parse(text) : null;
}
async function load() {
  const r = await sb(`app_settings?select=data&id=eq.${ROW}`);
  const d = (Array.isArray(r) && r[0] && r[0].data) || {};
  return { reservations: Array.isArray(d.reservations) ? d.reservations : [], macSeenAt: d.macSeenAt || null, refreshWanted: d.refreshWanted || null, yrefreshWanted: d.yrefreshWanted || null,
    // 一覧を作った時刻も残す（2026-12-20：yAt を落としていたため、見回りのたびに YREFRESH が出続けた）
    itemsAt: d.itemsAt || null, yAt: d.yAt || null, ynAt: d.ynAt || null };
}
async function save(d) {
  d.reservations = d.reservations.slice(0, KEEP);
  await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: ROW, data: d }]) });
}
const nowIso = () => new Date().toISOString();
// 日本時間（UTC+9）の「今日」から n 日後の日付 YYYY-MM-DD
const jstYmd = n => new Date(Date.now() + 9 * 3600 * 1000 + n * 86400 * 1000).toISOString().slice(0, 10);
const ymdOk = s => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(s || ''))) return false;
  const t = new Date(s + 'T00:00:00Z');
  return !isNaN(t.getTime()) && t.toISOString().slice(0, 10) === s && s >= jstYmd(1) && s <= jstYmd(7);
};
const YID = /^[a-z]?\d{8,12}$/; // 数字だけの番号もある
const ONEYEN = /(?<![0-9０-９,，.])[1１]\s*円\s*(スタ|[〜~～])|(?<![0-9０-９,，.])[1１]\s*スタ(?!イ)|(?<![0-9０-９,，.])[1１]円出品/; // 題名の「1円〜」「1スタ」
const yLow = x => x.mode === 'auction' && ((Number(x.start) || 0) < YLOW || ONEYEN.test(String(x.title || '')));
async function loadMrExtra() {
  try {
    const r = await sb(`app_settings?select=data&id=eq.${MREXTRA_ROW}`);
    return (Array.isArray(r) && r[0] && r[0].data) || {};
  } catch (e) { return {}; }
}
async function loadHide() {
  try {
    const r = await sb(`app_settings?select=data&id=eq.${HIDE_ROW}`);
    const h = (Array.isArray(r) && r[0] && r[0].data) || {};
    return { mr: Array.isArray(h.mr) ? h.mr : [], rk: Array.isArray(h.rk) ? h.rk : [], yh: Array.isArray(h.yh) ? h.yh : [], yn: Array.isArray(h.yn) ? h.yn : [], st: Array.isArray(h.st) ? h.st : [], rn: Array.isArray(h.rn) ? h.rn : [], yd: Array.isArray(h.yd) ? h.yd : [] };
  } catch (e) { return { mr: [], rk: [], yh: [], yn: [], st: [], rn: [], yd: [] }; }
}

// 済んだ予約（値下げできた・コメントを書けた物）を、メルカリの出品一覧に重ねる（items を直接書き換え、変えた点数を返す）
function overlayDone(items, rvs, at) {
  let n = 0;
  const byId = {}, byTitle = {};
  items.forEach(x => { byId[x.id] = x; if (x.title) byTitle[x.title] = x; });
  const snapAt = at ? new Date(at).getTime() / 1000 : 0;
  rvs.forEach(rv => {
    if (!(rv.status === 'done' || rv.status === 'failed') || !rv.finishedAt || rv.kind === 'del' || PICK_KINDS.includes(rv.kind)) return;
    const t = Math.floor(new Date(rv.finishedAt).getTime() / 1000);
    const ids = {}; (rv.items || []).forEach(x => { ids[x.title] = x.id; });
    (rv.results || []).forEach(x => {
      const dropped = x.after > 0 && x.after < x.before;
      if (!(dropped || x.comment)) return;
      const y = byId[x.id || ids[x.title]] || byTitle[x.title];
      if (!y) return;
      if (!(y.updated >= t)) { y.updated = t; y.handled = rv.kind === 'comment' ? 'comment' : 'nesage'; n++; }
      if (dropped && t > snapAt && x.after < y.price) { y.price = x.after; n++; }
    });
  });
  return n;
}
// 済んだ予約の結果を、一覧の行そのものにも書き込む。予約は KEEP 件しか残らないので、重ねるだけだと、後から予約がたくさん入った時に
// 値段と更新日が下げる前に戻ってしまう（2026-12-28：出品停止が1点1件で入り、12/25 の100点の値下げが押し出されて「8日前に更新」と出た）
async function persistDone(rv) {
  if (rv.kind === 'del' || (PICK_KINDS.includes(rv.kind) && rv.kind !== 'rakuma' && rv.kind !== 'rnesage')) return;
  const row = rv.kind === 'rnesage' ? RITEMS_ROW : ITEMS_ROW;
  const r = await sb(`app_settings?select=data&id=eq.${row}`);
  const it = (Array.isArray(r) && r[0] && r[0].data) || null;
  if (!it || !Array.isArray(it.items)) return;
  let n = 0;
  if (rv.kind === 'rakuma' || rv.kind === 'rnesage') {
    const byId = {}; it.items.forEach(x => { byId[x.id] = x; });
    const t = Math.floor(new Date(rv.finishedAt).getTime() / 1000);
    (rv.results || []).forEach(x => {
      const y = byId[x.id];
      if (!y || x.ok !== true) return;
      if (rv.kind === 'rakuma') { if (y.rk !== 1) { y.rk = 1; n++; } return; }
      if (!(x.after > 0 && x.after < x.before)) return;
      if (!(y.dropped >= t)) { y.dropped = t; n++; }
      if (x.after < y.price) { y.price = x.after; n++; }
    });
  } else n = overlayDone(it.items, [rv], it.at);
  if (n) await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: row, data: it }]) });
}

// ヤフオク新規出品の候補を、今のメルカリ一覧に合わせる（2026-12-28。候補を作った後にメルカリで出し直した PRADA カナパが、古い出品のまま選べた）。
// メルカリ一覧の方が新しい時だけ：一覧から消えた物は外し、値段は今の値段にする。読めない・一覧が少なすぎる時は、候補をそのまま使う
async function ynFresh(it) {
  const items = it.items || [];
  try {
    const r = await sb(`app_settings?select=data&id=eq.${ITEMS_ROW}`);
    const m = (Array.isArray(r) && r[0] && r[0].data) || {};
    if (!m.at || !it.at || new Date(m.at) <= new Date(it.at) || (m.items || []).length < 100) return items;
    const now = {}; m.items.forEach(x => { now[x.id] = x; });
    return items.filter(x => now[x.id]).map(x => (now[x.id].price > 0 ? { ...x, price: now[x.id].price } : x));
  } catch (e) { return items; }
}

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  // Mac の Chrome（メルカリの画面）から一覧を直接送る時は、合言葉を本文に入れて text/plain で届く
  let body = req.body;
  if (typeof body === 'string') { try { body = JSON.parse(body); } catch (e) { body = {}; } }
  req.body = body || {};
  const key = String(req.headers['x-nesage-key'] || (req.method === 'POST' && req.body.key) || '');
  if (!key || createHash('sha256').update(key).digest('hex') !== KEY_HASH) return res.status(401).json({ ok: false, error: '合言葉が違います' });
  try {
    if (req.method === 'GET') {
      // Mac の見張り（15秒おき）用の軽い問い合わせ。予約の中身（items・results）は返さない（2026-12-09：
      // 丸ごと読む形だと1回約370KB×1日5千回で、Vercel の転送量の無料枠を使い切りかけた）
      if (req.query && req.query.poll) {
        const d = await load();
        const reservations = d.reservations.filter(z => z.status === 'waiting' || z.status === 'running')
          .map(z => ({ id: z.id, status: z.status, at: z.at, kind: z.kind || null }));
        return res.status(200).json({ ok: true, reservations, macSeenAt: d.macSeenAt, refreshWanted: d.refreshWanted, yrefreshWanted: d.yrefreshWanted, itemsAt: d.itemsAt || null, yAt: d.yAt || null, ynAt: d.ynAt || null, now: nowIso() });
      }
      if (req.query && req.query.tpl) {
        const r = await sb(`app_settings?select=data&id=eq.${TPL_ROW}`);
        const t = (Array.isArray(r) && r[0] && r[0].data) || {};
        return res.status(200).json({ ok: true, templates: t.templates || null });
      }
      if (req.query && req.query.cm) {
        return res.status(200).json({ ok: true, ...(await loadCm()), now: nowIso() });
      }
      if (req.query && req.query.note) {
        const r = await sb(`app_settings?select=data&id=eq.${NOTE_ROW}`);
        return res.status(200).json({ ok: true, note: (Array.isArray(r) && r[0] && r[0].data) || null });
      }
      if (req.query && req.query.push) {
        const r = await sb(`app_settings?select=data&id=eq.${PUSH_ROW}`);
        const p = (Array.isArray(r) && r[0] && r[0].data) || {};
        return res.status(200).json({ ok: true, subs: p.subs || [] });
      }
      if (req.query && req.query.stop) {
        const r = await sb(`app_settings?select=data&id=eq.${STOP_ROW}`);
        const st = (Array.isArray(r) && r[0] && r[0].data) || {};
        // 出品停止の予約の様子を重ねる：wait＝Mac が止めるのを待っている／fail＝止められなかった（理由）／stopped＝止めた
        const sd = await loadStopDone();
        let rvs = [];
        try { rvs = (await load()).reservations; } catch (e) { /* 読めなくても一覧は出す */ }
        const wait = {}, fail = {};
        const run0 = rvs.find(rv => rv.status === 'running');
        rvs.slice().reverse().forEach(rv => { // 古い順に見て、新しい結果で上書きする
          if (rv.kind !== 'stop') return;
          // rid＝取り消す時に使う予約の番号。run＝もう止め始めている。ahead＝先に動いている別の作業（2026-12-25）
          if (rv.status === 'waiting' || rv.status === 'running') (rv.items || []).forEach(x => { wait[x.id] = { rid: rv.id, ...(rv.status === 'running' ? { run: 1 } : run0 ? { ahead: { kind: run0.kind || '', count: run0.count || 0, ...(run0.conly ? { conly: true } : {}) } } : {}) }; });
          (rv.results || []).forEach(x => { if (x.id && x.ok === false) fail[x.id] = x.why || '止められませんでした'; if (x.id && x.ok === true) delete fail[x.id]; });
        });
        const items = (st.items || []).map(x => ({ ...x, ...(sd[x.id] ? { stopped: sd[x.id] } : wait[x.id] ? { wait: wait[x.id] } : fail[x.id] ? { fail: fail[x.id] } : {}) }));
        return res.status(200).json({ ok: true, items, at: st.at || null, sentAt: st.sentAt || null, done: (await loadHide()).st });
      }
      if (req.query && req.query.ritems) {
        const r = await sb(`app_settings?select=data&id=eq.${RITEMS_ROW}`);
        const it = (Array.isArray(r) && r[0] && r[0].data) || {};
        const items = (it.items || []).map(x => ({ ...x }));
        let rvs = [];
        try { rvs = (await load()).reservations; } catch (e) { /* 予約が読めなくても一覧は出す */ }
        // ラクマ値下げの予約を重ねる：待ち・実行中は st=2、済んだ予約で ok の物は値段を after に、dropped を済んだ時刻の秒に
        try {
          const byId = {};
          items.forEach(x => { byId[x.id] = x; });
          const snapAt = it.at ? new Date(it.at).getTime() / 1000 : 0;
          rvs.forEach(rv => {
            if (rv.kind !== 'rnesage' || !(rv.status === 'done' || rv.status === 'failed') || !rv.finishedAt) return;
            const t = Math.floor(new Date(rv.finishedAt).getTime() / 1000);
            (rv.results || []).forEach(x => {
              const y = byId[x.id];
              if (!y || x.ok !== true || !(x.after > 0 && x.after < x.before)) return;
              if (!(y.dropped >= t)) y.dropped = t;
              if (t > snapAt && x.after < y.price) y.price = x.after;
            });
          });
          rvs.forEach(rv => {
            if (rv.kind !== 'rnesage' || !(rv.status === 'waiting' || rv.status === 'running')) return;
            (rv.items || []).forEach(x => { if (byId[x.id]) byId[x.id].st = 2; });
          });
        } catch (e) { /* 重ねられなくても一覧はそのまま出す */ }
        return res.status(200).json({ ok: true, items, at: it.at || null, hide: (await loadHide()).rn });
      }
      // ヤフオク値下げの候補（2026-12-19）。待ち・実行中は st=2、済んだ予約で下がった物は値段（price・buy）を結果の値段に、dropped を済んだ時刻の秒に
      if (req.query && req.query.yditems) {
        const r = await sb(`app_settings?select=data&id=eq.${YDITEMS_ROW}`);
        const it = (Array.isArray(r) && r[0] && r[0].data) || {};
        const items = (it.items || []).map(x => ({ ...x }));
        let rvs = [];
        try { rvs = (await load()).reservations; } catch (e) { /* 予約が読めなくても一覧は出す */ }
        try {
          const byId = {};
          items.forEach(x => { byId[x.id] = x; });
          const snapAt = it.at ? new Date(it.at).getTime() / 1000 : 0;
          rvs.slice().reverse().forEach(rv => { // 古い順に重ねる
            if (rv.kind !== 'ynesage' || !(rv.status === 'done' || rv.status === 'failed') || !rv.finishedAt) return;
            const t = Math.floor(new Date(rv.finishedAt).getTime() / 1000);
            (rv.results || []).forEach(x => {
              const y = byId[x.id];
              if (!y || x.ok !== true || !(x.after > 0)) return;
              if (!(y.dropped >= t)) y.dropped = t;
              if (t > snapAt) { if (x.after < y.price) y.price = x.after; if (y.mode === 'auction' && x.buy > 0 && x.buy < y.buy) y.buy = x.buy; }
            });
          });
          rvs.forEach(rv => {
            if (rv.kind !== 'ynesage' || !(rv.status === 'waiting' || rv.status === 'running')) return;
            (rv.items || []).forEach(x => { if (byId[x.id]) byId[x.id].st = 2; });
          });
        } catch (e) { /* 重ねられなくても一覧はそのまま出す */ }
        return res.status(200).json({ ok: true, items, at: it.at || null, total: typeof it.total === 'number' ? it.total : null, mAt: it.mAt || null, soon: YDSOON, hide: (await loadHide()).yd });
      }
      if (req.query && req.query.yitems) {
        const r = await sb(`app_settings?select=data&id=eq.${YITEMS_ROW}`);
        const it = (Array.isArray(r) && r[0] && r[0].data) || {};
        let rvs = [];
        try { rvs = (await load()).reservations; } catch (e) { /* 予約が読めなくても一覧は出す */ }
        // 再出品できた物は一覧から外す。ただし再出品しても商品IDは変わらないので、その後でまた落札者なしで終わった物（終了が再出品より後）は出す
        // （2026-12-14：12/7〜9 に再出品した物が 12/13 に終わったのに、一覧に出なかった）
        const doneAt = new Map(), waitIds = new Set();
        rvs.forEach(rv => {
          if (rv.kind !== 'yahoo') return;
          if (rv.status === 'waiting' || rv.status === 'running') (rv.items || []).forEach(x => waitIds.add(x.id));
          const t = new Date(rv.finishedAt || rv.startedAt || rv.createdAt || rv.at || 0).getTime() || Date.now();
          (rv.results || []).forEach(x => { if (x.ok === true && x.id) doneAt.set(x.id, Math.max(doneAt.get(x.id) || 0, rv.finishedAt ? t : Date.now())); });
        });
        const endMs = x => { const m = /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})/.exec(String(x.end || '')); return m ? new Date(m[1] + ':00+09:00').getTime() : 0; };
        const live = (it.items || []).filter(x => !doneAt.has(x.id) || endMs(x) > doneAt.get(x.id));
        const items = live.filter(x => !yLow(x)).map(x => ({ ...x, st: waitIds.has(x.id) ? 2 : 0 }));
        return res.status(200).json({ live: (typeof it.live === 'number' ? it.live : null), liveAt: it.liveAt || null, limit: YLIMIT, ok: true, items, low: live.length - items.length, at: it.at || null, sum: it.sum || null, hide: (await loadHide()).yh });
      }
      // ヤフオク新規出品の候補（2026-12-16）。待ち・実行中の新規出品は st=2、もう出せた物（結果が ok）は外す
      if (req.query && req.query.ynitems) {
        const r = await sb(`app_settings?select=data&id=eq.${YNITEMS_ROW}`);
        const it = (Array.isArray(r) && r[0] && r[0].data) || {};
        let live = null, liveAt = null;
        try {
          const rY = await sb(`app_settings?select=data&id=eq.${YITEMS_ROW}`);
          const iy = (Array.isArray(rY) && rY[0] && rY[0].data) || {};
          live = typeof iy.live === 'number' ? iy.live : null; liveAt = iy.liveAt || null;
        } catch (e) { /* 点数が読めなくても一覧は出す */ }
        let rvs = [];
        try { rvs = (await load()).reservations; } catch (e) { /* 予約が読めなくても一覧は出す */ }
        const waitIds = new Set(), doneIds = new Set();
        let wait = 0; // 待ち・実行中の再出品＋新規出品の点数（上限の残りの計算に使う）
        rvs.forEach(rv => {
          if (rv.kind !== 'ynew' && rv.kind !== 'yahoo') return;
          if (rv.status === 'waiting' || rv.status === 'running') (rv.items || []).forEach(x => { wait++; if (rv.kind === 'ynew') waitIds.add(x.id); });
          if (rv.kind === 'ynew') (rv.results || []).forEach(x => { if (x.ok === true && x.id) doneIds.add(x.id); });
        });
        const items = (await ynFresh(it)).filter(x => !doneIds.has(x.id)).map(x => ({ ...x, st: waitIds.has(x.id) ? 2 : 0 }));
        return res.status(200).json({ ok: true, items, at: it.at || null, live, liveAt, limit: YLIMIT, wait, hide: (await loadHide()).yn });
      }
      if (req.query && req.query.items) {
        const r = await sb(`app_settings?select=data&id=eq.${ITEMS_ROW}`);
        const it = (Array.isArray(r) && r[0] && r[0].data) || {};
        // 済んだ予約（値下げできた・コメントを書けた物）を一覧に重ねる：更新日を済んだ時刻に、値段を下げた後の値段にする。
        // 「古い順」で同じ商品が先頭に残り、次の予約と重ならないように（2026-12-05 ユーザー「終わったら古い順を更新して欲しい」）。
        // 一覧を Mac が読み直した後でも、コメントだけではメルカリの更新日は変わらないので、ここで毎回重ねる（残っている予約40件ぶん）。
        const items = (it.items || []).map(x => ({ ...x }));
        let rvs = [];
        try { rvs = (await load()).reservations; } catch (e) { /* 予約が読めなくても一覧は出す */ }
        // ラクマ出品の予約を重ねる：出品待ち・実行中の物は rk=2、済んだ予約で出せた物は rk=1（2026-12-07）
        try {
          const rkById = {};
          items.forEach(x => { rkById[x.id] = x; });
          rvs.forEach(rv => {
            if (rv.kind !== 'rakuma' || !(rv.status === 'done' || rv.status === 'failed')) return;
            (rv.results || []).forEach(x => { if (x.ok === true && rkById[x.id]) rkById[x.id].rk = 1; });
          });
          rvs.forEach(rv => {
            if (rv.kind !== 'rakuma' || !(rv.status === 'waiting' || rv.status === 'running')) return;
            (rv.items || []).forEach(x => { if (rkById[x.id]) rkById[x.id].rk = 2; });
          });
        } catch (e) { /* 重ねられなくても一覧はそのまま出す */ }
        try {
          overlayDone(items, rvs, it.at);
        } catch (e) { /* 重ねられなくても一覧はそのまま出す */ }
        // いいねの数（lk）を重ね、公開停止中でどこでも売れていない物（paused）を別に返す（再出品タブだけで使う）。
        // 再出品の予約に入った物・再出品できた物・今メルカリで出品中の物は paused から外す。
        let paused = [], likesAt = null, pausedAt = null;
        try {
          const ex = await loadMrExtra();
          const lk = ex.likes || {};
          items.forEach(x => { if (lk[x.id] > 0) x.lk = lk[x.id]; });
          // 相場（この店で売れた似た物の値段。m＝真ん中、lo＝低め、n＝点数）。2026-12-11 ユーザー「相場から見て安くなっているものも、再出品候補に」
          const mk = ex.market || {};
          items.forEach(x => { const v = mk[x.id]; if (v && v.m > 0) { x.mk = v.m; x.mlo = v.lo; x.mn = v.n; } });
          likesAt = ex.likesAt || null; pausedAt = ex.pausedAt || null;
          const used = new Set(items.map(x => x.id));
          rvs.forEach(rv => {
            if (rv.kind !== 'mrelist') return;
            if (rv.status === 'waiting' || rv.status === 'running') (rv.items || []).forEach(x => used.add(x.id));
            (rv.results || []).forEach(x => { if (x.ok === true) used.add(x.id); });
          });
          paused = (ex.paused || []).filter(x => !used.has(x.id)).map(x => ({ ...x, ps: 1 }));
        } catch (e) { /* 読めなくても一覧は出す */ }
        const hd = await loadHide();
        return res.status(200).json({ ok: true, items, paused, likesAt, pausedAt, at: it.at || null, rkAt: it.rkAt || null, hide: { mr: hd.mr, rk: hd.rk } });
      }
      let usage = null;
      try { const r = await sb(`app_settings?select=data&id=eq.${USAGE_ROW}`); usage = (Array.isArray(r) && r[0] && r[0].data) || null; } catch (e) { /* 読めなくても予約は出す */ }
      const d0 = await load();
      // 実行中・途中で止まったヤフオク新規出品：もう出し終わった物（その予約が始まった後の物だけ）を prog に付ける
      const yn0 = d0.reservations.filter(r => r.kind === 'ynew' && r.startedAt && !(r.results || []).length && (r.status === 'running' || r.status === 'failed'));
      if (yn0.length) {
        try {
          const r = await sb(`app_settings?select=data&id=eq.${YNDONE_ROW}`);
          const dn = ((Array.isArray(r) && r[0] && r[0].data) || {}).done || {};
          yn0.forEach(rv => { rv.prog = {}; (rv.items || []).forEach(x => { const v = dn[x.id]; if (v && new Date(v.at) >= new Date(rv.startedAt)) rv.prog[x.id] = v.aid; }); });
        } catch (e) { /* 読めなくても予約は出す */ }
      }
      return res.status(200).json({ ok: true, ...d0, usage, now: nowIso() });
    }
    if (req.method !== 'POST') return res.status(405).json({ ok: false });
    const b = req.body || {};
    if (b.action === 'templates') {
      if (!['nesage', 'comment'].includes(b.set) || !Array.isArray(b.list)) return res.status(400).json({ ok: false, error: '候補が読めません' });
      const r = await sb(`app_settings?select=data&id=eq.${TPL_ROW}`);
      const t = (Array.isArray(r) && r[0] && r[0].data) || {};
      t.templates = t.templates || {};
      t.templates[b.set] = b.list.slice(0, 5).map(s => String(s || '').slice(0, 400));
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: TPL_ROW, data: t }]) });
      return res.status(200).json({ ok: true });
    }
    // 通知の宛先を登録・削除（2026-12-05 ユーザー「このアプリだけ通知知りたい」）
    if (b.action === 'usage') {
      const w = (Array.isArray(b.windows) ? b.windows : []).slice(0, 6).map(x => ({ label: String(x.label || '').slice(0, 40), pct: Math.max(0, Math.min(100, Number(x.pct) || 0)), resetsAt: String(x.resetsAt || '').slice(0, 30) }));
      if (!w.length) return res.status(400).json({ ok: false, error: '中身がありません' });
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: USAGE_ROW, data: { windows: w, at: new Date().toISOString() } }]) });
      return res.status(200).json({ ok: true });
    }
    if (b.action === 'note') {
      const note = { title: String(b.title || '').slice(0, 60), body: String(b.body || '').slice(0, 160), at: new Date().toISOString(),
        ...(/^https:\/\/claude\.ai\/code\/session_[A-Za-z0-9]{10,60}$/.test(String(b.url || '')) ? { url: String(b.url) } : {}), ...(b.page === 'yaru' ? { page: 'yaru' } : {}) }; // 押した時に開く Claude の会話（2027-01-01）
      if (!note.title) return res.status(400).json({ ok: false, error: '題がありません' });
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: NOTE_ROW, data: note }]) });
      return res.status(200).json({ ok: true });
    }
    // Mac（yahoo_new.py done）が1点出し終わるたびに送る。{done:{メルカリid:{aid, at}}}。同じ物は新しい方で置き換え、新しい300点だけ残す
    if (b.action === 'yndone') {
      const r = await sb(`app_settings?select=data&id=eq.${YNDONE_ROW}`);
      const all = { ...(((Array.isArray(r) && r[0] && r[0].data) || {}).done || {}) };
      let n = 0;
      Object.entries(b.done && typeof b.done === 'object' ? b.done : {}).slice(0, 300).forEach(([mid, v]) => {
        const at = new Date((v && v.at) || '');
        if (!/^m\d{6,}$/.test(mid) || !v || !YID.test(String(v.aid || '')) || isNaN(at.getTime())) return;
        all[mid] = { aid: String(v.aid), at: at.toISOString() }; n++;
      });
      if (!n) return res.status(400).json({ ok: false, error: '出し終わった物が読めません' });
      const keep = {}; Object.keys(all).sort((x, y) => (all[y].at > all[x].at ? 1 : -1)).slice(0, 300).forEach(k => { keep[k] = all[k]; });
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: YNDONE_ROW, data: { done: keep } }]) });
      return res.status(200).json({ ok: true, n });
    }
    if (b.action === 'pushSub' || b.action === 'pushDel') {
      const r = await sb(`app_settings?select=data&id=eq.${PUSH_ROW}`);
      const p = (Array.isArray(r) && r[0] && r[0].data) || {};
      let subs = Array.isArray(p.subs) ? p.subs : [];
      const s = b.sub || {};
      const endpoint = String(s.endpoint || b.endpoint || '');
      if (!/^https:\/\//.test(endpoint)) return res.status(400).json({ ok: false, error: '通知の宛先が読めません' });
      subs = subs.filter(x => x.endpoint !== endpoint);
      if (b.action === 'pushSub') {
        if (!(s.keys && s.keys.p256dh && s.keys.auth)) return res.status(400).json({ ok: false, error: '通知の宛先が読めません' });
        subs.unshift({ endpoint: endpoint.slice(0, 600), keys: { p256dh: String(s.keys.p256dh).slice(0, 200), auth: String(s.keys.auth).slice(0, 100) }, at: nowIso(), ua: String(req.headers['user-agent'] || '').slice(0, 120) });
        subs = subs.slice(0, 5);
      }
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: PUSH_ROW, data: { subs } }]) });
      return res.status(200).json({ ok: true, n: subs.length });
    }
    // 出品の一覧から外す・戻す：tab は mr（メルカリ再出品）／rk（ラクマ）／yh（ヤフオク）。外すのは一覧の表示だけ（出品そのものには触らない）
    if (b.action === 'hide') {
      if (!['mr', 'rk', 'yh', 'yn', 'st', 'rn', 'yd'].includes(b.tab) || !Array.isArray(b.ids)) return res.status(400).json({ ok: false, error: '外す商品が読めません' });
      const ids = b.ids.map(x => String(x || '')).filter(x => ((b.tab === 'yh' || b.tab === 'yd') ? YID : b.tab === 'st' ? STOPID : b.tab === 'rn' ? RID : /^m\d{6,}$/).test(x)).slice(0, 200);
      if (!ids.length) return res.status(400).json({ ok: false, error: '外す商品が読めません' });
      const h = await loadHide();
      const set = new Set(ids);
      let cur = h[b.tab].filter(x => !set.has(x));
      if (b.on) cur = ids.concat(cur).slice(0, 1500);
      h[b.tab] = cur;
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: HIDE_ROW, data: h }]) });
      return res.status(200).json({ ok: true, n: cur.length });
    }
    // 「停止済み」にした物が、商品ページを見たらまた出ていた時：印を外して候補に戻す（2026-12-29。ラクマで売れた金サガが、メルカリで再公開されたまま隠れていた）
    if (b.action === 'stopagain') {
      const done = await loadStopDone();
      const ids = (Array.isArray(b.ids) ? b.ids : []).map(x => String(x || '')).filter(x => done[x]);
      if (!ids.length) return res.status(404).json({ ok: false, error: '停止済みの物が見つかりません' });
      ids.forEach(x => { delete done[x]; });
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: STOPDONE_ROW, data: { done } }]) });
      return res.status(200).json({ ok: true, n: ids.length });
    }
    // Mac（stop_push.py）が送る、出品停止の候補。前の候補はまるごと置き換える（「止めた」印は nesageHide の st に別に残る）
    if (b.action === 'stop') {
      if (!Array.isArray(b.items)) return res.status(400).json({ ok: false, error: '候補が読めません' });
      const S = (v, n) => String(v == null ? '' : v).slice(0, n);
      const U = v => (/^https:\/\/[^\s"'<>]+$/.test(String(v || '')) ? S(v, 400) : '');
      const SITES = ['mercari', 'rakuma', 'yahoo'];
      const items = b.items.filter(x => x && STOPID.test(String(x.id || '')) && SITES.includes(x.site)).slice(0, 100).map(x => {
        const sl = x.sale || {};
        return { id: S(x.id, 50), site: x.site, lid: S(x.lid, 40), title: S(x.title, 120), price: Math.max(0, Math.floor(Number(x.price) || 0)),
          url: U(x.url), thumb: U(x.thumb), mgmt: S(x.mgmt, 40), basis: ['mgmt', 'title', 'photo', 'weak'].includes(x.basis) ? x.basis : 'title',
          sale: { site: SITES.includes(sl.site) ? sl.site : '', date: S(sl.date, 10), title: S(sl.title, 120), price: Math.max(0, Math.floor(Number(sl.price) || 0)), thumb: U(sl.thumb), open: sl.open ? 1 : 0 } };
      });
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: STOP_ROW, data: { items, at: S(b.at, 20), sentAt: nowIso() } }]) });
      return res.status(200).json({ ok: true, n: items.length });
    }
    // 止めた物の印を Mac から直接つける（予約の外で止めた物。12/8 にラクマ3点を下書きに戻した分）
    if (b.action === 'stopmark') {
      const list = (Array.isArray(b.items) ? b.items : []).filter(x => x && STOPID.test(String(x.id || ''))).slice(0, 50).map(x => ({ id: String(x.id), how: String(x.how || '') }));
      if (!list.length) return res.status(400).json({ ok: false, error: '印をつける物が読めません' });
      await addStopDone(list);
      return res.status(200).json({ ok: true, n: list.length });
    }
    // Mac が再出品できた物を、その場で一覧から外す（結果が届かずに止まっても、出し終えた物が一覧に残らないように。2026-12-07）
    if (b.action === 'ydone') {
      const ids = new Set((Array.isArray(b.ids) ? b.ids : []).map(x => String(x || '')).filter(x => YID.test(x)).slice(0, 200));
      if (!ids.size) return res.status(400).json({ ok: false, error: '外す商品が読めません' });
      const r0 = await sb(`app_settings?select=data&id=eq.${YITEMS_ROW}`);
      const it0 = (Array.isArray(r0) && r0[0] && r0[0].data) || {};
      const keep = (it0.items || []).filter(x => !ids.has(x.id));
      const live1 = (b.listed && typeof it0.live === 'number') ? it0.live + ids.size : it0.live;
      if (keep.length !== (it0.items || []).length || live1 !== it0.live) await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: YITEMS_ROW, data: { ...it0, items: keep, ...(typeof live1 === 'number' ? { live: live1 } : {}) } }]) });
      return res.status(200).json({ ok: true, count: keep.length, live: typeof live1 === 'number' ? live1 : null });
    }
    // Mac がヤフオクの「出品中」の画面で数えた、今の出品数
    if (b.action === 'ylive') {
      const n = Number(b.n);
      if (!(Number.isInteger(n) && n >= 0 && n <= 5000)) return res.status(400).json({ ok: false, error: '点数が読めません' });
      const r0 = await sb(`app_settings?select=data&id=eq.${YITEMS_ROW}`);
      const it0 = (Array.isArray(r0) && r0[0] && r0[0].data) || {};
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: YITEMS_ROW, data: { ...it0, live: n, liveAt: nowIso() } }]) });
      return res.status(200).json({ ok: true, live: n, room: Math.max(0, YLIMIT - n) });
    }
    const d = await load();
    const find = id => d.reservations.find(r => r.id === id);

    if (b.action === 'reserve' && b.kind === 'stop') {
      // 出品停止：停止候補タブで、ユーザーが「出品停止にする」を押した物だけ（2026-12-08 ユーザー「出品停止にするってボタンを押したら、出品停止にするように」）
      const S = (v, n) => String(v == null ? '' : v).slice(0, n);
      const cand = {};
      try { const r0 = await sb(`app_settings?select=data&id=eq.${STOP_ROW}`); (((Array.isArray(r0) && r0[0] && r0[0].data) || {}).items || []).forEach(x => { cand[x.id] = x; }); } catch (e) { /* 下で弾く */ }
      const ids = (Array.isArray(b.items) ? b.items : []).map(x => S(x && x.id, 50)).filter(id => STOPID.test(id) && cand[id]).slice(0, 10);
      if (!ids.length) return res.status(400).json({ ok: false, error: '止める出品が、停止候補の中に見つかりません（一覧が新しくなったのかもしれません）' });
      const sd = await loadStopDone();
      if (ids.some(id => sd[id])) return res.status(409).json({ ok: false, error: 'もう止めてあります' });
      const booked = new Set();
      d.reservations.forEach(r => { if (r.kind === 'stop' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => booked.add(x.id)); });
      if (ids.some(id => booked.has(id))) return res.status(409).json({ ok: false, error: 'もう停止待ちに入っています' });
      const items = ids.map(id => { const c = cand[id]; return { id, site: c.site, lid: c.lid, title: S(c.title, 120), price: c.price || 0, url: c.url || '', mgmt: c.mgmt || '' }; });
      const r = { id: 'r' + Date.now().toString(36), at: nowIso(), count: items.length, status: 'waiting', createdAt: nowIso(), kind: 'stop', mode: 'pick', items, comment: '' };
      d.reservations.unshift(r);
      d.reservations.sort((x, y) => (y.at > x.at ? 1 : -1));
      await save(d);
      return res.status(200).json({ ok: true, reservation: r });
    }
    if (b.action === 'reserve' && b.kind === 'ynesage') {
      // ヤフオクの値下げ（2026-12-19 ユーザー「ヤフオクの値下げ機能も欲しい。メルカリの値段と比較できるように」）。
      // 一覧（Mac が読んだ出品中）にある物だけ。題名・今の値段・形・終了日時は一覧の物を使う（アプリから来た値は使わない）。
      // 入札がある物・終了まで YDSOON 分を切る物は受けない。値段は下げるだけ（上げない）・今の半分より下げない
      const Y = Array.isArray(b.items) ? b.items : [];
      if (!Y.length) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
      if (Y.length > 30) return res.status(400).json({ ok: false, error: 'ヤフオクの値下げは1回に30点までです' });
      const ids0 = Y.map(x => String((x && x.id) || ''));
      if (ids0.some(id => !YID.test(id))) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
      if (new Set(ids0).size !== ids0.length) return res.status(400).json({ ok: false, error: '同じ商品が2回入っています' });
      const rC = await sb(`app_settings?select=data&id=eq.${YDITEMS_ROW}`);
      const cdat = (Array.isArray(rC) && rC[0] && rC[0].data) || {};
      const cand = {}; (cdat.items || []).forEach(x => { cand[x.id] = x; });
      const snapMs = cdat.at ? new Date(cdat.at).getTime() : 0;
      if (ids0.some(id => !cand[id])) return res.status(400).json({ ok: false, error: '一覧に無い商品が入っています（一覧が新しくなったのかもしれません。画面を更新してください）' });
      const at = b.at ? new Date(b.at) : new Date();
      if (isNaN(at.getTime())) return res.status(400).json({ ok: false, error: '時刻が読めません' });
      // 済んだ値下げの結果を重ねた「今の値段」（一覧を読み直す前に、もう一度下げる時のため）
      const cur = {};
      d.reservations.slice().reverse().forEach(rv => {
        if (rv.kind !== 'ynesage' || rv.status !== 'done' && rv.status !== 'failed') return;
        if (!(new Date(rv.finishedAt || 0).getTime() > snapMs)) return; // 一覧を読み直した後の結果だけ（前の結果は一覧の値段に入っている）
        (rv.results || []).forEach(x => { if (x.ok === true && cand[x.id] && x.after > 0) cur[x.id] = { price: x.after, buy: x.buy || 0 }; });
      });
      const items = [];
      for (const x of Y) {
        const c = cand[String(x.id)];
        const nm = String(c.title || '').slice(0, 30);
        if (c.bids > 0) return res.status(400).json({ ok: false, error: `入札がある物は値段を変えられません（${nm}）` });
        const endMs = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(String(c.end || '')) ? new Date(String(c.end).slice(0, 19) + '+09:00').getTime() : 0;
        if (!endMs || endMs - at.getTime() < YDSOON * 60 * 1000) return res.status(400).json({ ok: false, error: `終了が近い（${YDSOON}分を切る）物は値段を変えられません（${nm}）` });
        const ov = cur[c.id];
        const p0 = ov ? ov.price : Number(c.price) || 0;
        const b0 = c.mode === 'auction' ? (ov && ov.buy > 0 ? ov.buy : Number(c.buy) || 0) : 0;
        const np = Number(x.nprice), nb = (x.nbuy === undefined || x.nbuy === null || x.nbuy === '') ? 0 : Number(x.nbuy);
        if (!(Number.isInteger(np) && np <= 9999999)) return res.status(400).json({ ok: false, error: `新しい値段を確かめてください（${nm}）` });
        if (c.mode === 'auction') {
          if (!(np >= YLOW)) return res.status(400).json({ ok: false, error: `現在価格は${YLOW.toLocaleString('ja-JP')}円以上にしてください（1円スタートなどは、ヤフオクの画面から自分で。${nm}）` });
          if (!(np <= p0 && np * 2 >= p0)) return res.status(400).json({ ok: false, error: `現在価格は、今（¥${p0.toLocaleString('ja-JP')}）以下・今の半分以上にしてください（${nm}）` });
          if (b0 > 0) {
            if (!(Number.isInteger(nb) && nb > np && nb <= b0 && nb * 2 >= b0)) return res.status(400).json({ ok: false, error: `即決価格は、現在価格より高く・今（¥${b0.toLocaleString('ja-JP')}）以下・今の半分以上にしてください（${nm}）` });
          } else if (nb !== 0) return res.status(400).json({ ok: false, error: `即決価格の無い物に、即決価格は付けられません（${nm}）` });
          if (np === p0 && nb === b0) return res.status(400).json({ ok: false, error: `値段が今と同じです（${nm}）` });
        } else if (c.mode === 'buynow') {
          if (!(np >= 300 && np < p0 && np * 2 >= p0)) return res.status(400).json({ ok: false, error: `値段は、300円以上・今（¥${p0.toLocaleString('ja-JP')}）より安く・今の半分以上にしてください（${nm}）` });
        } else return res.status(400).json({ ok: false, error: `出品の形が分かりません（${nm}）` });
        items.push({ id: c.id, title: String(c.title || '').slice(0, 200), mode: c.mode, price: p0, buy: b0, nprice: np, nbuy: c.mode === 'auction' ? nb : 0, end: String(c.end || '').slice(0, 19), ...(c.mid ? { mid: c.mid, mprice: c.mprice } : {}) });
      }
      const booked = new Set();
      d.reservations.forEach(r => { if (r.kind === 'ynesage' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => booked.add(x.id)); });
      if (items.some(x => booked.has(x.id))) return res.status(409).json({ ok: false, error: 'もう値下げ待ちに入っています' });
      const r = { id: 'r' + Date.now().toString(36), at: at.toISOString(), count: items.length, status: 'waiting', createdAt: nowIso(), kind: 'ynesage', mode: 'pick', items, comment: '' };
      d.reservations.unshift(r);
      d.reservations.sort((x, y) => (y.at > x.at ? 1 : -1));
      await save(d);
      return res.status(200).json({ ok: true, reservation: r });
    }
    if (b.action === 'reserve') {
      const isYh = b.kind === 'yahoo';
      const isYn = b.kind === 'ynew'; // ヤフオク新規出品（メルカリの物をヤフオクへ。2026-12-16）
      const isRn = b.kind === 'rnesage';
      const isRc = isRn && b.conly === true;  // ラクマのコメントだけ（値段は変えない。2026-12-08 ユーザー「メルカリと一緒で、コメントのみも作って」）
      const items = Array.isArray(b.items) ? b.items.filter(x => (isYh ? YID : isRn ? RID : /^m\d{6,}$/).test(String(x.id || ''))).slice(0, MAX_COUNT)
        .map(x => ({ id: String(x.id), title: String(x.title || '').slice(0, isYh ? 200 : 80), price: Number(x.price) || 0, ...(b.kind === 'rakuma' ? { rprice: Number(x.rprice) } : {}), ...(isRn ? { nprice: isRc ? Number(x.price) || 0 : Number(x.nprice) } : {}), ...(b.kind === 'mrelist' ? { ntitle: String(x.ntitle || '').trim(), nprice: Number(x.nprice) } : {}), ...(isYn ? { nprice: Number(x.nprice), mode: (x.mode === 'auction' || x.mode === 'buynow' || x.mode === 'both') ? x.mode : '', nbuy: (x.nbuy === undefined || x.nbuy === null || x.nbuy === '') ? 0 : Number(x.nbuy), ship: x.ship === undefined ? 'b120' : (YNSHIP.includes(x.ship) ? x.ship : '') } : {}), ...(isYh ? { nprice: Number(x.nprice), mode: (x.mode === 'auction' || x.mode === 'buynow') ? x.mode : '', nbuy: (x.nbuy === undefined || x.nbuy === null || x.nbuy === '') ? 0 : Number(x.nbuy) } : {}) })) : null;
      if (Array.isArray(b.items) && !(items && items.length)) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
      const isRk = b.kind === 'rakuma';
      if (isRk) {
        if (!items) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
        if (items.length > 20) return res.status(400).json({ ok: false, error: 'ラクマへは1回に20点までです' });
        if (items.some(x => !(Number.isInteger(x.rprice) && x.rprice >= 300 && x.rprice <= 9999999))) return res.status(400).json({ ok: false, error: 'ラクマの値段を確かめてください' });
        const booked = new Set();
        d.reservations.forEach(r => { if (r.kind === 'rakuma' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => booked.add(x.id)); });
        if (items.some(x => booked.has(x.id))) return res.status(409).json({ ok: false, error: 'もう出品待ちに入っています' });
      }
      if (isRn) {
        if (!items) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
        if (items.length > 50) return res.status(400).json({ ok: false, error: 'ラクマの値下げは1回に50点までです' });  // 12/8 ユーザー「50点にあげよう」
        if (isRc && !(typeof b.comment === 'string' && b.comment.trim())) return res.status(400).json({ ok: false, error: 'コメントの文を入れてください' });
        if (!isRc && items.some(x => !(Number.isInteger(x.nprice) && x.nprice >= 300 && x.price > 0 && x.nprice < x.price && x.nprice * 2 >= x.price))) return res.status(400).json({ ok: false, error: '新しい値段を確かめてください（300円以上・今より安く・今の半分以上）' });
        const booked = new Set();
        d.reservations.forEach(r => { if (r.kind === 'rnesage' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => booked.add(x.id)); });
        if (items.some(x => booked.has(x.id))) return res.status(409).json({ ok: false, error: 'もう値下げ・コメント待ちに入っています' });
      }
      const isMr = b.kind === 'mrelist';
      if (isMr) {
        if (!items) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
        if (items.length > 10) return res.status(400).json({ ok: false, error: 'メルカリの再出品は1回に10点までです' });
        if (items.some(x => !(x.ntitle.length >= 1 && x.ntitle.length <= 40))) return res.status(400).json({ ok: false, error: '題名は1〜40文字で入れてください' });
        if (items.some(x => !(Number.isInteger(x.nprice) && x.nprice >= 300 && x.nprice <= 9999999))) return res.status(400).json({ ok: false, error: '値段は300〜9,999,999円で入れてください' });
        const booked = new Set();
        d.reservations.forEach(r => { if (r.kind === 'mrelist' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => booked.add(x.id)); });
        if (items.some(x => booked.has(x.id))) return res.status(409).json({ ok: false, error: 'もう再出品待ちに入っています' });
        // 公開停止中の候補は、Mac が「公開停止」の手順を飛ばせるように印（ps）を付ける。印はアプリからではなく、ここの一覧で決める
        const pz = new Set(((await loadMrExtra()).paused || []).map(x => x.id));
        items.forEach(x => { if (pz.has(x.id)) x.ps = 1; });
      }
      if (isYh) {
        if (!items) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
        if (items.length > 50) return res.status(400).json({ ok: false, error: 'ヤフオクへは1回に50点までです' }); // 12/28 ユーザー「まとめて50点まで」
        if (items.some(x => !(Number.isInteger(x.nprice) && x.nprice >= 1 && x.nprice <= 9999999))) return res.status(400).json({ ok: false, error: 'ヤフオクの値段を確かめてください（1〜9,999,999円）' });
        if (items.some(x => !(Number.isInteger(x.nbuy) && x.nbuy >= 0 && x.nbuy <= 9999999))) return res.status(400).json({ ok: false, error: '即決価格を確かめてください（1〜9,999,999円、なしは空欄）' });
        if (items.some(x => x.nbuy > 0 && x.nbuy < x.nprice)) return res.status(400).json({ ok: false, error: '即決価格は、現在価格と同じかそれより高くしてください' });
        if (items.some(x => x.mode === 'auction' && (x.nprice < YLOW || ONEYEN.test(x.title)))) return res.status(400).json({ ok: false, error: '1円スタートなど、' + YLOW.toLocaleString('ja-JP') + '円より安く始まるオークションは、このアプリからは出せません（ヤフオクの画面から出品してください）' });
        if (!ymdOk(b.ymd)) return res.status(400).json({ ok: false, error: '終了日は明日から7日後までで選んでください' });
        if (!(Number.isInteger(b.hour) && b.hour >= 0 && b.hour <= 23)) return res.status(400).json({ ok: false, error: '終了の時刻を選んでください' });
        const booked = new Set();
        d.reservations.forEach(r => { if (r.kind === 'yahoo' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => booked.add(x.id)); });
        if (items.some(x => booked.has(x.id))) return res.status(409).json({ ok: false, error: 'もう再出品待ちに入っています' });
        try {
          const rL = await sb(`app_settings?select=data&id=eq.${YITEMS_ROW}`);
          const lv = ((Array.isArray(rL) && rL[0] && rL[0].data) || {}).live;
          if (typeof lv === 'number' && lv + booked.size + items.length > YLIMIT) {
            const room = Math.max(0, YLIMIT - lv - booked.size);
            return res.status(400).json({ ok: false, error: `ヤフオクに出せるのは、あと${room}点までです（今 出品中 ${lv}点${booked.size ? '・再出品待ち ' + booked.size + '点' : ''}・上限${YLIMIT}点）` });
          }
        } catch (e) { /* 点数が読めない時は、Mac 側の確かめに任せる */ }
      }
      if (isYn) {
        if (!items) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
        if (items.length > 50) return res.status(400).json({ ok: false, error: 'ヤフオクへは1回に50点までです' }); // 12/28 ユーザー「まとめて50点まで」
        if (new Set(items.map(x => x.id)).size !== items.length) return res.status(400).json({ ok: false, error: '同じ商品が2回入っています' });
        if (items.some(x => !x.ship)) return res.status(400).json({ ok: false, error: '送料を選び直してください' });
        if (items.some(x => !x.mode)) return res.status(400).json({ ok: false, error: '出し方（オークション・定額・両方）を選んでください' });
        if (items.some(x => !(Number.isInteger(x.nprice) && x.nprice >= 1 && x.nprice <= 9999999))) return res.status(400).json({ ok: false, error: '金額を確かめてください（1〜9,999,999円。空や0は出せません）' });
        if (items.some(x => x.mode === 'both' && !(Number.isInteger(x.nbuy) && x.nbuy >= 1 && x.nbuy <= 9999999))) return res.status(400).json({ ok: false, error: '即決価格を確かめてください（1〜9,999,999円）' });
        if (items.some(x => x.mode === 'both' && x.nbuy <= x.nprice)) return res.status(400).json({ ok: false, error: '即決価格は、開始価格より高くしてください' });
        items.forEach(x => { if (x.mode !== 'both') x.nbuy = 0; });
        if (items.some(x => x.mode !== 'buynow' && (x.nprice < YLOW || ONEYEN.test(x.title)))) return res.status(400).json({ ok: false, error: '1円スタートなど、' + YLOW.toLocaleString('ja-JP') + '円より安く始まるオークションは、このアプリからは出せません（ヤフオクの画面から出品してください）' });
        if (!ymdOk(b.ymd)) return res.status(400).json({ ok: false, error: '終了日は明日から7日後までで選んでください' });
        if (!(Number.isInteger(b.hour) && b.hour >= 0 && b.hour <= 23)) return res.status(400).json({ ok: false, error: '終了の時刻を選んでください' });
        // 一覧にある物だけ（売り切れ・二重出品を Mac が外した一覧）。題名と今のメルカリの値段は一覧の物を使う
        const rN = await sb(`app_settings?select=data&id=eq.${YNITEMS_ROW}`);
        const cand = {}; (await ynFresh((Array.isArray(rN) && rN[0] && rN[0].data) || {})).forEach(x => { cand[x.id] = x; });
        if (items.some(x => !cand[x.id])) return res.status(400).json({ ok: false, error: '一覧に無い商品が入っています（一覧が新しくなったのかもしれません。画面を更新してください）' });
        items.forEach(x => { x.title = cand[x.id].title; x.price = cand[x.id].price; });
        const bookedN = new Set(), bookedY = new Set();
        d.reservations.forEach(r => {
          if (r.kind === 'ynew' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => bookedN.add(x.id));
          if (r.kind === 'ynew') (r.results || []).forEach(x => { if (x.ok === true && x.id) bookedN.add(x.id); });
          if (r.kind === 'yahoo' && (r.status === 'waiting' || r.status === 'running')) (r.items || []).forEach(x => bookedY.add(x.id));
        });
        if (items.some(x => bookedN.has(x.id))) return res.status(409).json({ ok: false, error: 'もう新規出品の待ちに入っているか、出品済みです' });
        try {
          const rL = await sb(`app_settings?select=data&id=eq.${YITEMS_ROW}`);
          const lv = ((Array.isArray(rL) && rL[0] && rL[0].data) || {}).live;
          let waitN = 0;
          d.reservations.forEach(r => { if ((r.kind === 'ynew' || r.kind === 'yahoo') && (r.status === 'waiting' || r.status === 'running')) waitN += (r.items || []).length; });
          if (typeof lv === 'number' && lv + waitN + items.length > YLIMIT) {
            const room = Math.max(0, YLIMIT - lv - waitN);
            return res.status(400).json({ ok: false, error: `ヤフオクに出せるのは、あと${room}点までです（今 出品中 ${lv}点${waitN ? '・出品待ち ' + waitN + '点' : ''}・上限${YLIMIT}点）` });
          }
        } catch (e) { /* 点数が読めない時は、Mac 側の確かめに任せる */ }
      }
      // 希望額のお礼コメント（2026-12-16 ユーザー「希望額まで値下げした後に、コメントを打ちたい」）：コメント・希望額の画面のボタンから、1点だけ。
      // Mac は今の値段が希望額（items[0].price）になっている時だけ書く。時刻の重なりは見ない・前のコメントは消さない
      const isOc = b.kind === 'comment' && b.offer === true && Array.isArray(items) && items.length === 1;
      if (b.kind === 'comment' && b.offer === true && !isOc) return res.status(400).json({ ok: false, error: '商品が読めません' });
      if (isOc && d.reservations.some(r => r.offer && (r.status === 'waiting' || r.status === 'running') && (r.items || []).some(x => x.id === items[0].id)))
        return res.status(409).json({ ok: false, error: 'この商品のコメントは、もう予約に入っています' });
      const count = items ? items.length : Math.round(Number(b.count));
      const at = ((isRk || isYh || isYn || isMr || isRn || isOc) && !b.at) ? new Date() : new Date(b.at);
      if (!(count >= 1 && count <= MAX_COUNT)) return res.status(400).json({ ok: false, error: `点数は1〜${MAX_COUNT}` });
      if (isNaN(at.getTime())) return res.status(400).json({ ok: false, error: '時刻が読めません' });
      if (!isRk && !isYh && !isYn && !isMr && !isRn && !isOc && d.reservations.some(r => !PICK_KINDS.includes(r.kind) && r.status === 'waiting' && Math.abs(new Date(r.at) - at) < 10 * 60 * 1000))
        return res.status(409).json({ ok: false, error: '同じ時間帯にもう予約があります' });
      const r = { id: 'r' + Date.now().toString(36), at: at.toISOString(), count, status: 'waiting', createdAt: nowIso() };
      if (items) { r.mode = 'pick'; r.items = items; }
      // コメント：b.comment が文字列ならその文（{値段} を新しい値段に置き換える）。空・false ならつけない。未指定は従来の文
      if (b.comment === false || b.comment === '') r.comment = '';
      else if (typeof b.comment === 'string') r.comment = b.comment.slice(0, 400);
      // 前に書いた自分のコメント（候補と同じ文）を消してから書くか（12/8 追加）。未指定は今までどおり（メルカリは消す・ラクマは消さない）
      if (typeof b.delOld === 'boolean') r.delOld = b.delOld;
      // kind='comment'：値下げはせず、コメントだけ書く（文は必須）
      if (b.kind === 'comment') {
        if (!r.comment || !r.comment.trim()) return res.status(400).json({ ok: false, error: 'コメントの文を入れてください' });
        r.kind = 'comment';
        if (isOc) { r.offer = true; r.delOld = false; }
      }
      // kind='del'：値下げもコメントもせず、前に書いた自分のコメント（候補の文と同じ・似ている物）だけ消す
      if (b.kind === 'del') { r.kind = 'del'; r.comment = ''; }
      // kind='rakuma'：メルカリの商品をラクマに出す（実際の出品は Mac が行う）
      if (isRk) { r.kind = 'rakuma'; r.mode = 'pick'; r.items = items; r.comment = ''; }
      if (isRn) {
        r.kind = 'rnesage'; r.mode = 'pick'; r.items = items; if (isRc) r.conly = true;
        // 値下げ後のコメント（2026-12-08 追加）。ラクマのコメントは140文字まで（{値段} を入れた後）。未指定・空なら書かない
        r.comment = typeof b.comment === 'string' ? b.comment.trim() : '';
        if (r.comment && items.some(x => r.comment.split('{値段}').join(Number(x.nprice).toLocaleString('ja-JP')).length > 140))
          return res.status(400).json({ ok: false, error: 'コメントが長すぎます（ラクマは140文字まで）' });
      }
      if (isMr) { r.kind = 'mrelist'; r.mode = 'pick'; r.items = items; r.comment = ''; if (b.gpt === true) r.gpt = true; } // gpt＝1枚目の写真を ChatGPT で白抜きにする（実験。2026-12-14。手順は gptphoto.md）
      if (isYh) { r.kind = 'yahoo'; r.mode = 'pick'; r.items = items; r.comment = ''; r.ymd = b.ymd; r.hour = b.hour; }
      if (isYn) { r.kind = 'ynew'; r.mode = 'pick'; r.items = items; r.comment = ''; r.ymd = b.ymd; r.hour = b.hour; }
      d.reservations.unshift(r);
      d.reservations.sort((x, y) => (y.at > x.at ? 1 : -1));
      await save(d);
      return res.status(200).json({ ok: true, reservation: r });
    }
    // もう一度やる：うまくいかなかった予約を、今すぐの新しい予約として入れ直す。もう済んだ商品（値下げできた・コメントを書けた物）は除く
    if (b.action === 'retry') {
      const o = find(b.id);
      if (!o) return res.status(404).json({ ok: false, error: '予約が見つかりません' });
      if (o.status !== 'failed') return res.status(409).json({ ok: false, error: 'うまくいかなかった予約だけ、やり直せます' });
      if (d.reservations.some(r => r.status === 'running' || (r.status === 'waiting' && r.retryOf === o.id)))
        return res.status(409).json({ ok: false, error: 'いま動いている予約か、やり直し待ちがあります。終わってからにしてください' });
      const doneTitles = new Set((o.results || []).filter(x => (o.kind === 'comment' || o.kind === 'del' ? x.comment : x.after && x.after < x.before)).map(x => x.title));
      const doneIds = new Set((o.results || []).filter(x => x.ok === true && x.id).map(x => x.id));
      const r = { id: 'r' + Date.now().toString(36), at: nowIso(), status: 'waiting', createdAt: nowIso(), retryOf: o.id };
      if (o.kind) r.kind = o.kind;
      if (o.kind === 'yahoo' || o.kind === 'ynew') {
        if (!ymdOk(o.ymd)) return res.status(400).json({ ok: false, error: '終了日が過ぎています。もう一度選んで予約してください' });
        r.ymd = o.ymd; r.hour = o.hour;
      }
      if ('comment' in o) r.comment = o.comment;
      if (o.items && o.items.length) {
        r.mode = 'pick'; r.items = o.items.filter(x => (PICK_KINDS.includes(o.kind) ? !doneIds.has(x.id) : !doneTitles.has(x.title))); r.count = r.items.length;
      } else r.count = Math.max(0, (Number(o.count) || 0) - doneTitles.size);
      if (!r.count) return res.status(400).json({ ok: false, error: 'もう全部済んでいます' });
      d.reservations.unshift(r);
      d.reservations.sort((x, y) => (y.at > x.at ? 1 : -1));
      await save(d);
      return res.status(200).json({ ok: true, reservation: r });
    }
    if (b.action === 'cancel') {
      const r = find(b.id);
      if (!r) return res.status(404).json({ ok: false, error: '予約が見つかりません' });
      if (r.status !== 'waiting') return res.status(409).json({ ok: false, error: 'もう始まっているので取り消せません' });
      r.status = 'cancelled'; r.finishedAt = nowIso();
      await save(d);
      return res.status(200).json({ ok: true });
    }
    if (b.action === 'refresh') {
      if (b.what === 'yahoo') d.yrefreshWanted = nowIso(); else d.refreshWanted = nowIso();
      await save(d);
      return res.status(200).json({ ok: true });
    }
    // コメントの返事案・希望額を「済み」にする（スマホ）。一覧から下げるだけで、メルカリには何もしない
    if (b.action === 'cmdone') {
      const d = await loadCm();
      const x = d.comments.find(z => z.id === b.id) || d.offers.find(z => z.id === b.id);
      if (!x) return res.status(404).json({ ok: false, error: '見つかりません' });
      x.done = b.done === false ? null : nowIso();
      await saveCm(d);
      return res.status(200).json({ ok: true });
    }
    // ここから下は Mac 側
    // Mac が読んだコメント（返事案つき）と希望額を足す。同じ id は中身を新しくするが、スマホで付けた「済み」は残す
    if (b.action === 'cmadd') {
      const d = await loadCm();
      const now = Date.now();
      (Array.isArray(b.comments) ? b.comments : []).slice(0, 30).forEach(c => {
        const x = { id: cmStr(c.id, 80), url: cmUrl(c.url), title: cmStr(c.title, 80), price: Number(c.price) || 0, thumb: /^https:\/\//.test(String(c.thumb || '')) ? cmStr(c.thumb, 300) : '',
          who: cmStr(c.who, 40), text: cmStr(c.text, 600), at: cmStr(c.at, 30), reply: cmStr(c.reply, 800), note: cmStr(c.note, 200), foundAt: nowIso() };
        if (!x.id || !x.url) return;
        const old = d.comments.find(z => z.id === x.id);
        if (old) Object.assign(old, { ...x, foundAt: old.foundAt, done: old.done || null }); else d.comments.unshift({ ...x, done: null });
      });
      (Array.isArray(b.offers) ? b.offers : []).slice(0, 30).forEach(o => {
        const x = { id: cmStr(o.id, 80), url: cmUrl(o.url), title: cmStr(o.title, 80), price: Number(o.price) || 0, offer: Number(o.offer) || 0,
          deadline: cmStr(o.deadline, 30), who: cmStr(o.who, 40), thumb: /^https:\/\//.test(String(o.thumb || '')) ? cmStr(o.thumb, 300) : '', foundAt: nowIso() };
        if (!x.id || !x.url || !x.offer) return;
        const old = d.offers.find(z => z.id === x.id);
        if (old) Object.assign(old, { ...x, foundAt: old.foundAt, done: old.done || null, alarmAt: old.alarmAt || null }); else d.offers.unshift({ ...x, done: null, alarmAt: null });
      });
      if (Array.isArray(b.alarmed)) b.alarmed.forEach(id => { const o = d.offers.find(z => z.id === id); if (o) o.alarmAt = nowIso(); });
      // 期限から1日たった希望額と、2週間前のコメントは消す。多すぎる時も古い方から
      d.offers = d.offers.filter(o => !o.deadline || now - new Date(o.deadline).getTime() < 86400 * 1000).slice(0, 60);
      d.comments = d.comments.filter(c => now - new Date(c.foundAt).getTime() < 14 * 86400 * 1000).slice(0, 60);
      if (b.checked) d.checkedAt = nowIso();
      await saveCm(d);
      return res.status(200).json({ ok: true, comments: d.comments.length, offers: d.offers.length });
    }
    if (b.action === 'items') {
      const items = (Array.isArray(b.items) ? b.items : []).slice(0, 1500).map(x => ({
        id: String(x.id || ''), title: String(x.title || '').slice(0, 80), price: Number(x.price) || 0,
        updated: Number(x.updated) || 0, created: Number(x.created) || 0, thumb: String(x.thumb || '').slice(0, 200), tag: String(x.tag || '').slice(0, 10),
      })).filter(x => /^m\d{6,}$/.test(x.id));
      // ラクマに出ているかの印（rk）と調べた時刻（rkAt）は、新しい一覧にも引き継ぐ
      const pr = await sb(`app_settings?select=data&id=eq.${ITEMS_ROW}`);
      const prev = (Array.isArray(pr) && pr[0] && pr[0].data) || {};
      const prevRk = {};
      (prev.items || []).forEach(x => { if (x && x.rk !== undefined) prevRk[x.id] = x.rk; });
      items.forEach(x => { if (prevRk[x.id] !== undefined) x.rk = prevRk[x.id]; });
      // コメントだけではメルカリの更新日が変わらないので、このアプリでコメント・値下げした日（handled つき）は新しい一覧にも引き継ぐ
      const prevHd = {}; (prev.items || []).forEach(x => { if (x && x.handled) prevHd[x.id] = x; });
      items.forEach(x => { const p = prevHd[x.id]; if (p && p.updated > x.updated) { x.updated = p.updated; x.handled = p.handled; } });
      const nd = { items, at: nowIso() };
      if (prev.rkAt) nd.rkAt = prev.rkAt;
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: ITEMS_ROW, data: nd }]) });
      d.refreshWanted = null;
      d.itemsAt = nowIso();
      await save(d);
      return res.status(200).json({ ok: true, n: items.length });
    }
    // Mac が調べた、メルカリのいいねの数と、公開停止中でどこでも売れていない物（再出品の候補）。送った方だけ置き換える
    if (b.action === 'mrextra') {
      const ex = await loadMrExtra();
      if (b.likes && typeof b.likes === 'object') {
        const lk = {};
        Object.keys(b.likes).slice(0, 1500).forEach(k => { const n = Number(b.likes[k]); if (/^m\d{6,}$/.test(k) && Number.isInteger(n) && n > 0 && n < 100000) lk[k] = n; });
        ex.likes = lk; ex.likesAt = nowIso();
      }
      if (b.market && typeof b.market === 'object') {
        const mk = {};
        Object.keys(b.market).slice(0, 1500).forEach(k => {
          const v = b.market[k] || {}; const m = Number(v.m), lo = Number(v.lo), n = Number(v.n);
          if (/^m\d{6,}$/.test(k) && m > 0 && m < 10000000 && lo > 0 && lo <= m && Number.isInteger(n) && n > 0 && n < 100) mk[k] = { m: Math.round(m), lo: Math.round(lo), n };
        });
        ex.market = mk; ex.marketAt = nowIso();
      }
      if (Array.isArray(b.paused)) {
        ex.paused = b.paused.slice(0, 300).map(x => ({
          id: String(x.id || ''), title: String(x.title || '').slice(0, 80), price: Number(x.price) || 0,
          created: Number(x.created) || 0, thumb: String(x.thumb || '').slice(0, 200), note: String(x.note || '').slice(0, 60),
        })).filter(x => /^m\d{6,}$/.test(x.id));
        ex.pausedAt = nowIso();
      }
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: MREXTRA_ROW, data: ex }]) });
      return res.status(200).json({ ok: true, likes: Object.keys(ex.likes || {}).length, paused: (ex.paused || []).length, market: Object.keys(ex.market || {}).length });
    }
    // Mac が調べた、ヤフオクで落札者なしで終わった物の一覧
    if (b.action === 'yitems') {
      const items = (Array.isArray(b.items) ? b.items : []).filter(x => x && YID.test(String(x.id || ''))).slice(0, 600).map(x => ({
        id: String(x.id), title: String(x.title || '').slice(0, 200), price: Number(x.price),
        mode: (x.mode === 'auction' || x.mode === 'buynow') ? x.mode : '', start: (Number.isInteger(Number(x.start)) && Number(x.start) >= 0) ? Number(x.start) : 0, buy: (Number.isInteger(Number(x.buy)) && Number(x.buy) >= 0) ? Number(x.buy) : 0,
        end: String(x.end || '').slice(0, 20),
        thumb: (typeof x.thumb === 'string' && x.thumb.startsWith('https://')) ? x.thumb.slice(0, 400) : '',
        ...((x.watch !== undefined && x.watch !== null && Number.isInteger(Number(x.watch)) && Number(x.watch) >= 0 && Number(x.watch) < 100000) ? { watch: Number(x.watch), watchAt: String(x.watchAt || '').slice(0, 16) } : {}),
        // 同じ物のメルカリの今の値段（2026-12-21 ユーザー「メルカリの現価格もわかるようにして欲しい。比較して出品したい」）
        ...((/^[A-Za-z0-9]{6,40}$/.test(String(x.mid || '')) && Number.isInteger(Number(x.mprice)) && Number(x.mprice) > 0) ? { mid: String(x.mid), mprice: Number(x.mprice) } : {}),
      })).filter(x => Number.isInteger(x.price) && x.price >= 0);
      const rL = await sb(`app_settings?select=data&id=eq.${YITEMS_ROW}`);
      const itL = (Array.isArray(rL) && rL[0] && rL[0].data) || {};
      // 外した物の内わけ（点数だけ。アプリに「なぜ少ないか」を出す）
      let sum = null;
      if (b.sum && typeof b.sum === 'object' && Number.isInteger(Number(b.sum.total))) {
        const out = {};
        Object.keys(b.sum.out || {}).slice(0, 12).forEach(k => { const n = Number(b.sum.out[k]); if (Number.isInteger(n) && n > 0) out[String(k).slice(0, 40)] = n; });
        sum = { total: Number(b.sum.total), out };
      }
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: YITEMS_ROW, data: { items, at: nowIso(), ...(sum ? { sum } : {}), ...(typeof itL.live === 'number' ? { live: itL.live, liveAt: itL.liveAt || null } : {}) } }]) });
      d.yrefreshWanted = null;
      if (!b.partial) d.yAt = nowIso();  // prune（外すだけの送り直し）は作り直しに数えない
      await save(d);
      return res.status(200).json({ ok: true, count: items.length });
    }
    // Mac が調べた、メルカリに出している物のうち、ヤフオクに新しく出せる物の一覧（2026-12-16）。前の一覧はまるごと置き換える
    if (b.action === 'ynitems') {
      const items = (Array.isArray(b.items) ? b.items : []).filter(x => x && /^m\d{6,}$/.test(String(x.id || ''))).slice(0, 600).map(x => ({
        id: String(x.id), title: String(x.title || '').slice(0, 200), price: Math.floor(Number(x.price)),
        thumb: (typeof x.thumb === 'string' && x.thumb.startsWith('https://')) ? x.thumb.slice(0, 400) : '',
        mgmt: String(x.mgmt || '').slice(0, 40), cat: String(x.cat || '').slice(0, 20),
      })).filter(x => Number.isInteger(x.price) && x.price >= 1);
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: YNITEMS_ROW, data: { items, at: nowIso() } }]) });
      // アプリの見張り（?poll=1）が「新規出品の一覧が届いた」をすぐ知れるように、時刻だけ予約の行にも置く（2026-12-16 ユーザー「15〜25分は遅すぎる」）
      d.ynAt = nowIso();
      await save(d);
      return res.status(200).json({ ok: true, n: items.length });
    }
    // Mac（yahoo_nesage.py push）が調べた、ヤフオクで今出品中の一覧（ヤフオクの値下げの候補）。前の一覧はまるごと置き換える
    if (b.action === 'yditems') {
      const I = v => { const n = Number(v); return Number.isInteger(n) && n >= 0 && n <= 99999999 ? n : 0; };
      const items = (Array.isArray(b.items) ? b.items : []).filter(x => x && YID.test(String(x.id || '')) && (x.mode === 'auction' || x.mode === 'buynow')).slice(0, 600).map(x => ({
        id: String(x.id), title: String(x.title || '').slice(0, 200), mode: x.mode, price: I(x.price), start: I(x.start), buy: x.mode === 'auction' ? I(x.buy) : 0,
        bids: I(x.bids), watch: I(x.watch), prev: I(x.prev), end: String(x.end || '').slice(0, 19),
        thumb: (typeof x.thumb === 'string' && x.thumb.startsWith('https://')) ? x.thumb.slice(0, 400) : '', mgmt: String(x.mgmt || '').slice(0, 40),
        ...(/^m\d{6,}$/.test(String(x.mid || '')) && I(x.mprice) > 0 ? { mid: String(x.mid), mprice: I(x.mprice) } : {}), mhow: String(x.mhow || '').slice(0, 40),
      })).filter(x => x.price > 0);
      const total = Number.isInteger(Number(b.total)) ? Number(b.total) : null;
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: YDITEMS_ROW, data: { items, at: nowIso(), total, mAt: String(b.mAt || '').slice(0, 30) } }]) });
      return res.status(200).json({ ok: true, n: items.length });
    }
    // Mac が調べた、ラクマで今出品中の一覧（ラクマの値下げの候補）
    if (b.action === 'ritems') {
      const items = (Array.isArray(b.items) ? b.items : []).filter(x => x && RID.test(String(x.id || ''))).slice(0, 1500).map(x => ({
        id: String(x.id), title: String(x.title || '').slice(0, 120), price: Math.floor(Number(x.price)),
        thumb: (typeof x.thumb === 'string' && x.thumb.startsWith('https://')) ? x.thumb.slice(0, 300) : '',
        first: Number(x.first) || 0, upd: Number(x.upd) || 0, ut: String(x.ut || '').slice(0, 10), mgmt: String(x.mgmt || '').slice(0, 40),
      })).filter(x => Number.isInteger(x.price) && x.price >= 0);
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: RITEMS_ROW, data: { items, at: nowIso() } }]) });
      return res.status(200).json({ ok: true, n: items.length });
    }
    // Mac が調べた「ラクマに出ているか」を一覧に入れる：flags は { メルカリid: 0|1 }。flags に無い物の印は消す
    if (b.action === 'rk') {
      const flags = (b.flags && typeof b.flags === 'object') ? b.flags : {};
      // sims：ラクマに似た出品はあるが、別の物らしい物の注意（{ メルカリid: 文 }。2026-12-09）
      const sims = (b.sims && typeof b.sims === 'object') ? b.sims : {};
      const r = await sb(`app_settings?select=data&id=eq.${ITEMS_ROW}`);
      const it = (Array.isArray(r) && r[0] && r[0].data) || {};
      let n = 0;
      const items = (it.items || []).map(x => {
        const y = { ...x };
        if (sims[x.id] && !flags[x.id]) y.rks = String(sims[x.id]).slice(0, 140); else delete y.rks;
        if (Object.prototype.hasOwnProperty.call(flags, x.id)) { y.rk = flags[x.id] ? 1 : 0; n++; } else delete y.rk;
        return y;
      });
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: ITEMS_ROW, data: { ...it, items, rkAt: nowIso() } }]) });
      return res.status(200).json({ ok: true, n });
    }
    if (b.action === 'claim') {
      d.macSeenAt = nowIso();
      const now = Date.now();
      // ヤフオク再出品の一覧が12時間より古ければ、Mac に作り直しを頼む（2026-12-20 ユーザー「今後はならないようにね」：12/16 の一覧のままで、12/18 に終わった物が入っていなかった）
      if (!d.yrefreshWanted && (!d.yAt || now - new Date(d.yAt).getTime() > 12 * 3600 * 1000)) d.yrefreshWanted = nowIso();
      // 止まった「実行中」は失敗にする：1時間＋1点につき1分（100点の予約は2時間40分）たっても終わらない時。ヤフオクの出品は1点に約2分半かかるので1点3分で数える（50点で3時間半。2026-12-28）
      d.reservations.forEach(r => { if (r.status === 'running' && now - new Date(r.startedAt) > (60 + (Number(r.count) || 0) * (r.kind === 'ynew' || r.kind === 'yahoo' ? 3 : 1)) * 60 * 1000) { r.status = 'failed'; r.finishedAt = nowIso(); r.note = '途中で止まりました（Mac の許可待ち・Chrome の不具合など）'; } });
      // 予定より30分以上遅れた予約は動かさない（Mac が眠っていた時に、思わぬ時間に始まらないように）
      // 2026-12-15：前の予約が長く動いていて待たされた分は数えない（ラクマ値下げ50点の後ろで、メルカリ値下げ100点が「30分遅れ」で取り消された）。
      // 何かが動いている間は取り消さない。数え始めは「予定の時刻」と「前の予約が終わった時刻」の遅い方
      const busyNow = d.reservations.some(r => r.status === 'running');
      const freeSince = r => d.reservations.reduce((m, x) => { const f = x.finishedAt ? new Date(x.finishedAt).getTime() : 0; return x !== r && f > m ? f : m; }, new Date(r.at).getTime());
      if (!busyNow) d.reservations.forEach(r => { if (r.status === 'waiting' && now - freeSince(r) > (PICK_KINDS.includes(r.kind) ? 6 * 60 : 30) * 60 * 1000) { r.status = 'failed'; r.finishedAt = nowIso(); r.note = r.kind === 'ynesage' ? '時間切れ：6時間たっても始められなかったので、ヤフオクの値下げをしませんでした' : r.kind === 'rnesage' ? (r.conly ? '時間切れ：6時間たっても始められなかったので、コメントしませんでした' : '時間切れ：6時間たっても始められなかったので、値下げしませんでした') : r.kind === 'stop' ? '時間切れ：6時間たっても始められなかったので、止めませんでした' : r.kind === 'mrelist' ? '時間切れ：6時間たっても始められなかったので、出品を止めず、下書きにも入れませんでした' : r.kind === 'ynew' ? '時間切れ：6時間たっても始められなかったので、ヤフオクに出品しませんでした' : r.kind === 'yahoo' ? '時間切れ：6時間たっても始められなかったので、再出品しませんでした' : r.kind === 'rakuma' ? '時間切れ：6時間たっても始められなかったので、出品しませんでした' : '時間切れ：予定より30分以上遅れたので動かしませんでした（Mac が眠っていた等）'; } });
      // 出品停止は、待っている値下げなどより先に動かす（二重売れを防ぐため。2026-12-25）
      const due = d.reservations.filter(r => r.status === 'waiting' && new Date(r.at).getTime() <= now).sort((x, y) => ((y.kind === 'stop') - (x.kind === 'stop')) || (x.at > y.at ? 1 : -1))[0];
      const running = d.reservations.find(r => r.status === 'running');
      if (due && !running) { due.status = 'running'; due.startedAt = nowIso(); }
      await save(d);
      return res.status(200).json({ ok: true, reservation: due && !running ? due : null, running: running || null, refresh: !due && !running && !!d.refreshWanted, yrefresh: !due && !running && !d.refreshWanted && !!d.yrefreshWanted });
    }
    if (b.action === 'finish') {
      const r = find(b.id);
      if (!r) return res.status(404).json({ ok: false, error: '予約が見つかりません' });
      r.status = b.status === 'failed' ? 'failed' : 'done';
      r.finishedAt = nowIso();
      r.results = Array.isArray(b.results) ? b.results.slice(0, MAX_COUNT).map(x => ({
        title: String(x.title || '').slice(0, 80), ...((r.kind === 'stop' ? STOPID : (r.kind === 'yahoo' || r.kind === 'ynesage') ? YID : r.kind === 'rnesage' ? RID : /^m\d{6,}$/).test(String(x.id || '')) ? { id: String(x.id) } : {}), before: Number(x.before) || 0, after: Number(x.after) || 0, ...((r.kind === 'yahoo' || r.kind === 'ynesage') ? { buy: Number(x.buy) || 0 } : {}), ...(r.kind === 'ynesage' ? { bbuy: Number(x.bbuy) || 0 } : {}), ...(r.kind === 'ynew' ? { price: Number(x.price) || 0, ...(YID.test(String(x.aid || '')) ? { aid: String(x.aid) } : {}) } : {}), comment: !!x.comment, top: !!x.top, ok: !!x.ok,
        ...(typeof x.url === 'string' && x.url.startsWith((r.kind === 'yahoo' || r.kind === 'ynew' || r.kind === 'ynesage') ? 'https://auctions.yahoo.co.jp/jp/auction/' : r.kind === 'mrelist' ? (x.url.startsWith('https://jp.mercari.com/sell/draft/') ? 'https://jp.mercari.com/sell/draft/' : 'https://jp.mercari.com/item/') : 'https://item.fril.jp/') ? { url: x.url.slice(0, 200) } : {}),
        ...(x.why ? { why: String(x.why).slice(0, 80) } : {}),
        ...(r.kind === 'mrelist' && typeof x.gpt === 'boolean' ? { gpt: x.gpt } : {}),
      })) : [];
      r.note = String(b.note || '').slice(0, 300);
      if (r.kind === 'stop') {
        const how = { rakuma: 'ラクマの下書きに戻しました', mercari: 'メルカリで公開停止にしました', yahoo: 'ヤフオクの出品を取り消しました' };
        const site = {}; (r.items || []).forEach(x => { site[x.id] = x.site; });
        const ok = r.results.filter(x => x.ok && x.id && site[x.id]).map(x => ({ id: x.id, how: how[site[x.id]] }));
        if (ok.length) await addStopDone(ok);
      }
      await save(d);
      try { await persistDone(r); } catch (e) { /* 書けなくても、残っている予約から重ねて出る */ }
      return res.status(200).json({ ok: true });
    }
    return res.status(400).json({ ok: false, error: '不明な操作' });
  } catch (e) {
    return res.status(500).json({ ok: false, error: String(e.message || e).slice(0, 200) });
  }
}
