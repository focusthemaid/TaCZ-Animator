<div align="center">

[English](README.md) · [Русский](README.ru.md) · [Español](README.es.md) · **[日本語](README.ja.md)** · [简体中文](README.zh-CN.md)

![TaCZ Animator](assets/banner.svg)

**v1.16.2**　 /　 **Blender 4.5+**　 /　 [GPL-3.0-or-later](LICENSE.txt)

[インストール](#インストール) · [言語設定](#言語設定) · [最初のクリップ](#最初のクリップ) · [サウンドブラウザー](#サウンドブラウザー) · [出力時の注意](#出力時の注意) · [リンク](#リンク)

</div>

**Timeless and Classics Zero (TaCZ)** の一人称アニメーションを Blender で制作する拡張機能です。モデルの読み込みから腕のポーズ調整、効果音の配置、複数クリップの一括出力まで行えます。

## インストール

1. [拡張機能の ZIP](downloads/tacz_animator-1.16.2.zip) を開き、GitHub の **Download raw file** をクリックします。ZIP は解凍せずに使います。緑の **Code** ボタンではリポジトリ全体がダウンロードされます。
2. Blender で **Edit → Preferences → Get Extensions** を開き、右上の **⌄** から **Install from Disk…** を選びます。
3. `tacz_animator-1.16.2.zip` を選び、**Add-ons** で **TaCZ Animator** が有効になっていることを確認します。
4. 3D ビューポートにカーソルを置き、**N** キーを押して **TaCZ** タブを開きます。

## 言語設定

初期言語は **English** です。パネル上部の地球アイコンのメニューで **日本語** を選びます。アドオン設定からも変更できます。設定の自動保存が無効な場合は **Save Preferences** を押してください。Blender 本体の言語やボーン名、クリップ名は変わりません。

> [!TIP]
> 新しいシーンで **サンプルを開く** をクリックし、スペースキーで再生できます。Minecraft のインストールは不要です。

## 最初のクリップ

| 手順 | TaCZ パネルでの操作 |
| --- | --- |
| 読み込み | TaCZ の形状、立方体で構成された Java JSON や Blockbench プロジェクトには **JSON / .bbmodel を読み込む** を使います。**OBJ をインポート** の場合は MTL とテクスチャも用意してください。 |
| ポーズ | ポーズモードで腕を配置し、**static_idle のポーズを保存** を押します。画角 90° の一人称カメラで構図を確認します。 |
| アニメーション | **新規クリップ** で `inspect` を選びます。ボーンを選び、フレーム 1 で **選択ボーンにキーを挿入** を押します。フレーム 31 に移動し、ポーズを変えてもう一度キーを挿入します。 |
| 出力 | **リグを確認** の後、**アニメーション出力 (.json)** で全アクションまたは現在のアクションを選択します。**TaCZ パッケージを出力** ではモデルも保存できます。 |

30 FPS の場合、フレーム 1 から 31 までが 1 秒です。編集用のプロジェクトは `.blend` で保存します。

## サウンドブラウザー

アクションを選んで **サウンドブラウザー** を開き、TaCZ の JAR を指定して **音声を読み込む** を押します。`deagle magin` のように複数の単語で検索できます。名前を押すと試聴でき、**+** で現在のフレームに追加できます。`sound_effects` にはリソース ID が保存されます。Blender での再生には元の JAR が必要です。

## 出力時の注意

- **イベント** — `reload_tactical` または `reload_empty` で **現在のフレームでマガジン挿入** を押すと、ゲーム内の表示が更新される時点を指定できます。JSON 出力では対応する `*_data.json` を選択します。終了時点はクリップの長さで決まります。
- **形状** — TaCZ 出力では OBJ を立方体で近似します。ポリゴンを保持するには OBJ/MTL を使います。`.bbmodel` はモデルのみ読み込めます。TaCZ パッケージに PNG は含まれません。
- **JAR** — Minecraft を終了して **JAR を読み込む** を押し、対象を確認して **JAR に出力** を選びます。置換時に `.bak` が作成されます。署名済みの JAR には JSON 出力を使ってください。

<details>
<summary><b>パネルやクリップが見つからない場合、音声が出ない場合</b></summary>

- **パネル** — Add-ons で有効にし、3D ビューポートで N を押します。
- **クリップ** — 対象のリグを選び、ボーンにキーを入れて全アクションを出力します。
- **音声** — JAR を再指定し、一覧を更新して **再生時に音声を鳴らす** を有効にします。1 アクションにつき各フレームに 1 音を配置できます。

</details>

## リンク

コミュニティによる独立した拡張機能です。出力したパックは使用中の TaCZ で確認してください。

[TaCZ · CurseForge](https://www.curseforge.com/minecraft/mc-mods/timeless-and-classics-zero) · [TaCZ · GitHub](https://github.com/MCModderAnchor/TACZ) · [TaCZ Wiki · アニメーション](https://tacwiki.mcma.club/gunpack/animation/) · [Blender 4.5 · インストール](https://docs.blender.org/manual/en/4.5/editors/preferences/extensions.html)

[ソースコード](src/) · [詳細ガイド（ロシア語）](src/README.ru.md)

