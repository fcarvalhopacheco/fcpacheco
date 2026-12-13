# @TITLE@

[Read the lesson and see the results](@URL@). This folder works independently of the website. The calculations use teaching data. They need no model, key or paid service.

1. Install [Pixi](https://pixi.sh/latest/installation/) and open a terminal in the extracted folder containing this file.
2. Run `pixi run --locked python downloads/@SLUG@.py`. First use downloads the locked environment. Look for **@RESULT@** in the output. Close a plot window to continue.
3. To change one cell at a time, use `pixi run --locked -e lab notebook`. In JupyterLab open `downloads/@SLUG@.ipynb`, make a copy and run the cells in order with Shift+Enter. Stop the server with Control+C in the terminal.
4. Read the practical section of the lesson for the optional scripts in `examples/`. Use the same folder for its commands. An external model or telemetry service requires separate local configuration. Never put secrets in notebook cells.

The Quarto source records the origin of the example. Its website links, citations and interface use the full site. The notebook and Python script are the standalone versions. The Pixi lock covers macOS Intel and Apple Silicon and x86-64 Linux. On Windows use x86-64 WSL 2. See LICENSE before reuse.
