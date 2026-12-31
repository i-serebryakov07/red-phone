# Demo film

These scripts make the [demo film](../../../docs/media/red-phone.mp4). Blender builds the phone, the station and the laptop from code.
You need `uv`, Node.js, a Mac with Metal, the Futura font from macOS and a Chrome from `npx puppeteer browsers install chrome`.

## Make the film

Run these commands from `software/demo-video`.
Build the phone, the station and the MacBook first. The sections below describe them.

```sh
npm ci
../.venv/bin/python voice.py
uv run models/film.py --set
uv run models/film.py --photos
node screen.mjs
uv run sound.py
uv run models/film.py
node edit.mjs
```

The last command writes `renders/red-phone.mp4` at 1920 × 1080 and 24 fps.

Git excludes `renders/`. The [main README](../../../README.md) uses a smaller copy, [red-phone.mp4](../../../docs/media/red-phone.mp4).
The README player uses an upload of this copy in [issue 1](https://github.com/i-serebryakov07/red-phone/issues/1).
After you change the film, attach the new file to an issue and replace the video link in the README.
GitHub accepts videos up to 10 MB on a free plan.
To update this copy after a new render, run:

```sh
node_modules/@ffmpeg-installer/*/ffmpeg -y -i renders/red-phone.mp4 -c:v libx264 -preset slow -crf 25 -pix_fmt yuv420p -c:a copy -movflags +faststart ../../docs/media/red-phone.mp4
```

| File | Content |
| --- | --- |
| [timeline.json](../timeline.json) | The times of all shots and events |
| [film_set.py](film_set.py) | The studio, the materials, and the light and dark moods |
| [film.py](film.py) | The cameras, the movement and the render |
| [screen/](../screen/) | The MacBook screen, the captions and the titles |
| [screen/logos/](../screen/logos/) | The Claude and Codex marks from `@lobehub/icons-static-svg`. The marks belong to Anthropic and OpenAI. |
| [voice.py](../voice.py) | Local voices and the time of each word |
| [sound.py](../sound.py) | The music, the effects and the mix |
| [edit.mjs](../edit.mjs) | The final file |

- The render keeps finished frames in `build/film/frames`. Delete the frames of a shot after you change it. The render then makes only these frames again.
- To render one shot, add its number: `uv run models/film.py 05`.
- To check one moment, use `uv run models/film.py --still 12.4`.
- To check the movement, use `uv run models/film.py --draft`, then `node edit.mjs --draft`.

The film uses the ElevenLabs recordings in `build/film/voice/`. Git excludes them, so keep a copy.
The command `voice.py` writes local voices to `build/film/voice-local/`.
To make the version with the local voices, add `--local` to `screen.mjs`, `sound.py` and `edit.mjs`. It writes `renders/red-phone-local.mp4`.

To use other voices:

1. Replace `caller.wav`, `question.wav` and `ready.wav` in `build/film/voice/`.
2. Run `../.venv/bin/python voice.py --align`.
3. Adjust `timeline.json` if a line has a different length.
4. Run `screen.mjs`, `sound.py` and `edit.mjs` again.
5. If you changed the times, render the affected shots again.

The [reference script](references.py) renders still images of the products for other video tools.

## Build and render

Run these commands from `software/demo-video`. They need `uv` and the Futura font from macOS.

```sh
uv run models/build_phone.py
uv run models/render_phone.py hero --draft
```

The first command writes `vef-phone.blend` and `vef-phone.glb` to `build/models/`. Git excludes this folder.
Use the Blender file for photorealistic frames. Use the GLB file for Three.js. It has fewer triangles and plain materials.
The second command renders one view. Omit the view name to render all views. Omit `--draft` for 1920 × 1080 frames.

## Phone and station

Run these commands from `software/demo-video` after you build the phone.

```sh
uv run --project ../../hardware/cad --locked python models/export_station.py
uv run models/render_phone.py station
```

The first command exports the visible parts from the [station assembly](../../../hardware/cad/enclosure.py).
Repeat it after a CAD change. The second command writes `build/models/phone-station.png`.
The [station photo](../../../hardware/station/photos/station.jpg) guides the material colors.

## 14-inch MacBook Pro

Run this command from `software/demo-video` on a Mac with Metal and the standard macOS fonts.

```sh
uv run models/build_macbook.py
```

The [script](build_macbook.py) writes `macbook-pro-14.blend` and a 1920 × 1080 preview to `build/models/`.
The Blender file contains all three textures. The `MacBook Pro 14` collection excludes the studio floor, lights and camera.

[Apple’s specifications](https://www.apple.com/macbook-pro/liquid-retina-xdr-display/specs/) give the closed dimensions of the silver M6 model.
The case measures 312.6 × 221.2 × 15.5 mm. The port positions, key profiles and hinge geometry are estimates from product images.
The underside and port interiors have less detail.

- Move the `MacBook Pro 14` parent to position the laptop.
- Rotate `Display hinge` around its local X axis. The preview uses 75°. The lid closes at 180°.
- Select `Screen` to change the display. The default image contains a static terminal for the camera test.
- Replace the image in the `macbook-screen` node of the `Retina display` material. Use a 3024 × 1964 image or sequence.
- Keep important text below the top 74 pixels. The camera notch covers the center of this strip.

## Files

- [phone_shapes.py](phone_shapes.py) contains the dimensions and the shape of each molded part.
- [build_phone.py](build_phone.py) adds the materials, key legends, label, cords and plug.
- [render_phone.py](render_phone.py) contains the studio lights and the camera views.

## Moving parts

| Object | Movement |
| --- | --- |
| `Handset` | Lift and turn it. The origin is at the center of the cradle. |
| `Hook left`, `Hook right` | Raise them 5 mm when the handset leaves the cradle. |
| `Key 0` to `Key 9`, `Key star`, `Key hash`, `Key R`, `Key mute`, `Key store`, `Key redial` | Press each key along its local axis. |

Three.js replaces the spaces in these names with underscores.

## Accuracy

- Four photos of the phone fix the camera positions and the main points of the case. The average error of these points is 1–2 pixels.
- The scale assumes that the laptop in the photos is a 13-inch MacBook Pro, 304.1 mm wide. No photo shows a ruler.
- The keypad angle of about 9° is an estimate. The photos do not show the case directly from the side.
- The path of the case seam near the rear corners and the shape of the volume wheel are estimates.
- The model omits the wear marks, the "POST" mark and some small details of the underside.
