# Fernando C. Pacheco

[Oceanography and scientific computing](https://fcarvalhopacheco.github.io/fcpacheco/) · [Research and projects](https://fcarvalhopacheco.github.io/fcpacheco/research/) · [ICS 601](https://fcarvalhopacheco.github.io/fcpacheco/academic/ics601/)

This Quarto website brings together open-ocean observations, scientific software, publications and applied computing workshops. For one lesson, choose **Lesson ZIP** on its page. It includes a clean notebook, a script, the Quarto source, examples and a locked environment. No API key is needed for the browser activities.

## Preview changes

Install [Pixi](https://pixi.sh/latest/installation/) and run this in the project root.

```sh
pixi run --locked preview
```

Open the printed address. A first build prepares all the pages. The server watches edits and serves completed files on every click. Refresh after the terminal reports an update. Stop with Control+C.

## Where to edit

| Content | Source |
|---|---|
| Introduction, navigation and appearance | `index.qmd`, `_quarto.yml`, `styles/` |
| Research, projects and figure data | `research/`, `projects/`, `data/` |
| Education, workshops and writing | `academic/`, `tutorials/`, `getting-started/`, `blog/` |
| HOT cruise log and dated report details | `records/expeditions.yml` and the fixed historical roster in `data/phase2/hot-cruises.csv` |
| Work history and CV | `records/career.yml` |
| Publication bylines, identifiers and citations | `records/publications.yml` |

## Scientific records

Run `pixi run --locked sync-check` to see proposed changes, `pixi run --locked sync` to apply verified facts locally and `pixi run --locked sync-validate` to check them offline. Inspect `git diff -- records` and `pixi run --locked sync-status`. The original `sync-publications` task still compares existing DOIs. Use `sync-works` for discovery. Ordinary preview and rendering read local records.

For a read-only network test, run `pixi run --locked sync-history --check --require-live`. See [the operating guide](docs/automation.md) for coverage, holds, the manual verification workflow and recovery. Recurring publication remains disabled pending review. A successful Pages release and public URL check confirm deployment.

## Deployment

GitHub Actions validates changes. An approved push to `main` builds the whole site, checks the downloads, starts the browser exercises, and prepares the same files for GitHub Pages and offline use. A second check visits Pages without signing in. You never need to copy the output or push a generated branch.

See [BUILD.md](BUILD.md) for reproducibility and [sources](sources.qmd) for the origin of the data and figures. Review [LICENSE](LICENSE) before reusing any material. Third-party software and data retain their own terms.

## Bibliography

The Publications page, related work, search entries, CV lists and citation downloads share one public selection. In `scripts/catalog.py`, set `SHOW_PROCESSING_REPORTS` to `True` to list individual instrument reports again, then run `pixi run --locked reproduce`. The switch uses the verified record type. It leaves annual and mooring data reports, major cruise reports, articles and data products in place. The HOT tracker links to the institutional reports independently of authorship.

Run `pixi run --locked bibliography-full` for all verified citations in BibTeX, CSL JSON and JSON under `.local/bibliography/`. This command leaves the site unchanged. The downloadable source package retains the canonical YAML so a reader can reproduce either selection.
