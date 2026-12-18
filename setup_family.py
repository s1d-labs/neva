"""Put this family's projects in the pool and register its health checks. Run by the Setup workflow (GitHub Actions: the hub
trusts this repo, s1d-labs/<family>, through its OIDC token). Safe to run again: queue items that exist are kept.
NEVA_HOUSES=hpvs,bla limits the run to those houses (a pilot)."""
import os

from scrape_hub_client import register_project, seed_queue, set_pool, set_probes

from family import FAMILY, PROBES, PROJECTS

only = {h for h in os.environ.get("NEVA_HOUSES", "").replace(",", " ").split()}
projects = [p for p in PROJECTS if not only or p["target"].split(".")[0] in only]
probes = [x for x in PROBES if any(x["name"] == p["probe"] for p in projects)] if only else PROBES
print("health checks:", set_probes(FAMILY, probes))
for p in projects:
    register_project(p["name"], title=p["title"], unit_label=p["unit_label"], record_label=p["record_label"],
                     expected_units=len(p["items"]), expected_records=0)
    # rule 4 of the lab: a new site starts with 2 workers and 2 s between requests
    set_pool(p["name"], FAMILY, p["task"], target=p["target"], env=p["env"], probe=p["probe"], max_workers=p.get("max_workers", 2), pool=p.get("pool", True), threads=1, delay_ms=2000)
    print(p["name"], "queue:", seed_queue(p["name"], p["items"]))
