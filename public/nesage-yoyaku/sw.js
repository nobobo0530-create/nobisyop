// 値下げ予約アプリの通知だけを受け持つ Service Worker（2026-12-05）。
// Mac が予約を終えると、中身の無い知らせ（push）が届く。ここで最新の結果を読みに行き、通知にして出す。
// 画面のキャッシュはしない（いつも最新の画面を出すため）。
var KEY_URL = '/nesage-yoyaku/__k';

self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });

function readKey() {
  return caches.open('nesage-key').then(function (c) { return c.match(KEY_URL); })
    .then(function (r) { return r ? r.text() : ''; }).catch(function () { return ''; });
}

function yen(n) { return '¥' + Number(n || 0).toLocaleString('ja-JP'); }

function describe(r) {
  var res = r.results || [];
  var dl = r.kind === 'del', c = r.kind === 'comment' || dl || !!r.conly; // conly＝ラクマのコメントだけ
  if (r.kind === 'rakuma') { // ラクマへ出す予約（2026-12-07）
    var ok = res.filter(function (x) { return x.ok; }), ng = res.length - ok.length;
    if (!ok.length) return { title: 'ラクマ出品：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: 'ラクマに ' + ok.length + '点 出品しました', body: ok[0].title.slice(0, 24) + ' ' + yen(ok[0].after) + (ok.length > 1 ? ' ほか' : '') + (ng ? '（出せず ' + ng + '点）' : '') };
  }
  if (r.kind === 'mrelist') { // メルカリ再出品の予約
    var mok = res.filter(function (x) { return x.ok; }), mng = res.length - mok.length;
    if (!mok.length) return { title: 'メルカリ出し直し：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: 'メルカリ：' + mok.length + '点 止めて下書きに入れました', body: mok[0].title.slice(0, 24) + ' ' + yen(mok[0].after) + (mok.length > 1 ? ' ほか' : '') + (mng ? '（入れられず ' + mng + '点）' : '') };
  }
  if (r.kind === 'yahoo') { // ヤフオク再出品の予約
    var yok = res.filter(function (x) { return x.ok; }), yng = res.length - yok.length;
    if (!yok.length) return { title: 'ヤフオク再出品：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: 'ヤフオクに ' + yok.length + '点 再出品しました', body: yok[0].title.slice(0, 24) + ' ' + yen(yok[0].after) + (yok.length > 1 ? ' ほか' : '') + (yng ? '（出せず ' + yng + '点）' : '') };
  }
  if (r.kind === 'stop') { // 二重売れ防止（出品を止める）の予約。2026-12-08 これが無くて「値下げ完了 0点」と出ていた
    var sok = res.filter(function (x) { return x.ok; }), sng = res.length - sok.length;
    if (!sok.length) return { title: '出品停止：うまくいきませんでした', body: ((res[0] && res[0].why) || r.note || '予約と結果を見てください').slice(0, 120) };
    return { title: '出品を ' + sok.length + '点 止めました', body: (r.note ? r.note.slice(0, 40) + '。' : '') + sok[0].title.slice(0, 24) + (sok.length > 1 ? ' ほか' : '') + (sng ? '（止められず ' + sng + '点）' : '') };
  }
  if (r.status === 'failed') {
    return { title: '値下げ予約：うまくいきませんでした', body: (r.note || '').slice(0, 120) || '予約と結果を見てください' };
  }
  var nc = res.filter(function (x) { return x.comment; }).length;
  if (dl) return { title: '前のコメント消し 完了', body: nc + '点で消しました' };
  if (c) return { title: 'コメント 完了 ' + nc + '点', body: nc + '点にコメントを書きました' + (nc < res.length ? '（書けず ' + (res.length - nc) + '点）' : '') };
  var nd = res.filter(function (x) { return x.after > 0 && x.after < x.before; }).length;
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
        if (nt && nt.title && Date.now() - new Date(nt.at).getTime() < 2 * 60 * 1000) return { title: nt.title, body: nt.body || '', tag: 'claude-note' };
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
    return self.registration.showNotification(n.title, { body: n.body, icon: '/nesage-yoyaku/icon-180.png', badge: '/nesage-yoyaku/icon-180.png', tag: n.tag || 'nesage-result', renotify: true, data: { tab: n.tab || '' } });
  }));
});

self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var tab = (e.notification.data && e.notification.data.tab) || '';
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (cs) {
    for (var i = 0; i < cs.length; i++) {
      if (cs[i].url.indexOf('/nesage-yoyaku/') >= 0 && 'focus' in cs[i]) { if (tab) cs[i].postMessage({ tab: tab }); return cs[i].focus(); }
    }
    return self.clients.openWindow('/nesage-yoyaku/' + (tab ? '#tab-' + tab : ''));
  }));
});
