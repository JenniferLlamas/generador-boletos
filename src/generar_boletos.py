#!/usr/bin/env python3
"""
Generador reutilizable de boletos numerados.
- Coloca el mismo folio en el cuerpo y en el talón.
- Exporta PNG individuales y un PDF con 8 boletos por hoja A4 (papel y acomodo configurables).
- Los puntos y cajas de folio se configuran en config.json como proporciones de la imagen.

Las funciones de este módulo también las usa la interfaz gráfica (interfaz.py),
así la vista previa y el PDF final se calculan exactamente igual.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

try:
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader
except ImportError:
    canvas = None

POINTS_PER_INCH = 72
MM_TO_PT = POINTS_PER_INCH / 25.4

# Tamaños de hoja en puntos (vertical: ancho, alto).
PAPER_SIZES = {
    "a4": (595.2756, 841.8898),
    "letter": (612.0, 792.0),
    "carta": (612.0, 792.0),
    "tabloid": (792.0, 1224.0),
    "11x17": (792.0, 1224.0),
}

# Nombres para mostrar en la interfaz (clave de config -> etiqueta).
PAPER_LABELS = {
    "a4": "A4 (210 × 297 mm)",
    "letter": "Carta (8.5 × 11 in)",
    "11x17": "Tabloide (11 × 17 in)",
}


# --------------------------------------------------------------------------- #
# Folios y dibujo de boletos
# --------------------------------------------------------------------------- #
_font_cache: dict[tuple[str | None, int], ImageFont.FreeTypeFont] = {}


def load_font(size: int, path: str | None = None):
    key = (path, size)
    if key in _font_cache:
        return _font_cache[key]
    font = None
    if path and Path(path).exists():
        font = ImageFont.truetype(str(path), size=size)
    else:
        for candidate in (
            Path("C:/Windows/Fonts/arialbd.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/Library/Fonts/Arial Bold.ttf"),
        ):
            if candidate.exists():
                font = ImageFont.truetype(str(candidate), size=size)
                break
    if font is None:
        font = ImageFont.load_default()
    _font_cache[key] = font
    return font


def folio_text(prefix: str, number: int, digits: int) -> str:
    return f"{prefix}-{number:0{digits}d}"


def normalized_box(box, width, height):
    x1, y1, x2, y2 = box
    return (round(x1 * width), round(y1 * height),
            round(x2 * width), round(y2 * height))


def draw_centered(draw, center, text, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = round(center[0] - tw / 2)
    y = round(center[1] - th / 2 - bbox[1])
    draw.text((x, y), text, font=font, fill=fill)


def render_ticket(template: Image.Image, folio: str, cfg: dict,
                  font_scale: float = 1.0) -> Image.Image:
    """
    Devuelve el boleto con su folio, sin guardarlo. `font_scale` se usa cuando
    `template` es una copia reducida de la plantilla (vista previa).
    """
    image = template.copy().convert("RGB")
    draw = ImageDraw.Draw(image)
    width, height = image.size
    folio_cfg = cfg["folio"]

    # Cada zona (talón y cuerpo) puede tapar el folio de muestra del arte con
    # cover_box y usar su propia fuente, tamaño y color.
    for zone_name in ("stub", "main"):
        zone = folio_cfg.get(zone_name)
        if not zone or not zone.get("enabled", True):
            continue
        if zone.get("cover_enabled", True) and zone.get("cover_box"):
            box = normalized_box(zone["cover_box"], width, height)
            draw.rectangle(box, fill=zone.get("background", "#FFF4D8"))
        size = int(zone.get("font_size", folio_cfg.get("font_size", 34)))
        font = load_font(max(1, round(size * font_scale)),
                         zone.get("font", folio_cfg.get("font")))
        center = (zone["center"][0] * width, zone["center"][1] * height)
        draw_centered(draw, center, folio, font,
                      zone.get("color", folio_cfg.get("color", "#111111")))
    return image


def make_ticket(template: Image.Image, folio: str, cfg: dict, out_path: Path):
    image = render_ticket(template, folio, cfg)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(out_path, format="PNG", dpi=(300, 300))
    return image


# --------------------------------------------------------------------------- #
# Acomodo de impresión
# --------------------------------------------------------------------------- #
def page_size(print_cfg: dict) -> tuple[float, float]:
    """Tamaño de la hoja en puntos, ya con la orientación aplicada."""
    paper_name = str(print_cfg.get("paper", "A4")).lower()
    if paper_name not in PAPER_SIZES:
        raise ValueError(f"Papel no soportado: {paper_name}. Usa: {', '.join(PAPER_SIZES)}")
    w, h = PAPER_SIZES[paper_name]
    if str(print_cfg.get("orientation", "landscape")).lower() == "landscape":
        return max(w, h), min(w, h)
    return min(w, h), max(w, h)


def page_slots(print_cfg: dict, ticket_size: tuple[int, int]):
    """
    Rectángulos (x, y, ancho, alto) en puntos, con origen arriba a la izquierda,
    donde va cada boleto de una hoja. El boleto se escala proporcionalmente
    para caber en su celda y se centra en ella.
    """
    page_w, page_h = page_size(print_cfg)
    cols = max(1, int(print_cfg.get("columns", 2)))
    rows = max(1, int(print_cfg.get("rows", 2)))
    margin = float(print_cfg.get("margin_mm", 5)) * MM_TO_PT
    gap = float(print_cfg.get("gap_mm", 2)) * MM_TO_PT
    cell_w = (page_w - 2 * margin - (cols - 1) * gap) / cols
    cell_h = (page_h - 2 * margin - (rows - 1) * gap) / rows
    if cell_w <= 0 or cell_h <= 0:
        raise ValueError("Los márgenes y la separación no dejan espacio para los boletos.")

    iw, ih = ticket_size
    scale = min(cell_w / iw, cell_h / ih)
    draw_w, draw_h = iw * scale, ih * scale
    slots = []
    for row in range(rows):
        for col in range(cols):
            x = margin + col * (cell_w + gap) + (cell_w - draw_w) / 2
            y = margin + row * (cell_h + gap) + (cell_h - draw_h) / 2
            slots.append((x, y, draw_w, draw_h))
    return slots


def create_print_pdf(ticket_paths, pdf_path: Path, print_cfg: dict,
                     progress: Callable[[int, int], None] | None = None):
    if canvas is None:
        raise RuntimeError("Falta ReportLab. Instálalo con: pip install reportlab")
    if not ticket_paths:
        return
    page_w, page_h = page_size(print_cfg)
    with Image.open(ticket_paths[0]) as first:
        slots = page_slots(print_cfg, first.size)

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(pdf_path), pagesize=(page_w, page_h))
    for index, ticket_path in enumerate(ticket_paths):
        slot = index % len(slots)
        if index and slot == 0:
            c.showPage()
        x, y, w, h = slots[slot]
        # ReportLab mide y desde abajo.
        c.drawImage(ImageReader(str(ticket_path)), x, page_h - y - h, width=w, height=h)
        if progress:
            progress(index + 1, len(ticket_paths))
    c.save()


# --------------------------------------------------------------------------- #
# Generación completa
# --------------------------------------------------------------------------- #
def load_config(config_path: Path) -> dict:
    return json.loads(Path(config_path).read_text(encoding="utf-8"))


def save_config(cfg: dict, config_path: Path):
    Path(config_path).write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")


def resolve_path(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def generate(cfg: dict, root: Path,
             progress: Callable[[str, int, int], None] | None = None) -> dict:
    """
    Genera los PNG y el PDF. `root` es la carpeta contra la que se resuelven
    rutas relativas (la carpeta de config.json).
    Devuelve {"count", "output_dir", "pdf"}.
    """
    template_path = resolve_path(root, cfg["template"])
    if not template_path.exists():
        raise FileNotFoundError(f"No se encontró la plantilla: {template_path}")

    start = int(cfg.get("start_number", 1))
    end = int(cfg.get("end_number", 100))
    prefix = cfg.get("event_prefix", "TKT")
    digits = int(cfg.get("digits", 4))
    output_dir = resolve_path(root, cfg.get("output_dir", "salida"))
    if end < start:
        raise ValueError("El folio final debe ser mayor o igual al inicial.")

    template = Image.open(template_path).convert("RGB")
    total = end - start + 1
    ticket_paths = []
    for i, number in enumerate(range(start, end + 1), 1):
        folio = folio_text(prefix, number, digits)
        path = output_dir / f"{folio}.png"
        make_ticket(template, folio, cfg, path)
        ticket_paths.append(path)
        if progress:
            progress("Boletos", i, total)

    pdf_path = None
    print_cfg = cfg.get("print_pdf", {})
    if print_cfg.get("enabled", True):
        pdf_path = output_dir / f"boletos_{prefix}_{start:0{digits}d}-{end:0{digits}d}.pdf"
        create_print_pdf(ticket_paths, pdf_path, print_cfg,
                         (lambda d, t: progress("PDF", d, t)) if progress else None)
    return {"count": len(ticket_paths), "output_dir": output_dir, "pdf": pdf_path}


def main():
    parser = argparse.ArgumentParser(description="Genera boletos con folios consecutivos.")
    parser.add_argument("--config", default=str(Path(__file__).resolve().parent.parent / "config.json"),
                        help="Ruta al archivo config.json (por defecto, el de la raíz del proyecto)")
    parser.add_argument("--start", type=int, help="Folio inicial (sobrescribe config)")
    parser.add_argument("--end", type=int, help="Folio final (sobrescribe config)")
    parser.add_argument("--prefix", help="Prefijo del folio (sobrescribe config)")
    parser.add_argument("--output", help="Carpeta de salida (sobrescribe config)")
    args = parser.parse_args()

    config_path = Path(args.config)
    cfg = load_config(config_path)
    root = config_path.resolve().parent
    if args.start is not None:
        cfg["start_number"] = args.start
    if args.end is not None:
        cfg["end_number"] = args.end
    if args.prefix is not None:
        cfg["event_prefix"] = args.prefix
    if args.output:
        cfg["output_dir"] = args.output

    result = generate(cfg, root)
    if result["pdf"]:
        print(f"PDF de impresión: {result['pdf']}")
    print(f"Boletos generados: {result['count']}")
    print(f"Imágenes individuales: {result['output_dir']}")


if __name__ == "__main__":
    main()
