from pathlib import Path
from typing import Any, Dict, Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from renderer.helpers import (
    add_drop_shadow,
    draw_pill,
    ensure_light_logo,
    fit_cover,
    hex_to_rgb,
    load_font,
    round_corners,
    safe_alpha_composite,
    wrap_text,
)


def _draw_glass_box(
    canvas: Image.Image,
    x: int,
    y: int,
    w: int,
    h: int,
    radius: int = 24,
    fill: tuple = (255, 255, 255, 13),
    outline: tuple = (255, 255, 255, 38),
) -> None:
    box_2x = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(box_2x)
    bdraw.rounded_rectangle(
        (0, 0, w * 2 - 1, h * 2 - 1),
        radius=radius * 2,
        fill=fill,
        outline=outline,
        width=3,
    )
    box = box_2x.resize((w, h), Image.Resampling.LANCZOS)
    safe_alpha_composite(canvas, box, (x, y))


def render_info_card(
    anime: Dict[str, Any],
    template: Dict[str, Any],
    poster_img: Optional[Image.Image],
    backdrop_img: Optional[Image.Image],
    logo_img: Optional[Image.Image],
    output_path: Path,
    season_override: Optional[str] = None,
    language_override: Optional[str] = None,
) -> Path:
    """Render a 1200x1500 bento-grid Designer Information Card image."""
    W, H = 1200, 1500
    accent_hex = template.get("accent_color", "#42E66C")
    accent_rgb = hex_to_rgb(accent_hex)

    canvas = Image.new("RGBA", (W, H), (10, 14, 12, 255))

    # Top hero banner backdrop (top 480px) with smooth vertical fade.
    banner_src = backdrop_img or poster_img
    if banner_src is not None:
        banner = fit_cover(banner_src.convert("RGBA"), W, 500)
        banner = banner.filter(ImageFilter.GaussianBlur(radius=10))
        banner = ImageEnhance.Brightness(banner).enhance(0.45)
        mask = Image.new("L", (W, 500), 255)
        mdraw = ImageDraw.Draw(mask)
        for row in range(500):
            alpha = int(235 * max(0.0, 1.0 - (row / 500.0) ** 1.3))
            mdraw.line([(0, row), (W, row)], fill=alpha)
        banner.putalpha(mask)
        canvas.alpha_composite(banner, (0, 0))

    # Ambient top-right accent glow.
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((650, -180, 1340, 500), fill=(*accent_rgb, 42))
    gdraw.ellipse((-180, 950, 420, 1550), fill=(*accent_rgb, 24))
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    canvas.alpha_composite(glow)

    draw = ImageDraw.Draw(canvas)
    pad_x = 64

    # Top Header Bar.
    watermark = (template.get("watermark") or "@ToonFlix_Hindi").strip()
    wm_font = load_font("bold", 28)
    draw.text((pad_x, 46), watermark, font=wm_font, fill=(242, 247, 244, 245))

    draw_pill(
        canvas, W - pad_x - 236, 40, "ANILIST × TMDB", load_font("bold", 18),
        fill=(*accent_rgb, 34), text_color=(*accent_rgb, 255),
        border_color=(*accent_rgb, 160), border_width=2,
        pad_x=22, height=40,
    )

    # Hero Poster + Title Area.
    hero_y = 128
    poster_w, poster_h = 310, 448
    if poster_img is not None:
        fitted = fit_cover(poster_img.convert("RGBA"), poster_w, poster_h)
        rounded = round_corners(fitted, 22)
        shadowed = add_drop_shadow(rounded, offset=(0, 12), blur=22, opacity=185)
        spad = (shadowed.width - poster_w) // 2
        safe_alpha_composite(canvas, shadowed, (pad_x - spad, hero_y - spad))
        pdraw = ImageDraw.Draw(canvas)
        pdraw.rounded_rectangle(
            (pad_x, hero_y, pad_x + poster_w, hero_y + poster_h),
            radius=22,
            outline=(*accent_rgb, 220),
            width=3,
        )

    info_x = pad_x + poster_w + 42
    info_w = W - info_x - pad_x

    # Studio & Format Pills.
    fmt_label = anime.get("format", "TV")
    if season_override:
        fmt_label = f"{fmt_label} • {season_override.upper()}"
    w_fmt = draw_pill(
        canvas, info_x, hero_y + 6, fmt_label, load_font("bold", 18),
        fill=(*accent_rgb, 255), text_color=(8, 18, 12, 255),
        pad_x=20, height=38,
    )
    studio_txt = (anime.get("studio") or "ANIME STUDIO").upper()[:24]
    draw_pill(
        canvas, info_x + w_fmt + 12, hero_y + 6, studio_txt, load_font("semibold", 18),
        fill=(255, 255, 255, 18), text_color=(232, 238, 235, 255),
        border_color=(255, 255, 255, 55), border_width=2,
        pad_x=20, height=38,
    )

    # Logo or Title.
    title_y = hero_y + 68
    if logo_img is not None:
        clean_logo = ensure_light_logo(logo_img)
        lw, lh = clean_logo.size
        if lw > 0 and lh > 0:
            scale = min(info_w / lw, 160 / lh)
            nw, nh = max(1, int(lw * scale)), max(1, int(lh * scale))
            resized = clean_logo.resize((nw, nh), Image.Resampling.LANCZOS)
            shadowed = add_drop_shadow(resized, offset=(0, 4), blur=10, opacity=150)
            lpad_x = (shadowed.width - nw) // 2
            lpad_y = (shadowed.height - nh) // 2
            safe_alpha_composite(canvas, shadowed, (info_x - lpad_x, title_y - lpad_y))
            after_title_y = title_y + nh + 22
        else:
            after_title_y = title_y + 40
    else:
        tfont = load_font("extrabold", 46)
        tlines = wrap_text(draw, anime.get("title") or "Unknown", tfont, info_w, max_lines=3)
        cur_y = title_y
        for line in tlines:
            draw.text((info_x, cur_y), line, font=tfont, fill=(248, 250, 252, 255))
            cur_y += 54
        after_title_y = cur_y + 12

    # Romaji / Native subtitle.
    sub_title = anime.get("title_romaji") or anime.get("title_english") or ""
    if sub_title and sub_title.lower() != (anime.get("title") or "").lower():
        sfont = load_font("medium", 23)
        slines = wrap_text(draw, sub_title, sfont, info_w, max_lines=2)
        for line in slines:
            draw.text((info_x, after_title_y), line, font=sfont, fill=(162, 176, 169, 235))
            after_title_y += 32

    # Tagline if available.
    tagline = anime.get("tagline") or ""
    if tagline and after_title_y < hero_y + poster_h - 40:
        tg_font = load_font("regular", 20)
        tglines = wrap_text(draw, f'"{tagline}"', tg_font, info_w, max_lines=2)
        after_title_y += 8
        for line in tglines:
            draw.text((info_x, after_title_y), line, font=tg_font, fill=(*accent_rgb, 225))
            after_title_y += 28

    # 6-Card Bento Metadata Grid.
    grid_y = hero_y + poster_h + 44
    cols, rows = 3, 2
    gap = 20
    card_w = (W - pad_x * 2 - gap * (cols - 1)) // cols
    card_h = 122

    tpl_lang = (template.get("language_override") or "AUTO").strip()
    lang_val = language_override or (tpl_lang if tpl_lang.upper() != "AUTO" else (anime.get("language") or "Japanese"))
    eps_val = f"{anime['episodes']} Eps" if anime.get("episodes") else "Ongoing"
    dur_val = f"{anime.get('runtime') or anime.get('duration') or 24} min"
    al_score = f"{anime['score_10']}/10" if anime.get("score_10") else "N/A"
    tmdb_score = f"{anime['tmdb_rating']}/10" if anime.get("tmdb_rating") else "N/A"
    year_val = str(anime.get("year") or "N/A")
    status_val = str(anime.get("status") or "COMPLETED").title()
    rated_val = str(anime.get("rated") or "TV-14")

    cards_data = [
        ("ANILIST SCORE", al_score, True),
        ("TMDB RATING", tmdb_score, True),
        ("EPISODES", eps_val, False),
        ("RELEASED", f"{year_val} • {status_val}", False),
        ("RUNTIME • RATED", f"{dur_val} • {rated_val}", False),
        ("AUDIO / LANGUAGE", lang_val, False),
    ]

    lbl_font = load_font("semibold", 16)
    val_font = load_font("bold", 28)

    for idx, (lbl, val, is_accent) in enumerate(cards_data):
        r = idx // cols
        c = idx % cols
        cx = pad_x + c * (card_w + gap)
        cy = grid_y + r * (card_h + gap)
        _draw_glass_box(canvas, cx, cy, card_w, card_h, radius=20)
        draw = ImageDraw.Draw(canvas)
        draw.text((cx + 24, cy + 24), lbl, font=lbl_font, fill=(148, 163, 155, 230))
        vcol = (*accent_rgb, 255) if is_accent else (246, 250, 248, 255)
        vfont = val_font
        vb = draw.textbbox((0, 0), val, font=vfont)
        if vb[2] - vb[0] > card_w - 48:
            vfont = load_font("bold", 22)
        draw.text((cx + 24, cy + 58), val, font=vfont, fill=vcol)

    # Genres Strip.
    genre_y = grid_y + rows * (card_h + gap) + 18
    gx = pad_x
    gfont = load_font("medium", 21)
    for gname in (anime.get("genres") or ["Anime"])[:5]:
        gw = draw_pill(
            canvas, gx, genre_y, gname, gfont,
            fill=(*accent_rgb, 22), text_color=(234, 242, 238, 255),
            border_color=(*accent_rgb, 175), border_width=2,
            pad_x=22, height=44,
        )
        if gx + gw > W - pad_x:
            break
        gx += gw + 14

    # Synopsis Glass Card.
    syn_box_y = genre_y + 74
    syn_box_h = 310
    _draw_glass_box(canvas, pad_x, syn_box_y, W - pad_x * 2, syn_box_h, radius=24)
    draw = ImageDraw.Draw(canvas)
    draw.text((pad_x + 30, syn_box_y + 26), "SYNOPSIS & OVERVIEW", font=load_font("bold", 18), fill=(*accent_rgb, 240))
    syn_font = load_font("regular", 25)
    syn_lines = wrap_text(draw, anime.get("description") or "", syn_font, W - pad_x * 2 - 60, max_lines=5)
    sy = syn_box_y + 66
    for line in syn_lines:
        draw.text((pad_x + 30, sy), line, font=syn_font, fill=(210, 220, 215, 245))
        sy += 38

    # Designer Footer Bar.
    footer_y = H - 92
    draw.line([(pad_x, footer_y), (W - pad_x, footer_y)], fill=(255, 255, 255, 34), width=2)
    draw.text(
        (pad_x, footer_y + 26),
        f"DESIGNER INFORMATION CARD  •  {watermark}",
        font=load_font("semibold", 20),
        fill=(156, 170, 163, 220),
    )
    src_txt = f"AL #{anime.get('anilist_id') or '-'}  •  TMDB #{anime.get('tmdb_id') or '-'}"
    sb = draw.textbbox((0, 0), src_txt, font=load_font("semibold", 20))
    draw.text(
        (W - pad_x - (sb[2] - sb[0]), footer_y + 26),
        src_txt,
        font=load_font("semibold", 20),
        fill=(*accent_rgb, 220),
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(output_path, format="JPEG", quality=95, subsampling=0)
    return output_path
