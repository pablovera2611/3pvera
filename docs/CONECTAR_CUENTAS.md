# Conectar las cuentas

Todo lo secreto va en `~/.nvn/secretos.toml` de cada equipo (fuera del repositorio).

## 1. Tablero + cola (Google Sheets + Apps Script) — una sola vez

1. En Google Drive crea una hoja de cálculo vacía llamada **NVN Producción**.
2. Extensiones → Apps Script. Crea tres archivos con el contenido de
   `apps_script/Core.js`, `apps_script/Code.js` y (Configuración del proyecto →
   "Mostrar archivo de manifiesto") `apps_script/appsscript.json`.
3. Elige la función `configurar` → Ejecutar → acepta los permisos. Crea las hojas
   Tablero, Intentos, Equipos e Historial, las listas desplegables y el token.
   Copia el token del registro de ejecución (`NVN_TOKEN`) a `secretos.toml`:
   ```toml
   [cola]
   token = "..."
   ```
4. Implementar → Nueva implementación → Tipo: **Aplicación web** →
   Ejecutar como: **Yo** · Quién tiene acceso: **Cualquier usuario**. Copia la URL
   (termina en `/exec`) a `config.toml` → `[cola] url`. La URL sola no basta: sin el
   token la cola rechaza todo.
5. Al actualizar el código de Apps Script: Implementar → Gestionar implementaciones →
   editar → Versión nueva (la URL se mantiene).

En el celular, abre la hoja con la app de Google Sheets. Columnas que tocas tú:
**Estado** (Aprobada / Publicada / Descartada), **Estilo**, **Error** (bórralo para
reintentar), **Permiso**, **Notas**. En la hoja **Equipos**, la columna **Activo**
(TRUE/FALSE) pausa o activa cada computador.

## 2. Google Drive (API) — una vez por cuenta, luego en cada equipo

1. https://console.cloud.google.com → proyecto nuevo "NVN".
2. APIs y servicios → Biblioteca → habilita **Google Drive API**.
3. Pantalla de consentimiento OAuth → Externo → agrega tu correo como usuario de
   prueba → **Publicar la app** (estado "En producción"; si queda en "Prueba", el
   acceso vence cada 7 días). Verás el aviso "Google no verificó esta app": es tu
   propia app, continúa.
4. Credenciales → Crear → ID de cliente OAuth → **App de escritorio** → descarga el
   JSON y guárdalo como `~/.nvn/cliente_oauth.json` en **ambos** equipos.
5. En cada equipo: `nvn conectar-drive`. Crea la carpeta privada **NVN Producción** en
   tu Drive (sin compartir).

## 3. Telegram (aviso al celular)

1. En Telegram habla con **@BotFather** → `/newbot` → copia el token.
2. Escribe cualquier mensaje a tu bot nuevo.
3. Abre en el navegador `https://api.telegram.org/bot<TOKEN>/getUpdates` y copia
   `"chat":{"id": ...}`.
4. `secretos.toml`:
   ```toml
   [aviso]
   telegram_token = "..."
   telegram_chat_id = "..."
   ```

Correo (opcional): `canal = "email"` en `config.toml`, y en secretos `email_usuario`,
`email_clave` (contraseña de aplicación de Google) y `email_para`.

## 4. ElevenLabs (opcional)

`secretos.toml` → `[elevenlabs] api_key = "..."`; `config.toml` → `voice_id` de tu voz
del Archivero. Sin credenciales, deja tu audio en `audio/narracion.mp3` del caso.
El audio generado se sube a Drive en el acto y nunca se regenera si ya existe.
