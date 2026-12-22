<div align="center">

[English](README.md) · [Русский](README.ru.md) · **[Español](README.es.md)** · [日本語](README.ja.md) · [简体中文](README.zh-CN.md)

![TaCZ Animator](assets/banner.svg)

**v1.16.2**　 /　 **Blender 4.5+**　 /　 [GPL-3.0-or-later](LICENSE.txt)

[Instalación](#instalación) · [Idioma](#idioma) · [Tu primer clip](#tu-primer-clip) · [Explorador de sonidos](#explorador-de-sonidos) · [Detalles de exportación](#detalles-de-exportación) · [Enlaces](#enlaces)

</div>

Crea animaciones en primera persona para **Timeless and Classics Zero (TaCZ)** en Blender. Importa un modelo, ajusta la postura de las manos, sincroniza los sonidos y guarda varios clips en un solo archivo JSON.

## Instalación

1. [Abre el ZIP de la extensión](downloads/tacz_animator-1.16.2.zip) y pulsa **Download raw file** en GitHub. Conserva el ZIP sin descomprimir. El botón verde **Code** descarga todo el repositorio.
2. En Blender, abre **Edit → Preferences → Get Extensions**. Pulsa **⌄** en la esquina superior derecha y elige **Install from Disk…**.
3. Selecciona `tacz_animator-1.16.2.zip` y confirma la instalación. Comprueba que **TaCZ Animator** esté activado en **Add-ons**.
4. Coloca el cursor sobre la **Vista 3D**, pulsa **N** y abre la pestaña **TaCZ**.

## Idioma

El idioma inicial es **English**. Abre el menú con el globo en la parte superior de **N → TaCZ** y selecciona **Español**. También puedes cambiar el idioma en las preferencias del complemento. Si el guardado automático está desactivado, pulsa **Save Preferences**. Se conservan el idioma de Blender y los nombres de huesos y clips.

> [!TIP]
> En una escena nueva, pulsa **Abrir ejemplo** y luego **Espacio**. Puedes probar el ejemplo sin instalar Minecraft.

## Tu primer clip

| Paso | Qué hacer en el panel TaCZ |
| --- | --- |
| Importación | Usa **Importar JSON / .bbmodel** para la geometría de TaCZ, modelos JSON de Java hechos con cubos o proyectos de Blockbench con cubos. Para **Importar OBJ**, coloca el MTL y las texturas junto al modelo. |
| Postura | En **Pose Mode**, coloca las manos y pulsa **Guardar pose static_idle** para guardar la postura inicial. Comprueba el encuadre con la cámara en primera persona de 90°. |
| Animación | Pulsa **Nuevo clip**, elige `inspect` y selecciona los huesos. En el fotograma 1, pulsa **Insertar claves en huesos seleccionados** para insertar claves. Ve al fotograma 31, cambia la postura e inserta otra clave. |
| Exportación | Pulsa **Comprobar rig** y luego **Exportar animaciones (.json)**. Elige todas las acciones con claves o solo la activa. **Exportar paquete de TaCZ** también guarda la geometría. |

A 30 FPS, del fotograma 1 al 31 transcurre un segundo. Guarda el proyecto en formato `.blend` para seguir editándolo.

## Explorador de sonidos

Selecciona una acción, abre **Explorador de sonidos**, elige el JAR de TaCZ y pulsa **Cargar sonidos**. Puedes buscar varias palabras, por ejemplo `deagle magin`. Pulsa el nombre para escuchar el sonido y **+** para añadirlo al fotograma actual. El campo `sound_effects` guarda el ID del recurso. Blender necesita acceso al JAR para reproducir los sonidos.

## Detalles de exportación

- **Sincronización** — En `reload_tactical` o `reload_empty`, pulsa **Cargador insertado** en el fotograma en el que debe actualizarse el contador del juego. Para exportar a JSON, selecciona el archivo `*_data.json` correspondiente. La duración del clip determina cuándo termina la recarga.
- **Geometría** — Al exportar a TaCZ, la extensión aproxima las formas de los OBJ con cubos. Usa OBJ/MTL para conservar los polígonos. De los archivos `.bbmodel` solo se importa el modelo. El paquete de TaCZ excluye los PNG.
- **JAR** — Cierra Minecraft, pulsa **Leer JAR**, comprueba el archivo de animaciones de destino y pulsa **Exportar al JAR**. Al sustituir el archivo se crea una copia `.bak`. Para archivos JAR firmados, exporta a JSON.

<details>
<summary><b>¿Falta el panel, un clip o el sonido?</b></summary>

- **No aparece TaCZ** — Revisa Add-ons y pulsa N con el cursor en la Vista 3D.
- **Falta un clip** — Selecciona el rig adecuado, añade claves a los huesos y exporta todas las acciones.
- **No se oye nada** — Vuelve a seleccionar el JAR, actualiza la lista y activa **Sonido durante la reproducción**. Cada acción admite un sonido por fotograma.

</details>

## Enlaces

Extensión independiente de la comunidad. Prueba el paquete exportado en tu versión de TaCZ.

[TaCZ · CurseForge](https://www.curseforge.com/minecraft/mc-mods/timeless-and-classics-zero) · [TaCZ · GitHub](https://github.com/MCModderAnchor/TACZ) · [TaCZ Wiki · Animación](https://tacwiki.mcma.club/gunpack/animation/) · [Blender 4.5 · Instalación](https://docs.blender.org/manual/en/4.5/editors/preferences/extensions.html)

[Código fuente](src/) · [Guía completa en ruso](src/README.ru.md)

