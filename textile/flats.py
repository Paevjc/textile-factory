"""Local garment illustrations and example-based retrieval. No network or weights."""
import io
import json
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat


def illustration(photo, tolerance):
    """Remove only background connected to the border, preserving interior prints."""
    im = Image.open(io.BytesIO(photo)).convert("RGB")
    im.thumbnail((640, 800))
    if min(im.size) < 32:
        raise ValueError("Choose a larger photo")
    w, h = im.size
    border = Image.new("L", im.size)
    ImageDraw.Draw(border).rectangle((0, 0, w-1, h-1), outline=255, width=3)
    background = tuple(ImageStat.Stat(im, border).median)
    diff = ImageChops.difference(im, Image.new("RGB", im.size, background))
    r, g, b = diff.split()
    contrast = ImageChops.lighter(r, ImageChops.lighter(g, b))
    mask = contrast.point(lambda p: 255 if p > tolerance else 0)
    if tolerance:
        mask = ImageOps.expand(mask.filter(ImageFilter.MedianFilter(5)), 1)
        ImageDraw.floodfill(mask, (0, 0), 128)
        mask = mask.crop((1, 1, w+1, h+1)).point(lambda p: 0 if p == 128 else 255)
        if ImageStat.Stat(mask).mean[0] < 4:
            raise ValueError("No clear outline. Lower the background threshold or choose 0 to keep the full frame.")
    else:
        mask = Image.new("L", im.size, 255)
    box = mask.getbbox()
    im, mask = im.crop(box), mask.crop(box)
    rgb = ImageStat.Stat(im, mask).median
    # Flat colour blocks, fine contour lines and a restrained woven texture.
    smooth = im.filter(ImageFilter.GaussianBlur(1.6))
    art = smooth.quantize(18, dither=Image.Dither.NONE).convert("RGB")
    edges = smooth.convert("L").filter(ImageFilter.FIND_EDGES)
    rim = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(5)))
    ink = ImageChops.lighter(edges, rim).point(lambda p: min(132, p*3))
    art.paste((29, 31, 52), mask=ink)
    weave = ImageDraw.Draw(art, "RGBA")
    for x in range(-art.height, art.width, 4):
        weave.line((x, 0, x+art.height, art.height), fill=(255, 255, 255, 14))
    art.putalpha(mask.filter(ImageFilter.GaussianBlur(.7)))
    out = io.BytesIO()
    art.save(out, "PNG")
    return out.getvalue(), "#%02x%02x%02x" % tuple(rgb)


def signature(im, mask=None):
    """Coarse RGB histogram for nearest-example matching across partial views."""
    small = im.convert("RGB").resize((48, 48))
    valid = mask.resize(small.size) if mask else Image.new("L", small.size, 255)
    hist = [0]*64
    for (r, g, b), weight in zip(small.get_flattened_data(), valid.get_flattened_data()):
        hist[(r//64)*16+(g//64)*4+b//64] += weight
    total = max(1, sum(hist))
    return [round(n/total, 5) for n in hist]


def changed_view(before, after):
    """Return a reference crop from before a change, never a removal decision."""
    a, b = before.resize((240, 180)), after.resize((240, 180))
    mask = ImageChops.difference(a, b).convert("L").point(lambda p: 255 if p>35 else 0)
    mask = mask.filter(ImageFilter.MedianFilter(5))
    if not 2 < ImageStat.Stat(mask).mean[0] < 155:
        return None
    box = mask.getbbox()
    return [round(n*1000/size) for n,size in zip(box,(240,180,240,180))]


def nearest(c, image, area, at):
    query = signature(image)
    distances = {}
    for row in c.execute("""SELECT e.* FROM examples e JOIN active_garments g ON e.garment_id=g.id
                            WHERE (?='auto' OR g.last_area_id=? OR g.last_area_id='auto')
                            AND e.created_at<=?""", (area, area, at)):
        dist = sum(abs(x-y) for x,y in zip(query, json.loads(row["features"])))
        key = row["garment_id"]
        # A corrected view wins exact-distance ties with the front reference.
        distances[key] = min(distances.get(key, (2, True)), (dist, row["kind"]=="front"))
    return [k for k in sorted(distances, key=distances.get) if distances[k][0]<1.55][:3]
