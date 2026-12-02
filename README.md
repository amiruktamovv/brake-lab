# Brake Lab

**How hard does a Formula 1 car really brake, and how far does an ordinary car need to stop?**

Brake Lab uses real 2026 Formula 1 telemetry to measure braking performance, then compares it with the stopping distance of a normal road car on dry, wet, snowy and icy roads. The goal is to turn F1 engineering into something useful for everyday drivers: most people underestimate how far their car travels before it stops.

Started: December 2026 · Author: Amir Uktamov (Tashkent, Uzbekistan)

---

## What it does

1. Downloads the fastest qualifying lap of a chosen driver from [OpenF1](https://openf1.org) (free, public telemetry: speed and brake signal, ~3.7 samples per second).
2. Finds every braking zone on the lap.
3. For each zone, separates the **main stop** from **trail braking** (the driver keeps light brake pressure while turning in), and measures:
   - entry speed, speed after the main stop, minimum corner speed
   - braking distance and time
   - average and peak deceleration in g
4. Calculates the full stopping distance of a road car from the same speed, and at everyday speeds (40–100 km/h).
5. Saves a CSV table and a speed trace with braking zones shaded.

## Results (2026 qualifying, biggest stop per track)

| Track | Driver | Speed drop (km/h) | Distance (m) | Time (s) | Avg decel (g) | Peak decel (g) |
|---|---|---|---|---|---|---|
| Singapore (Marina Bay) | NOR | 302 → 128 | 101 | 1.84 | 3.0 | 4.6 |
| Montreal | NOR | 287 → 95 | 113 | 2.28 | 2.9 | 4.3 |
| Baku | VER | 305 → 118 | 119 | 2.24 | 2.6 | 3.9 |
| Suzuka | NOR | 271 → 118 | 91 | 1.84 | 2.5 | 3.2 |
| Monza | VER | 326 → 101 | 145 | 2.72 | 2.6 | 4.1 |

**Comparison:** an F1 car loses about 180 km/h in roughly 100 m. A typical road car needs about **91 m just to stop from 100 km/h on a dry road**, and about **120 m on a wet road** (including 1.5 s driver reaction time).

### Road car stopping distance (m), including 1.5 s reaction time

| Speed | Dry | Wet | Snow | Ice |
|---|---|---|---|---|
| 40 km/h | 25 | 29 | 42 | 80 |
| 60 km/h | 43 | 53 | 82 | 167 |
| 80 km/h | 65 | 84 | 134 | 285 |
| 100 km/h | 91 | 120 | 199 | 435 |

Model: `distance = v × t_reaction + v² / (2 μ g)` with friction coefficient μ = 0.8 (dry), 0.5 (wet), 0.25 (snow), 0.1 (ice), mid-range values from standard vehicle-dynamics references.

## Validation

Brembo, the F1 brake supplier, predicted about **3.7 g** deceleration at Monza for the 2026 cars (down from 4.5 g in 2025), because the new rules and energy recovery make braking less violent but longer. My peak values (3.2–4.6 g) are consistent with this estimate. Average values are lower than peak, as expected: aerodynamic downforce falls with speed, so the car can brake hardest at the start of the stop.

## What went wrong and how I fixed it

- **FastF1 needed a paid F1 TV account** in its newest version, so I switched to the free OpenF1 API.
- **Version 1 underestimated braking (≈2 g).** The brake signal stays on during trail braking into the corner, so the zone mixed a hard stop with gentle braking. Fixed by ending the main stop when deceleration drops below 1 g.
- **Low sampling rate.** At 3.7 Hz, the first time step starts before the brake is pressed, which lowered the average; single steps also produced noisy peaks (over 6 g). Fixed by averaging over fully-braked intervals only and measuring peak over ~0.5 s windows.
- **Bahrain returned no data.** The 2026 Bahrain Grand Prix was cancelled, so the session exists in the API but contains no laps.

## Limitations

- 3.7 samples per second is coarse: peak g is approximate; distances and average g are more reliable.
- Distance is calculated by integrating speed, not from GPS position.
- Road car friction values are typical ranges; real values depend on tyres, temperature and road condition.
- The road model assumes constant deceleration and no ABS effects.

## How to run

```
py -m pip install requests matplotlib pandas numpy
py brake_lab.py --year 2026 --event Monza --session Q --driver VER
```

`--event` accepts a circuit, city or country name. `--session` accepts Q, R, S, FP1, FP2, FP3.

## Next steps

- Interactive web app with a quiz: guess your stopping distance before seeing the answer.
- English and Russian versions.
- Physics review by a university lecturer.

## Data

Telemetry: [OpenF1](https://openf1.org) (historical data, free). This project is not affiliated with Formula 1 or the FIA.
