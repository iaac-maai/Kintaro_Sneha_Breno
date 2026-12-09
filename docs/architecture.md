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

114 usable CVC-FP plans × 5 seeds, two briefs (`docs/dataset_results.md`, `docs/dataset_results_roomy.md`):

| | stress brief (fill 0.97) | roomy brief (fill 0.80) |
|---|---:|---:|
| runs fully OK | 2% | 7% |
| runs with warnings | 79% | 75% |
| runs ERROR (no plan possible) | 18% | 18% |
| crashes | 0 (13 before the fix) | 0 |
| plans with at least one OK seed | 6% | 12% |
| rooms below minimum width | 88% | 80% |
| OK rate, 4–6 corner outlines | 0% | 27% |
| OK rate, 13+ corner outlines | 1% | 1% |

Reading: errors are input-driven (outlines under ~70 m² or with wings thinner than two walls)
and do not change with the brief. Warnings are generator-driven: even with 20% slack most
layouts leave a room below the NDSS / Metric Handbook minimum width, because the BSP split
divides wings too evenly. Simple outlines respond to a looser brief; complex ones do not.
