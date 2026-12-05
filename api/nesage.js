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
const TPL_ROW = 'nesageTpl';   // コメントの候補（値下げ用5つ・コメントだけ用5つ）。予約の行とは分けて、書き込みがぶつからないようにする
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
  return { reservations: Array.isArray(d.reservations) ? d.reservations : [], macSeenAt: d.macSeenAt || null, refreshWanted: d.refreshWanted || null };
}
async function save(d) {
  d.reservations = d.reservations.slice(0, KEEP);
  await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: ROW, data: d }]) });
}
const nowIso = () => new Date().toISOString();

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
      if (req.query && req.query.tpl) {
        const r = await sb(`app_settings?select=data&id=eq.${TPL_ROW}`);
        const t = (Array.isArray(r) && r[0] && r[0].data) || {};
        return res.status(200).json({ ok: true, templates: t.templates || null });
      }
      if (req.query && req.query.push) {
        const r = await sb(`app_settings?select=data&id=eq.${PUSH_ROW}`);
        const p = (Array.isArray(r) && r[0] && r[0].data) || {};
        return res.status(200).json({ ok: true, subs: p.subs || [] });
      }
      if (req.query && req.query.items) {
        const r = await sb(`app_settings?select=data&id=eq.${ITEMS_ROW}`);
        const it = (Array.isArray(r) && r[0] && r[0].data) || {};
        // 済んだ予約（値下げできた・コメントを書けた物）を一覧に重ねる：更新日を済んだ時刻に、値段を下げた後の値段にする。
        // 「古い順」で同じ商品が先頭に残り、次の予約と重ならないように（2026-12-05 ユーザー「終わったら古い順を更新して欲しい」）。
        // 一覧を Mac が読み直した後でも、コメントだけではメルカリの更新日は変わらないので、ここで毎回重ねる（残っている予約40件ぶん）。
        const items = (it.items || []).map(x => ({ ...x }));
        try {
          const byId = {}, byTitle = {};
          items.forEach(x => { byId[x.id] = x; if (x.title) byTitle[x.title] = x; });
          const snapAt = it.at ? new Date(it.at).getTime() / 1000 : 0;
          (await load()).reservations.forEach(rv => {
            if (!(rv.status === 'done' || rv.status === 'failed') || !rv.finishedAt || rv.kind === 'del') return;
            const t = Math.floor(new Date(rv.finishedAt).getTime() / 1000);
            const ids = {}; (rv.items || []).forEach(x => { ids[x.title] = x.id; });
            (rv.results || []).forEach(x => {
              const dropped = x.after > 0 && x.after < x.before;
              if (!(dropped || x.comment)) return;
              const y = byId[x.id || ids[x.title]] || byTitle[x.title];
              if (!y) return;
              if (!(y.updated >= t)) { y.updated = t; y.handled = rv.kind === 'comment' ? 'comment' : 'nesage'; }
              if (dropped && t > snapAt && x.after < y.price) y.price = x.after;
            });
          });
        } catch (e) { /* 重ねられなくても一覧はそのまま出す */ }
        return res.status(200).json({ ok: true, items, at: it.at || null });
      }
      return res.status(200).json({ ok: true, ...(await load()), now: nowIso() });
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
    const d = await load();
    const find = id => d.reservations.find(r => r.id === id);

    if (b.action === 'reserve') {
      const items = Array.isArray(b.items) ? b.items.filter(x => /^m\d{6,}$/.test(String(x.id || ''))).slice(0, MAX_COUNT)
        .map(x => ({ id: String(x.id), title: String(x.title || '').slice(0, 80), price: Number(x.price) || 0 })) : null;
      if (Array.isArray(b.items) && !(items && items.length)) return res.status(400).json({ ok: false, error: '選んだ商品が読めません' });
      const count = items ? items.length : Math.round(Number(b.count));
      const at = new Date(b.at);
      if (!(count >= 1 && count <= MAX_COUNT)) return res.status(400).json({ ok: false, error: `点数は1〜${MAX_COUNT}` });
      if (isNaN(at.getTime())) return res.status(400).json({ ok: false, error: '時刻が読めません' });
      if (d.reservations.some(r => r.status === 'waiting' && Math.abs(new Date(r.at) - at) < 10 * 60 * 1000))
        return res.status(409).json({ ok: false, error: '同じ時間帯にもう予約があります' });
      const r = { id: 'r' + Date.now().toString(36), at: at.toISOString(), count, status: 'waiting', createdAt: nowIso() };
      if (items) { r.mode = 'pick'; r.items = items; }
      // コメント：b.comment が文字列ならその文（{値段} を新しい値段に置き換える）。空・false ならつけない。未指定は従来の文
      if (b.comment === false || b.comment === '') r.comment = '';
      else if (typeof b.comment === 'string') r.comment = b.comment.slice(0, 400);
      // kind='comment'：値下げはせず、コメントだけ書く（文は必須）
      if (b.kind === 'comment') {
        if (!r.comment || !r.comment.trim()) return res.status(400).json({ ok: false, error: 'コメントの文を入れてください' });
        r.kind = 'comment';
      }
      // kind='del'：値下げもコメントもせず、前に書いた自分のコメント（候補の文と同じ・似ている物）だけ消す
      if (b.kind === 'del') { r.kind = 'del'; r.comment = ''; }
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
      const r = { id: 'r' + Date.now().toString(36), at: nowIso(), status: 'waiting', createdAt: nowIso(), retryOf: o.id };
      if (o.kind) r.kind = o.kind;
      if ('comment' in o) r.comment = o.comment;
      if (o.items && o.items.length) {
        r.mode = 'pick'; r.items = o.items.filter(x => !doneTitles.has(x.title)); r.count = r.items.length;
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
      d.refreshWanted = nowIso();
      await save(d);
      return res.status(200).json({ ok: true });
    }
    // ここから下は Mac 側
    if (b.action === 'items') {
      const items = (Array.isArray(b.items) ? b.items : []).slice(0, 1500).map(x => ({
        id: String(x.id || ''), title: String(x.title || '').slice(0, 80), price: Number(x.price) || 0,
        updated: Number(x.updated) || 0, created: Number(x.created) || 0, thumb: String(x.thumb || '').slice(0, 200), tag: String(x.tag || '').slice(0, 10),
      })).filter(x => /^m\d{6,}$/.test(x.id));
      await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: ITEMS_ROW, data: { items, at: nowIso() } }]) });
      d.refreshWanted = null;
      await save(d);
      return res.status(200).json({ ok: true, n: items.length });
    }
    if (b.action === 'claim') {
      d.macSeenAt = nowIso();
      const now = Date.now();
      // 止まった「実行中」は失敗にする：1時間＋1点につき1分（100点の予約は2時間40分）たっても終わらない時
      d.reservations.forEach(r => { if (r.status === 'running' && now - new Date(r.startedAt) > (60 + (Number(r.count) || 0)) * 60 * 1000) { r.status = 'failed'; r.finishedAt = nowIso(); r.note = '途中で止まりました（Mac の許可待ち・Chrome の不具合など）'; } });
      // 予定より30分以上遅れた予約は動かさない（Mac が眠っていた時に、思わぬ時間に始まらないように）
      d.reservations.forEach(r => { if (r.status === 'waiting' && now - new Date(r.at).getTime() > 30 * 60 * 1000) { r.status = 'failed'; r.finishedAt = nowIso(); r.note = '時間切れ：予定より30分以上遅れたので動かしませんでした（Mac が眠っていた等）'; } });
      const due = d.reservations.filter(r => r.status === 'waiting' && new Date(r.at).getTime() <= now).sort((x, y) => (x.at > y.at ? 1 : -1))[0];
      const running = d.reservations.find(r => r.status === 'running');
      if (due && !running) { due.status = 'running'; due.startedAt = nowIso(); }
      await save(d);
      return res.status(200).json({ ok: true, reservation: due && !running ? due : null, running: running || null, refresh: !due && !running && !!d.refreshWanted });
    }
    if (b.action === 'finish') {
      const r = find(b.id);
      if (!r) return res.status(404).json({ ok: false, error: '予約が見つかりません' });
      r.status = b.status === 'failed' ? 'failed' : 'done';
      r.finishedAt = nowIso();
      r.results = Array.isArray(b.results) ? b.results.slice(0, MAX_COUNT).map(x => ({
        title: String(x.title || '').slice(0, 80), ...(/^m\d{6,}$/.test(String(x.id || '')) ? { id: String(x.id) } : {}), before: Number(x.before) || 0, after: Number(x.after) || 0, comment: !!x.comment, top: !!x.top,
      })) : [];
      r.note = String(b.note || '').slice(0, 300);
      await save(d);
      return res.status(200).json({ ok: true });
    }
    return res.status(400).json({ ok: false, error: '不明な操作' });
  } catch (e) {
    return res.status(500).json({ ok: false, error: String(e.message || e).slice(0, 200) });
  }
}
