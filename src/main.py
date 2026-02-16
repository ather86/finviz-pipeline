import asyncio
import os
import logging
import json
from typing import Optional, Dict
from datetime import datetime
from .parser import BankingParser
from .generator import MermaidGenerator
from .animator import Animator
from .post_processor import PostProcessor
from .llm_provider import LLMProvider, create_provider

# Setup basic logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def _generate_logical_filename(requirement: str) -> str:
    """
    Generate a logical filename based on the requirement text and timestamp.

    Args:
        requirement: The process requirement text

    Returns:
        A safe, descriptive filename (without extension)
    """
    safe_name = requirement[:30].strip()
    safe_name = "".join(c if c.isalnum() or c == ' ' else '' for c in safe_name)
    safe_name = safe_name.replace(' ', '_').lower()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{safe_name}_{timestamp}"


async def run_pipeline(requirement: str,
                       provider: Optional[LLMProvider] = None,
                       model: str = "llama3.1",
                       animated: bool = False,
                       animation_style: str = "progressive",
                       diagram_type: str = "flowchart",
                       theme: str = "light",
                       ai_stylize: bool = False,
                       style_preset: str = "fintech",
                       enable_enhance_pass: bool = True) -> Optional[Dict]:
    """
    Orchestrates the FinViz pipeline.

    Args:
        requirement: The user's functional requirement.
        provider: An LLMProvider instance. If None, falls back to Ollama with model.
        model: Ollama model name (used only if provider is None).
        animated: Whether to generate an animated GIF.
        animation_style: Animation style - "progressive", "flow", or "slide".
        diagram_type: Diagram type - "flowchart", "sequence", "er", "c4_context", "state".
        theme: Visual theme - "light" or "dark".
        ai_stylize: Whether to apply professional visual styling.
        style_preset: Style preset for professional styling (fintech, corporate, dark_neon, emerald).
        enable_enhance_pass: Whether to run a 2nd-pass LLM enhancement on the diagram.

    Returns:
        A dictionary with pipeline results or None on failure.
    """
    logging.info(f"Starting FinViz Pipeline for: '{requirement}' "
                 f"(Animated: {animated}, Style: {animation_style}, "
                 f"Type: {diagram_type}, Theme: {theme})")

    output_filename_base = _generate_logical_filename(requirement)

    # Create provider if not supplied (backwards compatible)
    if provider is None:
        provider = create_provider("ollama", model=model)

    try:
        parser = BankingParser(provider=provider, enable_enhance_pass=enable_enhance_pass)
        target_width = 2200 if diagram_type == "c4_context" else 1200
        processor = PostProcessor(
            title=requirement[:60].strip(),
            subtitle="FinViz Pipeline",
            target_width=target_width
        )

        if animated:
            animator = Animator(output_dir="output")

            if animation_style == "flow":
                logging.info("1. Generating complete diagram for flow animation...")
                mermaid_code = await parser.text_to_mermaid(
                    requirement, diagram_type=diagram_type, theme=theme
                )
                logging.info("2. Creating flow animation frames...")
                animation_path = await animator.create_flow_animation(
                    mermaid_code, output_filename_base,
                    theme=theme, diagram_type=diagram_type
                )

            elif animation_style == "slide":
                logging.info("1. Generating slide-style frames via LLM...")
                json_steps_str = await parser.text_to_mermaid_steps(
                    requirement, animation_style="slide",
                    diagram_type=diagram_type, theme=theme
                )

                mermaid_steps = _parse_steps_json(json_steps_str)
                fixed_mermaid_steps = [
                    parser._validate_mermaid_syntax(step, diagram_type)
                    for step in mermaid_steps
                ]

                logging.info(f"Validated {len(fixed_mermaid_steps)} slide frames.")
                logging.info("2. Generating slide animation GIF...")
                animation_path = await animator.create_slide_animation(
                    fixed_mermaid_steps, output_filename_base, requirement,
                    theme=theme
                )

            else:
                logging.info("1. Parsing requirement into progressive Mermaid steps...")
                json_steps_str = await parser.text_to_mermaid_steps(
                    requirement, animation_style="progressive",
                    diagram_type=diagram_type, theme=theme
                )

                mermaid_steps = _parse_steps_json(json_steps_str)
                fixed_mermaid_steps = [
                    parser._validate_mermaid_syntax(step, diagram_type)
                    for step in mermaid_steps
                ]

                logging.info(f"Validated {len(fixed_mermaid_steps)} progressive frames.")
                logging.info("2. Generating progressive animation GIF...")
                animation_path = await animator.create_animation_from_mermaid(
                    fixed_mermaid_steps, output_filename_base,
                    theme=theme
                )

            if animation_path:
                # Generate text explanation using the final/complete mermaid code
                if animation_style == "flow":
                    explanation_mermaid = mermaid_code
                else:
                    explanation_mermaid = fixed_mermaid_steps[-1]

                logging.info("3. Generating text explanation...")
                text_explanation = await parser.mermaid_to_text_explanation(
                    requirement, explanation_mermaid
                )
                text_path = os.path.join(
                    "output", f"{output_filename_base}_explanation.txt"
                )
                with open(text_path, "w", encoding="utf-8") as f:
                    f.write("Banking Process Flow Explanation\n")
                    f.write("=" * 50 + "\n\n")
                    f.write(f"Requirement: {requirement}\n")
                    f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
                    f.write(text_explanation)
                logging.info(f"Text explanation saved to {text_path}")

                # Generate a full static PNG of the complete diagram
                logging.info("4. Rendering full static PNG of complete diagram...")
                generator = MermaidGenerator(output_dir="output")
                scale = 4 if diagram_type == "c4_context" else 3
                raw_png_path = await generator.to_png(
                    explanation_mermaid, f"{output_filename_base}_full",
                    theme=theme, scale=scale
                )
                enhanced_png_path = raw_png_path.replace('.png', '_linkedin.png')
                processor.process_static(
                    raw_png_path, enhanced_png_path,
                    title=requirement[:60], theme=theme
                )
                logging.info(f"Full static diagram saved to {enhanced_png_path}")

                logging.info("Animation pipeline finished successfully.")
                return {
                    "type": "animation",
                    "path": str(animation_path),
                    "text_path": text_path,
                    "png_path": enhanced_png_path,
                }
            else:
                logging.error("Animation pipeline failed during GIF creation.")
                return None
        else:
            # --- Static Diagram Pipeline ---
            logging.info("1. Parsing requirement into Mermaid code...")
            mermaid_code = await parser.text_to_mermaid(
                requirement, diagram_type=diagram_type, theme=theme
            )
            logging.info(f"Logic extracted from {provider.display_name}.")

            logging.info("2. Generating PNG diagram from Mermaid code...")
            generator = MermaidGenerator(output_dir="output")
            scale = 4 if diagram_type == "c4_context" else 3
            raw_png_path = await generator.to_png(
                mermaid_code, output_filename_base, theme=theme, scale=scale
            )
            logging.info(f"Raw diagram saved to {raw_png_path}")

            # Post-process for LinkedIn-ready output
            logging.info("3. Post-processing diagram for professional output...")
            enhanced_png_path = raw_png_path.replace('.png', '_linkedin.png')
            processor.process_static(raw_png_path, enhanced_png_path,
                                     title=requirement[:60], theme=theme)
            png_path = enhanced_png_path
            logging.info(f"Enhanced diagram saved to {png_path}")

            # Optional: Professional styling (replaces old ComfyUI approach)
            styled_path = None
            if ai_stylize:
                styled_path = _apply_professional_style(
                    raw_png_path, output_filename_base,
                    style_preset=style_preset, theme=theme
                )

            logging.info("4. Saving Mermaid code...")
            mermaid_path = os.path.join("output", f"{output_filename_base}.mmd")
            with open(mermaid_path, "w", encoding="utf-8") as f:
                f.write(mermaid_code)
            logging.info(f"Mermaid code saved to {mermaid_path}")

            logging.info("5. Generating text explanation...")
            text_explanation = await parser.mermaid_to_text_explanation(
                requirement, mermaid_code
            )

            text_path = os.path.join("output", f"{output_filename_base}_explanation.txt")
            with open(text_path, "w", encoding="utf-8") as f:
                f.write("Banking Process Flow Explanation\n")
                f.write("=" * 50 + "\n\n")
                f.write(f"Requirement: {requirement}\n")
                f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
                f.write(text_explanation)
            logging.info(f"Text explanation saved to {text_path}")

            result_paths = (png_path, text_path, mermaid_path)
            logging.info("Static pipeline finished successfully.")
            result = {"type": "static", "paths": result_paths}
            if styled_path:
                result["styled_path"] = styled_path
            return result

    except (ConnectionError, RuntimeError, ValueError, SystemExit) as e:
        logging.error(f"PIPELINE FAILED: {e}")
        raise
    except Exception as e:
        logging.error(f"PIPELINE FAILED: An unexpected error occurred: {e}",
                      exc_info=True)
        raise


def _parse_steps_json(json_str: str) -> list[str]:
    """Parse the JSON steps array from LLM output."""
    try:
        steps_data = json.loads(json_str)
        mermaid_steps = steps_data.get("steps")
        if not mermaid_steps or not isinstance(mermaid_steps, list):
            raise ValueError(
                "Invalid JSON structure from LLM. 'steps' array not found."
            )
        return mermaid_steps
    except json.JSONDecodeError:
        logging.error(f"Failed to decode JSON from LLM response: {json_str[:200]}")
        raise ValueError("LLM did not return valid JSON for animation steps.")


def _apply_professional_style(png_path: str, filename_base: str,
                               style_preset: str = "fintech",
                               theme: str = "light") -> Optional[str]:
    """Apply professional visual styling using PIL-based pipeline.
    This produces cinematic fintech visuals WITHOUT destroying text readability
    (unlike the old ComfyUI/Stable Diffusion approach which blurred text)."""
    try:
        from .professional_styler import ProfessionalStyler
        styler = ProfessionalStyler()
        logging.info(f"6. Applying professional '{style_preset}' styling...")
        styled_path = os.path.join("output", f"{filename_base}_styled.png")
        styler.stylize(png_path, styled_path,
                       preset=style_preset, theme=theme)
        logging.info(f"Professional styled image saved to {styled_path}")
        return styled_path
    except ImportError as e:
        logging.warning(f"Professional styling skipped: {e}")
    except Exception as e:
        logging.warning(f"Professional styling failed: {e}")
    return None


if __name__ == "__main__":
    task = "A cross-border SWIFT transaction flow with intermediate bank routing."
    try:
        asyncio.run(run_pipeline(task))
    except KeyboardInterrupt:
        print("\nPipeline cancelled by user.")
