// Pruebas del núcleo de la cola (node --test tests/)
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const Core = require('../apps_script/Core.js');
const { JsonStore, localDrive } = require('../tools/servidor_cola_local.js');

function nuevoCtx() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nvn-core-'));
  const db = new JsonStore(path.join(dir, 'cola.json'));
  let n = 0;
  const ctx = { db, drive: localDrive(path.join(dir, 'drive')), now: Date.parse('2026-12-01T12:00:00Z'), rand: () => 'r' + (++n), dir };
  return ctx;
}
const run = (ctx, a, p) => Core.ejecutar(ctx, a, p);

function casoListoParaRender(ctx) {
  run(ctx, 'importar', { items: [{ clave: 'k1', relato: 'Una historia', estilo: 'Imágenes', estado: 'Lista para render', etapa: 'render' }] });
  return 'NVN-0001';
}

test('importar evita duplicados y suma respuestas del hilo', () => {
  const ctx = nuevoCtx();
  let r = run(ctx, 'importar', { items: [{ clave: 'a', relato: 'x' }, { clave: 'b', relato: 'y' }] });
  assert.deepStrictEqual(r.creados, ['NVN-0001', 'NVN-0002']);
  r = run(ctx, 'importar', { items: [{ clave: 'a', relato: 'x', respuestas: 'resp 1' }, { clave: 'b', relato: 'y' }] });
  assert.deepStrictEqual(r.creados, []);
  assert.deepStrictEqual(r.actualizados, ['NVN-0001']);
  assert.deepStrictEqual(r.duplicados, ['NVN-0002']);
});

test('solo un equipo reserva el mismo expediente y etapa', () => {
  const ctx = nuevoCtx();
  const id = casoListoParaRender(ctx);
  const a = run(ctx, 'tomar', { equipo: 'pc-casa', id, etapa: 'render', segundos: 60 });
  const b = run(ctx, 'tomar', { equipo: 'laptop', id, etapa: 'render', segundos: 60 });
  assert.ok(a.ok);
  assert.strictEqual(b.ok, false);
  assert.strictEqual(b.code, 'RESERVADO');
  const s = run(ctx, 'tomarSiguiente', { equipo: 'laptop', segundos: 60 });
  assert.strictEqual(s.trabajo, null);
});

test('reserva vencida: otro equipo retoma y la entrega tardía se rechaza', () => {
  const ctx = nuevoCtx();
  const id = casoListoParaRender(ctx);
  const a = run(ctx, 'tomar', { equipo: 'pc-casa', id, etapa: 'render', segundos: 30 });
  ctx.now += 31000; // el PC se suspendió
  const b = run(ctx, 'tomarSiguiente', { equipo: 'laptop', segundos: 30 });
  assert.ok(b.trabajo && b.trabajo.id === id);
  const tardio = run(ctx, 'completar', { equipo: 'pc-casa', id, intento: a.intento, resultado: { videoArchivo: 'x', videoBytes: 10 } });
  assert.strictEqual(tardio.ok, false);
  assert.strictEqual(tardio.code, 'RESERVA_PERDIDA');
  assert.strictEqual(run(ctx, 'renovar', { equipo: 'pc-casa', id, intento: a.intento }).ok, false);
  const ok = run(ctx, 'completar', { equipo: 'laptop', id, intento: b.trabajo.intento, resultado: { videoArchivo: 'v', videoBytes: 10, resolucion: '1080x1920' } });
  assert.ok(ok.ok);
  const hist = ctx.db.data.intentos.find((x) => x.Intento === a.intento);
  assert.strictEqual(hist.Resultado, 'vencido');
});

test('reserva vencida sin que nadie la retome: el intento tampoco puede entregar', () => {
  const ctx = nuevoCtx();
  const id = casoListoParaRender(ctx);
  const a = run(ctx, 'tomar', { equipo: 'pc-casa', id, etapa: 'render', segundos: 30 });
  ctx.now += 31000;
  const r = run(ctx, 'completar', { equipo: 'pc-casa', id, intento: a.intento, resultado: { videoArchivo: 'x', videoBytes: 10 } });
  assert.strictEqual(r.code, 'RESERVA_VENCIDA');
});

test('entrega exige los tres archivos en la carpeta del intento y video <= 100 MB', () => {
  const ctx = nuevoCtx();
  const id = casoListoParaRender(ctx);
  const a = run(ctx, 'tomar', { equipo: 'pc', id, etapa: 'render', segundos: 60 });
  run(ctx, 'completar', { equipo: 'pc', id, intento: a.intento, resultado: { videoArchivo: 'v', videoBytes: 5, resolucion: '1080x1920' } });
  const e = run(ctx, 'tomarSiguiente', { equipo: 'pc', segundos: 60 }).trabajo;
  assert.strictEqual(e.etapa, 'entrega');
  const carpeta = path.join(ctx.dir, 'drive', 'casos', id, 'entrega', e.intento);
  fs.mkdirSync(carpeta, { recursive: true });
  fs.writeFileSync(path.join(carpeta, 'video.mp4'), 'x'.repeat(5));
  fs.writeFileSync(path.join(carpeta, 'portada.jpg'), 'jpg');
  const falta = run(ctx, 'completar', { equipo: 'pc', id, intento: e.intento, resultado: { carpeta: `casos/${id}/entrega/${e.intento}`, videoBytes: 5 } });
  assert.strictEqual(falta.code, 'ENTREGA_INVALIDA');
  assert.match(ctx.db.getCase(id).Error, /descripcion\.txt/);
  // El usuario corrige y reintenta solo esa etapa.
  run(ctx, 'reintentar', { id });
  const e2 = run(ctx, 'tomarSiguiente', { equipo: 'pc', segundos: 60 }).trabajo;
  const c2 = path.join(ctx.dir, 'drive', 'casos', id, 'entrega', e2.intento);
  fs.mkdirSync(c2, { recursive: true });
  fs.writeFileSync(path.join(c2, 'video.mp4'), 'x'.repeat(5));
  fs.writeFileSync(path.join(c2, 'portada.jpg'), 'jpg');
  fs.writeFileSync(path.join(c2, 'descripcion.txt'), 'desc');
  // Carpeta de otro intento: rechazada.
  const otra = run(ctx, 'completar', { equipo: 'pc', id, intento: e2.intento, resultado: { carpeta: `casos/${id}/entrega/${e.intento}`, videoBytes: 5 } });
  assert.strictEqual(otra.code, 'ENTREGA_INVALIDA');
  run(ctx, 'reintentar', { id });
  const e3 = run(ctx, 'tomarSiguiente', { equipo: 'pc', segundos: 60 }).trabajo;
  fs.renameSync(c2, path.join(ctx.dir, 'drive', 'casos', id, 'entrega', e3.intento));
  const ok = run(ctx, 'completar', { equipo: 'pc', id, intento: e3.intento, resultado: { carpeta: `casos/${id}/entrega/${e3.intento}`, videoBytes: 5, enlace: 'https://x' } });
  assert.ok(ok.ok, JSON.stringify(ok));
  assert.strictEqual(ok.caso.Estado, 'Lista para publicar');
  assert.strictEqual(ok.caso.Etapa, 'aviso');
});

test('aviso fallido se reintenta sin volver a render ni entrega', () => {
  const ctx = nuevoCtx();
  run(ctx, 'importar', { items: [{ clave: 'k', relato: 'r', estilo: 'Imágenes', estado: 'Lista para publicar', etapa: 'aviso' }] });
  const a = run(ctx, 'tomarSiguiente', { equipo: 'pc', segundos: 60 }).trabajo;
  assert.strictEqual(a.etapa, 'aviso');
  run(ctx, 'fallar', { equipo: 'pc', id: a.id, intento: a.intento, error: 'Telegram 502', segundos: 60 });
  assert.strictEqual(run(ctx, 'tomarSiguiente', { equipo: 'pc' }).trabajo, null);
  ctx.now += 61000;
  const b = run(ctx, 'tomarSiguiente', { equipo: 'pc', segundos: 60 }).trabajo;
  assert.strictEqual(b.etapa, 'aviso');
  assert.strictEqual(run(ctx, 'obtener', { id: a.id }).caso.Estado, 'Lista para publicar');
});

test('equipo pausado no toma trabajos; aprobada sin estilo requiere intervención', () => {
  const ctx = nuevoCtx();
  run(ctx, 'importar', { items: [{ clave: 'k', relato: 'r', estado: 'Aprobada' }] });
  run(ctx, 'activarEquipo', { equipo: 'laptop', activo: false });
  assert.strictEqual(run(ctx, 'tomarSiguiente', { equipo: 'laptop' }).pausado, true);
  run(ctx, 'activarEquipo', { equipo: 'laptop', activo: true });
  assert.strictEqual(run(ctx, 'tomarSiguiente', { equipo: 'laptop' }).trabajo, null);
  assert.match(ctx.db.getCase('NVN-0001').Error, /estilo/);
  run(ctx, 'actualizar', { id: 'NVN-0001', campos: { Estilo: 'Voxel low poly', Error: '' } });
  const t = run(ctx, 'tomarSiguiente', { equipo: 'laptop' }).trabajo;
  assert.strictEqual(t.etapa, 'preparar');
  assert.strictEqual(ctx.db.getCase('NVN-0001').Estado, 'Preparando');
});
