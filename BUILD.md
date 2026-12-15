# Reproduce the portfolio

For one experiment, download its **Lesson ZIP** and follow the README inside. The notebook and script run independently of this website.

To explore the full source, install [Pixi](https://pixi.sh/latest/installation/). Open a terminal in the directory containing `pixi.toml` and run

```sh
pixi run --locked preview
```

The first launch downloads dependencies and lets Quarto render the website. Open the address printed in the terminal. Pages are served as files from `_site`. After an edit, wait for the update message and refresh the browser. Stop with Control+C.

The project supports Intel and Apple silicon macOS and x86-64 Linux. On Windows use x86-64 WSL 2. Website examples use no accounts, inference services or credentials. The development preview loads the browser runtime from pinned distribution URLs when you request it. The Pages release includes those same dependencies locally.

Write lessons in `tutorials/*/index.qmd`. Copy examples to another folder before experimenting. Builds replace `downloads`, `labs`, `_build` and `_site`. The reproducibility page describes the data, expected values, browser limitations and sources. Read LICENSE and the rights notes before reuse.

If a file provider creates numbered copies beside generated files, the Pixi build moves those copies to a new local `retained-outputs-*` folder under `.local` before reusing the generated tree. For example, a duplicate of `index.html` named `index 2.html` stays available there. The build prints the folder name. This handling only applies to generated outputs with a matching sibling. Keep original work in source directories.

The full archive includes tests for readers who want to check the build. The first time, retrieve the pinned QA inputs using `pixi run --locked fetch-qa`. Use `pixi run --locked reproduce` for a clean calculation, render and static checks. Browser checks require a compatible Playwright Chromium shell. The repository CI handles these checks and prepares the release and backup automatically. Internal review records and account settings are outside this archive.
