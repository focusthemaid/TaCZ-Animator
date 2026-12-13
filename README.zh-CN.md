<div align="center">

[English](README.md) · [Русский](README.ru.md) · [Español](README.es.md) · [日本語](README.ja.md) · **[简体中文](README.zh-CN.md)**

![TaCZ Animator](assets/banner.svg)

**v1.16.0**　 /　 **Blender 4.5+**　 /　 [GPL-3.0-or-later](LICENSE.txt)

[安装](#安装) · [切换语言](#切换语言) · [第一个动画片段](#第一个动画片段) · [声音浏览器](#声音浏览器) · [导出注意事项](#导出注意事项) · [相关链接](#相关链接)

</div>

在 Blender 中为 **Timeless and Classics Zero (TaCZ)** 制作第一人称动画。从导入模型、调整手臂姿势到添加音效，都可以在同一面板完成。多个动画片段可合并导出为一个 JSON 文件。

## 安装

1. 打开[扩展安装包](downloads/tacz_animator-1.16.0.zip)，点击 GitHub 的 **Download raw file**。保留 ZIP 格式，无需解压。绿色的 **Code** 按钮会下载整个仓库。
2. 在 Blender 打开 **Edit → Preferences → Get Extensions**，点击右上角的 **⌄**，选择 **Install from Disk…**。
3. 选择 `tacz_animator-1.16.0.zip` 并确认安装，在 **Add-ons** 中检查 **TaCZ Animator** 是否已启用。
4. 将鼠标移到 3D 视图，按 **N**，打开 **TaCZ** 选项卡。

## 切换语言

首次安装默认使用 **English**。点击面板顶部带地球图标的下拉菜单，选择 **简体中文**。也可以在插件偏好设置中切换。若已关闭自动保存偏好设置，请点击 **Save Preferences**。切换语言不会更改 Blender 主界面语言、骨骼名称或动画片段名称。

> [!TIP]
> 在新场景中点击 **打开示例**，按空格播放。无需安装 Minecraft 即可体验示例。

## 第一个动画片段

| 步骤 | TaCZ 面板操作 |
| --- | --- |
| 导入 | 选择 **导入 JSON / .bbmodel**，支持 TaCZ 几何体、由方块组成的 Java JSON 和 Blockbench 项目。使用 **导入 OBJ** 时请备好 MTL 和纹理文件。 |
| 姿势 | 在姿态模式下调整双臂，点击 **保存 static_idle 姿势**。通过默认视野为 90° 的第一人称相机检查构图。 |
| 动画 | 点击 **新建片段**，选择 `inspect`。选中骨骼，在第 1 帧点击 **为所选骨骼插入关键帧**，移至第 31 帧，调整姿势后再次插入关键帧。 |
| 导出 | 先点击 **检查绑定**，再点击 **导出动画 (.json)**，选择全部带关键帧的动作或仅当前动作。**导出 TaCZ 套件** 会同时保存模型。 |

在 30 FPS 下，第 1 帧到第 31 帧相隔一秒。请将工程保存为 `.blend` 以便继续编辑。

## 声音浏览器

选择动作，展开 **声音浏览器**，指定 TaCZ 的 JAR 并点击 **加载声音**。支持多词搜索，例如 `deagle magin`。点击名称试听，点击 **+** 将声音添加到当前帧。导出的 `sound_effects` 保存资源 ID。在 Blender 中播放时需要能访问原 JAR。

## 导出注意事项

- **事件** — 在 `reload_tactical` 或 `reload_empty` 中点击 **当前帧插入弹匣**，即可标记游戏内计数器更新的时间。导出 JSON 时请选择对应的 `*_data.json`。结束时间取决于片段长度。
- **模型** — 导出为 TaCZ 时会使用立方体近似表示 OBJ。要保留多边形，请使用 OBJ/MTL。`.bbmodel` 只导入模型。TaCZ 套件不包含 PNG。
- **JAR** — 关闭 Minecraft，点击 **读取 JAR**，确认目标动画文件后点击 **导出到 JAR**。替换时会创建 `.bak` 备份。已签名的 JAR 请使用 JSON 导出。

<details>
<summary><b>找不到面板、缺少片段或听不到声音？</b></summary>

- **面板** — 检查 Add-ons 是否已启用插件，在 3D 视图按 N。
- **片段** — 选择正确的绑定，添加骨骼关键帧并导出全部动作。
- **声音** — 重新选择 JAR，刷新列表并启用 **播放动画时启用声音**。每个动作的每一帧只能添加一个声音事件。

</details>

## 相关链接

这是独立的社区扩展。请在你使用的 TaCZ 版本中测试导出的资源包。

[TaCZ · CurseForge](https://www.curseforge.com/minecraft/mc-mods/timeless-and-classics-zero) · [TaCZ · GitHub](https://github.com/MCModderAnchor/TACZ) · [TaCZ Wiki · 动画](https://tacwiki.mcma.club/gunpack/animation/) · [Blender 4.5 · 安装](https://docs.blender.org/manual/en/4.5/editors/preferences/extensions.html)

[源代码](src/) · [详细指南（俄语）](src/README.ru.md)

