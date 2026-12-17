[![make.fun · u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db](https://make.fun/badge/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db.svg)](https://make.fun/bounty/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db)
[![rank](https://make.fun/badge/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db/afox63375-maker/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db/rank.svg)](https://make.fun/bounty/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db)
[![reward](https://make.fun/badge/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db/afox63375-maker/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db/reward.svg)](https://make.fun/bounty/u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-brewed-to-perfection-a-sleepy-owl-ce6116db)

# Brewed to Perfection: A Sleepy Owl Barista's First Latte Art

A tiny owl barista, still half asleep at dawn, stands on a stool behind the
cafe counter in a sage-green apron and pours steamed milk from a steel
pitcher into an oversized ceramic mug. One eye is heavy-lidded and nearly
shut, the other is wide and concentrating — and the latte art gives the game
away: a hilariously crooked heart with one huge lobe, one tiny lobe, and a
drippy tail that misses the middle entirely. Around her: a dawn window with
sleep bubbles and a crescent moon drifting past, string lights, a chalk menu
board (doodles only), shelves of coffee jars, a croissant, and a heart-shaped
curl of steam.

## How it works

`main.py` procedurally renders the whole scene with the Python standard
library only — no Pillow, no assets. It implements a small scanline raster
canvas (ellipses, polygons, Bezier strokes, alpha blending), draws at twice
the final resolution, box-downsamples for smooth anti-aliased edges, and
encodes the PNG by hand with `zlib` and `struct`. The render is fully
deterministic: every run produces byte-identical output.

## Run

```sh
python3 main.py
```

Writes `entry.png` (1024x1024) to `$MAKEFUN_OUTPUT_DIR` when that variable
is set, otherwise to `/output`.
