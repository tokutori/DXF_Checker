# DXF Checker

2つの DXF が「真に等しい」かを判定するアプリである。バイト列の一致だけでなく、
実体順序・ハンドル・数値表記などの見かけの差を除いた幾何としての一致まで、
段階的に判定する。

- 言語: Python 3.13（外部依存なし）
- 対象: ASCII DXF のみ。バイナリ DXF は検出してエラー表示する。
- GUI（Tkinter）と CLI の両方を持つ。

## 起動

GUI:

```sh
cd /Users/r.y./Desktop/Rintaro/Birdman/DXF_Checker
~/.local/bin/python3.13 -m dxf_checker.gui
```

CLI:

```sh
cd /Users/r.y./Desktop/Rintaro/Birdman/DXF_Checker
~/.local/bin/python3.13 -m dxf_checker A.dxf B.dxf [--tol 0.001] [--ignore-layer] [--ignore-text] [--ignore-attrs] [--json]
```

終了コードは 0 = 等しい、1 = 等しくない、2 = エラーである。

## 判定レベル

| レベル | 意味 |
|---|---|
| 0 | バイト列が完全一致する |
| 1 | 正規化一致。ヘッダ、ハンドル、実体順序、空白・改行、数値表記（`1.0` と `1.00`）の差を無視し、実体の多重集合として一致する。座標は許容差以内で一致すればよい |
| 2 | 幾何等価。レベル1に加え、ポリラインの始点回転・向き反転、LINE の端点入替、ARC・ELLIPSE・SPLINE の等価表現（角度の 360° 周期、長軸符号、向き反転）を同一視する |
| — | 等しくない。差分（片方にしか無い実体、最大偏差）を報告する |

オプション:

- `--tol`: 座標の許容差（DXF 単位、通常 mm）。既定 0.001。角度の許容差は度として同じ値を用いる。
- `--ignore-layer`: レイヤ名を無視する。
- `--ignore-text`: TEXT / MTEXT を比較から除く。
- `--ignore-attrs`: 色、線種、線種尺度、線の太さ、可視性、文字スタイル等の属性を無視し、幾何のみで比較する。既定では属性も比較対象である。

`$INSUNITS` が異なる場合は警告する。単位換算は行わない。

## 対応実体と制限

幾何として解釈する実体は LINE、LWPOLYLINE、POLYLINE（VERTEX 群を含む）、
CIRCLE、ARC、ELLIPSE、SPLINE（制御点・フィット点・ノット・重み・接線）、
POINT、TEXT、MTEXT、INSERT である。その他の実体（HATCH、DIMENSION 等）は
生のグループコード列を正規化して比較する。

制限は次のとおりである。

- INSERT はブロック名・挿入点・尺度・回転のみを比較し、展開しない。
  ただしユーザー定義ブロックの定義実体は別途比較するため、定義側の差は検出する。
- TABLES 節（レイヤ定義、線種定義等）と OBJECTS 節は比較対象外である。
  実体側に現れる属性（色番号など）は比較するが、レイヤ定義側の色の差は検出しない。
- ハンドル（コード5）、所有者参照、サブクラス名、拡張データ（XDATA）は無視する。
- MTEXT の書式コードは文字列としてそのまま比較する。
- ポリフェースメッシュ・ポリゴンメッシュの POLYLINE は生比較に回す。
- 文字コードは UTF-8、次いで Shift_JIS（cp932）の順に試行する。

## 差分報告

判定結果に加え、実体数（種類別・レイヤ別）、対応付いた実体数と最大偏差、
片方にしか無い実体の一覧（種類・レイヤ・代表座標）を表示する。

## テスト

```sh
cd /Users/r.y./Desktop/Rintaro/Birdman/DXF_Checker
~/.local/bin/python3.13 -m unittest discover -s tests
```

合成 DXF ペアによる単体テストである。完全一致、実体順序入替、数値表記差、
ポリライン始点回転・反転（bulge を含む）、許容差の境界、レイヤ名差、
実体追加、SPLINE 反転、TEXT、属性差、ヘッダ差のみ、ブロック定義差、
バイナリ DXF 検出などを検証する。
