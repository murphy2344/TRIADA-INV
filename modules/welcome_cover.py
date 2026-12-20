"""Small reusable wordmark and three faceted strokes for the bot's home card."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        from matplotlib import get_data_path
        return ImageFont.truetype(str(Path(get_data_path()) / "fonts" / "ttf" / name), size)


@lru_cache(maxsize=1)
def render():
    size = (1280, 480)
    bg = Image.new("RGB", size, "#07090e")
    halo = Image.new("L", size)
    ImageDraw.Draw(halo).ellipse((735, 48, 1320, 594), fill=218)
    bg.paste("#304b75", (0, 0, *size), halo.filter(ImageFilter.GaussianBlur(125)))
    draw = ImageDraw.Draw(bg)
    # Fine concentric arcs keep the wordmark clear even in small previews.
    for i in range(32):
        r = 224 + i * 10
        color = (41 - i, 55 - i, 85 - 2*i)
        draw.ellipse((1000-r, 268-r, 1000+r, 268+r), outline=color, width=1)

    strokes = [
        ([(811,333),(993,18),(1014,55),(854,333)], -19),
        ([(1026,76),(1217,406),(1174,406),(1004,113)], 32),
        ([(799,354),(1119,354),(1149,406),(769,406)], 90),
    ]
    for points, angle in strokes:
        points = [(round(993 + (x-993)*0.82), round(240 + (y-212)*0.82)) for x,y in points]
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).polygon(points, fill=255)
        box = mask.getbbox()
        grad = Image.linear_gradient("L").rotate(angle, expand=True).crop((86, 86, 256, 256))
        surface = ImageOps.colorize(grad, "#ffffff", "#617da6", mid="#c4d6eb", midpoint=148)
        bg.paste(surface.resize((box[2]-box[0], box[3]-box[1])), box, mask.crop(box))
        draw.line(points + points[:1], fill="#e1edff", width=2)
    x = 70
    face = font(35)
    for letter in "TRIADA INVESTING":
        draw.text((x, 87), letter, font=face, anchor="ls", fill="#b9c9de")
        x += face.getlength(letter) + 7
    for i, line in enumerate(("Что движет", "рынками?")):
        draw.text((60, 262 + 118*i), line, font=font(98, True), anchor="ls", fill="#f3f6fa")
    out = BytesIO()
    bg.save(out, format="JPEG", quality=94, subsampling=0)
    return out.getvalue()
