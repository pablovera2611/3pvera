# Instalación idéntica en el PC de la casa y la laptop

Ambos equipos ejecutan **el mismo commit** del repositorio y **las mismas versiones**
de dependencias (`requirements.txt` fija versiones). Solo cambian, en
`~/.nvn/config.toml`: nombre del equipo, rutas locales y ajustes de rendimiento.

## 1. Requisitos (una vez por equipo)

Windows (PowerShell, en la carpeta donde guardas proyectos):

```powershell
git clone https://github.com/pablovera2611/3pvera.git
cd 3pvera
powershell -ExecutionPolicy Bypass -File scripts\instalar.ps1 -Equipo pc-casa
```

En la laptop, lo mismo con `-Equipo laptop`. El script instala con `winget` lo que falte
(Python 3.12, FFmpeg, Node.js LTS, Git), crea `.venv`, instala las dependencias fijas y
deja `%USERPROFILE%\.nvn\config.toml` y `secretos.toml` para completar.

macOS / Linux: `bash scripts/instalar.sh laptop`.

## 2. Completar la configuración

1. `~/.nvn/secretos.toml`: tokens (ver [CONECTAR_CUENTAS.md](CONECTAR_CUENTAS.md)).
2. `~/.nvn/config.toml`: `cola.url`, `elevenlabs.voice_id`, y si tienes render propio,
   `render.comando` + `render.directorio`.
3. Rendimiento por equipo (lo único que debería diferir):
   - PC de la casa: `video.preset = "slow"`.
   - Laptop: `video.preset = "medium"` (o `"fast"` si se calienta).
4. Conectar Drive en cada equipo (abre el navegador una vez):

```powershell
.\.venv\Scripts\nvn conectar-drive
```

5. Verificar:

```powershell
.\.venv\Scripts\nvn verificar
```

## 3. Mantener ambos equipos iguales

Antes de trabajar (lo hace solo `scripts\iniciar_trabajador.cmd`):

```powershell
git pull --ff-only
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Si cambias el código en un equipo, haz `git commit` + `git push` y el otro lo recibe con
`git pull`. Los casos no viven en el repositorio: viven en Drive con rutas relativas, así
que un caso guardado en un equipo se abre igual en el otro (`nvn abrir NVN-0007`).

## 4. Arranque automático (opcional)

Windows: `Win+R` → `shell:startup` → acceso directo a `scripts\iniciar_trabajador.cmd`.
