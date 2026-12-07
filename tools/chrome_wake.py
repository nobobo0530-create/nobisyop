#!/usr/bin/env python3
"""Chrome の窓が1つも無い時に、空の窓を1つ開く（Chrome が閉じていれば開く）。読むだけ・出品などには触らない。

2026-12-07：ヤフオク再出品の途中で「Chrome とつながらなくなり」止まった。調べると Chrome は動いていたが窓が0枚で、
Claude の拡張機能が切れていた。窓を1つ開いたら数秒でつながり直した。見回りが、つながらない時にこれを1回動かす。

  python3 chrome_wake.py     → 「OK 窓 N 枚（開いた／もともとあった）」
"""
import subprocess
import time


def osa(script):
    r = subprocess.run(['osascript', '-e', script], capture_output=True, text=True, timeout=30)
    return (r.stdout or r.stderr).strip()


def main():
    running = osa('tell application "System Events" to (name of processes) contains "Google Chrome"') == 'true'
    if not running:
        subprocess.run(['open', '-g', '-a', 'Google Chrome'], timeout=30)
        time.sleep(6)
    n = osa('tell application "Google Chrome" to get (count of windows)')
    made = False
    if n == '0':
        osa('tell application "Google Chrome" to make new window')
        made = True
        time.sleep(6)
        n = osa('tell application "Google Chrome" to get (count of windows)')
    print('OK 窓 %s 枚（%s）。8秒ほど待ってから、ブラウザの操作をもう一度' % (n, 'Chrome を開いた' if not running else '窓を開いた' if made else 'もともとあった'))


if __name__ == '__main__':
    main()
