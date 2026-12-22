<div align="center">

**[English](README.md)** · [Русский](README.ru.md) · [Español](README.es.md) · [日本語](README.ja.md) · [简体中文](README.zh-CN.md)

![TaCZ Animator](assets/banner.svg)

**v1.16.2**　 /　 **Blender 4.5+**　 /　 [GPL-3.0-or-later](LICENSE.txt)

[Installation](#installation) · [Language](#language) · [Your first clip](#your-first-clip) · [Sound Browser](#sound-browser) · [Export notes](#export-notes) · [Links](#links)

</div>

Create first-person animations for **Timeless and Classics Zero (TaCZ)** in Blender. Import a model, pose the hands, time sound effects and export multiple clips in one JSON file.

## Installation

1. [Open the extension ZIP](downloads/tacz_animator-1.16.2.zip) and click **Download raw file** on GitHub. Keep the ZIP intact. The green **Code** menu downloads the whole repository.
2. In Blender, open **Edit → Preferences → Get Extensions**. Click **⌄** in the top right and choose **Install from Disk…**.
3. Select `tacz_animator-1.16.2.zip` and confirm. Check that **TaCZ Animator** is enabled under **Add-ons**.
4. Move the pointer over the **3D Viewport**, press **N** and open the **TaCZ** tab.

## Language

The extension starts in **English**. Open the globe menu at the top of **N → TaCZ** or use the add-on preferences. If automatic preference saving is off, click **Save Preferences**. This changes only the extension UI. Blender's language, bone names and clip IDs stay the same.

> [!TIP]
> Try **Open demo** in a new scene, then press **Space**. You can play the sample without a Minecraft installation.

## Your first clip

| Step | In the TaCZ panel |
| --- | --- |
| Import | Choose **Import JSON / .bbmodel** for TaCZ geometry, cuboid Java JSON or a cuboid Blockbench project. For **Import OBJ**, keep the MTL and textures nearby. |
| Pose | In **Pose Mode**, position the hands. Use **Save static_idle pose** to save the base pose. Check the framing with the 90° viewmodel camera. |
| Animate | Click **New clip**, choose `inspect` and select the bones. Click **Key selected bones** on frame 1. Move to frame 31, change the pose and key it again. |
| Export | Run **Check rig**, then **Export animations (.json)**. Pick all keyed Actions or just the active one. **Export TaCZ bundle** also writes geometry. |

At 30 FPS, frames 1–31 give you one second of animation. Save your editable project as a `.blend`.

## Sound Browser

Select an Action, expand **Sound Browser**, choose your TaCZ JAR and click **Load sounds**. Search for several words such as `deagle magin`. Click a name to preview it, then **+** to add it at the current frame. The exported `sound_effects` entry contains the resource ID. Keep the JAR available for Blender playback.

## Export notes

- **Timing** — In `reload_tactical` or `reload_empty`, use **Magazine inserted** to mark the frame for the in-game counter. For JSON export, supply the matching `*_data.json`. The add-on sets the end time from the clip length.
- **Geometry** — OBJ shapes are approximated with cubes for TaCZ. Use OBJ/MTL to keep polygon geometry. Importing a `.bbmodel` brings in the model only. The TaCZ bundle leaves PNG files out.
- **JAR** — Close Minecraft, click **Read JAR**, verify the target animation and choose **Export to JAR**. The add-on creates a `.bak` when replacing the archive. For a signed JAR, use JSON export.

<details>
<summary><b>Missing panel, clips or sounds?</b></summary>

- **No TaCZ tab** — Check Add-ons and press N with the pointer inside the 3D Viewport.
- **Missing clip** — Select the correct rig, add bone keys and export all Actions.
- **No audio** — Reselect the JAR, reload the list and enable **Audio during playback**. Each frame accepts one cue per Action.

</details>

## Links

Independent community extension. Test your exported pack in your version of TaCZ.

[TaCZ · CurseForge](https://www.curseforge.com/minecraft/mc-mods/timeless-and-classics-zero) · [TaCZ · GitHub](https://github.com/MCModderAnchor/TACZ) · [TaCZ Wiki · Animation](https://tacwiki.mcma.club/gunpack/animation/) · [Blender 4.5 · Installation](https://docs.blender.org/manual/en/4.5/editors/preferences/extensions.html)

[Source code](src/) · [Full guide in Russian](src/README.ru.md)

