"""Zapracuje schválené korekcie priamo do verejných dát mapy (data/jednotky.geojson) a znova vygeneruje
data/units.js, data/jednotky.csv a verzie súborov v HTML (?v=...).

Použije sa vtedy, keď nie sú k dispozícii zdrojové súbory aplikácie (data/seed) pre tools/build_public_data.py.
Súbor korekcií má rovnaké stĺpce ako manual_overrides_*.csv aplikácie (dataset, match_field, match_value,
latitude, longitude, address, category, locationPrecision, locationConfidence, …, add_flags, remove_flags,
source, web, public_note, note). Do verejnej mapy ide iba: poloha, adresa, presnosť, dôvera, príznaky,
verejná poznámka (public_note), web zboru a zdroje bez mien (manual:<dátum>, report:<dátum>).
Stĺpec note je interný a do mapy nejde. Viac zdrojov v stĺpci source oddeľte bodkočiarkou.

Je idempotentný: jednotku, ktorá už má všetky zdroje korekcie, preskočí.
Použitie: python3 -I tools/apply_public_overrides.py <korekcie.csv> [priečinok webu]
"""
import csv
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

OVR = Path(sys.argv[1])
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[1]
GEO = OUT / "data" / "jednotky.geojson"
APPROX = {"municipality-centroid", "approximate", "unknown"}
AUTO_NOTES = ("údaj opravený správcom mapy", "údaj doplnený podľa pripomienky návštevníka")


def public_source(s: str) -> str:
    if s.startswith("manual:"):
        d = re.search(r"\d{4}-\d{2}-\d{2}", s)
        return "manual:" + (d.group(0) if d else "")
    return s


def need(prec: str, address: str) -> list[str]:
    n = []
    if prec in APPROX:
        n.append("poloha")
    elif prec == "exact-unverified":
        n.append("overenie")
    if not address:
        n.append("adresa")
    return n


fc = json.loads(GEO.read_text(encoding="utf-8"))
by_id = {f["properties"]["id"]: f for f in fc["features"]}
changed = 0
for o in csv.DictReader(open(OVR, encoding="utf-8")):
    if o["match_field"] != "id" or o["match_value"] not in by_id:
        print(f"!! {o['match_value']}: nenájdené (match_field musí byť id), preskočené")
        continue
    f = by_id[o["match_value"]]
    p = f["properties"]
    new_sources = [public_source(s) for s in o["source"].split(";") if s.strip()]
    if new_sources and all(s in p["sources"] for s in new_sources):
        print(f"{p['id']}: už zapracované, preskočené")
        continue
    if o["latitude"] and o["longitude"]:
        f["geometry"]["coordinates"] = [round(float(o["longitude"]), 6), round(float(o["latitude"]), 6)]
    if o["address"]:
        p["address"] = o["address"]
    if o["locationPrecision"]:
        p["prec"] = o["locationPrecision"]
    if o["locationConfidence"]:
        p["conf"] = o["locationConfidence"]
    p["approx"] = p["prec"] in APPROX
    flags = [x for x in p["flags"] if x not in o["remove_flags"].split(";")]
    flags += ["CORRECTED_BY_MAINTAINER" if x.startswith("USER_") else x for x in o["add_flags"].split(";") if x]
    if not p["approx"]:
        flags = [x for x in flags if x != "LOCATION_IS_MUNICIPALITY_CENTROID"]
    p["flags"] = list(dict.fromkeys(flags))
    # zdroje: stred obce už nie je zdrojom polohy, ak má jednotka bod budovy
    srcs = [s for s in p["sources"] if p["approx"] or not (s.startswith("osm-place:") or s == "nominatim:municipality")]
    p["sources"] = list(dict.fromkeys(srcs + new_sources))
    if o.get("web"):
        p["web"] = o["web"].split()[0]
    # poznámky: bez zastaraného textu o strede obce, s verejnou poznámkou a jednou automatickou vetou na konci
    parts = [x.strip() for x in p["notes"].split(";") if x.strip() and x.strip() not in AUTO_NOTES]
    if not p["approx"]:
        parts = [x for x in parts if not re.search(r"stred obce|nenájdené", x)]
    if o.get("public_note"):
        parts.append(o["public_note"])
    if any(s.startswith("manual:") for s in p["sources"]):
        parts.append(AUTO_NOTES[0])
    elif any(s.startswith("report:") for s in p["sources"]):
        parts.append(AUTO_NOTES[1])
    p["notes"] = "; ".join(dict.fromkeys(parts))
    p["need"] = need(p["prec"], p["address"])
    changed += 1
    print(f"{p['id']}: zapracované ({p['prec']}, {p['address'] or 'bez adresy'})")

if not changed:
    print("Nič nové na zapracovanie.")
    sys.exit(0)

today = date.today().isoformat()
old = fc["metadata"].get("version", "")
n = int(old.split(".")[-1]) + 1 if old.startswith(today + ".") else 1
fc["metadata"]["generated"] = today
fc["metadata"]["version"] = f"{today}.{n}"
features = fc["features"]

GEO.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
(OUT / "data" / "units.js").write_text(
    "/* Vygenerované nástrojom tools/build_public_data.py – needitovať ručne. Licencia dát: ODbL 1.0. */\nwindow.FIRE_DATA = "
    + json.dumps(fc, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
cols = ["id", "name", "kind", "cat", "municipality", "district", "region", "address", "latitude", "longitude", "prec", "conf", "need", "notes", "web", "sources"]
with open(OUT / "data" / "jednotky.csv", "w", encoding="utf-8-sig", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(cols)
    for f in features:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        w.writerow([p["id"], p["name"], p["kind"], p["cat"], p["municipality"], p["district"], p["region"], p["address"], lat, lon,
                    p["prec"], p["conf"], ";".join(p["need"]), p["notes"], p.get("web", ""), ";".join(p["sources"])])

stamp = datetime.now().strftime("%Y%m%d%H%M")
ASSET = re.compile(r'((?:src|href)=")((?:vendor/[^"?]+|data/units\.js|app\.js|styles\.css|config\.js))(\?v=[^"]*)?(")')
for page in ["index.html", "o-mape.html"]:
    fp = OUT / page
    if fp.exists():
        fp.write_text(ASSET.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={stamp}{m.group(4)}", fp.read_text(encoding="utf-8")), encoding="utf-8")
print(f"verzia dát {fc['metadata']['version']}, zmenených jednotiek: {changed}, verzia súborov v HTML: {stamp}")
