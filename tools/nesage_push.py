#!/usr/bin/env python3
"""値下げ予約アプリ（ホーム画面）へスマホの通知を送る（2026-12-05）。
中身の無い知らせ（Web Push・本文なし）を送るだけ。受けたアプリ（public/nesage-yoyaku/sw.js）が最新の結果を読みに行き、通知にして出す。
メールは使わない（ユーザー「他のメールとか入らないから、このアプリだけ通知知りたい」）。

  python3 nesage_push.py          … 登録されている宛先のうち、最後に開いたアプリ1つへ送る（nesage_queue.py finish の後に自動で呼ばれる）

鍵：~/Documents/nobushop_mail/nesage/vapid.pem（リポジトリには入れない）。署名は macOS の openssl を使う（追加の部品は要らない）。
"""
import base64, json, os, subprocess, sys, time, urllib.parse, urllib.request

PEM = os.path.expanduser('~/Documents/nobushop_mail/nesage/vapid.pem')
PUB = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/vapid_public.txt')).read().strip()
API = 'https://nobisyop.vercel.app/api/nesage'
KEY = open(os.path.expanduser('~/Documents/nobushop_mail/nesage/key.txt')).read().strip()


def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def der_to_raw(der):
    # ECDSA の DER 署名 (SEQUENCE{INTEGER r, INTEGER s}) → r||s（各32バイト）
    i = 2 if der[1] < 0x80 else 2 + (der[1] & 0x7f)
    out = b''
    for _ in range(2):
        assert der[i] == 0x02
        n = der[i + 1]
        v = der[i + 2:i + 2 + n].lstrip(b'\x00')
        out += v.rjust(32, b'\x00')
        i += 2 + n
    return out


def vapid_jwt(aud):
    h = b64u(json.dumps({'typ': 'JWT', 'alg': 'ES256'}, separators=(',', ':')).encode())
    c = b64u(json.dumps({'aud': aud, 'exp': int(time.time()) + 12 * 3600, 'sub': 'https://nobisyop.vercel.app'}, separators=(',', ':')).encode())
    msg = (h + '.' + c).encode()
    der = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', PEM], input=msg, capture_output=True, check=True).stdout
    return h + '.' + c + '.' + b64u(der_to_raw(der))


def api(method, body=None, qs='', base=None):
    req = urllib.request.Request((base or API) + qs, method=method, headers={'Content-Type': 'application/json', 'x-nesage-key': KEY},
                                 data=json.dumps(body).encode() if body is not None else None)
    return json.loads(urllib.request.urlopen(req, timeout=30).read())


def send_all(base=None):
    """base を渡すと、そのアプリの宛先へ送る（メルカリ下書きアプリは https://nobisyop.vercel.app/api/shitagaki）"""
    subs = api('GET', qs='?push=1', base=base).get('subs') or []
    if not subs:
        return '通知の宛先なし（アプリで「終わったら通知」をまだ押していない）'
    sent, gone = 0, 0
    for s in subs:
        ep = s['endpoint']
        u = urllib.parse.urlparse(ep)
        aud = f'{u.scheme}://{u.netloc}'
        req = urllib.request.Request(ep, method='POST', data=b'', headers={
            'Authorization': f'vapid t={vapid_jwt(aud)}, k={PUB}', 'TTL': '86400', 'Urgency': 'high', 'Content-Length': '0'})
        try:
            urllib.request.urlopen(req, timeout=20)
            sent += 1
            # 1か所に届いたらおしまい。ホーム画面に新旧2つのアイコンがあり、両方に送ると同じ通知が2回出る
            # （2026-12-09 ユーザー「通知一回にして」。アイコンはどちらも消さない決まり）。宛先は最後に開いたアプリが先頭
            break
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):   # もう使われていない宛先（アプリを消した等）は外す
                api('POST', {'action': 'pushDel', 'endpoint': ep}, base=base); gone += 1
            else:
                print('通知を送れず', e.code, e.read()[:200].decode('utf-8', 'replace'))
        except Exception as e:
            print('通知を送れず', e)
    return f'通知を送った {sent} 件' + (f'（古い宛先を {gone} 件外した）' if gone else '')


if __name__ == '__main__':
    print(send_all())
