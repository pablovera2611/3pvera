#!/usr/bin/env node
/**
 * Simulador local de la cola NVN (mismo Core.js que Apps Script).
 *
 * Sirve para pruebas y para trabajar sin conexión. Guarda el estado en un JSON
 * y usa una carpeta local como "Drive" (los IDs de carpeta son rutas relativas).
 *
 *   node tools/servidor_cola_local.js --puerto 8765 --estado datos/cola.json \
 *        --drive datos/drive_local --token prueba
 */
'use strict';
const http = require('http');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const NVNCore = require('../apps_script/Core.js');

function args() {
  const a = process.argv.slice(2);
  const o = { puerto: 8765, estado: 'datos/cola_local.json', drive: 'datos/drive_local', token: 'local' };
  for (let i = 0; i < a.length; i += 2) o[a[i].replace(/^--/, '')] = a[i + 1];
  o.puerto = Number(o.puerto);
  return o;
}

class JsonStore {
  constructor(file) {
    this.file = file;
    this.data = { casos: [], intentos: [], equipos: [] };
    if (fs.existsSync(file)) this.data = JSON.parse(fs.readFileSync(file, 'utf8'));
  }
  save() {
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    const tmp = this.file + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(this.data, null, 1));
    fs.renameSync(tmp, this.file);
  }
  listCases() { return this.data.casos.map((c) => ({ ...c })); }
  getCase(id) { const c = this.data.casos.find((x) => x.ID === id); return c ? { ...c } : null; }
  putCase(c) {
    const i = this.data.casos.findIndex((x) => x.ID === c.ID);
    if (i >= 0) this.data.casos[i] = { ...c }; else this.data.casos.push({ ...c });
  }
  appendAttempt(a) { this.data.intentos.push({ ...a }); }
  updateAttempt(id, campos) {
    for (let i = this.data.intentos.length - 1; i >= 0; i--) {
      const a = this.data.intentos[i];
      if (a.Intento === id) {
        // Un intento cerrado como vencido/invalidado conserva su resultado; solo suma detalle.
        if (a.Resultado === 'vencido' || a.Resultado === 'invalidado') {
          if (campos.Detalle) a.Detalle = (a.Detalle ? a.Detalle + ' | ' : '') + campos.Detalle;
          return;
        }
        Object.assign(a, campos);
        return;
      }
    }
  }
  listWorkers() { return this.data.equipos.map((w) => ({ ...w })); }
  getWorker(n) { const w = this.data.equipos.find((x) => x.Equipo === n); return w ? { ...w } : null; }
  putWorker(w) {
    const i = this.data.equipos.findIndex((x) => x.Equipo === w.Equipo);
    if (i >= 0) this.data.equipos[i] = { ...w }; else this.data.equipos.push({ ...w });
  }
}

function localDrive(root) {
  return {
    inspectFolder(folderId) {
      const dir = path.resolve(root, folderId);
      if (!dir.startsWith(path.resolve(root)) || !fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) return null;
      const files = fs.readdirSync(dir)
        .filter((n) => fs.statSync(path.join(dir, n)).isFile())
        .map((n) => ({ id: path.relative(root, path.join(dir, n)).split(path.sep).join('/'), name: n, size: fs.statSync(path.join(dir, n)).size }));
      return { name: path.basename(dir), files };
    },
  };
}

function main() {
  const o = args();
  const store = new JsonStore(o.estado);
  const drive = localDrive(o.drive);
  const server = http.createServer((req, res) => {
    if (req.method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      return res.end(JSON.stringify({ ok: true, servicio: 'NVN cola local' }));
    }
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      let r;
      try {
        const p = JSON.parse(body);
        if (p.token !== o.token) r = { ok: false, code: 'TOKEN', error: 'Token inválido' };
        else {
          // Node atiende una petición a la vez: equivale al candado de Apps Script.
          const ctx = { db: store, drive, now: Date.now(), rand: () => crypto.randomBytes(2).toString('hex') };
          r = NVNCore.ejecutar(ctx, p.accion, p.datos || {});
          if (!NVNCore.SOLO_LECTURA[p.accion]) store.save();
        }
      } catch (e) {
        r = { ok: false, code: 'EXCEPCION', error: String(e && e.stack || e) };
      }
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(r));
    });
  });
  server.listen(o.puerto, '127.0.0.1', () => {
    process.stdout.write(`NVN cola local escuchando en http://127.0.0.1:${server.address().port}\n`);
  });
}

if (require.main === module) main();
module.exports = { JsonStore, localDrive };
