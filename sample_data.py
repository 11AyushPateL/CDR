"""
Sample CDR + cell-tower data generator.

Produces a realistic, forensic-style dataset:
  - Several "subject" devices that move between cell towers over 30 days.
  - Incoming / Outgoing / Missed calls with status, duration, cost.
  - Caller-side and receiver-side tower IDs.
  - A tower master table with latitude / longitude.

This module is intentionally dependency-light (pandas + numpy only) so it can
also be imported by helper scripts to regenerate the bundled CSV samples.
"""

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

TOWERS = [
    # Tower_ID, Tower_Name,          Lat,      Lon,       City,          Region
    ("TWR001", "Times Square",        40.7580, -73.9855, "New York",      "NY"),
    ("TWR002", "Central Park",        40.7812, -73.9665, "New York",      "NY"),
    ("TWR003", "Brooklyn Bridge",     40.7061, -73.9969, "Brooklyn",      "NY"),
    ("TWR004", "JFK Airport",         40.6413, -73.7781, "Queens",        "NY"),
    ("TWR005", "Harlem",              40.8116, -73.9465, "New York",      "NY"),
    ("TWR006", "Queens Center",       40.7282, -73.7949, "Queens",        "NY"),
    ("TWR007", "Staten Island",       40.5795, -74.1502, "Staten Island", "NY"),
    ("TWR008", "Yankee Stadium",      40.8296, -73.9262, "Bronx",         "NY"),
    ("TWR009", "Lower Manhattan",     40.7128, -74.0060, "New York",      "NY"),
    ("TWR010", "LaGuardia Airport",   40.7769, -73.8740, "Queens",        "NY"),
    ("TWR011", "Newark Downtown",     40.7357, -74.1724, "Newark",        "NJ"),
    ("TWR012", "Jersey City",         40.7178, -74.0431, "Jersey City",   "NJ"),
]

# Subject devices under investigation: (number, IMSI, IMEI)
DEVICES = [
    ("+15550001001", "310150123456789", "356938035643809"),
    ("+15550001002", "310150123456790", "356938035643810"),
    ("+15550001003", "310150123456791", "356938035643811"),
]

CONTACTS = [f"+15550002{i:03d}" for i in range(1, 13)] + [
    f"+15550003{i:03d}" for i in range(1, 6)
]

CDR_COLUMNS = [
    "Call_ID",
    "Timestamp",
    "Date",
    "Time",
    "Device_Number",
    "Caller_Number",
    "Receiver_Number",
    "Call_Type",
    "Duration_Seconds",
    "Call_Status",
    "Tower_ID",
    "Caller_Tower_ID",
    "Receiver_Tower_ID",
    "Location",
    "Cost_USD",
    "IMSI",
    "IMEI",
]

TOWER_COLUMNS = [
    "Tower_ID",
    "Tower_Name",
    "Latitude",
    "Longitude",
    "City",
    "Region",
]


def tower_table() -> pd.DataFrame:
    """Return the tower master table."""
    return pd.DataFrame(TOWERS, columns=TOWER_COLUMNS)


def generate_sample_data(seed: int = 7, days: int = 30, records_per_device: int = 420):
    """Generate a (cdr_df, tower_df) tuple of sample forensic data."""
    rng = np.random.default_rng(seed)
    towers = tower_table()

    tower_ids = towers["Tower_ID"].tolist()
    tower_city = dict(zip(towers["Tower_ID"], towers["City"]))

    end = datetime.now().replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=days)

    rows = []
    for device, imsi, imei in DEVICES:
        n = records_per_device

        # Timeline of events (sorted, in minutes from start).
        offsets = np.sort(rng.uniform(0, days * 24 * 60, n))

        # Random-walk the device between towers. It tends to stay put and
        # occasionally relocates, which makes the movement path meaningful.
        cur = int(rng.integers(0, len(tower_ids)))
        tower_idx = []
        for i in range(n):
            if i > 0:
                gap_min = offsets[i] - offsets[i - 1]
                if gap_min > 8 * 60 or rng.random() < 0.06:
                    choices = [j for j in range(len(tower_ids)) if j != cur]
                    cur = int(rng.choice(choices))
            tower_idx.append(cur)

        for i in range(n):
            ts = start + timedelta(minutes=float(offsets[i]))
            tower = tower_ids[tower_idx[i]]

            direction = rng.choice(
                ["Outgoing", "Incoming", "Missed"], p=[0.50, 0.40, 0.10]
            )
            if direction == "Outgoing":
                caller, receiver = device, str(rng.choice(CONTACTS))
            else:
                caller, receiver = str(rng.choice(CONTACTS)), device

            status = rng.choice(
                ["Connected", "No Answer", "Busy", "Failed"],
                p=[0.75, 0.10, 0.08, 0.07],
            )
            if direction == "Missed":
                status = "No Answer"

            if status == "Connected" and direction != "Missed":
                duration = int(rng.integers(5, 1800))
            else:
                duration = 0

            rate = float(rng.uniform(0.01, 0.05))
            cost = round(duration / 60.0 * rate, 2) if duration else 0.0

            other_tower = str(rng.choice(tower_ids))
            if direction == "Outgoing":
                caller_tower, receiver_tower = tower, other_tower
            else:
                caller_tower, receiver_tower = other_tower, tower

            rows.append(
                {
                    "Timestamp": ts,
                    "Device_Number": device,
                    "Caller_Number": caller,
                    "Receiver_Number": receiver,
                    "Call_Type": direction,
                    "Duration_Seconds": duration,
                    "Call_Status": status,
                    "Tower_ID": tower,
                    "Caller_Tower_ID": caller_tower,
                    "Receiver_Tower_ID": receiver_tower,
                    "Location": tower_city[tower],
                    "Cost_USD": cost,
                    "IMSI": imsi,
                    "IMEI": imei,
                }
            )

    cdr = pd.DataFrame(rows).sort_values("Timestamp").reset_index(drop=True)

    cdr.insert(0, "Call_ID", [f"CDR{i:07d}" for i in range(1, len(cdr) + 1)])
    cdr["Date"] = cdr["Timestamp"].dt.strftime("%Y-%m-%d")
    cdr["Time"] = cdr["Timestamp"].dt.strftime("%H:%M:%S")
    cdr["Timestamp"] = cdr["Timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")

    cdr = cdr[CDR_COLUMNS]
    return cdr, towers


if __name__ == "__main__":
    cdr, towers = generate_sample_data()
    cdr.to_csv("sample_cdr_data.csv", index=False)
    towers.to_csv("sample_tower_data.csv", index=False)
    print(f"Wrote sample_cdr_data.csv ({len(cdr)} rows)")
    print(f"Wrote sample_tower_data.csv ({len(towers)} rows)")
