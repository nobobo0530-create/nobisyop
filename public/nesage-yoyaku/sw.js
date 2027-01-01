// 値下げ予約アプリの通知だけを受け持つ Service Worker（2026-12-05）。
// Mac が予約を終えると、中身の無い知らせ（push）が届く。ここで最新の結果を読みに行き、通知にして出す。
// 画面のキャッシュはしない（いつも最新の画面を出すため）。
var KEY_URL = '/nesage-yoyaku/__k';
var CLAUDE = /^https:\/\/claude\.ai\/code\/session_[A-Za-z0-9]{10,60}$/;

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });

function readKey() {
  return caches.open('nesage-key').then(function (c) { return c.match(KEY_URL); })
    .then(function (r) { return r ? r.text() : ''; }).catch(function () { return ''; });
}

function yen(n) { return '¥' + Number(n || 0).toLocaleString('ja-JP'); }

// 結果の数え方は、この関数1つ（2026-12-13）。アプリの画面（index.html の tally）と一字一句同じ物を置く。ok＝できた点数、ng＝できなかった点数
function tally(r){ var res=r.results||[], k=r.kind, n=res.length, ok=res.filter(function(x){ return (k==='comment'||k==='del')?!!x.comment:k==='rnesage'?(r.conly?!!(x.ok&&x.comment):!!x.ok):(k==='rakuma'||k==='yahoo'||k==='ynew'||k==='mrelist'||k==='stop'||k==='ynesage')?!!x.ok:(x.after>0&&x.after<x.before); }).length; return {n:n,ok:ok,ng:k==='del'?0:n-ok}; }

function describe(r) {
  var res = r.results || [], T = tally(r);
  var dl = r.kind === 'del', c = r.kind === 'comment' || dl;
  if (r.kind === 'rakuma') { // ラクマへ出す予約（2026-12-07）
    var ok = res.filter(function (x) { return x.ok; }), ng = T.ng;
    if (!ok.length) return { title: 'ラクマ出品：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: 'ラクマに ' + ok.length + '点 出品しました', body: ok[0].title.slice(0, 24) + ' ' + yen(ok[0].after) + (ok.length > 1 ? ' ほか' : '') + (ng ? '（出せず ' + ng + '点）' : '') };
  }
  if (r.kind === 'mrelist') { // メルカリ出し直しの予約
    var mok = res.filter(function (x) { return x.ok; }), mng = T.ng;
    if (!mok.length) return { title: 'メルカリ出し直し：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: 'メルカリ：' + mok.length + '点 止めて下書きに入れました', body: mok[0].title.slice(0, 24) + ' ' + yen(mok[0].after) + (mok.length > 1 ? ' ほか' : '') + (mng ? '（入れられず ' + mng + '点）' : '') };
  }
  if (r.kind === 'ynew') { // ヤフオク新規出品の予約（2026-12-16）
    var nok = res.filter(function (x) { return x.ok; }), nng = T.ng;
    if (!nok.length) return { title: 'ヤフオク新規出品：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: 'ヤフオクに ' + nok.length + '点 新規出品しました', body: nok[0].title.slice(0, 24) + ' ' + yen(nok[0].price) + (nok.length > 1 ? ' ほか' : '') + (nng ? '（出せず ' + nng + '点）' : '') };
  }
  if (r.kind === 'ynesage') { // ヤフオク値下げの予約（2026-12-19）
    var dok = res.filter(function (x) { return x.ok; }), dng = T.ng;
    if (!dok.length) return { title: 'ヤフオク値下げ：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: (r.status === 'failed' ? 'ヤフオク値下げ：途中で止まりました（' + dok.length + '点は値下げ済み）' : 'ヤフオク値下げ完了 ' + dok.length + '点'), body: String(dok[0].title).slice(0, 24) + ' ' + yen(dok[0].before) + '→' + yen(dok[0].after) + (dok.length > 1 ? ' ほか' : '') + (dng ? '（できず ' + dng + '点）' : '') };
  }
  if (r.kind === 'yahoo') { // ヤフオク再出品の予約
    var yok = res.filter(function (x) { return x.ok; }), yng = T.ng;
    if (!yok.length) return { title: 'ヤフオク再出品：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: 'ヤフオクに ' + yok.length + '点 再出品しました', body: yok[0].title.slice(0, 24) + ' ' + yen(yok[0].after) + (yok.length > 1 ? ' ほか' : '') + (yng ? '（出せず ' + yng + '点）' : '') };
  }
  if (r.kind === 'stop') { // 二重売れ防止（出品を止める）の予約。2026-12-08 これが無くて「値下げ完了 0点」と出ていた
    var sok = res.filter(function (x) { return x.ok; }), sng = T.ng;
    if (!sok.length) return { title: '出品停止：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: '出品を ' + sok.length + '点 止めました', body: (r.note ? r.note.slice(0, 40) + '。' : '') + sok[0].title.slice(0, 24) + (sok.length > 1 ? ' ほか' : '') + (sng ? '（止められず ' + sng + '点）' : '') };
  }
  if (r.kind === 'rnesage') { // ラクマ値下げ・ラクマのコメント（2026-12-13。これが無くて、メルカリ用の「上位表示 0点・反映待ち N点」が出ていた）
    var rok = res.filter(function (x) { return r.conly ? (x.ok && x.comment) : x.ok; });
    if (!T.ok) return { title: (r.conly ? 'ラクマのコメント' : 'ラクマ値下げ') + '：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    var stopped = r.status === 'failed'; // 途中で止まった回は「完了」と言わない
    if (r.conly) return { title: stopped ? 'ラクマのコメント：途中で止まりました' : 'ラクマ コメント 完了 ' + T.ok + '点', body: T.ok + '点にコメントを書きました' + (T.ng ? '（書けず ' + T.ng + '点）' : '') };
    return { title: stopped ? 'ラクマ値下げ：途中で止まりました（' + T.ok + '点は値下げ済み）' : 'ラクマ値下げ完了 ' + T.ok + '点', body: String(rok[0].title).slice(0, 24) + ' ' + yen(rok[0].before) + '→' + yen(rok[0].after) + (T.ok > 1 ? ' ほか' : '') + (T.ng ? '（できず ' + T.ng + '点）' : '') };
  }
  if (r.status === 'failed') {
    return { title: '値下げ予約：うまくいきませんでした', body: (r.note || '').slice(0, 120) || '予約と結果を見てください' };
  }
  if (dl) return { title: '前のコメント消し 完了', body: T.ok + '点で消しました' };
  if (c) return { title: 'コメント 完了 ' + T.ok + '点', body: T.ok + '点にコメントを書きました' + (T.ng ? '（書けず ' + T.ng + '点）' : '') };
  var nd = T.ok; // 実際に下がった物だけ
  var nt = res.filter(function (x) { return x.top; }).length;
  var first = res.find(function (x) { return x.after > 0 && x.after < x.before; });
  return {
    title: '値下げ完了 ' + nd + '点・上位表示 ' + nt + '点',
    body: (nd > nt ? '反映待ち ' + (nd - nt) + '点。' : '') + (first ? first.title.slice(0, 24) + ' ' + yen(first.before) + '→' + yen(first.after) + (nd > 1 ? ' ほか' : '') : ''),
  };
}

self.addEventListener('push', function (e) {
  e.waitUntil(readKey().then(function (key) {
    if (!key) return { title: '予約が終わりました', body: 'アプリを開いて結果を見てください' };
    // Claude からの一言（許可待ち・終わった。2026-12-07）が2分以内なら、それを出す。無ければ予約の結果
    return fetch('/api/nesage?note=1', { headers: { 'x-nesage-key': key }, cache: 'no-store' })
      .then(function (r) { return r.json(); }).catch(function () { return {}; })
      .then(function (nj) {
        var nt = nj && nj.note;
        if (nt && nt.title && Date.now() - new Date(nt.at).getTime() < 2 * 60 * 1000) return { title: nt.title, body: nt.body || '', tag: nt.page === 'yaru' ? 'yaru-note' : 'claude-note', url: CLAUDE.test(nt.url || '') ? nt.url : '', page: nt.page === 'yaru' ? 'yaru' : '' };
        return fetch('/api/nesage', { headers: { 'x-nesage-key': key }, cache: 'no-store' })
          .then(function (r) { return r.json(); })
          .then(function (j) {
            var rs = (j.reservations || []).filter(function (r) { return (r.status === 'done' || r.status === 'failed') && r.finishedAt; })
              .sort(function (a, b) { return a.finishedAt < b.finishedAt ? 1 : -1; });
            if (!rs[0]) return { title: '予約が終わりました', body: 'アプリを開いて結果を見てください', tab: 'list' };
            var n = describe(rs[0]); n.tab = rs[0].kind === 'stop' ? 'st' : 'list'; return n;   // 押した時に開く画面（2026-12-10）
          });
      })
      .catch(function () { return { title: '予約が終わりました', body: 'アプリを開いて結果を見てください' }; });
  }).then(function (n) {
    return self.registration.showNotification(n.title, { body: n.body, icon: '/nesage-yoyaku/icon-180.png', badge: '/nesage-yoyaku/icon-180.png', tag: n.tag || 'nesage-result', renotify: true, data: { tab: n.tab || '', url: n.url || '', page: n.page || '' } });
  }));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var tab = (e.notification.data && e.notification.data.tab) || '';
  var url = (e.notification.data && e.notification.data.url) || '';
  if (e.notification.data && e.notification.data.page === 'yaru') { // 「やること」の時間の知らせ（2027-01-02）
    e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (cs) {
      for (var i = 0; i < cs.length; i++) {
        if (cs[i].url.indexOf('/nesage-yoyaku/') >= 0 && 'focus' in cs[i]) { cs[i].postMessage({ page: 'yaru' }); return cs[i].focus(); }
      }
      return self.clients.openWindow('/nesage-yoyaku/yaru/');
    }));
    return;
  }
  if (CLAUDE.test(url)) { // Claude からの通知：その会話を Claude のアプリで開く（2027-01-01 ユーザー「その通知押したら、そのページに飛ぶように」）
    // ここから claude.ai を直接開くと、このアプリの中の小さなブラウザで開いてログイン前になった（2027-01-01）。
    // だからアドレスを置いてこのアプリを開き、画面側（index.html の clShow）が claude://code/… で Claude のアプリを呼ぶ
    e.waitUntil(caches.open('nesage-key').then(function (c) { return c.put('/nesage-yoyaku/__claude', new Response(JSON.stringify({ url: url, at: Date.now() }))); }).catch(function () {})
      .then(function () { return self.clients.matchAll({ type: 'window', includeUncontrolled: true }); }).then(function (cs) {
        for (var i = 0; i < cs.length; i++) {
          if (cs[i].url.indexOf('/nesage-yoyaku/') >= 0 && 'focus' in cs[i]) { cs[i].postMessage({ claude: 1 }); return cs[i].focus(); }
        }
        return self.clients.openWindow('/nesage-yoyaku/');
      }));
    return;
  }
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (cs) {
    for (var i = 0; i < cs.length; i++) {
      if (cs[i].url.indexOf('/nesage-yoyaku/') >= 0 && 'focus' in cs[i]) { if (tab) cs[i].postMessage({ tab: tab }); return cs[i].focus(); }
    }
    return self.clients.openWindow('/nesage-yoyaku/' + (tab ? '#tab-' + tab : ''));
  }));
});
