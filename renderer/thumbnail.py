from pathlib import Path
from typing import Any, Dict, Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from renderer.helpers import (
    add_drop_shadow,
    create_tilted_glow_poster,
    draw_pill,
    draw_play_triangle,
    draw_star,
    ensure_light_logo,
    fit_cover,
    hex_to_rgb,
    load_font,
    safe_alpha_composite,
    wrap_text,
)


def _build_background(
    width: int,
    height: int,
    backdrop_img: Optional[Image.Image],
    accent_rgb: tuple,
) -> Image.Image:
    base = Image.new("RGBA", (width, height), (10, 14, 12, 255))

    if backdrop_img is not None:
        bg = fit_cover(backdrop_img.convert("RGBA"), width, height)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=30))
        bg = ImageEnhance.Brightness(bg).enhance(0.24)
        bg = ImageEnhance.Color(bg).enhance(0.65)
        base.alpha_composite(bg)

    # Diagonal ambient accent light beams matching reference aesthetic.
    beams = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(beams)
    bdraw.polygon([(220, 0), (540, 0), (260, height), (-60, height)], fill=(*accent_rgb, 24))
    bdraw.polygon([(620, 0), (880, 0), (520, height), (280, height)], fill=(*accent_rgb, 15))
    bdraw.ellipse((-120, 120, 860, 1060), fill=(*accent_rgb, 28))
    beams = beams.filter(ImageFilter.GaussianBlur(radius=85))
    base.alpha_composite(beams)

    # Right-side dark contrast gradient so typography & metadata pop sharply.
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for x in range(0, width, 4):
        t = x / width
        alpha = int(45 + 145 * (t ** 1.35))
        odraw.rectangle((x, 0, x + 4, height), fill=(8, 12, 10, min(210, alpha)))
    base.alpha_composite(overlay)

    return base


def _draw_logo_or_title(
    canvas: Image.Image,
    anime: Dict[str, Any],
    logo_img: Optional[Image.Image],
    x: int,
    y_top: int,
    max_w: int,
    max_h: int,
) -> int:
    """Draw official TMDB transparent logo or fallback bold typography. Returns bottom Y."""
    if logo_img is not None:
        clean_logo = ensure_light_logo(logo_img)
        lw, lh = clean_logo.size
        if lw > 0 and lh > 0:
            scale = min(max_w / lw, max_h / lh)
            new_w = max(1, int(round(lw * scale)))
            new_h = max(1, int(round(lh * scale)))
            resized = clean_logo.resize((new_w, new_h), Image.Resampling.LANCZOS)
            shadowed = add_drop_shadow(resized, offset=(0, 6), blur=12, opacity=170)
            pad_x = (shadowed.width - new_w) // 2
            pad_y = (shadowed.height - new_h) // 2
            pos_y = y_top + max(0, (max_h - new_h) // 2) - pad_y
            safe_alpha_composite(canvas, shadowed, (x - pad_x, pos_y))
            return y_top + max_h

    # Fallback bold title typography when TMDB has no transparent PNG logo.
    title_text = (anime.get("title") or "Unknown Anime").upper()
    draw = ImageDraw.Draw(canvas)
    for font_size in (84, 72, 62, 52):
        font = load_font("extrabold", font_size)
        lines = wrap_text(draw, title_text, font, max_w, max_lines=2)
        line_h = int(font_size * 1.12)
        total_h = len(lines) * line_h
        if total_h <= max_h or font_size == 52:
            cur_y = y_top + max(0, (max_h - total_h) // 2)
            for line in lines:
                draw.text((x + 2, cur_y + 4), line, font=font, fill=(0, 0, 0, 175))
                draw.text((x, cur_y), line, font=font, fill=(248, 250, 252, 255))
                cur_y += line_h
            return y_top + max_h
    return y_top + max_h


def _draw_metadata_bar(
    canvas: Image.Image,
    x: int,
    y: int,
    width: int,
    height: int,
    rating: str,
    runtime: str,
    language: str,
    rated: str,
) -> None:
    # 2x supersampled glassmorphic rounded bar.
    bar_2x = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(bar_2x)
    bdraw.rounded_rectangle(
        (0, 0, width * 2 - 1, height * 2 - 1),
        radius=44,
        fill=(255, 255, 255, 16),
        outline=(255, 255, 255, 48),
        width=4,
    )
    bar = bar_2x.resize((width, height), Image.Resampling.LANCZOS)
    safe_alpha_composite(canvas, bar, (x, y))

    draw = ImageDraw.Draw(canvas)
    col_w = width / 4.0
    label_font = load_font("semibold", 15)
    val_font = load_font("bold", 33)

    # Vertical dividers between 4 columns.
    for i in range(1, 4):
        dx = int(x + col_w * i)
        draw.line([(dx, y + 24), (dx, y + height - 24)], fill=(255, 255, 255, 48), width=2)

    columns = [
        ("RATING", rating, True),
        ("RUNTIME", runtime, False),
        ("LANGUAGE", language, False),
        ("RATED", rated, False),
    ]

    for idx, (label, value, has_star) in enumerate(columns):
        cx = int(x + col_w * idx + col_w / 2)
        lb = draw.textbbox((0, 0), label, font=label_font)
        lw = lb[2] - lb[0]
        draw.text((cx - lw // 2 - lb[0], y + 20), label, font=label_font, fill=(165, 178, 171, 235))

        # Fit value text cleanly if long.
        cur_font = val_font
        vb = draw.textbbox((0, 0), value, font=cur_font)
        if (vb[2] - vb[0]) > (col_w - 34):
            cur_font = load_font("bold", 26)
            vb = draw.textbbox((0, 0), value, font=cur_font)

        vw = vb[2] - vb[0]
        val_y = y + 50 - vb[1]
        if has_star:
            star_gap = 12
            star_r = 14
            total_w = star_r * 2 + star_gap + vw
            start_x = cx - total_w // 2
            draw_star(draw, start_x + star_r, y + 66, star_r, star_r * 0.45, (250, 204, 21, 255))
            draw.text((start_x + star_r * 2 + star_gap - vb[0], val_y), value, font=cur_font, fill=(248, 250, 252, 255))
        else:
            draw.text((cx - vw // 2 - vb[0], val_y), value, font=cur_font, fill=(248, 250, 252, 255))


def _draw_cta_button(
    canvas: Image.Image,
    x: int,
    y: int,
    width: int,
    height: int,
    text: str,
    accent_rgb: tuple,
) -> None:
    # Subtle outer accent glow beneath CTA button.
    glow = Image.new("RGBA", (width + 80, height + 80), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.rounded_rectangle((40, 40, 40 + width, 40 + height), radius=24, fill=(*accent_rgb, 80))
    glow = glow.filter(ImageFilter.GaussianBlur(24))
    safe_alpha_composite(canvas, glow, (x - 40, y - 34))

    # Crisp 2x supersampled CTA gradient pill.
    btn_2x = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(btn_2x)
    top_col = tuple(min(255, c + 16) for c in accent_rgb)
    bot_col = tuple(max(0, c - 24) for c in accent_rgb)
    for row in range(height * 2):
        t = row / (height * 2)
        r = int(top_col[0] * (1 - t) + bot_col[0] * t)
        g = int(top_col[1] * (1 - t) + bot_col[1] * t)
        b = int(top_col[2] * (1 - t) + bot_col[2] * t)
        bdraw.line([(0, row), (width * 2, row)], fill=(r, g, b, 255))

    # Mask rounded corners.
    mask_2x = Image.new("L", (width * 2, height * 2), 0)
    mdraw = ImageDraw.Draw(mask_2x)
    mdraw.rounded_rectangle((0, 0, width * 2 - 1, height * 2 - 1), radius=44, fill=255)
    btn_2x.putalpha(mask_2x)
    btn = btn_2x.resize((width, height), Image.Resampling.LANCZOS)
    safe_alpha_composite(canvas, btn, (x, y))

    draw = ImageDraw.Draw(canvas)
    cta_font = load_font("extrabold", 29)
    label = (text or "DOWNLOAD NOW").upper()
    tb = draw.textbbox((0, 0), label, font=cta_font)
    tw = tb[2] - tb[0]
    th = tb[3] - tb[1]
    icon_size = 24
    gap = 18
    total_w = icon_size + gap + tw
    start_x = x + (width - total_w) // 2
    cy = y + height // 2

    dark_ink = (8, 18, 12, 255)
    draw_play_triangle(draw, start_x + icon_size * 0.45, cy, icon_size, dark_ink)
    draw.text((start_x + icon_size + gap - tb[0], y + (height - th) // 2 - tb[1]), label, font=cta_font, fill=dark_ink)


def render_thumbnail(
    anime: Dict[str, Any],
    template: Dict[str, Any],
    poster_img: Optional[Image.Image],
    backdrop_img: Optional[Image.Image],
    logo_img: Optional[Image.Image],
    output_path: Path,
    season_override: Optional[str] = None,
    language_override: Optional[str] = None,
) -> Path:
    """Render the 1920x1080 ToonFlix-style anime thumbnail matching the reference layout."""
    width, height = 1920, 1080
    accent_hex = template.get("accent_color", "#42E66C")
    accent_rgb = hex_to_rgb(accent_hex)

    canvas = _build_background(width, height, backdrop_img or poster_img, accent_rgb)
    draw = ImageDraw.Draw(canvas)

    # Top-right watermark handle.
    watermark = (template.get("watermark") or "@ToonFlix_Hindi").strip()
    if watermark:
        wm_font = load_font("bold", 34)
        wb = draw.textbbox((0, 0), watermark, font=wm_font)
        wm_x = 1828 - (wb[2] - wb[0]) - wb[0]
        draw.text((wm_x + 1, 53), watermark, font=wm_font, fill=(0, 0, 0, 150))
        draw.text((wm_x, 51), watermark, font=wm_font, fill=(242, 246, 244, 245))

    # Left glowing tilted poster.
    if poster_img is not None:
        tilted_poster = create_tilted_glow_poster(
            poster_img,
            accent_hex=accent_hex,
            target_w=510,
            target_h=740,
            radius=26,
            tilt_deg=-3.4,
        )
        px = 420 - tilted_poster.width // 2
        py = 548 - tilted_poster.height // 2
        safe_alpha_composite(canvas, tilted_poster, (px, py))

    # Right side layout coordinates.
    right_x = 930
    right_w = 898

    # Badges row.
    badge_font = load_font("bold", 21)
    fmt = anime.get("format", "TV")
    badge_cfg = (template.get("badge_label") or "AUTO").upper()
    primary_badge = "MOVIE" if (badge_cfg == "AUTO" and fmt == "MOVIE") else ("ANIME" if badge_cfg == "AUTO" else badge_cfg)

    if season_override:
        season_badge = season_override.upper()
    elif fmt == "MOVIE":
        season_badge = "MOVIE"
    elif anime.get("season_number"):
        season_badge = f"SEASON {anime['season_number']}"
    elif anime.get("episodes"):
        season_badge = f"{anime['episodes']} EPS"
    else:
        season_badge = "SEASON 1"

    year_badge = str(anime.get("year") or "N/A")
    status_badge = str(anime.get("status") or "COMPLETED").upper()

    cur_x = right_x
    badge_y = 148
    w1 = draw_pill(
        canvas, cur_x, badge_y, primary_badge, badge_font,
        fill=(*accent_rgb, 255), text_color=(8, 18, 11, 255),
        pad_x=24, height=44,
    )
    cur_x += w1 + 14

    for text in (season_badge, year_badge, status_badge):
        bw = draw_pill(
            canvas, cur_x, badge_y, text, badge_font,
            fill=(255, 255, 255, 16), text_color=(236, 242, 239, 255),
            border_color=(255, 255, 255, 65), border_width=2,
            pad_x=22, height=44,
        )
        cur_x += bw + 14

    # Title Logo or stylized title.
    logo_bottom = _draw_logo_or_title(
        canvas, anime, logo_img,
        x=right_x, y_top=214, max_w=780, max_h=214,
    )

    # 4-Column Glassmorphic Metadata Bar.
    rating_val = anime.get("tmdb_rating") or anime.get("score_10") or "N/A"
    rating_str = f"{rating_val}" if rating_val != "N/A" else "N/A"
    runtime_min = anime.get("runtime") or anime.get("duration")
    runtime_str = f"{runtime_min}m" if runtime_min else "24m"

    tpl_lang = (template.get("language_override") or "AUTO").strip()
    if language_override:
        lang_str = language_override
    elif tpl_lang.upper() != "AUTO":
        lang_str = tpl_lang
    else:
        lang_str = anime.get("language") or "Japanese"

    rated_str = anime.get("rated") or "TV-14"

    meta_y = max(462, logo_bottom + 24)
    _draw_metadata_bar(
        canvas, right_x, meta_y, right_w, 112,
        rating=rating_str, runtime=runtime_str, language=lang_str, rated=rated_str,
    )

    # Genre Pills Row.
    genres = (anime.get("genres") or ["Anime"])[:4]
    genre_font = load_font("medium", 22)
    gx = right_x
    gy = meta_y + 142
    for gname in genres:
        gw = draw_pill(
            canvas, gx, gy, gname, genre_font,
            fill=(*accent_rgb, 24), text_color=(232, 240, 235, 255),
            border_color=(*accent_rgb, 185), border_width=2,
            pad_x=24, height=44,
        )
        if gx + gw > right_x + right_w:
            break
        gx += gw + 14

    # 3-Line Synopsis.
    draw = ImageDraw.Draw(canvas)
    syn_font = load_font("regular", 27)
    syn_y = gy + 74
    lines = wrap_text(draw, anime.get("description") or "", syn_font, right_w, max_lines=3)
    for line in lines:
        draw.text((right_x, syn_y), line, font=syn_font, fill=(203, 213, 208, 245))
        syn_y += 40

    # Bottom-Right CTA Button.
    _draw_cta_button(
        canvas, right_x, 916, right_w, 102,
        text=template.get("cta_text") or "DOWNLOAD NOW",
        accent_rgb=accent_rgb,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(output_path, format="JPEG", quality=95, subsampling=0)
    return output_path
