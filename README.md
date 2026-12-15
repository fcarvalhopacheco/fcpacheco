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
| HOT cruise log and dated report details | `data/phase2/hot-cruises.csv`, `records/expeditions.yml` |
| Work history and CV | `records/career.yml` |
| Publication bylines, identifiers and citations | `records/publications.yml` |

GitHub Actions validates changes. An approved push to `main` builds the whole site, checks the downloads, starts the browser exercises, and prepares the same files for GitHub Pages and offline use. A second check visits Pages without signing in. You never need to copy the output or push a generated branch.

See [BUILD.md](BUILD.md) for reproducibility and [sources](sources.qmd) for the origin of the data and figures. Review [LICENSE](LICENSE) before reusing any material. Third-party software and data retain their own terms.
