"""
CSV processing for Shopify product exports.

Shopify exports have one row per variant/image, but Title/Body/metafields live
only on the FIRST row of each Handle group. This module:
  - reads CSV or TSV (auto-detects delimiter)
  - finds the "product rows" (Image Position == 1) we actually send to Claude
  - after generation, writes generated Agentic Title / Description into the
    first row of each Handle group only; variant rows are left untouched
  - produces a second, human-readable review CSV
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup

AGENT_TITLE_COL = "Agent Title (product.metafields.custom.agent_title)"
AGENT_DESC_COL = "Agent Description (product.metafields.custom.agent_description)"

# Output columns we populate — never echo these back to the model as "context".
_OUTPUT_COLS = {AGENT_TITLE_COL, AGENT_DESC_COL}


def _detect_delimiter(sample: str) -> str:
    """Decide between tab and comma by counting both on the header line."""
    first_line = sample.splitlines()[0] if sample else ""
    if first_line.count("\t") > first_line.count(","):
        return "\t"
    return ","


def read_table(path: str | Path) -> pd.DataFrame:
    """Read a Shopify export as a DataFrame, handling CSV or TSV."""
    path = Path(path)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
    delimiter = _detect_delimiter(sample)
    # keep_default_na=False so empty cells stay as "" (Shopify treats "" and NaN differently)
    df = pd.read_csv(path, delimiter=delimiter, dtype=str, keep_default_na=False)
    # Ensure the agent metafield columns exist even if the export didn't include them
    for col in (AGENT_TITLE_COL, AGENT_DESC_COL):
        if col not in df.columns:
            df[col] = ""
    return df


def strip_html(html: str) -> str:
    """Collapse Shopify Body (HTML) down to readable plain text via BeautifulSoup."""
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    # Turn <br> into real newlines before get_text so paragraph breaks survive.
    for br in soup.find_all("br"):
        br.replace_with("\n")
    text = soup.get_text(separator="\n")
    # Normalize non-breaking spaces and other whitespace the LLM shouldn't see.
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_metafields(row: pd.Series) -> dict:
    """
    Pull every non-empty metafield column out of a row. Column names like
    'About Content (product.metafields.custom.about_content)' are simplified
    down to their human-readable prefix ('About Content') for the prompt.
    """
    fields: dict[str, str] = {}
    for col, raw in row.items():
        col_s = str(col)
        if "metafield" not in col_s.lower():
            continue
        if col_s in _OUTPUT_COLS:
            continue
        value = str(raw).strip()
        if not value:
            continue
        display = col_s.split("(")[0].strip() or col_s
        fields[display] = value
    return fields


def extract_products(df: pd.DataFrame) -> list[dict]:
    """
    Return one dict per generateable product. Only rows with
    Image Position == '1' qualify; variant/image-only rows are skipped.
    """
    products: list[dict] = []
    for idx, row in df.iterrows():
        if str(row.get("Image Position", "")).strip() != "1":
            continue
        products.append({
            "row_index": int(idx),
            "handle": row.get("Handle", ""),
            "current_title": row.get("Title", ""),
            "body_html": row.get("Body (HTML)", ""),
            "body_text": strip_html(row.get("Body (HTML)", "")),
            "vendor": row.get("Vendor", ""),
            "product_category": row.get("Product Category", ""),
            "product_type": row.get("Type", ""),
            "tags": row.get("Tags", ""),
            "price": row.get("Variant Price", "") or row.get("Price / United States", ""),
            "image_src": row.get("Image Src", ""),
            "seo_title": row.get("SEO Title", ""),
            "seo_description": row.get("SEO Description", ""),
            "metafields": _extract_metafields(row),
        })
    return products


def apply_results(df: pd.DataFrame, results: dict[int, dict]) -> pd.DataFrame:
    """
    Write generated title/description back into the DataFrame.

    `results` is keyed by row_index (the index of the Image Position=1 row for
    that product). We only modify that single row — all other rows in the
    Handle group (variants, additional images) stay untouched.
    """
    out = df.copy()
    for row_index, result in results.items():
        if row_index not in out.index:
            continue
        out.at[row_index, AGENT_TITLE_COL] = result.get("title", "")
        out.at[row_index, AGENT_DESC_COL] = result.get("description", "")
    return out


def write_import_csv(df: pd.DataFrame, path: str | Path) -> None:
    """Write a Shopify-ready import CSV (comma-delimited, quoting as needed)."""
    df.to_csv(path, index=False, quoting=csv.QUOTE_MINIMAL)


def write_review_csv(products: list[dict], results: dict[int, dict], path: str | Path) -> None:
    """
    Write a human-readable review CSV with one row per product. Includes the
    title character count as plain information — no status flag, no review flag.
    """
    rows = []
    for p in products:
        result = results.get(p["row_index"], {})
        title = result.get("title", "")
        desc = result.get("description", "")
        rows.append({
            "Handle": p["handle"],
            "Current Title": p["current_title"],
            "Agentic Title": title,
            "Title Char Count": len(title),
            "Agentic Description": desc,
            "Error": result.get("error", ""),
        })
    review_df = pd.DataFrame(rows)
    review_df.to_csv(path, index=False, quoting=csv.QUOTE_MINIMAL)


def dataframe_to_preview(df: pd.DataFrame, products: list[dict]) -> dict:
    """Build the JSON payload the Preview tab renders."""
    return {
        "total_rows": int(len(df)),
        "product_count": len(products),
        "products": [
            {
                "handle": p["handle"],
                "current_title": p["current_title"],
                "price": p["price"],
                "has_body": bool(p["body_text"]),
            }
            for p in products
        ],
    }
