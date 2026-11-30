# Operación diaria

## Rutina para un video nuevo (resumen)

1. **Idea:** `nvn importar relato.txt --texto` (o el Excel de Chat Z). Desde el celular, en la
   hoja: elige **Estilo** y pon **Estado = Aprobada**.
2. **Brief:** con `nvn trabajar` encendido se crea la carpeta del caso en Drive. En el PC:
   `nvn abrir NVN-0007` y abre `brief_editorial.md`. Pega **todo** su contenido en Claude
   (chat, Code, lo que uses) y pídele el `expediente.json`.
3. **Recibir la respuesta de Claude:** pega su respuesta completa en un archivo `.txt` y
   ejecuta `nvn expediente NVN-0007 "C:\ruta\respuesta.txt"`. Deja listos `guion_voz.txt`
   (para ElevenLabs), `prompts.md` (para Gemini) y `descripcion.txt`, y avisa de alertas
   (sensible, permiso pendiente, anonimato).
4. **Voz e imágenes (a mano):** ElevenLabs con `guion_voz.txt` → mp3. Gemini con los
   prompts de `prompts.md` → imágenes (nómbralas con el número de escena: `plano01`, `01`,
   `e01`…) y descárgalas en un zip.
5. **Entregar los materiales:**
   `nvn materiales NVN-0007 --audio "C:\ruta\voz.mp3" --imagenes "C:\ruta\imagenes.zip"`.
   Si regeneras algunas imágenes, vuelve a ejecutarlo con el zip nuevo: reemplazan a las anteriores.
6. **Automático:** render → ajuste ≤ 100 MB → portada → Drive → aviso por Telegram.
   Revisas y publicas desde el celular; luego **Estado = Publicada**.

En Windows antepone `.\.venv\Scripts\` a `nvn` (o activa el entorno con
`.\.venv\Scripts\Activate.ps1`).

## Encender / pausar un equipo

```powershell
nvn trabajar          # deja el equipo tomando trabajos (uno a la vez); Ctrl+C para salir
nvn pausar            # este equipo deja de tomar trabajos NUEVOS (termina el actual)
nvn activar
```

Desde el celular: hoja **Equipos** → columna **Activo** = FALSE / TRUE.
Si los dos están activos procesan expedientes distintos. Si ambos están apagados, los
casos quedan esperando en el tablero.

## 1. Historias → selección → aprobación

```powershell
nvn importar exportacion_chatz.xlsx        # o .csv; reimportar no duplica
nvn importar relatos.txt --texto           # relatos pegados, separados por una línea con ---
nvn proponer -n 5                          # selección corta → datos/seleccion_corta.md
```

En el celular: lee **Relato** y **Respuestas**, revisa **Gancho**, **Detalles**,
**Evidencia** (Testimonio / Coincidencia entre comentarios / Dato verificado). Filas en
amarillo: sensibles o con permiso pendiente. Para aprobar: elige **Estilo** y pon
**Estado = Aprobada**.

## 2. Preparación editorial

El trabajador crea `NVN Producción/casos/NVN-0007/` con `relato_original.md` y
`brief_editorial.md` (plantilla NVN + relato citado como dato).

- Con `editorial.comando` configurado (Claude Code, Codex…): se genera solo.
- Sin él: abre la carpeta del caso con Antigravity, Claude Code o Codex y pídele
  "sigue brief_editorial.md". Debe dejar `expediente.json`. Luego `nvn subir NVN-0007`.

Del expediente salen `guion_voz.txt`, `prompts.md`, `descripcion.txt`, `portada_texto.txt`.

## 3. Materiales

- Audio: ElevenLabs automático, o deja tu MP3 en `audio/narracion.mp3`.
- Imágenes: genera con Gemini/Antigravity usando `prompts.md` y guárdalas en
  `imagenes/` con el id de escena (`e01.png`, `e02.png`…; también vale `01.png`).
  Estilo "Imágenes + voxel de fondo": además `imagenes/fondo_voxel.png`.
- Portada propia (opcional): `portada.jpg` en la carpeta del caso.

Puedes subirlas directo a la carpeta de Drive (desde el celular) o dejarlas en la copia
local y ejecutar `nvn subir NVN-0007`. Cuando está todo, el caso pasa solo a
**Lista para render**. La columna **Falta** dice qué falta.

## 4. Render → entrega → aviso (automático)

Render según `render.motor` en `config.toml`:

- `motor = "reel"` + `reel_dir = "…/REEL"`: usa tu kit. **Imágenes** → `reel.py` (un
  audio, una imagen por escena, subtítulos). **Voxel con director** → `construir.py` con
  `director/guion.json` (necesita Node y la skill hyperframes; tarda 20–40 min).
  **Imágenes + voxel de fondo** → render interno (el kit no lo cubre todavía).
- `motor = "interno"`: render básico de respaldo, sin subtítulos.

Después: render → ajuste a ≤ 95.000.000 bytes (máximo
100.000.000) → validación → portada → subida a `entrega/<intento>/` → la cola confirma los
tres archivos → **Lista para publicar** → Telegram con título, enlace y descripción.

## Retomar un expediente

```powershell
nvn estado                 # resumen: estado, etapa, quién lo tiene, qué falta, errores
nvn estado NVN-0007        # detalle
nvn abrir NVN-0007         # baja la carpeta del caso a este equipo (para editar)
nvn subir NVN-0007         # sube tus cambios
nvn trabajar --caso NVN-0007   # avanza solo ese caso todo lo posible
```

Si un equipo se suspende o se apaga, su reserva vence (15 min por defecto) y el otro
retoma. Lo ya completado se reutiliza: audio, imágenes y el MP4 final validado (que queda
en Drive en `render/<intento>/video.mp4`).

## Errores

Filas en rojo = requieren intervención; el texto está en **Error** y el historial en la
hoja **Intentos**. Corrige y borra la celda **Error** (o `nvn reintentar NVN-0007`).
Si solo falló el aviso: `nvn reintentar NVN-0007 --etapa aviso` (no re-renderiza ni re-sube).

## Caso ya renderizado (sin pasar por la preparación)

```powershell
nvn caso-existente --video "C:\videos\reel_incendio_canete.mp4" --titulo "Incendio en Cañete" --descripcion-archivo desc.txt
nvn trabajar --caso NVN-0001
```

## Publicado

En el celular: **Estado = Publicada** (o `nvn publicada NVN-0007`).
