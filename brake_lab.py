"""
Brake Lab - step 1: F1 braking analysis vs. an ordinary road car.

What it does
  1. Loads one F1 session from OpenF1 (free real telemetry, ~3.7 samples/s, 2023 onwards).
  2. Takes a driver's fastest lap and finds every braking zone.
  3. For each zone: entry/exit speed, braking distance, time, average and peak deceleration (g).
  4. Calculates how far an ordinary car would need to stop from the same speed
     on dry, wet, snowy and icy roads (including driver reaction time).
  5. Saves a CSV table and a speed/brake plot.

Install once:   py -m pip install requests matplotlib pandas numpy
Run:            py brake_lab.py --year 2026 --event Monza --session Q --driver VER
                (event = circuit, city or country name; session R, Q, S, FP1...)
Note: at ~3.7 samples/s, peak g is approximate; average g and distances are more reliable.
"""

import argparse
import hashlib
import json
from urllib.parse import quote
import os
import time

import matplotlib.pyplot as plt
import requests
import numpy as np
import pandas as pd

G = 9.81  # m/s^2

# Typical tyre-road friction coefficients for an ordinary car with decent tyres.
# Sources to cite in your write-up: textbook vehicle-dynamics ranges (dry asphalt 0.7-0.9,
# wet 0.4-0.6, packed snow 0.2-0.3, ice 0.05-0.15). Mid-range values used here.
ROAD_SURFACES = {"dry": 0.8, "wet": 0.5, "snow": 0.25, "ice": 0.1}
REACTION_TIME_S = 1.5  # typical driver perception-reaction time; F1 driver ~0.2 s

MIN_ZONE_SPEED_DROP = 30   # km/h - ignore tiny brake taps
TRAIL_G = 1.0              # below this the driver is trail-braking, not stopping hard
MIN_ZONE_SAMPLES = 2


OPENF1 = "https://api.openf1.org/v1"
SESSION_NAMES = {"Q": "Qualifying", "R": "Race", "S": "Sprint",
                 "FP1": "Practice 1", "FP2": "Practice 2", "FP3": "Practice 3"}


def openf1(endpoint, **params):
    """GET from OpenF1 (free, no account). Results are cached in ./cache."""
    os.makedirs("cache", exist_ok=True)
    parts = []
    for k, v in params.items():
        k = k.replace("__gte", ">=").replace("__lt", "<")
        op = ">=" if k.endswith(">=") else "<" if k.endswith("<") else "="
        k = k.rstrip("><=")
        parts.append(f"{k}{op}{quote(str(v), safe='')}")   # '+' in timestamps must be encoded
    query = "&".join(parts)
    key = os.path.join("cache", f"{endpoint}_{hashlib.md5(query.encode()).hexdigest()[:12]}.json")
    if os.path.exists(key):
        with open(key, encoding="utf-8") as f:
            return json.load(f)
    for attempt in range(3):
        r = requests.get(f"{OPENF1}/{endpoint}?{query}", timeout=60)
        if r.status_code == 429:          # rate limit: wait and retry
            time.sleep(3)
            continue
        if r.status_code == 404:          # OpenF1: "no results" for this query
            data = []
        else:
            r.raise_for_status()
            data = r.json()
        with open(key, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data
    raise RuntimeError("OpenF1 rate limit - wait a minute and try again.")


def load_lap(year, event, session_name, driver):
    name = SESSION_NAMES.get(session_name.upper(), session_name)
    sessions = openf1("sessions", year=year, session_name=name)
    ev = event.lower()
    match = [s for s in sessions
             if ev in str(s.get("location", "")).lower()
             or ev in str(s.get("circuit_short_name", "")).lower()
             or ev in str(s.get("country_name", "")).lower()]
    if not match:
        options = sorted({s.get("location") for s in sessions})
        raise SystemExit(f"No {name} session for '{event}' in {year}. Try one of: {options}")
    s = match[0]

    drivers = openf1("drivers", session_key=s["session_key"])
    d = [x for x in drivers if str(x.get("name_acronym", "")).upper() == driver.upper()]
    if not d:
        raise SystemExit(f"Driver '{driver}' not found. Try: "
                         f"{sorted(x['name_acronym'] for x in drivers)}")
    num = d[0]["driver_number"]

    laps = [l for l in openf1("laps", session_key=s["session_key"], driver_number=num)
            if l.get("lap_duration") and l.get("date_start")]
    if not laps:
        raise SystemExit(f"OpenF1 has no lap data for {driver} in this session "
                         f"(session_key {s['session_key']}). Try another driver or event.")
    best = min(laps, key=lambda l: l["lap_duration"])
    t0 = pd.Timestamp(best["date_start"])
    t1 = t0 + pd.Timedelta(seconds=best["lap_duration"])

    car = openf1("car_data", session_key=s["session_key"], driver_number=num,
                 date__gte=t0.isoformat(), date__lt=t1.isoformat())
    tel = pd.DataFrame(car)
    if tel.empty:
        raise SystemExit("No car data returned for this lap.")
    tel["date"] = pd.to_datetime(tel["date"], format="ISO8601")
    tel = tel.sort_values("date").reset_index(drop=True)
    tel["Time"] = tel["date"] - tel["date"].iloc[0]
    tel["Speed"] = tel["speed"].astype(float)
    tel["Brake"] = tel["brake"].fillna(0) > 0
    dt = tel["Time"].dt.total_seconds().diff().fillna(0)
    tel["Distance"] = (tel["Speed"] / 3.6 * dt).cumsum()   # integrate speed

    title = (f"{s.get('location', event)} {year} {name} - {driver.upper()} "
             f"(lap {best['lap_number']}, {best['lap_duration']:.3f}s)")
    return tel, title


def find_braking_zones(tel):
    """Group consecutive samples where Brake is on into zones."""
    brake = tel["Brake"].astype(bool).to_numpy()
    zones, start = [], None
    for i, on in enumerate(brake):
        if on and start is None:
            start = i
        elif not on and start is not None:
            zones.append((start, i - 1))
            start = None
    if start is not None:
        zones.append((start, len(brake) - 1))
    return zones


def analyse_zone(tel, i0, i1):
    """Split a braking zone into the main (hard) stop and the trail-braking part.

    The brake signal stays on while the driver trail-brakes into the corner at low
    deceleration, so measuring the whole zone underestimates how hard the car stops.
    The main stop runs from the last sample before braking until deceleration
    (sample to sample) first drops below TRAIL_G after the peak.
    """
    seg = tel.iloc[max(i0 - 1, 0):i1 + 1]   # include last sample before braking = true entry speed
    v = seg["Speed"].to_numpy() / 3.6                      # m/s
    t = seg["Time"].dt.total_seconds().to_numpy()
    d = seg["Distance"].to_numpy()

    # Deceleration between consecutive samples (no smoothing, so peak >= average)
    a = -np.diff(v) / np.diff(t)                           # m/s^2, positive = slowing
    k_peak = int(np.argmax(a))
    k_end = k_peak + 1
    while k_end < len(a) and a[k_end] >= TRAIL_G * G:
        k_end += 1
    # main stop = samples 0..k_end

    v_in, v_main = v[0], v[k_end]
    dur = t[k_end] - t[0]
    dist = d[k_end] - d[0]
    # The first interval starts BEFORE the brake was pressed (somewhere inside it),
    # so it understates deceleration. Average over the fully-braked intervals only.
    if k_end >= 2:
        avg_g = (v[1] - v_main) / (t[k_end] - t[1]) / G
    else:
        avg_g = (v_in - v_main) / dur / G if dur > 0 else np.nan
    # Peak over ~0.5 s windows (2 intervals): single 0.27 s steps are too noisy
    # because of timestamp jitter and 1 km/h speed rounding.
    if len(v) >= 3:
        a2 = -(v[2:] - v[:-2]) / (t[2:] - t[:-2])
        peak_g = max(np.max(a2), avg_g * G) / G
    else:
        peak_g = a[k_peak] / G

    return {
        "start_m": int(round(d[0])),
        "entry_kmh": int(round(v_in * 3.6)),
        "after_stop_kmh": int(round(v_main * 3.6)),
        "corner_min_kmh": int(round(v.min() * 3.6)),
        "brake_dist_m": round(float(dist), 1),
        "brake_time_s": round(float(dur), 2),
        "avg_decel_g": round(float(avg_g), 2),
        "peak_decel_g": round(float(peak_g), 2),
    }


def road_car_stop(speed_kmh, mu, reaction_s=REACTION_TIME_S):
    """Full stop distance for a road car: reaction distance + braking distance v^2/(2*mu*g)."""
    v = speed_kmh / 3.6
    return v * reaction_s + v ** 2 / (2 * mu * G)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--year", type=int, default=2026)
    p.add_argument("--event", default="Monza")
    p.add_argument("--session", default="Q")
    p.add_argument("--driver", default="VER")
    a = p.parse_args()

    tel, title = load_lap(a.year, a.event, a.session, a.driver)

    rows = []
    for i0, i1 in find_braking_zones(tel):
        if i1 - i0 + 1 < MIN_ZONE_SAMPLES:
            continue
        z = analyse_zone(tel, i0, i1)
        if z["entry_kmh"] - z["corner_min_kmh"] < MIN_ZONE_SPEED_DROP:
            continue
        # Road car needs a FULL stop from the same entry speed
        for surface, mu in ROAD_SURFACES.items():
            z[f"car_stop_{surface}_m"] = int(round(road_car_stop(z["entry_kmh"], mu)))
        rows.append(z)

    df = pd.DataFrame(rows)
    if df.empty:
        print("No braking zones found - try another driver/session.")
        return

    tag = f"{a.year}_{a.event}_{a.session}_{a.driver}".replace(" ", "_")
    df.to_csv(f"braking_{tag}.csv", index=False)

    pd.set_option("display.width", 200)
    print(f"\n{title}\n")
    print(df.to_string(index=False))
    hardest = df.loc[(df["entry_kmh"] - df["after_stop_kmh"]).idxmax()]
    print(f"\nBiggest stop: {int(hardest['entry_kmh'])} -> {int(hardest['after_stop_kmh'])} km/h, "
          f"average {hardest['avg_decel_g']} g (peak {hardest['peak_decel_g']} g) over {hardest['brake_dist_m']} m.")
    print(f"A road car from {int(hardest['entry_kmh'])} km/h needs about "
          f"{int(hardest['car_stop_dry_m'])} m to stop on a dry road and "
          f"{int(hardest['car_stop_ice_m'])} m on ice (incl. {REACTION_TIME_S}s reaction).")

    # Everyday speeds: what the quiz in the app will ask about
    road = pd.DataFrame(
        {s: {kmh: round(road_car_stop(kmh, mu)) for kmh in (40, 60, 80, 100)}
         for s, mu in ROAD_SURFACES.items()})
    road.index.name = "km/h"
    print("\nRoad car full stopping distance (m), incl. reaction time:")
    print(road.to_string())
    road.to_csv("road_car_stopping.csv")

    # Plot: speed trace with braking zones shaded
    fig, ax = plt.subplots(figsize=(13, 4.5))
    ax.plot(tel["Distance"], tel["Speed"], lw=1.2, color="#1f4e79")
    on = tel["Brake"].astype(bool)
    ax.fill_between(tel["Distance"], 0, tel["Speed"].max() * 1.05, where=on,
                    color="#d62728", alpha=0.15, step="mid", label="Braking")
    ax.set_xlabel("Distance along lap (m)")
    ax.set_ylabel("Speed (km/h)")
    ax.set_title(title)
    ax.set_ylim(0, tel["Speed"].max() * 1.05)
    ax.legend(loc="lower right")
    fig.tight_layout()
    fig.savefig(f"speed_brake_{tag}.png", dpi=150)
    print(f"\nSaved braking_{tag}.csv and speed_brake_{tag}.png")


if __name__ == "__main__":
    main()
