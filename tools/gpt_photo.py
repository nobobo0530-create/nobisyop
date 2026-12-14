#!/usr/bin/env python3
"""ChatGPT に白抜きを頼んだ写真を、Chrome から Mac へ受け取る道具（実験用。2026-12-14）。

使い方：
  gpt_photo.py recv <保存先.jpg>   この Mac の中だけの受け取り口を開く（15分で自分で閉じる）
  gpt_photo.py js                  ChatGPT の画面で動かす JavaScript を出す
                                   （最後に出来た絵を JPEG にして、受け取り口へ渡す）
  gpt_photo.py prompt              ChatGPT に書く頼み文を出す
  gpt_photo.py match <元.jpg> <出来た.jpg> <保存先.jpg>   商品の色と明るさを元の写真に合わせる
  gpt_photo.py check <元.jpg> <出来た.jpg> <見比べ.jpg>   2枚を横に並べた見比べ用の絵を作る

写真は Claude を通らずに Mac へ渡る（タブが 127.0.0.1 へ自分で移る）。
"""
import base64
import os
import subprocess
import sys
import time
import urllib.request

PORT = 38919
D = os.path.expanduser('~/Documents/nobushop_mail/gpt_photo/')

PROMPT = """添付の写真は、フリマに出品する実物の商品です。商品そのものは一切変えずに、背景だけを真っ白（#FFFFFF）にした画像を作ってください。

・商品の形、色、柄、ボタン、ベルト、金具、タグの文字、しわ、汚れ、傷は、写真のまま残してください。きれいに直したり、描き足したり、消したりしないでください。
・床、コード、家具など、商品以外の物はすべて消してください。
・商品の下に、ごく薄い自然な影を付けてください。
・商品の色と明るさは、元の写真と同じにしてください（明るくしたり、鮮やかにしたりしない）。
・正方形（1:1）にしてください。商品の向き・置き方・大きさは、元の写真とほぼ同じにしてください。
・元の写真で画面の外に切れている部分は、描き足さず、切れたままにしてください。
・文字、ロゴ、透かし、飾りは足さないでください。"""

PAGE = b"""<!doctype html><meta charset="utf-8"><title>nobushop photo receiver</title><body>...
<script>
var d=location.hash.slice(1);
fetch('/save',{method:'POST',body:d}).then(function(r){return r.text();}).then(function(t){document.body.textContent=t;},function(e){document.body.textContent='NG '+e;});
</script>"""

JS = r"""(async()=>{
  const all=[...document.querySelectorAll('main img')].filter(i=>i.naturalWidth>=500&&i.naturalHeight>=500);
  const mine=all.filter(i=>!i.closest('[data-message-author-role="user"]'));
  if(!mine.length) return {error:'NOIMG',all:all.length};
  const im=mine[mine.length-1];
  let blob;
  try{ const r=await fetch(im.src,{credentials:'include'}); if(!r.ok) return {error:'HTTP '+r.status}; blob=await r.blob(); }
  catch(e){ return {error:'FETCH '+String(e).slice(0,80)}; }
  const bmp=await createImageBitmap(blob);
  const k=Math.min(1,1600/Math.max(bmp.width,bmp.height));
  const c=document.createElement('canvas'); c.width=Math.round(bmp.width*k); c.height=Math.round(bmp.height*k);
  const g=c.getContext('2d'); g.fillStyle='#fff'; g.fillRect(0,0,c.width,c.height); g.drawImage(bmp,0,0,c.width,c.height);
  let q=0.92,u=c.toDataURL('image/jpeg',q);
  while(u.length>1800000&&q>0.5){ q-=0.08; u=c.toDataURL('image/jpeg',q); }
  if(u.length>1800000) return {error:'BIG',len:u.length};
  setTimeout(()=>{ location.href='http://127.0.0.1:__PORT__/r#'+u; },400);
  return {ok:1,w:c.width,h:c.height,len:u.length,n:mine.length,note:'受け取り口へ移ります'};
})()""".replace('__PORT__', str(PORT))


def serve(out):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    state = {'last': time.time(), 'done': False}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype='text/plain; charset=utf-8'):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.split('?')[0] == '/r':
                self._send(200, PAGE, 'text/html; charset=utf-8')
            else:
                self._send(404, b'not found')

        def do_POST(self):
            if self.path != '/save':
                return self._send(404, b'not found')
            try:
                n = int(self.headers.get('Content-Length') or 0)
                if not (1000 < n <= 2_500_000):
                    return self._send(413, b'NG size')
                s = self.rfile.read(n).decode('ascii', 'replace')
                head = 'data:image/jpeg;base64,'
                if not s.startswith(head):
                    return self._send(400, 'NG 写真ではありません'.encode())
                raw = base64.b64decode(s[len(head):])
                if raw[:3] != b'\xff\xd8\xff':
                    return self._send(400, 'NG JPEG ではありません'.encode())
                os.makedirs(os.path.dirname(out), exist_ok=True)
                with open(out, 'wb') as f:
                    f.write(raw)
                state['done'] = True
                self._send(200, ('受け取りました：%d KB' % (len(raw) // 1024)).encode())
            except Exception as e:  # noqa: BLE001
                self._send(400, ('NG %s' % e).encode())

    srv = HTTPServer(('127.0.0.1', PORT), H)
    srv.timeout = 5
    while time.time() - state['last'] < 900 and not state['done']:
        srv.handle_request()


def alive():
    try:
        urllib.request.urlopen('http://127.0.0.1:%d/r' % PORT, timeout=3).read()
        return True
    except Exception:  # noqa: BLE001
        return False


def cmd_recv(out):
    out = os.path.abspath(os.path.expanduser(out))
    if not out.startswith(D) or not out.endswith('.jpg'):
        sys.exit('ERROR 保存先は %s の中の .jpg にしてください' % D)
    if os.path.exists(out):
        os.remove(out)
    if alive():
        sys.exit('ERROR 受け取り口がもう開いています（前の受け取りが終わるのを待つ。15分で自分で閉じます）')
    subprocess.Popen([sys.executable, os.path.abspath(__file__), '_serve', out], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(20):
        time.sleep(0.3)
        if alive():
            print('OK 受け取り口を開きました（15分で自分で閉じます）→ %s' % out)
            return
    sys.exit('ERROR 受け取り口を開けませんでした')


def _coat(im, smin=90):
    """商品の所だけの印と、その平均の色。白い背景・薄い影は入れない（色の付いた所か、暗い所を商品と見る）"""
    from PIL import ImageChops, ImageStat
    h, sat, v = im.convert('HSV').split()
    col = ImageChops.multiply(sat.point(lambda x: 255 if x > smin else 0), v.point(lambda x: 255 if x < 240 else 0))
    m = ImageChops.lighter(col, v.point(lambda x: 255 if x < 110 else 0))
    return m, ImageStat.Stat(im, m).mean, ImageStat.Stat(m).mean[0] / 255


def _white_ref(orig, tmpdir):
    """元の写真の背景を Mac の中で白くした物（商品の色を測るため。床の色を商品と数えない）。作れなければ元のまま"""
    exe = os.path.expanduser('~/Documents/nobushop_mail/bin/whitebg')
    out = os.path.join(tmpdir, 'ref_white.jpg')
    try:
        r = subprocess.run([exe, orig, out], capture_output=True, text=True, timeout=120)
        if r.stdout.startswith('OK') and os.path.exists(out):
            return out, True
    except Exception:  # noqa: BLE001
        pass
    return orig, False


def cmd_match(orig, got, out):
    """ChatGPT の絵の、商品の色と明るさを、元の写真の平均に合わせる（白い背景と影はそのまま）。
    続けて、元の写真と並べた見比べ用の絵（<保存先>_cmp.jpg）を作る。"""
    import tempfile
    from PIL import Image
    ref, wb = _white_ref(orig, tempfile.mkdtemp())
    a = Image.open(ref).convert('RGB')
    b = Image.open(got).convert('RGB')
    smin = 45 if wb else 90   # 背景を外せた時は、ベージュなど薄い色の商品も測る
    _, ma, fa = _coat(a.resize((400, 400)), smin)
    _, mb, fb = _coat(b.resize((400, 400)), smin)
    note = ''
    if fa < 0.08 or fb < 0.08:
        res, note = b, '商品の色が見分けられないので、色は合わせていません（白っぽい商品など）'
    else:
        import math
        raw = [ma[i] / max(mb[i], 1) for i in range(3)]
        # 明るさの曲がり（ガンマ）で合わせる：白は白、黒は黒のまま、中間だけ動く（商品の中の白い柄をくすませない）
        g = [max(0.7, min(1.5, math.log(max(ma[i], 2) / 255) / math.log(max(min(mb[i], 250), 2) / 255))) for i in range(3)]
        r, gg, bb = b.split()
        fixed = Image.merge('RGB', [c.point(lambda x, k=k: min(255, int(255 * (x / 255) ** k + 0.5))) for c, k in zip((r, gg, bb), g)])
        # 白い所と薄い影は変えない：色の濃さ・暗さで混ぜ具合を決める（さかい目はなめらかに）
        from PIL import ImageChops
        hh, sat, v = b.convert('HSV').split()
        w = ImageChops.lighter(sat.point(lambda x: 0 if x < 25 else (255 if x > 70 else int((x - 25) * 255 / 45))),
                               v.point(lambda x: 255 if x < 90 else (0 if x > 150 else int((150 - x) * 255 / 60))))
        res = Image.composite(fixed, b, w)
        _, mr, _ = _coat(res.resize((400, 400)), smin)
        note = '商品の色：元 %s / ChatGPT %s / 合わせた後 %s（明るさの曲がり %s%s）' % (
            [round(x) for x in ma], [round(x) for x in mb], [round(x) for x in mr], [round(x, 2) for x in g],
            '' if wb else '。元の写真の背景を外せなかったので、背景の色も混ざった目安です')
        if any(abs(x - 1) > 0.3 for x in raw):
            note += '\nWARN 色が元の写真と大きく違います（3割以上）。見比べをよく見てください'
    res.save(out, 'JPEG', quality=93)
    cmp_path = out[:-4] + '_cmp.jpg'
    c = Image.new('RGB', (1600, 800), 'white')
    c.paste(Image.open(orig).convert('RGB').resize((800, 800)), (0, 0))
    c.paste(res.resize((800, 800)), (800, 0))
    c.save(cmp_path, 'JPEG', quality=88)
    print('OK %s\n%s\n見比べ（左が元・右が出来た絵）：%s' % (out, note, cmp_path))


def cmd_check(a, b, out):
    """元と出来た絵を、同じ高さで横に並べる（sips だけで作る）。"""
    import tempfile
    t = tempfile.mkdtemp()
    pa, pb = t + '/a.jpg', t + '/b.jpg'
    for src, dst in ((a, pa), (b, pb)):
        subprocess.run(['sips', '-s', 'format', 'jpeg', '-Z', '1000', src, '--out', dst], check=True, capture_output=True)
        subprocess.run(['sips', '-p', '1000', '1000', '--padColor', 'FFFFFF', dst], check=True, capture_output=True)
    # 横に並べる：左の絵を 2000x1000 に広げ、右へずらした絵を重ねる代わりに、2枚を別々に返す
    print(pa)
    print(pb)


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['recv'] and len(a) == 2:
        cmd_recv(a[1])
    elif a[:1] == ['_serve'] and len(a) == 2:
        serve(a[1])
    elif a[:1] == ['js']:
        print(JS)
    elif a[:1] == ['prompt']:
        print(PROMPT)
    elif a[:1] == ['match'] and len(a) == 4:
        cmd_match(a[1], a[2], a[3])
    elif a[:1] == ['check'] and len(a) == 4:
        cmd_check(a[1], a[2], a[3])
    else:
        sys.exit(__doc__)
