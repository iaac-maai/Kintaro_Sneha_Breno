# HouseGen on the CVC-FP floor-plan dataset

Source: 121 French house plans with segmentation masks (kaggle.com/datasets/asutoshprad/floor-plan-dataset, a PNG version of CVC-FP). Each plan's outside wall outline, scale and front door were extracted from its mask by `tools/dataset/extract_cvcfp.py`; HouseGen was then asked to lay out a house inside that outline with seeds 0, 1, 2, 3, 4 (`tools/dataset/batch.py`).

## Overall

| | count | share |
|---|---:|---:|
| plans in dataset | 121 | |
| plans skipped (input could not be extracted reliably) | 7 | 6% |
| generator runs (plans x seeds) | 570 | |
| runs OK | 14 | 2% |
| runs WARNINGS | 451 | 79% |
| runs ERROR | 105 | 18% |
| runs CRASH | 0 | 0% |
| plans with at least one fully OK seed | 7 | 6% |
| plans where every seed failed (ERROR) | 21 | 18% |
| median / max time per run | 576 ms / 1659 ms | |

## Where it fails (share of runs with each problem)

| problem | runs | share |
|---|---:|---:|
| room_too_narrow | 499 | 88% |
| room_too_small | 412 | 72% |
| front_door | 148 | 26% |
| room_without_window | 137 | 24% |
| room_unreachable | 96 | 17% |
| footprint_too_small | 70 | 12% |
| outline_too_thin | 35 | 6% |
| below_ndss_area | 5 | 1% |
| structure | 3 | 1% |
| wings_not_connected | 1 | 0% |
| room_missing | 1 | 0% |

## By outline shape

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| angled / curved walls | 250 | 2% | 80% | 18% |
| orthogonal | 320 | 3% | 78% | 19% |

## By footprint size

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| a) < 70 m2 | 90 | 0% | 17% | 83% |
| b) 70-110 m2 | 170 | 0% | 100% | 0% |
| c) 110-160 m2 | 120 | 3% | 84% | 12% |
| d) >= 160 m2 | 190 | 5% | 87% | 8% |

## By brief (bedrooms derived from area)

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| 1 bedrooms | 145 | 0% | 28% | 72% |
| 2 bedrooms | 40 | 0% | 100% | 0% |
| 3 bedrooms | 75 | 0% | 100% | 0% |
| 4 bedrooms | 310 | 5% | 95% | 0% |

## By outline complexity

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| a) 4-6 corners | 55 | 0% | 91% | 9% |
| b) 7-12 corners | 340 | 4% | 76% | 21% |
| c) 13+ corners | 175 | 1% | 82% | 17% |

## Seed sensitivity

How many of the 5 seeds give a fully OK plan, per plan:

| OK seeds | plans |
|---:|---:|
| 0 | 107 |
| 1 | 4 |
| 2 | 0 |
| 3 | 2 |
| 4 | 1 |
| 5 | 0 |

## Generated vs the architect's plan

Room count, generated minus real (median +2, middle half +1 to +4). The real count comes from the mask's room regions, so open-plan areas and cupboards make it approximate.

Generated room area / usable area: median 85%.
 Architects' room area / footprint in the masks: median 79%.

## Input extraction problems (plans skipped)

| flag | plans |
|---|---:|
| scale_unreliable | 7 |
| no_exterior_door | 7 |
| small_or_bad_scale | 7 |

## Example failures

- **room_too_narrow**, plan 1 seed 0: Kitchen is 2.23 m wide, below the 2.40 m minimum (MH (2 x 600 worktop + 1200 clear)).
- **room_too_small**, plan 1 seed 0: Living room is 8.1 m2, below the 13.0 m2 minimum (LHDG 4.4.2 width / MH area).
- **front_door**, plan 1 seed 0: The entrance hall has no outside wall long enough for a front door; the front door opens into the Dining room.
- **room_without_window**, plan 1 seed 0: Living room has no outside wall for a window.
- **room_unreachable**, plan 5 seed 0: Living room cannot be reached from the front door without passing through a bedroom or bathroom.
- **footprint_too_small**, plan 15 seed 0: Footprint too small: 50.9 m2 usable inside the walls, but the rooms need at least 53.6 m2 (sum of room minimums 46.6 m2 + 15% for circulation and internal walls). Enlarge the curve by about 2.7 m2 or remove rooms. The layout below is drawn anyway so you can see what is short.
- **outline_too_thin**, plan 13 seed 0: The boundary is too narrow for the wall thickness somewhere.
- **below_ndss_area**, plan 51 seed 0: Usable area 89.9 m2 is below the NDSS minimum GIA of 90 m2 for a 4-bedroom 5-person single-storey home.

Batch time: 345 s.
