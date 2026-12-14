from pathlib import Path
import asyncio
from src.generator import MermaidGenerator
from src.post_processor import PostProcessor
import logging
import os
import re
import shutil
from PIL import Image


class Animator:
    """
    Creates animated GIFs from a sequence of Mermaid diagrams.
    Supports three animation styles: progressive, flow, and slide.
    Features smooth crossfade transitions between frames.
    Supports light and dark themes.
    """
    # Number of intermediate frames for crossfade transitions
    TRANSITION_FRAMES = 4
    # Frame duration in ms for transition frames (faster) vs hold frames (slower)
    TRANSITION_DURATION = 120
    HOLD_DURATION_PROGRESSIVE = 1800
    HOLD_DURATION_FLOW = 1400
    HOLD_DURATION_SLIDE = 2800
    FINAL_HOLD_REPEAT = 4  # Repeat last frame N times for longer hold
    def __init__(self, output_dir="output"):
        self.output_dir = Path(output_dir)
        self.temp_dir = self.output_dir / "temp_frames"
        self.generator = MermaidGenerator(str(self.temp_dir))
        self.processor = PostProcessor()
        self.logger = logging.getLogger(__name__)

    def _create_transition_frames(self, frame_a_path: str, frame_b_path: str,
                                    num_steps: int = 4) -> list:
        """Create smooth crossfade transition frames between two images."""
        img_a = Image.open(frame_a_path).convert("RGB")
        img_b = Image.open(frame_b_path).convert("RGB")

        # Ensure same size
        if img_a.size != img_b.size:
            target_w = max(img_a.width, img_b.width)
            target_h = max(img_a.height, img_b.height)
            img_a = img_a.resize((target_w, target_h), Image.LANCZOS)
            img_b = img_b.resize((target_w, target_h), Image.LANCZOS)

        transition_images = []
        for step in range(1, num_steps + 1):
            t = step / (num_steps + 1)
            # Ease-in-out for smoother feel
            t = t * t * (3 - 2 * t)
            blended = Image.blend(img_a, img_b, t)
            transition_images.append(blended)

        img_a.close()
        img_b.close()
        return transition_images

    async def create_animation_from_mermaid(self, mermaid_steps: list[str],
                                             base_filename: str,
                                             theme: str = "light") -> Path | None:
        """
        Progressive build animation: nodes added one by one with highlight.

        Args:
            mermaid_steps: A list of Mermaid code strings, each representing a frame.
            base_filename: The base name for the output files.
            theme: "light" or "dark".

        Returns:
            The path to the generated GIF file, or None on failure.
        """
        frame_paths = await self._render_mermaid_frames(
            mermaid_steps, base_filename, scale=2, theme=theme
        )
        if not frame_paths:
            return None

        total = len(frame_paths)
        for i, fp in enumerate(frame_paths):
            self.processor.process_frame(
                png_path=fp, output_path=fp,
                frame_number=i + 1, total_frames=total,
                title=f"Step {i + 1} of {total}",
                animation_style="progressive",
                theme=theme
            )

        gif_path = self._compile_gif(frame_paths, base_filename,
                                     duration=self.HOLD_DURATION_PROGRESSIVE,
                                     theme=theme, transition=True)
        return gif_path

    async def create_flow_animation(self, mermaid_code: str,
                                     base_filename: str,
                                     theme: str = "light",
                                     diagram_type: str = "flowchart") -> Path | None:
        """
        Flow animation: complete diagram shown, highlight walks through each node.
        No extra LLM call needed - frames are generated programmatically.

        Args:
            mermaid_code: The complete Mermaid diagram code.
            base_filename: The base name for the output files.
            theme: "light" or "dark".
            diagram_type: The diagram type for node extraction.

        Returns:
            The path to the generated GIF file, or None on failure.
        """
        frames_mermaid = self._generate_flow_frames(mermaid_code, diagram_type)
        if not frames_mermaid:
            self.logger.error("Could not extract nodes for flow animation.")
            return None

        self.logger.info(f"Generated {len(frames_mermaid)} flow animation frames.")

        frame_paths = await self._render_mermaid_frames(
            frames_mermaid, f"{base_filename}_flow", scale=2, theme=theme
        )
        if not frame_paths:
            return None

        node_labels = self._extract_node_labels(mermaid_code, diagram_type)

        total = len(frame_paths)
        for i, fp in enumerate(frame_paths):
            label = node_labels[i] if i < len(node_labels) else "Complete"
            self.processor.process_frame(
                png_path=fp, output_path=fp,
                frame_number=i + 1, total_frames=total,
                title=f"Currently: {label}",
                animation_style="flow",
                theme=theme
            )

        gif_path = self._compile_gif(frame_paths, base_filename,
                                     duration=self.HOLD_DURATION_FLOW,
                                     theme=theme, transition=True)
        return gif_path

    async def create_slide_animation(self, mermaid_steps: list[str],
                                      base_filename: str,
                                      requirement: str,
                                      theme: str = "light") -> Path | None:
        """
        Slide-style animation: each frame is a focused mini-diagram for one phase.

        Args:
            mermaid_steps: A list of Mermaid code strings for each slide.
            base_filename: The base name for the output files.
            requirement: The original requirement text.
            theme: "light" or "dark".

        Returns:
            The path to the generated GIF file, or None on failure.
        """
        frame_paths = await self._render_mermaid_frames(
            mermaid_steps, f"{base_filename}_slide", scale=2, theme=theme
        )
        if not frame_paths:
            return None

        total = len(frame_paths)
        for i, fp in enumerate(frame_paths):
            slide_title = self._extract_subgraph_title(mermaid_steps[i])
            if not slide_title:
                slide_title = f"Phase {i + 1}" if i < total - 1 else "Complete Flow"
            self.processor.process_frame(
                png_path=fp, output_path=fp,
                frame_number=i + 1, total_frames=total,
                title=slide_title,
                animation_style="slide",
                theme=theme
            )

        gif_path = self._compile_gif(frame_paths, base_filename,
                                     duration=self.HOLD_DURATION_SLIDE,
                                     theme=theme, transition=True)
        return gif_path

    async def _render_mermaid_frames(self, mermaid_steps: list[str],
                                      base_filename: str,
                                      scale: int = 2,
                                      theme: str = "light") -> list[str] | None:
        """Render a list of Mermaid code strings into PNG frame files."""
        self._cleanup_frames()
        self.temp_dir.mkdir(exist_ok=True, parents=True)

        tasks = []
        for i, mmd_code in enumerate(mermaid_steps):
            frame_basename = f"{base_filename}_frame_{i:03d}"
            mmd_path = self.temp_dir / f"{frame_basename}.mmd"
            png_path = self.temp_dir / f"{frame_basename}.png"

            with open(mmd_path, "w", encoding="utf-8") as f:
                f.write(mmd_code)

            task = self.generator.mermaid_to_png(mmd_path, png_path,
                                                 scale=scale, theme=theme)
            tasks.append(task)

        self.logger.info(f"Rendering {len(tasks)} frames...")
        results = await asyncio.gather(*tasks, return_exceptions=True)

        frame_paths = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                self.logger.error(f"Failed to generate frame {i}: {result}")
                self._cleanup_frames()
                return None
            if not os.path.exists(result):
                self.logger.error(f"Frame {i} file not found: {result}")
                self._cleanup_frames()
                return None
            frame_paths.append(result)

        if not frame_paths:
            self.logger.error("No frames were generated.")
            self._cleanup_frames()
            return None

        # Don't normalize here — let post-processing size each frame naturally.
        # Normalization happens in _compile_gif() after post-processing.
        return frame_paths

    def _normalize_frame_sizes(self, frame_paths: list[str],
                                theme: str = "light"):
        """Pad all frames to the same dimensions."""
        self.logger.info("Normalizing frame sizes...")
        bg_color = (12, 16, 28) if theme == "dark" else (240, 244, 250)

        max_width = 0
        max_height = 0
        images = [Image.open(p) for p in frame_paths]
        for img in images:
            if img.width > max_width:
                max_width = img.width
            if img.height > max_height:
                max_height = img.height

        for i, img in enumerate(images):
            if img.width == max_width and img.height == max_height:
                img.close()
                continue
            padded_img = Image.new("RGB", (max_width, max_height), bg_color)
            paste_x = (max_width - img.width) // 2
            paste_y = (max_height - img.height) // 2
            padded_img.paste(img, (paste_x, paste_y))
            padded_img.save(frame_paths[i])
            img.close()

    def _compile_gif(self, frame_paths: list[str], base_filename: str,
                     duration: int = 1200,
                     theme: str = "light",
                     transition: bool = True) -> Path | None:
        """Compile frames into an animated GIF with smooth crossfade transitions."""
        gif_path = self.output_dir / f"{base_filename}_animation.gif"
        self.logger.info(f"Compiling {len(frame_paths)} frames into GIF: {gif_path}")
        try:
            # Normalize post-processed frames to identical dimensions
            self._normalize_frame_sizes(frame_paths, theme=theme)

            key_frames = [Image.open(p).convert("RGB") for p in frame_paths]

            if transition and len(key_frames) > 1:
                # Build frame sequence with crossfade transitions
                all_frames = []
                durations = []

                for i, kf in enumerate(key_frames):
                    # Add the key frame (hold)
                    all_frames.append(kf)
                    durations.append(duration)

                    # Add transition frames to next key frame
                    if i < len(key_frames) - 1:
                        transitions = self._create_transition_frames(
                            frame_paths[i], frame_paths[i + 1],
                            num_steps=self.TRANSITION_FRAMES
                        )
                        for tf in transitions:
                            all_frames.append(tf)
                            durations.append(self.TRANSITION_DURATION)

                # Hold on last frame longer
                for _ in range(self.FINAL_HOLD_REPEAT):
                    all_frames.append(key_frames[-1].copy())
                    durations.append(duration)

                # Save with variable frame durations
                all_frames[0].save(
                    str(gif_path),
                    save_all=True,
                    append_images=all_frames[1:],
                    duration=durations,
                    loop=0,
                    disposal=2,
                    optimize=False,
                )

                for f in all_frames:
                    f.close()
            else:
                # No transitions — simple frame sequence
                # Duplicate last frame for longer hold
                for _ in range(self.FINAL_HOLD_REPEAT):
                    key_frames.append(key_frames[-1].copy())

                key_frames[0].save(
                    str(gif_path),
                    save_all=True,
                    append_images=key_frames[1:],
                    duration=duration,
                    loop=0,
                    disposal=2,
                )

                for f in key_frames:
                    f.close()

            self.logger.info("Animation created successfully with smooth transitions.")
            return gif_path
        except Exception as e:
            self.logger.error(f"Failed to compile GIF: {e}")
            return None
        finally:
            self._cleanup_frames()

    def _generate_flow_frames(self, mermaid_code: str,
                               diagram_type: str = "flowchart") -> list[str]:
        """Generate flow animation frames by highlighting each node in sequence."""
        if diagram_type == "sequence":
            return self._generate_sequence_flow_frames(mermaid_code)
        elif diagram_type == "state":
            return self._generate_state_flow_frames(mermaid_code)

        # Flowchart node extraction
        node_pattern = re.compile(r'^\s*(\w+)\s*[\[\(\{]', re.MULTILINE)
        nodes = []
        seen = set()
        reserved = {'graph', 'subgraph', 'end', 'classdef', 'class', 'style',
                     'click', 'linkstyle'}
        for match in node_pattern.finditer(mermaid_code):
            node_id = match.group(1)
            if node_id.lower() not in reserved and node_id not in seen:
                nodes.append(node_id)
                seen.add(node_id)

        if not nodes:
            return []

        # Remove existing inline style lines from base code
        base_lines = []
        for line in mermaid_code.split('\n'):
            stripped = line.strip()
            if re.match(r'^\s*style\s+\w+\s+fill', stripped, re.IGNORECASE):
                continue
            base_lines.append(line)
        base_code = '\n'.join(base_lines)

        frames = []
        highlight_style = 'fill:#F6AD55,stroke:#C05621,stroke-width:4px,color:#FFFFFF'
        for node_id in nodes:
            frame_code = base_code + f'\n    style {node_id} {highlight_style}'
            frames.append(frame_code)

        # Final frame: clean complete diagram
        frames.append(base_code)
        return frames

    def _generate_sequence_flow_frames(self, mermaid_code: str) -> list[str]:
        """Generate flow frames for sequence diagrams by highlighting participants."""
        lines = mermaid_code.split('\n')
        participants = []
        for line in lines:
            match = re.match(r'\s*participant\s+(\w+)', line)
            if match:
                participants.append(match.group(1))

        if not participants:
            return []

        frames = []
        for p in participants:
            # Add a note highlighting the current participant
            frame = mermaid_code + f'\nNote over {p}: ** CURRENT **'
            frames.append(frame)
        frames.append(mermaid_code)
        return frames

    def _generate_state_flow_frames(self, mermaid_code: str) -> list[str]:
        """Generate flow frames for state diagrams by highlighting each state."""
        state_pattern = re.compile(r'^\s*(\w+)\s*:', re.MULTILINE)
        states = []
        seen = set()
        reserved = {'state', 'note', 'direction'}
        for match in state_pattern.finditer(mermaid_code):
            state_id = match.group(1)
            if state_id.lower() not in reserved and state_id not in seen:
                states.append(state_id)
                seen.add(state_id)

        if not states:
            # Try to extract from transitions: StateA --> StateB
            trans_pattern = re.compile(r'^\s*(\w+)\s*-->', re.MULTILINE)
            for match in trans_pattern.finditer(mermaid_code):
                state_id = match.group(1)
                if state_id not in seen and state_id != '[*]':
                    states.append(state_id)
                    seen.add(state_id)

        if not states:
            return []

        frames = []
        for state_id in states:
            frame = mermaid_code + f'\nnote right of {state_id} : ** CURRENT **'
            frames.append(frame)
        frames.append(mermaid_code)
        return frames

    def _extract_node_labels(self, mermaid_code: str,
                              diagram_type: str = "flowchart") -> list[str]:
        """Extract node display labels in order of appearance."""
        if diagram_type == "sequence":
            return self._extract_participant_labels(mermaid_code)
        elif diagram_type == "state":
            return self._extract_state_labels(mermaid_code)

        labels = []
        pattern = re.compile(r'(\w+)\s*[\[\(\{]+\s*([^\]\)\}]+)\s*[\]\)\}]+')
        seen = set()
        reserved = {'graph', 'subgraph', 'end', 'classdef', 'class', 'style',
                     'click', 'linkstyle'}
        for match in pattern.finditer(mermaid_code):
            node_id = match.group(1)
            label = match.group(2).strip().strip('"').strip("'")
            if node_id.lower() not in reserved and node_id not in seen:
                labels.append(label)
                seen.add(node_id)
        return labels

    def _extract_participant_labels(self, mermaid_code: str) -> list[str]:
        """Extract participant labels from a sequence diagram."""
        labels = []
        for line in mermaid_code.split('\n'):
            match = re.match(r'\s*participant\s+\w+\s+as\s+(.+)', line)
            if match:
                labels.append(match.group(1).strip())
            else:
                match = re.match(r'\s*participant\s+(\w+)', line)
                if match:
                    labels.append(match.group(1))
        return labels

    def _extract_state_labels(self, mermaid_code: str) -> list[str]:
        """Extract state labels from a state diagram."""
        labels = []
        seen = set()
        pattern = re.compile(r'^\s*(\w+)\s*:\s*(.+)', re.MULTILINE)
        for match in pattern.finditer(mermaid_code):
            state_id = match.group(1)
            if state_id not in seen and state_id.lower() not in {'state', 'note', 'direction'}:
                labels.append(match.group(2).strip())
                seen.add(state_id)
        return labels

    def _extract_subgraph_title(self, mermaid_code: str) -> str | None:
        """Extract the first subgraph title from Mermaid code."""
        match = re.search(r'subgraph\s+\w+\["?([^"\]]+)"?\]', mermaid_code)
        if match:
            return match.group(1).strip()
        match = re.search(r'subgraph\s+(.+)', mermaid_code)
        if match:
            title = match.group(1).strip().strip('"').strip("'")
            if title.lower() != 'end':
                return title
        return None

    def _cleanup_frames(self):
        """Removes the temporary frames directory."""
        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir)
