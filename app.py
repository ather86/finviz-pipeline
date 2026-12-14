import streamlit as st
import asyncio
import sys
import logging
import json
import os
import re
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv, set_key

# Load environment variables
load_dotenv()

# Add the 'src' directory to the Python path for module imports
src_path = str(Path(__file__).parent / "src")
if src_path not in sys.path:
    sys.path.insert(0, src_path)

from src.main import run_pipeline
from src.llm_provider import create_provider, load_config, save_config


# --- Logging Function ---
def log_generation(requirement, time_taken, success, provider_name="unknown"):
    """Log generation analytics"""
    try:
        log_entry = {
            "timestamp": datetime.now().isoformat(),
            "requirement": requirement[:100],
            "time_seconds": time_taken,
            "success": success,
            "provider": provider_name,
        }

        log_dir = Path("logs")
        log_dir.mkdir(exist_ok=True)

        with open(log_dir / "generation_logs.jsonl", "a") as f:
            f.write(json.dumps(log_entry) + "\n")
    except Exception as e:
        logging.warning(f"Failed to log generation: {e}")


def _to_linkedin_bold(markdown_text: str) -> str:
    """Convert **bold** segments to Unicode bold for LinkedIn pasting."""
    bold_map = {}
    for i in range(26):
        bold_map[chr(ord('A') + i)] = chr(0x1D400 + i)
        bold_map[chr(ord('a') + i)] = chr(0x1D41A + i)
    for i in range(10):
        bold_map[str(i)] = chr(0x1D7CE + i)

    def _boldify(text: str) -> str:
        return "".join(bold_map.get(ch, ch) for ch in text)

    def _replace(match: re.Match) -> str:
        return _boldify(match.group(1))

    return re.sub(r"\*\*(.+?)\*\*", _replace, markdown_text, flags=re.DOTALL)


def _clean_post_text(markdown_text: str) -> str:
    """Remove headings and bullets for a shorter post-friendly version."""
    lines = []
    for line in markdown_text.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append("")
            continue
        if stripped.startswith("Banking Process Flow Explanation"):
            continue
        if set(stripped) == {"="}:
            continue
        if stripped.startswith("Requirement:") or stripped.startswith("Generated:"):
            continue
        stripped = re.sub(r"^\*\*(Process Overview|Key Steps|Systems Involved)\*\*\s*-?\s*", "", stripped)
        stripped = re.sub(r"^#+\s+", "", stripped)
        stripped = re.sub(r"^[-*]\s+", "", stripped)
        stripped = re.sub(r"^\d+\.\s+", "", stripped)
        lines.append(stripped)

    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def _render_copy_button(text: str, key: str, theme: str) -> None:
        """Render a small copy-to-clipboard button for the provided text."""
        safe_text = text.replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$")
        if theme == "dark":
                bg_color = "#3B82F6"
                border_color = "#1D4ED8"
                msg_color = "#93C5FD"
        else:
                bg_color = "#2B6CB0"
                border_color = "#1E4E8C"
                msg_color = "#2B6CB0"

        html = f"""
        <div style="margin: 4px 0 12px 0;">
            <button id="copy-btn-{key}" style="padding:6px 12px;border-radius:6px;border:1px solid {border_color};background:{bg_color};color:#fff;cursor:pointer;">
                Copy to clipboard
            </button>
            <span id="copy-msg-{key}" style="margin-left:8px;color:{msg_color};font-size:0.9em;"></span>
        </div>
        <script>
            const btn = document.getElementById('copy-btn-{key}');
            const msg = document.getElementById('copy-msg-{key}');
            if (btn) {{
                btn.addEventListener('click', async () => {{
                    try {{
                        await navigator.clipboard.writeText(`{safe_text}`);
                        msg.textContent = 'Copied.';
                        setTimeout(() => msg.textContent = '', 1500);
                    }} catch (e) {{
                        msg.textContent = 'Copy failed.';
                    }}
                }});
            }}
        </script>
        """
        st.components.v1.html(html, height=40)


def _prepare_post_text(markdown_text: str, use_bold: bool, clean: bool) -> str:
    """Prepare text for LinkedIn posting with optional bold and cleanup."""
    text = _clean_post_text(markdown_text) if clean else markdown_text
    return _to_linkedin_bold(text) if use_bold else text


def _render_pipeline_result(pipeline_result: dict, elapsed_time: float,
                            requirement_text: str, provider_display: str,
                            diagram_type: str, theme_choice: str,
                            selected_theme: str,
                            show_celebration: bool = False) -> bool:
    """Render the pipeline results and return success state."""
    if not pipeline_result:
        st.error("Pipeline finished, but no outputs were generated.")
        return False

    # --- Handle Animation Result ---
    if pipeline_result.get("type") == "animation":
        gif_path = pipeline_result.get("path")
        if not (gif_path and os.path.exists(gif_path)):
            st.error("Pipeline finished, but the animation GIF file was not found.")
            return False

        st.success(f"Animated GIF generated in {elapsed_time:.1f}s!")
        st.image(str(gif_path))

        # Display static PNG of full diagram
        png_path = pipeline_result.get("png_path")
        if png_path and os.path.exists(png_path):
            st.divider()
            st.subheader("Full Diagram (Static)")
            st.image(png_path, caption="Complete Process Diagram",
                     width=1200)

        # Display text explanation
        text_path = pipeline_result.get("text_path")
        if text_path and os.path.exists(text_path):
            st.divider()
            st.subheader("Process Flow Explanation")
            with open(text_path, "r", encoding="utf-8") as f:
                explanation_text = f.read()
            st.markdown(explanation_text)

            st.subheader("Post Text (LinkedIn-ready)")
            format_choice = st.radio(
                "Post formatting",
                ["Markdown", "LinkedIn Bold"],
                horizontal=True,
                key="linkedin_format_animation"
            )
            clean_choice = st.checkbox(
                "Clean short version (remove headings/bullets)",
                key="linkedin_clean_animation"
            )
            linkedin_text = _prepare_post_text(
                explanation_text,
                use_bold=(format_choice == "LinkedIn Bold"),
                clean=clean_choice
            )
            st.text_area(
                "Copy and paste into LinkedIn",
                value=linkedin_text,
                height=220,
                key="linkedin_text_animation"
            )
            _render_copy_button(linkedin_text, "animation", selected_theme)

        # Download buttons
        st.divider()
        st.subheader("Export & Share")
        has_png = png_path and os.path.exists(png_path)
        has_text = text_path and os.path.exists(text_path)
        num_cols = 1 + int(bool(has_png)) + int(bool(has_text)) + int(bool(has_text)) + 1
        dl_cols = st.columns(num_cols)
        col_idx = 0
        with dl_cols[col_idx]:
            with open(gif_path, "rb") as gif_file:
                st.download_button(
                    label="GIF",
                    data=gif_file,
                    file_name=os.path.basename(gif_path),
                    mime="image/gif",
                    use_container_width=True
                )
        col_idx += 1
        if has_png:
            with dl_cols[col_idx]:
                with open(png_path, "rb") as img_file:
                    st.download_button(
                        label="PNG",
                        data=img_file.read(),
                        file_name=os.path.basename(png_path),
                        mime="image/png",
                        use_container_width=True
                    )
            col_idx += 1
        if has_text:
            with dl_cols[col_idx]:
                with open(text_path, "r", encoding="utf-8") as f:
                    st.download_button(
                        label="Text",
                        data=f.read(),
                        file_name=os.path.basename(text_path),
                        mime="text/plain",
                        use_container_width=True
                    )
            col_idx += 1
            with dl_cols[col_idx]:
                st.download_button(
                    label="Post Text",
                    data=linkedin_text,
                    file_name=os.path.basename(text_path).replace(".txt", "_post.txt"),
                    mime="text/plain",
                    use_container_width=True
                )
            col_idx += 1
        with dl_cols[col_idx]:
            st.metric("Time", f"{elapsed_time:.1f}s")

        if show_celebration:
            st.balloons()
        return True

    # --- Handle Static Diagram Result ---
    if pipeline_result.get("type") == "static":
        paths = pipeline_result.get("paths")
        if not paths:
            st.error("Pipeline finished, but output paths were not found.")
            return False

        png_path, text_path, mermaid_path = paths
        st.success(f"Pipeline finished in {elapsed_time:.1f}s!")

        # Display the diagram
        st.image(png_path, caption="Generated Process Diagram", width=1200)

        # Display styled image if available
        styled_path = pipeline_result.get("styled_path")
        if styled_path and os.path.exists(styled_path):
            st.divider()
            st.subheader("Professional Styled Version")
            st.image(styled_path, caption="Enhanced Visual (text-safe styling)", width=1200)

        # Display text explanation
        st.divider()
        st.subheader("Process Flow Explanation")

        with open(text_path, "r", encoding="utf-8") as f:
            explanation_text = f.read()

        st.markdown(explanation_text)

        st.subheader("Post Text (LinkedIn-ready)")
        format_choice = st.radio(
            "Post formatting",
            ["Markdown", "LinkedIn Bold"],
            horizontal=True,
            key="linkedin_format_static"
        )
        clean_choice = st.checkbox(
            "Clean short version (remove headings/bullets)",
            key="linkedin_clean_static"
        )
        linkedin_text = _prepare_post_text(
            explanation_text,
            use_bold=(format_choice == "LinkedIn Bold"),
            clean=clean_choice
        )
        st.text_area(
            "Copy and paste into LinkedIn",
            value=linkedin_text,
            height=220,
            key="linkedin_text_static"
        )
        _render_copy_button(linkedin_text, "static", selected_theme)

        # --- Export Section ---
        st.divider()
        st.subheader("Export & Share")

        col1, col2, col3, col4, col5, col6 = st.columns(6)

        with col1:
            if os.path.exists(png_path):
                with open(png_path, "rb") as img_file:
                    st.download_button(
                        label="PNG",
                        data=img_file.read(),
                        file_name=os.path.basename(png_path),
                        mime="image/png",
                        use_container_width=True
                    )

        with col2:
            if os.path.exists(text_path):
                with open(text_path, "r", encoding="utf-8") as f:
                    st.download_button(
                        label="Text",
                        data=f.read(),
                        file_name=os.path.basename(text_path),
                        mime="text/plain",
                        use_container_width=True
                    )

        with col3:
            if os.path.exists(text_path):
                st.download_button(
                    label="Post Text",
                    data=linkedin_text,
                    file_name=os.path.basename(text_path).replace(".txt", "_post.txt"),
                    mime="text/plain",
                    use_container_width=True
                )

        with col4:
            if os.path.exists(mermaid_path):
                with open(mermaid_path, "r", encoding="utf-8") as f:
                    st.download_button(
                        label="Mermaid",
                        data=f.read(),
                        file_name=os.path.basename(mermaid_path),
                        mime="text/plain",
                        use_container_width=True
                    )

        with col5:
            if styled_path and os.path.exists(styled_path):
                with open(styled_path, "rb") as f:
                    st.download_button(
                        label="Styled PNG",
                        data=f.read(),
                        file_name=os.path.basename(styled_path),
                        mime="image/png",
                        use_container_width=True
                    )

        with col6:
            st.metric("Time", f"{elapsed_time:.1f}s")

        # Generation details
        st.divider()
        with st.expander("Generation Details"):
            c1, c2, c3, c4 = st.columns(4)
            with c1:
                st.write(f"**Time Taken:** {elapsed_time:.2f}s")
            with c2:
                st.write(f"**Provider:** {provider_display}")
            with c3:
                st.write(f"**Diagram Type:** {DIAGRAM_TYPE_LABELS[diagram_type]}")
            with c4:
                st.write(f"**Theme:** {theme_choice}")

            st.write(f"**Process Description:** {requirement_text[:200]}...")
            st.write(f"**Output Directory:** `output/`")

        if show_celebration:
            st.balloons()
        return True

    st.error("Pipeline returned an unexpected result type.")
    return False


# --- Streamlit Page Configuration ---
st.set_page_config(
    page_title="FinViz Pipeline - AI-Powered Process Diagrams",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- Custom CSS ---
st.markdown("""
<style>
    .main-header {
        text-align: center;
        padding: 2rem;
        background: linear-gradient(135deg, #1A365D 0%, #2B6CB0 50%, #3182CE 100%);
        border-radius: 10px;
        color: white;
        margin-bottom: 2rem;
    }
    .main-header h1 { margin: 0; font-size: 2.5em; }
    .main-header p { margin: 0.5rem 0 0 0; font-size: 1.1em; opacity: 0.9; }
</style>

<div class="main-header">
    <h1>FinViz Pipeline</h1>
    <p>AI-Powered Banking Process Visualization</p>
</div>
""", unsafe_allow_html=True)

# --- Display Stats/Metrics ---
col1, col2, col3 = st.columns(3)
with col1:
    st.metric("Generation Time", "~5-10s", "avg")
with col2:
    st.metric("Diagram Types", "5", "flowchart, sequence, ER, C4, state")
with col3:
    st.metric("Export Formats", "PNG/GIF/MMD", "export")

st.divider()

# --- Process Templates (organized by diagram type) ---
TEMPLATES = {
    "flowchart": {
        "Wire Transfer Flow": (
            "A customer initiates an international wire transfer requesting "
            "to send funds to a beneficiary bank account. The transaction "
            "requires KYC verification, compliance checks, SWIFT MT103 messaging, "
            "core banking processing, and ledger reconciliation."
        ),
        "Check Clearing System": (
            "Generate a diagram to describe the check clearing system including "
            "cheque deposit, KYC/AML checks, SWIFT MT103 messaging, API gateway "
            "routing, core banking processing, ledger reconciliation, and fraud detection."
        ),
        "Payment Settlement": (
            "A retail customer initiates a payment transaction through the "
            "banking system. The transaction flows through the core banking "
            "system, fraud detection, settlement, escrow accounts, and notification services."
        ),
        "KYC/AML Process": (
            "A new customer onboarding process requiring Know Your Customer "
            "verification, Anti-Money Laundering screening, document verification, "
            "risk assessment, and regulatory compliance checks."
        ),
        "Cross-Border Transfer": (
            "A cross-border payment involving multiple intermediate banks, "
            "SWIFT messaging, forex conversion, correspondent banking, "
            "reconciliation, and audit trails."
        ),
    },
    "sequence": {
        "SWIFT MT103 Message Flow": (
            "Show the complete SWIFT MT103 message lifecycle between an originating bank, "
            "correspondent bank, and beneficiary bank. Include message validation, "
            "sanctions screening, acknowledgments (MT199), and settlement confirmation."
        ),
        "PSD2 SCA Authentication": (
            "Show the Strong Customer Authentication flow under PSD2 regulation. "
            "Include the customer, TPP (Third Party Provider), ASPSP (bank), "
            "consent management, token exchange, and account information retrieval."
        ),
        "Real-Time Payment Processing": (
            "Show a real-time payment flow between customer app, payment gateway, "
            "fraud engine, core banking, clearing house, and beneficiary bank "
            "with acknowledgments and status callbacks."
        ),
    },
    "er": {
        "Core Banking Data Model": (
            "Create an entity relationship diagram for a core banking system showing "
            "Customer, Account, Transaction, Branch, Loan, Card, and Beneficiary entities "
            "with their attributes and relationships."
        ),
        "KYC Entity Relationships": (
            "Create an ER diagram for a KYC/AML system showing Customer, Identity Document, "
            "Risk Profile, Screening Result, Watchlist Match, Case, and Regulatory Report "
            "entities with their relationships."
        ),
    },
    "c4_context": {
        "Open Banking Architecture": (
            "Create a C4 Context diagram for an Open Banking platform showing the customer, "
            "mobile banking app, API gateway, core banking system, payment processor, "
            "identity provider, and external systems like SWIFT, card networks, and regulators."
        ),
        "Payment Gateway System Context": (
            "Create a C4 Context diagram for a payment gateway system showing merchants, "
            "consumers, the payment gateway, acquiring bank, issuing bank, card networks, "
            "fraud detection service, and regulatory reporting systems."
        ),
    },
    "state": {
        "Payment Transaction Lifecycle": (
            "Create a state diagram showing the lifecycle of a payment transaction through "
            "states: Initiated, Validating, Authorized, Processing, Clearing, Settled, "
            "Completed. Include error states: Rejected, Failed, Reversed, and On-Hold."
        ),
        "Loan Application States": (
            "Create a state diagram for a loan application lifecycle including states: "
            "Draft, Submitted, UnderReview, DocumentsRequested, CreditCheck, "
            "Approved, Disbursed, Active, Delinquent, Closed, Rejected."
        ),
    },
}

DIAGRAM_TYPE_LABELS = {
    "flowchart": "Flowchart (graph TD)",
    "sequence": "Sequence Diagram",
    "er": "ER Diagram (Entity Relationship)",
    "c4_context": "C4 Context (Architecture)",
    "state": "State Diagram (Lifecycle)",
}

# ===========================
# SIDEBAR CONFIGURATION
# ===========================

st.sidebar.header("Settings")

# --- Load persisted config ---
_persisted_cfg = load_config()

# --- LLM Provider Selection ---
PROVIDER_OPTIONS = [
    "Smart Dual (Recommended)",
    "Gemini (Cloud)",
    "Ollama (Local)",
]
env_provider = os.getenv("LLM_PROVIDER", "dual")
_default_idx = {"dual": 0, "gemini": 1, "ollama": 2}.get(env_provider, 0)
provider_choice = st.sidebar.radio(
    "AI Provider",
    PROVIDER_OPTIONS,
    index=_default_idx,
    help=(
        "**Smart Dual**: Gemini for diagram generation (superior Mermaid syntax), "
        "Ollama for text explanations (fast, local).\n\n"
        "**Gemini**: Cloud-only. Best diagram quality.\n\n"
        "**Ollama**: Local-only. Requires Ollama running."
    ),
)

# --- Gemini Configuration (shown for Dual and Gemini modes) ---
_needs_gemini = provider_choice in ("Smart Dual (Recommended)", "Gemini (Cloud)")
gemini_key = ""
gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

if _needs_gemini:
    # Try .env first, then config.json
    gemini_key = os.getenv("GEMINI_API_KEY", "") or _persisted_cfg.get("gemini_api_key", "")
    if not gemini_key:
        gemini_key = st.sidebar.text_input(
            "Gemini API Key", type="password",
            help="Get a free key from https://ai.google.dev/aistudio",
        )
    if gemini_key:
        with st.sidebar.expander("Gemini Model", expanded=False):
            gemini_model = st.text_input(
                "Model name",
                value=gemini_model,
                help="e.g. gemini-2.5-flash, gemini-2.0-flash, gemini-1.5-pro",
                key="gemini_model_input",
            )
    # Save key button
    if gemini_key and st.sidebar.button("Save API Key", key="save_gemini_key"):
        # Save to both .env and config.json for persistence
        env_path = Path(__file__).parent / ".env"
        set_key(str(env_path), "GEMINI_API_KEY", gemini_key)
        _persisted_cfg["gemini_api_key"] = gemini_key
        _persisted_cfg["gemini_model"] = gemini_model
        save_config(_persisted_cfg)
        st.sidebar.success("API key saved!")

# --- Ollama Configuration (shown for Dual and Ollama modes) ---
_needs_ollama = provider_choice in ("Smart Dual (Recommended)", "Ollama (Local)")
ollama_model = os.getenv("OLLAMA_MODEL", "llama3.1")
ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")

if _needs_ollama:
    with st.sidebar.expander("Ollama Settings", expanded=False):
        ollama_model = st.text_input(
            "Ollama Model",
            value=ollama_model,
            help="e.g. llama3.1, llama3, mistral, qwen2.5",
            key="ollama_model_input",
        )
        ollama_url = st.text_input(
            "Ollama URL",
            value=os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat"),
            help="Usually http://localhost:11434/api/chat",
            key="ollama_url_input",
        )

# --- Build display name ---
if provider_choice == "Smart Dual (Recommended)":
    provider_display = f"Dual (Gemini {gemini_model} + Ollama {ollama_model})"
elif provider_choice == "Gemini (Cloud)":
    provider_display = f"Gemini ({gemini_model})"
else:
    provider_display = f"Ollama ({ollama_model})"

# --- 2-Pass Enhancement Toggle ---
enable_enhance = st.sidebar.checkbox(
    "2-Pass Visual Enhancement",
    value=True,
    help=(
        "After generating the diagram, a second LLM pass enriches colours, "
        "labels, and grouping for maximum visual impact. "
        "Adds ~3-5 seconds but dramatically improves quality."
    ),
)

# --- Theme Toggle ---
st.sidebar.header("Theme")
theme_choice = st.sidebar.radio(
    "Visual Theme",
    ["Light", "Dark"],
    help="Dark theme produces eye-catching diagrams for LinkedIn.",
    horizontal=True,
)
selected_theme = "dark" if theme_choice == "Dark" else "light"

# --- Diagram Type ---
st.sidebar.header("Diagram Type")
diagram_type = st.sidebar.selectbox(
    "Select diagram type",
    list(DIAGRAM_TYPE_LABELS.keys()),
    format_func=lambda x: DIAGRAM_TYPE_LABELS[x],
    help="Choose the type of diagram to generate."
)

# --- Professional Styling ---
st.sidebar.header("Professional Styling")
ai_stylize = st.sidebar.checkbox(
    "Apply Professional Style",
    value=True,
    help="Apply visual enhancements (gradient overlays, glow effects, color grading) while keeping text perfectly readable."
)

style_preset = "fintech"
if ai_stylize:
    STYLE_LABELS = {
        "fintech": "Fintech Glow — Deep navy + cyan glow",
        "corporate": "Corporate Clean — Light professional blue",
        "dark_neon": "Dark Neon — Neon accents on dark",
        "emerald": "Emerald Finance — Green + gold fintech",
    }
    style_preset = st.sidebar.selectbox(
        "Style Preset",
        list(STYLE_LABELS.keys()),
        format_func=lambda x: STYLE_LABELS[x],
        index=2 if selected_theme == "dark" else 0,
        help="Choose the visual enhancement style. All styles preserve text readability."
    )

# --- Template Selection ---
st.sidebar.header("Quick Templates")
available_templates = TEMPLATES.get(diagram_type, {})
template_names = ["Custom"] + list(available_templates.keys())
template_choice = st.sidebar.radio(
    "Choose a template or create custom:",
    template_names,
    help="Select a template to auto-fill the requirement",
    key="template_choice"
)

# ===========================
# MAIN CONTENT
# ===========================

st.subheader("Process Description")

# Initialize session state
if 'requirement_text' not in st.session_state:
    st.session_state.requirement_text = ""

# Update session state when a template is chosen
if st.session_state.template_choice != "Custom":
    template_text = available_templates.get(st.session_state.template_choice, "")
    if template_text:
        st.session_state.requirement_text = template_text.strip()

requirement_text = st.text_area(
    "Enter your banking functional requirement or use a template",
    key="requirement_text",
    height=150,
    placeholder="e.g., A user initiates a SEPA transfer which requires MFA and then a ledger update."
)

col1, col2 = st.columns([3, 1])
with col2:
    generate_button = st.button("Generate", use_container_width=True, type="primary")

animation_checkbox = st.checkbox(
    "Generate Animated GIF",
    value=False,
    help="Create a step-by-step animated GIF of the process. Takes longer."
)

animation_style = "progressive"
if animation_checkbox:
    animation_style = st.selectbox(
        "Animation Style",
        options=["progressive", "flow", "slide"],
        format_func=lambda x: {
            "progressive": "Progressive Build -- nodes added one by one",
            "flow": "Flow Animation -- highlight walks through complete diagram",
            "slide": "Slide Carousel -- each frame focuses on one phase"
        }[x],
        help=(
            "Progressive Build: Diagram builds up incrementally with highlights.\n"
            "Flow Animation: Complete diagram shown, highlight moves through each step.\n"
            "Slide Carousel: Each frame is a focused slide on one section."
        )
    )

# ===========================
# PIPELINE EXECUTION
# ===========================

if generate_button:
    if not requirement_text.strip():
        st.warning("Please enter a requirement.")
        st.stop()

    # Build the LLM provider
    try:
        if provider_choice == "Smart Dual (Recommended)":
            if not gemini_key:
                st.error("Gemini API Key is required for Dual mode. Enter it in the sidebar.")
                st.stop()
            ollama_url_val = ollama_url if _needs_ollama else os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")
            provider = create_provider(
                "dual",
                api_key=gemini_key,
                gemini_model=gemini_model,
                ollama_model=ollama_model,
                ollama_url=ollama_url_val,
            )
        elif provider_choice == "Gemini (Cloud)":
            if not gemini_key:
                st.error("Gemini API Key is required. Set it in your .env file or enter it in the sidebar.")
                st.stop()
            provider = create_provider("gemini", api_key=gemini_key, model=gemini_model)
        else:
            ollama_url_val = ollama_url if _needs_ollama else os.getenv("OLLAMA_URL", "http://localhost:11434/api/chat")
            provider = create_provider("ollama", model=ollama_model, url=ollama_url_val)
    except Exception as e:
        st.error(f"Failed to initialize AI provider: {e}")
        st.stop()

    elapsed_time = 0.0
    start_time = None

    with st.spinner(f"Pipeline running with {provider.display_name}..."):
        try:
            start_time = datetime.now()
            pipeline_result = asyncio.run(run_pipeline(
                requirement_text,
                provider=provider,
                animated=animation_checkbox,
                animation_style=animation_style,
                diagram_type=diagram_type,
                theme=selected_theme,
                ai_stylize=ai_stylize,
                style_preset=style_preset,
                enable_enhance_pass=enable_enhance,
            ))

            if start_time:
                elapsed_time = (datetime.now() - start_time).total_seconds()

            if not pipeline_result:
                st.error("Pipeline finished, but no outputs were generated.")
                log_generation(requirement_text, elapsed_time, False, provider.display_name)
                st.stop()

            render_context = {
                "pipeline_result": pipeline_result,
                "elapsed_time": elapsed_time,
                "requirement_text": requirement_text,
                "provider_display": provider.display_name,
                "diagram_type": diagram_type,
                "theme_choice": theme_choice,
                "selected_theme": selected_theme,
            }

            success = _render_pipeline_result(**render_context, show_celebration=True)
            log_generation(requirement_text, elapsed_time, success, provider.display_name)

            st.session_state.last_result = {
                **render_context,
                "show_celebration": False
            }

        except (ConnectionError, RuntimeError) as e:
            st.error(f"AI Backend Error: {e}")
            log_generation(requirement_text, elapsed_time, False, provider.display_name)
        except Exception as e:
            st.error("An error occurred during the pipeline execution:")
            st.exception(e)
            log_generation(requirement_text, elapsed_time, False, provider.display_name)

if not generate_button and st.session_state.get("last_result"):
    _render_pipeline_result(**st.session_state.last_result)

st.divider()

# --- Example Gallery ---
st.subheader("Example Templates by Diagram Type")
with st.expander("Browse All Templates"):
    for dtype, templates in TEMPLATES.items():
        st.write(f"**{DIAGRAM_TYPE_LABELS[dtype]}**")
        for name, desc in templates.items():
            if st.button(f"Load: {name}", key=f"tmpl_{dtype}_{name}"):
                st.session_state.requirement_text = desc.strip()
                st.rerun()
        st.write("---")

st.divider()

# --- Sidebar Information ---
st.sidebar.header("About")
st.sidebar.info(
    "**FinViz Pipeline** uses AI to convert banking process descriptions "
    "into professional process flow diagrams instantly.\n\n"
    "**Smart Dual LLM** routes diagram generation to Gemini (superior "
    "Mermaid syntax) and text explanations to Ollama (fast, local).\n\n"
    "Supports 5 diagram types:\n"
    "- Flowcharts (process flows)\n"
    "- Sequence Diagrams (API/messaging)\n"
    "- ER Diagrams (data models)\n"
    "- C4 Architecture (system context)\n"
    "- State Diagrams (lifecycles)"
)
