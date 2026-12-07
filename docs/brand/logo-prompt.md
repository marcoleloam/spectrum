# Spectrum logo — SVG brief

You are designing and implementing the logo for **Spectrum**, as SVG files in this repository. Work only under `docs/brand/`. Do **not** `git add`, commit, or push. Do not install tools. Do not edit anything outside `docs/brand/` except this already-written prompt.

## What Spectrum is

Spectrum (Latin: apparition, image, appearance; also the etymological root of the English “spectrum” of light) is Marco Monteiro’s personal orchestrator for coding agents.

It takes one intent and routes work to Claude or Codex threads, checks a knowledge vault (a second brain), and consolidates memory in “dreams.” One input, many agents, a coherent image at the end.

Tone: technical, minimal, precise, calm. Not playful, not corporate-gradient-startup, not sci-fi chrome.

## Design direction

Choose **one** tight mark and execute it fully (do not deliver a menu of options). Prefer this concept, refining it until it is sharp:

**A prism (or a precise geometric aperture) that splits a single incoming beam into a short spectrum of parallel lines.** One ray in, several rays out: the orchestrator sending work to parallel agents. The prism itself should feel like a cut crystal or a simple polygonal wedge — not a photographed diamond, not a 3D skeuomorph.

A stylized **S built from a few spectral bands** is an acceptable alternative only if it is more distinctive and still reads at 16px. Do not monogram “S” in a way that only works with the wordmark beside it.

Constraints on the idea:

- Geometric and flat. Construction should be explainable on a grid (integer or simple fractions). Align to a viewBox grid; prefer sharp joins and consistent stroke or band widths.
- Must work as a **16×16 favicon** and at large sizes (512px+). At 16px the silhouette has to remain a clear, simple shape — no hairline gaps, no 0.25px details, no more than a handful of bands (3 or 4 is enough).
- **2–4 colors maximum** in the color mark, plus a monochrome variant. Palette should feel like light through a calm instrument, not a rainbow sticker. Suggested family (you may adjust slightly, but stay restrained): a deep ink (near-black indigo or graphite) for structure, one cool band (teal/cyan), one warm band (amber or muted violet). Avoid neon and avoid using every hue of the rainbow.
- Gradients are allowed **only** in the color versions, and only if the same design still works when flattened. The monochrome file must use a **single solid color**: `currentColor`. No gradients, no opacity tricks that vanish on a dark or light ground, in the mono file.
- Transparent background. **No background `<rect>`**, no full-viewBox fill, no page-colored disc behind the mark unless that disc is itself the symbol (it should not be).
- No text-only gimmicks (no wordmark-as-logo without a symbol). The symbol must stand alone.
- No stock AI clichés: no glowing brains, neurons, robot heads, sparkles, constellations, infinity loops, chat bubbles, or “circuit S.”
- No drop shadows, no inner glows, no filters that rasterize poorly, no embedded raster (`<image>`, base64 PNG/JPG, foreignObject bitmaps).
- Optical: slightly oversize hairlines at the 16px end of the scale rather than letting them disappear. Keep comfortable padding inside the viewBox (the mark should not touch the edges; ~8–12% inset is a good start) so it doesn’t clip in a favicon mask.

## Wordmark

`spectrum-logo.svg` is the symbol plus the word **Spectrum** (capital S, rest lowercase, i.e. “Spectrum”).

Typography: a clean geometric sans, tight tracking, optically centered to the mark (not naively baseline-aligned if that looks low). Prefer converting the letters to **paths** if a suitable font is available on this Mac (e.g. Inter, IBM Plex Sans, Source Sans, SF Pro, Helvetica Neue). If you cannot reliably convert to outlines, use a `font-family` stack with a safe fallback, e.g. `"Inter", "IBM Plex Sans", "Helvetica Neue", Helvetica, Arial, sans-serif`, and set `font-size`, `letter-spacing`, `font-weight` (medium or regular, not thin), and explicit `x`/`y` or `dominant-baseline` so the preview is stable. Do not depend on a web font URL or a Google Fonts import.

The wordmark must remain legible when the lockup is shown around 128px tall; don’t make the type a thin hairline.

## Deliverables (all under `docs/brand/`)

1. `spectrum-mark.svg` — symbol only, color, transparent background.
2. `spectrum-logo.svg` — symbol + wordmark “Spectrum”, color, transparent background. Horizontal lockup unless a stacked version is clearly better at small sizes (horizontal is the default).
3. `spectrum-mark-mono.svg` — the same symbol in a single color, `fill="currentColor"` / `stroke="currentColor"` as appropriate. No hardcoded black if `currentColor` can be used. Transparent background. This is the file that will be dropped into UI and inherit text color.
4. `preview.html` — a self-contained HTML page (no external network, no build step) that shows all three SVGs:
   - on a **light** background and on a **dark** background;
   - at **16, 32, 128, and 512** CSS pixels (the mark; the lockup can skip 16px or be shown at a width that keeps type readable, but still include 32/128/512);
   - with a short caption of the concept and the hex (or `currentColor`) palette used.
   Use the SVG files via relative `src` or inline copies that match the files on disk. The page should make 16px crispness easy to judge (nearest-neighbor or default, not a blurry upscale of a tiny raster).

Optional but useful: a few comments at the top of each SVG (`<!-- Spectrum mark, 2026. Prism / split beam. Palette: … -->`) and, if you used a construction grid, a one-paragraph `docs/brand/NOTES.md` describing geometry, colors, and type. Do not add README noise elsewhere.

## SVG craft

- Valid XML. Root is `<svg>` with an explicit `viewBox` (e.g. `0 0 64 64` for the mark, a wider box for the lockup). Set `xmlns="http://www.w3.org/2000/svg"`. Do not require a fixed `width`/`height` in pixels that would prevent scaling; if present, they must match the viewBox aspect ratio. Include `role="img"` and a short `<title>` (and `aria-hidden` only if you have a reason).
- Hand-clean / optimized: no editor junk (`sodipodi`, `inkscape:` namespaces, `data-name`, unique IDs from Figma/Illustrator unless needed), no unused defs, no unnecessary groups. Prefer simple `<path>`, `<polygon>`, `<rect>`, `<line>` with shared `fill`/`stroke`. Use `<defs>` only for a gradient or a symbol you actually reference.
- Coordinates rounded to a sensible precision (1 or 2 decimal places, or integers). No `translate(0.3333333333)`.
- The monochrome file should be a true redraw or a strict one-color reduction of the same geometry, not a desaturated muddle. Overlapping bands must still read when everything is one color (use gaps, not only hue, to separate elements).
- **No element that paints the entire viewBox as a background.** A validator will reject a `<rect>` or `<path>` whose bounds cover the canvas and sit behind the mark as a fill.

## Validation (you must run this before stopping)

From the repo root, with the stdlib only (do not install packages):

```python
import xml.etree.ElementTree as ET
from pathlib import Path

brand = Path("docs/brand")
files = [
    brand / "spectrum-mark.svg",
    brand / "spectrum-logo.svg",
    brand / "spectrum-mark-mono.svg",
]
for p in files:
    tree = ET.parse(p)
    root = tree.getroot()
    assert root.tag.endswith("svg"), p
    assert root.get("viewBox"), f"{p} missing viewBox"
    text = p.read_text(encoding="utf-8")
    assert "<image" not in text.lower()
    assert "data:image" not in text.lower()
    # no full-canvas background rect
    vb = [float(x) for x in root.get("viewBox").replace(",", " ").split()]
    vx, vy, vw, vh = vb
    ns = {"svg": "http://www.w3.org/2000/svg"}
    # ElementTree may use the SVG namespace
    def local(tag):
        return tag.split("}")[-1]
    for el in root.iter():
        if local(el.tag) != "rect":
            continue
        x = float(el.get("x", 0))
        y = float(el.get("y", 0))
        w = float(el.get("width", 0))
        h = float(el.get("height", 0))
        # treat 100% as full canvas
        if el.get("width") == "100%" or el.get("height") == "100%":
            raise SystemExit(f"{p}: full-canvas rect {ET.tostring(el)[:120]}")
        if w >= vw * 0.95 and h >= vh * 0.95 and abs(x - vx) < vw * 0.05 and abs(y - vy) < vh * 0.05:
            fill = (el.get("fill") or "").lower()
            if fill not in ("none", "transparent"):
                raise SystemExit(f"{p}: background-like rect fill={fill}")
    print("OK", p)
```

Also confirm `preview.html` opens the three files (paths exist, no 404). Do not start a long-lived server.

## Done when

The four deliverables exist, the SVG check above prints `OK` for all three marks, the geometry is the same idea in color and mono, the 16px size is actually inspected in `preview.html` (not only assumed), and `git status` shows these files **untracked or unstaged** — nothing committed.
