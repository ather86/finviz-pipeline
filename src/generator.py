import asyncio
import os
import logging
from pathlib import Path
from typing import Optional
import shutil
import subprocess
import re
import sys


class MermaidGenerator:
    """Generates PNG diagrams from Mermaid code using mermaid-cli."""

    def __init__(self, output_dir: str = "output"):
        self.output_dir = output_dir
        Path(self.output_dir).mkdir(parents=True, exist_ok=True)
        self.logger = logging.getLogger(__name__)

    async def mermaid_to_png(self, mmd_path: Path, png_path: Path,
                             scale: int = 3, theme: str = "light") -> str:
        """
        Convert a .mmd file to a PNG file using mermaid-cli.

        Args:
            mmd_path: Path to the input Mermaid file.
            png_path: Path for the output PNG file.
            scale: Resolution scale factor (default 3x for high-res output).
            theme: "light" or "dark" - selects the theme config file.

        Returns:
            Path to the generated PNG file.
        """
        if not shutil.which("mmdc"):
            raise RuntimeError(
                "mermaid-cli (mmdc) was not found in your system PATH. "
                "Please install it globally using: npm install -g @mermaid-js/mermaid-cli"
            )

        src_dir = Path(__file__).parent
        if theme == "dark":
            theme_path = src_dir / "theme_dark.json"
            css_path = src_dir / "mermaid_premium_dark.css"
            bg_color = "#0D1117"
        else:
            theme_path = src_dir / "theme.json"
            css_path = src_dir / "mermaid_premium_light.css"
            bg_color = "white"

        # Fall back to light theme if dark theme file doesn't exist
        if not theme_path.exists():
            theme_path = src_dir / "theme.json"
            css_path = src_dir / "mermaid_premium_light.css"
            bg_color = "white"

        cmd = ["mmdc", "-i", str(mmd_path), "-o", str(png_path),
               "-b", bg_color, "-c", str(theme_path), "-s", str(scale)]

        # Inject premium CSS if available
        if css_path.exists():
            cmd.extend(["-C", str(css_path)])
        self.logger.debug(f"Running command: {cmd}")

        is_windows = sys.platform == "win32"
        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                None,
                lambda: subprocess.run(cmd, shell=is_windows,
                                       capture_output=True, text=False)
            )
        except Exception as e:
            self.logger.error(f"Error executing mmdc for frame: {str(e)}")
            raise RuntimeError(f"Failed to execute mermaid-cli for frame: {str(e)}")

        if result.returncode != 0:
            error_msg = result.stderr.decode(errors='ignore') if result.stderr else ""
            self.logger.error(f"mmdc failed for {mmd_path}: {error_msg}")
            if result.stdout:
                self.logger.error(f"mmdc stdout: {result.stdout.decode(errors='ignore')}")
            raise RuntimeError(f"mermaid-cli failed for {mmd_path}. Error: {error_msg.strip()}")

        self.logger.debug(f"PNG frame generated: {png_path}")
        return str(png_path)

    async def to_png(self, mermaid_code: str, filename_base: str,
                     theme: str = "light", scale: int = 3) -> str:
        """
        Convert Mermaid code to a PNG file using mermaid-cli.

        Args:
            mermaid_code: The Mermaid diagram code
            filename_base: Base filename for output (without extension)
            theme: "light" or "dark"

        Returns:
            Path to the generated PNG file
        """
        mmd_path = Path(self.output_dir) / f"{filename_base}.mmd"
        png_path = Path(self.output_dir) / f"{filename_base}.png"

        try:
            with open(mmd_path, "w", encoding="utf-8") as f:
                f.write(mermaid_code)
            self.logger.debug(f"Saved Mermaid code to {mmd_path} for PNG conversion.")
            generated_path = await self.mermaid_to_png(mmd_path, png_path,
                                                       scale=scale, theme=theme)
            return generated_path
        except Exception as e:
            self.logger.error(f"Failed during to_png conversion: {e}", exc_info=True)
            raise
