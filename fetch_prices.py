"""Checks SLC -> HNL round-trip fares for each date combo and appends to data/prices.json."""
import json, os, sys, urllib.request, urllib.error
from urllib.parse import urlparse
from datetime import date, datetime, timezone

ORIGIN, DEST, ADULTS = "SLC", "HNL", 5
DEPARTS = ["2027-04-02", "2027-04-03"]
RETURNS = ["2027-04-09", "2027-04-10"]
EVENING_HOUR = 19      # Apr 2 departures must leave at or after 7pm local
CALL_CAP = 950         # stay under the 1,000 free requests
DATA = "data/prices.json"
URL = "https://ignav.com/api/fares/round-trip"
BOOK_URL = "https://ignav.com/api/fares/booking-links"


def search(key, dep, ret):
    body = json.dumps({"origin": ORIGIN, "destination": DEST, "departure_date": dep,
                       "return_date": ret, "adults": ADULTS}).encode()
    return post(URL, key, body)


def post(url, key, body):
    req = urllib.request.Request(url, body, method="POST", headers={
        "X-Api-Key": key, "Content-Type": "application/json", "User-Agent": "fare-watch/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def booking_options(key, ignav_id):
    resp = post(BOOK_URL, key, json.dumps({"ignav_id": ignav_id}).encode())
    options = []
    for opt in resp.get("booking_options", []):
        links = [{"label": urlparse(l["url"]).netloc.removeprefix("www."), "url": l["url"]}
                 for l in opt.get("links", []) if l.get("url")]
        if links:
            options.append(links)
    return options


def summarize(it):
    out, back = it["outbound"], it["inbound"]
    return {"price": it["price"]["amount"], "currency": it["price"].get("currency", "USD"),
            "carrier": out["carrier"],
            "out_stops": len(out["segments"]) - 1, "ret_stops": len(back["segments"]) - 1,
            "out_depart": out["segments"][0]["departure_time_local"],
            "ret_depart": back["segments"][0]["departure_time_local"],
            "ret_arrive": back["segments"][-1]["arrival_time_local"],
            "id": it["ignav_id"]}


def main():
    key = os.environ.get("IGNAV_API_KEY")
    if not key:
        sys.exit("Set IGNAV_API_KEY")
    if date.today() > date.fromisoformat(DEPARTS[0]):
        print("Trip dates have passed; nothing to do.")
        return
    data = json.load(open(DATA))
    results, ok = [], 0
    for dep in DEPARTS:
        for ret in RETURNS:
            if data["calls_used"] >= CALL_CAP:
                print("Call cap reached; stopping.")
                break
            try:
                resp = search(key, dep, ret)
                data["calls_used"] += 1
                ok += 1
            except (urllib.error.URLError, ValueError) as e:
                print(f"{dep} -> {ret} failed: {e}")
                continue
            trips = [summarize(i) for i in resp.get("itineraries", [])]
            if dep == DEPARTS[0]:
                trips = [t for t in trips if int(t["out_depart"][11:13]) >= EVENING_HOUR]
            trips.sort(key=lambda t: t["price"])
            direct = [t for t in trips if t["out_stops"] == 0 and t["ret_stops"] == 0]
            results.append({"dep": dep, "ret": ret,
                            "cheapest": trips[0] if trips else None,
                            "direct": direct[0] if direct else None})
    # Booking links cost one request each, so fetch them for the best fare only.
    found = [r for r in results if r["cheapest"]]
    if found and data["calls_used"] < CALL_CAP:
        best = min(found, key=lambda r: r["cheapest"]["price"])
        try:
            best["cheapest"]["book"] = booking_options(key, best["cheapest"]["id"])
            data["calls_used"] += 1
        except (urllib.error.URLError, ValueError) as e:
            print(f"booking links failed: {e}")
    if ok:
        data["runs"].append({"t": datetime.now(timezone.utc).isoformat(timespec="minutes"),
                             "results": results})
        json.dump(data, open(DATA, "w"), indent=1)
    else:
        sys.exit("No successful searches")


main()
