#!/usr/bin/env python3
"""
Interfaz de Windows para el generador de boletos.

- Panel izquierdo: toda la configuración de config.json.
- Panel derecho: vista previa de la hoja tal como se imprimirá (o de un boleto
  individual para ajustar la posición y los colores del folio).
- Generar PNG + PDF, guardar la configuración y abrir los resultados.

Ejecutar:  py interfaz.py
"""
from __future__ import annotations

import copy
import math
import os
import sys
import threading
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QObject, QFileSystemWatcher, QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QToolButton, QVBoxLayout, QWidget,
)

import generar_boletos as gb

APP_NAME = "Generador de boletos"


def app_dir() -> Path:
    """Carpeta del .exe (empaquetado) o raíz del proyecto (padre de src/)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(name: str) -> Path:
    """Recurso empaquetado (dentro del .exe) o de la carpeta del proyecto."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / name


DEFAULT_CONFIG = {
    "event_prefix": "EVT",
    "start_number": 1,
    "end_number": 100,
    "digits": 4,
    "output_dir": "salida",
    "template": "plantillas/plantilla_boleto.png",
    "folio": {
        "font": "C:/Windows/Fonts/impact.ttf",
        "font_size": 34,
        "color": "#111111",
        "stub": {"enabled": True, "center": [0.9, 0.85], "cover_enabled": False,
                 "cover_box": [0.85, 0.8, 0.95, 0.9], "background": "#FFFFFF",
                 "color": "#111111", "font_size": 40},
        "main": {"enabled": True, "center": [0.1, 0.9], "cover_enabled": False,
                 "cover_box": [0.05, 0.85, 0.15, 0.95], "background": "#FFFFFF",
                 "color": "#111111", "font_size": 36},
    },
    "print_pdf": {"enabled": True, "paper": "A4", "orientation": "landscape",
                  "columns": 2, "rows": 4, "margin_mm": 5, "gap_mm": 2},
}

ZONES = (("stub", "Folio del talón"), ("main", "Folio del cuerpo"))


def normalize_config(cfg: dict) -> dict:
    """Completa claves faltantes para que cada control tenga un valor."""
    cfg = copy.deepcopy(cfg)
    for key, value in DEFAULT_CONFIG.items():
        if key not in ("folio", "print_pdf"):
            cfg.setdefault(key, value)
    pp = cfg.setdefault("print_pdf", {})
    for key, value in DEFAULT_CONFIG["print_pdf"].items():
        pp.setdefault(key, value)
    folio = cfg.setdefault("folio", {})
    for key in ("font", "font_size", "color"):
        folio.setdefault(key, DEFAULT_CONFIG["folio"][key])
    for zone_name, _ in ZONES:
        zone = folio.setdefault(zone_name, {})
        defaults = DEFAULT_CONFIG["folio"][zone_name]
        zone.setdefault("enabled", True)
        zone.setdefault("center", list(defaults["center"]))
        zone.setdefault("cover_enabled", bool(zone.get("cover_box")))
        zone.setdefault("cover_box", list(defaults["cover_box"]))
        zone.setdefault("background", defaults["background"])
        zone.setdefault("color", folio["color"])
        zone.setdefault("font_size", folio["font_size"])
        zone.setdefault("font", folio["font"])
    return cfg


def font_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path)) if path else ""


def scan_fonts() -> list[tuple[str, str]]:
    """[(ruta, nombre visible)] de las fuentes instaladas en Windows."""
    dirs = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"]
    if os.environ.get("LOCALAPPDATA"):
        dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    found: dict[str, str] = {}
    for folder in dirs:
        if not folder.is_dir():
            continue
        for file in folder.iterdir():
            if file.suffix.lower() not in (".ttf", ".otf"):
                continue
            try:
                family, style = ImageFont.truetype(str(file), 12).getname()
            except Exception:
                continue
            label = family if style in ("Regular", "Normal", "") else f"{family} {style}"
            found[file.as_posix()] = label
    return sorted(found.items(), key=lambda kv: kv[1].lower())


def pil_to_qimage(img: Image.Image) -> QImage:
    img = img.convert("RGB")
    data = img.tobytes("raw", "RGB")
    return QImage(data, img.width, img.height, img.width * 3, QImage.Format_RGB888).copy()


# --------------------------------------------------------------------------- #
# Carga de plantillas con caché (se recarga sola si el archivo cambia)
# --------------------------------------------------------------------------- #
class TemplateCache:
    def __init__(self):
        self._lock = threading.Lock()
        self._full: dict[tuple[str, float], Image.Image] = {}
        self._scaled: dict[tuple, Image.Image] = {}

    def full(self, path: Path) -> Image.Image:
        mtime = path.stat().st_mtime
        key = (str(path), mtime)
        with self._lock:
            if key not in self._full:
                self._full.clear()
                self._scaled.clear()
                self._full[key] = Image.open(path).convert("RGB")
            return self._full[key]

    def scaled(self, path: Path, size: tuple[int, int]) -> Image.Image:
        full = self.full(path)
        key = (str(path), path.stat().st_mtime, size)
        with self._lock:
            if key not in self._scaled:
                if len(self._scaled) > 6:
                    self._scaled.clear()
                self._scaled[key] = full.resize(size, Image.LANCZOS)
            return self._scaled[key]


TEMPLATES = TemplateCache()


# --------------------------------------------------------------------------- #
# Render de la vista previa (en un hilo aparte)
# --------------------------------------------------------------------------- #
def render_page(cfg: dict, root: Path, page_index: int, px_per_pt: float, guides: bool) -> Image.Image:
    template_path = gb.resolve_path(root, cfg["template"])
    full = TEMPLATES.full(template_path)
    print_cfg = cfg["print_pdf"]
    page_w, page_h = gb.page_size(print_cfg)
    slots = gb.page_slots(print_cfg, full.size)
    width, height = max(1, round(page_w * px_per_pt)), max(1, round(page_h * px_per_pt))
    page = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(page)

    if guides:
        margin = float(print_cfg.get("margin_mm", 5)) * gb.MM_TO_PT * px_per_pt
        draw.rectangle([margin, margin, width - margin, height - margin], outline="#8AB4F8", width=1)

    start, end = int(cfg["start_number"]), int(cfg["end_number"])
    first = start + page_index * len(slots)
    tw = max(1, round(slots[0][2] * px_per_pt))
    th = max(1, round(slots[0][3] * px_per_pt))
    small = TEMPLATES.scaled(template_path, (tw, th))
    font_scale = tw / full.width
    for i, (x, y, w, h) in enumerate(slots):
        number = first + i
        if number > end:
            if guides:
                draw.rectangle([x * px_per_pt, y * px_per_pt, x * px_per_pt + tw, y * px_per_pt + th],
                               outline="#D0D0D0", width=1)
            continue
        folio = gb.folio_text(cfg["event_prefix"], number, int(cfg["digits"]))
        ticket = gb.render_ticket(small, folio, cfg, font_scale=font_scale)
        page.paste(ticket, (round(x * px_per_pt), round(y * px_per_pt)))
    return page


def render_single(cfg: dict, root: Path, number: int, width: int) -> tuple[Image.Image, float]:
    template_path = gb.resolve_path(root, cfg["template"])
    full = TEMPLATES.full(template_path)
    width = max(1, min(width, full.width * 3))
    height = max(1, round(full.height * width / full.width))
    folio = gb.folio_text(cfg["event_prefix"], number, int(cfg["digits"]))
    if width == full.width:
        return gb.render_ticket(full, folio, cfg), 1.0
    if width < full.width:
        small = TEMPLATES.scaled(template_path, (width, height))
        return gb.render_ticket(small, folio, cfg, font_scale=width / full.width), width / full.width
    # Ampliado: render a tamaño real y luego escalar para que se vea nítido el texto.
    big = gb.render_ticket(full, folio, cfg).resize((width, height), Image.LANCZOS)
    return big, width / full.width


class PreviewWorker(QObject):
    done = Signal(int, QImage, dict)
    failed = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.latest = 0

    def render(self, request_id: int, params: dict):
        if request_id != self.latest:
            return  # ya hay una petición más nueva; descartar esta
        try:
            cfg, root = params["cfg"], params["root"]
            if params["mode"] == "page":
                img = render_page(cfg, root, params["page"], params["px_per_pt"], params["guides"])
                info = {}
            else:
                img, scale = render_single(cfg, root, params["number"], params["width"])
                info = {"scale": scale}
            if request_id == self.latest:
                self.done.emit(request_id, pil_to_qimage(img), info)
        except Exception as exc:  # noqa: BLE001 — se muestra en la interfaz
            self.failed.emit(request_id, str(exc))


class GenerateWorker(QObject):
    progress = Signal(str, int, int)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, cfg: dict, root: Path):
        super().__init__()
        self.cfg, self.root = cfg, root

    def run(self):
        try:
            result = gb.generate(self.cfg, self.root, lambda s, d, t: self.progress.emit(s, d, t))
            self.finished.emit({"count": result["count"], "output_dir": str(result["output_dir"]),
                                "pdf": str(result["pdf"]) if result["pdf"] else ""})
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


# --------------------------------------------------------------------------- #
# Controles auxiliares
# --------------------------------------------------------------------------- #
class ColorButton(QPushButton):
    changed = Signal(str)

    def __init__(self, color: str = "#000000"):
        super().__init__()
        self._color = "#000000"
        self.setColor(color)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._pick)

    def color(self) -> str:
        return self._color

    def setColor(self, color: str):
        self._color = QColor(color).name().upper()
        fg = "#000000" if QColor(self._color).lightness() > 140 else "#FFFFFF"
        self.setText(self._color)
        self.setStyleSheet(f"QPushButton {{ background:{self._color}; color:{fg}; border:1px solid #888;"
                           f" border-radius:4px; padding:4px 10px; font-family:Consolas; }}")

    def _pick(self):
        color = QColorDialog.getColor(QColor(self._color), self, "Elegir color")
        if color.isValid():
            self.setColor(color.name())
            self.changed.emit(self._color)


class PreviewLabel(QLabel):
    clicked = Signal(float, float)  # fracción x, y dentro de la imagen

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.click_enabled = False

    def mousePressEvent(self, event):
        pm = self.pixmap()
        if not self.click_enabled or pm is None or pm.isNull() or event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        dpr = pm.devicePixelRatio()
        pw, ph = pm.width() / dpr, pm.height() / dpr
        ox, oy = max(0, (self.width() - pw) / 2), max(0, (self.height() - ph) / 2)
        pos = event.position()
        fx, fy = (pos.x() - ox) / pw, (pos.y() - oy) / ph
        if 0 <= fx <= 1 and 0 <= fy <= 1:
            self.clicked.emit(fx, fy)


def pct_spin() -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setMinimumWidth(60)
    s.setRange(0, 100)
    s.setDecimals(2)
    s.setSingleStep(0.1)
    s.setSuffix(" %")
    return s


# --------------------------------------------------------------------------- #
# Ventana principal
# --------------------------------------------------------------------------- #
class MainWindow(QMainWindow):
    request_render = Signal(int, dict)

    def __init__(self):
        super().__init__()
        self.config_path = app_dir() / "config.json"
        self.cfg: dict = {}
        self.dirty = False
        self._loading = False
        self.last_pdf = ""
        self._req = 0
        self._last_info: dict = {}
        self.fonts = scan_fonts()

        self.resize(1400, 860)
        icon = resource_path("assets/icono.ico")
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))

        # Hilo de vista previa
        self.preview_thread = QThread(self)
        self.preview_worker = PreviewWorker()
        self.preview_worker.moveToThread(self.preview_thread)
        self.request_render.connect(self.preview_worker.render)
        self.preview_worker.done.connect(self._on_preview)
        self.preview_worker.failed.connect(self._on_preview_error)
        self.preview_thread.start()

        self.render_timer = QTimer(self, singleShot=True, interval=150)
        self.render_timer.timeout.connect(self._render_now)
        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(self._template_changed)

        self._build_ui()
        self._build_menu()
        self.load_config_file(self.config_path)

    # ---------------------------- construcción ---------------------------- #
    def _build_ui(self):
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_settings())
        splitter.addWidget(self._build_preview())
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([480, 920])
        self.setCentralWidget(splitter)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.setVisible(False)
        self.statusBar().addPermanentWidget(self.progress)

    def _build_settings(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 6, 10)

        # --- Evento ---
        box = QGroupBox("Evento")
        form = QFormLayout(box)
        self.template_edit = QLineEdit()
        self.template_edit.setReadOnly(True)
        btn = QToolButton(text="…")
        btn.clicked.connect(self._choose_template)
        form.addRow("Plantilla", self._row(self.template_edit, btn))
        self.prefix_edit = QLineEdit()
        self.prefix_edit.textChanged.connect(lambda v: self._set(("event_prefix",), v.strip()))
        form.addRow("Prefijo", self.prefix_edit)
        self.start_spin, self.end_spin = QSpinBox(), QSpinBox()
        for s in (self.start_spin, self.end_spin):
            s.setRange(0, 9_999_999)
        self.start_spin.valueChanged.connect(lambda v: self._set(("start_number",), v))
        self.end_spin.valueChanged.connect(lambda v: self._set(("end_number",), v))
        form.addRow("Folios", self._row(self.start_spin, QLabel("a"), self.end_spin))
        self.digits_spin = QSpinBox()
        self.digits_spin.setRange(1, 10)
        self.digits_spin.valueChanged.connect(lambda v: self._set(("digits",), v))
        form.addRow("Dígitos", self.digits_spin)
        self.range_label = QLabel()
        self.range_label.setStyleSheet("color: palette(placeholder-text);")
        form.addRow("", self.range_label)
        self.output_edit = QLineEdit()
        self.output_edit.setReadOnly(True)
        btn = QToolButton(text="…")
        btn.clicked.connect(self._choose_output)
        form.addRow("Carpeta de salida", self._row(self.output_edit, btn))
        layout.addWidget(box)

        # --- Impresión ---
        box = QGroupBox("Hoja de impresión")
        form = QFormLayout(box)
        self.paper_combo = QComboBox()
        for key, label in gb.PAPER_LABELS.items():
            self.paper_combo.addItem(label, key)
        self.paper_combo.currentIndexChanged.connect(
            lambda: self._set(("print_pdf", "paper"), self.paper_combo.currentData()))
        form.addRow("Papel", self.paper_combo)
        self.orient_combo = QComboBox()
        self.orient_combo.addItem("Horizontal", "landscape")
        self.orient_combo.addItem("Vertical", "portrait")
        self.orient_combo.currentIndexChanged.connect(
            lambda: self._set(("print_pdf", "orientation"), self.orient_combo.currentData()))
        form.addRow("Orientación", self.orient_combo)
        self.cols_spin, self.rows_spin = QSpinBox(), QSpinBox()
        for s in (self.cols_spin, self.rows_spin):
            s.setRange(1, 20)
        self.cols_spin.valueChanged.connect(lambda v: self._set(("print_pdf", "columns"), v))
        self.rows_spin.valueChanged.connect(lambda v: self._set(("print_pdf", "rows"), v))
        form.addRow("Columnas × filas", self._row(self.cols_spin, QLabel("×"), self.rows_spin))
        self.margin_spin, self.gap_spin = QDoubleSpinBox(), QDoubleSpinBox()
        for s in (self.margin_spin, self.gap_spin):
            s.setRange(0, 100)
            s.setDecimals(1)
            s.setSingleStep(0.5)
            s.setSuffix(" mm")
        self.margin_spin.valueChanged.connect(lambda v: self._set(("print_pdf", "margin_mm"), v))
        self.gap_spin.valueChanged.connect(lambda v: self._set(("print_pdf", "gap_mm"), v))
        form.addRow("Margen", self.margin_spin)
        self.gap_spin.setToolTip("Separación entre boletos")
        form.addRow("Separación", self.gap_spin)
        self.pdf_check = QCheckBox("Generar PDF para imprimir")
        self.pdf_check.toggled.connect(lambda v: self._set(("print_pdf", "enabled"), v))
        form.addRow("", self.pdf_check)
        self.layout_label = QLabel()
        self.layout_label.setWordWrap(True)
        self.layout_label.setStyleSheet("color: palette(placeholder-text);")
        form.addRow("", self.layout_label)
        layout.addWidget(box)

        # --- Zonas de folio ---
        self.zone_widgets = {}
        for zone_name, title in ZONES:
            layout.addWidget(self._build_zone(zone_name, title))
        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(440)

        # Botones inferiores
        self.save_btn = QPushButton("Guardar configuración")
        self.save_btn.clicked.connect(self.save_config)
        self.gen_btn = QPushButton("Generar boletos y PDF")
        self.gen_btn.setDefault(True)
        self.gen_btn.setStyleSheet("QPushButton { font-weight: bold; padding: 8px; }")
        self.gen_btn.clicked.connect(self.generate)
        self.open_folder_btn = QPushButton("Abrir carpeta")
        self.open_folder_btn.clicked.connect(self._open_output)
        self.open_pdf_btn = QPushButton("Abrir PDF")
        self.open_pdf_btn.clicked.connect(self._open_pdf)

        wrapper = QWidget()
        v = QVBoxLayout(wrapper)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(scroll, 1)
        buttons = QVBoxLayout()
        buttons.setContentsMargins(10, 6, 6, 10)
        buttons.addWidget(self.gen_btn)
        buttons.addLayout(self._hbox(self.save_btn, self.open_folder_btn, self.open_pdf_btn))
        v.addLayout(buttons)
        return wrapper

    def _build_zone(self, zone_name: str, title: str) -> QGroupBox:
        box = QGroupBox(title)
        box.setCheckable(True)
        box.toggled.connect(lambda v: self._set(("folio", zone_name, "enabled"), v))
        form = QFormLayout(box)
        w = {"box": box}

        w["x"], w["y"] = pct_spin(), pct_spin()
        w["x"].valueChanged.connect(lambda v: self._set(("folio", zone_name, "center", 0), round(v / 100, 4)))
        w["y"].valueChanged.connect(lambda v: self._set(("folio", zone_name, "center", 1), round(v / 100, 4)))
        form.addRow("Posición X / Y", self._row(w["x"], w["y"]))

        w["size"] = QSpinBox()
        w["size"].setRange(4, 400)
        w["size"].setSuffix(" px")
        w["size"].valueChanged.connect(lambda v: self._set(("folio", zone_name, "font_size"), v))
        w["color"] = ColorButton()
        w["color"].changed.connect(lambda v: self._set(("folio", zone_name, "color"), v))
        form.addRow("Tamaño / color", self._row(w["size"], w["color"]))

        w["font"] = QComboBox()
        w["font"].setMaxVisibleItems(20)
        w["font"].setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        w["font"].setMinimumContentsLength(12)
        for path, label in self.fonts:
            w["font"].addItem(label, path)
        w["font"].currentIndexChanged.connect(
            lambda: self._set(("folio", zone_name, "font"), w["font"].currentData()))
        form.addRow("Fuente", w["font"])

        w["cover"] = QCheckBox("Tapar el número de muestra de la plantilla")
        w["cover"].toggled.connect(lambda v: self._set(("folio", zone_name, "cover_enabled"), v))
        form.addRow("", w["cover"])
        w["box_spins"] = [pct_spin() for _ in range(4)]
        for i, s in enumerate(w["box_spins"]):
            s.valueChanged.connect(lambda v, i=i: self._set(("folio", zone_name, "cover_box", i), round(v / 100, 4)))
        form.addRow("Recuadro X1 / Y1", self._row(*w["box_spins"][:2]))
        form.addRow("Recuadro X2 / Y2", self._row(*w["box_spins"][2:]))
        w["bg"] = ColorButton()
        w["bg"].changed.connect(lambda v: self._set(("folio", zone_name, "background"), v))
        form.addRow("Color del recuadro", w["bg"])
        self.zone_widgets[zone_name] = w
        return box

    def _build_preview(self) -> QWidget:
        panel = QWidget()
        v = QVBoxLayout(panel)
        v.setContentsMargins(6, 10, 10, 10)

        bar = QHBoxLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Hoja de impresión", "page")
        self.mode_combo.addItem("Boleto individual", "ticket")
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        bar.addWidget(self.mode_combo)

        self.prev_btn = QToolButton(text="◀")
        self.next_btn = QToolButton(text="▶")
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setKeyboardTracking(False)
        self.page_total = QLabel()
        self.prev_btn.clicked.connect(lambda: self.page_spin.stepDown())
        self.next_btn.clicked.connect(lambda: self.page_spin.stepUp())
        self.page_spin.valueChanged.connect(lambda: self.schedule_render())
        self.page_caption = QLabel("Hoja")
        for widget in (self.page_caption, self.prev_btn, self.page_spin, self.page_total, self.next_btn):
            bar.addWidget(widget)

        bar.addSpacing(16)
        bar.addWidget(QLabel("Zoom"))
        self.zoom_combo = QComboBox()
        self.zoom_combo.addItem("Ajustar", 0)
        for z in (50, 75, 100, 150, 200, 300):
            self.zoom_combo.addItem(f"{z} %", z)
        self.zoom_combo.currentIndexChanged.connect(lambda: self.schedule_render())
        bar.addWidget(self.zoom_combo)

        self.guides_check = QCheckBox("Guías")
        self.guides_check.setToolTip("Hoja: muestra el margen. Boleto: muestra recuadros y posiciones del folio.")
        self.guides_check.setChecked(True)
        self.guides_check.toggled.connect(lambda: self.schedule_render())
        bar.addWidget(self.guides_check)
        bar.addStretch(1)
        v.addLayout(bar)

        # Herramientas del modo boleto
        self.tool_bar = QWidget()
        tb = QHBoxLayout(self.tool_bar)
        tb.setContentsMargins(0, 0, 0, 0)
        tb.addWidget(QLabel("Clic en el boleto para:"))
        self.click_combo = QComboBox()
        self.click_combo.addItem("— nada —", None)
        self.click_combo.addItem("Mover folio del talón", ("move", "stub"))
        self.click_combo.addItem("Mover folio del cuerpo", ("move", "main"))
        self.click_combo.addItem("Tomar color de la plantilla → recuadro del talón", ("pick", "stub", "background"))
        self.click_combo.addItem("Tomar color de la plantilla → recuadro del cuerpo", ("pick", "main", "background"))
        self.click_combo.addItem("Tomar color de la plantilla → texto del talón", ("pick", "stub", "color"))
        self.click_combo.addItem("Tomar color de la plantilla → texto del cuerpo", ("pick", "main", "color"))
        self.click_combo.currentIndexChanged.connect(self._click_mode_changed)
        tb.addWidget(self.click_combo)
        tb.addStretch(1)
        v.addWidget(self.tool_bar)

        self.preview = PreviewLabel()
        self.preview.clicked.connect(self._preview_clicked)
        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.preview_scroll.setWidget(self.preview)
        self.preview_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: #5b5f66; }")
        v.addWidget(self.preview_scroll, 1)
        self._mode_changed()
        return panel

    def _build_menu(self):
        menu = self.menuBar().addMenu("&Archivo")
        for text, shortcut, slot in (
            ("Abrir configuración…", QKeySequence.Open, self._open_config_dialog),
            ("Guardar configuración", QKeySequence.Save, self.save_config),
            ("Guardar configuración como…", QKeySequence.SaveAs, self._save_as_dialog),
            (None, None, None),
            ("Generar boletos y PDF", QKeySequence("Ctrl+G"), self.generate),
            (None, None, None),
            ("Salir", QKeySequence.Quit, self.close),
        ):
            if text is None:
                menu.addSeparator()
                continue
            action = QAction(text, self)
            action.setShortcut(shortcut)
            action.triggered.connect(slot)
            menu.addAction(action)

    @staticmethod
    def _row(*widgets) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        for widget in widgets:
            h.addWidget(widget, 0 if isinstance(widget, (QLabel, QToolButton)) else 1)
        return w

    @staticmethod
    def _hbox(*widgets) -> QHBoxLayout:
        h = QHBoxLayout()
        for widget in widgets:
            h.addWidget(widget)
        return h

    # ------------------------------ config ------------------------------- #
    @property
    def root(self) -> Path:
        return self.config_path.resolve().parent

    def load_config_file(self, path: Path):
        try:
            cfg = gb.load_config(path) if path.exists() else copy.deepcopy(DEFAULT_CONFIG)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, APP_NAME, f"No se pudo leer {path}:\n{exc}")
            cfg = copy.deepcopy(DEFAULT_CONFIG)
        self.config_path = Path(path).resolve()
        self.cfg = normalize_config(cfg)
        self._populate()
        self._set_dirty(not path.exists())
        self._watch_template()
        self.schedule_render()

    def _populate(self):
        self._loading = True
        try:
            c = self.cfg
            self.template_edit.setText(c["template"])
            self.prefix_edit.setText(c["event_prefix"])
            self.start_spin.setValue(int(c["start_number"]))
            self.end_spin.setValue(int(c["end_number"]))
            self.digits_spin.setValue(int(c["digits"]))
            self.output_edit.setText(c["output_dir"])
            p = c["print_pdf"]
            paper = str(p["paper"]).lower()
            paper = {"carta": "letter", "tabloid": "11x17"}.get(paper, paper)
            self.paper_combo.setCurrentIndex(max(0, self.paper_combo.findData(paper)))
            self.orient_combo.setCurrentIndex(max(0, self.orient_combo.findData(str(p["orientation"]).lower())))
            self.cols_spin.setValue(int(p["columns"]))
            self.rows_spin.setValue(int(p["rows"]))
            self.margin_spin.setValue(float(p["margin_mm"]))
            self.gap_spin.setValue(float(p["gap_mm"]))
            self.pdf_check.setChecked(bool(p["enabled"]))
            for zone_name, _ in ZONES:
                z, w = c["folio"][zone_name], self.zone_widgets[zone_name]
                w["box"].setChecked(bool(z["enabled"]))
                w["x"].setValue(z["center"][0] * 100)
                w["y"].setValue(z["center"][1] * 100)
                w["size"].setValue(int(z["font_size"]))
                w["color"].setColor(z["color"])
                w["bg"].setColor(z["background"])
                w["cover"].setChecked(bool(z["cover_enabled"]))
                for spin, value in zip(w["box_spins"], z["cover_box"]):
                    spin.setValue(value * 100)
                self._select_font(w["font"], z["font"])
        finally:
            self._loading = False
        self._update_info()

    def _select_font(self, combo: QComboBox, path: str):
        key = font_key(path)
        for i in range(combo.count()):
            if font_key(combo.itemData(i)) == key:
                combo.setCurrentIndex(i)
                return
        if path:  # fuente que no está en la lista (otra carpeta): se agrega
            combo.addItem(Path(path).stem, path)
            combo.setCurrentIndex(combo.count() - 1)

    def _set(self, keys: tuple, value):
        if self._loading:
            return
        target = self.cfg
        for k in keys[:-1]:
            target = target[k]
        target[keys[-1]] = value
        self._set_dirty(True)
        self._update_info()
        self.schedule_render()

    def _set_dirty(self, dirty: bool):
        self.dirty = dirty
        self.setWindowTitle(f"{'● ' if dirty else ''}{self.config_path.name} — {APP_NAME}")

    def save_config(self) -> bool:
        try:
            gb.save_config(self.cfg, self.config_path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, APP_NAME, f"No se pudo guardar:\n{exc}")
            return False
        self._set_dirty(False)
        self.statusBar().showMessage(f"Configuración guardada en {self.config_path}", 5000)
        return True

    def _save_as_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Guardar configuración", str(self.config_path), "JSON (*.json)")
        if path:
            # Mantener las rutas relativas apuntando a los mismos archivos.
            old_root = self.root
            self.config_path = Path(path).resolve()
            for key in ("template", "output_dir"):
                self.cfg[key] = self._relative(gb.resolve_path(old_root, self.cfg[key]))
            self._populate()
            self.save_config()

    def _open_config_dialog(self):
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir configuración", str(self.root), "JSON (*.json)")
        if path:
            self.load_config_file(Path(path))

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self, APP_NAME, "Hay cambios sin guardar en la configuración. ¿Guardarlos?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if answer == QMessageBox.Save:
            return self.save_config()
        return answer == QMessageBox.Discard

    def closeEvent(self, event):
        if self._confirm_discard():
            self.preview_thread.quit()
            self.preview_thread.wait(2000)
            event.accept()
        else:
            event.ignore()

    def _relative(self, path: Path) -> str:
        try:
            return Path(path).resolve().relative_to(self.root).as_posix()
        except ValueError:
            return Path(path).resolve().as_posix()

    def _choose_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "Elegir plantilla", str(self.root),
                                              "Imágenes (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if path:
            value = self._relative(Path(path))
            self.template_edit.setText(value)
            self._set(("template",), value)
            self._watch_template()

    def _choose_output(self):
        current = gb.resolve_path(self.root, self.cfg["output_dir"])
        path = QFileDialog.getExistingDirectory(self, "Carpeta de salida", str(current if current.exists() else self.root))
        if path:
            value = self._relative(Path(path))
            self.output_edit.setText(value)
            self._set(("output_dir",), value)

    def _watch_template(self):
        if self.watcher.files():
            self.watcher.removePaths(self.watcher.files())
        path = gb.resolve_path(self.root, self.cfg["template"])
        if path.exists():
            self.watcher.addPath(str(path))

    def _template_changed(self, _path):
        # Al reemplazar el archivo, algunos programas lo borran y lo recrean.
        QTimer.singleShot(300, self._watch_template)
        self.statusBar().showMessage("La plantilla cambió en disco; vista previa actualizada.", 4000)
        self.schedule_render()

    # ------------------------------ info --------------------------------- #
    def _layout_numbers(self):
        """(boletos por hoja, total boletos, hojas, ancho mm, alto mm) o None si hay error."""
        try:
            path = gb.resolve_path(self.root, self.cfg["template"])
            size = TEMPLATES.full(path).size
            slots = gb.page_slots(self.cfg["print_pdf"], size)
        except Exception:
            return None
        count = max(0, int(self.cfg["end_number"]) - int(self.cfg["start_number"]) + 1)
        per_page = len(slots)
        pages = max(1, math.ceil(count / per_page))
        return per_page, count, pages, slots[0][2] / gb.MM_TO_PT, slots[0][3] / gb.MM_TO_PT

    def _update_info(self):
        c = self.cfg
        start, end, digits = int(c["start_number"]), int(c["end_number"]), int(c["digits"])
        if end < start:
            self.range_label.setText("⚠ El folio final debe ser mayor o igual al inicial.")
        else:
            self.range_label.setText(f"{gb.folio_text(c['event_prefix'], start, digits)} … "
                                     f"{gb.folio_text(c['event_prefix'], end, digits)}  ·  {end - start + 1} boletos")
        numbers = self._layout_numbers()
        if numbers is None:
            self.layout_label.setText("⚠ Revisa la plantilla, los márgenes y la separación.")
            return
        per_page, count, pages, w_mm, h_mm = numbers
        self.layout_label.setText(f"{per_page} boletos por hoja · {pages} hojas · "
                                  f"cada boleto mide {w_mm:.0f} × {h_mm:.0f} mm")
        self._update_page_range()

    def _update_page_range(self):
        numbers = self._layout_numbers()
        if numbers is None:
            return
        per_page, count, pages, *_ = numbers
        maximum = pages if self._mode() == "page" else max(1, count)
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(maximum)
        self.page_spin.blockSignals(False)
        self.page_total.setText(f"de {maximum}")

    # ---------------------------- vista previa --------------------------- #
    def _mode(self) -> str:
        return self.mode_combo.currentData()

    def _mode_changed(self):
        ticket = self._mode() == "ticket"
        self.page_caption.setText("Boleto" if ticket else "Hoja")
        self.tool_bar.setVisible(ticket)
        self._click_mode_changed()
        if self.cfg:
            self.page_spin.setValue(1)
            self._update_page_range()
        self.schedule_render()

    def _click_mode_changed(self):
        active = self._mode() == "ticket" and self.click_combo.currentData() is not None
        self.preview.click_enabled = active
        self.preview.setCursor(QCursor(Qt.CrossCursor if active else Qt.ArrowCursor))

    def schedule_render(self):
        if self.cfg:
            self.render_timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.zoom_combo.currentData() == 0:
            self.schedule_render()

    def _render_now(self):
        viewport = self.preview_scroll.viewport().size()
        dpr = self.devicePixelRatioF()
        zoom = self.zoom_combo.currentData()
        params = {"cfg": copy.deepcopy(self.cfg), "root": self.root, "mode": self._mode(),
                  "guides": self.guides_check.isChecked(), "dpr": dpr}
        avail_w, avail_h = max(50, viewport.width() - 40), max(50, viewport.height() - 40)
        try:
            if params["mode"] == "page":
                page_w, page_h = gb.page_size(self.cfg["print_pdf"])
                if zoom == 0:
                    px_per_pt = min(avail_w / page_w, avail_h / page_h)
                else:
                    px_per_pt = 96 / 72 * zoom / 100  # 100 % ≈ tamaño real en pantalla
                params["px_per_pt"] = px_per_pt * dpr
                params["page"] = self.page_spin.value() - 1
            else:
                full = TEMPLATES.full(gb.resolve_path(self.root, self.cfg["template"]))
                if zoom == 0:
                    width = min(avail_w, avail_h * full.width / full.height)
                else:
                    width = full.width * zoom / 100 / dpr
                params["width"] = round(width * dpr)
                params["number"] = int(self.cfg["start_number"]) + self.page_spin.value() - 1
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return
        self._req += 1
        self.preview_worker.latest = self._req
        self.request_render.emit(self._req, params)

    def _on_preview(self, request_id: int, image: QImage, info: dict):
        if request_id != self._req:
            return
        dpr = self.devicePixelRatioF()
        self._last_info = info
        if self._mode() == "ticket" and self.guides_check.isChecked():
            self._draw_ticket_guides(image)
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(dpr)
        self.preview.setPixmap(pixmap)
        self.statusBar().clearMessage() if self.statusBar().currentMessage().startswith("⚠") else None

    def _draw_ticket_guides(self, image: QImage):
        w, h = image.width(), image.height()
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        colors = {"stub": QColor("#00E5FF"), "main": QColor("#FFD600")}
        for zone_name, _ in ZONES:
            z = self.cfg["folio"][zone_name]
            if not z["enabled"]:
                continue
            pen = QPen(colors[zone_name], max(1.0, w / 900))
            pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            if z["cover_enabled"]:
                x1, y1, x2, y2 = z["cover_box"]
                painter.drawRect(QRectF(x1 * w, y1 * h, (x2 - x1) * w, (y2 - y1) * h))
            pen.setStyle(Qt.SolidLine)
            painter.setPen(pen)
            cx, cy, r = z["center"][0] * w, z["center"][1] * h, max(6.0, w / 120)
            painter.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
            painter.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))
        painter.end()

    def _on_preview_error(self, request_id: int, message: str):
        if request_id == self._req:
            self._show_error(message)

    def _show_error(self, message: str):
        self.preview.setPixmap(QPixmap())
        self.preview.setText(f"<div style='color:white; font-size:14px'>No se puede mostrar la vista previa:<br>{message}</div>")
        self.statusBar().showMessage(f"⚠ {message}")

    def _preview_clicked(self, fx: float, fy: float):
        action = self.click_combo.currentData()
        if not action:
            return
        zone_name = action[1]
        w = self.zone_widgets[zone_name]
        if action[0] == "move":
            w["x"].setValue(fx * 100)
            w["y"].setValue(fy * 100)
            return
        # Tomar color: promedio 5×5 de la plantilla original (sin folios encima).
        try:
            full = TEMPLATES.full(gb.resolve_path(self.root, self.cfg["template"]))
        except Exception as exc:  # noqa: BLE001
            self._show_error(str(exc))
            return
        px, py = round(fx * (full.width - 1)), round(fy * (full.height - 1))
        crop = full.crop((max(0, px - 2), max(0, py - 2), min(full.width, px + 3), min(full.height, py + 3)))
        pixels = list(crop.getdata())
        avg = tuple(sum(p[i] for p in pixels) // len(pixels) for i in range(3))
        color = "#%02X%02X%02X" % avg
        button = w["bg"] if action[2] == "background" else w["color"]
        button.setColor(color)
        button.changed.emit(color)
        self.statusBar().showMessage(f"Color tomado: {color}", 4000)

    # ------------------------------ generar ------------------------------ #
    def generate(self):
        if not self.gen_btn.isEnabled():
            return
        if int(self.cfg["end_number"]) < int(self.cfg["start_number"]):
            QMessageBox.warning(self, APP_NAME, "El folio final debe ser mayor o igual al inicial.")
            return
        if self.dirty:
            answer = QMessageBox.question(
                self, APP_NAME, "¿Guardar también la configuración actual antes de generar?",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if answer == QMessageBox.Cancel:
                return
            if answer == QMessageBox.Yes and not self.save_config():
                return
        self.gen_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.gen_thread = QThread(self)
        self.gen_worker = GenerateWorker(copy.deepcopy(self.cfg), self.root)
        self.gen_worker.moveToThread(self.gen_thread)
        self.gen_thread.started.connect(self.gen_worker.run)
        self.gen_worker.progress.connect(self._on_progress)
        self.gen_worker.finished.connect(self._on_generated)
        self.gen_worker.failed.connect(self._on_generate_failed)
        for signal in (self.gen_worker.finished, self.gen_worker.failed):
            signal.connect(self.gen_thread.quit)
        self.gen_thread.start()

    def _on_progress(self, stage: str, done: int, total: int):
        self.progress.setMaximum(total)
        self.progress.setValue(done)
        self.progress.setFormat(f"{stage}: {done}/{total}")
        self.statusBar().showMessage(f"Generando {stage.lower()}… {done} de {total}")

    def _on_generated(self, result: dict):
        self.gen_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.last_pdf = result["pdf"]
        message = f"Se generaron {result['count']} boletos en:\n{result['output_dir']}"
        if result["pdf"]:
            message += f"\n\nPDF para imprimir:\n{result['pdf']}"
        self.statusBar().showMessage(f"Listo: {result['count']} boletos generados.", 8000)
        box = QMessageBox(QMessageBox.Information, APP_NAME, message, QMessageBox.Close, self)
        if result["pdf"]:
            open_btn = box.addButton("Abrir PDF", QMessageBox.AcceptRole)
        else:
            open_btn = None
        box.exec()
        if open_btn is not None and box.clickedButton() is open_btn:
            self._open_pdf()

    def _on_generate_failed(self, message: str):
        self.gen_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.statusBar().showMessage(f"⚠ Error al generar: {message}")
        QMessageBox.critical(self, APP_NAME, f"No se pudieron generar los boletos:\n{message}")

    def _open_output(self):
        folder = gb.resolve_path(self.root, self.cfg["output_dir"])
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    def _open_pdf(self):
        pdf = Path(self.last_pdf) if self.last_pdf else None
        if pdf is None or not pdf.exists():
            c = self.cfg
            d = int(c["digits"])
            pdf = gb.resolve_path(self.root, c["output_dir"]) / (
                f"boletos_{c['event_prefix']}_{int(c['start_number']):0{d}d}-{int(c['end_number']):0{d}d}.pdf")
        if pdf.exists():
            os.startfile(pdf)
        else:
            QMessageBox.information(self, APP_NAME, "Todavía no existe el PDF con esta configuración.\n"
                                                    "Usa «Generar boletos y PDF» primero.")


def main():
    if sys.platform == "win32":
        try:  # icono propio en la barra de tareas
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GeneradorBoletos.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
