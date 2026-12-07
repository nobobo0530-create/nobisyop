#!/usr/bin/env python3
"""メルカリ出品用の写真の背景を、Mac の中だけで白にする（macOS の Vision。外へは送らない・追加料金なし）。
2026-12-07 ユーザー「写真を載せた後、背景を自動で白抜きできない？今のプランのままで」。

白くするのは「品物の全体が写っている写真」だけ。寄りの写真（タグ・裏地・手で持ったアップ）は、品物の一部まで
消えてしまうので、元のまま残す（12/7 の試しで、手元のアップは毛皮に穴が開き、タグのアップは裏地ごと消えた）。
  決め方：背景として消える所が 5% 未満 → もう白い／背景が無いので、そのまま
          残る品物が、写真の2辺以上の端にかかる → 寄りの写真なので、そのまま
          残る品物の幅・高さのどちらかが写真の 55% 未満 → タグなどの一部なので、そのまま
          それ以外 → 白くする

  python3 whitebg.py <フォルダ>        フォルダの 01.jpg… を白くする（元の写真は <フォルダ>/orig/ に残す）
  python3 whitebg.py <フォルダ> --dry  白くするかの判定だけ（書き換えない。見比べ用 whitebg_check.jpg を作る）
"""
import os, sys, glob, shutil, subprocess
from PIL import Image, ImageChops

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.expanduser('~/Documents/nobushop_mail/bin/whitebg')


def binary():
    src = os.path.join(HERE, 'whitebg.swift')
    if not os.path.exists(BIN) or os.path.getmtime(BIN) < os.path.getmtime(src):
        os.makedirs(os.path.dirname(BIN), exist_ok=True)
        r = subprocess.run(['swiftc', '-O', src, '-o', BIN], capture_output=True, text=True)
        if r.returncode:
            sys.exit('ERROR 白抜きの道具を作れませんでした：' + (r.stderr or '')[-200:])
    return BIN


def judge(orig, out):
    a = Image.open(orig).convert('RGB').resize((200, 200))
    b = Image.open(out).convert('RGB').resize((200, 200))
    d = ImageChops.difference(a, b).convert('L')
    wb = b.convert('L')
    px, wpx = d.load(), wb.load()
    R = [[px[x, y] > 30 and wpx[x, y] > 245 for x in range(200)] for y in range(200)]   # 白に変わった所＝消えた背景
    rem = sum(sum(r) for r in R) / 40000
    if rem < 0.05:
        return False, '背景がほとんど無い（%d%%）' % round(rem * 100)
    F = lambda x, y: not R[y][x]  # noqa: E731
    sides = 0
    for edge in ([(x, 0) for x in range(200)], [(x, 199) for x in range(200)], [(0, y) for y in range(200)], [(199, y) for y in range(200)]):
        if sum(1 for p in edge if F(*p)) / 200 > 0.15:
            sides += 1
    if sides >= 2:
        return False, '寄りの写真（品物が%d辺の端にかかる）' % sides
    xs = [x for y in range(200) for x in range(200) if F(x, y)]
    ys = [y for y in range(200) for x in range(200) if F(x, y)]
    w, h = (max(xs) - min(xs)) / 200, (max(ys) - min(ys)) / 200
    if w < 0.55 or h < 0.55:
        return False, '品物の一部だけ（幅%d%%・高さ%d%%）' % (round(w * 100), round(h * 100))
    return True, '白くする（背景%d%%）' % round(rem * 100)


def main():
    if len(sys.argv) < 2:
        print(__doc__); return
    d, dry = sys.argv[1], '--dry' in sys.argv
    fs = sorted(f for f in glob.glob(os.path.join(d, '*.jpg')) if not os.path.basename(f).startswith(('wb_', 'whitebg_')))
    if not fs:
        sys.exit('ERROR 写真がありません')
    exe = binary()
    od = os.path.join(d, 'orig'); os.makedirs(od, exist_ok=True)
    done, pairs = 0, []
    for f in fs:
        src = os.path.join(od, os.path.basename(f))
        if not os.path.exists(src):
            shutil.copy2(f, src)   # 元の写真はいつも orig/ から使う（2回動かしても重ねて削らない）
        tmp = os.path.join(d, 'wb_' + os.path.basename(f))
        r = subprocess.run([exe, src, tmp], capture_output=True, text=True, timeout=120)
        if not r.stdout.startswith('OK'):
            print('%s そのまま（主役が見つからない）' % os.path.basename(f)); continue
        ok, why = judge(src, tmp)
        print('%s %s' % (os.path.basename(f), why))
        pairs.append((src, tmp, ok))
        if ok and not dry:
            shutil.move(tmp, f); done += 1
        elif not dry:
            os.remove(tmp)
    if dry:
        th = 260
        sh = Image.new('RGB', (2 * th + 6, len(pairs) * (th + 6)), (200, 200, 200))
        for i, (a, b, ok) in enumerate(pairs):
            A = Image.open(a).convert('RGB'); A.thumbnail((th, th)); B = Image.open(b).convert('RGB'); B.thumbnail((th, th))
            sh.paste(A, (0, i * (th + 6))); sh.paste(B if ok else A, (th + 6, i * (th + 6)))
            os.remove(b)
        sh.save(os.path.join(d, 'whitebg_check.jpg'), quality=80)
        print('見比べ用：' + os.path.join(d, 'whitebg_check.jpg'))
    else:
        print('白くした写真 %d枚 / %d枚（元の写真は orig/ に残しました）' % (done, len(fs)))


if __name__ == '__main__':
    main()
