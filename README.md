# Agentic Product Studio

A small local tool that takes a Shopify product export (CSV or TSV), generates
optimized "Agentic Title" and "Agentic Description" for each product using
Claude Sonnet 4.6, and writes a Shopify-ready import CSV plus a review
spreadsheet.

## What it does

- Reads a Shopify export. Only rows where **Image Position = 1** count as a
  product. Variant and image-only rows are preserved untouched.
- Sends each product (HTML stripped from the body) to Claude Sonnet via the
  Anthropic API, with structured JSON output so the title and description
  come back as separate fields.
- Uses **prompt caching** — your `guidelines.md` and format examples are
  cached on the first call and reused cheaply on every subsequent call.
- Processes **10 products in parallel** and **saves a checkpoint after every
  product**. If the app crashes, rerun and it picks up where it left off.
- Flags anything that needs review — e.g. title outside the 75–80 character
  range, or description missing required structured fields.

## Setup (one time)

You need Python 3.10+ and an Anthropic API key.

```bash
# 1. Go to the project folder
cd ~/Desktop/agentic-product-studio

# 2. Make a virtual environment (keeps the Python packages isolated)
python3 -m venv venv

# 3. Activate it
source venv/bin/activate

# 4. Install dependencies
pip install -r requirements.txt

# 5. Create your .env file with your Anthropic API key
cp .env.example .env
# then open .env in any text editor and paste your key after the `=`
```

Get an API key at https://console.anthropic.com/ → **API Keys**.

## Running the app

Every time you want to use it:

```bash
cd ~/Desktop/agentic-product-studio
source venv/bin/activate
python app.py
```

You'll see:

```
 * Running on http://127.0.0.1:5001
```

Open http://127.0.0.1:5001 in your browser.

## Using it

1. **Upload tab.** Drag `sample_export.csv` (or any Shopify export) onto the
   drop zone. The app parses it and tells you how many products it found.
2. **Preview tab.** Shows one row per product with the current title. Click
   **Start Generation**.
3. **Results tab.** Watch the progress bar. As each product finishes, it
   appears in the table:
   - **Green** title cell = 75–80 chars (within the target range).
   - **Orange** = too short.
   - **Red** = too long or errored.
   - **Needs Review** column tells you which ones to look at by hand
     (hover over the "yes" pill for the reason).
4. When the bar hits 100%, click **Download Import CSV** for the
   Shopify-ready file, or **Download Review CSV** for a simpler spreadsheet
   (Handle, Current Title, Agentic Title with char count, Agentic Description,
   Needs Review flag).

## Where files go

- `uploads/` — a copy of each file you upload (safe to delete when done).
- `checkpoints/` — one JSON file per job. If generation crashes halfway,
  the next run reads this and only regenerates what's missing.
- `outputs/` — the download-ready import and review CSVs.

The generated Title and Description land in the `Agent Title` and
`Agent Description` metafield columns (the ones Shopify already uses for
agentic shopping). The original `Title` and `Body (HTML)` columns are left
alone, so you can sanity-check before promoting.

## Project layout

```
agentic-product-studio/
├── app.py              # Flask server — routes, job state
├── generator.py        # Claude API calls, parallelism, checkpoints
├── csv_processor.py    # Shopify CSV parsing, HTML stripping, output writing
├── templates/
│   └── index.html      # The three-tab page
├── static/
│   ├── app.js          # Frontend (plain JavaScript)
│   └── style.css       # Styling
├── guidelines.md       # The rules Claude must follow (you provided this)
├── example_output.csv  # Gold-standard examples (you provided this)
├── sample_export.csv   # Test input (you provided this)
├── requirements.txt    # Python dependencies
├── .env                # Your API key (not committed)
└── README.md           # This file
```

## Troubleshooting

- **"module not found" errors** — your virtual environment isn't active. Run
  `source venv/bin/activate` first.
- **"invalid API key"** — check `.env` has your real key after the `=` with
  no quotes around it.
- **Port 5001 already in use** — edit the last line of `app.py` to use a
  different port (e.g. `5002`).
- **Generation stuck at 0%** — check the terminal window where `python app.py`
  is running. API errors and exceptions print there.
- **Want to regenerate from scratch** — delete the matching file from
  `checkpoints/` and run again.
