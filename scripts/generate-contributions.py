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
        'text': '#f0f6fc', 'muted': '#9caec1', 'road': '#101d33', 'lane': '#819cb7',
        'base': ('#172942', '#0a1429'), 'rim': '#41cfc0',
        'plaza': ('#354a67', '#1b2944', '#4d6381'), 'grass': ('#12534d', '#0e363b', '#26836a'),
        'trees': ('#40dc96', '#12ab80', '#76e5b3'),
        'glass': [
            ('#286199', '#152c5b', '#83c9ff'), ('#4263aa', '#222f67', '#a2c2ff'),
            ('#197f94', '#0b3c60', '#62e0e3'), ('#178581', '#103f5c', '#7ef5d1'),
        ],
        'lights': ('#83eeff', '#9affdf', '#ffdb91'), 'trim': '#cefffb',
    },
    'light': {
        'text': '#1f2937', 'muted': '#536172', 'road': '#94a6ba', 'lane': '#f5faff',
        'base': ('#b9c9dc', '#8299b2'), 'rim': '#4f8692',
        'plaza': ('#bfcee1', '#889cb4', '#e2eaf1'), 'grass': ('#5dad90', '#29807c', '#a5e4ae'),
        'trees': ('#3ba97e', '#27c48a', '#70c96b'),
        'glass': [
            ('#80bafa', '#254b83', '#c1e3ff'), ('#8ea7ef', '#354985', '#d0dfff'),
            ('#62c8dd', '#175885', '#b0f4fc'), ('#57d2b0', '#0b6072', '#bdffe9'),
        ],
        'lights': ('#d7f7ff', '#caffed', '#fff2ba'), 'trim': '#ffffff',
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


def streets(weeks: int, length: float, p: dict) -> list[str]:
    x, y = 30 * length, 9 * length
    u, v = -15 * DEPTH, 18 * DEPTH
    left, right = p['base']
    roads = [f'M0 {4 + AVENUE/2}H{length}']
    for week in range(4, weeks, 4):
        roads.append(f'M{week + (week//4 - .5)*AVENUE} 0V{DEPTH}')
    return [
        f'<path fill="{left}" d="M{u} {v}l{x} {y}v12l{-x} {-y}Z"/>',
        f'<path fill="{right}" d="M{x} {y}l{u} {v}v12l{-u} {-v}Z"/>',
        f'<path d="M{u} {v+7}l{x} {y} {-u} {-v}" fill="none" stroke="{p["rim"]}" stroke-width="1.6"/>',
        f'<g transform="{GROUND}">',
        f'<rect width="{length}" height="{DEPTH}" fill="{p["road"]}"/>',
        f'<path d="{"".join(roads)}" stroke="{p["lane"]}" stroke-width=".043" stroke-dasharray=".2 .16"/>',
        '</g>',
    ]


def park(p: dict, rng: Random) -> list[str]:
    parts = [block(0, 2, .89, p['grass'])]
    trees = [(-3, -5), (8, -2), (-8, 2), (2, 5)]
    for x, y in trees[:rng.randint(2, 4)]:
        h = rng.randint(9, 16)
        parts.append(
            f'<g transform="translate({x} {y-2})">'
            '<ellipse rx="5" ry="2.7" fill="#073e43" opacity=".35"/>'
            '<path d="M0 0v-6" stroke="#345152" stroke-width="2"/>'
            f'<path d="M0 {-h}L-4 -5 0 -2 4 -5Z" fill="{rng.choice(p["trees"])}"/>'
            f'<path d="M0 {-h}L4 -5 0 -2Z" fill="#004b50" opacity=".54"/></g>'
        )
    return parts


def windows(z: int, height: int, size: float, style: int, rng: Random, p: dict) -> list[str]:
    parts = []
    light = rng.choice(p['lights'])
    walls = [
        f'matrix(1 .3 0 1 {-22.5*size:g} {4.5*size-z:g})',
        f'matrix(.5 -.6 0 1 {7.5*size:g} {13.5*size-z:g})',
    ]
    width = round(30 * size)
    for transform, opacity in zip(walls, (.9, .58)):
        parts.append(f'<g transform="{transform}">')
        dim, lit = [], []
        for y in range(4, height - 1, 5):
            if style == 1:
                row = lit if rng.random() < .38 else dim
                row.append(f'M1 {-y}h{width-2}')
            else:
                for col in range(2, width - 2, 4):
                    row = lit if rng.random() < .37 else dim
                    row.append(f'M{col} {-y}h2.4')
        for lines, color in [(dim, p['road']), (lit, light)]:
            if lines:
                parts.append(f'<path d="{"".join(lines)}" stroke="{color}" stroke-width="2.25" opacity="{opacity}"/>')
        if style == 2:
            parts.append(f'<path d="M1 0V{-height}M{width-1} 0V{-height}" stroke="{p["trim"]}" opacity=".78"/>')
        parts.append('</g>')
    return parts


def tower(height: int, p: dict, rng: Random) -> list[str]:
    colors = rng.choice(p['glass'])
    style = rng.randrange(3)
    size = rng.choice((.62, .68, .74))
    parts = [block(0, 2, .89, p['plaza'])]
    spire = height >= 135 or (height >= 80 and style == 2)
    stepped = height > 54 and (style == 0 or spire)
    crown = 18 if spire else 4
    body = height - crown - (12 if stepped else 0)
    parts.append(block(2, body, size, colors))
    parts.extend(windows(2, body, size, style, rng, p))
    z = 2 + body
    if stepped:
        size = .48
        parts.append(block(z, 12, size, colors))
        parts.extend(windows(z, 12, size, 1, rng, p))
        z += 12
    if spire:
        parts.append(block(z, 6, .25, colors))
        parts.append(f'<path d="M0 {-z-6}v-12" stroke="{p["trim"]}" stroke-width="1.8"/>')
        parts.append(f'<circle cy="{-z-18}" r="2.1" fill="#ff6b58"/>')
    elif style == 1:
        parts.append(block(z, 2, size - .16, (*colors[:2], p['plaza'][0])))
        parts.append(block(z + 2, 2, .24, colors))
    else:
        parts.append(block(z, 4, .29, colors))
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
        parts.extend(tower(h, p, rng) if h else park(p, rng))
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
