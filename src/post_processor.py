from PIL import Image, ImageDraw, ImageFont, ImageFilter
from pathlib import Path
from typing import Optional, Tuple
import logging


class PostProcessor:
    """
    Applies professional post-processing to rendered Mermaid PNGs.
    Produces LinkedIn-ready visuals with gradient title bars, accent lines,
    drop shadows, and vibrant styling.
    Supports both light and dark themes.
    """

    # Light theme palette — vibrant professional
    LIGHT = {
        "title_bar_top": (10, 25, 60),        # Deeper navy
        "title_bar_bottom": (25, 70, 150),     # Rich blue
        "accent_line": (245, 180, 30),          # Bright gold
        "accent_line_2": (30, 70, 150),         # Blue sub-accent
        "subtitle_bar": (240, 246, 255),        # Light blue wash
        "subtitle_text": (50, 60, 80),          # Dark gray
        "title_text": (255, 255, 255),          # White
        "gradient_top": (248, 250, 252),        # Cool gray
        "gradient_bottom": (255, 255, 255),     # White
        "footer_bg": (248, 250, 252),           # Cool gray
        "footer_text": (100, 115, 140),         # Medium gray
        "border": (25, 70, 150),                # Blue
        "shadow": (0, 0, 0),                    # Black
        "diagram_border": (200, 215, 240),      # Soft blue border
        "progress_bg": (220, 232, 255),         # Light blue
        "progress_fill": (25, 70, 150),         # Blue
        "progress_glow": (59, 130, 246),        # Bright blue
        "dot_active": (25, 70, 150),            # Blue
        "dot_inactive": (220, 232, 255),        # Light blue
        "dot_outline": (59, 130, 246),          # Bright blue
        "badge": (245, 180, 30),                # Gold
        "badge_text": (50, 30, 0),              # Dark gold text
        "pad_color": (255, 255, 255),           # White
    }

    # Dark theme palette — vibrant neon-on-dark
    DARK = {
        "title_bar_top": (15, 45, 140),        # Vivid blue
        "title_bar_bottom": (50, 100, 220),     # Bright blue
        "accent_line": (255, 200, 40),           # Bright gold
        "accent_line_2": (50, 100, 220),         # Blue sub-accent
        "subtitle_bar": (16, 20, 28),            # Dark surface
        "subtitle_text": (180, 195, 220),        # Light gray
        "title_text": (245, 248, 255),           # Near white
        "gradient_top": (10, 14, 22),            # Deep dark
        "gradient_bottom": (16, 20, 28),         # Slightly lighter
        "footer_bg": (16, 20, 28),               # Dark surface
        "footer_text": (120, 135, 160),          # Muted gray
        "border": (50, 100, 220),                # Bright blue
        "shadow": (0, 0, 0),                     # Black
        "diagram_border": (40, 50, 65),          # Subtle border
        "progress_bg": (35, 42, 55),             # Dark track
        "progress_fill": (50, 100, 220),         # Bright blue
        "progress_glow": (88, 166, 255),         # Glow blue
        "dot_active": (50, 100, 220),            # Bright blue
        "dot_inactive": (35, 42, 55),            # Dark
        "dot_outline": (88, 166, 255),           # Bright blue
        "badge": (255, 200, 40),                 # Bright gold
        "badge_text": (50, 30, 0),               # Dark gold text
        "pad_color": (10, 14, 22),               # Deep dark
    }

    LINKEDIN_WIDTH = 1200

    def __init__(self, title: str = "", subtitle: str = "FinViz Pipeline",
                 target_width: int = 1200):
        self.title = title
        self.subtitle = subtitle
        self.target_width = target_width
        self.logger = logging.getLogger(__name__)

    def _palette(self, theme: str) -> dict:
        """Return the color palette for the given theme."""
        return self.DARK if theme == "dark" else self.LIGHT

    def _get_font(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        """Get a system font with graceful fallback."""
        font_names = [
            "segoeuib.ttf" if bold else "segoeui.ttf",
            "arialbd.ttf" if bold else "arial.ttf",
        ]
        for name in font_names:
            try:
                return ImageFont.truetype(name, size)
            except (OSError, IOError):
                continue
        return ImageFont.load_default()

    def _create_gradient(self, width: int, height: int,
                         top_color: Tuple, bottom_color: Tuple) -> Image.Image:
        """Creates a vertical linear gradient background."""
        img = Image.new('RGB', (width, height))
        draw = ImageDraw.Draw(img)
        for y in range(height):
            ratio = y / max(height - 1, 1)
            r = int(top_color[0] + (bottom_color[0] - top_color[0]) * ratio)
            g = int(top_color[1] + (bottom_color[1] - top_color[1]) * ratio)
            b = int(top_color[2] + (bottom_color[2] - top_color[2]) * ratio)
            draw.line([(0, y), (width, y)], fill=(r, g, b))
        return img

    def _draw_gradient_bar(self, canvas: Image.Image, y: int, height: int,
                           width: int, top_color: Tuple,
                           bottom_color: Tuple):
        """Draw a horizontal gradient bar on the canvas."""
        bar = self._create_gradient(width, height, top_color, bottom_color)
        canvas.paste(bar, (0, y))

    def _draw_drop_shadow(self, canvas: Image.Image, rect: Tuple,
                          shadow_offset: int = 4, blur_radius: int = 8,
                          opacity: int = 50):
        """Draw a soft drop shadow behind a rectangular area."""
        x1, y1, x2, y2 = rect
        shadow_layer = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow_layer)
        shadow_draw.rounded_rectangle(
            [x1 + shadow_offset, y1 + shadow_offset,
             x2 + shadow_offset, y2 + shadow_offset],
            radius=6, fill=(0, 0, 0, opacity)
        )
        shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(blur_radius))
        # Composite shadow onto canvas
        canvas_rgba = canvas.convert('RGBA')
        canvas_rgba = Image.alpha_composite(canvas_rgba, shadow_layer)
        canvas.paste(canvas_rgba.convert('RGB'))

    def _draw_accent_line(self, draw: ImageDraw.Draw, y: int,
                          width: int, color: Tuple, height: int = 3):
        """Draw a vibrant accent line."""
        draw.rectangle([0, y, width, y + height], fill=color)

    def _draw_progress_bar(self, draw: ImageDraw.Draw, y_pos: int,
                           canvas_width: int, progress: float,
                           theme: str = "light", bar_height: int = 8):
        """Draws a horizontal progress bar."""
        p = self._palette(theme)
        margin = 60
        bar_width = canvas_width - 2 * margin
        draw.rounded_rectangle(
            [margin, y_pos, margin + bar_width, y_pos + bar_height],
            radius=4, fill=p["progress_bg"]
        )
        filled_width = int(bar_width * progress)
        if filled_width > 0:
            draw.rounded_rectangle(
                [margin, y_pos, margin + filled_width, y_pos + bar_height],
                radius=4, fill=p["progress_fill"]
            )

    def _draw_pagination_dots(self, draw: ImageDraw.Draw, y_pos: int,
                              canvas_width: int, current: int, total: int,
                              theme: str = "light", dot_radius: int = 6):
        """Draw pagination dots like a carousel indicator."""
        p = self._palette(theme)
        spacing = dot_radius * 4
        total_width = total * spacing
        start_x = (canvas_width - total_width) // 2
        for i in range(total):
            x = start_x + i * spacing + dot_radius
            if i == current:
                draw.ellipse(
                    [x - dot_radius, y_pos - dot_radius,
                     x + dot_radius, y_pos + dot_radius],
                    fill=p["dot_active"]
                )
            else:
                draw.ellipse(
                    [x - dot_radius, y_pos - dot_radius,
                     x + dot_radius, y_pos + dot_radius],
                    fill=p["dot_inactive"], outline=p["dot_outline"]
                )

    def process_static(self, png_path: str, output_path: str,
                       title: str = "", theme: str = "light") -> str:
        """
        Post-process a static diagram PNG for LinkedIn-ready quality.

        Args:
            png_path: Path to the mmdc-rendered PNG.
            output_path: Path to save the enhanced PNG.
            title: Title text printed on the title bar.
            theme: "light" or "dark".

        Returns:
            Path to the enhanced output PNG.
        """
        p = self._palette(theme)
        title = title or self.title
        diagram = Image.open(png_path).convert("RGB")

        margin = 40
        content_width = self.target_width - 2 * margin
        scale_ratio = content_width / diagram.width
        if scale_ratio < 1:
            new_w = content_width
            new_h = int(diagram.height * scale_ratio)
            diagram = diagram.resize((new_w, new_h), Image.LANCZOS)

        title_bar_h = 68
        accent_h = 3
        subtitle_bar_h = 32
        footer_h = 44
        padding_top = 40
        padding_bottom = 40
        canvas_height = (title_bar_h + accent_h + subtitle_bar_h + padding_top +
                         diagram.height + padding_bottom + footer_h)
        canvas_width = self.target_width

        canvas = self._create_gradient(canvas_width, canvas_height,
                                       p["gradient_top"], p["gradient_bottom"])

        # Gradient title bar
        self._draw_gradient_bar(canvas, 0, title_bar_h, canvas_width,
                                p["title_bar_top"], p["title_bar_bottom"])

        draw = ImageDraw.Draw(canvas)

        # Title text
        title_font = self._get_font(26, bold=True)
        title_text = title[:70] if title else "Process Flow Diagram"
        bbox = draw.textbbox((0, 0), title_text, font=title_font)
        text_w = bbox[2] - bbox[0]
        draw.text(((canvas_width - text_w) // 2, (title_bar_h - 26) // 2),
                  title_text, fill=p["title_text"], font=title_font)

        # Gold accent line (thick)
        self._draw_accent_line(draw, title_bar_h, canvas_width,
                               p["accent_line"], accent_h)
        # Blue sub-accent
        if "accent_line_2" in p:
            self._draw_accent_line(draw, title_bar_h + accent_h, canvas_width,
                                   p["accent_line_2"], 1)

        # Subtitle bar
        sub_y = title_bar_h + accent_h + 1
        draw.rectangle([0, sub_y, canvas_width, sub_y + subtitle_bar_h],
                       fill=p["subtitle_bar"])
        sub_font = self._get_font(14)
        draw.text((margin, sub_y + 8), self.subtitle,
                  fill=p["subtitle_text"], font=sub_font)

        # Drop shadow behind diagram area
        diagram_area_y = sub_y + subtitle_bar_h + padding_top
        self._draw_drop_shadow(
            canvas,
            (margin - 4, diagram_area_y - 4,
             margin + diagram.width + 4, diagram_area_y + diagram.height + 4),
            shadow_offset=5, blur_radius=10, opacity=40
        )

        # Diagram border container
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle(
            [margin - 2, diagram_area_y - 2,
             margin + diagram.width + 2, diagram_area_y + diagram.height + 2],
            radius=4, outline=p["diagram_border"], width=1
        )

        # Paste diagram centered
        paste_x = (canvas_width - diagram.width) // 2
        paste_y = diagram_area_y
        canvas.paste(diagram, (paste_x, paste_y))

        # Footer
        footer_y = canvas_height - footer_h
        draw.rectangle([0, footer_y, canvas_width, canvas_height],
                       fill=p["footer_bg"])
        # Thin top line on footer
        draw.line([(margin, footer_y), (canvas_width - margin, footer_y)],
                  fill=p["diagram_border"], width=1)
        footer_font = self._get_font(12)
        draw.text((margin, footer_y + 14),
                  "Generated by FinViz Pipeline",
                  fill=p["footer_text"], font=footer_font)

        # Outer border
        draw.rounded_rectangle([1, 1, canvas_width - 2, canvas_height - 2],
                               radius=10, outline=p["border"], width=2)

        canvas.save(output_path, quality=95)
        self.logger.info(f"Post-processed static image: {output_path}")
        return output_path

    def process_frame(self, png_path: str, output_path: str,
                      frame_number: int, total_frames: int,
                      title: str = "", animation_style: str = "progressive",
                      theme: str = "light") -> str:
        """
        Post-process a single animation frame PNG.

        Args:
            png_path: Path to the mmdc-rendered frame PNG.
            output_path: Path to save the enhanced frame PNG.
            frame_number: Current frame number (1-based).
            total_frames: Total number of frames.
            title: Title/label for this frame.
            animation_style: One of "progressive", "flow", "slide".
            theme: "light" or "dark".

        Returns:
            Path to the enhanced output PNG.
        """
        p = self._palette(theme)
        diagram = Image.open(png_path).convert("RGB")

        margin = 40
        content_width = self.target_width - 2 * margin
        scale_ratio = content_width / diagram.width
        if scale_ratio < 1:
            new_w = content_width
            new_h = int(diagram.height * scale_ratio)
            diagram = diagram.resize((new_w, new_h), Image.LANCZOS)

        title_bar_h = 60
        accent_h = 3
        subtitle_bar_h = 28
        footer_h = 38
        progress_h = 22
        padding_top = 22
        padding_bottom = 18
        canvas_height = (title_bar_h + accent_h + subtitle_bar_h + padding_top +
                         diagram.height + padding_bottom + progress_h +
                         footer_h)
        canvas_width = self.target_width

        canvas = self._create_gradient(canvas_width, canvas_height,
                                       p["gradient_top"], p["gradient_bottom"])

        # Gradient title bar
        self._draw_gradient_bar(canvas, 0, title_bar_h, canvas_width,
                                p["title_bar_top"], p["title_bar_bottom"])

        draw = ImageDraw.Draw(canvas)
        title_font = self._get_font(22, bold=True)

        if animation_style == "slide":
            title_text = title or f"Phase {frame_number}"
            badge_font = self._get_font(14, bold=True)
            badge_text = f"{frame_number}/{total_frames}"
            badge_bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
            badge_w = badge_bbox[2] - badge_bbox[0] + 16
            badge_x = canvas_width - margin - badge_w
            draw.rounded_rectangle(
                [badge_x, 14, badge_x + badge_w, title_bar_h - 14],
                radius=12, fill=p["badge"]
            )
            draw.text((badge_x + 8, 18), badge_text,
                      fill=(255, 255, 255), font=badge_font)
        elif animation_style == "flow":
            title_text = title or "Process Flow"
        else:
            title_text = f"Step {frame_number} of {total_frames}"

        bbox = draw.textbbox((0, 0), title_text, font=title_font)
        text_w = bbox[2] - bbox[0]
        draw.text(((canvas_width - text_w) // 2, (title_bar_h - 22) // 2),
                  title_text, fill=p["title_text"], font=title_font)

        # Gold accent line (thick)
        self._draw_accent_line(draw, title_bar_h, canvas_width,
                               p["accent_line"], accent_h)
        # Blue sub-accent
        if "accent_line_2" in p:
            self._draw_accent_line(draw, title_bar_h + accent_h, canvas_width,
                                   p["accent_line_2"], 1)

        # Subtitle bar
        sub_y = title_bar_h + accent_h + 1
        draw.rectangle([0, sub_y, canvas_width, sub_y + subtitle_bar_h],
                       fill=p["subtitle_bar"])
        sub_font = self._get_font(13)
        draw.text((margin, sub_y + 6), self.subtitle,
                  fill=p["subtitle_text"], font=sub_font)

        # Drop shadow behind diagram
        diagram_area_y = sub_y + subtitle_bar_h + padding_top
        self._draw_drop_shadow(
            canvas,
            (margin - 4, diagram_area_y - 4,
             margin + diagram.width + 4, diagram_area_y + diagram.height + 4),
            shadow_offset=4, blur_radius=8, opacity=35
        )

        # Diagram border
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle(
            [margin - 2, diagram_area_y - 2,
             margin + diagram.width + 2, diagram_area_y + diagram.height + 2],
            radius=4, outline=p["diagram_border"], width=1
        )

        # Paste diagram centered
        paste_x = (canvas_width - diagram.width) // 2
        paste_y = diagram_area_y
        canvas.paste(diagram, (paste_x, paste_y))

        # Progress indicator
        progress_y = paste_y + diagram.height + padding_bottom
        progress = frame_number / total_frames

        if animation_style == "slide":
            self._draw_pagination_dots(draw, progress_y + 8,
                                       canvas_width, frame_number - 1,
                                       total_frames, theme=theme)
        else:
            self._draw_progress_bar(draw, progress_y + 5, canvas_width,
                                    progress, theme=theme)

        # Footer
        footer_y = canvas_height - footer_h
        draw.rectangle([0, footer_y, canvas_width, canvas_height],
                       fill=p["footer_bg"])
        draw.line([(margin, footer_y), (canvas_width - margin, footer_y)],
                  fill=p["diagram_border"], width=1)
        footer_font = self._get_font(11)
        draw.text((margin, footer_y + 12), "Generated by FinViz Pipeline",
                  fill=p["footer_text"], font=footer_font)

        # Outer border
        draw.rounded_rectangle([1, 1, canvas_width - 2, canvas_height - 2],
                               radius=8, outline=p["border"], width=2)

        canvas.save(output_path, quality=95)
        return output_path
