"""Static web site with every plate for every car, for GitHub Pages: html/

  python src/build_site.py   -> html/index.html            common landing page: one card per car (cars.json)
                                html/<car>/index.html      the picker for that car's plates
                                html/<car>/data.js         its plate list (from output/states/*/plates.json)
                                html/<car>/plates/<template>/<file>.svg     one vector preview per plate
                                html/<car>/stl/blank.gz, html/<car>/stl/<template>/<file>.gz   STL pieces
                                html/img/, html/fonts/     shared pictures and heading font
                                html/browse.html           old link: forwards to doppler/

Page sources are in web/: home.html and browse.html (the picker), with {{KEY}} placeholders filled from
cars.json here.

Every plate STL from build_states.py is the car's blank followed by the plate's raised text. The
site keeps each car's blank once and only the text part per plate, gzipped; the page joins them
back into the exact same binary STL when you click Download STL.

Run it after src/build_states.py (it reads plates.json) and src/lineup.py / src/sticker_bomb.py
(it copies their pictures). The workflow in .github/workflows/pages.yml publishes html/.
"""
import gzip
import hashlib
import html
import json
import shutil
import struct
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plate_engine import ROOT, load_template  # noqa: E402
from build_states import plate_svg  # noqa: E402
from cars import cars  # noqa: E402

SITE = ROOT / "html"
WEB = ROOT / "web"
BASE_URL = "https://martincollar.github.io/car-reg-plates/"
SERIES = {"vanity": "Vanity", "random": "Random", "commercial": "Commercial", "rental": "Rental"}  # cars.json "series_names" renames them
HIDDEN_SERIES = {"sample"}  # the templates' own example plates are in the downloads, not on the site
SHOWN_AS = {"custom": "vanity"}  # personal plates are listed with the vanity ones on the page
PICTURES = {  # output/previews/<src> -> html/img/<dst>, longest side
    "all-states.jpg": ("all-states.jpg", 2000),
    "sticker-bomb-facebook.jpg": ("sticker-bomb.jpg", 2600),
    "sticker-bomb-printables-3x4.jpg": ("sticker-bomb-3x4.jpg", 1800),
    "sakura-240-sticker-bomb-facebook.jpg": ("sakura-240-sticker-bomb.jpg", 2600),
    "sakura-240-sticker-bomb-printables-3x4.jpg": ("sakura-240-sticker-bomb-3x4.jpg", 1800),
}


def stl_triangles(path):
    """Raw 50-byte triangle records of a binary STL."""
    b = path.read_bytes()
    n = struct.unpack_from("<I", b, 80)[0]
    if len(b) != 84 + 50 * n:
        raise ValueError(f"{path} is not a binary STL")
    return b[84:]


def write_gz(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", compresslevel=9, mtime=0) as gz:
        gz.write(data)


def split_stls(out_dir, name, plates, blank_tris, blank):
    """Write the text part of each plate's STL to <out_dir>/<name>/<file>.gz; return the blank part.

    Plates without an STL (build_states.py --skip-stl) get no download.
    """
    out = out_dir / name
    if out.exists():
        shutil.rmtree(out)
    have = set()
    for p in plates:
        src = ROOT / "output" / "states" / name / "stl" / f"{p['file']}.stl"
        if not src.exists():
            continue
        tris = stl_triangles(src)
        head, text = tris[:50 * blank_tris], tris[50 * blank_tris:]
        if blank is None:
            blank = head
        elif head != blank:
            raise ValueError(f"{src}: does not start with the shared blank")
        write_gz(out / f"{p['file']}.gz", text)
        have.add(p["file"])
    return blank, have


def copy_pictures():
    dst_dir = SITE / "img"
    dst_dir.mkdir(parents=True, exist_ok=True)
    for src, (dst, side) in PICTURES.items():
        img = Image.open(ROOT / "output" / "previews" / src).convert("RGB")
        img.thumbnail((side, side), Image.LANCZOS)
        img.save(dst_dir / dst, quality=85, optimize=True, progressive=True)


def copy_font():
    (SITE / "fonts").mkdir(parents=True, exist_ok=True)
    for f in ("Saira-SemiBold.ttf", "OFL-Saira.txt"):
        shutil.copy2(ROOT / "fonts" / f, SITE / "fonts" / f)


def fill(template, values):
    """Replace {{KEY}} in a web/ page; values are HTML-escaped unless the key ends in _HTML or _JSON."""
    out = (WEB / template).read_text()
    for k, v in values.items():
        out = out.replace("{{" + k + "}}", v if k.endswith(("_HTML", "_JSON")) else html.escape(str(v)))
    if "{{" in out:
        raise ValueError(f"{template}: unfilled placeholder near {out[out.index('{{'):][:40]!r}")
    return out


def printables_button(car, cls, label="Download on Printables"):
    if not car["printables"]:
        return f'<span class="{cls} soon" title="The Printables listing for this car is on its way">Printables listing coming soon</span>'
    return (f'<a class="{cls}" href="{html.escape(car["printables"])}" target="_blank" rel="noopener">'
            f'{label} <span class="arrow" aria-hidden="true">↗</span></a>')


def split_regions(tpl, region, plates):
    """One picker entry per value of the template's "region_by" text (Japan: per office), in "regions" order.

    The entries keep the template's folder ("dir") for their SVG and STL files.
    """
    if "region_by" not in tpl:
        return [region]
    key, names = tpl["region_by"], tpl["regions"]
    default = next(e.get("text", "") for e in tpl["elements"] if e.get("id") == key)
    by_value = {}
    for shown, p in zip(region["plates"], plates):
        by_value.setdefault(p.get("text", {}).get(key, default), []).append(shown)
    missing = set(by_value) - set(names)
    if missing:
        raise ValueError(f"{region['id']}: no \"regions\" name for {sorted(missing)}")
    group = tpl.get("region_group", region["id"])   # japan-commercial plates join the japan cities
    if group != region["id"]:  # their own folder and colours go on each plate
        for ps in by_value.values():
            for p in ps:
                p |= {"dir": region["id"], "colors": region["colors"]}
    return [region | {"id": f"{group}-{tpl['romaji'].get(v, v)}", "dir": region["id"], "name": names[v],
                      "plates": by_value[v]} for v in names if v in by_value]


def merge_regions(regions):
    """Join entries with the same id (one city from several templates), keeping the first one's facts."""
    out = {}
    for r in regions:
        if r["id"] in out:
            out[r["id"]]["plates"] += r["plates"]
        else:
            out[r["id"]] = r
    return list(out.values())


def build_car(cid, car):
    out = SITE / cid
    regions, blank, n_stl = [], None, 0
    blank_json = json.loads((ROOT / car["blank"]).read_text())
    blank_tris = struct.unpack_from("<I", (ROOT / blank_json["stl"]).read_bytes(), 80)[0]
    for name in car["templates"]:
        d = ROOT / "output" / "states" / name
        if not (d / "plates.json").exists():
            print(f"  {name}: no output/states/{name}/plates.json, skipped (run build_states.py)")
            continue
        tpl = load_template(name)
        plates = [p for p in json.loads((d / "plates.json").read_text()) if p["series"] not in HIDDEN_SERIES]
        svg_dir = out / "plates" / name
        if svg_dir.exists():
            shutil.rmtree(svg_dir)
        svg_dir.mkdir(parents=True)
        for p in plates:
            (svg_dir / f"{p['file']}.svg").write_text(plate_svg(name, tpl, p))
        blank, have = split_stls(out / "stl", name, plates, blank_tris, blank)
        n_stl += len(have)
        region = {
            "id": name,
            "name": tpl["state"],
            "year": tpl["year"],
            "colors": tpl["colors"],
            "format": tpl["serial_format"],
            "photo": tpl.get("photo"),
            "plates": [{k: p[k] for k in ("series", "serial", "file", "county", "label", "note") if k in p}
                       | {"series": SHOWN_AS.get(p["series"], p["series"])}
                       | ({"stl": 1} if p["file"] in have else {}) for p in plates],
        }
        regions += split_regions(tpl, region, plates)
        print(f"  {name}: {len(plates)} plates, {len(have)} STLs")
    regions = merge_regions(regions)
    used = {p["series"] for r in regions for p in r["plates"]}
    names = SERIES | car.get("series_names", {})
    data = {"series": {k: v for k, v in names.items() if k in used}, "states": regions}
    data_js = "window.PLATES = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    (out / "data.js").write_text(data_js)
    if blank is not None:
        write_gz(out / "stl" / "blank.gz", blank)

    n_plates = sum(len(r["plates"]) for r in regions)
    years = sorted({r["year"] for r in regions})
    values = {
        "DATA_VERSION": hashlib.sha1(data_js.encode()).hexdigest()[:10],  # browsers reload data.js when the plates change
        "ID": cid, "NAME": car["name"], "SHORT": car["short"], "REAL_CAR": car["real_car"], "ERA": car["era"],
        "HEADLINE": car["headline"], "HEADLINE_TAIL": car["headline"].removeprefix(car["era"]).strip(), "TAGLINE": car["tagline"], "ABOUT": car["about"], "PRODUCT": car["product"],
        "PRINTABLES": car["printables"] or "", "REGION_LABEL": car["region_label"], "ACCENT": car["accent"],
        "HERO": "../" + car["hero"], "HERO_TALL": "../" + car["hero_tall"], "OG_IMAGE": BASE_URL + car["hero"],
        "COUNTS": f"{len(regions)} design{'s' * (len(regions) != 1)} · {n_plates:,} plates",
        "YEARS": years[0] if len(years) == 1 else f"{years[0]}–{years[-1]}",
        "PRINTABLES_BTN_HTML": printables_button(car, "btn secondary"),
        "PRINTABLES_SLIM_HTML": printables_button(car, "btn slim"),
        "CAR_JSON": json.dumps({"id": cid, "printables": car["printables"], "region_label": car["region_label"],
                                "all_image": "../" + car["all_image"]}, ensure_ascii=False),
    }
    browse = fill("browse.html", values)
    if not car["printables"]:  # no listing yet: no "like on Printables" dialog
        browse = browse[:browse.index('<dialog class="like"')] + browse[browse.index("</dialog>") + len("</dialog>"):]
    (out / "index.html").write_text(browse)
    (out / "browse.html").unlink(missing_ok=True)
    print(f"{cid}: {len(regions)} designs, {n_plates} plates, {n_stl} STLs")
    return {"id": cid, "car": car, "regions": len(regions), "plates": n_plates, "years": values["YEARS"]}


def car_card(c):
    car = c["car"]
    links = [f'<a class="btn primary" href="{c["id"]}/">See the plates <span class="arrow" aria-hidden="true">→</span></a>',
             printables_button(car, "btn secondary", "Printables")]
    return f'''<article class="car" style="--car-accent:{html.escape(car["accent"])}">
      <a class="pic" href="{c["id"]}/" tabindex="-1" aria-hidden="true"><img src="{html.escape(car["hero"])}" alt="" loading="lazy" decoding="async" width="1300" height="680"></a>
      <div class="body">
        <p class="era">{html.escape(car["era"])} · {html.escape(car["real_car"])}</p>
        <h2><a href="{c["id"]}/">{html.escape(car["short"])}</a></h2>
        <p class="what">{html.escape(car["headline"])}. {html.escape(car["tagline"])}</p>
        <p class="n">{c["regions"]} design{"s" * (c["regions"] != 1)} · {c["plates"]:,} plates</p>
        <div class="links">{"".join(links)}</div>
      </div>
    </article>'''


def main():
    built = [build_car(cid, car) for cid, car in cars().items()]
    total = sum(c["plates"] for c in built)
    (SITE / "index.html").write_text(fill("home.html", {
        "CARS_HTML": "\n    ".join(car_card(c) for c in built),
        "COUNTS": f"{len(built)} model cars · {total:,} plates",
        "OG_IMAGE": BASE_URL + cars()["doppler"]["hero"],
        "BG_HTML": "".join(f'<div style="background-image:url({html.escape(c["car"]["hero_tall"])})"></div>' for c in built),
    }))
    (SITE / "browse.html").write_text(
        '<!DOCTYPE html><meta charset="utf-8"><title>Moved</title>'
        '<script>location.replace("doppler/" + location.hash)</script>'
        '<a href="doppler/">The plates moved here</a>\n')
    for old in ("data.js", "plates", "stl"):  # the single-car layout, before html/<car>/
        p = SITE / old
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
    copy_pictures()
    copy_font()
    print(f"wrote {SITE.relative_to(ROOT)}/: {len(built)} cars, {total} plates")


if __name__ == "__main__":
    main()
