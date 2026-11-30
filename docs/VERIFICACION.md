# Qué quedó verificado y qué requiere prueba real

Ejecutar: `python -m pytest -q` y `node --test tests/*.test.js` (34 pruebas).

## Verificado con pruebas automáticas (servicios simulados)

| Requisito | Prueba |
|---|---|
| MP4 sobre el límite queda bajo 100.000.000 bytes, H.264/AAC, 1080×1920, conserva fps | `test_media.py::test_mp4_sobre_el_limite_queda_bajo_100mb` (121.746.446 → 86.781.668 bytes, dos pasadas) |
| Último recurso 720×1280 y registro de la reducción | `test_bitrate_insuficiente_para_1080_baja_a_720` |
| Validación: sin audio, sobrepeso o archivo dañado → rechazo | `test_validacion_rechaza_sin_audio_y_sobrepeso` |
| Portada desde fotograma con plantilla NVN, o la existente | `test_portada_generada_desde_fotograma_y_existente` |
| Dos equipos tomando el mismo caso a la vez: solo uno reserva (15 rondas concurrentes) | `test_flujo.py::test_dos_equipos_toman_el_mismo_caso_a_la_vez`, `core.test.js` |
| Reserva vencida → el otro equipo retoma; el que vuelve no entrega ni avisa; su carpeta queda `_invalido_` | `test_vencimiento_y_entrega_tardia_rechazada` |
| Entrega solo si los 3 archivos están en la carpeta del intento válido y el video ≤ 100 MB | `core.test.js` (entrega) |
| Fallo de aviso: se reintenta solo el aviso, sin re-render ni re-subida | `test_fallo_de_aviso_se_reintenta_sin_render` |
| Importación CSV con hilos, dedupe al reimportar, relatos pegados, permiso pendiente, texto con forma de instrucción marcado | `test_importar_deduplicar_hilos_y_seleccion` |
| Circuito completo con dos equipos: aprobar → preparar (herramienta editorial simulada) → esperar materiales → el otro equipo continúa → render interno → entrega → aviso → publicada | `test_flujo_completo_dos_equipos` |
| Ingreso manual: respuesta de Claude pegada, audio de ElevenLabs, zip de Gemini (planoNN, basura dentro, regeneración que reemplaza, nombres sin número rechazados) | `test_materiales.py` |
| `nvn entregar`: un MP4 ya hecho → peso, portada, Drive y aviso en un solo comando | `test_flujo.py::test_entregar_un_video_ya_hecho_en_un_solo_paso` |
| Pausa por equipo; aprobada sin estilo pide intervención | `core.test.js` |
| Instalación limpia desde `requirements.txt` y `scripts/instalar.sh` | manual en contenedor Linux |

Simulados: la cola corre el **mismo `Core.js`** de Apps Script en Node; Drive es una
carpeta local; el aviso se escribe en un archivo.

## Requiere prueba real (faltan credenciales)

1. **Apps Script / Sheets**: `Code.js` (lectura/escritura de hojas, `LockService`,
   `DriveApp`) no se ejecutó en Google. Prueba: `configurar()`, implementar, `nvn verificar`.
2. **Drive API** (`AlmacenGoogle`): OAuth, subida reanudable, md5. Prueba: `nvn conectar-drive`
   y la primera entrega de un caso existente.
3. **Telegram**: envío real.
4. **ElevenLabs**: generación real con tu `voice_id`.
5. **Tu kit REEL real** (`render.motor = "reel"`): el adaptador se probó contra un kit
   simulado que respeta el contrato leído de tu `reel.py` y `construir.py` (carpetas,
   argumentos, rutas de salida, `construir.py` que sale con código 0 aunque falle). Falta
   ejecutarlo con tu REEL real: `nvn verificar` revisa la instalación y el primer reel
   confirma. El estilo "imágenes + voxel de fondo" no tiene motor en REEL: usa el interno.
6. **Windows**: los scripts y rutas están pensados para Windows, pero las pruebas
   corrieron en Linux.
