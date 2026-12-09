"""Generate a synthetic, RentCast-shaped sample of SF rentals for offline dev and tests.

These are NOT real listings: addresses, prices and coordinates are randomized around
real SF streets so the pipeline and map have realistic-looking data without an API key.

    uv run python scripts/gen_rentcast_sample.py
"""

import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "rentcast_sf_sample.json"

SPOTS = [  # street, zip, lat, lng
    ("Valencia St", "94110", 37.7600, -122.4214), ("24th St", "94110", 37.7527, -122.4155),
    ("Hayes St", "94117", 37.7742, -122.4370), ("Fell St", "94102", 37.7760, -122.4250),
    ("Hyde St", "94109", 37.7942, -122.4170), ("Polk St", "94109", 37.7920, -122.4210),
    ("Judah St", "94122", 37.7616, -122.4750), ("Irving St", "94122", 37.7640, -122.4680),
    ("Clement St", "94118", 37.7830, -122.4640), ("Balboa St", "94121", 37.7760, -122.4950),
    ("Chestnut St", "94123", 37.8005, -122.4360), ("Union St", "94123", 37.7980, -122.4300),
    ("Castro St", "94114", 37.7610, -122.4350), ("Church St", "94114", 37.7540, -122.4280),
    ("Fillmore St", "94115", 37.7880, -122.4335), ("Divisadero St", "94115", 37.7800, -122.4380),
    ("Haight St", "94117", 37.7700, -122.4470), ("Columbus Ave", "94133", 37.8000, -122.4100),
    ("Folsom St", "94103", 37.7730, -122.4140), ("Brannan St", "94107", 37.7740, -122.3990),
    ("18th St", "94107", 37.7620, -122.3990), ("Mission Bay Blvd", "94158", 37.7700, -122.3920),
    ("Taraval St", "94116", 37.7430, -122.4870), ("West Portal Ave", "94127", 37.7400, -122.4660),
    ("Diamond St", "94131", 37.7330, -122.4340), ("Mission St", "94112", 37.7240, -122.4350),
    ("3rd St", "94124", 37.7320, -122.3910), ("Bush St", "94108", 37.7900, -122.4100),
]
BASE_RENT = {0: 2500, 1: 3200, 2: 4300, 3: 5600, 4: 7200}
BASE_SQFT = {0: 450, 1: 650, 2: 1000, 3: 1400, 4: 1900}


def main() -> None:
    rng = random.Random(7)
    rows = []
    for street, zip_code, lat, lng in SPOTS:
        for _ in range(2):
            beds = rng.choice([0, 1, 1, 2, 2, 3, 4])
            baths = 1 if beds <= 1 else rng.choice([1, 1.5, 2, 2.5])
            if beds < 3:
                ptype = rng.choice(["Apartment"] * 5 + ["Condo"] * 2 + ["Single Family", "Townhouse"])
            else:
                ptype = rng.choice(["Single Family", "Multi-Family", "Townhouse", "Apartment"])
            line1 = f"{rng.randint(100, 3900)} {street}"
            line2 = f"Apt {rng.randint(1, 12)}{rng.choice('ABCD')}" if ptype in ("Apartment", "Condo") else None
            full = f"{line1}{', ' + line2 if line2 else ''}, San Francisco, CA {zip_code}"
            listed = f"2026-{rng.choice(['11', '12'])}-{rng.randint(1, 28):02d}T00:00:00.000Z"
            listed = min(listed, "2026-12-05T00:00:00.000Z")
            rows.append({
                "id": full.replace(",", "").replace(" ", "-"),
                "formattedAddress": full,
                "addressLine1": line1,
                "addressLine2": line2,
                "city": "San Francisco",
                "state": "CA",
                "zipCode": zip_code,
                "county": "San Francisco",
                "latitude": round(lat + rng.uniform(-0.004, 0.004), 5),
                "longitude": round(lng + rng.uniform(-0.004, 0.004), 5),
                "propertyType": ptype,
                "bedrooms": beds,
                "bathrooms": baths,
                "squareFootage": BASE_SQFT[beds] + rng.randint(-120, 200),
                "yearBuilt": rng.randint(1900, 2020),
                "status": "Active",
                "price": int(BASE_RENT[beds] * rng.uniform(0.75, 1.3) / 25) * 25,
                "listingType": "Standard",
                "listedDate": listed,
                "removedDate": None,
                "createdDate": listed,
                "lastSeenDate": "2026-12-08T03:00:00.000Z",
                "daysOnMarket": rng.randint(1, 40),
            })

    # Messy rows that cleaning should reject.
    rows.append({**rows[0], "id": "bad-price-placeholder", "price": 1})
    rows.append({**rows[1], "id": "bad-missing-price", "price": None})
    rows.append({**rows[2], "id": None})

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=1))
    print(f"Wrote {len(rows)} rows to {OUT}")


if __name__ == "__main__":
    main()
