"""
Professional Diagram Styler — Pillow-based enhancement pipeline.

Replaces the ComfyUI approach (which destroyed text via Stable Diffusion)
with deterministic, text-safe visual enhancements:
  • Gradient color grading (warm fintech / cool corporate / dark neon)
  • Soft glow halos around diagram elements
  • Glassmorphism overlay panels
  • Vignette & grain for depth
  • Connection glow lines
  • Professional border frames

All effects preserve text readability because we composite OVER the
original diagram rather than re-generating pixels.
"""

from PIL import Image, ImageDraw, ImageFilter, ImageEnhance, ImageChops
import math
import logging
from typing import Tuple, Optional


class ProfessionalStyler:
    """
    Enhances rendered Mermaid PNGs with professional visual effects
    without destroying text or diagram structure.
    """

    # Style presets
    PRESETS = {
        "fintech": {
            "label": "Fintech Glow",
            "gradient_top": (8, 15, 40),       # Deep navy
            "gradient_bottom": (15, 50, 100),   # Rich blue
            "accent_glow": (0, 180, 255),       # Cyan glow
            "accent_secondary": (255, 180, 0),  # Gold
            "vignette_strength": 0.35,
            "glow_intensity": 0.6,
            "saturation_boost": 1.25,
            "contrast_boost": 1.10,
            "border_color": (0, 120, 255),
            "border_glow": (0, 150, 255, 80),
            "overlay_tint": (5, 15, 45, 25),    # Subtle blue tint
        },
        "corporate": {
            "label": "Corporate Clean",
            "gradient_top": (245, 248, 255),
            "gradient_bottom": (220, 230, 245),
            "accent_glow": (30, 80, 160),
            "accent_secondary": (200, 160, 50),
            "vignette_strength": 0.15,
            "glow_intensity": 0.3,
            "saturation_boost": 1.15,
            "contrast_boost": 1.08,
            "border_color": (30, 80, 160),
            "border_glow": (30, 80, 160, 50),
            "overlay_tint": (230, 240, 255, 15),
        },
        "dark_neon": {
            "label": "Dark Neon",
            "gradient_top": (8, 10, 18),
            "gradient_bottom": (15, 20, 40),
            "accent_glow": (100, 220, 255),
            "accent_secondary": (255, 100, 200),
            "vignette_strength": 0.45,
            "glow_intensity": 0.7,
            "saturation_boost": 1.4,
            "contrast_boost": 1.12,
            "border_color": (80, 200, 255),
            "border_glow": (80, 200, 255, 100),
            "overlay_tint": (0, 10, 30, 30),
        },
        "emerald": {
            "label": "Emerald Finance",
            "gradient_top": (5, 25, 20),
            "gradient_bottom": (10, 50, 40),
            "accent_glow": (0, 230, 150),
            "accent_secondary": (255, 215, 0),
            "vignette_strength": 0.3,
            "glow_intensity": 0.55,
            "saturation_boost": 1.3,
            "contrast_boost": 1.10,
            "border_color": (0, 180, 120),
            "border_glow": (0, 200, 140, 80),
            "overlay_tint": (0, 20, 15, 20),
        },
    }

    def __init__(self):
        self.logger = logging.getLogger(__name__)

    def stylize(self, input_path: str, output_path: str,
                preset: str = "fintech",
                theme: str = "light") -> str:
        """
        Apply professional visual enhancement to a diagram PNG.

        Args:
            input_path: Path to the source diagram PNG.
            output_path: Path to save the enhanced PNG.
            preset: Style preset name (fintech, corporate, dark_neon, emerald).
            theme: Original diagram theme (light/dark) for adaptive processing.

        Returns:
            Path to the styled output image.
        """
        if preset not in self.PRESETS:
            preset = "dark_neon" if theme == "dark" else "fintech"

        style = self.PRESETS[preset]
        self.logger.info(f"Applying '{style['label']}' professional styling...")

        # Load original diagram
        original = Image.open(input_path).convert("RGBA")
        w, h = original.size

        # --- Step 1: Create gradient background ---
        bg = self._create_gradient(w, h, style["gradient_top"],
                                    style["gradient_bottom"])

        # --- Step 2: Prepare the diagram layer ---
        # Boost colors slightly on the diagram itself
        diagram_rgb = original.convert("RGB")
        diagram_rgb = ImageEnhance.Color(diagram_rgb).enhance(
            style["saturation_boost"]
        )
        diagram_rgb = ImageEnhance.Contrast(diagram_rgb).enhance(
            style["contrast_boost"]
        )
        diagram_enhanced = diagram_rgb.convert("RGBA")
        diagram_enhanced.putalpha(original.split()[-1] if original.mode == "RGBA"
                                  else Image.new("L", original.size, 255))

        # --- Step 3: Create glow layer from diagram edges ---
        glow_layer = self._create_edge_glow(original, style["accent_glow"],
                                             intensity=style["glow_intensity"])

        # --- Step 4: Create vignette ---
        vignette = self._create_vignette(w, h,
                                          strength=style["vignette_strength"])

        # --- Step 5: Compose everything ---
        canvas = bg.convert("RGBA")

        # Composite glow behind diagram
        canvas = Image.alpha_composite(canvas, glow_layer)

        # Composite diagram on top
        canvas = Image.alpha_composite(canvas, diagram_enhanced)

        # Apply subtle overlay tint
        tint = Image.new("RGBA", (w, h), style["overlay_tint"])
        canvas = Image.alpha_composite(canvas, tint)

        # Apply vignette
        canvas = Image.alpha_composite(canvas, vignette)

        # --- Step 6: Add professional border with glow ---
        canvas = self._add_border_frame(canvas, style)

        # --- Step 7: Add corner accent marks ---
        canvas = self._add_corner_accents(canvas, style)

        # --- Step 8: Add subtle film grain for depth ---
        canvas = self._add_subtle_grain(canvas, opacity=8)

        # Save final result
        final = canvas.convert("RGB")
        final.save(output_path, quality=95, dpi=(150, 150))
        self.logger.info(f"Professional styled image saved: {output_path}")
        return output_path

    def _create_gradient(self, w: int, h: int,
                          top_color: Tuple, bottom_color: Tuple) -> Image.Image:
        """Create a smooth vertical gradient background."""
        img = Image.new("RGB", (w, h))
        draw = ImageDraw.Draw(img)
        for y in range(h):
            ratio = y / max(h - 1, 1)
            # Use ease-in-out curve for smoother gradient
            ratio = ratio * ratio * (3 - 2 * ratio)
            r = int(top_color[0] + (bottom_color[0] - top_color[0]) * ratio)
            g = int(top_color[1] + (bottom_color[1] - top_color[1]) * ratio)
            b = int(top_color[2] + (bottom_color[2] - top_color[2]) * ratio)
            draw.line([(0, y), (w, y)], fill=(r, g, b))
        return img

    def _create_edge_glow(self, diagram: Image.Image,
                           glow_color: Tuple,
                           intensity: float = 0.5) -> Image.Image:
        """
        Create a soft glow layer derived from diagram content edges.
        This highlights connections and node borders with a subtle glow.
        """
        w, h = diagram.size

        # Convert to grayscale and detect edges
        gray = diagram.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)

        # Threshold to get strong edges only
        edges = edges.point(lambda p: 255 if p > 40 else 0)

        # Apply heavy blur to create glow
        glow_mask = edges.filter(ImageFilter.GaussianBlur(radius=12))
        glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(radius=8))

        # Scale intensity
        glow_mask = glow_mask.point(lambda p: int(p * intensity))

        # Create colored glow image
        glow_img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        glow_colored = Image.new("RGB", (w, h), glow_color)
        glow_img.paste(glow_colored, mask=glow_mask)

        return glow_img

    def _create_vignette(self, w: int, h: int,
                          strength: float = 0.3) -> Image.Image:
        """Create a radial vignette darkening effect."""
        vignette = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(vignette)

        cx, cy = w // 2, h // 2
        max_dist = math.sqrt(cx * cx + cy * cy)

        # Draw from outside in for efficiency
        for i in range(min(w, h) // 2, 0, -2):
            ratio = 1.0 - (i / (min(w, h) // 2))
            # Smooth falloff curve
            alpha = int(255 * strength * (ratio ** 2.5))
            alpha = min(alpha, 255)
            draw.ellipse(
                [cx - i, cy - i, cx + i, cy + i],
                fill=None, outline=(0, 0, 0, alpha)
            )

        # Blur for smoothness
        vignette = vignette.filter(ImageFilter.GaussianBlur(radius=30))
        return vignette

    def _add_border_frame(self, img: Image.Image,
                           style: dict) -> Image.Image:
        """Add a professional border frame with subtle outer glow."""
        w, h = img.size
        draw = ImageDraw.Draw(img)

        border_color = style["border_color"]
        glow = style["border_glow"]

        # Outer glow lines (thicker, semi-transparent)
        for offset in range(4, 0, -1):
            alpha = glow[3] // (offset + 1)
            glow_rgba = (*glow[:3], alpha)
            # Draw on a temp layer for alpha support
            temp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            temp_draw = ImageDraw.Draw(temp)
            temp_draw.rounded_rectangle(
                [offset, offset, w - offset - 1, h - offset - 1],
                radius=12, outline=glow_rgba, width=2
            )
            temp = temp.filter(ImageFilter.GaussianBlur(radius=2))
            img = Image.alpha_composite(img, temp)

        # Crisp inner border
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle(
            [2, 2, w - 3, h - 3],
            radius=10, outline=(*border_color, 220), width=2
        )

        return img

    def _add_corner_accents(self, img: Image.Image,
                             style: dict) -> Image.Image:
        """Add small accent marks in corners for a polished look."""
        w, h = img.size
        accent = (*style["accent_secondary"], 180)
        length = 30
        margin = 12
        width = 2

        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # Top-left
        draw.line([(margin, margin), (margin + length, margin)],
                  fill=accent, width=width)
        draw.line([(margin, margin), (margin, margin + length)],
                  fill=accent, width=width)

        # Top-right
        draw.line([(w - margin, margin), (w - margin - length, margin)],
                  fill=accent, width=width)
        draw.line([(w - margin, margin), (w - margin, margin + length)],
                  fill=accent, width=width)

        # Bottom-left
        draw.line([(margin, h - margin), (margin + length, h - margin)],
                  fill=accent, width=width)
        draw.line([(margin, h - margin), (margin, h - margin - length)],
                  fill=accent, width=width)

        # Bottom-right
        draw.line([(w - margin, h - margin), (w - margin - length, h - margin)],
                  fill=accent, width=width)
        draw.line([(w - margin, h - margin), (w - margin, h - margin - length)],
                  fill=accent, width=width)

        return Image.alpha_composite(img, overlay)

    def _add_subtle_grain(self, img: Image.Image,
                           opacity: int = 8) -> Image.Image:
        """Add very subtle film grain for visual depth."""
        import random
        w, h = img.size
        grain = Image.new("RGBA", (w, h), (0, 0, 0, 0))

        # Use a sparse grain pattern (every 3rd pixel) for performance
        pixels = grain.load()
        for y in range(0, h, 3):
            for x in range(0, w, 3):
                v = random.randint(-opacity, opacity)
                if v > 0:
                    pixels[x, y] = (255, 255, 255, v)
                else:
                    pixels[x, y] = (0, 0, 0, abs(v))

        grain = grain.filter(ImageFilter.GaussianBlur(radius=1))
        return Image.alpha_composite(img, grain)

    def create_transition_frame(self, frame_a: Image.Image,
                                 frame_b: Image.Image,
                                 progress: float,
                                 transition: str = "crossfade") -> Image.Image:
        """
        Create a smooth transition frame between two animation frames.

        Args:
            frame_a: The outgoing frame.
            frame_b: The incoming frame.
            progress: Transition progress 0.0 (all A) to 1.0 (all B).
            transition: Transition type (crossfade, slide_left, glow_dissolve).

        Returns:
            The blended transition frame.
        """
        # Ensure same size
        if frame_a.size != frame_b.size:
            frame_b = frame_b.resize(frame_a.size, Image.LANCZOS)

        # Ease-in-out curve for smoother transitions
        t = progress * progress * (3 - 2 * progress)

        if transition == "crossfade":
            return Image.blend(frame_a.convert("RGB"), frame_b.convert("RGB"), t)

        elif transition == "slide_left":
            w, h = frame_a.size
            offset = int(w * t)
            canvas = Image.new("RGB", (w, h))
            canvas.paste(frame_a.convert("RGB"), (-offset, 0))
            canvas.paste(frame_b.convert("RGB"), (w - offset, 0))
            return canvas

        elif transition == "glow_dissolve":
            # Crossfade with a bright flash in the middle
            flash_intensity = math.sin(progress * math.pi) * 0.3
            blended = Image.blend(frame_a.convert("RGB"),
                                  frame_b.convert("RGB"), t)
            if flash_intensity > 0.01:
                white = Image.new("RGB", blended.size, (255, 255, 255))
                blended = Image.blend(blended, white, flash_intensity)
            return blended

        return Image.blend(frame_a.convert("RGB"), frame_b.convert("RGB"), t)

    def add_highlight_glow(self, frame: Image.Image,
                            highlight_region: Optional[Tuple] = None,
                            glow_color: Tuple = (255, 180, 0),
                            radius: int = 20,
                            alpha: int = 60) -> Image.Image:
        """
        Add a glowing highlight to a specific region of a frame.
        Used for flow animations to show the 'current' step.

        Args:
            frame: The diagram frame.
            highlight_region: (x1, y1, x2, y2) bounding box or None for full glow.
            glow_color: RGB color of the glow.
            radius: Blur radius for the glow.
            alpha: Maximum opacity of the glow.

        Returns:
            Frame with glow overlay.
        """
        frame_rgba = frame.convert("RGBA")
        w, h = frame.size
        glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(glow_layer)

        if highlight_region:
            x1, y1, x2, y2 = highlight_region
            draw.rounded_rectangle(
                [x1, y1, x2, y2],
                radius=8, fill=(*glow_color, alpha)
            )
        else:
            # Full-frame subtle glow
            draw.rectangle([0, 0, w, h], fill=(*glow_color, alpha // 4))

        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=radius))
        result = Image.alpha_composite(frame_rgba, glow_layer)
        return result.convert("RGB")
