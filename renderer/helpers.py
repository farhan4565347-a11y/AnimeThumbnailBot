import io
import math
import socket
from typing import List, Optional, Tuple

import aiohttp
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from config import Config


def hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    cleaned = (hex_color or "#42E66C").strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(c * 2 for c in cleaned)
    if len(cleaned) != 6:
        return (66, 230, 108)
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))


def hex_to_rgba(hex_color: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    r, g, b = hex_to_rgb(hex_color)
    return (r, g, b, alpha)


def load_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    mapping = {
        "regular": "Outfit-Regular.ttf",
        "medium": "Outfit-Medium.ttf",
        "semibold": "Outfit-SemiBold.ttf",
        "bold": "Outfit-Bold.ttf",
        "extrabold": "Outfit-ExtraBold.ttf",
    }
    font_file = Config.FONTS_DIR / mapping.get(weight.lower(), "Outfit-Regular.ttf")
    if font_file.exists():
        return ImageFont.truetype(str(font_file), size=size)
    return ImageFont.load_default()


def safe_alpha_composite(dst: Image.Image, src: Image.Image, dest: Tuple[int, int] = (0, 0)) -> None:
    """Safely alpha-composite src onto dst even if dest coordinates are negative or extend outside dst."""
    dx, dy = int(dest[0]), int(dest[1])
    sw, sh = src.size
    dw, dh = dst.size

    src_x0 = max(0, -dx)
    src_y0 = max(0, -dy)
    dst_x0 = max(0, dx)
    dst_y0 = max(0, dy)

    copy_w = min(sw - src_x0, dw - dst_x0)
    copy_h = min(sh - src_y0, dh - dst_y0)
    if copy_w <= 0 or copy_h <= 0:
        return

    patch = src
    if src_x0 != 0 or src_y0 != 0 or copy_w != sw or copy_h != sh:
        patch = src.crop((src_x0, src_y0, src_x0 + copy_w, src_y0 + copy_h))

    dst.alpha_composite(patch, (dst_x0, dst_y0))


async def fetch_image(
    url: Optional[str],
    session: Optional[aiohttp.ClientSession] = None,
) -> Optional[Image.Image]:
    if not url:
        return None
    close_after = False
    if session is None or session.closed:
        session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(family=socket.AF_INET),
            timeout=aiohttp.ClientTimeout(total=15, connect=6),
        )
        close_after = True

    try:
        async with session.get(url, headers={"User-Agent": "AnimeThumbnailBot/1.0"}) as resp:
            if resp.status != 200:
                return None
            raw = await resp.read()
            img = Image.open(io.BytesIO(raw)).convert("RGBA")
            if max(img.size) > 1400:
                img.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
            return img
    except Exception:
        return None
    finally:
        if close_after:
            await session.close()


def fit_cover(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    """Resize and center-crop image to fill target dimensions."""
    src_w, src_h = img.size
    scale = max(target_w / src_w, target_h / src_h)
    new_w = max(1, int(round(src_w * scale)))
    new_h = max(1, int(round(src_h * scale)))
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def round_corners(img: Image.Image, radius: int) -> Image.Image:
    """Apply smooth anti-aliased rounded corners using 2x supersampled mask."""
    w, h = img.size
    mask_2x = Image.new("L", (w * 2, h * 2), 0)
    draw = ImageDraw.Draw(mask_2x)
    draw.rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), radius=radius * 2, fill=255)
    mask = mask_2x.resize((w, h), Image.Resampling.LANCZOS)
    out = img.convert("RGBA")
    alpha = out.getchannel("A")
    combined = ImageChops.multiply(alpha, mask)
    out.putalpha(combined)
    return out


def ensure_light_logo(logo: Image.Image) -> Image.Image:
    """If a transparent PNG logo is dark-inked, convert dark pixels to bright white while keeping alpha."""
    rgba = logo.convert("RGBA")
    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)

    # Sample a tiny 64x64 preview so luminance check runs in <1ms regardless of logo size.
    sample = rgba.copy()
    sample.thumbnail((64, 64), Image.Resampling.BILINEAR)
    lum_sum = 0.0
    opaque_count = 0
    for r, g, b, a in sample.getdata():
        if a > 80:
            lum_sum += 0.299 * r + 0.587 * g + 0.114 * b
            opaque_count += 1

    if opaque_count > 0 and (lum_sum / opaque_count) < 115:
        a_ch = rgba.getchannel("A")
        white = Image.new("RGBA", rgba.size, (248, 250, 252, 255))
        white.putalpha(a_ch)
        return white
    return rgba


def add_drop_shadow(img: Image.Image, offset: Tuple[int, int] = (0, 8), blur: int = 14, opacity: int = 160) -> Image.Image:
    w, h = img.size
    pad = blur * 2 + max(abs(offset[0]), abs(offset[1]))
    canvas = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    alpha = img.getchannel("A")
    shadow_alpha = alpha.point(lambda p: int(p * (opacity / 255.0)))
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    shadow.putalpha(shadow_alpha)
    canvas.paste(shadow, (pad + offset[0], pad + offset[1]))
    canvas = canvas.filter(ImageFilter.GaussianBlur(blur))
    safe_alpha_composite(canvas, img, (pad, pad))
    return canvas


def wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int = 3,
) -> List[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: List[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
                current = word
            else:
                lines.append(word)
                current = ""
            if len(lines) == max_lines:
                last = lines[-1]
                while last:
                    test = last + "..."
                    tb = draw.textbbox((0, 0), test, font=font)
                    if tb[2] - tb[0] <= max_width:
                        lines[-1] = test
                        break
                    last = last[:-1].rstrip()
                return lines

    if current and len(lines) < max_lines:
        lines.append(current)
    elif current and len(lines) == max_lines:
        last = lines[-1]
        while last:
            test = last + "..."
            tb = draw.textbbox((0, 0), test, font=font)
            if tb[2] - tb[0] <= max_width:
                lines[-1] = test
                break
            last = last[:-1].rstrip()
    return lines


def draw_star(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    outer_r: float,
    inner_r: float,
    fill: Tuple[int, int, int, int],
) -> None:
    points = []
    for i in range(10):
        angle = math.radians(-90 + i * 36)
        r = outer_r if i % 2 == 0 else inner_r
        points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    draw.polygon(points, fill=fill)


def draw_play_triangle(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    size: float,
    fill: Tuple[int, int, int, int],
) -> None:
    half_h = size * 0.56
    left_x = cx - size * 0.42
    right_x = cx + size * 0.55
    draw.polygon(
        [(left_x, cy - half_h), (left_x, cy + half_h), (right_x, cy)],
        fill=fill,
    )


def draw_pill(
    canvas: Image.Image,
    x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: Tuple[int, int, int, int],
    text_color: Tuple[int, int, int, int],
    border_color: Optional[Tuple[int, int, int, int]] = None,
    border_width: int = 2,
    pad_x: int = 24,
    height: int = 46,
) -> int:
    """Draw an anti-aliased pill badge and return its total width."""
    tmp_draw = ImageDraw.Draw(canvas)
    tb = tmp_draw.textbbox((0, 0), text, font=font)
    tw = tb[2] - tb[0]
    th = tb[3] - tb[1]
    width = tw + pad_x * 2

    pill_2x = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(pill_2x)
    pdraw.rounded_rectangle(
        (0, 0, width * 2 - 1, height * 2 - 1),
        radius=height,
        fill=fill,
        outline=border_color,
        width=border_width * 2 if border_color else 0,
    )
    pill = pill_2x.resize((width, height), Image.Resampling.LANCZOS)
    safe_alpha_composite(canvas, pill, (x, y))

    tdraw = ImageDraw.Draw(canvas)
    tx = x + (width - tw) // 2 - tb[0]
    ty = y + (height - th) // 2 - tb[1]
    tdraw.text((tx, ty), text, font=font, fill=text_color)
    return width


def create_tilted_glow_poster(
    poster_img: Image.Image,
    accent_hex: str,
    target_w: int = 510,
    target_h: int = 740,
    radius: int = 26,
    tilt_deg: float = -3.4,
) -> Image.Image:
    """Build a lightweight anti-aliased rounded poster with neon outer glow, border, shadow, and tilt."""
    accent_rgb = hex_to_rgb(accent_hex)
    pad = 64

    fitted = fit_cover(poster_img, target_w, target_h)
    rounded = round_corners(fitted, radius)

    card_w = target_w + pad * 2
    card_h = target_h + pad * 2
    card = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))

    # Dark drop shadow behind poster.
    shadow_layer = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow_layer)
    sdraw.rounded_rectangle(
        (pad - 4, pad + 14, pad + target_w + 4, pad + target_h + 22),
        radius=radius,
        fill=(0, 0, 0, 200),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(22))
    card.alpha_composite(shadow_layer)

    # Outer neon glow passes.
    for blur_r, alpha_v in ((22, 120), (8, 175)):
        glow = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.rounded_rectangle(
            (pad - 3, pad - 3, pad + target_w + 3, pad + target_h + 3),
            radius=radius + 3,
            outline=(*accent_rgb, alpha_v),
            width=10,
        )
        glow = glow.filter(ImageFilter.GaussianBlur(blur_r))
        card.alpha_composite(glow)

    # Paste rounded poster and draw crisp 2x anti-aliased border.
    card.alpha_composite(rounded, (pad, pad))

    border_2x = Image.new("RGBA", (target_w * 2, target_h * 2), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(border_2x)
    bdraw.rounded_rectangle(
        (0, 0, target_w * 2 - 1, target_h * 2 - 1),
        radius=radius * 2,
        outline=(*accent_rgb, 248),
        width=9,
    )
    border = border_2x.resize((target_w, target_h), Image.Resampling.LANCZOS)
    card.alpha_composite(border, (pad, pad))

    return card.rotate(tilt_deg, resample=Image.Resampling.BICUBIC, expand=True)
