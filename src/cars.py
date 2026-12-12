"""The model cars in cars.json: which plate templates and which blank each one uses."""
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=None)
def cars():
    """{car id: car} in file order, without the "_note"."""
    data = json.loads((ROOT / "cars.json").read_text())
    return {k: v for k, v in data.items() if not k.startswith("_")}


def car_of(template):
    """Id of the car a template belongs to."""
    for cid, car in cars().items():
        if template in car["templates"]:
            return cid
    raise KeyError(f"template {template!r} is not listed under any car in cars.json")


@lru_cache(maxsize=None)
def blank_for(template):
    """The blank (blanks/*.json) that plates of this template are printed on."""
    return json.loads((ROOT / cars()[car_of(template)]["blank"]).read_text())
