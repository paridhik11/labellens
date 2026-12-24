# LabelLens

AI-assisted inspection, change assessment and artwork revision for medical device labels, built around information retrieval.

CSD358 Information Retrieval course project. Team: Pari, Parth, Ishanvi.

> LabelLens supports human reviewers. It does not certify compliance or authenticity. Every flag and every generated label is a proposal with evidence attached, and a human approves or rejects it.

Professional pages now require password login by default. Jobs persist in SQLite and run in supervised child
processes. See [secure setup and job recovery](docs/AUTH_AND_JOBS.md) before starting the app, and
[measured photo orientation results](docs/PHOTO_ORIENTATION_RESULTS.md) for the scope of the latest CV change.

## 1. Problem

Reviewing a medical label means checking text, symbols, barcodes and warnings against product specs, regulations and the previous label version. When a product detail changes, someone must also work out which labels need revising, produce the new artwork, and check the printed result. Doing this by hand across documents and systems is slow and easy to get wrong.

## 2. The workflow LabelLens supports

Upload or scan, extract information, retrieve evidence, check the label, assess changes, generate updated artwork, review and approve, download for printing, verify the printed label.

1. **Register product and label template (once).** Product record (specs, market, identifiers, label version) plus the existing artwork turned into an editable template that keeps size, layout, fonts, symbols and field positions.
2. **Upload or scan a label.** PDF, image or camera. OCR, barcode decoding and selected symbol detection, shown beside the original, with confirmation requested for unclear fields.
3. **Inspect automatically.** Compare extraction with the product record and reference artwork. Retrieve requirement passages with classical and hybrid IR. Every finding shows observed value, expected value and supporting evidence.
4. **Assess a change.** Enter a change in plain language or edit a structured field. LabelLens lists linked labels and fields, explains the proposed edits, retrieves evidence and shows a checklist before touching artwork.
5. **Generate the revised label in the same template.** Unaffected content stays. The user sees current vs revised side by side, highlighted changes, a change log and unresolved layout problems. The barcode is kept if its encoded data is unchanged and regenerated only when confirmed encoded values change. Identifiers come from the product record or an authorized user, never invented.
6. **Review, approve, download.** Checks rerun on the generated artwork (field consistency, overflow, clipping, required fields, barcode decode). A reviewer approves or returns it. The approved label is a PDF at the configured physical size, with the editable template and an inspection report.
7. **Verify the physical print.** Photograph the printed label. LabelLens compares it to the approved revision and highlights discrepancies or asks for a clearer scan.
8. **Preserve versions.** Artwork, images, reports, evidence and approvals are stored with history. Earlier versions stay available. A supplementary QR can open the published product page.

**Public mode (extension):** patients and caregivers scan supported medication packaging, confirm the product match and get plain-language summaries and cited chatbot answers. It uses separate medicine data and checks, does not manage approvals, and never claims to authenticate the medicine.

The professional workspace is the main project. See `docs/PRODUCT_SPEC.md`.

## 3. Where IR sits (the core of the project)

| Task | Query | Documents | Why it is real IR |
|---|---|---|---|
| T1 Requirement retrieval | A label field or claim | Regulation passages (21 CFR, later FDA guidance, EU MDR) | Vocabulary mismatch between label wording and legal wording |
| T2 Product matching | Noisy OCR text plus decoded barcode | Product records | Fuzzy entity retrieval under OCR noise |
| T3 Impact retrieval | A changed product field | Label versions and their fields | Ranking affected items |
| T4 Grounded explanation | A flag plus retrieved passages | n/a | Generation limited to retrieved passages, abstains when weak |

Systems compared: TF-IDF, BM25 (own implementation), dense (BAAI/bge-small-en-v1.5 with FAISS), hybrid RRF, plus later query expansion, learning to rank and relevance feedback. Evaluation uses pooled qrels, nDCG@10, Recall@20, MRR and MAP, at chunk and section level, with ablations. See `docs/EVALUATION.md`.

**Sentence reranker for the extractive display (T4 display, `reports/rag_rerank.md`).** A MiniLM cross-encoder (ms-marco-MiniLM-L-6-v2) scores the sentences of the 5 retrieved chunks and the answer shows the top 1 to 3 at or above T = 1, chosen on 20 dev queries. Held-out, 20 queries (15 answerable, 5 no_answer), each system run once, LLM grades (not human): direct hit rate 8/15 extractive vs 9/15 rerank; units graded >= 1 33/42 vs 36/40; units graded 2 8/42 vs 15/40; no_answer queries that still show quotes 2/5 vs 1/5; median latency 0.37 s vs 1.04 s. The frozen gate was met on all three points, but the hit gap is one query and the no_answer rate sits exactly on its limit with 5 queries, so unit precision is the clearer gain.

## 4. Architecture

```
Upload -> preprocess (OpenCV) -> OCR + barcode + symbols -> LabelExtraction JSON
   -> T2 product match -> product record
   -> T1 requirement retrieval (hybrid) -> evidence
   -> checker -> flags -> RAG explanation (cited, abstains)
Change request (text or field) -> parse -> T3 impact retrieval -> checklist
   -> template fill (+ conditional barcode) -> draft artwork
   -> self-check (OCR, decode, overflow, fields) -> review -> approve -> PDF at physical size
Printed photo -> perspective correction -> compare with approved revision -> discrepancies
```

## 5. Tech stack

| Layer | Choice |
|---|---|
| Language | Python 3.12 |
| Backend | FastAPI |
| Frontend | Static HTML, CSS and JavaScript, served by the demo API |
| Lexical IR | Own inverted index, BM25, TF-IDF |
| Dense IR | sentence-transformers, FAISS |
| OCR, vision | RapidOCR with ONNX Runtime, Tesseract photo reader, OpenCV |
| Barcodes | zxing-cpp for decoding and deterministic GS1 generation |
| Artwork | Named template slots, ReportLab PDF in mm and editable SVG |
| Storage | SQLite with append-only history and local content-addressed files |
| RAG | Cited extractive passages by default, optional local Ollama model |
| Experiments | pandas, ranx or own metrics |

## 6. Repo layout

```
src/ir/ crawl/ cv/ gen/ rag/ api/ common/
data/raw processed eval synthetic symbols
docs/   product spec, generation, workflow, evaluation, team plan, API contract
ui/     static Professional/Public pages and browser check scripts
tests/
```

## 7. Setup and run the demo

Use Python 3.12. The demo dependencies are in `requirements-demo.txt`; `requirements.txt` also
contains research tools that are not needed to run the demo. Keep a dedicated environment so
commands do not accidentally use another Python installation. See the
[Python environment guide](https://docs.python.org/3.12/library/venv.html).

### macOS and Linux

From the repository root, with a Python 3.12 executable available:

```sh
python3.12 -m venv .venv312
.venv312/bin/python -m pip install -r requirements-demo.txt
.venv312/bin/python -m pip check
.venv312/bin/python scripts/run_demo.py
```

System Tesseract is required for public photo reading. Poppler's `pdftoppm` is used by the
independent PDF export tests. The static UI needs no Node build. Browser checks under `ui/tools/`
additionally require Node, Playwright and a compatible Chromium installation.

Run `make verify-environment` to verify Python 3.12, every direct demo pin, environment isolation and
native OCR/preview tools. A [phone-photo evaluation guide](docs/PHONE_PHOTO_EVALUATION.md) explains the
human-referenced data needed before making real phone accuracy claims.

The Makefile uses `.venv312/bin/python` for every runtime command. `make setup PYTHON=/path/to/python3.12`
creates that environment and installs the demo dependencies. `make demo`, `make test`, `make test-all`
and `make lint` then use it consistently. To use an existing environment, pass
`RUN_PYTHON=/path/to/its/python` to these targets. `make test-all` includes the additional tests
under `src/cv/` and `src/gen/`; `make test-models` runs the separately marked real-model checks.

API configuration uses `LABELLENS_DB_URL`, `LABELLENS_FILES_DIR` and `LABELLENS_PUBLIC_BASE_URL`.
`.env.example` lists these settings. Export them in the shell, or use Uvicorn's `--env-file .env`
when starting the API directly. `scripts/run_demo.py` sets a separate demo database and matching
files directory itself. The API uses SQLite; the legacy `DATABASE_URL` setting is not its configuration.

### Windows PowerShell

Needs Python 3.12 and about 6 GB of disk (PyTorch and the models). From a fresh clone:

```powershell
git clone https://github.com/paridhik11/labellens.git
cd labellens
py -3.12 -m venv .venv312
.venv312\Scripts\python.exe -m pip install -r requirements-demo.txt
.venv312\Scripts\python.exe scripts\run_demo.py
```

`scripts/run_demo.py` is the one command. It checks the environment, builds or copies the dense indexes, seeds the demo
database, chooses the checker retrieval, starts the API, warms the models and prints the URLs:
the API at `http://127.0.0.1:8000` (docs at `/docs`), the public medicine page at `/public/medicine`, and the static UI (`ui/`, plain HTML and JS, no build) at `/ui/`,
served next to the API. The demo pages are `/ui/pro/index.html` (Professional workspace, live API) and `/ui/public/index.html` (public medicine mode, live API); the older multi-screen page is "Advanced view" in the Professional header. Options: `--port`, `--fresh` (new database), `--skip-indexes`, `--no-golden`, `--warm` (prefetch the live DailyMed labels of the demo, `scripts/warm_demo_cache.py`). When Ollama runs, the AI model is loaded at start.

First run on a new machine:
- The embedding model (BAAI/bge-large-en-v1.5, 1.3 GB) downloads from Hugging Face once. After that the app runs offline.
- Index files are keyed by model and corpus hash. If another checkout of this repo on the PC already built them, they are copied
  from `data/cache/indexes` of the main checkout, or from the folder named by the environment variable `LABELLENS_INDEX_DIR` (set it when you cloned the repo again). Otherwise the bge-large build for the regulation corpus
  takes about 40 minutes of CPU, once (`python scripts/build_indexes.py` does only that step).
- The sentence reranker `cross-encoder/ms-marco-MiniLM-L-6-v2` (87 MB) is downloaded and cached by `scripts/run_demo.py` with the other models (`MODELS` in that script). It is needed for the reranked sentences in the default extractive display; if it is not cached the display falls back to chunk quotes. If the first-run download fails, check the "models:" lines at the start of the output.
- The optional AI answer needs Ollama with `qwen2.5:3b-instruct-q4_K_M`. Without it the AI answer falls back to the extractive passages.

Check that everything works, in a second terminal while the demo runs:

```powershell
.venv312\Scripts\python.exe scripts\demo_e2e.py --strict
```

It calls the real running API with the real extractor on a rendered golden package and on one synthetic photo and prints PASS,
PASS (mock), FALLBACK or FAIL per stage. Developer checks: `python -m pytest -q -m "not slow"`,
`python -m pytest -q tests src/cv src/gen -m "not slow"` and `python -m ruff check src tests`.
CI checks the supported Python 3.12 runtime with the complete demo requirements, including vision and generation; model-dependent tests
remain a separate local check. The UI check script covers mock and API modes.
Always run Python as `python -m ...` or `python scripts/...` from the repo root.

`--strict` makes verification fail if a stage uses mock responses or seeded substitute data.
Without it the checker stays tolerant for rehearsals and reports substitutions in its summary.
Recorded local results, exact commands, evidence files and remaining limits are in
[the reproducibility report](docs/REPRODUCIBILITY.md). A real public upload/confirmation/answer
browser check is available as `ui/tools/public_smoke.cjs`.

### Demo script

The click path for the live demo (about 6 minutes, with what to say and what to avoid) is `docs/DEMO_SCRIPT.md`. The overview below is the longer version.

Sign in with provisioned editor and reviewer accounts. Only explicit `--demo-auth` mode uses the historical
`X-User-Id` demonstration identities. The API checker reads optional separate test credentials from `.env`.
Everything below is also one `demo_e2e.py` run.

1. **Product and template.** Register a product and its label template (millimetres, named slots). The seed already holds `Golden Pump (demo)`.
2. **Upload and extract.** Upload the golden label PDF (`data/demo/golden_label.pdf`) or a photo. The photo gate may ask for a retake. The extractor reads text, barcode and symbols and lists unclear fields.
3. **Confirm and check.** Confirm or correct the fields, then inspect. Every finding shows observed, expected and a cited requirement passage.
4. **Change.** Enter a change (lot `LOT1` to `LOT2`). The impact list, the barcode decision (a lot is encoded in the barcode, so REGENERATE) and the checklist appear. Confirm it.
5. **Generate and re-check.** Fill the template. The draft carries `DRAFT, not for production` and test data is marked. Re-check reads the rendered PDF back as an image.
6. **Approve and publish.** As the reviewer approve exactly that version (hash and passed check), then publish. The QR on the label opens `/versions/<version_id>`.
7. **Export.** Download the PDF at physical size, the SVG template and the report (hash verified).
8. **Public mode.** Open `/public/medicine`, type `Childrens Ibuprofen`, read the reference fields and sections, ask `what are the warnings`. Try `Zzyzx Gummies` for the no-match case. A name outside the 30 curated products (exact spelling) can be looked up live on DailyMed: you pick the label, it is marked as not curated, and large labels can take minutes. The photo scan (camera or upload) reads the NDC or the text, then asks "Is this X?" with Confirm, Not this one or Type the name; nothing is shown until you confirm. Try the AI answer (`/public/ask?mode=ai`).

### Known limits

- **Real photos are the weakest part.** Computer vision is tuned mostly on synthetic labels of one template family; on real package photos the printed product name and symbols are not read reliably. The public photo scan works mainly through the NDC printed on the package, never auto-confirms, can take up to a minute, and sends every doubtful read to a person. Numbers: `reports/cv3.md`, `reports/ndc_scan.md`.
- **Evidence is small and LLM-graded.** Relevance and faithfulness grades come from one LLM (checked on a 308-row human sample), test sets are 13 to 40 queries, and abstention does not reach its target, so the product refuses instead of guessing. Intervals are in every report in `results/`.
- **Scope is intentionally narrow.** US regulation corpus only, one label template family, every export marked DRAFT, medicine mode covers 30 curated products plus an uncurated live DailyMed lookup, publishing is local to the demo server.

Full list: docs/KNOWN_LIMITS.md.

## 8. Scope

Core: IR evaluation, inspection, change impact, template-based revised artwork with conditional barcode, review and approval, PDF at physical size, print verification, reports, version history.

v1 limits (stated openly in the report): one label template family, template-matching symbol detection for a handful of symbols, common fonts only, a narrow public medicine demo.

Out of scope: certifying compliance or authenticity, advising whether to take a medicine, inventing identifiers, publishing without human approval, confidential real manufacturer artwork.

Real manufacturer labels are proprietary. We use public labels (DailyMed, openFDA, GUDID) and synthetic labels with injected errors.

## 9. Team and plan

Pari owns most of the project (IR, crawling, checker, RAG, API, data model, change impact, report). Parth owns computer vision and the template and print-verification engine. Ishanvi owns a small set of static UI pages. Parth and Ishanvi start on Day 6. See `docs/TEAM_PLAN.md`, `docs/TASKS.md` and `docs/API_CONTRACT.md`.

## 10. Disclaimer

Academic project. Not a medical device. Not for clinical or regulatory decisions.
