# launcher を起こす子の信号のブロックの外し方: tty の側の順と回帰の試験 設計（#321）

- 作成: 2026-12-16、Claude Opus 5.5（`claude-opus-5-5`）
- jj1xgo が 2026-12-16 に方式（下の「方式の検討」の A）を AskUserQuestion で選び、同日この設計を承認した（まとめての承認。個々の「計画者の判断」は Claude Opus 5.5 が足したもの）。
- 「計画者の判断」と書いた項は Claude Opus 5.5 が決めたもので、承認者が直せる。

## 目的と理由

PR #320（#305 の 2 つ目）で、試験のプロセスが HUP・INT・TERM をブロックしていても信号の試験が通るよう、launcher を起こす子で `unblock_signals()` を呼ぶようにした。その PR 後のレビューで残った Minor 2 件（#321）を片付ける。

1. tty の側の `preexec()` は、ブロックを外してから `setsid()` するので、その短い間に親のプロセスグループへ届いた信号を子が受けうる（Sol M1）。
2. ブロックした親から起こした子の信号のブロックが外れていることを確かめる試験が無く、`unblock_signals` を外しても、普段の環境と CI（どちらもブロックしていない）では気づけない（Claude M1）。

訂正（2026-12-16、実装後の確かめ）: 上の 1 の「窓」は、順を変えても閉じない。`setsid()` の前に親のプロセスグループへ届いた信号は、ブロック中なら保留になり、外したときに届くので、子が受ける信号は新旧の順で同じ（使い捨ての形で確かめた）。順の入れ替えは残し、理由は docstring に事実のとおり書いた。

2026-12-16 にホスト（Python 3、bash）で確かめた: HUP・INT・TERM をブロックした親から bash を起こすと、bash の子の `/proc/self/status` の `SigBlk` は `0x4003` のまま受け継がれ、子の `preexec` で外すと 0 になる。パイプの側も tty の側も同じで、tty の側で `setsid()` と `TIOCSCTTY` の後に外しても 0 になる。

## ゴール

- `tests/test_launch_preflight.py` と `tests/test_c3c_launch.py` の tty の側の `preexec()` で、ブロックを外すのが `setsid()` と `TIOCSCTTY` の後になる。
- HUP・INT・TERM をブロックした親から、tty あり・なしの両方で launcher を起こし、launcher の子（偽の podman）の `SigBlk` が 0 であることを確かめる試験が、上の 2 つのファイルに 1 つずつある。`unblock_signals` を外すと落ちる。

## ゴールでないもの

- 将来、別の場所に launcher を起こす箇所を足して `unblock_signals` を付け忘れたときに気づく仕組み（下の B を採らなかったため）。
- `tests/test_c3c_launch.py` の、`run_launcher` を通らない起動（信号で切断を見る試験の `subprocess.Popen`）を新しい試験で覆うこと。
- c3c 本体の変更。

## 方式の検討

- **A（採用）: 試験の中だけブロックする。** 2 つの偽の podman に、呼ばれた時点の `SigBlk` の記録（`sigblk`）を、今の `SigIgn` の記録（#301）と同じ形で足す。新しい試験は、自分の中だけ HUP・INT・TERM をブロックし（`addCleanup` で元の集合に戻す）、tty あり・なしの両方で `run_launcher` を通して launcher を起こし、どの podman の呼び出しも `sigblk == 0` であることを見る。ほかの試験に影響しない。
- **B（不採用）: 試験の全体をブロックして回す。** モジュールを読み込むときにブロックし、すべての呼び出しで `sigblk == 0` を見る。付け忘れも拾えるが、試験の実行中は Ctrl-C（INT）が効かず、ほかの試験の前提がすべて変わる。

## 決めたこと

- 順: tty の側の `preexec()` は `os.setsid()`、`fcntl.ioctl(slave, termios.TIOCSCTTY, 0)`、`unblock_signals()` の順にする。tty でない側（`start_new_session=True, preexec_fn=unblock_signals`）は、CPython が `preexec_fn` より先に `setsid()` を呼ぶので変えない。
- 見る値（計画者の判断）: HUP・INT・TERM の 3 つのビットだけでなく、`SigBlk` 全体が 0 であることを見る（Issue の完了の条件どおり。上の確かめで、外したときは 0 になった）。
- 試験が空振りしないこと（計画者の判断）: 記録が 1 件以上あり、どの記録にも `sigblk` があることも見る。
- 起こし方（計画者の判断。細部は計画で決める）: podman を少なくとも 1 回呼ぶ、既存の試験が使う普通の起動の形を使う。

## 確かめ方

- 新しい試験が通る。
- 変異: tty の側と tty でない側のそれぞれで `unblock_signals` を外すと、新しい試験の対応する subTest が落ちる（2 つのファイルとも）。
- `./lint.sh` と `./test-build.sh --launcher-only`。
