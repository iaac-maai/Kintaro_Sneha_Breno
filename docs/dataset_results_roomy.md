# HouseGen on the CVC-FP floor-plan dataset (roomy brief, fill 0.80)

Source: 121 French house plans with segmentation masks (kaggle.com/datasets/asutoshprad/floor-plan-dataset, a PNG version of CVC-FP). Each plan's outside wall outline, scale and front door were extracted from its mask by `tools/dataset/extract_cvcfp.py`; HouseGen was then asked to lay out a house inside that outline with seeds 0, 1, 2, 3, 4 (`tools/dataset/batch.py`).

## Overall

| | count | share |
|---|---:|---:|
| plans in dataset | 121 | |
| plans skipped (input could not be extracted reliably) | 7 | 6% |
| generator runs (plans x seeds) | 570 | |
| runs OK | 55 | 10% |
| runs WARNINGS | 410 | 72% |
| runs ERROR | 105 | 18% |
| runs CRASH | 0 | 0% |
| plans with at least one fully OK seed | 21 | 18% |
| plans where every seed failed (ERROR) | 21 | 18% |
| median / max time per run | 551 ms / 1767 ms | |

## Where it fails (share of runs with each problem)

| problem | runs | share |
|---|---:|---:|
| room_too_narrow | 415 | 73% |
| room_too_small | 334 | 59% |
| front_door | 139 | 24% |
| footprint_too_small | 70 | 12% |
| room_without_window | 63 | 11% |
| room_unreachable | 37 | 6% |
| outline_too_thin | 35 | 6% |
| room_missing | 8 | 1% |
| structure | 6 | 1% |

## By outline shape

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| angled / curved walls | 250 | 4% | 78% | 18% |
| orthogonal | 320 | 14% | 67% | 19% |

## By footprint size

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| a) < 70 m2 | 90 | 0% | 17% | 83% |
| b) 70-110 m2 | 170 | 5% | 95% | 0% |
| c) 110-160 m2 | 120 | 18% | 70% | 12% |
| d) >= 160 m2 | 190 | 13% | 79% | 8% |

## By brief (bedrooms derived from area)

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| 1 bedrooms | 200 | 2% | 45% | 52% |
| 2 bedrooms | 75 | 5% | 95% | 0% |
| 3 bedrooms | 60 | 35% | 65% | 0% |
| 4 bedrooms | 235 | 11% | 89% | 0% |

## By outline complexity

| group | runs | OK | WARNINGS | ERROR |
|---|---:|---:|---:|---:|
| a) 4-6 corners | 55 | 27% | 64% | 9% |
| b) 7-12 corners | 340 | 9% | 70% | 21% |
| c) 13+ corners | 175 | 5% | 78% | 17% |

## Seed sensitivity

How many of the 5 seeds give a fully OK plan, per plan:

| OK seeds | plans |
|---:|---:|
| 0 | 93 |
| 1 | 9 |
| 2 | 2 |
| 3 | 3 |
| 4 | 2 |
| 5 | 5 |

## Generated vs the architect's plan

Room count, generated minus real (median +2, middle half +0 to +3). The real count comes from the mask's room regions, so open-plan areas and cupboards make it approximate.

Generated room area / usable area: median 85%.
 Architects' room area / footprint in the masks: median 79%.

## Input extraction problems (plans skipped)

| flag | plans |
|---|---:|
| scale_unreliable | 7 |
| no_exterior_door | 7 |
| small_or_bad_scale | 7 |

## Example failures

- **room_too_narrow**, plan 1 seed 0: Bedroom 1 is 2.53 m wide, below the 2.75 m minimum (NDSS 10(c,d)).
- **room_too_small**, plan 1 seed 0: Storage is 1.0 m2, below the 2.0 m2 minimum (NDSS 10(h) (area by bedrooms)).
- **front_door**, plan 1 seed 0: The entrance hall has no outside wall long enough for a front door; the front door opens into the Living room.
- **footprint_too_small**, plan 15 seed 0: Footprint too small: 50.9 m2 usable inside the walls, but the rooms need at least 53.6 m2 (sum of room minimums 46.6 m2 + 15% for circulation and internal walls). Enlarge the curve by about 2.7 m2 or remove rooms. The layout below is drawn anyway so you can see what is short.
- **room_without_window**, plan 4 seed 4: Living room has no outside wall for a window.
- **room_unreachable**, plan 4 seed 2: En-suite cannot be reached from the front door without passing through a bedroom or bathroom.
- **outline_too_thin**, plan 13 seed 0: The boundary is too narrow for the wall thickness somewhere.
- **room_missing**, plan 58 seed 0: En-suite did not fit inside this footprint shape.

Batch time: 346 s.
