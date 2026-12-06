# Generador de boletos numerados

Crea en minutos todos los boletos de tu rifa, sorteo o evento, cada uno con su **folio único** (por ejemplo `RF6-0001`, `RF6-0002`…), y obtén un **PDF listo para imprimir**.

El mismo folio aparece en el **cuerpo del boleto** y en el **talón desprendible**, para que puedas llevar el control de quién tiene cada número.

**¿Qué obtienes?**

- Una imagen PNG por cada boleto.
- Un PDF con varios boletos por hoja, listo para la imprenta o tu impresora.
- Una ventana con vista previa para acomodar los folios sin tocar código.

![Ventana del generador de boletos con la vista previa de la hoja de impresión](docs/captura.png)

---

## Inicio rápido (5 pasos)

1. **Descarga el proyecto:** en GitHub, pulsa el botón verde **Code → Download ZIP** y descomprímelo en una carpeta.
2. **Instala Python** 3.10 o posterior desde [python.org](https://www.python.org/downloads/). En Windows, marca la casilla **“Add Python to PATH”** durante la instalación.
3. **Instala las dependencias:** abre una terminal dentro de la carpeta del proyecto y ejecuta:

   ```bash
   pip install -r requirements.txt
   ```

4. **Abre el programa:**

   ```bash
   py src/interfaz.py          # Windows
   python3 src/interfaz.py     # macOS / Linux
   ```

5. Escribe el prefijo y el rango de folios, revisa la vista previa y pulsa **Generar boletos y PDF**. ¡Listo! Tus boletos aparecen en la carpeta `salida/`.

> **¿No sabes abrir una terminal en la carpeta?** En Windows, abre la carpeta del proyecto, haz clic en la barra de direcciones, escribe `cmd` y pulsa Enter.

---

## Usar la ventana del programa

| Zona | Para qué sirve |
|------|----------------|
| **Panel izquierdo** | Elegir la plantilla, el prefijo, el rango de folios, la carpeta de salida, el tamaño de hoja y la posición, fuente y color de cada folio. |
| **Vista previa → Hoja de impresión** | Muestra cada hoja tal como saldrá en el PDF. |
| **Vista previa → Boleto individual** | Sirve para ajustar el folio. En **«Clic en el boleto para»** puedes **mover** el folio o **tomar un color** de la plantilla haciendo clic sobre ella. |
| **Generar boletos y PDF** (`Ctrl+G`) | Crea todos los PNG y el PDF. |
| **Guardar configuración** (`Ctrl+S`) | Guarda tus ajustes en `config.json` para la próxima vez. |
| **Abrir carpeta / Abrir PDF** | Te lleva directo al resultado. |

Si reemplazas la imagen de la plantilla, la vista previa se actualiza sola.

---

## Usarlo para tu propio evento

1. **Cambia el diseño:** sustituye `plantillas/plantilla_boleto.png` por el arte de tu evento (o elige otra imagen desde el panel izquierdo).
2. **Cambia el prefijo:** por ejemplo `EVT27` para que los folios sean `EVT27-0001`, `EVT27-0002`…
3. **Elige el rango:** del folio inicial al final (por ejemplo, del 1 al 500).
4. **Acomoda los folios:** en *Boleto individual*, haz clic donde quieres que aparezca el número.
5. **Guarda** la configuración y **genera**.

> Si tu nueva plantilla tiene otro tamaño o distribución, revisa la posición de los folios en la vista previa antes de generar.

---

## Imprimir

Por defecto se crea un PDF **A4 horizontal con 8 boletos por hoja** (2 columnas × 4 filas). Desde el programa puedes cambiar:

- **Papel:** A4, carta (`letter`) o tabloide (`11x17`).
- **Orientación:** horizontal o vertical.
- **Columnas × filas**, **margen** y **separación** entre boletos (en milímetros).

**Antes de imprimir todo el tiraje**, imprime una hoja de prueba y pide a la imprenta que confirme el tamaño final de cada boleto, el sangrado y las marcas de corte.

---

## Preguntas frecuentes

**Necesito más boletos después de haber impreso los primeros. ¿Se repetirán los números?**
No, si continúas el rango. Por ejemplo, si ya imprimiste del 1 al 500, genera ahora del 501 al 1000.

**`pip` o `py` no se reconocen como comando.**
Python no quedó en el PATH. Reinstálalo marcando **“Add Python to PATH”**, o prueba con `python -m pip install -r requirements.txt`.

**El folio no se ve con la fuente correcta en macOS o Linux.**
La fuente por defecto es Impact de Windows. Elige otra fuente `.ttf` de tu equipo en el campo **Fuente** de cada folio.

**¿El código de barras de la plantilla sirve para escanear en la entrada?**
No. El código de barras de la plantilla de ejemplo es **solo decorativo** y es el mismo en todos los boletos. El folio sí es único. Si necesitas control de acceso con escáner, hace falta generar un código de barras o QR único por folio y validarlo contra la lista de boletos vendidos.

---

## Para usuarios avanzados

<details>
<summary><strong>Generar desde la terminal (sin ventana)</strong></summary>

```bash
py src/generar_boletos.py                                  # usa config.json
py src/generar_boletos.py --start 501 --end 1000 --prefix RF6
py src/generar_boletos.py --config otro_evento.json --output boletos_evento
```

| Opción | Qué hace |
|--------|----------|
| `--config` | Archivo de configuración a usar (por defecto, el `config.json` de la raíz del proyecto). |
| `--start` / `--end` | Folio inicial y final. |
| `--prefix` | Prefijo del folio. |
| `--output` | Carpeta donde se guardan los boletos. |

En macOS / Linux usa `python3` en lugar de `py`.
</details>

<details>
<summary><strong>Editar <code>config.json</code> a mano</strong></summary>

```json
"event_prefix": "RF6",
"start_number": 1,
"end_number": 500,
"digits": 4
```

Esto produce folios de `RF6-0001` a `RF6-0500`.

Las posiciones son **proporciones de la imagen** (de `0.0` a `1.0`, donde `0.5` es el centro):

- `folio.stub.center`: centro del folio en el talón.
- `folio.stub.cover_box`: rectángulo que tapa el folio de muestra que trae la plantilla.
- `folio.main.center`: centro del folio en el cuerpo del boleto.
- En cada zona (`stub`, `main`) también puedes usar `font` (ruta a un `.ttf`), `font_size` (en píxeles de la imagen), `color`, `background` (color del recuadro), `cover_enabled` y `enabled`.

En `print_pdf` puedes cambiar `paper`, `orientation`, `columns`, `rows`, `margin_mm` y `gap_mm`.
</details>

<details>
<summary><strong>Crear el ejecutable para Windows (<code>GeneradorBoletos.exe</code>)</strong></summary>

Así puedes compartir el programa con personas que no tienen Python instalado:

```bash
py -m pip install pyinstaller
py -m PyInstaller --noconfirm --onefile --windowed --name GeneradorBoletos --icon assets/icono.ico --add-data "assets/icono.ico;assets" --distpath . src/interfaz.py
```

Se crea `GeneradorBoletos.exe` en la carpeta del proyecto. Debe quedarse junto a `config.json` y la carpeta `plantillas/`, porque lee y guarda la configuración de su misma carpeta.
</details>

---

## Archivos del proyecto

```
generador_boletos/
├── config.json        Tus ajustes: prefijo, folios, posiciones, colores y hoja de impresión
├── requirements.txt   Librerías de Python necesarias
├── README.md          Esta guía
├── src/               Código del programa
│   ├── interfaz.py          Programa con ventana y vista previa
│   └── generar_boletos.py   Generador (también funciona desde la terminal)
├── plantillas/        Diseños de boleto; pon aquí el de tu evento
│   └── plantilla_boleto.png
├── assets/            Icono del programa
├── docs/              Documento técnico detallado (.pdf y .docx)
└── salida/            Se crea sola con los PNG y el PDF generados
```
