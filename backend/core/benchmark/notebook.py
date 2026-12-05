"""Findings notebook (X-09): a thin, executable view over :mod:`core.benchmark.findings`.

The notebook holds no analysis logic of its own — it calls the same functions that write
``docs/findings/<profile>/findings.md`` — so the two can never disagree. It is generated,
executed (outputs embedded) and saved to ``notebooks/findings.ipynb``.
"""

from __future__ import annotations

from pathlib import Path

INTRO = """# QAOA orbital scheduling — experiment findings

Profile: **{profile}**. This notebook re-runs the analysis of the stored results (it does not
run solvers). Regenerate it with `python -m cli bench suite notebook --profile {profile}`
after `make experiments PROFILE={profile}`.

Means carry 95 % cluster-bootstrap CIs over instances; comparisons are paired per instance
where possible. See `docs/findings/{profile}/findings.md` for the same content as a report."""

SETUP = """import sys
from pathlib import Path

BACKEND = Path.cwd() if (Path.cwd() / "core").is_dir() else Path.cwd().parent / "backend"
sys.path.insert(0, str(BACKEND))

from IPython.display import Image, Markdown, display

from app.config import REPO_ROOT
from core.benchmark.findings import analyze_suite, load_suite

PROFILE = "{profile}"
FIGURES = REPO_ROOT / "results" / f"suite-{{PROFILE}}" / "notebook-figures"
data = load_suite(REPO_ROOT / "results", PROFILE, REPO_ROOT / "data" / "library" / "v1")
results = {{f.id: f for f in analyze_suite(data, FIGURES)}}
display(Markdown("\\n".join(f"- **{{f.id}} {{f.title}}** — {{f.summary or f.status}}" for f in results.values())))"""

SHOW = """f = results["{exp_id}"]
display(Markdown(f"*{{f.question}}*  \\nstatus: `{{f.status}}` · setup: {{f.setup}}"))
display(Markdown("\\n".join(f"- {{x}}" for x in f.findings)))
for path in f.figures:
    display(Image(filename=str(path), width=520))
for caption, table in f.tables[:3]:
    display(Markdown(f"**{{caption}}**\\n\\n{{table}}"))
if f.caveats:
    display(Markdown("**Caveats**\\n\\n" + "\\n".join(f"- {{c}}" for c in f.caveats)))"""


def build_notebook(profile: str) -> object:
    import nbformat  # noqa: PLC0415

    from core.benchmark.suite import SUITE  # noqa: PLC0415

    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {
        "name": "python3",
        "display_name": "Python 3",
        "language": "python",
    }
    cells = [
        nbformat.v4.new_markdown_cell(INTRO.format(profile=profile)),
        nbformat.v4.new_code_cell(SETUP.format(profile=profile)),
    ]
    for entry in SUITE:
        cells.append(
            nbformat.v4.new_markdown_cell(f"## {entry.id} — {entry.title}\n\n{entry.question}")
        )
        cells.append(nbformat.v4.new_code_cell(SHOW.format(exp_id=entry.id)))
    nb.cells = cells
    return nb


def write_notebook(path: Path, *, profile: str, execute: bool = True, timeout_s: int = 600) -> Path:
    import nbformat  # noqa: PLC0415

    nb = build_notebook(profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    if execute:
        from nbclient import NotebookClient  # noqa: PLC0415

        backend = Path(__file__).resolve().parents[2]
        NotebookClient(
            nb,
            timeout=timeout_s,
            kernel_name="python3",
            resources={"metadata": {"path": str(backend)}},
        ).execute()
    nbformat.write(nb, str(path))
    return path
