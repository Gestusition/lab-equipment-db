"""Validate the offline explorer against the project's reproducible fixtures."""
import json
from pathlib import Path

html = Path("output/diagrams.html").read_text(encoding="utf8")
raw = html.split('<script id="snapshot" type="application/json">', 1)[1].split("</script>", 1)[0]
tables = {t["schema"] + "." + t["name"]: t for t in json.loads(raw)}
assert all(len(r) == len(t["columns"]) for t in tables.values() for r in t["data"])
assert all(k in tables for k in ("booking.reservation", "audit.change_log", "test.result"))
hazards = tables["inventory.hazardous_equipment"]
assert hazards["columns"][0]["name"] == "equipment_id"
assert [row[0] for row in hazards["data"]] == ["4", "6", "10", "11"]
assert sum(len(t["data"]) for t in tables.values() if t["kind"] == "partition") == len(tables["audit.change_log"]["data"])
assert "FINAL_REPORT.pdf" in html and "Git history" in html
for source in ("FINAL_REPORT.tex", "230303054_POLATKAN_EER_v2.tex"):
    assert f'../docs/{source}' in html and (Path("docs") / source).is_file()
print("Verified", len(tables), "relations in the HTML snapshot.")
