"""Собирает offloop/web/art.js из набора картинок. Нужен Pillow: python packaging/art.py папка_набора

В наборе у каждой картинки есть SVG и PNG. Поля обрезаются, картинки одной группы остаются в одном масштабе.
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

from PIL import Image

ROOT = Path(__file__).parent.parent
# имя в приложении: файл набора
CARDS = {"any": "discovery_hero", "game": "gaming_surprise", "screen": "movies_surprise", "newyear": "new_year_surprise"}
MOODS = {"study": "study", "road": "road", "sport": "sport", "sleep": "sleep", "party": "party", "rest": "chill", "love": "romance", "sad": "sad",
         "good": "good_mood", "energy": "energy", "game": "gaming", "any": "discovery", "fest": "holiday"}
GENRES = {"pop": "pop", "rock": "rock", "indie": "indie", "metal": "metal", "hiphop": "hip_hop", "soul": "rnb_soul", "electronic": "electronic",
          "kpop": "k_pop", "jazz": "jazz", "blues": "blues", "classical": "classical", "ambient": "ambient", "folk": "folk", "country": "country",
          "reggae": "reggae", "latin": "latin", "african": "africa", "arabic": "arabic", "bollywood": "bollywood", "screen": "soundtracks", "decades": "by_years"}
GROUPS = {"c": ("surprise_me", CARDS), "m": ("moods", MOODS), "g": ("genres", GENRES)}


def main(pack: Path) -> None:
    art = {}
    for group, (folder, names) in GROUPS.items():
        boxes = {}
        for name, file in names.items():
            im = Image.open(pack / folder / f"{file}.png").convert("RGBA")
            boxes[name] = [v * 512 / im.width for v in im.getchannel("A").point(lambda a: 255 * (a > 20)).getbbox()]
        side = max(max(x1 - x0, y1 - y0) for x0, y0, x1, y1 in boxes.values()) + 4
        for name, file in names.items():
            svg = (pack / folder / f"{file}.svg").read_text(encoding="utf-8")
            assert not re.search(r"<(?!/?(svg|defs|linearGradient|stop|path|line|rect|circle|polygon)\b)|href|\son\w+=", svg), file  # только рисунок
            x0, y0, x1, y1 = boxes[name]
            box = f"{(x0 + x1 - side) / 2:.0f} {(y0 + y1 - side) / 2:.0f} {side:.0f} {side:.0f}"
            svg = re.sub(r'viewBox="[^"]*" width="\d+" height="\d+"', f'viewBox="{box}"', svg).replace(re.search(r'id="(\w+)"', svg)[1], "a")
            svg = re.sub(r"(\d+\.\d)\d\b", r"\1", re.sub(r"\s*\n\s*", "", svg)).replace(" />", "/>").replace('"', "'")
            art[f"{group}-{name}"] = "data:image/svg+xml," + quote(svg, safe=" ='/:;,()!*-.~")
    lines = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in art.items())
    (ROOT / "offloop/web/art.js").write_text(f"// Собрано packaging/art.py, руками не правится\nconst ART = {{\n{lines}}};\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
