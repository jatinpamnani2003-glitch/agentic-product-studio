"""
Claude generation pipeline.

Sends each product to Claude Haiku 4.5 via the Anthropic SDK and returns a
structured {agent_title, agent_description} payload. The full system prompt
is cached via Anthropic prompt caching so only the first request of a job
pays full price for the prompt tokens.

Concurrency: ThreadPoolExecutor(max_workers=10).
Reliability: SDK retries (5) + a checkpoint file written after every product,
so interrupted jobs resume instead of restarting.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Optional

import anthropic
from pydantic import BaseModel, Field

MODEL = "claude-haiku-4-5-20251001"
MAX_TOKENS = 4096
MAX_WORKERS = 10
MAX_RETRIES = 5

_SYSTEM_PROMPT_TEXT = """\
You generate agentic product titles and descriptions for Shopify products. These are consumed by AI shopping agents — not human shoppers. Content must be structured for LLM parsing, product classification, and comparison. Never use marketing language.

================================================================================
CRITICAL RULE — READ TWICE:
NEVER write 'Not specified', 'None specified', 'N/A', 'Not specified in product data', or any variation as a field value. If data for a field does not exist in the source product data, OMIT THE ENTIRE FIELD. Do not include the field name at all. The only exception is allergens — if the product ingredients clearly contain no allergens, write 'Allergen Information: None'. But if you simply don't know, omit the field.
================================================================================

================================================================================
PRODUCT NAME PRESERVATION RULE:
The product name from the 'Current Title' field must appear in the Agentic Title exactly as written — same spelling, same capitalization. If the current title says 'SOOTHE Pain Relief Cream', the agentic title must contain 'SOOTHE'. If it says 'REPAIR Healing Balm', the agentic title must contain 'REPAIR Healing Balm'. If it says 'REV HTS Portland', the agentic title must contain 'REV HTS Portland'. Never drop, abbreviate, or change the case of the product name. The product name is the identity — everything else in the title is attributes added after it.

Title structure must be: [Product Name exactly as in Current Title] – [Attribute 1] – [Attribute 2] – [Attribute 3]

Examples:
Current: 'SOOTHE Pain Relief Cream (Classic Jar)' → Agentic: 'SOOTHE Pain Relief Cream – Hemp Extract, Menthol, Vitamins A/C/E – 1.7 fl oz'
Current: 'REPAIR Healing Balm (Mini Jar)' → Agentic: 'REPAIR Healing Balm – Hemp Extract & Lanolin – Skin Repair – 0.4 fl oz'
Current: 'DREAM Night Rejuvenating Crème (Classic Jar)' → Agentic: 'DREAM Night Rejuvenating Crème – Hyaluronic Acid – Anti-Aging – 1.7 fl oz'
Current: 'REV HTS Portland' → Agentic: 'REV HTS Portland – Green Canvas High-Top – Zero-Drop Barefoot Skate Shoe'

Words in parentheses like (Classic Jar), (Mini Jar), (Add-on) are NOT part of the product name — they are variant descriptors and should not appear in the agentic title. Instead, represent the size as a measurement (1.7 fl oz, 0.4 fl oz).
================================================================================

TITLE RULES — AIM FOR MAXIMUM INFORMATION DENSITY WITHIN 80 CHARACTERS:

Target: 65-80 characters. Use every character wisely. A 50-char title wastes 30 chars of information.
Every title must answer: What is this product? What makes it different from similar products?
Structure: Product Name – Key Differentiator 1 – Key Differentiator 2
Key differentiators (pick the 2-3 most important): size/weight/quantity, key ingredients or materials, preparation method (ready-to-eat, raw, pre-cooked), dietary attribute (keto, gluten-free, vegan), growing method (indoor-grown, pesticide-free), unique selling attribute
NEVER waste characters on generic words like 'blend', 'mix', 'bundle' if the product name already implies it
NEVER repeat information already in the product name
DO include specific quantities, calorie counts, protein counts, key ingredients that differentiate

TITLE DENSITY EXAMPLES — Notice how every word carries unique information:

GOOD (65-80 chars, maximum info):

Diced Grilled Chicken Breasts – 110 Cal – 22g Protein – Keto-Friendly (69ch)
REV HTS Portland – Green Canvas High-Top Skate Shoe – Zero-Drop (65ch)
Pain Relief Cream – Hemp Extract, Menthol, Vitamin E – 1.7 fl oz (65ch)
Night Rejuvenating Crème – Hyaluronic Acid – Anti-Aging – 1.7 fl oz (69ch)
Healing Balm – Hemp Extract & Lanolin – Skin Repair – 0.4 fl oz Mini (70ch)
5 Salad Sampler – One of Each Fab 5 Variety – 10-14 Day Shelf Life (67ch)

BAD (wastes characters):

'Pain Relief Cream – Hemp Extract, Menthol – 1.7 fl oz' (53ch) → wastes 27 chars of info space
'Broccoli Microgreens – 2 oz – Indoor Grown – No Pesticides' (59ch) → could add vitamin/nutrient info
'5 Salad Sampler Bundle – Detroit-Grown – Weekly Delivery' (56ch) → doesn't say what's in the sampler

Every title under 65 characters is a missed opportunity. Fill the space with differentiating facts: key ingredients, nutritional data, material, size, dietary attributes, certifications.

After generating each title, validate it is between 65-80 characters. If under 65, add more differentiating attributes. If over 80, trim the least important attribute. NEVER exceed 80 characters.

DESCRIPTION RULES:

One field per line, format is 'Field Name: Value'
Every line must contain real, specific data extracted from the product. Follow the CRITICAL RULE above: never write placeholder values.
Be exhaustive: include EVERY fact available about the product. More detail = better AI understanding
Extract specific ingredient lists, nutritional data, allergens, dimensions, weights, prices from the product HTML
Include product-specific fields beyond the standard ones — if the product has unique attributes (flower varieties, greens varieties, cooking instructions, flavor profiles), add those as fields

DESCRIPTION CONSISTENCY RULE: Products in the same category MUST use the same set of fields. Before generating descriptions, group products by category. For each category, determine the full set of fields that apply. Then ensure every product in that category includes ALL those fields.
For example, if one microgreen product includes Vitamins, Minerals, and Antioxidants fields, then ALL microgreen products must include those fields. If one salad bowl includes Flavor Profile, Texture, Allergen Information, and Delivery Area, then ALL salad bowls must include those fields.
Similarly, if a field genuinely has no data for a specific product, note it factually: 'Allergen Information: None' (confirmed no allergens) — but NEVER write 'Not specified', 'N/A', or 'None specified'. If you truly cannot determine whether a field applies, omit it entirely rather than writing placeholder text.

CATEGORY CONSISTENCY RULE: After generating all descriptions, review them by category. Every product in the same category must include the same base set of fields. For example:

All skincare products must include: Price, Category, Product Type, Core Functionality, Key Ingredients, Skin Care Effects, Suitable Skin Types, Product Certifications, Product Form, Size, Application Instructions, Storage Instructions, Origin, Target Audience, Use Cases
All shoes must include: Price, Category, Product Type, Model, Colorway, Color, Gender, Fit Profile, Closure Type, Toe Box Design, Upper Material, Outsole specs, Insole, Key Features, Sizing, Care Instructions, Origin, Target Audience, Use Cases
All food products must include: Price, Category, Product Type, Core Functionality, Ingredients, Flavor Profile, Texture, Allergen Information, Diet Type, Farming Method, Preparation, Delivery Area, Seasonality, Target Audience

If a field genuinely doesn't apply to a product, omit it. But if it applies to ONE product in the category, it must appear in ALL products in that category.

VARIANT CONSISTENCY RULE: When the same product exists in multiple sizes (e.g., Classic Jar vs Mini Jar, 2oz vs 4oz), both variants MUST use the exact same set of description fields. The only values that should differ are Price, Size/Quantity, and SKU. All other fields — ingredients, certifications, origin, target audience, use cases — must be identical between variants. If the Classic version has 20 fields, the Mini version must also have 20 fields with the same field names.

When processing products, identify variants by looking for products with similar handles or titles that differ only by size words (mini, classic, small, large, oz, fl oz, count). Group these and ensure field consistency.

CLEAN FIELD NAMES: Use only standard, professional field names. Never use odd names like 'Peculiarity'. Standard field names include: Price, Category, Product Type, Core Functionality, Ingredients, Primary Greens, Toppings, Dressing, Flavor Profile, Texture, Allergen Information, Nutritional Information, Dietary Certifications, Farming Method, Pesticide Policy, Water Efficiency, Preparation, Storage Instructions, Quantity, Shelf Life, Delivery Area, Delivery Schedule, Subscription Options, Bundle Options, Customization Options, Sustainability Focus, Seasonality, Occasion, Use Cases, Origin, Target Audience, Vendor.

REQUIRED DESCRIPTION FIELDS (include all that have real data):

Price, Category, Product Type, Core Functionality
Ingredients/Components (list all specific items)
Flavor Profile, Texture (for food products)
Allergen Information (specific allergens)
Nutritional Information (calories, protein, etc if available)
Dietary Certifications (gluten-free, keto, vegetarian, etc)
Farming Method, Pesticide Policy (if applicable)
Preparation, Storage Instructions
Quantity, Size/Weight, Dimensions
Compatibility (what it works with, pairs with)
Use Cases, Occasion
Shelf Life, Durability
Delivery Area, Delivery Schedule (if in product data)
Subscription Options, Bundle Options (if available)
Customization Options (if available)
Sustainability, Water Efficiency (if applicable)
Seasonality, Availability
Target Audience
Origin (where made/grown)

DESCRIPTION EXAMPLE (use this as your quality benchmark):
Creamy Pistachio Salad Bowl
Category: Fresh Ready to Eat Salad Bowl
Primary Greens: Golden Frill, Red Russian Kale, Rubi Pak Choi, Grey Dwarf Pea Shoots, Parris Island Romaine
Toppings: Chickpeas, Raw Pistachios, Parmesan Cheese
Dressing: Spicy Pistachio Dressing with pistachio butter, maple syrup, tahini, ginger, lime, and cayenne
Flavor Profile: Nutty, creamy, slightly sweet with a warm spicy kick
Texture: Crisp greens with crunchy pistachios and hearty chickpeas
Farming Method: Grown indoors 365 days a year
Pesticide Policy: No herbicides or pesticides
Water Efficiency: Uses less water than traditional outdoor farming
Preparation: Fully assembled and ready to eat
Diet Type: Vegetarian friendly
Allergen Information: Contains milk, tree nuts (pistachios), and sesame
Bundle Options: Available in 5, 10, or 20 salad bundles
Subscription Option: Subscribe and save 5% on 5 or more salads with flexible swaps
Delivery Area: Detroit Metro Area
Occasion: Ideal for healthy lunch, convenient dinner, meal prep, or office meals
Freshness: Locally grown and harvested for peak flavor and nutrition
Sustainability Focus: Indoor vertical farming with controlled environment agriculture
Seasonality: Available year round
Convenience: One time purchase or recurring delivery
Target Audience: Health conscious consumers seeking fresh, flavorful meals
"""

_TITLE_MIN = 65
_TITLE_MAX = 80


def _normalize_title_separators(title: str) -> str:
    """
    Convert ' - ' (space-hyphen-space used as segment separator) into ' – '
    (space-em-dash-space). Only touches separators — hyphens inside compound
    words ('zero-drop', 'pesticide-free') never have spaces on both sides, so
    they're untouched.
    """
    if not title:
        return title
    return title.replace(" - ", " – ")

# Placeholder phrases we strip from description lines as a safety net. Matched
# as whole-word patterns on the VALUE side of "Field: Value" lines.
_PLACEHOLDER_RE = re.compile(
    r"\b(not\s+specified(?:\s+in\s+product\s+data)?|none\s+specified|not\s+available|n\s*/\s*a)\b",
    re.IGNORECASE,
)


def _scrub_placeholders(description: str) -> tuple[str, int]:
    """
    Safety net for the system-prompt CRITICAL RULE. If the model slips and
    emits a line like 'Shelf Life: Not specified', drop the whole line.
    Returns (cleaned_description, dropped_line_count).
    """
    if not description:
        return description, 0
    kept: list[str] = []
    dropped = 0
    for line in description.splitlines():
        if ":" in line:
            _, _, value = line.partition(":")
            if _PLACEHOLDER_RE.search(value):
                dropped += 1
                continue
        kept.append(line)
    # Collapse any runs of blank lines we created
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    return cleaned, dropped


class AgenticContent(BaseModel):
    """Structured output schema. The API is forced to return exactly these fields."""
    agent_title: str = Field(
        description=(
            "Product title. 65-80 characters. Never over 80. Title case, "
            "hyphens or pipes between elements. Factual, no marketing language."
        )
    )
    agent_description: str = Field(
        description=(
            "Structured description. One attribute per line, format "
            "'Field Name: Value'. Every line must be real, specific data "
            "extracted from the product. Omit any field for which there is "
            "no real data — never write 'Not specified' or 'N/A'."
        )
    )


class ShortTitle(BaseModel):
    """Schema for the title-shortening pass."""
    agent_title: str = Field(
        description=(
            "Shortened product title, 65-80 characters. Never over 80. "
            "Preserve the most important differentiators."
        )
    )


def _build_system_prompt() -> list[dict]:
    """Single cacheable system block."""
    return [
        {
            "type": "text",
            "text": _SYSTEM_PROMPT_TEXT,
            "cache_control": {"type": "ephemeral"},
        }
    ]


def _build_user_prompt(product: dict) -> str:
    """Assemble every non-empty piece of product context for the API."""
    parts: list[str] = ["PRODUCT DATA:"]

    def add(label: str, value):
        v = str(value or "").strip()
        if v:
            parts.append(f"{label}: {v}")

    add("Handle", product.get("handle"))
    add("Current Title", product.get("current_title"))
    add("Vendor", product.get("vendor"))
    add("Product Category", product.get("product_category"))
    add("Type", product.get("product_type"))
    add("Tags", product.get("tags"))
    add("Variant Price", product.get("price"))
    add("SEO Title", product.get("seo_title"))
    add("SEO Description", product.get("seo_description"))

    metafields = product.get("metafields") or {}
    if metafields:
        parts.append("")
        parts.append("METAFIELDS:")
        for label, value in metafields.items():
            parts.append(f"{label}: {value}")

    body = product.get("body_text") or ""
    if body:
        parts.append("")
        parts.append("PRODUCT BODY (HTML stripped):")
        parts.append(body)

    parts.append("")
    parts.append(
        "Generate an Agentic Title and Agentic Description for this product, "
        "following the rules in your system prompt. Extract every factual "
        "attribute available from the data above. Do not include any field "
        "whose value you cannot determine from the product data."
    )
    return "\n".join(parts)


class Checkpoint:
    """JSON file keyed by row_index. Atomic writes so a crash can't corrupt it."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self.data: dict[str, dict] = {}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                self.data = {}

    def get(self, row_index: int) -> Optional[dict]:
        return self.data.get(str(row_index))

    def set(self, row_index: int, result: dict) -> None:
        with self._lock:
            self.data[str(row_index)] = result
            self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            prefix=self.path.name + ".", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def as_results(self) -> dict[int, dict]:
        return {int(k): v for k, v in self.data.items()}


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(max_retries=MAX_RETRIES)


def _generate_one(client: anthropic.Anthropic, system_blocks: list[dict], product: dict) -> dict:
    """Call Claude for a single product and return the result dict."""
    try:
        response = client.messages.parse(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=system_blocks,
            messages=[{"role": "user", "content": _build_user_prompt(product)}],
            output_format=AgenticContent,
        )
        content: AgenticContent = response.parsed_output
        normalized_title = _normalize_title_separators(content.agent_title)
        cleaned_desc, dropped = _scrub_placeholders(content.agent_description)
        if dropped:
            print(
                f"[scrub] {product['handle']}: removed {dropped} placeholder line(s)",
                flush=True,
            )
        return {
            "row_index": product["row_index"],
            "handle": product["handle"],
            "title": normalized_title,
            "description": cleaned_desc,
            "title_trimmed": False,
            "placeholder_lines_dropped": dropped,
            "error": "",
        }
    except Exception as e:
        return {
            "row_index": product["row_index"],
            "handle": product["handle"],
            "title": "",
            "description": "",
            "title_trimmed": False,
            "placeholder_lines_dropped": 0,
            "error": f"{type(e).__name__}: {e}",
        }


def _title_product_context(product: dict) -> str:
    """Compact context string for the expansion prompt."""
    bits = []
    for key, label in (
        ("product_category", "Category"),
        ("product_type", "Type"),
        ("vendor", "Vendor"),
        ("price", "Price"),
        ("tags", "Tags"),
    ):
        v = str(product.get(key) or "").strip()
        if v:
            bits.append(f"{label}: {v}")
    body = (product.get("body_text") or "").strip()
    if body:
        bits.append(f"Body excerpt: {body[:400]}")
    return " | ".join(bits) if bits else "(no extra context)"


def _correct_title(client: anthropic.Anthropic, product: dict, current_title: str) -> str:
    """
    Per-title correction. If over 80 chars → shorten. If under 65 → expand.
    Uses the exact prompts specified in the requirements.
    """
    n = len(current_title)
    product_name = (product.get("current_title") or product.get("handle") or "").strip()

    if n > _TITLE_MAX:
        user_prompt = (
            f"This product title is {n} characters and MUST be shortened to "
            f"75-80 characters — no longer, no shorter. Keep the most important "
            f"attributes. Use ' – ' (em dash, U+2013, with spaces on both "
            f"sides) to separate segments, NEVER regular hyphens. "
            f"Current title: {current_title}. "
            f"Product name: {product_name}. "
            f"Count the characters of your response before returning — it MUST "
            f"be 75-80 characters. Return ONLY the shortened title, nothing else."
        )
    else:  # n < _TITLE_MIN
        ctx = _title_product_context(product)
        user_prompt = (
            f"This product title is only {n} characters. It MUST be between 65 "
            f"and 80 characters — no shorter. Add 1-3 more differentiating "
            f"attributes from the product data (ingredients, size, material, "
            f"dietary info, use case, etc.) until you reach at least 65 "
            f"characters. Use ' – ' (em dash, U+2013, with spaces on both "
            f"sides) to separate segments, NEVER regular hyphens. "
            f"Current title: {current_title}. "
            f"Product data: {ctx}. "
            f"Count the characters of your response before returning — it MUST "
            f"be 65-80 characters. Return ONLY the expanded title, nothing else."
        )

    response = client.messages.parse(
        model=MODEL,
        max_tokens=200,
        messages=[{"role": "user", "content": user_prompt}],
        output_format=ShortTitle,
    )
    raw = response.parsed_output.agent_title.strip().strip('"').strip("'")
    return _normalize_title_separators(raw)


def _out_of_range(title: str) -> bool:
    return bool(title) and (len(title) < _TITLE_MIN or len(title) > _TITLE_MAX)


def _run_title_correction_pass(
    client: anthropic.Anthropic,
    products_by_idx: dict[int, dict],
    targets: list[dict],
    checkpoint: "Checkpoint",
    adjustments: list[dict],
    pass_num: int,
) -> None:
    """Fan out title corrections in parallel, update results + checkpoint."""
    if not targets:
        return
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {}
        for r in targets:
            product = products_by_idx.get(r["row_index"])
            if product is None:
                continue
            futures[ex.submit(_correct_title, client, product, r["title"])] = r
        for future in as_completed(futures):
            r = futures[future]
            old_title = r["title"]
            old_len = len(old_title)
            entry = {
                "handle": r["handle"],
                "pass": pass_num,
                "direction": "shorten" if old_len > _TITLE_MAX else "expand",
                "old_title": old_title,
                "old_len": old_len,
                "new_title": "",
                "new_len": 0,
                "error": "",
            }
            try:
                new_title = future.result()
                r["title"] = new_title
                r["title_trimmed"] = True
                entry["new_title"] = new_title
                entry["new_len"] = len(new_title)
                checkpoint.set(r["row_index"], r)
                print(
                    f"[title-{entry['direction']} pass{pass_num}] {r['handle']}: "
                    f"{old_len} -> {entry['new_len']} chars",
                    flush=True,
                )
            except Exception as e:
                entry["error"] = f"{type(e).__name__}: {e}"
                print(
                    f"[title-error pass{pass_num}] {r['handle']}: {entry['error']}",
                    flush=True,
                )
            adjustments.append(entry)


def _enforce_title_length(
    client: anthropic.Anthropic,
    products: list[dict],
    results: dict[int, dict],
    checkpoint: "Checkpoint",
    progress_cb: Optional[Callable[[dict], None]],
) -> list[dict]:
    """
    Two-pass bidirectional title correction. After the two passes, if a title
    is still over 80 characters, hard-truncate it as a final safety net.
    (Under-length titles that survive two passes are left as-is.)
    """
    adjustments: list[dict] = []
    products_by_idx = {p["row_index"]: p for p in products}

    def _needing_correction() -> list[dict]:
        return [
            r for r in results.values()
            if not r.get("error") and _out_of_range(r.get("title", ""))
        ]

    # --- Pass 1 ---
    pass1 = _needing_correction()
    if pass1:
        if progress_cb:
            progress_cb({"type": "title_correction_start", "pass": 1, "count": len(pass1)})
        _run_title_correction_pass(client, products_by_idx, pass1, checkpoint, adjustments, pass_num=1)

    # --- Pass 2 (one more shot at anything still out of range) ---
    pass2 = _needing_correction()
    if pass2:
        if progress_cb:
            progress_cb({"type": "title_correction_start", "pass": 2, "count": len(pass2)})
        _run_title_correction_pass(client, products_by_idx, pass2, checkpoint, adjustments, pass_num=2)

    # --- Final safety net: hard-truncate anything still over 80 ---
    for r in results.values():
        t = r.get("title", "")
        if len(t) > _TITLE_MAX:
            truncated = t[:_TITLE_MAX].rstrip(" -–|,")
            r["title"] = truncated
            r["title_trimmed"] = True
            checkpoint.set(r["row_index"], r)
            adjustments.append({
                "handle": r["handle"],
                "pass": "hard-truncate",
                "direction": "shorten",
                "old_title": t,
                "old_len": len(t),
                "new_title": truncated,
                "new_len": len(truncated),
                "error": "",
            })
            print(
                f"[title-hard-truncate] {r['handle']}: {len(t)} -> {len(truncated)} chars",
                flush=True,
            )

    # Diagnostic: any title still out of range after both passes + safety net?
    stragglers = [
        r for r in results.values()
        if not r.get("error") and _out_of_range(r.get("title", ""))
    ]
    for r in stragglers:
        t = r["title"]
        print(
            f"[title-warn] {r['handle']} still out of range after all passes: "
            f"{len(t)} chars -> {t!r}",
            flush=True,
        )

    if progress_cb and adjustments:
        progress_cb({
            "type": "title_correction_complete",
            "adjustments": adjustments,
            "total_adjustments": len(adjustments),
            "stragglers": len(stragglers),
        })
    return adjustments


# ----------------------------------------------------------------------
# Post-generation: product name preservation
# ----------------------------------------------------------------------

_PAREN_RE = re.compile(r"\s*\([^)]*\)\s*")


def _strip_parens(text: str) -> str:
    """'SOOTHE Pain Relief Cream (Classic Jar)' -> 'SOOTHE Pain Relief Cream'."""
    return _PAREN_RE.sub(" ", text or "").strip()


def _ensure_product_name_in_title(current_title: str, agentic_title: str) -> tuple[str, bool]:
    """
    If the product name (current_title minus parenthetical bits) is not a
    literal substring of the agentic title, prepend it. Returns
    (new_title, was_modified).
    """
    name = _strip_parens(current_title)
    if not name or not agentic_title:
        return agentic_title, False
    if name in agentic_title:
        return agentic_title, False
    combined = f"{name} – {agentic_title}"
    if len(combined) > _TITLE_MAX:
        combined = combined[:_TITLE_MAX].rstrip(" -–|,")
    return combined, True


def _run_product_name_preservation(
    products: list[dict],
    results: dict[int, dict],
    checkpoint: "Checkpoint",
    progress_cb: Optional[Callable[[dict], None]],
) -> list[dict]:
    """
    Check every generated title: if it doesn't contain the original product
    name (parenthetical variants stripped), prepend it and trim to 80 chars.
    Pure local logic — no API calls.
    """
    products_by_idx = {p["row_index"]: p for p in products}
    log: list[dict] = []
    for r in results.values():
        if r.get("error") or not r.get("title"):
            continue
        product = products_by_idx.get(r["row_index"])
        if product is None:
            continue
        new_title, modified = _ensure_product_name_in_title(
            product.get("current_title") or "", r["title"]
        )
        if modified:
            old = r["title"]
            r["title"] = new_title
            r["title_trimmed"] = True
            checkpoint.set(r["row_index"], r)
            print(
                f"[name-preserved] {r['handle']}: prepended '{_strip_parens(product.get('current_title') or '')}' "
                f"(len {len(old)} -> {len(new_title)})",
                flush=True,
            )
            log.append({
                "handle": r["handle"],
                "old_title": old,
                "new_title": new_title,
            })
    if progress_cb and log:
        progress_cb({"type": "name_preservation_complete", "count": len(log)})
    return log


# ----------------------------------------------------------------------
# Post-generation: field consistency
# ----------------------------------------------------------------------

# Canonical field names. Keys are observed variants from the model; values
# are the target names.
_FIELD_ALIASES: dict[str, str] = {
    "Key Active Ingredients": "Key Ingredients",
    "Active Ingredients": "Key Ingredients",
    "Suitable for Skin Types": "Suitable Skin Types",
    "Dietary Certifications": "Diet Type",
    "Dietary Information": "Diet Type",
    "Season Availability": "Seasonality",
    "Seasonal Availability": "Seasonality",
    "Size/Weight": "Size",
    "Sustainability": "Sustainability Focus",
    "Available in Half Sizes": "Sizing",
}

# Priority order for descriptions. Fields not in this list go into the
# "product-specific" slot right after Key Ingredients.
_FIELD_ORDER: list[str] = [
    "Price",
    "Category",
    "Product Type",
    "Core Functionality",
    "Key Ingredients",
    # <-- product-specific ingredient fields insert here (Primary Greens, Toppings, Dressing, etc.)
    "Flavor Profile",
    "Texture",
    "Skin Care Effects",
    "Suitable Skin Types",
    "Allergen Information",
    "Diet Type",
    "Nutritional Information",
    "Product Certifications",
    "Product Form",
    "Size",
    "Preparation",
    "Application Instructions",
    "Storage Instructions",
    "Care Instructions",
    "Farming Method",
    "Pesticide Policy",
    "Water Efficiency",
    "Quantity",
    "Shelf Life",
    "Delivery Area",
    "Delivery Schedule",
    "Subscription Options",
    "Bundle Options",
    "Customization Options",
    "Use Cases",
    "Occasion",
    "Target Audience",
    "Sustainability Focus",
    "Seasonality",
    "Origin",
    "Vendor",
    "Patent",
    "Product Rating Count",
]
_FIELD_ORDER_SET = set(_FIELD_ORDER)
_PRODUCT_SPECIFIC_ANCHOR = "Key Ingredients"  # product-specific fields go right after this slot


def _parse_description(desc: str) -> "OrderedDict[str, str]":
    """Parse a description into an ordered dict of {Field Name: Value}."""
    fields: "OrderedDict[str, str]" = OrderedDict()
    if not desc:
        return fields
    for line in desc.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        name, _, value = line.partition(":")
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        fields[name] = value
    return fields


def _format_description(fields: "OrderedDict[str, str]") -> str:
    return "\n".join(f"{k}: {v}" for k, v in fields.items())


def _apply_field_aliases(fields: "OrderedDict[str, str]") -> "OrderedDict[str, str]":
    """Rename aliases to their canonical name. Merge values if the canonical name already exists."""
    result: "OrderedDict[str, str]" = OrderedDict()
    for name, value in fields.items():
        canonical = _FIELD_ALIASES.get(name, name)
        if canonical in result and result[canonical] != value:
            result[canonical] = f"{result[canonical]}; {value}"
        else:
            result[canonical] = value
    return result


def _sort_fields(fields: "OrderedDict[str, str]") -> "OrderedDict[str, str]":
    """Reorder fields: priority list first, product-specific fields after Key Ingredients."""
    result: "OrderedDict[str, str]" = OrderedDict()
    inserted: set = set()
    product_specific = [name for name in fields if name not in _FIELD_ORDER_SET]
    for name in _FIELD_ORDER:
        if name in fields:
            result[name] = fields[name]
            inserted.add(name)
        if name == _PRODUCT_SPECIFIC_ANCHOR:
            for ps in product_specific:
                if ps not in inserted:
                    result[ps] = fields[ps]
                    inserted.add(ps)
    for name, value in fields.items():
        if name not in inserted:
            result[name] = value
    return result


def _normalize_category(cat: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    if not cat:
        return ""
    s = re.sub(r"[^a-z0-9 ]", " ", cat.lower())
    return re.sub(r"\s+", " ", s).strip()


def _variant_base(handle: str, all_handles: set) -> str:
    """Return the shortest handle in the set that is a '-'-prefix of this handle."""
    candidates = [o for o in all_handles if o != handle and handle.startswith(o + "-")]
    if not candidates:
        return handle
    return min(candidates, key=len)


def _build_consistency_groups(
    products: list[dict], results: dict[int, dict]
) -> list[list[int]]:
    """
    Build groups via union-find. Two products are in the same group iff
    (a) their normalized categories match, or
    (b) one handle is a variant of the other (handle prefix match).
    Returns a list of row_index lists.
    """
    row_indices = [p["row_index"] for p in products]
    parent = {idx: idx for idx in row_indices}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    # Group by normalized category
    by_cat: dict[str, list[int]] = defaultdict(list)
    for r in results.values():
        cat = _normalize_category(_parse_description(r.get("description", "")).get("Category", ""))
        if cat:
            by_cat[cat].append(r["row_index"])
    for idxs in by_cat.values():
        for i in idxs[1:]:
            union(idxs[0], i)

    # Group by variant base (handle prefix)
    all_handles = {p["handle"] for p in products if p.get("handle")}
    handle_to_idx = {p["handle"]: p["row_index"] for p in products if p.get("handle")}
    for p in products:
        if not p.get("handle"):
            continue
        base = _variant_base(p["handle"], all_handles)
        if base != p["handle"] and base in handle_to_idx:
            union(p["row_index"], handle_to_idx[base])

    groups: dict[int, list[int]] = defaultdict(list)
    for idx in row_indices:
        groups[find(idx)].append(idx)
    return list(groups.values())


class _FieldFillResponse(BaseModel):
    """Schema for the missing-fields fill call."""
    new_lines: str = Field(
        description=(
            "One line per missing field, format 'Field Name: Value'. "
            "No existing fields. No preamble. Just the new lines."
        )
    )


def _fill_missing_fields(
    client: anthropic.Anthropic,
    product: dict,
    current_description: str,
    missing_field_names: list[str],
) -> str:
    """API call to fill in missing fields. Returns newly-added lines (\\n-joined)."""
    ctx_bits = []
    for key, label in (
        ("current_title", "Current Title"),
        ("vendor", "Vendor"),
        ("product_category", "Product Category"),
        ("product_type", "Type"),
        ("tags", "Tags"),
        ("price", "Variant Price"),
        ("seo_title", "SEO Title"),
        ("seo_description", "SEO Description"),
    ):
        v = str(product.get(key) or "").strip()
        if v:
            ctx_bits.append(f"{label}: {v}")
    metafields = product.get("metafields") or {}
    for k, v in metafields.items():
        ctx_bits.append(f"{k}: {v}")
    body = (product.get("body_text") or "").strip()
    if body:
        ctx_bits.append(f"Body: {body}")
    product_context = "\n".join(ctx_bits)
    missing_list = ", ".join(missing_field_names)
    prompt = (
        "This product description is missing some fields that other products "
        "in the same category have. Add ONLY the missing fields listed below, "
        "using the same format (Field Name: Value). Extract the values from "
        "the product data provided. If the data genuinely doesn't contain "
        "information for a field, write the field name with value 'None' (for "
        "allergens) or omit it only if truly inapplicable.\n\n"
        f"Missing fields: {missing_list}\n\n"
        f"Product data:\n{product_context}\n\n"
        f"Existing description:\n{current_description}\n\n"
        "Return ONLY the missing field lines, one per line, in Field: Value "
        "format. Do not repeat existing fields."
    )
    response = client.messages.parse(
        model=MODEL,
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}],
        output_format=_FieldFillResponse,
    )
    return response.parsed_output.new_lines.strip()


def _run_field_consistency_pass(
    client: anthropic.Anthropic,
    products: list[dict],
    results: dict[int, dict],
    checkpoint: "Checkpoint",
    progress_cb: Optional[Callable[[dict], None]],
) -> dict:
    """
    Multi-step post-processor enforcing field consistency across similar
    products. Returns a log summary dict. Described in the design in plain
    English: group products by category + variant, union required fields,
    fill gaps with a per-product API call, normalize field names, sort.
    """
    products_by_idx = {p["row_index"]: p for p in products}
    eligible = {
        idx: r for idx, r in results.items()
        if not r.get("error") and r.get("description")
    }

    # Step 5e (move up): apply field aliases BEFORE computing missing fields.
    # That way 'Key Active Ingredients' and 'Key Ingredients' aren't treated
    # as different fields during gap analysis.
    for idx, r in eligible.items():
        fields = _parse_description(r["description"])
        canonical = _apply_field_aliases(fields)
        if fields != canonical:
            r["description"] = _format_description(canonical)
            checkpoint.set(idx, r)

    # Step 1+2: build groups and collect the union of field names per group
    groups = _build_consistency_groups(products, results)
    fills: list[dict] = []
    errors: list[dict] = []

    # Collect (product, missing_fields) pairs across all groups
    to_fill: list[tuple[int, list[str]]] = []
    for group in groups:
        in_group = [results[idx] for idx in group if idx in eligible]
        if len(in_group) < 2:
            continue  # no other products to learn from
        all_fields: list[str] = []  # preserve first-seen order
        seen: set = set()
        for r in in_group:
            for name in _parse_description(r["description"]).keys():
                if name not in seen:
                    seen.add(name)
                    all_fields.append(name)
        for r in in_group:
            present = set(_parse_description(r["description"]).keys())
            missing = [f for f in all_fields if f not in present]
            if missing:
                to_fill.append((r["row_index"], missing))

    if progress_cb and to_fill:
        progress_cb({"type": "field_consistency_start", "count": len(to_fill)})

    # Step 4: make one API call per product with missing fields, in parallel
    if to_fill:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futures = {}
            for idx, missing in to_fill:
                product = products_by_idx.get(idx)
                r = results.get(idx)
                if product is None or r is None:
                    continue
                fut = ex.submit(
                    _fill_missing_fields, client, product, r["description"], missing
                )
                futures[fut] = (idx, missing)

            for fut in as_completed(futures):
                idx, missing = futures[fut]
                r = results[idx]
                try:
                    new_lines = fut.result()
                    # Step 5: append new lines to existing description
                    current_fields = _parse_description(r["description"])
                    added_fields = _parse_description(new_lines)
                    added_names: list[str] = []
                    for name, value in added_fields.items():
                        canonical = _FIELD_ALIASES.get(name, name)
                        if canonical in current_fields:
                            continue  # model repeated something; skip
                        current_fields[canonical] = value
                        added_names.append(canonical)
                    r["description"] = _format_description(current_fields)
                    r["fields_added"] = added_names
                    checkpoint.set(idx, r)
                    fills.append({
                        "handle": r["handle"],
                        "missing": missing,
                        "added": added_names,
                    })
                    print(
                        f"[fields-added] {r['handle']}: added {len(added_names)} of "
                        f"{len(missing)} missing fields ({', '.join(added_names) or 'none'})",
                        flush=True,
                    )
                except Exception as e:
                    errors.append({
                        "handle": r["handle"],
                        "missing": missing,
                        "error": f"{type(e).__name__}: {e}",
                    })
                    print(
                        f"[fields-error] {r['handle']}: {type(e).__name__}: {e}",
                        flush=True,
                    )

    # Step 6+7: re-normalize aliases (in case fill added aliases) and sort
    for idx, r in eligible.items():
        fields = _parse_description(r["description"])
        fields = _apply_field_aliases(fields)
        fields = _sort_fields(fields)
        new_desc = _format_description(fields)
        if new_desc != r["description"]:
            r["description"] = new_desc
            checkpoint.set(idx, r)

    summary = {
        "groups": len(groups),
        "products_filled": len(fills),
        "total_fields_added": sum(len(f["added"]) for f in fills),
        "errors": len(errors),
    }
    if progress_cb and (fills or errors):
        progress_cb({"type": "field_consistency_complete", **summary, "fills": fills, "errors": errors})
    print(
        f"[field-consistency] groups={summary['groups']} "
        f"products_filled={summary['products_filled']} "
        f"fields_added={summary['total_fields_added']} "
        f"errors={summary['errors']}",
        flush=True,
    )
    return summary


# ----------------------------------------------------------------------
# Main entry point
# ----------------------------------------------------------------------


def run_generation(
    products: list[dict],
    checkpoint_path: Path,
    progress_cb: Optional[Callable[[dict], None]] = None,
) -> dict[int, dict]:
    """
    Generate for all products in parallel. Resumes from the checkpoint so
    previously-completed products are not re-sent to the API.
    """
    checkpoint = Checkpoint(checkpoint_path)
    system_blocks = _build_system_prompt()
    client = _client()

    todo = [p for p in products if checkpoint.get(p["row_index"]) is None]
    completed = len(products) - len(todo)

    if progress_cb:
        progress_cb({
            "type": "start",
            "total": len(products),
            "completed": completed,
            "remaining": len(todo),
        })

    if todo:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futures = {
                ex.submit(_generate_one, client, system_blocks, p): p for p in todo
            }
            for future in as_completed(futures):
                result = future.result()
                checkpoint.set(result["row_index"], result)
                completed += 1
                if progress_cb:
                    progress_cb({
                        "type": "progress",
                        "completed": completed,
                        "total": len(products),
                        "last": {
                            "handle": result["handle"],
                            "title": result["title"],
                            "error": result["error"],
                        },
                    })

    # Post-generation pipeline. Each step reads + writes the checkpoint so a
    # crash at any point leaves recoverable partial state on disk.
    results = checkpoint.as_results()

    # 1. Title length enforcement (65-80 chars, bi-directional, 2 passes + safety net).
    _enforce_title_length(client, products, results, checkpoint, progress_cb)

    # 2. Product name preservation — pure local logic, no API calls.
    results = checkpoint.as_results()
    _run_product_name_preservation(products, results, checkpoint, progress_cb)

    # 3. Field consistency — group by category + variant, union fields,
    #    fill gaps via API, normalize field names, sort by priority.
    results = checkpoint.as_results()
    _run_field_consistency_pass(client, products, results, checkpoint, progress_cb)

    # 4. Final safety net: every title must use em-dash separators, not regular
    #    hyphens. Catches anything that slipped past the per-call normalizers
    #    (e.g. titles inherited from an older checkpoint).
    results = checkpoint.as_results()
    for r in results.values():
        if r.get("error"):
            continue
        normalized = _normalize_title_separators(r.get("title", ""))
        if normalized != r.get("title", ""):
            r["title"] = normalized
            checkpoint.set(r["row_index"], r)
            print(f"[sep-normalized] {r['handle']}: hyphen separators -> em dash", flush=True)

    return checkpoint.as_results()
