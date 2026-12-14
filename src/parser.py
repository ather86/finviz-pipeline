import re
import logging

from .llm_provider import LLMProvider, DualProvider


class BankingParser:
    """
    Parses banking requirements into Mermaid.js diagram code using an LLM provider.
    Supports multiple diagram types and themes.

    When a DualProvider is supplied the parser automatically:
      - Uses the PRIMARY (cloud) provider for Mermaid generation (complex syntax)
      - Uses the SECONDARY (local) provider for text explanations
      - Optionally runs a 2-pass enhancement on the generated diagram
    """

    def __init__(self, provider: LLMProvider, enable_enhance_pass: bool = True):
        self.provider = provider
        self.enable_enhance_pass = enable_enhance_pass
        self.logger = logging.getLogger(__name__)
        self._is_dual = isinstance(provider, DualProvider)

    # -------------------------------------------------------------- #
    #  Provider routing helpers
    # -------------------------------------------------------------- #

    async def _generate_diagram(self, system_prompt: str, user_message: str,
                                 json_mode: bool = False, temperature: float = 0.7) -> str:
        """Route diagram generation to PRIMARY (cloud) when dual mode is active."""
        if self._is_dual:
            return await self.provider.generate_with_primary(
                system_prompt, user_message,
                json_mode=json_mode, temperature=temperature
            )
        return await self.provider.generate(
            system_prompt, user_message,
            json_mode=json_mode, temperature=temperature
        )

    async def _generate_explanation(self, system_prompt: str, user_message: str,
                                     temperature: float = 0.3) -> str:
        """Route explanations to SECONDARY (local) when dual mode is active."""
        if self._is_dual:
            return await self.provider.generate_with_secondary(
                system_prompt, user_message, temperature=temperature
            )
        return await self.provider.generate(
            system_prompt, user_message, temperature=temperature
        )

    # -------------------------------------------------------------- #
    #  2-Pass Enhancement (ported from LTXI2V pattern)
    # -------------------------------------------------------------- #

    async def _enhance_mermaid(self, mermaid_code: str, diagram_type: str,
                                theme: str) -> str:
        """
        Pass-2: Take a syntactically valid Mermaid diagram and ask the LLM to
        improve its visual richness — better classDef colours, better labels.
        Returns the ENHANCED code or the original if enhancement fails.
        """
        if not self.enable_enhance_pass:
            return mermaid_code

        enhance_prompt = (
            "You are a Mermaid.js visual-quality specialist. You MUST output ONLY "
            "raw Mermaid code — no markdown fences, no explanations.\n\n"
            "TASK: Take the provided Mermaid diagram and ONLY improve its STYLING. "
            "Keep the EXACT same nodes, connections, subgraphs, and structure.\n\n"
            "WHAT TO IMPROVE:\n"
            "1. Improve classDef colour definitions — use FLAT hex colours ONLY "
            "(e.g. `fill:#1E40AF`). NEVER use linear-gradient() or any CSS function.\n"
            "2. Add descriptive labels on connections where missing: `-->|label|`.\n"
            "3. Add a `highlight` class for the 2 most important nodes.\n"
            "4. Ensure EVERY node has a class assigned via `class NodeA,NodeB className`.\n\n"
            "ABSOLUTE RULES — VIOLATING ANY = REJECTED OUTPUT:\n"
            "- Output ONLY valid Mermaid code. No markdown fences. No explanations.\n"
            "- Keep the EXACT same `graph TD` or diagram directive as line 1.\n"
            "- Keep ALL existing subgraph blocks EXACTLY as they are.\n"
            "- Keep ALL existing nodes and connections. Do NOT add or remove any.\n"
            "- Each `subgraph Name[\"Title\"]` MUST be on its OWN line.\n"
            "- Each node definition MUST be on its OWN line.\n"
            "- Each connection (`A -->|label| B`) MUST be on its OWN line.\n"
            "- Each `end` keyword MUST be on its OWN line.\n"
            "- NEVER nest a subgraph inside a node definition bracket.\n"
            "- NEVER put a node definition on the same line as a subgraph.\n"
            "- NEVER start a line with `-->` — every arrow needs a source node.\n"
            "- NEVER chain connections without a target: `A -->|label|` MUST have a target node.\n"
            "- classDef fill values: `fill:#HEX` only. NO gradients. NO semicolons at end.\n"
            "- `class` lines must reference classDef names, NOT inline CSS.\n"
        )

        try:
            enhanced = await self._generate_diagram(
                enhance_prompt,
                f"Enhance ONLY the styling of this {diagram_type} diagram ({theme} theme):\n\n{mermaid_code}",
                temperature=0.3,
            )

            # Extract from markdown fences if present
            match = re.search(r"```(?:mermaid)?\s*([\s\S]*?)```", enhanced, re.IGNORECASE)
            if match:
                enhanced = match.group(1).strip()
            else:
                enhanced = enhanced.strip()

            # Validate the enhanced version has the correct start
            first_line = enhanced.split('\n')[0].strip().lower()
            valid_starts = self._get_valid_starts(diagram_type)
            if not any(first_line.startswith(s) for s in valid_starts):
                self.logger.warning("Enhancement pass returned invalid diagram start. Using original.")
                return mermaid_code

            # Structural validation — reject obviously broken output
            if not self._is_structurally_valid(enhanced, diagram_type):
                self.logger.warning("Enhancement pass returned structurally broken code. Using original.")
                return mermaid_code

            self.logger.info("2-pass enhancement applied successfully.")
            return enhanced

        except Exception as e:
            self.logger.warning(f"Enhancement pass failed ({e}). Using original diagram.")
            return mermaid_code

    def _is_structurally_valid(self, code: str, diagram_type: str) -> bool:
        """
        Quick structural sanity checks to reject obviously broken Mermaid code.
        Returns True if the code looks structurally sound.
        """
        lines = code.strip().split('\n')

        # Check 1: subgraph/end balance
        subgraph_count = sum(1 for l in lines if re.match(r'^\s*subgraph\s', l.strip(), re.IGNORECASE))
        end_count = sum(1 for l in lines if l.strip().lower() == 'end')
        if subgraph_count != end_count:
            self.logger.warning(f"Subgraph/end mismatch: {subgraph_count} subgraphs vs {end_count} ends")
            return False

        # Check 2: No orphan arrows (lines starting with -->)
        for line in lines:
            stripped = line.strip()
            if stripped.startswith('-->') or stripped.startswith('==>'):
                self.logger.warning(f"Orphan arrow found: {stripped[:60]}")
                return False

        # Check 3: No subgraph keyword inside a node bracket
        if re.search(r'\[.*subgraph\s', code):
            self.logger.warning("subgraph nested inside a node bracket")
            return False

        # Check 4: No dangling connections (arrow with no target at end of line)
        for line in lines:
            stripped = line.strip()
            if re.search(r'-->\|[^|]*\|\s*$', stripped):
                self.logger.warning(f"Dangling connection (no target): {stripped[:60]}")
                return False
            if stripped.endswith('-->'):
                self.logger.warning(f"Dangling arrow: {stripped[:60]}")
                return False

        # Check 5: Node definitions merged on subgraph line
        for line in lines:
            stripped = line.strip()
            if re.match(r'^subgraph\s', stripped, re.IGNORECASE):
                # After the closing "]" there should be nothing else (just whitespace)
                bracket_match = re.search(r'\]\s*\S', stripped)
                if bracket_match and not stripped.endswith(']'):
                    self.logger.warning(f"Content after subgraph title: {stripped[:80]}")
                    return False

        # Check 6: Minimum line count — a valid diagram should have at least a few lines
        non_empty = [l for l in lines if l.strip()]
        if len(non_empty) < 3:
            self.logger.warning("Enhanced code has too few lines")
            return False

        return True

    # -------------------------------------------------------------- #
    #  Public API
    # -------------------------------------------------------------- #

    async def text_to_mermaid_steps(self, requirement_text: str,
                                    animation_style: str = "progressive",
                                    diagram_type: str = "flowchart",
                                    theme: str = "light") -> str:
        """
        Converts a banking requirement into a series of Mermaid diagrams for animation.
        Uses PRIMARY provider for diagram generation in dual mode.
        """
        system_prompt = self._get_steps_prompt(animation_style, diagram_type, theme)
        user_message = f'Requirement: "{requirement_text}"'
        return await self._generate_diagram(system_prompt, user_message, json_mode=True)

    async def text_to_mermaid(self, requirement_text: str,
                              diagram_type: str = "flowchart",
                              theme: str = "light") -> str:
        """
        Converts a banking requirement into a clean Mermaid diagram.
        Uses PRIMARY provider + optional 2-pass enhancement.
        """
        system_prompt = self._get_diagram_prompt(diagram_type, theme)
        user_message = f'Requirement: "{requirement_text}"'

        # Pass 1: Generate the diagram
        mermaid_code = await self._generate_diagram(system_prompt, user_message)

        # The LLM might still wrap the output in markdown, so we extract it.
        match = re.search(r"```(?:mermaid)?\s*([\s\S]*?)```", mermaid_code, re.IGNORECASE)
        if match:
            extracted_code = match.group(1).strip()
        else:
            extracted_code = mermaid_code.strip()

        # Validate the first line matches expected diagram type
        first_line = extracted_code.split('\n')[0].strip().lower()
        valid_starts = self._get_valid_starts(diagram_type)
        if not any(first_line.startswith(s) for s in valid_starts):
            raise ValueError(
                f"Failed to extract valid Mermaid code for {diagram_type}. "
                f"Response started with: {extracted_code[:100]}"
            )

        fixed_code = self._validate_mermaid_syntax(extracted_code, diagram_type)

        # Quality check: count nodes — if too few, the LLM ignored instructions
        node_count = self._count_nodes(fixed_code, diagram_type)
        if node_count < 6 and diagram_type == "flowchart":
            self.logger.warning(
                f"Generated flowchart only has {node_count} nodes (expected 10-18). "
                f"The LLM may have ignored the prompt. Consider using Gemini or Dual mode."
            )

        # Pass 2: Enhance visual quality (only for flowchart/sequence/state)
        if diagram_type in ("flowchart", "sequence", "state"):
            fixed_code = await self._enhance_mermaid(fixed_code, diagram_type, theme)
            fixed_code = self._validate_mermaid_syntax(fixed_code, diagram_type)

        return fixed_code

    def _count_nodes(self, code: str, diagram_type: str) -> int:
        """Count the number of unique nodes/entities in the diagram."""
        if diagram_type == "flowchart":
            # Match node definitions: NodeID[label], NodeID(label), NodeID{label}, NodeID([label]), NodeID[(label)]
            node_ids = set(re.findall(r'^[^%\n]*?(\b[A-Z][A-Za-z0-9_]*)\s*[\[\(\{]', code, re.MULTILINE))
            return len(node_ids)
        elif diagram_type == "er":
            return len(re.findall(r'^\s*[A-Z_]+\s*\{', code, re.MULTILINE))
        elif diagram_type == "sequence":
            return len(re.findall(r'^\s*participant\s', code, re.MULTILINE))
        return 0

    async def mermaid_to_text_explanation(self, requirement_text: str,
                                          mermaid_code: str) -> str:
        """
        Generates a detailed text explanation of the banking process flow.
        Uses SECONDARY (local) provider in dual mode — cheaper for text tasks.
        """
        system_prompt = (
            "You are an expert Business Analyst specializing in banking processes. "
            "Based on a Mermaid diagram and the original requirement, generate a clear, "
            "professional written explanation of the banking process flow. "
            "The explanation should be structured with:\n"
            "1. **Process Overview** - Brief summary of what the process does\n"
            "2. **Key Steps** - Numbered list of main steps in the flow\n"
            "3. **Systems Involved** - List of systems/components participating\n"
            "Use professional banking terminology and keep the explanation concise (300-500 words)."
        )

        user_message = (
            f"Original Requirement:\n{requirement_text}\n\n"
            f"Mermaid Diagram:\n{mermaid_code}\n\n"
            f"Generate a detailed text explanation of this banking process flow."
        )

        return await self._generate_explanation(system_prompt, user_message,
                                                 temperature=0.3)

    # ------------------------------------------------------------------ #
    #  Prompt Builders
    # ------------------------------------------------------------------ #

    # ---- Concrete examples (most effective technique for weak models) ----

    def _get_flowchart_example(self, theme: str) -> str:
        """A concrete flowchart example showing the exact format expected."""
        if theme == "dark":
            return (
                "graph TD\n"
                "subgraph Initiation[\"Request Initiation\"]\n"
                "Start([Customer Submits Request])\n"
                "ValidateInput[Validate Input Fields]\n"
                "Start -->|Submit| ValidateInput\n"
                "end\n"
                "subgraph Verification[\"KYC and Compliance\"]\n"
                "KYCCheck(Run KYC Verification)\n"
                "AMLScreen(AML Screening Engine)\n"
                "IsKYCValid{KYC Passed?}\n"
                "ValidateInput -->|Forward| KYCCheck\n"
                "KYCCheck -->|Screen| AMLScreen\n"
                "AMLScreen -->|Result| IsKYCValid\n"
                "end\n"
                "subgraph Processing[\"Core Processing\"]\n"
                "CoreBank(Core Banking Debit)\n"
                "FraudEngine(Fraud Detection Check)\n"
                "IsFraudOK{Fraud Check Clear?}\n"
                "IsKYCValid -->|Yes| CoreBank\n"
                "CoreBank -->|Check| FraudEngine\n"
                "FraudEngine -->|Evaluate| IsFraudOK\n"
                "end\n"
                "subgraph Settlement[\"Settlement and Messaging\"]\n"
                "SWIFTMsg[Generate SWIFT MT103]\n"
                "Ledger[(Update Ledger Records)]\n"
                "IsFraudOK -->|Clear| SWIFTMsg\n"
                "SWIFTMsg -->|Post| Ledger\n"
                "end\n"
                "subgraph Notification[\"Completion\"]\n"
                "Notify[Send Customer Notification]\n"
                "Complete([Transfer Complete])\n"
                "Reject([Request Rejected])\n"
                "Ledger -->|Confirm| Notify\n"
                "Notify -->|Done| Complete\n"
                "IsKYCValid -->|No| Reject\n"
                "IsFraudOK -->|Suspicious| Reject\n"
                "end\n"
                "classDef startEnd fill:#238636,stroke:#3FB950,color:#FFFFFF,stroke-width:3px,font-weight:bold\n"
                "classDef process fill:#1F6FEB,stroke:#58A6FF,color:#FFFFFF,stroke-width:2px\n"
                "classDef decision fill:#D29922,stroke:#E3B341,color:#FFFFFF,stroke-width:2px\n"
                "classDef system fill:#8957E5,stroke:#A371F7,color:#FFFFFF,stroke-width:2px\n"
                "classDef database fill:#DA3633,stroke:#F85149,color:#FFFFFF,stroke-width:2px\n"
                "classDef highlight fill:#F97316,stroke:#EA580C,color:#FFFFFF,stroke-width:3px\n"
                "class Start,Complete,Reject startEnd\n"
                "class ValidateInput,SWIFTMsg,Notify process\n"
                "class IsKYCValid,IsFraudOK decision\n"
                "class KYCCheck,AMLScreen,CoreBank,FraudEngine system\n"
                "class Ledger database\n"
                "class CoreBank,SWIFTMsg highlight\n"
            )
        return (
            "graph TD\n"
            "subgraph Initiation[\"Request Initiation\"]\n"
            "Start([Customer Submits Request])\n"
            "ValidateInput[Validate Input Fields]\n"
            "Start -->|Submit| ValidateInput\n"
            "end\n"
            "subgraph Verification[\"KYC and Compliance\"]\n"
            "KYCCheck(Run KYC Verification)\n"
            "AMLScreen(AML Screening Engine)\n"
            "IsKYCValid{KYC Passed?}\n"
            "ValidateInput -->|Forward| KYCCheck\n"
            "KYCCheck -->|Screen| AMLScreen\n"
            "AMLScreen -->|Result| IsKYCValid\n"
            "end\n"
            "subgraph Processing[\"Core Processing\"]\n"
            "CoreBank(Core Banking Debit)\n"
            "FraudEngine(Fraud Detection Check)\n"
            "IsFraudOK{Fraud Check Clear?}\n"
            "IsKYCValid -->|Yes| CoreBank\n"
            "CoreBank -->|Check| FraudEngine\n"
            "FraudEngine -->|Evaluate| IsFraudOK\n"
            "end\n"
            "subgraph Settlement[\"Settlement and Messaging\"]\n"
            "SWIFTMsg[Generate SWIFT MT103]\n"
            "Ledger[(Update Ledger Records)]\n"
            "IsFraudOK -->|Clear| SWIFTMsg\n"
            "SWIFTMsg -->|Post| Ledger\n"
            "end\n"
            "subgraph Notification[\"Completion\"]\n"
            "Notify[Send Customer Notification]\n"
            "Complete([Transfer Complete])\n"
            "Reject([Request Rejected])\n"
            "Ledger -->|Confirm| Notify\n"
            "Notify -->|Done| Complete\n"
            "IsKYCValid -->|No| Reject\n"
            "IsFraudOK -->|Suspicious| Reject\n"
            "end\n"
            "classDef startEnd fill:#059669,stroke:#047857,color:#FFFFFF,stroke-width:3px,font-weight:bold\n"
            "classDef process fill:#1E40AF,stroke:#1D4ED8,color:#FFFFFF,stroke-width:2px\n"
            "classDef decision fill:#D97706,stroke:#B45309,color:#FFFFFF,stroke-width:2px\n"
            "classDef system fill:#2563EB,stroke:#1D4ED8,color:#FFFFFF,stroke-width:2px\n"
            "classDef database fill:#7C3AED,stroke:#6D28D9,color:#FFFFFF,stroke-width:2px\n"
            "classDef highlight fill:#F97316,stroke:#EA580C,color:#FFFFFF,stroke-width:3px\n"
            "class Start,Complete,Reject startEnd\n"
            "class ValidateInput,SWIFTMsg,Notify process\n"
            "class IsKYCValid,IsFraudOK decision\n"
            "class KYCCheck,AMLScreen,CoreBank,FraudEngine system\n"
            "class Ledger database\n"
            "class CoreBank,SWIFTMsg highlight\n"
        )

    def _get_sequence_example(self) -> str:
        """Concrete sequence diagram example."""
        return (
            "sequenceDiagram\n"
            "participant C as Customer\n"
            "participant MB as Mobile App\n"
            "participant GW as API Gateway\n"
            "participant CB as Core Banking\n"
            "participant FR as Fraud Engine\n"
            "participant SW as SWIFT Network\n"
            "rect rgb(219,234,254)\n"
            "Note over C,GW: Authentication Phase\n"
            "C->>+MB: Open Transfer Form\n"
            "MB->>+GW: Submit Transfer Request\n"
            "GW-->>-MB: Request Acknowledged\n"
            "end\n"
            "rect rgb(254,243,199)\n"
            "Note over GW,FR: Validation Phase\n"
            "GW->>+CB: Validate Account\n"
            "CB->>+FR: Check for Fraud\n"
            "FR-->>-CB: Fraud Score OK\n"
            "CB-->>-GW: Validation Passed\n"
            "end\n"
            "alt Transfer Approved\n"
            "GW->>+CB: Execute Debit\n"
            "CB->>+SW: Send SWIFT MT103\n"
            "SW-->>-CB: Acknowledgment\n"
            "CB-->>-GW: Settlement Confirmed\n"
            "GW->>+MB: Transfer Successful\n"
            "MB-->>-C: Show Confirmation\n"
            "else Transfer Rejected\n"
            "GW->>+MB: Transfer Denied\n"
            "MB-->>-C: Show Error Message\n"
            "end\n"
        )

    def _get_er_example(self) -> str:
        """Concrete ER diagram example."""
        return (
            "erDiagram\n"
            "CUSTOMER {\n"
            "    string customer_id PK\n"
            "    string full_name\n"
            "    string email\n"
            "    string kyc_status\n"
            "    date created_at\n"
            "}\n"
            "ACCOUNT {\n"
            "    string account_id PK\n"
            "    string customer_id FK\n"
            "    string account_type\n"
            "    decimal balance\n"
            "    string status\n"
            "}\n"
            "TRANSACTION {\n"
            "    string txn_id PK\n"
            "    string from_account FK\n"
            "    string to_account FK\n"
            "    decimal amount\n"
            "    string currency\n"
            "    string status\n"
            "    datetime created_at\n"
            "}\n"
            "CUSTOMER ||--o{ ACCOUNT : \"owns\"\n"
            "ACCOUNT ||--o{ TRANSACTION : \"initiates\"\n"
        )

    def _get_valid_starts(self, diagram_type: str) -> list[str]:
        """Return valid first-line prefixes for each diagram type."""
        mapping = {
            "flowchart": ["graph"],
            "sequence": ["sequencediagram"],
            "er": ["erdiagram"],
            "c4_context": ["c4context"],
            "state": ["statediagram", "statediagram-v2"],
        }
        return mapping.get(diagram_type, ["graph"])

    def _get_classdef_block(self, theme: str) -> str:
        """Return classDef lines appropriate for the theme."""
        if theme == "dark":
            return (
                "14. Add classDef statements at the bottom (MANDATORY — these create the visual impact):\n"
                "    `classDef startEnd fill:#238636,stroke:#3FB950,color:#FFFFFF,stroke-width:3px,font-weight:bold`\n"
                "    `classDef process fill:#1F6FEB,stroke:#58A6FF,color:#FFFFFF,stroke-width:2px`\n"
                "    `classDef decision fill:#D29922,stroke:#E3B341,color:#FFFFFF,stroke-width:2px`\n"
                "    `classDef system fill:#8957E5,stroke:#A371F7,color:#FFFFFF,stroke-width:2px`\n"
                "    `classDef database fill:#DA3633,stroke:#F85149,color:#FFFFFF,stroke-width:2px`\n"
                "    `classDef highlight fill:#F97316,stroke:#EA580C,color:#FFFFFF,stroke-width:3px`\n"
                "15. Apply classes to EVERY node: `class Start,End startEnd`, `class NodeA,NodeB process`, etc.\n"
                "    Every single node MUST have a class assigned.\n"
            )
        return (
            "14. Add classDef statements at the bottom (MANDATORY — these create the visual impact):\n"
            "    `classDef startEnd fill:#059669,stroke:#047857,color:#FFFFFF,stroke-width:3px,font-weight:bold`\n"
            "    `classDef process fill:#1E40AF,stroke:#1D4ED8,color:#FFFFFF,stroke-width:2px`\n"
            "    `classDef decision fill:#D97706,stroke:#B45309,color:#FFFFFF,stroke-width:2px`\n"
            "    `classDef system fill:#2563EB,stroke:#1D4ED8,color:#FFFFFF,stroke-width:2px`\n"
            "    `classDef database fill:#7C3AED,stroke:#6D28D9,color:#FFFFFF,stroke-width:2px`\n"
            "    `classDef highlight fill:#F97316,stroke:#EA580C,color:#FFFFFF,stroke-width:3px`\n"
            "15. Apply classes to EVERY node: `class Start,End startEnd`, `class NodeA,NodeB process`, etc.\n"
            "    Every single node MUST have a class assigned.\n"
        )

    def _get_diagram_prompt(self, diagram_type: str, theme: str) -> str:
        """Build the system prompt for static diagram generation."""
        if diagram_type == "sequence":
            return self._prompt_sequence(theme)
        elif diagram_type == "er":
            return self._prompt_er(theme)
        elif diagram_type == "c4_context":
            return self._prompt_c4(theme)
        elif diagram_type == "state":
            return self._prompt_state(theme)
        else:
            return self._prompt_flowchart(theme)

    def _prompt_flowchart(self, theme: str) -> str:
        classdef_block = self._get_classdef_block(theme)
        example = self._get_flowchart_example(theme)
        return (
            "You are a senior Business Analyst creating a PREMIUM Mermaid flowchart for a banking process.\n\n"
            "OUTPUT ONLY raw Mermaid code. No markdown fences, no explanations.\n\n"
            "RULES:\n"
            "1. Start with `graph TD`.\n"
            "2. Use 3-5 `subgraph` blocks to group steps (Initiation, Verification, Processing, Settlement, Notification).\n"
            "3. Include 10-18 nodes total. Use different shapes:\n"
            "   Start/End: `([Label])`, Process: `[Label]`, Decision: `{Label}`, System: `(Label)`, Database: `[(Label)]`\n"
            "4. Node IDs must be CamelCase: `CoreBanking`, `FraudCheck`. Labels 3-6 words.\n"
            "5. Use `-->` and `-->|Label|` for connections. NEVER use `->>`, `=>>`, `-->|Label|>`.\n"
            "6. Include at least 2 decision diamonds with Yes/No branches.\n"
            "7. Each statement on its own line. Each subgraph closed with `end`.\n"
            "8. NEVER use inline `style` statements. ONLY use classDef + class assignments at the bottom.\n\n"
            + classdef_block + "\n"
            "EXAMPLE of the EXACT format expected (your output must follow this pattern):\n\n"
            + example
        )

    def _prompt_sequence(self, theme: str) -> str:
        bg_color = "rgb(22,27,34)" if theme == "dark" else "rgb(219,234,254)"
        alt_color = "rgb(30,40,50)" if theme == "dark" else "rgb(254,243,199)"
        example = self._get_sequence_example()
        return (
            "You are a senior Banking Systems Architect creating a Mermaid sequence diagram.\n\n"
            "Output ONLY raw Mermaid code. No markdown fences, no explanations.\n\n"
            "RULES:\n"
            "1. Start with `sequenceDiagram`.\n"
            "2. Declare 4-7 participants with aliases: `participant C as Customer`.\n"
            "3. Synchronous request: `->>+`, response: `-->>-`. Every message has a label after colon.\n"
            f"4. Use `rect {bg_color}` ... `end` to group related exchanges (at least 2 groups).\n"
            "5. Use `Note over A,B: text` for annotations (at least 2 notes).\n"
            f"6. Use `alt Success` / `else Failure` / `end` for conditional branches.\n"
            "7. Include 10-18 message exchanges. Show BOTH success and error paths.\n"
            "8. Use professional banking terminology.\n\n"
            "EXAMPLE of the EXACT format expected:\n\n"
            + example
        )

    def _prompt_er(self, theme: str) -> str:
        example = self._get_er_example()
        return (
            "You are a senior Data Architect creating a Mermaid ER diagram for banking.\n\n"
            "Output ONLY raw Mermaid code. No markdown fences, no explanations.\n\n"
            "RULES:\n"
            "1. Start with `erDiagram`.\n"
            "2. Use ONLY simple types: `string`, `int`, `decimal`, `date`, `datetime`, `boolean`.\n"
            "   NEVER use parameterized types like `DECIMAL(15,2)` or `VARCHAR(255)`.\n"
            "3. Mark primary keys with `PK`, foreign keys with `FK`.\n"
            "4. Use cardinality notation: `||--o{` (one-to-many), `||--||` (one-to-one), `}o--o{` (many-to-many).\n"
            "5. Every entity must connect to at least one other.\n"
            "6. Include 6-10 entities with 4-7 attributes each.\n"
            "7. NEVER use flowchart arrows (`-->`) in ER diagrams.\n\n"
            "EXAMPLE of the EXACT format expected:\n\n"
            + example
        )

    def _prompt_c4(self, theme: str) -> str:
        return (
            "You are a senior Enterprise Architect creating a PROFESSIONAL Mermaid C4 Context "
            "diagram for a banking system architecture. "
            "Your output will be rendered as a LinkedIn-ready infographic. Follow these rules STRICTLY:\n\n"
            "## OUTPUT FORMAT\n"
            "Output ONLY raw Mermaid code. No markdown fences, no explanations.\n\n"
            "## DIAGRAM STRUCTURE\n"
            "1. The FIRST line must be `C4Context` ALONE -- nothing else on that line.\n"
            "2. The SECOND line should be `title Your Diagram Title`.\n"
            "3. EVERY element/relationship goes on its OWN separate line.\n\n"
            "## ELEMENTS\n"
            "5. People: `Person(alias, \"Label\", \"Description\")`. NEVER use `Actor` -- it is INVALID.\n"
            "6. Internal systems: `System(alias, \"Label\", \"Description\")`.\n"
            "7. External systems: `System_Ext(alias, \"Label\", \"Description\")`.\n"
            "8. Boundaries: `Enterprise_Boundary(b0, \"Bank\") { ... }`.\n"
            "9. System boundaries: `System_Boundary(b1, \"Core Banking\") { ... }`.\n"
            "10. Keep each boundary compact: 2-4 internal elements max to avoid cramped boxes.\n"
            "11. Do NOT redefine the same alias more than once.\n"
            "12. Put ALL internal systems inside a single `Enterprise_Boundary`.\n"
            "13. Use `System_Ext()` for external services (SWIFT, card networks, regulators, identity provider, payment processor).\n"
            "14. Only boundaries use `{}` blocks. Never wrap `Person()` or `System()` in braces.\n"
            "15. Inside boundaries, place full `System(...)` lines, not bare aliases.\n"
            "16. Ensure EVERY element has at least one `Rel_*` connection.\n"
            "17. Include a clear main flow: Customer -> Mobile App -> API Gateway -> Core Banking -> Payment Processor -> Networks/Regulators.\n"
            "## RELATIONSHIPS\n"
            "18. `Rel(from, to, \"label\", \"technology\")` with BOTH label and technology.\n"
            "19. Keep relationship labels short (1-3 words); omit technology if it adds clutter.\n"
            "20. Use directional relationships to control layout: `Rel_R` for the main left-to-right flow, `Rel_U`/`Rel_D` for vertical stacking inside boundaries.\n"
            "21. NEVER use flowchart arrows (`-->`).\n\n"
            "## QUALITY\n"
            "21. Include 3-5 boundaries with 8-15 total elements.\n"
            "22. Show external integrations (SWIFT, regulators, payment networks).\n"
            "23. Use professional banking and technology terminology.\n"
        )

    def _prompt_state(self, theme: str) -> str:
        return (
            "You are a senior Banking Process Analyst creating a PROFESSIONAL Mermaid state "
            "diagram for a banking transaction lifecycle. "
            "Your output will be rendered as a LinkedIn-ready infographic. Follow these rules STRICTLY:\n\n"
            "## OUTPUT FORMAT\n"
            "Output ONLY raw Mermaid code. No markdown fences, no explanations.\n\n"
            "## DIAGRAM STRUCTURE\n"
            "1. Start with `stateDiagram-v2`.\n"
            "2. Use `[*]` for start and end states.\n\n"
            "## STATES\n"
            "3. Simple states: `Pending : Awaiting Approval`.\n"
            "4. Composite states: `state Processing { ... }`.\n"
            "5. Use `note right of StateName: annotation` for important notes.\n\n"
            "## TRANSITIONS\n"
            "6. Use `-->` for transitions: `Pending --> Approved : Manager approves`.\n"
            "7. Transition labels follow the colon: `StateA --> StateB : event`.\n"
            "8. Show both happy-path and error transitions.\n\n"
            "## CONCURRENCY\n"
            "9. Use `--` separator inside composite states for concurrent regions if applicable.\n"
            "10. Use `<<choice>>` for decision points.\n"
            "11. Use `<<fork>>` and `<<join>>` for parallel processing.\n\n"
            "## QUALITY\n"
            "12. Include 8-15 states covering the full lifecycle.\n"
            "13. Show error states, timeout states, and rollback paths.\n"
            "14. Use professional banking transaction terminology.\n"
        )

    def _get_steps_prompt(self, animation_style: str, diagram_type: str,
                          theme: str) -> str:
        """Build the system prompt for animation step generation."""
        base_rules = (
            "You are an expert at creating step-by-step animated Mermaid diagrams for LinkedIn posts. "
            "Convert the user's requirement into a JSON object with animated steps.\n"
            "Follow these rules STRICTLY:\n"
            "1.  **JSON Structure:** Your entire output MUST be a single raw JSON object: "
            '`{"steps": ["step1_code", "step2_code", ...]}`. Do NOT use markdown or explanations.\n'
        )

        diagram_start = self._get_diagram_start(diagram_type)

        # Diagram types that do NOT support flowchart constructs (subgraph, classDef, style)
        no_flowchart_constructs = ("er", "c4_context", "sequence")

        if animation_style == "slide":
            if diagram_type in no_flowchart_constructs:
                style_rules = (
                    "2.  **Presentation Slides:** Each step is a SEPARATE focused diagram showing ONE phase "
                    "of the process (2-4 entities/elements max per slide for readability).\n"
                    f"3.  **Slide structure:** Each step must be a COMPLETE valid Mermaid diagram starting with `{diagram_start}`.\n"
                    "4.  **Final Slide:** The last step must show the COMPLETE diagram with all elements.\n"
                    "5.  **No flowchart constructs:** Do NOT use `subgraph`, `end`, `classDef`, `class`, or `style` "
                    "directives — they are INVALID in this diagram type and will cause rendering errors.\n"
                )
            else:
                style_rules = (
                    "2.  **Presentation Slides:** Each step is a SEPARATE focused diagram showing ONE phase "
                    "of the process (2-4 nodes max per slide for readability).\n"
                    f"3.  **Slide structure:** Each step must be a COMPLETE valid Mermaid diagram starting with `{diagram_start}`. "
                    "Use a `subgraph` with a descriptive title for the phase name.\n"
                    "4.  **Final Slide:** The last step must show the COMPLETE end-to-end flow with all nodes.\n"
                    "5.  **Styling:** Each step MUST include these classDef lines at the bottom:\n"
                    "    `classDef focus fill:#1A365D,stroke:#2B6CB0,color:#FFFFFF,stroke-width:3px`\n"
                    "    `classDef context fill:#E2E8F0,stroke:#A0AEC0,color:#2D3748,stroke-width:1px`\n"
                    "    Apply `focus` to the main nodes, `context` to peripheral nodes.\n"
                )
        else:
            if diagram_type in no_flowchart_constructs:
                style_rules = (
                    "2.  **Incremental Build:** Each step must contain ALL Mermaid code from the previous step, "
                    "plus ONE new element (entity, relationship, participant, state, etc.).\n"
                    "3.  **No flowchart constructs:** Do NOT use `subgraph`, `end`, `classDef`, `class`, or `style` "
                    "directives — they are INVALID in this diagram type and will cause rendering errors.\n"
                    "4.  **Last frame:** The complete diagram with all elements and relationships.\n"
                )
            else:
                style_rules = (
                    "2.  **Incremental Build:** Each step must contain ALL Mermaid code from the previous step, "
                    "plus ONE new element (a node or connection).\n"
                    "3.  **Highlighting NEW element:** The NEW node added in each step MUST have a highlight "
                    "style on a separate line: `style NewNodeID fill:#F6AD55,stroke:#C05621,stroke-width:4px,color:#FFFFFF`. "
                    "Previous highlights should be REMOVED (only the latest element is highlighted).\n"
                    "4.  **Subgraphs:** Introduce subgraph blocks to group related steps. "
                    "Add a subgraph when its first node appears.\n"
                    "5.  **Last frame:** Complete diagram with all classDef classes applied, no highlight style.\n"
                )

        if diagram_type == "flowchart":
            common_rules = (
                "6.  **Valid Flowchart Syntax ONLY:**\n"
                f"    - Start with `{diagram_start}`.\n"
                "    - Use ONLY flowchart arrows: `-->` or `-->|label|`.\n"
                "    - NEVER use `-->|label|>` -- the `|>` is INVALID. Close with `|` then space then target.\n"
                "    - DO NOT use `->>`, `->`, `=>`. They are INVALID.\n"
                "    - Node IDs MUST be single CamelCase words (e.g., `CoreBanking`).\n"
                "    - Labels go in brackets: `CoreBanking[Core Banking System]`.\n"
                "    - Use different shapes: `([Label])` for start/end, `[Label]` for process, "
                "`{Label}` for decisions.\n"
                "7.  **Cleanliness:** Each statement (node, link, style, classDef) on its own line.\n"
                "8.  **Generate 5-8 steps** for a good animation.\n"
            )
        elif diagram_type == "sequence":
            common_rules = (
                "6.  **Valid Sequence Diagram Syntax ONLY:**\n"
                f"    - Start with `{diagram_start}`.\n"
                "    - Declare participants with `participant X as Label`.\n"
                "    - Use `->>+` for requests, `-->>-` for responses.\n"
                "    - EVERY message MUST have a label: `A->>+B: message`.\n"
                "7.  **Incremental approach:** Add one message exchange per step.\n"
                "8.  **Generate 5-8 steps** for a good animation.\n"
            )
        elif diagram_type == "state":
            common_rules = (
                "6.  **Valid State Diagram Syntax ONLY:**\n"
                f"    - Start with `{diagram_start}`.\n"
                "    - Use `[*]` for start/end states.\n"
                "    - Use `-->` for transitions: `StateA --> StateB : event`.\n"
                "7.  **Incremental approach:** Add one state and its transitions per step.\n"
                "8.  **Generate 5-8 steps** for a good animation.\n"
            )
        elif diagram_type == "er":
            common_rules = (
                "6.  **Valid ER Diagram Syntax ONLY:**\n"
                f"    - Start with `{diagram_start}`.\n"
                "    - Use ONLY simple types: `string`, `int`, `decimal`, `date`, `boolean`.\n"
                "    - NEVER use parameterized types like `DECIMAL(15,2)` or `VARCHAR(255)` -- they cause parse errors.\n"
                "    - Use proper relationship notation: `||--o{`, `||--||`, `}o--o{`.\n"
                "7.  **Incremental approach:** Add one entity at a time, then relationships.\n"
                "8.  **Generate 5-8 steps** for a good animation.\n"
            )
        elif diagram_type == "c4_context":
            common_rules = (
                "6.  **Valid C4 Context Diagram Syntax ONLY:**\n"
                f"    - The FIRST line of each step must be `{diagram_start}` ALONE -- nothing else on that line.\n"
                "    - Use `Person()` for people. NEVER use `Actor()` -- it is INVALID in Mermaid C4.\n"
                "    - Use `System()`, `System_Ext()`, `Enterprise_Boundary()`, `System_Boundary()`.\n"
                "    - Use `Rel()` or directional `Rel_R`/`Rel_L`/`Rel_U`/`Rel_D` for layout control. NEVER use flowchart arrows.\n"
                "    - NEVER use `style` directives -- C4 diagrams do NOT support them. They cause parse errors.\n"
                "    - Do NOT try to highlight new elements. No `style`, no `Note()`, no annotations. Just build incrementally.\n"
                "7.  **Incremental approach:** Add one element or relationship per step.\n"
                "8.  **Generate 5-8 steps** for a good animation.\n"
            )
        else:
            common_rules = (
                f"6.  Start each step with `{diagram_start}`.\n"
                "7.  Build incrementally, adding one element per step.\n"
                "8.  **Generate 5-8 steps** for a good animation.\n"
            )

        return base_rules + style_rules + common_rules

    def _get_diagram_start(self, diagram_type: str) -> str:
        """Return the correct first-line directive for a diagram type."""
        mapping = {
            "flowchart": "graph TD",
            "sequence": "sequenceDiagram",
            "er": "erDiagram",
            "c4_context": "C4Context",
            "state": "stateDiagram-v2",
        }
        return mapping.get(diagram_type, "graph TD")

    # ------------------------------------------------------------------ #
    #  Syntax Fixers
    # ------------------------------------------------------------------ #

    def _fix_mermaid_syntax(self, mermaid_code: str,
                            diagram_type: str = "flowchart") -> str:
        """
        Fix common LLM-generated Mermaid syntax errors.
        Applies flowchart-specific fixes only when diagram_type is 'flowchart'.
        """
        original_code = mermaid_code

        # FIX 0: Strip CSS gradient syntax from classDef lines (LLMs love to add these)
        # Convert fill:linear-gradient(to right, #HEX1, #HEX2) → fill:#HEX1
        mermaid_code = re.sub(
            r'fill\s*[:=]\s*(?:linear-gradient|radial-gradient)\s*\([^)]*,\s*(#[0-9A-Fa-f]{3,8})\b[^)]*\)',
            r'fill:\1',
            mermaid_code,
        )
        # Also catch fill(to right, ...) without the url/gradient keyword
        mermaid_code = re.sub(
            r'fill\s*\(\s*to\s+\w+\s*,\s*(#[0-9A-Fa-f]{3,8})\b[^)]*\)',
            r'fill:\1',
            mermaid_code,
        )
        # Strip trailing semicolons from classDef lines
        mermaid_code = re.sub(
            r'^(\s*classDef\s+.+?)\s*;\s*$',
            r'\1',
            mermaid_code,
            flags=re.MULTILINE,
        )

        # Detect diagram type from first line if not explicitly provided
        first_line = mermaid_code.split('\n')[0].strip().lower()
        if first_line.startswith('sequencediagram'):
            diagram_type = "sequence"
        elif first_line.startswith('erdiagram'):
            diagram_type = "er"
        elif first_line.startswith('c4context'):
            diagram_type = "c4_context"
        elif first_line.startswith('statediagram'):
            diagram_type = "state"

        # For non-flowchart types, apply only generic cleanup
        if diagram_type != "flowchart":
            return self._fix_generic_syntax(mermaid_code, diagram_type)

        # --- Flowchart-specific fixes below ---
        lines = mermaid_code.split('\n')
        pre_processed_lines = []

        for line in lines:
            processed_line = line.strip()
            if not processed_line:
                continue

            # FIX 1: Split malformed graph directives
            if processed_line.lower().startswith('graph'):
                mashed_match = re.match(
                    r'(graph\s+(?:TD|LR))([^\s].*)', processed_line, re.IGNORECASE
                )
                if mashed_match:
                    pre_processed_lines.append(mashed_match.group(1))
                    pre_processed_lines.append(mashed_match.group(2))
                    continue

                combined_match = re.match(
                    r'(graph\s+(?:TD|LR))\s+(.*)', processed_line, re.IGNORECASE
                )
                if combined_match:
                    pre_processed_lines.append(combined_match.group(1))
                    pre_processed_lines.append(combined_match.group(2))
                    continue

            # FIX 2: Split combined style + connection lines
            if '-->' in processed_line and 'style ' in processed_line:
                if not re.search(r'\[[^\]]*style [^\]]*\]', processed_line):
                    style_pos = processed_line.find('style ')
                    connection_part = processed_line[:style_pos].strip()
                    style_part = processed_line[style_pos:].strip()
                    if connection_part:
                        pre_processed_lines.append(connection_part)
                    if style_part:
                        pre_processed_lines.append(style_part)
                    continue

            # FIX 3: Replace invalid arrows
            processed_line = re.sub(r'(=>>|-->>|->>)', '-->', processed_line)
            processed_line = processed_line.replace('=>', '-->')

            # FIX 3b: TAGEND error: -->|Label|> Target
            processed_line = re.sub(r'-->\|([^|]*?)\|>(\w)', r'-->|\1| \2', processed_line)
            processed_line = re.sub(r'-->\|([^|]*?)\|>', r'-->|\1|', processed_line)
            processed_line = re.sub(r'\|>\s*(\w)', r'| \1', processed_line)

            # FIX 4: Invalid link labels with node definitions
            processed_line = re.sub(r'-->\|(\w+)\[([^\]]+)\]\|', r'-->|\2|', processed_line)

            # FIX 5: Multi-word node IDs
            processed_line = re.sub(
                r'^(\w+(?:\s+\w+)+)(\s*-->)',
                lambda m: m.group(1).replace(' ', '_') + m.group(2),
                processed_line
            )
            processed_line = re.sub(
                r'(-->\|[^|]*\|)\s+(\w+(?:\s+\w+)+)(?=\s*-->|$|;)',
                lambda m: m.group(1) + ' ' + m.group(2).replace(' ', '_'),
                processed_line
            )
            processed_line = re.sub(
                r'(-->)\s+(\w+(?:\s+\w+)+)(?=\s*-->|$|;)',
                lambda m: m.group(1) + ' ' + m.group(2).replace(' ', '_'),
                processed_line
            )

            pre_processed_lines.append(processed_line)

        fixed_code = '\n'.join(pre_processed_lines)

        # Second pass: fix orphan arrows
        result_lines = fixed_code.split('\n')
        final_lines = []
        last_target_node = None
        for line in result_lines:
            stripped = line.strip()
            if stripped.startswith('-->') and last_target_node:
                stripped = last_target_node + ' ' + stripped
            target_match = re.search(r'-->\|?[^|]*\|?\s*(\w+)', stripped)
            if target_match:
                last_target_node = target_match.group(1)
            final_lines.append(stripped)
        fixed_code = '\n'.join(final_lines)

        # Third pass: fix and sanitize classDef / style lines
        sanitized_lines = []
        has_classdef = any(l.strip().lower().startswith('classdef') for l in fixed_code.split('\n'))
        for line in fixed_code.split('\n'):
            stripped = line.strip()

            # Skip bare semicolons
            if stripped == ';':
                continue

            # If classDef lines exist, remove inline style lines (LLM shouldn't mix both)
            if has_classdef and re.match(r'^style\s+\w+\s+', stripped):
                self.logger.debug(f"Removed inline style (classDef present): {stripped[:60]}")
                continue

            if stripped.lower().startswith('classdef'):
                # FIX: classDef Name #HEX  →  classDef Name fill:#HEX
                # Handles: classDef ComplianceFill #FFA07A
                cd_bare = re.match(
                    r'^classDef\s+(\w+)\s+(#[0-9A-Fa-f]{3,8})\s*$',
                    stripped, re.IGNORECASE
                )
                if cd_bare:
                    fixed_cd = f"classDef {cd_bare.group(1)} fill:{cd_bare.group(2)},color:#FFFFFF"
                    sanitized_lines.append(fixed_cd)
                    self.logger.debug(f"Fixed bare classDef: {stripped} → {fixed_cd}")
                    continue

                # FIX: classDef Name fill:#HEX (valid, keep)
                if re.match(r'^classDef\s+\w+\s+[\w#,:;%\-_.\s()]+$', stripped, re.IGNORECASE):
                    sanitized_lines.append(stripped)
                else:
                    self.logger.warning(f"Stripped malformed classDef: {stripped[:80]}")
            else:
                sanitized_lines.append(stripped)
        fixed_code = '\n'.join(sanitized_lines)

        if fixed_code != original_code:
            self.logger.info("Auto-corrected Mermaid syntax issues.")

        return fixed_code

    def _fix_generic_syntax(self, mermaid_code: str,
                            diagram_type: str) -> str:
        """
        Apply generic cleanup for non-flowchart diagram types.
        Removes markdown fences, BOMs, and empty lines at start.
        """
        # Strip CSS gradient syntax (same as flowchart fixer)
        mermaid_code = re.sub(
            r'fill\s*[:=]\s*(?:linear-gradient|radial-gradient)\s*\([^)]*,\s*(#[0-9A-Fa-f]{3,8})\b[^)]*\)',
            r'fill:\1',
            mermaid_code,
        )
        mermaid_code = re.sub(
            r'fill\s*\(\s*to\s+\w+\s*,\s*(#[0-9A-Fa-f]{3,8})\b[^)]*\)',
            r'fill:\1',
            mermaid_code,
        )
        mermaid_code = re.sub(
            r'^(\s*classDef\s+.+?)\s*;\s*$',
            r'\1',
            mermaid_code,
            flags=re.MULTILINE,
        )
        lines = mermaid_code.split('\n')
        cleaned = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            # Remove stray markdown artifacts
            if stripped.startswith('```'):
                continue
            cleaned.append(line)

        result = '\n'.join(cleaned)

        # Sequence diagram: fix common LLM mistakes
        if diagram_type == "sequence":
            # Fix double arrows: -->> should be -->>
            # Actually -->> is valid in sequence diagrams, leave it
            # Fix missing activation: ->> should sometimes be ->>+
            pass

        # ER diagram: fix parameterized types and strip invalid flowchart constructs
        if diagram_type == "er":
            # Replace DECIMAL(15,2), VARCHAR(255), etc. with the base type name
            # Only target type-like patterns (NOT relationship lines which use parentheses for labels)
            result = re.sub(
                r'(?<=\s)([A-Z][A-Za-z]+)\(\d[^)]*\)',
                lambda m: m.group(1).lower(),
                result
            )
            # Strip lines that are invalid in erDiagram: subgraph, end, classDef, class, style
            er_lines = result.split('\n')
            er_cleaned = []
            for line in er_lines:
                stripped = line.strip()
                stripped_lower = stripped.lower()
                # Skip subgraph/end/classDef/class/style — all invalid in erDiagram
                if stripped_lower.startswith('subgraph '):
                    self.logger.debug(f"Stripped invalid ER line: {stripped[:60]}")
                    continue
                if stripped_lower == 'end':
                    self.logger.debug("Stripped invalid 'end' from ER diagram")
                    continue
                if stripped_lower.startswith('classdef '):
                    self.logger.debug(f"Stripped invalid ER classDef: {stripped[:60]}")
                    continue
                if re.match(r'^class\s+\w', stripped, re.IGNORECASE):
                    self.logger.debug(f"Stripped invalid ER class assignment: {stripped[:60]}")
                    continue
                if re.match(r'^style\s+\w', stripped, re.IGNORECASE):
                    self.logger.debug(f"Stripped invalid ER style: {stripped[:60]}")
                    continue
                er_cleaned.append(line)
            result = '\n'.join(er_cleaned)

        # C4 diagram: fix common LLM mistakes
        if diagram_type == "c4_context":
            # Fix Actor() → Person() (Actor is not valid C4 syntax)
            result = re.sub(r'\bActor\(', 'Person(', result)
            # Fix C4Context with content on the same line
            result = re.sub(
                r'^(C4Context)\s+(\S)',
                r'\1\n\2',
                result,
                flags=re.MULTILINE
            )
            # Strip style directives — C4 diagrams don't support them
            # Handle inline style appended after C4 statements (e.g., '...","Uses")    style xyz fill:...')
            result = re.sub(r'(\))\s+style\s+\w+\s+fill[^\n]*', r'\1', result)
            # Handle inline style after closing braces (e.g., '}    style xyz fill:...')
            result = re.sub(r'(})\s+style\s+\w+\s+fill[^\n]*', r'\1', result)
            # Handle standalone style lines
            result = re.sub(r'^\s*style\s+\w+\s+fill.*$', '', result, flags=re.MULTILINE)
            # Strip Note() calls — C4 diagrams don't have a Note() function
            # Inline Note( appended after closing paren: '...")Note(xyz, "New:...'
            result = re.sub(r'(\))\s*Note\([^)]*\)', r'\1', result)
            # Inline Note( appended after closing brace: '}Note(xyz...'
            result = re.sub(r'(})\s*Note\([^)]*\)', r'\1', result)
            # Standalone Note() lines
            result = re.sub(r'^\s*Note\([^)]*\)\s*$', '', result, flags=re.MULTILINE)
            # Note() wrapping other calls like Note(Rel(...))
            result = re.sub(r'Note\(Rel\(', 'Rel(', result)
            # Clean up resulting blank lines
            result = re.sub(r'\n{3,}', '\n\n', result)
            result = re.sub(r'^\s*Rel\(', 'Rel_R(', result, flags=re.MULTILINE)
            # Remove unsupported layout directives if present
            result = re.sub(r'^\s*LAYOUT_[A-Z_]+\s*$', '', result, flags=re.MULTILINE)
            result = re.sub(r'\n{3,}', '\n\n', result)
            # Fix malformed element keywords and split concatenated statements
            result = re.sub(r'\bSystem_[A-Za-z0-9_]*\(', 'System(', result)
            result = re.sub(r'\bPerson_[A-Za-z0-9_]*\(', 'Person(', result)
            result = re.sub(r'\bSystem_Ext_[A-Za-z0-9_]*\(', 'System_Ext(', result)
            result = re.sub(
                r'(title[^\n]*)(?=\s*(Person|System_Ext|System|Enterprise_Boundary|System_Boundary|Rel))',
                r'\1\n',
                result
            )
            result = re.sub(r'\)\s*\{\s*\}', r') {\n}', result)
            result = re.sub(r'\}\s*(?=(Enterprise_Boundary|System_Boundary))', r'}\n', result)
            result = re.sub(r'\}\s*(?=Rel(?:_[UDLR])?\()', r'}\n', result)
            result = re.sub(
                r'\)(?=\s*(Person|System_Ext|System|Enterprise_Boundary|System_Boundary|Rel(?:_[UDLR])?)\()',
                r')\n',
                result
            )
            # Remove empty boundary blocks
            result = re.sub(
                r'(Enterprise_Boundary|System_Boundary)\([^)]*\)\s*\{\s*\}',
                '',
                result
            )
            result = re.sub(r'\n{3,}', '\n\n', result)

            # Normalize braces so only boundaries use blocks
            raw_lines = [ln.rstrip() for ln in result.split('\n') if ln.strip()]
            boundary_open_re = re.compile(
                r'^(Enterprise_Boundary|System_Boundary)\([^)]*\)\s*\{\s*$',
                re.IGNORECASE
            )
            element_with_brace_re = re.compile(
                r'^(Person|System|System_Ext)\([^)]*\)\s*\{\s*$',
                re.IGNORECASE
            )
            # Pre-collect element definitions for alias replacement in boundaries
            element_def_map = {}
            element_def_re_any = re.compile(
                r'^\s*(Person|System|System_Ext)\(([^,\s]+)\s*,', re.IGNORECASE
            )
            for line in raw_lines:
                elem_match = element_def_re_any.match(line)
                if elem_match:
                    element_def_map[elem_match.group(2)] = line

            normalized_lines = []
            deferred_rels = []
            boundary_depth = 0
            rel_line_re = re.compile(r'^Rel(?:_[UDLR])?\(', re.IGNORECASE)
            bare_alias_re = re.compile(r'^\s*([A-Za-z0-9_]+)\s*$')
            moved_aliases = set()
            aliases_in_boundary = set()

            for line in raw_lines:
                if boundary_open_re.match(line):
                    boundary_depth += 1
                    normalized_lines.append(line)
                    continue
                if element_with_brace_re.match(line):
                    normalized_lines.append(line.replace('{', '').rstrip())
                    continue
                if line.strip() == '{':
                    continue
                if line.strip() == '}':
                    if boundary_depth > 0:
                        boundary_depth -= 1
                        normalized_lines.append(line)
                    continue
                elem_inline = element_def_re_any.match(line)
                if elem_inline and boundary_depth > 0:
                    aliases_in_boundary.add(elem_inline.group(2))
                    normalized_lines.append(line)
                    continue
                if rel_line_re.match(line):
                    if boundary_depth > 0:
                        deferred_rels.append(line)
                    else:
                        normalized_lines.append(line)
                    continue
                if boundary_depth > 0:
                    alias_match = bare_alias_re.match(line)
                    if alias_match:
                        alias = alias_match.group(1)
                        if alias in element_def_map:
                            normalized_lines.append(element_def_map[alias])
                            moved_aliases.add(alias)
                            aliases_in_boundary.add(alias)
                        continue
                normalized_lines.append(line)

            if boundary_depth > 0:
                normalized_lines.extend(['}'] * boundary_depth)
            if deferred_rels:
                normalized_lines.extend(deferred_rels)

            # Remove duplicate element definitions and prefer in-boundary definitions
            lines = []
            boundary_depth_2 = 0
            for line in normalized_lines:
                if boundary_open_re.match(line):
                    boundary_depth_2 += 1
                    lines.append(line)
                    continue
                if line.strip() == '}':
                    if boundary_depth_2 > 0:
                        boundary_depth_2 -= 1
                        lines.append(line)
                    continue
                elem_match = element_def_re_any.match(line)
                if elem_match and elem_match.group(2) in moved_aliases:
                    continue
                if elem_match and boundary_depth_2 == 0 and elem_match.group(2) in aliases_in_boundary:
                    continue
                lines.append(line)
            element_aliases = set()
            boundary_aliases = set()
            cleaned_lines = []

            element_def_re = re.compile(
                r'^(Person|System|System_Ext)\(([^,\s]+)\s*,', re.IGNORECASE
            )
            boundary_def_re = re.compile(
                r'^(Enterprise_Boundary|System_Boundary)\(([^,\s]+)\s*,', re.IGNORECASE
            )
            rel_re = re.compile(
                r'^\s*Rel(?:_[UDLR])?\(\s*([A-Za-z0-9_]+)\s*,\s*([A-Za-z0-9_]+)\s*,\s*"[^"]*"\s*,\s*"[^"]*"\s*\)\s*$'
            )

            for line in lines:
                elem_match = element_def_re.match(line)
                if elem_match:
                    alias = elem_match.group(2)
                    if alias in element_aliases:
                        continue
                    element_aliases.add(alias)
                    cleaned_lines.append(line)
                    continue

                boundary_match = boundary_def_re.match(line)
                if boundary_match:
                    boundary_aliases.add(boundary_match.group(2))
                    cleaned_lines.append(line)
                    continue

                rel_match = rel_re.match(line)
                if rel_match:
                    from_alias = rel_match.group(1)
                    to_alias = rel_match.group(2)
                    if (from_alias in element_aliases
                            and to_alias in element_aliases
                            and from_alias not in boundary_aliases
                            and to_alias not in boundary_aliases):
                        cleaned_lines.append(line)
                    continue

                cleaned_lines.append(line)

            # Final strict pass to keep only valid C4 statements
            valid_element_re = re.compile(
                r'^\s*(Person|System|System_Ext)\(\s*[A-Za-z0-9_]+\s*,\s*"[^"]+"\s*,\s*"[^"]+"\s*\)\s*$',
                re.IGNORECASE
            )
            valid_boundary_open_re = boundary_open_re
            valid_rel_re = rel_re

            final_lines = []
            rel_lines = []
            defined_aliases = set()
            all_aliases = set()
            alias_labels = {}
            boundary_depth = 0
            boundary_stack = []
            alias_extract_re = re.compile(
                r'^\s*(Person|System|System_Ext)\(\s*([A-Za-z0-9_]+)\s*,',
                re.IGNORECASE
            )
            label_extract_re = re.compile(
                r'^\s*(Person|System|System_Ext)\(\s*([A-Za-z0-9_]+)\s*,\s*"([^"]+)"',
                re.IGNORECASE
            )

            external_keywords = [
                "swift", "card", "regulator", "regulatory", "identity", "processor"
            ]

            for line in cleaned_lines:
                alias_match = alias_extract_re.match(line)
                if alias_match:
                    all_aliases.add(alias_match.group(2))
                label_match = label_extract_re.match(line)
                if label_match:
                    alias_labels[label_match.group(2)] = label_match.group(3)

            primary_person_alias = None

            for line in cleaned_lines:
                if line.strip().startswith('C4Context'):
                    final_lines.append('C4Context')
                    continue
                if line.strip().lower().startswith('title '):
                    final_lines.append(line.strip())
                    continue
                # Normalize external systems by keyword if misclassified
                if valid_element_re.match(line) and line.strip().startswith('System('):
                    lowered = line.lower()
                    if any(k in lowered for k in external_keywords):
                        line = line.replace('System(', 'System_Ext(', 1)
                if valid_boundary_open_re.match(line):
                    boundary_depth += 1
                    final_lines.append(line)
                    boundary_stack.append({"index": len(final_lines) - 1, "has_content": False})
                    continue
                if line.strip() == '}':
                    if boundary_depth > 0:
                        boundary_depth -= 1
                        if boundary_stack:
                            current = boundary_stack.pop()
                            if current["has_content"]:
                                final_lines.append('}')
                                if boundary_stack:
                                    boundary_stack[-1]["has_content"] = True
                            else:
                                # Remove the opening boundary line if empty
                                open_idx = current["index"]
                                if 0 <= open_idx < len(final_lines):
                                    final_lines.pop(open_idx)
                    continue
                if valid_element_re.match(line):
                    alias_match = alias_extract_re.match(line)
                    if alias_match:
                        elem_type = alias_match.group(1).lower()
                        alias = alias_match.group(2)
                        if elem_type == "person":
                            if primary_person_alias is None:
                                primary_person_alias = alias
                            elif alias != primary_person_alias:
                                continue
                        defined_aliases.add(alias)
                        final_lines.append(line)
                        if boundary_stack:
                            boundary_stack[-1]["has_content"] = True
                    continue
                if valid_rel_re.match(line):
                    from_alias = valid_rel_re.match(line).group(1)
                    to_alias = valid_rel_re.match(line).group(2)
                    if from_alias in all_aliases and to_alias in all_aliases:
                        rel_lines.append(line)
                    continue

            if boundary_depth > 0:
                # Close any remaining non-empty boundaries
                while boundary_stack:
                    current = boundary_stack.pop()
                    if current["has_content"]:
                        final_lines.append('}')

            def find_alias(keyword_list: list[str]) -> str | None:
                for alias, label in alias_labels.items():
                    lower = label.lower()
                    if any(k in lower for k in keyword_list):
                        return alias
                return None

            customer = primary_person_alias or find_alias(["customer"])
            mobile_app = find_alias(["mobile banking", "mobile app", "mobile"])
            api_gateway = find_alias(["api gateway", "gateway", "api"])
            core_banking = find_alias(["core banking", "core bank"])
            payment = find_alias(["payment processor", "payment"])
            swift = find_alias(["swift"])
            card = find_alias(["card network", "card"])
            regulators = find_alias(["regulator", "regulatory"])
            identity = find_alias(["identity provider", "identity"])

            main_flow_rels = []
            if customer and mobile_app:
                main_flow_rels.append(
                    f"Rel_R({customer}, {mobile_app}, \"Uses\", \"\")"
                )
            if mobile_app and api_gateway:
                main_flow_rels.append(
                    f"Rel_R({mobile_app}, {api_gateway}, \"API\", \"\")"
                )
            if api_gateway and core_banking:
                main_flow_rels.append(
                    f"Rel_R({api_gateway}, {core_banking}, \"Account\", \"\")"
                )
            if core_banking and payment:
                main_flow_rels.append(
                    f"Rel_R({core_banking}, {payment}, \"Pay\", \"\")"
                )
            if payment and swift:
                main_flow_rels.append(
                    f"Rel_R({payment}, {swift}, \"Settle\", \"\")"
                )
            if core_banking and card:
                main_flow_rels.append(
                    f"Rel_R({core_banking}, {card}, \"Card\", \"\")"
                )
            if core_banking and regulators:
                main_flow_rels.append(
                    f"Rel_R({core_banking}, {regulators}, \"Report\", \"\")"
                )
            if customer and identity:
                main_flow_rels.append(
                    f"Rel_U({customer}, {identity}, \"Auth\", \"\")"
                )

            if main_flow_rels:
                final_lines.extend(main_flow_rels[:8])

            result = '\n'.join(final_lines)

            # Synthesize a stable C4 layout with all elements connected
            def pick_alias_and_label(keywords: list[str], fallback_alias: str, fallback_label: str) -> tuple[str, str]:
                for alias, label in alias_labels.items():
                    lower = label.lower()
                    if any(k in lower for k in keywords):
                        return alias, label
                return fallback_alias, fallback_label

            customer, customer_label = pick_alias_and_label(["customer"], "customer", "Customer")
            mobile_app, mobile_label = pick_alias_and_label(["mobile banking", "mobile app", "mobile"], "mobile_app", "Mobile Banking App")
            api_gateway, api_label = pick_alias_and_label(["api gateway", "gateway", "api"], "api_gateway", "API Gateway")
            core_banking, core_label = pick_alias_and_label(["core banking", "core bank"], "core_banking", "Core Banking System")
            payment, payment_label = pick_alias_and_label(["payment processor", "payment"], "payment_processor", "Payment Processor")
            identity, identity_label = pick_alias_and_label(["identity provider", "identity"], "identity_provider", "Identity Provider")
            swift, swift_label = pick_alias_and_label(["swift"], "swift", "SWIFT Network")
            card, card_label = pick_alias_and_label(["card network", "card"], "card_networks", "Card Networks")
            regulators, regulators_label = pick_alias_and_label(["regulator", "regulatory"], "regulators", "Regulators")

            result = "\n".join([
                "C4Context",
                "title Open Banking Platform Architecture",
                f"Person({customer}, \"{customer_label}\", \"End-user of the mobile banking app\")",
                "Enterprise_Boundary(b0, \"Bank\") {",
                f"  System({mobile_app}, \"{mobile_label}\", \"Customer-facing mobile app\")",
                f"  System({api_gateway}, \"{api_label}\", \"Secure API entry point\")",
                f"  System({core_banking}, \"{core_label}\", \"Accounts and transaction processing\")",
                "}",
                f"System_Ext({payment}, \"{payment_label}\", \"External payment processing\")",
                f"System_Ext({identity}, \"{identity_label}\", \"User authentication service\")",
                f"System_Ext({swift}, \"{swift_label}\", \"International payment messaging\")",
                f"System_Ext({card}, \"{card_label}\", \"Card payment networks\")",
                f"System_Ext({regulators}, \"{regulators_label}\", \"Compliance oversight\")",
                f"Rel_R({customer}, {mobile_app}, \"Uses\", \"\")",
                f"Rel_R({mobile_app}, {api_gateway}, \"API\", \"\")",
                f"Rel_R({api_gateway}, {core_banking}, \"Account\", \"\")",
                f"Rel_D({core_banking}, {payment}, \"Pay\", \"\")",
                f"Rel_D({payment}, {swift}, \"Settle\", \"\")",
                f"Rel_U({core_banking}, {card}, \"Card\", \"\")",
                f"Rel_U({core_banking}, {regulators}, \"Report\", \"\")",
                f"Rel_U({customer}, {identity}, \"Auth\", \"\")",
            ])

        return result

    def _validate_mermaid_syntax(self, mermaid_code: str,
                                 diagram_type: str = "flowchart") -> str:
        """Validates and fixes Mermaid code by applying all sanitization rules."""
        fixed_code = self._fix_mermaid_syntax(mermaid_code, diagram_type)

        # Remove BOM
        if fixed_code.startswith('\ufeff'):
            fixed_code = fixed_code.lstrip('\ufeff')

        stripped_code = fixed_code.strip()
        valid_starts = self._get_valid_starts(diagram_type)

        first_line_lower = stripped_code.split('\n')[0].strip().lower()
        if not any(first_line_lower.startswith(s) for s in valid_starts):
            default_start = self._get_diagram_start(diagram_type)
            self.logger.warning(
                f"Mermaid code missing '{default_start}' directive. Prepending it."
            )
            fixed_code = default_start + "\n" + fixed_code

        return fixed_code
