/**
 * NVN — adaptador de Google Apps Script para el núcleo (Core.js).
 *
 * Despliegue: ver docs/CONECTAR_CUENTAS.md. Resumen:
 *   1. Crea una hoja de cálculo vacía "NVN Producción" y abre Extensiones → Apps Script.
 *   2. Copia Core.js, Code.js y appsscript.json a ese proyecto.
 *   3. Ejecuta `configurar()` una vez (crea hojas, columnas, listas desplegables y el token).
 *   4. Implementar → Nueva implementación → Aplicación web
 *        Ejecutar como: Yo   ·   Quién tiene acceso: Cualquier usuario
 *      El token secreto (Propiedades del script → NVN_TOKEN) protege la URL.
 */

var HOJA_TABLERO = 'Tablero';
var HOJA_INTENTOS = 'Intentos';
var HOJA_EQUIPOS = 'Equipos';
var HOJA_HISTORIAL = 'Historial';
var COLUMNAS_FECHA = ['ReintentarDespues', 'ReservaVence', 'AvisoEnviado', 'Creado', 'Actualizado'];

function doGet() {
  return json_({ ok: true, servicio: 'NVN cola', hora: new Date().toISOString() });
}

function doPost(e) {
  var p;
  try {
    p = JSON.parse(e.postData.contents);
  } catch (x) {
    return json_({ ok: false, code: 'JSON', error: 'Cuerpo inválido' });
  }
  var token = PropertiesService.getScriptProperties().getProperty('NVN_TOKEN');
  if (!token || p.token !== token) return json_({ ok: false, code: 'TOKEN', error: 'Token inválido' });

  var lock = LockService.getScriptLock();
  if (!lock.tryLock(25000)) return json_({ ok: false, code: 'OCUPADO', error: 'Cola ocupada, reintenta' });
  try {
    var ctx = {
      db: new SheetStore_(SpreadsheetApp.getActiveSpreadsheet()),
      drive: DriveInspector_,
      now: Date.now(),
      rand: function () { return Utilities.getUuid().replace(/-/g, '').slice(0, 4); }
    };
    var r = NVNCore.ejecutar(ctx, p.accion, p.datos || {});
    SpreadsheetApp.flush();
    return json_(r);
  } catch (x) {
    return json_({ ok: false, code: 'EXCEPCION', error: String(x && x.stack || x) });
  } finally {
    lock.releaseLock();
  }
}

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

/** Inspección de carpetas de entrega para confirmar los tres archivos. */
var DriveInspector_ = {
  inspectFolder: function (folderId) {
    try {
      var folder = DriveApp.getFolderById(folderId);
      var files = [];
      var it = folder.getFiles();
      while (it.hasNext()) {
        var f = it.next();
        if (f.isTrashed()) continue;
        files.push({ id: f.getId(), name: f.getName(), size: f.getSize() });
      }
      return { name: folder.getName(), files: files };
    } catch (x) {
      return null;
    }
  }
};

// ------------------------------------------------------------------ almacenamiento

function SheetStore_(ss) {
  this.ss = ss;
  this.tablero = ss.getSheetByName(HOJA_TABLERO);
  this.intentos = ss.getSheetByName(HOJA_INTENTOS);
  this.equipos = ss.getSheetByName(HOJA_EQUIPOS);
  if (!this.tablero || !this.intentos || !this.equipos) throw new Error('Ejecuta configurar() primero');
  this._casos = null;
}

function leerTabla_(sheet) {
  var rango = sheet.getDataRange().getValues();
  var head = rango[0];
  var filas = [];
  for (var i = 1; i < rango.length; i++) {
    var o = { _fila: i + 1 };
    for (var j = 0; j < head.length; j++) {
      var v = rango[i][j];
      if (v instanceof Date) v = v.toISOString();
      o[head[j]] = v;
    }
    filas.push(o);
  }
  return { head: head, filas: filas };
}

function escribirFila_(sheet, head, fila, o) {
  var valores = head.map(function (k) { var v = o[k]; return v === undefined || v === null ? '' : v; });
  if (fila) sheet.getRange(fila, 1, 1, head.length).setValues([valores]);
  else sheet.appendRow(valores);
}

SheetStore_.prototype._cargar = function () {
  if (!this._casos) this._casos = leerTabla_(this.tablero);
  return this._casos;
};
SheetStore_.prototype.listCases = function () {
  return this._cargar().filas.filter(function (c) { return c.ID; }).map(limpiar_);
};
SheetStore_.prototype.getCase = function (id) {
  var f = this._cargar().filas.filter(function (c) { return c.ID === id; })[0];
  return f ? limpiar_(f) : null;
};
SheetStore_.prototype.putCase = function (c) {
  var t = this._cargar();
  var ex = t.filas.filter(function (f) { return f.ID === c.ID; })[0];
  if (ex) {
    escribirFila_(this.tablero, t.head, ex._fila, c);
    for (var k in c) ex[k] = c[k];
  } else {
    escribirFila_(this.tablero, t.head, null, c);
    var nuevo = limpiar_(c); nuevo._fila = this.tablero.getLastRow();
    t.filas.push(nuevo);
  }
};
SheetStore_.prototype.appendAttempt = function (a) {
  escribirFila_(this.intentos, NVNCore.COLUMNAS_INTENTOS, null, a);
};
SheetStore_.prototype.updateAttempt = function (id, campos) {
  var n = this.intentos.getLastRow();
  if (n < 2) return;
  var ids = this.intentos.getRange(2, 1, n - 1, 1).getValues();
  for (var i = ids.length - 1; i >= 0; i--) {
    if (ids[i][0] === id) {
      var fila = i + 2;
      var actual = this.intentos.getRange(fila, 1, 1, NVNCore.COLUMNAS_INTENTOS.length).getValues()[0];
      var o = {};
      NVNCore.COLUMNAS_INTENTOS.forEach(function (k, j) { o[k] = actual[j] instanceof Date ? actual[j].toISOString() : actual[j]; });
      // Un intento ya cerrado como vencido/invalidado no vuelve a "completado".
      // Un intento cerrado como vencido/invalidado conserva su resultado; solo suma detalle.
      if (o.Resultado === 'vencido' || o.Resultado === 'invalidado') {
        if (!campos.Detalle) return;
        o.Detalle = (o.Detalle ? o.Detalle + ' | ' : '') + campos.Detalle;
      } else {
        for (var k in campos) o[k] = campos[k];
      }
      escribirFila_(this.intentos, NVNCore.COLUMNAS_INTENTOS, fila, o);
      return;
    }
  }
};
SheetStore_.prototype.listWorkers = function () {
  return leerTabla_(this.equipos).filas.filter(function (w) { return w.Equipo; }).map(limpiar_);
};
SheetStore_.prototype.getWorker = function (nombre) {
  return this.listWorkers().filter(function (w) { return w.Equipo === nombre; })[0] || null;
};
SheetStore_.prototype.putWorker = function (w) {
  var t = leerTabla_(this.equipos);
  var ex = t.filas.filter(function (f) { return f.Equipo === w.Equipo; })[0];
  escribirFila_(this.equipos, NVNCore.COLUMNAS_EQUIPOS, ex ? ex._fila : null, w);
};

function limpiar_(o) {
  var r = {};
  for (var k in o) if (k !== '_fila') r[k] = o[k];
  return r;
}

// ------------------------------------------------------------------ configuración

function configurar() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var t = asegurarHoja_(ss, HOJA_TABLERO, NVNCore.COLUMNAS);
  asegurarHoja_(ss, HOJA_INTENTOS, NVNCore.COLUMNAS_INTENTOS);
  asegurarHoja_(ss, HOJA_EQUIPOS, NVNCore.COLUMNAS_EQUIPOS);
  asegurarHoja_(ss, HOJA_HISTORIAL, ['Fecha', 'Usuario', 'ID', 'Columna', 'Antes', 'Despues']);

  var col = function (nombre) { return NVNCore.COLUMNAS.indexOf(nombre) + 1; };
  var filas = t.getMaxRows() - 1;
  var estados = [];
  for (var k in NVNCore.ESTADOS) estados.push(NVNCore.ESTADOS[k]);
  t.getRange(2, col('Estado'), filas, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(estados, true).build());
  t.getRange(2, col('Estilo'), filas, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(NVNCore.ESTILOS, true).build());
  t.getRange(2, col('Evidencia'), filas, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(['Testimonio', 'Coincidencia entre comentarios', 'Dato verificado'], true).build());
  t.getRange(2, col('Permiso'), filas, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(['', 'Pendiente', 'Concedido', 'No aplica'], true).build());
  // Fechas como texto ISO para que no se reinterpreten.
  COLUMNAS_FECHA.forEach(function (n) { t.getRange(2, col(n), filas, 1).setNumberFormat('@'); });
  t.getRange(2, col('Relato'), filas, 2).setWrap(true);
  t.setColumnWidth(col('Relato'), 420);
  t.setFrozenRows(1);
  t.setFrozenColumns(2);

  // Errores en rojo, sensibles/permiso pendiente en amarillo.
  var reglas = [];
  var todo = t.getRange(2, 1, filas, NVNCore.COLUMNAS.length);
  var L = function (n) { return columnaLetra_(col(n)); };
  reglas.push(SpreadsheetApp.newConditionalFormatRule().whenFormulaSatisfied('=$' + L('Error') + '2<>""')
    .setBackground('#f4c7c3').setRanges([todo]).build());
  reglas.push(SpreadsheetApp.newConditionalFormatRule()
    .whenFormulaSatisfied('=OR($' + L('Sensible') + '2="Sí",$' + L('Permiso') + '2="Pendiente")')
    .setBackground('#fff2cc').setRanges([todo]).build());
  t.setConditionalFormatRules(reglas);

  var props = PropertiesService.getScriptProperties();
  if (!props.getProperty('NVN_TOKEN')) props.setProperty('NVN_TOKEN', Utilities.getUuid() + Utilities.getUuid());
  Logger.log('Listo. Token NVN_TOKEN (cópialo a secretos.toml): ' + props.getProperty('NVN_TOKEN'));
}

function asegurarHoja_(ss, nombre, columnas) {
  var h = ss.getSheetByName(nombre) || ss.insertSheet(nombre);
  var actual = h.getRange(1, 1, 1, Math.max(1, h.getLastColumn())).getValues()[0];
  if (actual.join('') === '') {
    h.getRange(1, 1, 1, columnas.length).setValues([columnas]).setFontWeight('bold');
  } else if (actual.slice(0, columnas.length).join('|') !== columnas.join('|')) {
    throw new Error('La hoja ' + nombre + ' tiene columnas distintas a las esperadas');
  }
  return h;
}

function columnaLetra_(n) {
  var s = '';
  while (n > 0) { var m = (n - 1) % 26; s = String.fromCharCode(65 + m) + s; n = Math.floor((n - 1) / 26); }
  return s;
}

/** Disparador simple: registra en Historial lo que cambias desde el celular. */
function onEdit(e) {
  try {
    var h = e.range.getSheet();
    if (h.getName() !== HOJA_TABLERO || e.range.getRow() < 2) return;
    var nombre = NVNCore.COLUMNAS[e.range.getColumn() - 1];
    var id = h.getRange(e.range.getRow(), 1).getValue();
    var hist = e.source.getSheetByName(HOJA_HISTORIAL);
    hist.appendRow([new Date().toISOString(), (e.user && e.user.getEmail && e.user.getEmail()) || '', id, nombre, e.oldValue || '', e.value || '']);
    if (nombre === 'Estado' || nombre === 'Error' || nombre === 'Estilo') {
      h.getRange(e.range.getRow(), NVNCore.COLUMNAS.indexOf('Actualizado') + 1).setValue(new Date().toISOString());
    }
  } catch (x) { /* nunca bloquear la edición */ }
}
