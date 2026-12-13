-- Quarto expands include shortcodes before pre-render when it discovers inputs.
-- Read generated Markdown during the filter stage, after data preparation.
function Div(el)
  local name = el.attributes["data-records"]
  if not name then return end
  assert(name:match("^[a-z][a-z0-9%-]+$"), "Invalid record view")
  local path = quarto.project.directory .. "/_build/includes/_" .. name .. ".md"
  local file = assert(io.open(path, "r"))
  local source = file:read("*a")
  file:close()
  return quarto.utils.string_to_blocks(source)
end
