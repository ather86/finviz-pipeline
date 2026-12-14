"""
FinViz Pipeline — Premium Infographic Post-Processor (v3).

Produces LinkedIn / presentation-quality visuals inspired by stock-image
infographics:
  • Rich multi-stop gradient backgrounds with depth
  • Frosted-glass / glassmorphism card for the diagram
  • Decorative geometric accent shapes for visual interest
  • Elegant spaced typography with soft shadow
  • Professional vignette & inner glow
  • Corner accents, step indicators, pagination
"""

from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
from pathlib import Path
from typing import Optional, Tuple
import logging
import math
import random


class PostProcessor:
    """Premium infographic post-processor for Mermaid diagram PNGs."""

    # ------------------------------------------------------------------ #
    #  LIGHT THEME — airy, clean, subtle 3D depth
    # ------------------------------------------------------------------ #
    LIGHT = {
        # Multi-stop background
        "bg_stops": [
            (0.00, (232, 238, 248)),   # Cool white-blue
            (0.35, (220, 230, 248)),   # Light periwinkle
            (0.70, (212, 224, 245)),   # Soft blue
            (1.00, (200, 216, 240)),   # Muted lavender-blue
        ],
        # Header
        "header_stops": [
            (0.0, (16, 28, 65)),       # Deep navy
            (0.5, (24, 48, 100)),
            (1.0, (32, 60, 120)),      # Rich blue
        ],
        "header_glow_color": (80, 130, 220),
        "header_glow_alpha": 30,
        "title_color": (255, 255, 255),
        "title_shadow_color": (0, 0, 0, 100),
        # Accent line
        "accent_left": (60, 140, 230),
        "accent_right": (200, 170, 55),
        # Chip / subtitle
        "chip_bg": (240, 244, 252, 220),
        "chip_text": (60, 75, 110),
        "chip_border": (200, 215, 240),
        # Card (glassmorphism)
        "card_bg": (255, 255, 255, 240),
        "card_border": (210, 222, 242),
        "card_shadow_color": (30, 50, 100, 40),
        "card_radius": 20,
        "card_inner_glow": (220, 235, 255, 50),
        # Decorative shapes
        "deco_colors": [
            (60, 140, 230, 8),
            (200, 170, 55, 6),
            (100, 180, 220, 6),
            (180, 120, 200, 5),
        ],
        # Corner accents
        "corner_accent_color": (200, 170, 55, 140),
        # Step indicators
        "step_active": (52, 130, 215),
        "step_done": (190, 208, 235),
        "step_pending_border": (170, 190, 220),
        "step_text_active": (255, 255, 255),
        "step_text_done": (100, 125, 165),
        "step_text_pending": (170, 190, 220),
        "step_connector": (200, 215, 240),
        "step_connector_done": (140, 170, 210),
        # Dots
        "dot_active": (52, 130, 215),
        "dot_inactive": (210, 222, 240),
        "dot_ring": (120, 160, 215),
        # Badge
        "badge_bg": (200, 170, 55),
        "badge_text": (255, 255, 255),
        # Footer
        "footer_line": (200, 215, 240),
        "footer_text": (140, 160, 195),
        # Vignette
        "vignette_strength": 0.12,
        "vignette_color": (20, 30, 60),
    }

    # ------------------------------------------------------------------ #
    #  DARK THEME — dramatic, high-contrast, fintech neon
    # ------------------------------------------------------------------ #
    DARK = {
        "bg_stops": [
            (0.00, (8, 12, 24)),
            (0.35, (12, 18, 36)),
            (0.70, (16, 22, 42)),
            (1.00, (10, 16, 32)),
        ],
        "header_stops": [
            (0.0, (12, 20, 50)),
            (0.5, (18, 36, 85)),
            (1.0, (24, 48, 110)),
        ],
        "header_glow_color": (60, 120, 240),
        "header_glow_alpha": 22,
        "title_color": (235, 242, 255),
        "title_shadow_color": (0, 0, 0, 150),
        "accent_left": (70, 140, 250),
        "accent_right": (230, 190, 50),
        "chip_bg": (18, 24, 44, 220),
        "chip_text": (160, 180, 215),
        "chip_border": (40, 55, 85),
        "card_bg": (14, 18, 32, 230),
        "card_border": (40, 58, 95),
        "card_shadow_color": (0, 0, 0, 70),
        "card_radius": 20,
        "card_inner_glow": (40, 70, 140, 35),
        "deco_colors": [
            (60, 120, 240, 6),
            (230, 190, 50, 4),
            (80, 200, 220, 5),
            (160, 90, 210, 4),
        ],
        "corner_accent_color": (230, 190, 50, 100),
        "step_active": (70, 140, 250),
        "step_done": (35, 50, 80),
        "step_pending_border": (50, 65, 95),
        "step_text_active": (240, 245, 255),
        "step_text_done": (90, 110, 150),
        "step_text_pending": (60, 75, 105),
        "step_connector": (35, 50, 80),
        "step_connector_done": (50, 75, 120),
        "dot_active": (70, 140, 250),
        "dot_inactive": (30, 42, 65),
        "dot_ring": (60, 100, 170),
        "badge_bg": (230, 190, 50),
        "badge_text": (20, 15, 0),
        "footer_line": (35, 50, 80),
        "footer_text": (80, 100, 140),
        "vignette_strength": 0.22,
        "vignette_color": (0, 0, 0),
    }

    LINKEDIN_WIDTH = 1200

    def __init__(self, title: str = "", subtitle: str = "FinViz Pipeline",
                 target_width: int = 1200):
        self.title = title
        self.subtitle = subtitle
        self.target_width = target_width
        self.logger = logging.getLogger(__name__)

    def _p(self, theme: str) -> dict:
        return self.DARK if theme == "dark" else self.LIGHT

    # ------------------------------------------------------------------ #
    #  Font helpers
    # ------------------------------------------------------------------ #

    def _font(self, size: int, bold: bool = False,
              light: bool = False) -> ImageFont.FreeTypeFont:
        if light:
            names = ["segoeuil.ttf", "segoeui.ttf", "arial.ttf"]
        elif bold:
            names = ["segoeuib.ttf", "arialbd.ttf"]
        else:
            names = ["segoeui.ttf", "arial.ttf"]
        for n in names:
            try:
                return ImageFont.truetype(n, size)
            except (OSError, IOError):
                continue
        return ImageFont.load_default()

    def _text_bbox(self, draw, text, font):
        bb = draw.textbbox((0, 0), text, font=font)
        return bb[2] - bb[0], bb[3] - bb[1]

    # ------------------------------------------------------------------ #
    #  Drawing primitives — multi-stop gradients, shapes, etc.
    # ------------------------------------------------------------------ #

    def _multistop_gradient(self, w: int, h: int,
                            stops: list) -> Image.Image:
        """Vertical gradient with multiple color stops and smoothstep."""
        img = Image.new('RGB', (w, h))
        draw = ImageDraw.Draw(img)
        for y in range(h):
            t = y / max(h - 1, 1)
            c = stops[-1][1]
            for i in range(len(stops) - 1):
                t0, c0 = stops[i]
                t1, c1 = stops[i + 1]
                if t0 <= t <= t1:
                    lt = (t - t0) / max(t1 - t0, 1e-9)
                    lt = lt * lt * (3 - 2 * lt)  # smoothstep
                    c = tuple(int(c0[j] + (c1[j] - c0[j]) * lt)
                              for j in range(3))
                    break
            draw.line([(0, y), (w, y)], fill=c)
        return img

    def _horiz_gradient(self, w: int, h: int,
                        left: Tuple, right: Tuple) -> Image.Image:
        """Horizontal gradient bar (RGB)."""
        img = Image.new('RGB', (w, h))
        draw = ImageDraw.Draw(img)
        for x in range(w):
            t = x / max(w - 1, 1)
            r = int(left[0] + (right[0] - left[0]) * t)
            g = int(left[1] + (right[1] - left[1]) * t)
            b = int(left[2] + (right[2] - left[2]) * t)
            draw.line([(x, 0), (x, h)], fill=(r, g, b))
        return img

    def _radial_glow(self, size: Tuple, center: Tuple,
                     radius: int, color: Tuple, alpha: int) -> Image.Image:
        """Soft radial glow on transparent layer."""
        glow = Image.new('RGBA', size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(glow)
        cx, cy = center
        for r in range(radius, 0, -3):
            ratio = r / radius
            a = int(alpha * (1 - ratio) ** 2)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                         fill=(*color[:3], a))
        return glow.filter(ImageFilter.GaussianBlur(radius // 5 + 1))

    def _composite_rgba(self, canvas: Image.Image,
                        overlay: Image.Image) -> Image.Image:
        """Alpha-composite an RGBA overlay onto an RGB canvas, return RGB."""
        c = canvas.convert('RGBA')
        c = Image.alpha_composite(c, overlay)
        return c.convert('RGB')

    # ------------------------------------------------------------------ #
    #  Vignette
    # ------------------------------------------------------------------ #

    def _vignette(self, w: int, h: int, strength: float,
                  color: Tuple) -> Image.Image:
        """Radial vignette — dark corners add depth-of-field feel."""
        vig = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(vig)
        steps = 40
        for i in range(steps):
            ratio = i / steps
            alpha = int(255 * strength * (ratio ** 2))
            margin = int((1.0 - ratio) * min(w, h) * 0.5)
            if margin <= 0:
                draw.rectangle([0, 0, w, h], fill=(*color[:3], alpha))
            else:
                draw.rectangle([0, 0, w, margin], fill=(*color[:3], alpha))
                draw.rectangle([0, h - margin, w, h], fill=(*color[:3], alpha))
                draw.rectangle([0, margin, margin, h - margin],
                               fill=(*color[:3], alpha))
                draw.rectangle([w - margin, margin, w, h - margin],
                               fill=(*color[:3], alpha))
        return vig.filter(ImageFilter.GaussianBlur(radius=50))

    def _apply_vignette(self, canvas: Image.Image, p: dict) -> Image.Image:
        w, h = canvas.size
        vig = self._vignette(w, h, p["vignette_strength"], p["vignette_color"])
        return self._composite_rgba(canvas, vig)

    # ------------------------------------------------------------------ #
    #  Professional diagram enhancement
    # ------------------------------------------------------------------ #

    def _enhance_diagram(self, diagram: Image.Image,
                         saturation: float = 1.12,
                         contrast: float = 1.06,
                         sharpness: float = 1.15) -> Image.Image:
        """Subtle color/contrast/sharpness boost so diagram pops."""
        from PIL import ImageEnhance
        img = ImageEnhance.Color(diagram).enhance(saturation)
        img = ImageEnhance.Contrast(img).enhance(contrast)
        img = ImageEnhance.Sharpness(img).enhance(sharpness)
        return img

    def _add_subtle_grain(self, canvas: Image.Image,
                          opacity: int = 5) -> Image.Image:
        """Very light film grain adds analog depth-of-field feel."""
        w, h = canvas.size
        grain = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        pixels = grain.load()
        rng = random.Random(7)
        for y in range(0, h, 3):
            for x in range(0, w, 3):
                v = rng.randint(-opacity, opacity)
                if v > 0:
                    pixels[x, y] = (255, 255, 255, v)
                else:
                    pixels[x, y] = (0, 0, 0, abs(v))
        grain = grain.filter(ImageFilter.GaussianBlur(radius=1))
        return self._composite_rgba(canvas, grain)

    def _diagram_edge_glow(self, diagram: Image.Image,
                           color: Tuple,
                           intensity: float = 0.25) -> Image.Image:
        """Soft glow derived from diagram edges for a premium halo effect."""
        gray = diagram.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        edges = edges.point(lambda p: 255 if p > 35 else 0)
        glow_mask = edges.filter(ImageFilter.GaussianBlur(radius=10))
        glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(radius=6))
        glow_mask = glow_mask.point(lambda p: int(p * intensity))
        glow_img = Image.new("RGBA", diagram.size, (0, 0, 0, 0))
        glow_colored = Image.new("RGB", diagram.size, color[:3])
        glow_img.paste(glow_colored, mask=glow_mask)
        return glow_img

    # ------------------------------------------------------------------ #
    #  Decorative background shapes
    # ------------------------------------------------------------------ #

    def _draw_deco_shapes(self, canvas: Image.Image, p: dict,
                          region_y: int, region_h: int) -> Image.Image:
        """Subtle decorative circles/rings in the background for depth."""
        w = canvas.size[0]
        deco = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(deco)
        rng = random.Random(42)  # deterministic
        shapes = p["deco_colors"]

        positions = [
            (int(w * 0.08), region_y + int(region_h * 0.18)),
            (int(w * 0.93), region_y + int(region_h * 0.14)),
            (int(w * 0.04), region_y + int(region_h * 0.72)),
            (int(w * 0.96), region_y + int(region_h * 0.82)),
            (int(w * 0.14), region_y + int(region_h * 0.48)),
            (int(w * 0.88), region_y + int(region_h * 0.55)),
        ]

        for i, (cx, cy) in enumerate(positions):
            ce = shapes[i % len(shapes)]
            color, alpha = ce[:3], ce[3]
            r = rng.randint(28, 65)
            # Outer ring
            draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                         fill=None, outline=(*color, alpha), width=2)
            # Inner solid circle
            ir = r - rng.randint(8, 16)
            if ir > 5:
                draw.ellipse([cx - ir, cy - ir, cx + ir, cy + ir],
                             fill=(*color, alpha // 2))
            # Small dot
            dr = rng.randint(3, 6)
            draw.ellipse([cx - dr, cy - dr, cx + dr, cy + dr],
                         fill=(*color, alpha + 3))

        deco = deco.filter(ImageFilter.GaussianBlur(2))
        return self._composite_rgba(canvas, deco)

    # ------------------------------------------------------------------ #
    #  Glassmorphism card
    # ------------------------------------------------------------------ #

    def _draw_card(self, canvas: Image.Image, rect: Tuple,
                   p: dict) -> Image.Image:
        """Frosted-glass card with layered shadow, fill, border, inner glow."""
        x1, y1, x2, y2 = rect
        radius = p["card_radius"]

        # --- Shadow (large, soft) ---
        shadow = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(shadow)
        sd.rounded_rectangle(
            [x1 + 12, y1 + 12, x2 + 12, y2 + 12],
            radius=radius, fill=p["card_shadow_color"])
        shadow = shadow.filter(ImageFilter.GaussianBlur(28))
        canvas = self._composite_rgba(canvas, shadow)

        # --- Card fill ---
        card = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        cd = ImageDraw.Draw(card)
        bg = p["card_bg"]
        cd.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=bg)
        canvas = self._composite_rgba(canvas, card)

        # --- Border ---
        border = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        bd = ImageDraw.Draw(border)
        bd.rounded_rectangle([x1, y1, x2, y2], radius=radius,
                             fill=None,
                             outline=(*p["card_border"][:3], 200),
                             width=2)
        canvas = self._composite_rgba(canvas, border)

        # --- Inner glow ---
        glow = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.rounded_rectangle([x1 + 2, y1 + 2, x2 - 2, y2 - 2],
                             radius=radius - 1, fill=None,
                             outline=p["card_inner_glow"], width=2)
        glow = glow.filter(ImageFilter.GaussianBlur(3))
        canvas = self._composite_rgba(canvas, glow)

        return canvas

    # ------------------------------------------------------------------ #
    #  Small drawing helpers
    # ------------------------------------------------------------------ #

    def _draw_corner_accents(self, draw: ImageDraw.Draw,
                             rect: Tuple, color: Tuple,
                             length: int = 24, width: int = 2):
        x1, y1, x2, y2 = rect
        c = color[:3]
        draw.line([(x1, y1), (x1 + length, y1)], fill=c, width=width)
        draw.line([(x1, y1), (x1, y1 + length)], fill=c, width=width)
        draw.line([(x2, y1), (x2 - length, y1)], fill=c, width=width)
        draw.line([(x2, y1), (x2, y1 + length)], fill=c, width=width)
        draw.line([(x1, y2), (x1 + length, y2)], fill=c, width=width)
        draw.line([(x1, y2), (x1, y2 - length)], fill=c, width=width)
        draw.line([(x2, y2), (x2 - length, y2)], fill=c, width=width)
        draw.line([(x2, y2), (x2, y2 - length)], fill=c, width=width)

    def _draw_spaced_text(self, draw: ImageDraw.Draw, y: int,
                          text: str, font, fill: Tuple,
                          canvas_width: int, spacing: int = 4):
        """Centered text with letter spacing."""
        chars = list(text)
        if not chars:
            return
        total_w = sum(draw.textlength(c, font=font) for c in chars)
        total_w += spacing * (len(chars) - 1)
        x = (canvas_width - total_w) / 2
        for c in chars:
            draw.text((x, y), c, fill=fill, font=font)
            x += draw.textlength(c, font=font) + spacing

    # ------------------------------------------------------------------ #
    #  Step / progress indicators
    # ------------------------------------------------------------------ #

    def _draw_step_indicators(self, canvas: Image.Image, y: int,
                              cw: int, current: int, total: int,
                              p: dict) -> Image.Image:
        draw = ImageDraw.Draw(canvas)
        cr = 15
        spacing = max(42, min(65, (cw - 160) // max(total, 1)))
        tw = total * spacing
        sx = (cw - tw) // 2
        font = self._font(12, bold=True)

        for i in range(total):
            cx = sx + i * spacing + cr
            cy = y + cr + 2
            is_done = i + 1 < current
            is_active = i + 1 == current

            # Connector line
            if i < total - 1:
                nx = sx + (i + 1) * spacing + cr
                lc = p["step_connector_done"] if is_done else p["step_connector"]
                draw.line([(cx + cr + 2, cy), (nx - cr - 2, cy)],
                          fill=lc, width=2)

            if is_active:
                # Glow ring
                glow = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
                gd = ImageDraw.Draw(glow)
                gd.ellipse([cx - cr - 4, cy - cr - 4,
                            cx + cr + 4, cy + cr + 4],
                           fill=(*p["step_active"][:3], 40))
                glow = glow.filter(ImageFilter.GaussianBlur(4))
                canvas = self._composite_rgba(canvas, glow)
                draw = ImageDraw.Draw(canvas)
                draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr],
                             fill=p["step_active"])
                tc = p["step_text_active"]
            elif is_done:
                draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr],
                             fill=p["step_done"])
                tc = p["step_text_done"]
            else:
                draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr],
                             fill=None, outline=p["step_pending_border"],
                             width=2)
                tc = p["step_text_pending"]

            tw2, th2 = self._text_bbox(draw, str(i + 1), font)
            draw.text((cx - tw2 // 2, cy - th2 // 2 - 1),
                      str(i + 1), fill=tc, font=font)
        return canvas

    def _draw_progress_bar(self, canvas: Image.Image, y: int,
                           cw: int, progress: float,
                           p: dict) -> Image.Image:
        draw = ImageDraw.Draw(canvas)
        margin = 100
        bw = cw - 2 * margin
        bh = 4
        draw.rounded_rectangle([margin, y, margin + bw, y + bh],
                               radius=bh // 2, fill=p["step_connector"])
        filled = int(bw * progress)
        if filled > 0:
            draw.rounded_rectangle([margin, y, margin + filled, y + bh],
                                   radius=bh // 2, fill=p["step_active"])
            glow = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow)
            tip_x = margin + filled
            gd.ellipse([tip_x - 6, y - 4, tip_x + 6, y + bh + 4],
                       fill=(*p["step_active"][:3], 100))
            glow = glow.filter(ImageFilter.GaussianBlur(3))
            canvas = self._composite_rgba(canvas, glow)
        return canvas

    def _draw_pagination_dots(self, canvas: Image.Image, y: int,
                              cw: int, current: int, total: int,
                              p: dict) -> Image.Image:
        draw = ImageDraw.Draw(canvas)
        r_i = 5
        r_a = 7
        spacing = 28
        tw = total * spacing
        sx = (cw - tw) // 2
        for i in range(total):
            x = sx + i * spacing + r_a
            if i == current:
                draw.ellipse([x - r_a - 3, y - r_a - 3,
                              x + r_a + 3, y + r_a + 3],
                             fill=None, outline=p["dot_ring"], width=1)
                draw.ellipse([x - r_a, y - r_a, x + r_a, y + r_a],
                             fill=p["dot_active"])
            else:
                draw.ellipse([x - r_i, y - r_i, x + r_i, y + r_i],
                             fill=p["dot_inactive"])
        return canvas

    # ================================================================== #
    #  process_static — Premium infographic for static diagrams
    # ================================================================== #

    def process_static(self, png_path: str, output_path: str,
                       title: str = "", theme: str = "light") -> str:
        p = self._p(theme)
        title = title or self.title
        diagram = Image.open(png_path).convert("RGB")

        # --- Layout constants ---
        side = 70
        content_w = self.target_width - 2 * side
        ratio = content_w / diagram.width
        if ratio < 1:
            diagram = diagram.resize(
                (content_w, int(diagram.height * ratio)), Image.LANCZOS)

        header_h = 110
        accent_h = 3
        chip_h = 44
        card_pad = 28
        footer_h = 56
        gap_chip_card = 36
        gap_card_footer = 36

        card_w = diagram.width + 2 * card_pad
        card_h = diagram.height + 2 * card_pad
        card_x = (self.target_width - card_w) // 2
        card_y = header_h + accent_h + chip_h + gap_chip_card
        canvas_h = card_y + card_h + gap_card_footer + footer_h
        cw = self.target_width

        # --- Background ---
        canvas = self._multistop_gradient(cw, canvas_h, p["bg_stops"])

        # --- Decorative shapes ---
        canvas = self._draw_deco_shapes(canvas, p,
                                        region_y=card_y - 40,
                                        region_h=card_h + 80)

        # --- Header ---
        header = self._multistop_gradient(cw, header_h, p["header_stops"])
        canvas.paste(header, (0, 0))

        # Header radial glow
        glow = self._radial_glow(
            (cw, canvas_h), (cw // 2, header_h // 2),
            radius=320, color=p["header_glow_color"],
            alpha=p["header_glow_alpha"])
        canvas = self._composite_rgba(canvas, glow)

        draw = ImageDraw.Draw(canvas)

        # --- Title ---
        title_text = (title[:62] if title else "Process Flow Diagram").upper()
        title_font = self._font(26, bold=True)
        # Shadow
        self._draw_spaced_text(draw, header_h // 2 - 15 + 2, title_text,
                               title_font, fill=(0, 0, 0, 60),
                               canvas_width=cw, spacing=4)
        # Main
        self._draw_spaced_text(draw, header_h // 2 - 15, title_text,
                               title_font, fill=p["title_color"],
                               canvas_width=cw, spacing=4)

        # --- Accent line (gradient) ---
        accent_bar = self._horiz_gradient(
            cw, accent_h, p["accent_left"], p["accent_right"])
        canvas.paste(accent_bar, (0, header_h))

        # --- Chip / subtitle ---
        chip_y = header_h + accent_h
        chip_layer = Image.new('RGBA', (cw, chip_h), p["chip_bg"])
        c_rgba = canvas.convert('RGBA')
        c_rgba.paste(Image.alpha_composite(
            c_rgba.crop((0, chip_y, cw, chip_y + chip_h)), chip_layer),
            (0, chip_y))
        canvas = c_rgba.convert('RGB')

        draw = ImageDraw.Draw(canvas)
        chip_font = self._font(14, light=True)
        chip_text = self.subtitle
        ctw, _ = self._text_bbox(draw, chip_text, chip_font)
        draw.text(((cw - ctw) // 2, chip_y + 13), chip_text,
                  fill=p["chip_text"], font=chip_font)
        draw.line([(side, chip_y + chip_h - 1),
                   (cw - side, chip_y + chip_h - 1)],
                  fill=p["chip_border"][:3], width=1)

        # --- Card ---
        canvas = self._draw_card(
            canvas,
            (card_x, card_y, card_x + card_w, card_y + card_h),
            p)

        # --- Enhance & paste diagram ---
        diagram = self._enhance_diagram(diagram)
        # Edge glow behind diagram for premium halo
        glow_color = p["accent_left"]
        edge_glow = self._diagram_edge_glow(diagram, glow_color, intensity=0.18)
        glow_layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        glow_layer.paste(edge_glow, (card_x + card_pad, card_y + card_pad))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(4))
        canvas = self._composite_rgba(canvas, glow_layer)
        canvas.paste(diagram, (card_x + card_pad, card_y + card_pad))

        # --- Corner accents ---
        draw = ImageDraw.Draw(canvas)
        inset = 8
        self._draw_corner_accents(
            draw,
            (card_x + inset, card_y + inset,
             card_x + card_w - inset, card_y + card_h - inset),
            color=p["corner_accent_color"], length=22, width=2)

        # --- Footer ---
        footer_y = canvas_h - footer_h
        draw.line([(side, footer_y + 1), (cw - side, footer_y + 1)],
                  fill=p["footer_line"][:3], width=1)
        footer_font = self._font(11, light=True)
        ft = "Generated by FinViz Pipeline"
        ftw, _ = self._text_bbox(draw, ft, footer_font)
        draw.text(((cw - ftw) // 2, footer_y + 20), ft,
                  fill=p["footer_text"][:3], font=footer_font)

        # --- Vignette + grain ---
        canvas = self._apply_vignette(canvas, p)
        canvas = self._add_subtle_grain(canvas, opacity=4)

        canvas.save(output_path, quality=96, dpi=(150, 150))
        self.logger.info(f"Post-processed static image: {output_path}")
        return output_path

    # ================================================================== #
    #  process_frame — Premium animation frame
    # ================================================================== #

    def process_frame(self, png_path: str, output_path: str,
                      frame_number: int, total_frames: int,
                      title: str = "", animation_style: str = "progressive",
                      theme: str = "light") -> str:
        p = self._p(theme)
        diagram = Image.open(png_path).convert("RGB")

        side = 55
        content_w = self.target_width - 2 * side
        ratio = content_w / diagram.width
        if ratio < 1:
            diagram = diagram.resize(
                (content_w, int(diagram.height * ratio)), Image.LANCZOS)

        header_h = 90
        accent_h = 2
        chip_h = 36
        card_pad = 22
        progress_h = 48
        footer_h = 46
        gap1, gap2, gap3 = 24, 18, 8

        card_w = diagram.width + 2 * card_pad
        card_h = diagram.height + 2 * card_pad
        card_x = (self.target_width - card_w) // 2
        card_y = header_h + accent_h + chip_h + gap1
        progress_y = card_y + card_h + gap2
        canvas_h = progress_y + progress_h + gap3 + footer_h
        cw = self.target_width

        # Background
        canvas = self._multistop_gradient(cw, canvas_h, p["bg_stops"])
        canvas = self._draw_deco_shapes(canvas, p, card_y - 30, card_h + 60)

        # Header
        header = self._multistop_gradient(cw, header_h, p["header_stops"])
        canvas.paste(header, (0, 0))
        glow = self._radial_glow(
            (cw, canvas_h), (cw // 2, header_h // 2),
            radius=260, color=p["header_glow_color"],
            alpha=p["header_glow_alpha"])
        canvas = self._composite_rgba(canvas, glow)

        draw = ImageDraw.Draw(canvas)

        # Title
        title_font = self._font(22, bold=True)
        if animation_style == "slide":
            title_text = (title or f"Phase {frame_number}").upper()
        elif animation_style == "flow":
            title_text = (title or "Process Flow").upper()
        else:
            title_text = f"STEP {frame_number} OF {total_frames}"

        self._draw_spaced_text(draw, header_h // 2 - 13, title_text,
                               title_font, fill=p["title_color"],
                               canvas_width=cw, spacing=4)

        # Badge (slide mode)
        if animation_style == "slide":
            bf = self._font(12, bold=True)
            bt = f"{frame_number}/{total_frames}"
            bw, bh = self._text_bbox(draw, bt, bf)
            bw += 18; bh += 10
            bx = cw - side - bw
            by = (header_h - bh) // 2
            draw.rounded_rectangle([bx, by, bx + bw, by + bh],
                                   radius=bh // 2, fill=p["badge_bg"])
            draw.text((bx + 9, by + 4), bt,
                      fill=p["badge_text"], font=bf)

        # Accent line
        accent_bar = self._horiz_gradient(
            cw, accent_h, p["accent_left"], p["accent_right"])
        canvas.paste(accent_bar, (0, header_h))

        # Chip
        chip_y = header_h + accent_h
        chip_layer = Image.new('RGBA', (cw, chip_h), p["chip_bg"])
        c_rgba = canvas.convert('RGBA')
        c_rgba.paste(Image.alpha_composite(
            c_rgba.crop((0, chip_y, cw, chip_y + chip_h)), chip_layer),
            (0, chip_y))
        canvas = c_rgba.convert('RGB')
        draw = ImageDraw.Draw(canvas)
        cf = self._font(12, light=True)
        ctw, _ = self._text_bbox(draw, self.subtitle, cf)
        draw.text(((cw - ctw) // 2, chip_y + 10), self.subtitle,
                  fill=p["chip_text"], font=cf)

        # Card
        canvas = self._draw_card(
            canvas,
            (card_x, card_y, card_x + card_w, card_y + card_h),
            p)
        # Enhance & paste diagram with edge glow
        diagram = self._enhance_diagram(diagram, saturation=1.08,
                                        contrast=1.04, sharpness=1.10)
        glow_color = p["accent_left"]
        edge_glow = self._diagram_edge_glow(diagram, glow_color, intensity=0.15)
        glow_layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        glow_layer.paste(edge_glow, (card_x + card_pad, card_y + card_pad))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(3))
        canvas = self._composite_rgba(canvas, glow_layer)
        canvas.paste(diagram, (card_x + card_pad, card_y + card_pad))

        # Corner accents
        draw = ImageDraw.Draw(canvas)
        inset = 6
        self._draw_corner_accents(
            draw,
            (card_x + inset, card_y + inset,
             card_x + card_w - inset, card_y + card_h - inset),
            color=p["corner_accent_color"], length=18, width=2)

        # Progress
        if animation_style == "slide":
            canvas = self._draw_pagination_dots(
                canvas, progress_y + progress_h // 2,
                cw, frame_number - 1, total_frames, p)
        elif total_frames <= 10:
            canvas = self._draw_step_indicators(
                canvas, progress_y + 4, cw, frame_number, total_frames, p)
        else:
            canvas = self._draw_progress_bar(
                canvas, progress_y + progress_h // 2 - 2,
                cw, frame_number / total_frames, p)

        # Footer
        footer_y = canvas_h - footer_h
        draw = ImageDraw.Draw(canvas)
        draw.line([(side, footer_y + 1), (cw - side, footer_y + 1)],
                  fill=p["footer_line"][:3], width=1)
        ff = self._font(10, light=True)
        ft = "Generated by FinViz Pipeline"
        ftw, _ = self._text_bbox(draw, ft, ff)
        draw.text(((cw - ftw) // 2, footer_y + 16), ft,
                  fill=p["footer_text"][:3], font=ff)

        # Vignette + grain
        canvas = self._apply_vignette(canvas, p)
        canvas = self._add_subtle_grain(canvas, opacity=3)

        canvas.save(output_path, quality=96, dpi=(150, 150))
        return output_path
