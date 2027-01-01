// /api/todo – 「やること」アプリ（public/nesage-yoyaku/yaru/）の受け口（2027-01-02 ユーザー「明日やること送ったら、リスト作れるアプリ。時間も簡単に指定。継続できるように」）
// 売上管理アプリのデータとは別の行（app_settings id='yaruList'）だけを読み書きする。合言葉は値下げ&出品アプリと同じ（x-nesage-key の SHA-256）。
//   GET                                       … 一覧
//   GET ?due=1                                … 時間が来て、まだ知らせていない物（Mac の todo_watch.py が1分おきに見る）
//   POST {action:'add', items:[{text,date,time,rep}]}
//   POST {action:'set', id, patch:{text,date,time,rep}}
//   POST {action:'done', id, done:true|false} … くり返しの物は、済みにすると次の回ができる（取り消すと次の回も消える）
//   POST {action:'del', id}
//   POST {action:'told', ids:[…], brk}        … 知らせた印（Mac）
//   POST {action:'brk', end:<ISO>|''}         … 休憩の終わりの時刻（別の行 yaruBreak。時間になったら Mac が通知する）
import { createHash } from 'node:crypto';

const SB_URL = process.env.SUPABASE_URL || process.env.NEXT_PUBLIC_SUPABASE_URL || '';
const SB_KEY = process.env.SUPABASE_ANON_KEY || process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || '';
const KEY_HASH = 'c6cbfbbaaea6b0ce70c97bd7dcf12c50fecc3c96de54e41650906d8a80876b37';
const ROW = 'yaruList';
const BRK = 'yaruBreak';
const MAX_OPEN = 300, KEEP_DONE = 200;
const REPS = ['', 'daily', 'weekday', 'weekly', 'monthly'];

async function sb(path, options = {}) {
  const resp = await fetch(`${SB_URL}/rest/v1/${path}`, {
    ...options,
    headers: { apikey: SB_KEY, Authorization: `Bearer ${SB_KEY}`, 'Content-Type': 'application/json', Accept: 'application/json', ...(options.headers || {}) },
  });
  const text = await resp.text();
  if (!resp.ok) throw new Error(`[${resp.status}] ${text.slice(0, 200)}`);
  return text ? JSON.parse(text) : null;
}
const putBrk = data => sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: BRK, data }]) });
async function load() {
  const r = await sb(`app_settings?select=data&id=eq.${ROW}`);
  const d = (Array.isArray(r) && r[0] && r[0].data) || {};
  return Array.isArray(d.items) ? d.items : [];
}
async function save(items) {
  const open = items.filter(x => !x.doneAt);
  const done = items.filter(x => x.doneAt).sort((a, b) => (b.doneAt > a.doneAt ? 1 : -1)).slice(0, KEEP_DONE);
  const all = open.concat(done);
  await sb('app_settings', { method: 'POST', headers: { Prefer: 'resolution=merge-duplicates,return=minimal' }, body: JSON.stringify([{ id: ROW, data: { items: all } }]) });
  return all;
}
const nowIso = () => new Date().toISOString();
const jst = () => new Date(Date.now() + 9 * 3600 * 1000).toISOString(); // 日本時間の文字（先頭10文字が日付、11〜16が時刻）
const okDate = s => /^20\d{2}-\d{2}-\d{2}$/.test(s) && !isNaN(new Date(s + 'T00:00:00Z').getTime()) && new Date(s + 'T00:00:00Z').toISOString().slice(0, 10) === s;
const okTime = s => s === '' || /^([01]\d|2[0-3]):[0-5]\d$/.test(s);
const newId = () => 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
function clean(x) {
  const text = String((x && x.text) || '').replace(/\s+/g, ' ').trim().slice(0, 200);
  const date = String((x && x.date) || ''), time = String((x && x.time) || ''), rep = String((x && x.rep) || '');
  if (!text || !okDate(date) || !okTime(time) || !REPS.includes(rep)) return null;
  return { text, date, time, rep };
}
// くり返しの次の日付。今日より前にはしない（何日か休んでも、たまった分が並ばないように）
function nextDate(date, rep, day) {
  const today = jst().slice(0, 10);
  let d = new Date(date + 'T00:00:00Z');
  for (let i = 0; i < 800; i++) {
    if (rep === 'monthly') {
      const y = d.getUTCFullYear(), m = d.getUTCMonth() + 1, last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
      d = new Date(Date.UTC(y, m, Math.min(day || d.getUTCDate(), last)));
    } else d = new Date(d.getTime() + (rep === 'weekly' ? 7 : 1) * 86400000);
    const s = d.toISOString().slice(0, 10), w = d.getUTCDay();
    if (rep === 'weekday' && (w === 0 || w === 6)) continue;
    if (s > today || (s === today && date < today && rep !== 'daily' && rep !== 'weekday')) return s;
  }
  return date;
}

export default async function handler(req, res) {
  res.setHeader('Cache-Control', 'no-store');
  const key = String(req.headers['x-nesage-key'] || '');
  if (!key || createHash('sha256').update(key).digest('hex') !== KEY_HASH) return res.status(401).json({ ok: false, error: '合言葉が違います' });
  try {
    if (req.method === 'GET') {
      const items = await load();
      if (req.query && req.query.due) {
        const n = jst(), today = n.slice(0, 10), hm = n.slice(11, 16);
        const min = s => Number(s.slice(0, 2)) * 60 + Number(s.slice(3, 5));
        const due = items.filter(x => !x.doneAt && x.time && x.date === today && x.told !== x.date + ' ' + x.time && min(hm) >= min(x.time) && min(hm) - min(x.time) <= 60);
        const r = await sb(`app_settings?select=data&id=eq.${BRK}`), k = (Array.isArray(r) && r[0] && r[0].data) || {};
        const left = k.end ? new Date(k.end).getTime() - Date.now() : NaN;
        const brk = k.end && !k.told && left <= 0 && left > -15 * 60000 ? k.end : ''; // 休憩が終わった（15分以内）
        return res.status(200).json({ ok: true, brk, wait: !k.told && left > 0 ? Math.ceil(left / 1000) : 0, due: due.map(x => ({ id: x.id, text: x.text, time: x.time })) });
      }
      return res.status(200).json({ ok: true, items, now: nowIso() });
    }
    if (req.method !== 'POST') return res.status(405).json({ ok: false, error: 'method' });
    const b = (typeof req.body === 'string' ? JSON.parse(req.body || '{}') : req.body) || {};
    if (b.action === 'brk') {
      const t = b.end ? new Date(b.end).getTime() : 0;
      if (b.end && !(t > Date.now() && t < Date.now() + 4 * 3600000)) return res.status(400).json({ ok: false, error: '休憩の時間が読めません' });
      await putBrk(t ? { end: new Date(t).toISOString() } : {});
      return res.status(200).json({ ok: true });
    }
    if (b.action === 'told' && b.brk) await putBrk({ end: String(b.brk).slice(0, 30), told: true });
    let items = await load();
    if (b.action === 'add') {
      const list = (Array.isArray(b.items) ? b.items : []).slice(0, 50).map(clean).filter(Boolean);
      if (!list.length) return res.status(400).json({ ok: false, error: 'やることが空です' });
      if (items.filter(x => !x.doneAt).length + list.length > MAX_OPEN) return res.status(400).json({ ok: false, error: '多すぎます。済んだ物を消してください' });
      list.forEach(x => items.push({ id: newId(), ...x, day: Number(x.date.slice(8)), at: nowIso() }));
      return res.status(200).json({ ok: true, items: await save(items) });
    }
    if (b.action === 'told') {
      const ids = new Set(Array.isArray(b.ids) ? b.ids.map(String) : []);
      items.forEach(x => { if (ids.has(x.id)) x.told = x.date + ' ' + x.time; });
      await save(items);
      return res.status(200).json({ ok: true });
    }
    const it = items.find(x => x.id === String(b.id || ''));
    if (!it) return res.status(404).json({ ok: false, error: '見つかりません。もう消えているかもしれません', items });
    if (b.action === 'set') {
      const c = clean({ ...it, ...(b.patch || {}) });
      if (!c) return res.status(400).json({ ok: false, error: '日付か時間が読めません' });
      if (c.date !== it.date) it.day = Number(c.date.slice(8));
      Object.assign(it, c);
    } else if (b.action === 'done') {
      if (b.done && !it.doneAt) {
        it.doneAt = nowIso();
        if (it.rep) {
          const nx = { id: newId(), text: it.text, date: nextDate(it.date, it.rep, it.day), time: it.time, rep: it.rep, day: it.day, at: nowIso(), run: (it.run || 0) + 1 };
          it.nextId = nx.id; items.push(nx);
        }
      } else if (!b.done && it.doneAt) {
        delete it.doneAt;
        if (it.nextId) { items = items.filter(x => x.id !== it.nextId || x.doneAt); delete it.nextId; }
      }
    } else if (b.action === 'del') {
      items = items.filter(x => x !== it);
    } else return res.status(400).json({ ok: false, error: 'action' });
    return res.status(200).json({ ok: true, items: await save(items) });
  } catch (e) {
    return res.status(500).json({ ok: false, error: String((e && e.message) || e).slice(0, 200) });
  }
}
