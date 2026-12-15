// One set of public records. The short edition selects only a subset.
#let data = json("/_build/includes/documents.json")
#let short = sys.inputs.at("kind", default: "cv") == "resume"
#let info = data.basics
#let edition = if short { "Résumé" } else { "Curriculum vitae" }
#let ink = rgb("#142e3e")
#let accent = rgb("#095e5c")
#let muted = rgb("#39535e")
#let rule = rgb("#afc3c3")
#let sans = "Ubuntu"
#let serif = "Libertinus Serif"
#let bodyfont = if short { sans } else { serif }
#let size = if short { 11pt } else { 11.5pt }

#set document(title: info.name + " · " + edition, author: info.name)
#set text(font: bodyfont, size: size, lang: "en", region: "US", fill: ink, ligatures: false)
#set par(justify: false, leading: if short { 0.65em } else { 0.58em }, spacing: 7pt)
#set page(paper: "us-letter", margin: (x: 0.81in, top: 0.7in, bottom: 0.79in),
  footer: context [
    #set text(font: sans, size: 8.6pt, fill: muted)
    #info.displayName #h(1fr) #edition #h(9pt) #counter(page).display("1 / 1", both: true)
  ])
#show link: set text(fill: accent)
#show heading: set text(font: sans, fill: accent, size: if short { 13.2pt } else { 14pt })
#show heading: set block(sticky: true, above: if short { 18pt } else { 18pt }, below: 10pt)
#let section(label) = [
  #heading(level: 2, block(width: 100%, stroke: (bottom: 0.5pt + rule), inset: (bottom: 4pt), label))
]
#let entry(body, space: 10pt) = block(width: 100%, above: space, below: space, breakable: false, body)
#let small(body) = text(font: sans, size: 9.45pt, fill: muted, body)
#let profession(item, concise: false) = {
  entry([
    #strong(item.position) \
    #if "url" in item { link(item.url, item.name) } else { item.name } \
    #small(if item.id == "hot" { "HOT employment · " + item.dates + " · Previously Marine Research Associate III" } else { item.dates })
    #parbreak()
    #item.summary
    #if "highlights" in item {
      let notes = item.highlights
      if concise and item.id == "hot" { notes = (notes.at(0), notes.at(2), notes.last()) }
      if concise and item.id == "bios" { notes = (notes.at(0), notes.last()) }
      set list(indent: 5pt, body-indent: 6pt, spacing: 3pt)
      list(..notes)
    }
  ], space: 12pt)
}
#let school(item, concise: false) = {
  entry([
    #strong(item.studyType + " · " + item.area) #h(1fr) #small(item.dates) \
    #item.institution#if not concise and "summary" in item [ \
      #item.summary]
  ])
}
#let expertise() = {
  section("Scientific and technical expertise")
  for item in data.skills {
    entry([#strong(item.name) #h(4pt) #item.keywords.join(", ")], space: 9pt)
  }
}
#let projects() = {
  section("Research software and collaborative projects")
  for item in data.projects {
    entry([#link(item.url, strong(item.name)) \
      #item.description#if not item.description.ends-with(".") [.]])
  }
}
#let languages() = {
  section("Languages")
  data.languages.map(x => x.language + " (" + lower(x.fluency) + ")").join("   ·   ")
}
#let dated(item) = {
  entry([
    #small(item.dates) #h(4pt)
    #if "url" in item { link(item.url, strong(item.name)) } else { strong(item.name) } \
    #item.summary
  ])
}
#let citation(p, compact: false) = {
  entry([
    #if compact {
      link(p.landing, strong(p.name))
      linebreak()
      small(p.venue + " · " + p.year)
    } else {
      set par(hanging-indent: 1.2em)
      for (idx, name) in p.authors.enumerate() {
        if idx > 0 { [, ] }
        if idx == p.personal { strong(name) } else { name }
      }
      [ (#p.year). #link(p.landing, p.name). #emph(p.venue.trim(".", at: end)).]
      if "doi" in p { [ #box(link(p.href, "doi:" + p.doi))] }
    }
  ], space: if compact { 11pt } else if p.type == "Poster" or p.type.starts-with("Conference") { 10pt } else if p.type == "Technical report" and p.id.starts-with("hot") { 10pt } else { 15pt })
}
#let masthead() = {
  block(above: 0pt, below: 9pt, [
    #set text(font: if short { sans } else { serif }, fill: ink, size: if short { 24pt } else { 28pt }, weight: "bold")
    #info.name
  ])
  text(font: sans, size: 11.5pt, fill: accent, info.label + " · Oceanography and scientific computing")
  parbreak()
  small([
    Honolulu, Hawaiʻi  ·  #link(data.site + "about.html#contact", "Contact and profiles")
    #if short [ · #link(info.profiles.first().url, "github.com/" + info.profiles.first().username)] else [
      · #link(info.profiles.at(1).url, "ORCID " + info.profiles.at(1).username)
      · #link(info.profiles.first().url, "GitHub") · #link(info.profiles.last().url, "Scholar")
    ]
  ])
}

#show heading.where(level: 1): it => block(above: 0pt, below: 12pt, masthead())
#heading(level: 1, info.name)
#info.summary

#if short {
  section("Professional experience")
  for job in data.work.slice(0, 3) { profession(job, concise: true) }
  expertise()
  pagebreak()
  section("Education")
  for degree in data.education.filter(x => x.id != "ifsc") { school(degree, concise: true) }
  projects()
  section("Selected field experience")
  for key in data.selection.cruises {
    dated(data.cruises.find(x => x.id == key))
  }
  section("Selected research outputs")
  for key in data.selection.resume {
    citation(data.outputs.find(x => x.id == key), compact: true)
  }
  languages()
} else {
  section("Professional experience")
  for job in data.work.slice(0, 2) { profession(job) }
  expertise()
  pagebreak(weak: true)
  section("Education")
  for degree in data.education { school(degree) }
  section("Earlier research, teaching and student fieldwork")
  for job in data.work.slice(2) { profession(job) }
  pagebreak(weak: true)
  section("Research cruises and shipboard work")
  for cruise in data.cruises { dated(cruise) }
  projects()
  pagebreak(weak: true)
  section("Journal articles")
  for r in data.outputs.filter(x => x.type == "Journal article") { citation(r) }
  section("Research datasets")
  for r in data.outputs.filter(x => x.type == "Dataset") { citation(r) }
  {
    set text(size: 11pt)
    set par(leading: 0.49em)
    section("Hawaiʻi Ocean Time-series reports")
    for r in data.outputs.filter(x => x.type == "Technical report" and x.id.starts-with("hot")) { citation(r) }
  }
  pagebreak(weak: true)
  section("WHOTS hydrographic and cruise reports")
  for r in data.outputs.filter(x => x.type == "Technical report" and x.id.starts-with("whots")) { citation(r) }
  pagebreak(weak: true)
  let processing = data.outputs.filter(x => x.type == "Processing report")
  if processing.len() > 0 {
    set text(size: 11pt)
    set par(leading: 0.49em)
    section("Shipboard processing reports")
    for r in processing { citation(r) }
    pagebreak(weak: true)
  }
  for r in data.outputs.filter(x => x.type == "Undergraduate thesis") {
    section("Undergraduate thesis")
    citation(r)
  }
  let other = data.outputs.filter(x => ("Software", "Other", "Educational resource").contains(x.type) or (
    x.type == "Technical report" and not x.id.starts-with("hot") and not x.id.starts-with("whots")
  ))
  if other.len() > 0 {
    section("Community reports and educational resources")
    for r in other { citation(r) }
  }
  section("Invited presentations")
  for presentation in data.presentations { dated(presentation) }
  section("Professional service and activities")
  for item in data.activities {
    entry([#small(item.dates) #h(4pt) #strong(item.name) · #item.summary], space: 9pt)
  }
  pagebreak(weak: true)
  {
    set text(size: 11pt)
    set par(leading: 0.49em)
    section("Conference contributions")
    for r in data.outputs.filter(x => x.type == "Poster" or x.type.starts-with("Conference")) { citation(r) }
  }
  pagebreak(weak: true)
  section("Professional training and coursework")
  for course in data.training {
    entry([#small(course.dates) #h(4pt) #strong(course.name) · #course.summary], space: 9pt)
  }
  languages()
}
