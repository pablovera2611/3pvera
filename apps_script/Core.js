/**
 * NVN — núcleo de la cola de producción.
 *
 * Este archivo es el MISMO en Apps Script (producción) y en el simulador local
 * (tools/servidor_cola_local.js). No usa APIs de Google: recibe un `ctx` con
 *   ctx.db    → almacenamiento de expedientes, intentos y equipos
 *   ctx.drive → inspección de carpetas de entrega (para confirmar archivos)
 *   ctx.now   → hora actual en milisegundos
 *   ctx.rand  → función () => string aleatorio corto
 * Toda llamada se ejecuta bajo un candado exclusivo (LockService en Apps Script,
 * proceso único en el simulador), así que las reservas son atómicas.
 */
var NVNCore = (function () {
  var ESTADOS = {
    CANDIDATA: 'Candidata',
    APROBADA: 'Aprobada',
    PREPARANDO: 'Preparando',
    LISTA_RENDER: 'Lista para render',
    RENDERIZANDO: 'Renderizando',
    LISTA_PUBLICAR: 'Lista para publicar',
    PUBLICADA: 'Publicada',
    DESCARTADA: 'Descartada'
  };
  var ETAPAS = ['preparar', 'materiales', 'render', 'entrega', 'aviso'];
  var ESTILOS = ['Imágenes', 'Imágenes + voxel de fondo', 'Voxel low poly'];
  var MAX_BYTES = 100000000;
  var MAX_INTENTOS_POR_ETAPA = 5;
  var ARCHIVOS_ENTREGA = ['video.mp4', 'portada.jpg', 'descripcion.txt'];

  // Columnas del tablero (orden visible en la hoja).
  var COLUMNAS = [
    'ID', 'Estado', 'Estilo', 'Titulo', 'Gancho', 'Relato', 'Respuestas',
    'Referencia', 'Fuente', 'Evidencia', 'Sensible', 'Permiso', 'Detalles',
    'Etapa', 'Falta', 'Error', 'Intentos', 'ReintentarDespues',
    'ReservaIntento', 'ReservaEquipo', 'ReservaEtapa', 'ReservaVence',
    'VideoArchivo', 'VideoBytes', 'Resolucion', 'DriveCarpeta', 'DriveEnlace',
    'EntregaIntento', 'AvisoEnviado', 'Notas', 'Clave', 'Creado', 'Actualizado'
  ];
  var COLUMNAS_INTENTOS = ['Intento', 'ID', 'Etapa', 'Equipo', 'Inicio', 'Vence', 'Fin', 'Resultado', 'Detalle'];
  var COLUMNAS_EQUIPOS = ['Equipo', 'Activo', 'UltimaSenal', 'TrabajoActual', 'Info'];

  // Campos que el usuario (celular / CLI) puede cambiar con `actualizar`.
  var CAMPOS_EDITABLES = ['Estado', 'Estilo', 'Titulo', 'Gancho', 'Error', 'Notas',
    'Permiso', 'Sensible', 'Evidencia', 'Detalles', 'Fuente'];

  function iso(ms) { return new Date(ms).toISOString(); }
  function ms(v) {
    if (v === '' || v === null || v === undefined) return 0;
    if (typeof v === 'number') return v;
    var t = Date.parse(v);
    return isNaN(t) ? 0 : t;
  }
  function vacio(v) { return v === '' || v === null || v === undefined; }
  function num(v) { var n = Number(v); return isNaN(n) ? 0 : n; }
  function err(code, msg, extra) {
    var o = { ok: false, code: code, error: msg };
    if (extra) for (var k in extra) o[k] = extra[k];
    return o;
  }

  function etapaEfectiva(c) {
    if (c.Estado === ESTADOS.CANDIDATA || c.Estado === ESTADOS.PUBLICADA || c.Estado === ESTADOS.DESCARTADA) return '';
    if (c.Estado === ESTADOS.APROBADA && vacio(c.Etapa)) return 'preparar';
    return c.Etapa || '';
  }

  function reservaViva(c, now) {
    return !vacio(c.ReservaIntento) && ms(c.ReservaVence) >= now;
  }

  function liberar(c) {
    c.ReservaIntento = ''; c.ReservaEquipo = ''; c.ReservaEtapa = ''; c.ReservaVence = '';
  }

  /** ¿El intento sigue siendo el dueño vigente de la reserva? */
  function validarReserva(c, intento, equipo, now) {
    if (!c) return 'EXPEDIENTE_INEXISTENTE';
    if (c.ReservaIntento !== intento) return 'RESERVA_PERDIDA';
    if (c.ReservaEquipo !== equipo) return 'RESERVA_PERDIDA';
    if (ms(c.ReservaVence) < now) return 'RESERVA_VENCIDA';
    return '';
  }

  function siguienteId(db) {
    var max = 0;
    db.listCases().forEach(function (c) {
      var m = /^NVN-(\d+)$/.exec(c.ID || '');
      if (m) max = Math.max(max, parseInt(m[1], 10));
    });
    var n = String(max + 1);
    while (n.length < 4) n = '0' + n;
    return 'NVN-' + n;
  }

  // ---------------------------------------------------------------- acciones

  function importar(ctx, p) {
    var db = ctx.db, now = ctx.now;
    var creados = [], duplicados = [], actualizados = [];
    var porClave = {};
    db.listCases().forEach(function (c) { if (c.Clave) porClave[c.Clave] = c; });
    (p.items || []).forEach(function (it) {
      if (vacio(it.clave) || vacio(it.relato)) return;
      var ex = porClave[it.clave];
      if (ex) {
        // Reimportación: si el hilo creció y el caso sigue como candidata, se suman respuestas.
        if (ex.Estado === ESTADOS.CANDIDATA && (it.respuestas || '') !== (ex.Respuestas || '') &&
            String(it.respuestas || '').length > String(ex.Respuestas || '').length) {
          ex.Respuestas = it.respuestas;
          ex.Actualizado = iso(now);
          db.putCase(ex);
          actualizados.push(ex.ID);
        } else {
          duplicados.push(ex.ID);
        }
        return;
      }
      var c = {};
      COLUMNAS.forEach(function (k) { c[k] = ''; });
      c.ID = it.id && /^NVN-\d+$/.test(it.id) && !db.getCase(it.id) ? it.id : siguienteId(db);
      c.Estado = valoresEstado().indexOf(it.estado) >= 0 ? it.estado : ESTADOS.CANDIDATA;
      c.Estilo = it.estilo || '';
      c.Titulo = it.titulo || '';
      c.Gancho = it.gancho || '';
      c.Relato = it.relato;
      c.Respuestas = it.respuestas || '';
      c.Referencia = it.referencia || '';
      c.Fuente = it.fuente || '';
      c.Evidencia = it.evidencia || 'Testimonio';
      c.Sensible = it.sensible ? 'Sí' : '';
      c.Permiso = it.permiso || '';
      c.Detalles = it.detalles || '';
      c.Etapa = it.etapa || '';
      c.Intentos = 0;
      c.Clave = it.clave;
      c.Notas = it.notas || '';
      c.Creado = iso(now);
      c.Actualizado = iso(now);
      db.putCase(c);
      porClave[it.clave] = c;
      creados.push(c.ID);
    });
    return { ok: true, creados: creados, duplicados: duplicados, actualizados: actualizados };
  }

  function valoresEstado() {
    var out = [];
    for (var k in ESTADOS) out.push(ESTADOS[k]);
    return out;
  }

  function senalEquipo(ctx, p) {
    if (vacio(p.equipo)) return err('PARAMETRO', 'Falta equipo');
    var w = ctx.db.getWorker(p.equipo);
    if (!w) w = { Equipo: p.equipo, Activo: true, UltimaSenal: '', TrabajoActual: '', Info: '' };
    w.UltimaSenal = iso(ctx.now);
    if (p.trabajo !== undefined) w.TrabajoActual = p.trabajo;
    if (p.info !== undefined) w.Info = p.info;
    ctx.db.putWorker(w);
    return { ok: true, activo: esActivo(w) };
  }

  function esActivo(w) {
    return !(w.Activo === false || w.Activo === 'FALSE' || w.Activo === 'false' || w.Activo === 0 || w.Activo === 'No');
  }

  function activarEquipo(ctx, p) {
    if (vacio(p.equipo)) return err('PARAMETRO', 'Falta equipo');
    var w = ctx.db.getWorker(p.equipo) || { Equipo: p.equipo, UltimaSenal: '', TrabajoActual: '', Info: '' };
    w.Activo = !!p.activo;
    ctx.db.putWorker(w);
    return { ok: true, activo: w.Activo };
  }

  function elegible(c, etapa, now) {
    if (etapaEfectiva(c) !== etapa) return false;
    if (!vacio(c.Error)) return false;
    if (reservaViva(c, now)) return false;
    if (ms(c.ReintentarDespues) > now) return false;
    return true;
  }

  function tomarSiguiente(ctx, p) {
    var w = ctx.db.getWorker(p.equipo);
    if (w && !esActivo(w)) return { ok: true, trabajo: null, pausado: true };
    var etapas = p.etapas && p.etapas.length ? p.etapas : ETAPAS;
    var casos = ctx.db.listCases();
    // Prioridad: etapas más avanzadas primero (terminar antes que empezar), luego por ID.
    var orden = ETAPAS.slice().reverse();
    for (var i = 0; i < orden.length; i++) {
      var etapa = orden[i];
      if (etapas.indexOf(etapa) < 0) continue;
      for (var j = 0; j < casos.length; j++) {
        if (elegible(casos[j], etapa, ctx.now)) {
          var r = tomar(ctx, { equipo: p.equipo, id: casos[j].ID, etapa: etapa, segundos: p.segundos });
          if (r.ok) return { ok: true, trabajo: r };
        }
      }
    }
    return { ok: true, trabajo: null };
  }

  function tomar(ctx, p) {
    var db = ctx.db, now = ctx.now;
    var c = db.getCase(p.id);
    if (!c) return err('EXPEDIENTE_INEXISTENTE', 'No existe ' + p.id);
    var etapa = p.etapa || etapaEfectiva(c);
    if (ETAPAS.indexOf(etapa) < 0) return err('ETAPA', 'Etapa inválida: ' + etapa);
    if (etapaEfectiva(c) !== etapa) return err('ETAPA_NO_CORRESPONDE', p.id + ' está en etapa "' + etapaEfectiva(c) + '"');
    if (!vacio(c.Error)) return err('REQUIERE_INTERVENCION', c.Error);
    if (reservaViva(c, now)) {
      return err('RESERVADO', p.id + ' ya está reservado por ' + c.ReservaEquipo, { equipo: c.ReservaEquipo });
    }
    if (etapa === 'preparar' && vacio(c.Estilo)) {
      c.Error = 'Falta elegir el estilo antes de preparar';
      c.Actualizado = iso(now);
      db.putCase(c);
      return err('REQUIERE_INTERVENCION', c.Error);
    }
    // Una reserva vencida deja su intento invalidado.
    if (!vacio(c.ReservaIntento)) {
      db.updateAttempt(c.ReservaIntento, { Resultado: 'vencido', Fin: iso(now), Detalle: 'Reserva vencida; tomada por ' + p.equipo });
    }
    var segundos = Math.max(5, num(p.segundos) || 900);
    c.Intentos = num(c.Intentos) + 1;
    var n = String(c.Intentos); while (n.length < 2) n = '0' + n;
    var intento = c.ID + '-' + etapa + '-' + n + '-' + ctx.rand();
    c.ReservaIntento = intento;
    c.ReservaEquipo = p.equipo;
    c.ReservaEtapa = etapa;
    c.ReservaVence = iso(now + segundos * 1000);
    if (etapa === 'preparar') c.Estado = ESTADOS.PREPARANDO;
    if (etapa === 'render') c.Estado = ESTADOS.RENDERIZANDO;
    c.Actualizado = iso(now);
    db.putCase(c);
    db.appendAttempt({ Intento: intento, ID: c.ID, Etapa: etapa, Equipo: p.equipo, Inicio: iso(now), Vence: c.ReservaVence, Fin: '', Resultado: 'en curso', Detalle: '' });
    return { ok: true, id: c.ID, etapa: etapa, intento: intento, vence: c.ReservaVence, caso: c };
  }

  function renovar(ctx, p) {
    var c = ctx.db.getCase(p.id);
    var motivo = validarReserva(c, p.intento, p.equipo, ctx.now);
    if (motivo) {
      ctx.db.updateAttempt(p.intento, { Resultado: 'invalidado', Fin: iso(ctx.now), Detalle: motivo });
      return err(motivo, 'La reserva ya no pertenece a este intento');
    }
    var segundos = Math.max(5, num(p.segundos) || 900);
    c.ReservaVence = iso(ctx.now + segundos * 1000);
    ctx.db.putCase(c);
    ctx.db.updateAttempt(p.intento, { Vence: c.ReservaVence });
    return { ok: true, vence: c.ReservaVence };
  }

  function verificarEntrega(ctx, c, intento, r) {
    if (!ctx.drive) return 'Sin acceso a Drive para confirmar la entrega';
    if (vacio(r.carpeta)) return 'Falta la carpeta de entrega';
    var info = ctx.drive.inspectFolder(r.carpeta);
    if (!info) return 'No se encontró la carpeta de entrega en Drive';
    if (info.name !== intento) return 'La carpeta de entrega no corresponde al intento válido';
    var porNombre = {};
    (info.files || []).forEach(function (f) { porNombre[f.name] = f; });
    for (var i = 0; i < ARCHIVOS_ENTREGA.length; i++) {
      var nombre = ARCHIVOS_ENTREGA[i];
      var f = porNombre[nombre];
      if (!f) return 'Falta ' + nombre + ' en Drive';
      if (!(num(f.size) > 0)) return nombre + ' está vacío en Drive';
    }
    var v = porNombre['video.mp4'];
    if (num(v.size) > MAX_BYTES) return 'video.mp4 pesa ' + v.size + ' bytes (máximo ' + MAX_BYTES + ')';
    if (!vacio(r.videoBytes) && num(r.videoBytes) !== num(v.size)) return 'El tamaño de video.mp4 en Drive no coincide con el validado';
    return '';
  }

  function completar(ctx, p) {
    var db = ctx.db, now = ctx.now;
    var c = db.getCase(p.id);
    var motivo = validarReserva(c, p.intento, p.equipo, now);
    if (motivo) {
      db.updateAttempt(p.intento, { Resultado: 'invalidado', Fin: iso(now), Detalle: 'Entrega rechazada: ' + motivo });
      return err(motivo, 'Intento invalidado: no puede completar ' + p.id);
    }
    var r = p.resultado || {};
    var etapa = c.ReservaEtapa;
    var detalle = '';
    if (etapa === 'preparar' || etapa === 'materiales') {
      if (r.titulo && vacio(c.Titulo)) c.Titulo = r.titulo;
      if (r.carpeta) c.DriveCarpeta = r.carpeta;
      if (r.completo) {
        c.Estado = ESTADOS.LISTA_RENDER; c.Etapa = 'render'; c.Falta = '';
      } else {
        c.Estado = ESTADOS.PREPARANDO; c.Etapa = 'materiales'; c.Falta = r.falta || '';
      }
    } else if (etapa === 'render') {
      if (vacio(r.videoArchivo)) return err('RESULTADO', 'Falta videoArchivo');
      if (!(num(r.videoBytes) > 0) || num(r.videoBytes) > MAX_BYTES) {
        return err('RESULTADO', 'El MP4 no cumple el máximo de ' + MAX_BYTES + ' bytes');
      }
      c.VideoArchivo = r.videoArchivo; c.VideoBytes = num(r.videoBytes);
      c.Resolucion = r.resolucion || '';
      c.Etapa = 'entrega';
      if (r.nota) c.Notas = r.nota;
      detalle = c.VideoBytes + ' bytes ' + c.Resolucion;
    } else if (etapa === 'entrega') {
      var problema = verificarEntrega(ctx, c, p.intento, r);
      if (problema) {
        db.updateAttempt(p.intento, { Resultado: 'rechazado', Fin: iso(now), Detalle: problema });
        c.Error = 'Entrega: ' + problema;
        liberar(c); c.Actualizado = iso(now); db.putCase(c);
        return err('ENTREGA_INVALIDA', problema);
      }
      c.Estado = ESTADOS.LISTA_PUBLICAR;
      c.Etapa = 'aviso';
      c.DriveEnlace = r.enlace || '';
      c.EntregaIntento = p.intento;
      detalle = c.DriveEnlace;
    } else if (etapa === 'aviso') {
      c.AvisoEnviado = iso(now);
      c.Etapa = '';
      detalle = r.canal || '';
    }
    liberar(c);
    c.ReintentarDespues = '';
    c.Error = '';
    c.Intentos = 0; // el contador de intentos es por etapa
    c.Actualizado = iso(now);
    db.putCase(c);
    db.updateAttempt(p.intento, { Resultado: 'completado', Fin: iso(now), Detalle: detalle });
    return { ok: true, caso: c };
  }

  function esperar(ctx, p) {
    var c = ctx.db.getCase(p.id);
    var motivo = validarReserva(c, p.intento, p.equipo, ctx.now);
    if (motivo) {
      ctx.db.updateAttempt(p.intento, { Resultado: 'invalidado', Fin: iso(ctx.now), Detalle: motivo });
      return err(motivo, 'Intento invalidado');
    }
    if (c.ReservaEtapa === 'preparar') { c.Etapa = 'materiales'; c.Estado = ESTADOS.PREPARANDO; }
    if (p.carpeta) c.DriveCarpeta = p.carpeta;
    if (p.titulo && vacio(c.Titulo)) c.Titulo = p.titulo;
    c.Falta = p.falta || '';
    c.ReintentarDespues = iso(ctx.now + Math.max(0, num(p.segundos) || 300) * 1000);
    // Esperar materiales no consume intentos.
    c.Intentos = Math.max(0, num(c.Intentos) - 1);
    liberar(c);
    c.Actualizado = iso(ctx.now);
    ctx.db.putCase(c);
    ctx.db.updateAttempt(p.intento, { Resultado: 'en espera', Fin: iso(ctx.now), Detalle: 'Falta: ' + c.Falta });
    return { ok: true };
  }

  function fallar(ctx, p) {
    var db = ctx.db, now = ctx.now;
    var c = db.getCase(p.id);
    var motivo = validarReserva(c, p.intento, p.equipo, now);
    if (motivo) {
      db.updateAttempt(p.intento, { Resultado: 'invalidado', Fin: iso(now), Detalle: 'Error tardío: ' + (p.error || '') });
      return err(motivo, 'Intento invalidado');
    }
    var etapa = c.ReservaEtapa;
    var intervencion = !!p.intervencion || num(c.Intentos) >= MAX_INTENTOS_POR_ETAPA;
    if (intervencion) {
      c.Error = '[' + etapa + '] ' + (p.error || 'Error');
    } else {
      var espera = Math.max(0, num(p.segundos) || 120 * num(c.Intentos));
      c.ReintentarDespues = iso(now + espera * 1000);
      c.Notas = 'Último error (' + etapa + '): ' + (p.error || '');
    }
    if (etapa === 'render') { c.Estado = ESTADOS.LISTA_RENDER; c.Etapa = 'render'; }
    if (etapa === 'preparar') { c.Etapa = 'preparar'; }
    liberar(c);
    c.Actualizado = iso(now);
    db.putCase(c);
    db.updateAttempt(p.intento, { Resultado: intervencion ? 'error (intervención)' : 'error (reintenta)', Fin: iso(now), Detalle: p.error || '' });
    return { ok: true, intervencion: intervencion };
  }

  function actualizar(ctx, p) {
    var c = ctx.db.getCase(p.id);
    if (!c) return err('EXPEDIENTE_INEXISTENTE', 'No existe ' + p.id);
    var campos = p.campos || {};
    for (var k in campos) {
      if (CAMPOS_EDITABLES.indexOf(k) < 0) return err('CAMPO', 'No se puede editar ' + k);
    }
    if (campos.Estado !== undefined && valoresEstado().indexOf(campos.Estado) < 0) return err('ESTADO', 'Estado inválido');
    if (campos.Estilo !== undefined && campos.Estilo !== '' && ESTILOS.indexOf(campos.Estilo) < 0) return err('ESTILO', 'Estilo inválido');
    for (var k2 in campos) c[k2] = campos[k2];
    c.Actualizado = iso(ctx.now);
    ctx.db.putCase(c);
    return { ok: true, caso: c };
  }

  function reintentar(ctx, p) {
    var c = ctx.db.getCase(p.id);
    if (!c) return err('EXPEDIENTE_INEXISTENTE', 'No existe ' + p.id);
    if (reservaViva(c, ctx.now)) return err('RESERVADO', 'Hay un intento en curso de ' + c.ReservaEquipo);
    if (p.etapa) {
      if (ETAPAS.indexOf(p.etapa) < 0) return err('ETAPA', 'Etapa inválida');
      c.Etapa = p.etapa;
    }
    c.Error = ''; c.ReintentarDespues = ''; c.Intentos = 0;
    c.Actualizado = iso(ctx.now);
    ctx.db.putCase(c);
    return { ok: true, caso: c };
  }

  function obtener(ctx, p) {
    var c = ctx.db.getCase(p.id);
    if (!c) return err('EXPEDIENTE_INEXISTENTE', 'No existe ' + p.id);
    return { ok: true, caso: c };
  }

  function listar(ctx, p) {
    var casos = ctx.db.listCases();
    if (p && p.estado) casos = casos.filter(function (c) { return c.Estado === p.estado; });
    return { ok: true, casos: casos, equipos: ctx.db.listWorkers ? ctx.db.listWorkers() : [] };
  }

  var ACCIONES = {
    importar: importar, senal: senalEquipo, activarEquipo: activarEquipo,
    tomarSiguiente: tomarSiguiente, tomar: tomar, renovar: renovar,
    completar: completar, esperar: esperar, fallar: fallar,
    actualizar: actualizar, reintentar: reintentar, obtener: obtener, listar: listar
  };
  var SOLO_LECTURA = { obtener: true, listar: true };

  function ejecutar(ctx, accion, p) {
    var f = ACCIONES[accion];
    if (!f) return err('ACCION', 'Acción desconocida: ' + accion);
    return f(ctx, p || {});
  }

  return {
    ESTADOS: ESTADOS, ETAPAS: ETAPAS, ESTILOS: ESTILOS, MAX_BYTES: MAX_BYTES,
    COLUMNAS: COLUMNAS, COLUMNAS_INTENTOS: COLUMNAS_INTENTOS, COLUMNAS_EQUIPOS: COLUMNAS_EQUIPOS,
    ARCHIVOS_ENTREGA: ARCHIVOS_ENTREGA, SOLO_LECTURA: SOLO_LECTURA,
    ejecutar: ejecutar, etapaEfectiva: etapaEfectiva
  };
})();

if (typeof module !== 'undefined' && module.exports) module.exports = NVNCore;
