#!/usr/bin/env python3
"""値下げ予約アプリ（/nesage-yoyaku/）の予約を Mac から扱う。売上管理アプリのデータには触らない。

  python3 nesage_queue.py claim
      時間が来た「待ち」の予約があれば「実行中」にして JSON を1行出す（{"id":..,"count":..,"at":..}）。
      選んだ商品の予約なら "mode":"pick","items":[{"id","title","price"}] も付く。
      コメントだけの予約なら "kind":"comment" が付く（値下げはしない）。
      ラクマへ出す予約なら "kind":"rakuma" が付き、items は {"id","title","price","rprice"}（rprice＝ラクマの値段）。
      メルカリ再出品の予約なら "kind":"mrelist" が付き、items は {"id","title","price","ntitle","nprice"}（ntitle＝新しい題名、nprice＝新しい値段）。
      ラクマ値下げの予約なら {"kind":"rnesage","mode":"pick","items":[{"id":"<ラクマ32桁>","title","price","nprice"}]}（手順は scheduled-tasks/mercari-nesage-poll/rakuma_nesage.md）。
      ヤフオク値下げの予約なら {"kind":"ynesage","mode":"pick","items":[{"id":"<オークションID>","title","mode":"auction"|"buynow","price"(予約の時の値段：オークションは現在価格・定額は即決価格),"buy"(予約の時の即決価格。定額・なしは0),"nprice"(新しい値段),"nbuy"(新しい即決価格。定額・なしは0),"end","mid","mprice"}]}（手順は scheduled-tasks/mercari-nesage-poll/yahoo_nesage.md。2026-12-19）。
      出品停止の予約なら {"kind":"stop","mode":"pick","items":[{"id":"rakuma:<hash>","site","lid","title","price","url","mgmt"}]}（停止候補タブで押した物だけ。手順は scheduled-tasks/mercari-nesage-poll/stop.md）。
      ヤフオク再出品の予約なら {"kind":"yahoo","mode":"pick","items":[{"id","title","price","nprice","mode","nbuy"}],"ymd":"2026-12-13","hour":22}（nprice＝再出品の値段＝オークションの現在価格／定額の即決価格。nbuy＝オークションの即決価格、0＝なし。mode＝"auction"か"buynow"か""。終了日と時刻は全部同じ）。
      ヤフオク新規出品（メルカリの物をヤフオクへ）の予約なら {"kind":"ynew","mode":"pick","items":[{"id":"m…","title","price","mode","nprice","nbuy"}],"ymd":"2026-12-17","hour":22}（id＝メルカリの商品番号、price＝メルカリの今の値段。mode＝"auction"（オークション・即決なし。nprice＝開始価格）／"buynow"（定額。nprice＝即決価格）／"both"（オークション＋即決。nprice＝開始価格、nbuy＝即決価格）。終了日と時刻は全部同じ。手順は scheduled-tasks/mercari-nesage-poll/yahoo_new.md）。
      予約が無く、アプリで「ヤフオクの一覧を新しくする」が押されていれば YREFRESH（YREFRESH の時は、再出品の一覧と新規出品の一覧（ynitems）の両方を作り直す。再出品の一覧は python3 nesage_queue.py の代わりに POST {"action":"yitems","items":[{"id","title","price","end","thumb","mode","start","buy"}]} で送る）。
      予約が無く、アプリから「一覧を新しくする」が押されていれば REFRESH と出す。メルカリ下書きアプリに依頼があれば DRAFT。
      それも無く、メルカリのコメント・希望額を前に見てから1時間たっていれば CMCHECK（2026-12-15 試し。comments.md）。無ければ NONE。どちらでも「Mac が見に来た時刻」が記録される。
  python3 nesage_queue.py finish <予約id> <結果のJSONファイル>
      結果ファイル: {"status":"done"|"failed","note":"...","results":[{"title","before","after","comment":true,"top":false}]}
  python3 nesage_queue.py items <一覧のJSONファイル>
      Chrome で読んだ出品一覧を予約アプリへ送る（選んで値下げする時の候補になる）。
  python3 nesage_queue.py ynitems <一覧のJSONファイル>
      ヤフオク新規出品の候補（メルカリに出している物）を予約アプリへ送る。ファイル: [{"id":"m…","title","price"(メルカリの今の値段),"thumb"(画像URL),"mgmt"(管理番号),"cat"(短い分類)}]。前の一覧はまるごと置き換わる。
      YREFRESH の時は、これを先に送り、そのあとで再出品の一覧（yitems）を送る（yitems を送ると「一覧を新しくする」の依頼が消えて、アプリが読み直すため）。
  python3 nesage_queue.py show
      予約の一覧を見る（読むだけ）。
  python3 nesage_queue.py usage 5h=4@<resetsAt> week=31@<resetsAt> fable=38@<resetsAt>
      Claude の利用上限（get_usage の値）を値下げ&出品アプリの一番上に出す。
      50%・70%・90% を超えた時は iPhone へ通知もする（usage_alert.py。同じ枠では1段階1回だけ）。

合言葉は ~/Documents/nobushop_mail/nesage/key.txt（リポジトリには入れない）。
"""
import json, os, sys, urllib.request

API = 'https://nobisyop.vercel.app/api/nesage'
KEY = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/key.txt')).read().strip()


def call(method, body=None, qs=''):
    req = urllib.request.Request(API + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=40).read())
    except urllib.error.HTTPError as e:
        sys.exit('ERROR %s %s' % (e.code, e.read()[:200].decode('utf-8', 'replace')))
    except Exception as e:
        sys.exit('ERROR %s' % e)


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import site_gate  # noqa: E402  サイトの休み（読みすぎよけ 2027-01-01）

# 予約の種類 → 使うサイト。どれかが休み中なら、その予約は動かさずに「休み中」と返す
KIND_SITES = {'yahoo': ('yahoo',), 'ynesage': ('yahoo',), 'ynew': ('yahoo', 'mercari'), 'rakuma': ('rakuma', 'mercari'),
              'rnesage': ('rakuma',), 'mrelist': ('mercari',)}


def kind_hold(x):
    """この予約で使うサイトが休み中なら、その説明（ふつうの値下げ・コメント＝メルカリ。stop は出品を止めるだけで二重売れよけなので止めない）"""
    if x.get('kind') == 'stop':
        return ''
    for s in KIND_SITES.get(x.get('kind') or '', ('mercari',)):
        if site_gate.held(s):
            return site_gate.text(s)
    return ''


cmd = sys.argv[1] if len(sys.argv) > 1 else 'show'
if cmd == 'claim':
    # 予約してすぐ始められるように、予約が無い時は最大 WAIT 秒、15秒おきに「読むだけ」で見張る（書き込みは最初と、見つけた時だけ。Vercel の無料枠を超えないよう、これより短くしない）。
    # 見回りは10分おきに動くので、どの時間に予約しても、たいてい20秒以内に始まる。
    import time
    WAIT = int(os.environ.get('NESAGE_WAIT', '540'))
    # 「claim again」＝同じ見回りの中で、仕事が終わった後にもう一度待ち受ける（2026-12-07。仕事の直後に入った予約が、次の見回りまで待たされないように）。
    # 待つのは、この見回りの最初の claim から WAIT 秒まで（次の見回りと重ならない）。
    T0 = os.path.expanduser('~/Documents/nobushop_mail/nesage/run_start.txt')
    if len(sys.argv) > 2 and sys.argv[2] == 'again':
        try:
            t0 = float(open(T0).read().strip())
        except Exception:
            t0 = 0
        end = t0 + WAIT if time.time() - t0 < WAIT else time.time()
    else:
        end = time.time() + WAIT
        try:
            open(T0, 'w').write(str(time.time()))
        except Exception:
            pass
    def claim():
        """予約を受け取る。サイトが休み中の予約は、動かさずに failed で返してスマホへ知らせ、次を見る。休み中の一覧の作り直しは、無かったことにして待ち続ける"""
        for _ in range(5):
            g = call('POST', {'action': 'claim'})
            z = g.get('reservation')
            why = kind_hold(z) if z else ''
            if not why:
                break
            call('POST', {'action': 'finish', 'id': z['id'], 'status': 'failed', 'results': [],
                          'note': why + '。何もしていません。休みが明けたら、もう一度予約してください'})
            try:
                import nesage_push
                nesage_push.send_all()
            except (Exception, SystemExit):
                pass
        if site_gate.held('yahoo'):
            g['yrefresh'] = False
        if site_gate.held('mercari'):
            g['refresh'] = False
        return g
    r = claim()
    # 白抜きの見張りを、見回りのたびに起こしておく（2026-12-10。--stay で70分は自分で動き続ける。動いていれば鍵ですぐ終わる）
    try:
        import subprocess
        subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'whitebg', 'wb_watch.py'), '--stay'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
        # 「やること」アプリの時間の知らせ（2027-01-02）。同じく、動いていれば鍵ですぐ終わる
        subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'todo_watch.py')],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass

    def draft_waiting():
        # メルカリ下書きアプリ（/shitagaki/）の「待ち」も同じ見回りで見る（2026-12-06）。値下げの予約が先
        # 写真の白抜きの依頼（2026-12-07）は、Claude を通さずにここでそのまま片づけて、待ち受けを続ける
        try:
            q = urllib.request.Request('https://nobisyop.vercel.app/api/shitagaki?poll=1', headers={'x-nesage-key': KEY})
            g = json.loads(urllib.request.urlopen(q, timeout=30).read())
            # 2026-12-07：その場ではやらず、裏で早い見張り（wb_watch.py。3秒おき・アプリを使っている間だけ・1つだけ）を起こす。
            # Claude が値下げなどで手がふさがっている間も、白抜きは待たせない
            if g.get('wbWaiting') or g.get('wbHot'):
                import subprocess
                subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'whitebg', 'wb_watch.py')],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
            # 下書き作成アプリの「ChatGPT で白抜き」（2026-12-14 実験）は Claude が ChatGPT に頼むので、ここでは知らせるだけ。
            # スマホの画面で待っているので、下書きより先に出す
            if g.get('gptWaiting'):
                return 'GPTWB'
            # 2026-12-15〜 下書きは別の「下書きの見回り」（mercari-shitagaki-poll）が受け持つ。こちらは、20分以上待っている物がある時だけ（その見回りが止まっている時の控え）
            # 2026-12-16 下書きの見回り（mercari-shitagaki-poll）を作ったので、ここは20分以上待った依頼だけ（控え）
            DRAFT_HOLD = 20 * 60
            def old(j):
                t = j.get('pickAt') if j.get('pickState') == 'waiting' and j.get('status') != 'waiting' else j.get('createdAt')
                try:
                    from datetime import datetime
                    return time.time() - datetime.fromisoformat(str(t).replace('Z', '+00:00')).timestamp() > DRAFT_HOLD
                except Exception:
                    return True
            return 'DRAFT' if any((j.get('status') == 'waiting' or j.get('pickState') == 'waiting') and old(j) for j in g.get('jobs', [])) else False
        except Exception:
            return False
    while not r.get('reservation') and not r.get('running') and not r.get('refresh') and not r.get('yrefresh') and time.time() < end:
        dw = draft_waiting()
        if dw:
            print(dw); sys.exit(0)
        # メルカリのコメント・希望額を1時間ごとに読む（2026-12-15 試し。cm_offer.py・手順は comments.md）。
        # 出した時に「20分後にまたやり直す」印を付けておく（途中で止まっても、すぐ繰り返さない。終われば push が今の時刻にする）
        try:
            lc = os.path.expanduser('~/Documents/nobushop_mail/comment_offer/last_check.txt')
            last = float(open(lc).read().strip()) if os.path.exists(lc) else 0
            if time.time() - last >= 3600 and not site_gate.held('mercari'):
                os.makedirs(os.path.dirname(lc), exist_ok=True)
                open(lc, 'w').write(str(time.time() - 3600 + 20 * 60))
                print('CMCHECK'); sys.exit(0)
        except (OSError, ValueError):
            pass
        time.sleep(15)
        try:
            g = call('GET', None, '?poll=1')  # 待っている予約だけの軽い形（2026-12-09。丸ごとは1回約370KBで Vercel の転送量を使い切りかけた）
        except SystemExit:
            continue
        now = time.time()
        due = any(z.get('status') == 'waiting' and time.mktime(time.strptime(z['at'][:19], '%Y-%m-%dT%H:%M:%S')) - time.timezone <= now
                  for z in g.get('reservations', []))
        if due or (g.get('refreshWanted') and not site_gate.held('mercari')) or (g.get('yrefreshWanted') and not site_gate.held('yahoo')):
            r = claim()
    x = r.get('reservation')
    if x:
        out = {'id': x['id'], 'count': x['count'], 'at': x['at']}
        if 'comment' in x:
            out['comment'] = x['comment']  # 空文字＝コメントをつけない。{値段} を新しい値段（3桁区切り）に置き換える
        if x.get('kind') in ('comment', 'del', 'rakuma', 'yahoo', 'ynew', 'mrelist', 'stop', 'rnesage', 'ynesage'):
            out['kind'] = x['kind']  # comment＝値下げせずコメントだけ書く / del＝前のコメントを消すだけ / rakuma＝メルカリの出品をラクマへ出す（items に rprice）
        if x.get('items'):
            out['mode'] = 'pick'; out['items'] = x['items']
        if x.get('kind') == 'mrelist' and x.get('gpt'):
            out['gpt'] = True  # 1枚目の写真を ChatGPT で白抜きにする（実験。mrelist.md の 3a → gptphoto.md）
        if x.get('conly'):
            out['conly'] = True  # ラクマのコメントだけ（値段は変えない。rakuma_nesage.md の「コメントだけ」）
        if x.get('kind') in ('yahoo', 'ynew'):
            out['ymd'] = x.get('ymd'); out['hour'] = x.get('hour')
            print(json.dumps(out, ensure_ascii=False)); sys.exit(0)
        if x.get('kind') in ('rakuma', 'mrelist', 'stop', 'ynesage') or (x.get('kind') == 'rnesage' and not (x.get('delOld') and x.get('comment'))):  # stop＝停止候補タブで押された出品停止（stop.md）
            # ラクマへ出す予約は、コメントの見分け用の文は要らない
            print(json.dumps(out, ensure_ascii=False)); sys.exit(0)
        # 前に書いた自分のコメントを消す時の見分け用：保存してある候補の文（値下げ用・コメントだけ用）と既定の文
        try:
            t = call('GET', None, '?tpl=1').get('templates') or {}
            m = [s for k in ('nesage', 'comment') for s in (t.get(k) or []) if s and s.strip()]
        except SystemExit:
            m = []
        m.append('{値段}円までグッと大幅値下げしました！\n\n早い者勝ちのため後悔のないようご検討下さい😊')
        if x.get('comment'):
            m.append(x['comment'])
        out['old'] = list(dict.fromkeys(m))
        # 前のコメントを消すか（12/8 アプリで選べるように）。メルカリは未指定なら今までどおり消す。ラクマ（rnesage）は delOld=true の時だけここに来る
        out['replace'] = x.get('delOld') is not False
        print(json.dumps(out, ensure_ascii=False))
    elif r.get('running'):
        print('NONE（実行中の予約があります: %s）' % r['running']['id'])
    elif r.get('refresh'):
        print('REFRESH')
    elif r.get('yrefresh'):
        print('YREFRESH')
    else:
        print('NONE')
elif cmd == 'finish':
    rid, path = sys.argv[2], sys.argv[3]
    b = json.load(open(path))
    r = call('POST', {'action': 'finish', 'id': rid, 'status': b.get('status', 'done'), 'note': b.get('note', ''), 'results': b.get('results', [])})
    print('OK' if r.get('ok') else r)
    # 終わったらスマホ（ホーム画面の値下げ予約アプリ）へ通知（2026-12-05）。送れなくても予約の結果には影響しない
    if r.get('ok'):
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import nesage_push
            print(nesage_push.send_all())
        except Exception as e:
            print('通知は送れませんでした:', e)
elif cmd == 'usage':
    # Claude の利用上限をスマホのアプリへ送る（2026-12-16）。引数は 5h=4@2026-12-16T05:59:59Z week=31@... fable=38@...
    # （見回りが get_usage の percentUsed と resetsAt をそのまま入れる。アプリの一番上に出る）
    names = {'5h': '5-hour limit', 'week': 'Weekly · all models'}
    w = []
    for a in sys.argv[2:]:
        k, _, rest = a.partition('=')
        pct, _, reset = rest.partition('@')
        if not k or not pct:
            continue
        w.append({'label': names.get(k, 'Weekly · ' + k.capitalize()), 'pct': float(pct), 'resetsAt': reset})
    r = call('POST', {'action': 'usage', 'windows': w})
    print('OK', len(w)) if r.get('ok') else print(r)
    # 50%・70%・90% を超えたら iPhone へ通知（2026-12-30）。送れなくても見回りは続ける
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import nesage_push
        import usage_alert

        def send(title, body):
            call('POST', {'action': 'note', 'title': title, 'body': body})
            return nesage_push.send_all()
        t = usage_alert.check(w, send)
        if t:
            print('通知:', t)
    except (Exception, SystemExit) as e:
        print('使用量の通知は送れませんでした:', e)
elif cmd == 'ynitems':
    # ヤフオク新規出品の候補を送る。ファイル: [{"id":"m…","title","price","thumb","mgmt","cat"}]
    r = call('POST', {'action': 'ynitems', 'items': json.load(open(sys.argv[2]))})
    print('OK', r.get('n')) if r.get('ok') else print(r)
elif cmd == 'items':
    # 出品一覧を予約アプリへ送る。ファイル: [{"id","title","price","updated","created","thumb","tag"}]
    r = call('POST', {'action': 'items', 'items': json.load(open(sys.argv[2]))})
    print('OK', r.get('n')) if r.get('ok') else print(r)
else:
    r = call('GET')
    print('Mac が最後に見た時刻:', r.get('macSeenAt'))
    for x in r.get('reservations', []):
        print(x['id'], x['at'], x['count'], '点', x['status'], len(x.get('results') or []), x.get('note', ''))
