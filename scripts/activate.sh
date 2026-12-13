# IPython checks its parent before creating a local profile on the first render.
if [ -n "${PIXI_PROJECT_ROOT:-}" ]; then
    mkdir -p "$PIXI_PROJECT_ROOT/.local"
fi

# Some Quarto conda builds refer to the build machine for this plugin.
# Use the deno-dom package from this same environment on Linux and macOS.
if [ -n "${DENO_DOM_PLUGIN:-}" ] && [ -f "$DENO_DOM_PLUGIN" ]; then
    export QUARTO_DENO_DOM="$DENO_DOM_PLUGIN"
fi
if [ -n "${PORTFOLIO_SASS:-}" ] && [ -x "$PORTFOLIO_SASS" ]; then
    export QUARTO_DART_SASS="$PORTFOLIO_SASS"
fi
