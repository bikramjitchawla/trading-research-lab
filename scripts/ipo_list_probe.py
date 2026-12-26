"""One-off: run the real fetch and print shapes and checks only."""
from datetime import datetime, timezone
import os
from urllib.error import HTTPError
from urllib.parse import urlsplit
import fetch_ipos as f

key = os.environ.get("IPOALERTS_KEY", "").strip()
print("key present:", bool(key))
if not key:
    raise SystemExit(0)
raw, metas = [], []


def get(url, k=None):
    reply = f._get(url, k)
    metas.append(reply.get("meta"))
    raw.extend(reply.get("ipos") or [])
    return reply


try:
    data = f.fetch(key, datetime.now(timezone.utc), get)
except HTTPError as e:
    raise SystemExit(f"HTTP {e.code}")
except Exception as e:
    print("failed:", type(e).__name__, "| meta keys:", [sorted(m) if m else m for m in metas])
    raise SystemExit(0)
print("requests:", len(metas), "| totalPages:", metas[0].get("totalPages"), "| count:", metas[0].get("count"), "| kept:", len(data["ipos"]), "| complete:", data["complete"])
for n, item in enumerate(raw, 1):
    print(f"\nitem {n}: type={item.get('type')} status={item.get('status')} fields={ {k: type(v).__name__ for k, v in item.items()} }")
    try:
        out = f.clean(item)
    except Exception as e:
        print("  skipped:", type(e).__name__, e)
        continue
    if out:
        cost = int(out["lot"]) * float(out["price"])
        print("  board:", out["board"], "| one lot costs 10k-15k:", 10_000 <= cost <= 15_000, "| over 1 lakh:", cost > 100_000,
              "| matches minAmount:", [m for m in (1, 2) if item.get("minAmount") and abs(cost * m - item["minAmount"]) < 1],
              "| empty:", [k for k, v in out.items() if not v], "| strengths/risks:", len(out["strengths"]), len(out["risks"]),
              "| document host:", urlsplit(item.get("prospectusUrl") or "").netloc, "| closes >= today:", out in data["ipos"])
