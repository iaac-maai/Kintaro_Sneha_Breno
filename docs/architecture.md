# Kintaro HouseGen: what it does, how, and where it runs

## One line

Given a house outline, a plot entrance and a brief (bedrooms, bathrooms), Kintaro generates
a single-storey house plan that it checks against UK space standards, and says exactly where
the plan falls short.

## Pseudocode

```
generate(outline, brief, seed, entry_pt, garden_pt):
    programme  = rooms from brief, each with NDSS / LHDG minimum area and width
    usable     = outline offset inwards by the external wall
    if usable < sum(room minimums) x 1.15:      ERROR "footprint too small"
    if widest part < narrowest bedroom:         ERROR "footprint too narrow"

    rng = Random(seed)
    repeat up to 40 tries:
        frame  = outline's orthogonal frame (or approximate a free-form outline on a grid)
        wings  = split the plan into rectangles (rectangular decomposition)
        order  = day rooms -> hall -> night rooms (random tie-breaks from rng)
        assign rooms to wings by area; in each wing place a hall or corridor band and
               partition the rest into rooms (BSP split)
        paint  = clip room rectangles back to the real outline
        doors  = front door on the wall nearest entry_pt; garden door towards garden_pt;
                 internal doors along the hall; windows on external walls
        score  = hard violations (room missing / unreachable / no window / below minimum)
                 + soft penalties (proportions, entry and garden fit)
        keep the best; stop early when several tries break no standard

    walls, glazing, RC grid and slab checks, roof, furniture   (for the 3D model)
    status = OK | WARNINGS | ERROR, plus a report line for every broken rule
    return house as JSON
```

## System architecture

```mermaid
flowchart LR
  subgraph Inputs
    A1[Outline drawn in Rhino]
    A2[Outline drawn in the browser]
    A3[CVC-FP dataset<br/>121 plan masks]
  end
  A3 --> X[extract_cvcfp.py<br/>mask -> outline, scale, front door]
  X --> D[(plans.json)]

  subgraph Model["HouseGen model (plain Python, no Rhino)"]
    API[housegen.api.run<br/>JSON in -> JSON out]
    CORE[program -> layout -> paint -> openings<br/>-> structure -> roof -> checks]
    API --> CORE
  end

  SVC[service/server.py<br/>POST /api/generate]
  SVC --> API
  D --> B[batch.py<br/>570 runs] --> API
  B --> R[(results.json<br/>dataset_results.md)]

  A2 --> WEB[Web page<br/>draw, generate, browse failures]
  WEB <--> SVC
  R --> WEB
  A1 --> GH[Grasshopper client<br/>service_client_component.py]
  GH <--> SVC
  GH --> V[Rhino viewport: draw rooms,<br/>walls, roof; renders]
```

Grasshopper and the web page are both **clients**. They send the outline and brief as JSON
and only draw the JSON that comes back. The model (`housegen/`) imports nothing from Rhino
and runs in plain CPython. `housegen/rhino_io.py` is the only file that touches RhinoCommon,
and the model never uses it.

| Layer | Files | Runs in |
|---|---|---|
| Model | `housegen/*.py` (layout, standards, checks) | CPython 3 or IronPython |
| API | `housegen/api.py` | anywhere the model runs |
| Service | `service/server.py` (standard library HTTP) | CPython 3 |
| Web client | `web/index.html` | browser |
| Grasshopper client | `grasshopper/service_client_component.py` | Rhino 8, Python 3 component |
| Legacy in-process GH component | `grasshopper/housegen_component.py` (imports the model directly) | Rhino 8 |
| Dataset | `tools/dataset/extract_cvcfp.py`, `tools/dataset/batch.py` | CPython 3 (+ OpenCV for extraction) |

## Running it

```
python3 service/server.py                 # http://127.0.0.1:8765  (web page + API)
python3 tools/dataset/batch.py data/cvcfp # re-run the dataset evaluation
```

Extracting the dataset again needs the Kaggle download in `data/raw/` plus `numpy` and
`opencv-python-headless`:
```
python3 tools/dataset/extract_cvcfp.py data/raw data/cvcfp
```

## Dataset results in one table

114 usable CVC-FP plans × 5 seeds, two briefs (`docs/dataset_results.md`, `docs/dataset_results_roomy.md`).
v1 = first dataset run; v2 = after the room-width fix (thin-wing consolidation).

| | stress v1 | stress v2 | roomy v1 | roomy v2 |
|---|---:|---:|---:|---:|
| runs fully OK | 2.5% | 4.4% | 6.8% | 9.6% |
| runs ERROR (no plan possible) | 18.4% | 18.4% | 18.4% | 18.4% |
| plans with at least one OK seed | 6.1% | 10.5% | 12.3% | 18.4% |
| runs with a room below min width | 87.5% | 81.8% | 80.0% | 72.8% |
| narrow-room violations (count) | 2045 | 1814 | 1496 | 1320 |
| runs with a room without a window | 24.0% | 16.1% | 19.8% | 11.1% |
| runs with an unreachable room | 16.8% | 7.9% | 14.9% | 6.5% |
| crashes | 13 → 0 (fixed before v1 summary) | 0 | 0 | 0 |

Reading: errors are input-driven (outlines under ~70 m² or with wings thinner than two walls)
and do not change with the brief or the fix. Warnings are generator-driven.

### The v2 room-width fix

Diagnosis on the dataset: 75% of too-narrow rooms were already too narrow in the layout
rectangles (before clipping to the outline). Of those, half sat in hall bands holding more
rooms than their length allows, and a third were alone in a wing thinner than their minimum
width. Those thin wings came from small jogs in the outline (porches, 20 cm steps) that make
the slab decomposition slice the whole plan into 1-2 m strips.

Fix (`housegen/layout.py`): `consolidate()` merges a wing thinner than 2.4 m into a neighbour
when their bounding box is at least 70% full, or drops it (paint gives its area to the nearest
rooms) unless it is the only link between wings. Hall bands now keep every room at its minimum
width when they can and let area give way instead; overfilling one side of a hall is weighted
6x more. Layouts that paint a room in several pieces are penalised (`house.py`).

Still open: hall bands that hold more rooms than fit (the remaining main cause), the front
door landing outside the entrance hall (~25%), and outlines too small or thin (18% errors).
