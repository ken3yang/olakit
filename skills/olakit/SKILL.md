---
name: olakit
description: >
  Manage an Object / Link / Action ontology (ontology.yaml) and the live
  olakit viewer (Map / 2D Graph / 3D Galaxy, hops, context filters,
  facelets, action labels, selection). Use when the user mentions ontology.yaml,
  olakit, OLA, hops, Map/Galaxy/2D Graph, or asks to add/change an
  Object, Link, or Action. Also when they run /olakit or /ontology.
---

# Olakit

Load this skill **before** a major code change, a code-map edit, or
architecture design. Read `ontology.yaml` first; update it (and the
glossary named in `meta.glossary`, often `CONTEXT.md`) before implementing.

`ontology.yaml` is the **only** model. Never invent a second model file.
Derived Mermaid (`docs/ontology.mmd`) and Turtle (`docs/ontology.ttl`)
are output only — do not hand-edit them.

Descriptions are meaning only — no tables, routes, or file paths.

## Edit the model

1. Read the schema header in `ontology.yaml` (object / link / action).
2. Edit that file only. New objects should set `context` (bounded
   context cluster) plus optional `tags`. Objects may also carry
   `facelets` — key/value facets such as `department: sales`,
   `module: crm` — for filtering, grouping, and 2D/3D coloring.
3. If a glossary term is new or changed, update the glossary the same turn.
4. Regenerate derived views:

```bash
olakit render    # docs/ontology.mmd
olakit turtle    # docs/ontology.ttl
```

`uvx` from a checkout or git URL also works — defaults are cwd /
`$OLAKIT_INPUT`, never the package install path:

```bash
uvx --from git+https://github.com/ken3yang/olakit olakit render
uvx --from git+https://github.com/ken3yang/olakit olakit view --open
```

A running `olakit view` hot-reloads YAML into the explorer.

## Control the live display

Viewer must be up (`olakit view`, default `http://127.0.0.1:8765`).
Every control command prints JSON.

```bash
olakit status
olakit mode map            # map | graph | galaxy   (2d/3d aliases)
olakit hops 2              # 1..8
olakit actions off         # on | off  (2D/3D edge labels)
olakit filter --context People,Work
olakit filter --facelet department=sales,module=crm
olakit filter --all
olakit filter --none
olakit group department
olakit facelet-color department=sales '#7aa2f7'
olakit facelet-bg department=sales
olakit facelets
olakit select Task
olakit select --action create_task
olakit select --context Work
```

`--url` or `ONTOLOGY_VIEW_URL` overrides the base URL.

If a command says the viewer is unreachable, start `olakit view` and retry.
Do not invent a second control path.

Contexts you may filter are whatever `ontology.yaml` declares (`context`
on objects, or `meta.context_order` if set). Facelet keys come from
objects' `facelets` maps (ordered by `meta.facelet_order` when set);
each key's values become filter chips, a **Group by** option, and a
2D/3D background color you can set per value.

## Views

| Mode     | What it is                                      |
|----------|--------------------------------------------------|
| `map`    | Column neighborhood; selected node centered      |
| `graph`  | 2D force graph                                   |
| `galaxy` | 3D galaxy                                        |

Map hover on a line lists actions for that pair. Action *labels* on 2D/3D
edges stay off until `actions on`.

## Do not

- Edit `docs/ontology.mmd` or `docs/ontology.ttl` by hand.
- Change product code to "implement" a domain term — record it in
  `ontology.yaml` first.
- Treat this package's `examples/todo/` as the consumer's model.
