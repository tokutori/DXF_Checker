# DXF Checker

2つの DXF が「真に等しい」かを判定するアプリである。バイト列の一致だけでなく、
実体順序・ハンドル・数値表記などの見かけの差を除いた幾何としての一致まで、
段階的に判定する。

- 言語: Python 3.13（アプリ本体は外部依存なし。配布ビルドのみ PyInstaller を用いる）
- 対象: ASCII DXF のみ。バイナリ DXF は検出してエラー表示する。
- GUI（Tkinter）と CLI の両方を持つ。

## ウェブ版

GitHub Pages 版は <https://tokutori.github.io/DXF_Checker/> で公開する。
ブラウザで DXF A／DXF B を選択すると、プレビューと等価判定を行える。
判定とプレビューは Pyodide（WebAssembly 版 Python）により既存の Python
コードをブラウザ内で実行するため、ローカル版と判定仕様が一致する。
選択した DXF はサーバーへ送信しない。初回は Pyodide ランタイムの
読み込みに時間がかかる場合がある。DXF A／DXF B は個別に、または
「両ファイルをクリア」でまとめてクリアできる。ローカル GUI でも同じである。
背景 `#000000` のダークモードにも切り替えられる。

Pages の公開元は GitHub Actions である。リポジトリとサイト資産のソースは
インターネット公開である。

## ダウンロード

[GitHub Releases](https://github.com/tokutori/DXF_Checker/releases) の
Assets からアプリをダウンロードできる。Python と画面表示に必要な
ライブラリを同梱しているため、別途 Python を用意しなくても起動できる。

- Mac（Apple Silicon）: `DXF_Checker-macOS-arm64.zip` を展開し、
  `DXF_Checker.app` をダブルクリックする。
- Windows（x64）: `DXF_Checker-Windows-x64.exe` をダブルクリックする。
- `SHA256SUMS.txt`: 各資産の SHA-256 である。

アプリはコード署名・公証を行っていないため、Gatekeeper／SmartScreen の
警告が出る場合がある。その場合は OS の案内に従って実行を許可すること。

## ソースから起動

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

## GUI プレビュー

GUI では、DXF A／DXF B を選択するかパスを入力すると、判定前でも各 DXF の
プレビューを自動表示する。縦横比を保って全体を表示し、DXF の Y 軸方向を
上向きとする。マウスホイールで拡大・縮小、ドラッグで移動でき、
「全体表示」ボタンまたはダブルクリックで全体表示へ戻る。

プレビューでは LINE、LWPOLYLINE、POLYLINE、CIRCLE、ARC、ELLIPSE、
SPLINE、POINT、TEXT、MTEXT、ATTRIB、SOLID、TRACE、3DFACE を描画し、
INSERT はユーザー定義ブロックを展開する。実体色がある場合はその色を用い、
無い場合はレイヤごとに色を割り当てる。ファイル名、表示実体数、描画範囲、
未対応実体数、非表示実体数も表示する。

HATCH、DIMENSION 等はプレビュー未対応であり、件数のみ表示する。
オブジェクト座標系（OCS）への変換、TABLES 節のレイヤ色・表示状態、
文字の正確な字形・配置もプレビューでは再現しない。プレビューは形状確認用
であり、等価判定の結果には影響しない。

## 計測

ウェブ版とローカル GUI のプレビューでは、計測モードを「移動」「距離」
「角度」「形状」から選べる。

- 距離：2点をクリックし、距離、ΔX、ΔY、線分角度、両点座標を表示する。
- 角度：始点、頂点、終点の順に3点をクリックし、角度と両腕の長さを表示する。
- 形状：実体をクリックし、線分・ポリラインの長さ、閉じた輪郭の周長・面積・
  重心、円の半径・直径・円周・面積、円弧の半径・弧長・弦長・中心角、
  楕円の長径・短径・近似周長・面積などを表示する。

クリック時は頂点、中心、中点、線分上の最近点へスナップする。計測線と
選択実体はプレビュー上に表示され、「計測をクリア」または右クリックで消せる。
座標と長さは DXF モデル空間の単位（通常 mm）である。bulge・スプライン等は
プレビュー用折れ線で長さ・面積を近似する場合がある。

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

- INSERT は等価判定ではブロック名・挿入点・尺度・回転のみを比較し、展開しない。
  ただしユーザー定義ブロックの定義実体は別途比較するため、定義側の差は検出する。
  GUI プレビューでは INSERT を展開して描画する。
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

合成 DXF による単体テストである。等価判定については完全一致、実体順序入替、
数値表記差、ポリライン始点回転・反転（bulge を含む）、許容差の境界、
レイヤ名差、実体追加、SPLINE 反転、TEXT、属性差、ヘッダ差のみ、
ブロック定義差、バイナリ DXF 検出などを検証する。プレビューについては
bulge 円弧、ARC、ELLIPSE、SPLINE、INSERT 展開、非表示・未対応実体の集計、
全体表示の座標変換などを検証する。Release 配布については自己試験の結果
（合成 DXF の等価判定とプレビュー構築）を、ウェブ版については JSON API の
プレビュー・判定結果を検証する。

## Release 手順

`dxf_checker/__init__.py` の `__version__` を更新し、同じバージョンの
タグ（例: `v0.4.4`）を push すると、GitHub Actions が Windows x64 と
macOS arm64 で単体テスト、PyInstaller ビルド、凍結アプリの自己試験を
行い、アプリと `SHA256SUMS.txt` を添付した Release を作成する。
タグと `__version__` が一致しない場合はビルドを中止する。
