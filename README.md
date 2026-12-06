# Generador reutilizable de boletos numerados

Este proyecto genera boletos PNG con folios consecutivos y un PDF de impresión.
El mismo folio aparece en el cuerpo del boleto y en el talón desprendible.

## 1. Requisitos

Instala Python 3.10 o posterior. En la terminal, dentro de esta carpeta, ejecuta:

```bash
pip install -r requirements.txt
```

## 2. Archivos

- `plantilla_boleto.png`: diseño base que puedes sustituir por el arte de otro evento.
- `config.json`: prefijo, rango de folios, posiciones, tamaño de letra y acomodo de impresión.
- `generar_boletos.py`: generador.
- `salida/`: se crea automáticamente con los PNG y el PDF.

## 3. Configurar el evento

Abre `config.json` y modifica, por ejemplo:

```json
"event_prefix": "RF6",
"start_number": 1,
"end_number": 500,
"digits": 4
```

Esto produce folios `RF6-0001` a `RF6-0500`.

Para otro evento cambia el prefijo, por ejemplo `EVT27`, y reemplaza `plantilla_boleto.png`.

## 4. Generar

Windows:

```bash
py generar_boletos.py
```

macOS / Linux:

```bash
python3 generar_boletos.py
```

También puedes sobrescribir la configuración desde la terminal:

```bash
py generar_boletos.py --start 501 --end 1000 --prefix RF6
```

## Interfaz gráfica (Windows)

Haz doble clic en **`GeneradorBoletos.exe`** (o ejecuta `py interfaz.py`). Lee y guarda el `config.json` de su misma carpeta.

- **Panel izquierdo:** plantilla, prefijo, rango de folios, carpeta de salida, hoja de impresión y posición, fuente y colores de cada folio.
- **Vista previa:** *Hoja de impresión* muestra cada hoja tal como saldrá en el PDF. *Boleto individual* sirve para ajustar el folio: en «Clic en el boleto para» puedes mover un folio o tomar un color de la plantilla haciendo clic sobre ella.
- **Generar boletos y PDF** (Ctrl+G) crea los PNG y el PDF. **Guardar configuración** (Ctrl+S) escribe `config.json`.
- Si reemplazas la imagen de la plantilla, la vista previa se actualiza sola.

Para volver a crear el ejecutable después de cambiar el código:

```bash
py -m pip install pyinstaller
py -m PyInstaller --noconfirm --onefile --windowed --name GeneradorBoletos --icon icono.ico --add-data "icono.ico;." --distpath . interfaz.py
```

## 5. Ajustar dónde aparece el folio

En `config.json`, las posiciones son proporciones de la imagen (de 0.0 a 1.0):

- `folio.stub.center`: centro del folio en el talón.
- `folio.stub.cover_box`: rectángulo que tapa el folio de muestra que ya viene en la imagen.
- `folio.main.center`: centro del folio en el cuerpo del boleto.
- En cada zona (`stub`, `main`) también puedes poner `font` (ruta a un .ttf), `font_size`, `color`, `background` (color del recuadro), `cover_enabled` y `enabled`.

Si cambias por una plantilla con otras dimensiones o distribución, ajusta estas coordenadas.
`font_size` está expresado en píxeles de la imagen base.

## 6. PDF para imprenta

Por defecto crea un PDF A4 horizontal con 8 boletos por hoja (2 columnas × 4 filas).
Puedes cambiar `paper` (`A4`, `letter`/`carta`, `11x17`/`tabloid`), `orientation`, `columns`, `rows`, `margin_mm` y `gap_mm` dentro de `print_pdf`.

Pide a la imprenta que confirme el tamaño final de cada boleto, el sangrado y las marcas de corte antes de imprimir el tiraje.

## Nota sobre el código de barras

El código de barras ilustrado en la plantilla original es decorativo y se repite. El folio sí se genera de forma única.
Si necesitas control de acceso mediante escáner, debe generarse un código de barras o QR único por folio y validarse contra una lista de boletos vendidos.
