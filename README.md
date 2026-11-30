# NVN — flujo de producción de videos de Nadie Vio Nada

Eliges la historia desde el celular → el sistema prepara los materiales → cualquiera de
tus dos computadores lo renderiza → recibes en Telegram el enlace privado de Drive con
`video.mp4` (≤ 100.000.000 bytes), `portada.jpg` y `descripcion.txt`.

```
Candidata → Aprobada → Preparando → Lista para render → Renderizando → Lista para publicar → Publicada
              (tú)       preparar      materiales          render          entrega + aviso        (tú)
```

| Pieza | Dónde |
|---|---|
| Tablero (lo usas desde el celular) | Google Sheets "NVN Producción" |
| Cola y reservas exclusivas | Apps Script (`apps_script/`) |
| Insumos y entregas | Google Drive, carpeta `NVN Producción/casos/<ID>/` |
| Trabajador (mismo código en ambos equipos) | `nvn trabajar` (`nvn/`) |
| Plantilla editorial única + salida estructurada | `plantillas/nvn/` |

- **Para Claude Code:** [CLAUDE.md](CLAUDE.md) — el usuario conversa y Claude Code ejecuta todo.
- Instalar en los dos computadores: [docs/INSTALACION.md](docs/INSTALACION.md)
- Conectar cuentas (Sheets/Apps Script, Drive, Telegram, ElevenLabs): [docs/CONECTAR_CUENTAS.md](docs/CONECTAR_CUENTAS.md)
- Uso diario, pausar equipos, retomar casos: [docs/OPERACION.md](docs/OPERACION.md)
- Qué está probado y qué requiere prueba real: [docs/VERIFICACION.md](docs/VERIFICACION.md)

Pruebas: `python -m pytest` y `node --test tests/*.test.js`.

Las imágenes `.png/.jpg/.gif` de la raíz son material previo del repositorio y no se usan en el flujo.
