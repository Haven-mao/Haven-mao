"""Render GitHub’s public contribution calendar as an isometric city.

Projection adapted from lowlighter/metrics' isocalendar plugin (MIT).
See licenses/lowlighter-metrics.txt.
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
from random import Random
import re
from urllib.request import Request, urlopen


class ContributionParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.cells: dict[str, dict] = {}
        self.tooltips: dict[str, str] = {}
        self.tooltip_id: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("data-date") and values.get("data-level") is not None:
            identifier = values.get("id")
            if not identifier:
                raise ValueError("Contribution cell has no identifier")
            self.cells[identifier] = {
                "date": values["data-date"], "level": int(values["data-level"]),
            }
        if tag == "tool-tip":
            self.tooltip_id = values.get("for")
            if self.tooltip_id:
                self.tooltips[self.tooltip_id] = ""

    def handle_data(self, value: str) -> None:
        if self.tooltip_id:
            self.tooltips[self.tooltip_id] += value

    def handle_endtag(self, tag: str) -> None:
        if tag == "tool-tip":
            self.tooltip_id = None

    def days(self) -> list[dict]:
        days = []
        for identifier, cell in self.cells.items():
            tooltip = self.tooltips.get(identifier, "").strip()
            match = re.search(r"([\d,]+) contributions?\b", tooltip, re.IGNORECASE)
            if match:
                count = int(match.group(1).replace(",", ""))
            elif re.search(r"\bNo contributions\b", tooltip, re.IGNORECASE):
                count = 0
            else:
                raise ValueError(f"Could not read contribution count for {cell['date']}")
            if cell["level"] not in range(5) or (count == 0) != (cell["level"] == 0):
                raise ValueError(f"Inconsistent contribution cell for {cell['date']}")
            days.append({**cell, "count": count})
        days.sort(key=lambda item: item["date"])
        if len(days) < 180 or len({day["date"] for day in days}) != len(days):
            raise ValueError("GitHub returned an incomplete contribution calendar")
        for previous, current in zip(days, days[1:]):
            if date.fromisoformat(current["date"]) - date.fromisoformat(previous["date"]) != timedelta(days=1):
                raise ValueError("Contribution calendar has a date gap")
        return days


PALETTES = {
    'dark': {
        'text': '#e6edf3', 'muted': '#96a6b9', 'road': '#152132', 'lane': '#516071',
        'base': ('#27384b', '#142132'), 'plaza': ('#2d4053', '#19283a', '#3a4e61'),
        'lawn': ('#263e46', '#172f38', '#30534f'), 'trees': ('#507c73', '#234846'),
        'sun': ('#81aace', '#51769e', '#325677', '#122741'),
        'shade': ('#3b6287', '#254465', '#183454', '#08172c'),
        'stone': ('#5b7189', '#30455c'), 'roof': '#7f99b4', 'frame': '#cae6ff',
        'glass': '#0a1729', 'light': '#ffd598', 'spire': '#ffdfa9',
    },
    'light': {
        'text': '#202d3d', 'muted': '#596c80', 'road': '#9eacbb', 'lane': '#e5ecf0',
        'base': ('#bccbd6', '#92a6b6'), 'plaza': ('#b1c2cc', '#8da1b1', '#dde5ea'),
        'lawn': ('#99b4ad', '#779997', '#c8dcd1'), 'trees': ('#8ab4a1', '#517e79'),
        'sun': ('#badbe9', '#90b7cd', '#6c9ab7', '#385a74'),
        'shade': ('#7397b0', '#476786', '#335772', '#1c3147'),
        'stone': ('#d9e2ea', '#93a9bc'), 'roof': '#d1dfeb', 'frame': '#f8fcff',
        'glass': '#294963', 'light': None, 'spire': '#355570',
    },
}

# The two ground axes project to (30, 9) and (-15, 18). Z points straight up.
GROUND = 'matrix(30 9 -15 18 0 0)'
AVENUE = .42
DEPTH = 7 + AVENUE


def block(z: int, height: int, size: float, colors: tuple[str, ...]) -> str:
    """Draw two walls and the roof of a square centred on the lot."""
    left, right, roof = colors
    x, y = 22.5 * size, 4.5 * size
    return (
        f'<g transform="translate(0 {-z-height})">'
        f'<path fill="{left}" d="M{-x:g} {y:g}l{30*size:g} {2*y:g}v{height}l{-30*size:g} {-2*y:g}Z"/>'
        f'<path fill="{right}" d="M{7.5*size:g} {3*y:g}l{15*size:g} {-4*y:g}v{height}l{-15*size:g} {4*y:g}Z"/>'
        f'<path fill="{roof}" d="M{-x:g} {y:g}l{15*size:g} {-4*y:g} {30*size:g} {2*y:g} {-15*size:g} {4*y:g}Z"/></g>'
    )


def glass_gradients(p: dict) -> list[str]:
    gradients = []
    for face in ('sun', 'shade'):
        # A single, angled reflection in each curtain wall.
        stops = ''.join(
            f'<stop offset="{offset}" stop-color="{color}"/>'
            for offset, color in zip((0, .37, .37, 1), p[face])
        )
        gradients.append(f'<linearGradient id="{face}" x2=".4" y2="1">{stops}</linearGradient>')
    return ['<defs>', *gradients, '</defs>']


def streets(weeks: int, length: float, p: dict) -> list[str]:
    x, y = 30 * length, 9 * length
    u, v = -15 * DEPTH, 18 * DEPTH
    left, right = p['base']
    roads = [f'M0 {4 + AVENUE/2}H{length}']
    for week in range(4, weeks, 4):
        roads.append(f'M{week + (week//4 - .5)*AVENUE} 0V{DEPTH}')
    return [
        f'<path fill="{left}" d="M{u} {v}l{x} {y}v9l{-x} {-y}Z"/>',
        f'<path fill="{right}" d="M{x} {y}l{u} {v}v9l{-u} {-v}Z"/>',
        f'<g transform="{GROUND}">',
        f'<rect width="{length}" height="{DEPTH}" fill="{p["road"]}"/>',
        f'<path d="{"".join(roads)}" stroke="{p["lane"]}" stroke-width=".035" stroke-dasharray=".18 .17"/>',
        '</g>',
    ]


def park(p: dict, rng: Random) -> list[str]:
    parts = [block(0, 2, .9, p['lawn'])]
    sun, shade = p['trees']
    trees = [(-3, -5), (8, -2), (-8, 2), (2, 5)]
    for x, y in trees[:rng.randint(2, 4)]:
        h = rng.randint(10, 17)
        parts.append(
            f'<g transform="translate({x} {y-2})">'
            f'<ellipse cx="3" rx="6" ry="2.6" fill="{shade}" opacity=".4"/>'
            f'<path d="M0 0v-6" stroke="{shade}" stroke-width="1.6"/>'
            f'<ellipse cy="{-h/2-1}" rx="4.5" ry="{h/2-1}" fill="{shade}"/>'
            f'<ellipse cx="-1.2" cy="{-h/2-2}" rx="3.3" ry="{h/2-2}" fill="{sun}"/></g>'
        )
    return parts


def facade(z: int, height: int, size: float, fins: bool, rng: Random, p: dict) -> list[str]:
    # Work in local wall coordinates, with y increasing towards the roof.
    width = 30 * size
    walls = [
        f'matrix(1 .3 0 -1 {-22.5*size:g} {4.5*size-z:g})',
        f'matrix(.5 -.6 0 -1 {7.5*size:g} {13.5*size-z:g})',
    ]
    floors = range(4, height - 2, 6 if fins else 7)
    bands = ''.join(f'M1 {y}h{width-2:g}' for y in floors)
    bays = max(2, round(width / 5))
    step = (width - 2) / bays
    ribs = ''.join(f'M{1+i*step:g} 0V{height}' for i in range(bays + 1))
    parts = []
    for wall in walls:
        parts.append(f'<g transform="{wall}">')
        parts.append(
            f'<path d="{bands}" stroke="{p["glass"]}" stroke-width="{1 if fins else 4}" '
            f'opacity="{.25 if fins else .58}"/>'
        )
        if p['light']:
            lit = ''.join(
                f'M{1.6+i*step:g} {y}h{step-1.2:g}' for y in floors for i in range(bays)
                if rng.random() < .30
            )
            if lit:
                parts.append(f'<path d="{lit}" stroke="{p["light"]}" stroke-width="2.4" opacity=".9"/>')
        parts.append(f'<path d="{ribs}" stroke="{p["frame"]}" stroke-width="1.1" opacity="{.48 if fins else .25}"/>')
        parts.append(f'<path d="M0 {height-1}h{width:g}" stroke="{p["frame"]}" stroke-width="2" opacity=".85"/></g>')
    return parts


def tower_sections(height: int, rng: Random) -> list[tuple[int, float, float]]:
    """Return (rise, footprint, horizontal offset) for each tier, excluding the spire."""
    if height >= 180:
        return [(height - 68, .76, 0), (44, .55, 0), (24, .35, 0)]
    if height >= 135 or (height >= 95 and rng.random() < .6):
        crown = round(height * .31)
        return [(height - crown, .74, 0), (crown, .49, rng.choice((-.12, .12)))]
    if 18 <= height <= 48 and rng.random() < .6:
        return [(height - 9, .8, 0), (9, .54, -.1)]
    return [(height, rng.choice((.64, .7, .76)), 0)]


def terrace(z: int, width: float, depth: float, fill: str, offset: float = 0, opacity: float = 1) -> str:
    return (
        f'<rect transform="translate(0 {-z}) {GROUND}" x="{offset-width/2:g}" y="{-depth/2:g}" '
        f'width="{width:g}" height="{depth:g}" fill="{fill}" opacity="{opacity}"/>'
    )


def tower(height: int, p: dict, rng: Random, *, is_peak: bool) -> list[str]:
    parts = [block(0, 2, .9, p['plaza'])]
    # Take the spire out of the total so that the tip marks the bar height.
    spire = 16 if is_peak else 0
    sections = tower_sections(height - spire, rng)
    fins = height >= 85 or (height > 40 and rng.random() < .6)
    walls = ('url(#sun)', 'url(#shade)') if fins else p['stone']
    # Pick the roof before the night-only window lights consume random values.
    roof_detail = not spire and rng.random() < (.38 if fins else .35)
    z = 2
    base_size = .9
    for index, (rise, size, offset) in enumerate(sections):
        if offset:
            parts.append(f'<g transform="translate({30*offset:g} {9*offset:g})">')
        shadow = min(.06, (base_size - size) / 2 - offset)
        parts.append(terrace(z, size, size, p['glass'], offset=shadow, opacity=.42))
        parts.append(block(z, rise, size, (*walls, p['roof'])))
        parts.extend(facade(z, rise, size, fins, rng, p))
        if roof_detail and index == len(sections) - 1:
            inset = size - (.22 if fins else .17)
            depth = inset * .48 if fins else inset
            parts.append(terrace(z + rise, inset, depth, p['sun'][1] if fins else p['lawn'][2]))
        if spire:
            parts.append(f'<path d="M{7.5*size:g} {13.5*size-z:g}v{-rise}" stroke="{p["spire"]}" stroke-width="1.9"/>')
        if offset:
            parts.append('</g>')
        z += rise
        base_size = size
    if spire:
        parts.append(f'<path d="M0 {-z}v{-spire}" stroke="{p["spire"]}" stroke-width="1.6"/>')
    return parts


def render_svg(days: list[dict], login: str, theme: str, mobile: bool = False) -> str:
    p = PALETTES[theme]
    start, end = date.fromisoformat(days[0]['date']), date.fromisoformat(days[-1]['date'])
    peak = max(day['count'] for day in days)
    total = sum(day['count'] for day in days)
    active = sum(day['count'] > 0 for day in days)
    metadata = {
        'user': login, 'source': f'https://github.com/users/{login}/contributions',
        'from': start.isoformat(), 'to': end.isoformat(), 'days': len(days),
        'contributions': total, 'active_days': active, 'max_in_a_day': peak,
    }
    weeks = (len(days) + 6) // 7
    lots = []
    for index, day in enumerate(days):
        week, weekday = divmod(index, 7)
        col = week + .5 + AVENUE * (week // 4)
        row = weekday + .5 + (AVENUE if weekday >= 4 else 0)
        x, y = 30 * col - 15 * row, 9 * col + 18 * row
        h = round(10 + 210 * (day['count'] / peak) ** .84) if day['count'] else 0
        lots.append((y, x, h, day))

    length = weeks + AVENUE * ((weeks - 1) // 4)
    width = round(30 * length + 15 * DEPTH) + 36
    top = round(max(0, max(h - y for y, _, h, _ in lots))) + 32
    bottom = top + round(9 * length + 18 * DEPTH) + 12
    height = bottom + (213 if mobile else 112)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="calendar-title calendar-description">',
        f'<title id="calendar-title">{escape(login)}’s GitHub contribution city</title>',
        f'<desc id="calendar-description">{total:,} contributions from {start} to {end}. Each lot is one day. Taller buildings mean more contributions. Parks indicate days without contributions.</desc>',
        f'<metadata>{escape(json.dumps(metadata, ensure_ascii=False))}</metadata>',
        *glass_gradients(p),
        f'<g transform="translate({18 + 15*DEPTH} {top})">',
        *streets(weeks, length, p),
    ]
    # Paint from the back of the grid towards the viewer, including each roof.
    for y, x, h, day in sorted(lots):
        count = day['count']
        rng = Random(day['date'])
        parts.extend([
            f'<g data-date="{day["date"]}" data-count="{count}" transform="translate({x:.2f} {y:.2f})">',
            f'<title>{day["date"]}: {count} contribution{"" if count == 1 else "s"}</title>',
        ])
        parts.extend(tower(h, p, rng, is_peak=count == peak) if h else park(p, rng))
        parts.append('</g>')
    parts.extend([
        '</g>',
        f'<g transform="translate(0 {bottom})" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif" fill="{p["text"]}">',
        f'<text x="12" y="53" font-size="{38 if mobile else 27}" font-weight="600">{escape(login)}</text>',
        f'<text x="{width-18 if mobile else 18}" y="{53 if mobile else 85}" text-anchor="{"end" if mobile else "start"}" font-size="{32 if mobile else 21}" fill="{p["muted"]}">{start:%b %d, %Y} – {end:%b %d, %Y}</text>',
    ])
    positions = (.17, .5, .83) if mobile else (.49, .69, .89)
    for x, value, label in zip(positions, (total, active, peak), ('Contributions', 'Active days', 'Daily peak')):
        parts.append(f'<text x="{round(x * width)}" y="{136 if mobile else 53}" text-anchor="middle" font-size="{54 if mobile else 36}" font-weight="600">{value:,}</text>')
        parts.append(f'<text x="{round(x * width)}" y="{185 if mobile else 85}" text-anchor="middle" font-size="{35 if mobile else 21}" fill="{p["muted"]}">{label}</text>')
    parts.append('</g></svg>')
    return "\n".join(parts) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", default="Haven-mao")
    parser.add_argument("--input", type=Path, help="Saved public contribution calendar, for local previews")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "assets")
    parser.add_argument("--data-output", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", args.user):
        raise ValueError("Invalid GitHub login")
    if args.input:
        html = args.input.read_text(encoding="utf-8")
    else:
        request = Request(f"https://github.com/users/{args.user}/contributions", headers={"User-Agent": "GitHub-Profile-Contribution-Calendar", "Accept-Language": "en-US"})
        with urlopen(request, timeout=30) as response:
            html = response.read().decode("utf-8")
    calendar = ContributionParser()
    calendar.feed(html)
    all_days = calendar.days()
    end = date.fromisoformat(all_days[-1]["date"])
    start = end - timedelta(days=180)
    start -= timedelta(days=(start.weekday() + 1) % 7)
    days = [day for day in all_days if date.fromisoformat(day["date"]) >= start]
    outputs = {}
    for theme in PALETTES:
        outputs[f"contributions-3d-{theme}.svg"] = render_svg(days, args.user, theme)
        outputs[f"contributions-3d-mobile-{theme}.svg"] = render_svg(days, args.user, theme, mobile=True)
    args.output.mkdir(parents=True, exist_ok=True)
    for filename, svg in outputs.items():
        (args.output / filename).write_text(svg, encoding="utf-8")
    if args.data_output:
        args.data_output.parent.mkdir(parents=True, exist_ok=True)
        args.data_output.write_text(json.dumps({"user": args.user, "days": days}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"user": args.user, "from": days[0]["date"], "to": days[-1]["date"], "days": len(days), "contributions": sum(day["count"] for day in days), "max_in_a_day": max(day["count"] for day in days)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
