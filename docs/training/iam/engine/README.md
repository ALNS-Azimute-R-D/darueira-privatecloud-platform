# IAM training engine

Generic, dependency-free generator for the IAM study material: inline-SVG diagrams (`lib.py`, `diagrams.py`),
shared screen and print CSS plus HTML to PDF through headless Chrome (`render.py`).

- No personal, company or secret text belongs here. Private content (interview packs) lives in `docs/interviews/`,
  which Git ignores, as does any `*.local.*` file.
- `write_page(..., pdf=...)` renders a print copy with every `<details>` open, so Q&A answers appear in the PDF.
- A4 print rules: `@page` margins, no side navigation, figures/cards/tables kept whole, SVGs scaled to the page width.
