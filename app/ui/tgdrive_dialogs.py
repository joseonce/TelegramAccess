# -*- coding: utf-8 -*-
"""Diálogos accesibles de Telegram Drive: conflictos de nombre, propiedades y transferencias.

Todos usan controles accesibles del proyecto (etiquetas comprensibles, foco correcto) y no
tocan Telegram directamente: hablan con el servicio de la nube. Las operaciones de red se
lanzan en segundo plano desde la ventana principal, no aquí.
"""
import wx

from app.core.speech import speak, notificar, notificar_inclusivo, copiar_al_portapapeles
from app.core.task_manager import task_manager
from .accessible_controls import (AccessibleListCtrl, AccessibleTextCtrl, AccessibleCheckListBox,
                                   mostrar_info, confirmar, habilitar_escape_cierre, elegir_opcion,
                                   agregar_campo_contrasena)

# Decisiones posibles ante un conflicto de nombre.
CONF_REEMPLAZAR = "reemplazar"
CONF_AMBOS = "ambos"
CONF_OMITIR = "omitir"


class ConflictoDialog(wx.Dialog):
    """Pregunta qué hacer cuando ya existe un elemento con el mismo nombre. Nunca sobrescribe
    en silencio. Permite aplicar la misma decisión a todos los conflictos siguientes."""

    def __init__(self, parent, nombre: str):
        super().__init__(parent, title=_("Ya existe ese nombre"),
                         style=wx.DEFAULT_DIALOG_STYLE, name=_("Conflicto de nombre"))
        self.decision = None
        self.a_todos = False
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=_(
            "Ya existe «{0}» en esta carpeta. ¿Qué quieres hacer?").format(nombre)), 0, wx.ALL, 10)
        self.cb_todos = wx.CheckBox(self, label=_("Aplicar esta decisión a todos los conflictos"),
                                    name=_("Aplicar a todos"))
        s.Add(self.cb_todos, 0, wx.ALL, 8)
        fila = wx.BoxSizer(wx.HORIZONTAL)
        for etq, dec, nombre_b in (
                (_("&Reemplazar"), CONF_REEMPLAZAR, _("Reemplazar el existente")),
                (_("Conservar &ambos"), CONF_AMBOS, _("Conservar ambos con nombres distintos")),
                (_("&Omitir"), CONF_OMITIR, _("Omitir este elemento"))):
            b = wx.Button(self, label=etq, name=nombre_b)
            b.Bind(wx.EVT_BUTTON, lambda e, d=dec: self._elegir(d))
            fila.Add(b, 0, wx.ALL, 4)
        b_cancel = wx.Button(self, wx.ID_CANCEL, _("&Cancelar todo"))
        fila.Add(b_cancel, 0, wx.ALL, 4)
        s.Add(fila, 0, wx.ALIGN_CENTER)
        self.SetSizerAndFit(s)
        self.CenterOnParent()
        try:
            habilitar_escape_cierre(self)
        except Exception:
            pass

    def _elegir(self, decision):
        self.decision = decision
        self.a_todos = self.cb_todos.GetValue()
        self.EndModal(wx.ID_OK)


class EntradaItemDialog(wx.Dialog):
    """Diálogo accesible para pedir un nombre (opcional) y una descripción (opcional). Se usa al
    crear carpetas (nombre + descripción), al subir (solo descripción) y al editar la descripción.
    El nombre, si se pide, es obligatorio; la descripción siempre es opcional."""

    def __init__(self, parent, titulo, pedir_nombre=True, nombre="", descripcion="",
                 etiqueta_desc=None):
        super().__init__(parent, title=titulo, style=wx.DEFAULT_DIALOG_STYLE, name=titulo,
                         size=(460, 300))
        self._pedir_nombre = pedir_nombre
        s = wx.BoxSizer(wx.VERTICAL)
        self.txt_nombre = None
        if pedir_nombre:
            s.Add(wx.StaticText(self, label=_("Nombre:")), 0, wx.ALL, 6)
            self.txt_nombre = AccessibleTextCtrl(self, value=nombre, name=_("Nombre"))
            s.Add(self.txt_nombre, 0, wx.EXPAND | wx.ALL, 6)
        s.Add(wx.StaticText(self, label=etiqueta_desc or _("Descripción (opcional):")), 0, wx.ALL, 6)
        self.txt_desc = AccessibleTextCtrl(self, value=descripcion,
                                           style=wx.TE_MULTILINE, name=_("Descripción"))
        s.Add(self.txt_desc, 1, wx.EXPAND | wx.ALL, 6)
        s.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizer(s)
        self.CenterOnParent()
        (self.txt_nombre or self.txt_desc).SetFocus()
        try:
            habilitar_escape_cierre(self)
        except Exception:
            pass

    @property
    def nombre(self):
        return self.txt_nombre.GetValue().strip() if self.txt_nombre else ""

    @property
    def descripcion(self):
        return self.txt_desc.GetValue().strip()


class PropiedadesDialog(wx.Dialog):
    """Muestra TODAS las propiedades de un elemento (metadatos de la nube), en un cuadro de
    solo lectura recorrible con el lector de pantalla."""

    def __init__(self, parent, item, partes):
        super().__init__(parent, title=_("Propiedades"), size=(560, 460),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
                         name=_("Propiedades del elemento"))
        s = wx.BoxSizer(wx.VERTICAL)
        txt = AccessibleTextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY,
                                 name=_("Propiedades"))
        txt.SetValue(self._texto(item, partes))
        s.Add(txt, 1, wx.EXPAND | wx.ALL, 8)
        s.Add(self.CreateButtonSizer(wx.OK), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizer(s)
        self.CenterOnParent()
        try:
            habilitar_escape_cierre(self, cerrar_id=wx.ID_OK)
        except Exception:
            pass

    @staticmethod
    def _tam(n):
        n = float(n or 0)
        for u in ("B", "KB", "MB", "GB", "TB"):
            if n < 1024 or u == "TB":
                return f"{int(n)} {u}" if u == "B" else f"{n:.1f} {u}"
            n /= 1024
        return ""

    def _texto(self, it, partes):
        tipo = _("Carpeta") if it.es_carpeta else _("Archivo")
        lineas = [
            _("Nombre: {0}").format(it.name),
            _("Tipo: {0}").format(tipo),
            _("Ruta: {0}").format(it.path),
            _("Descripción: {0}").format(it.descripcion or _("(ninguna)")),
            _("Estado: {0}").format(it.estado),
        ]
        if it.es_archivo:
            lineas += [
                _("Tamaño: {0}").format(self._tam(it.size)),
                _("Tipo de contenido: {0}").format(it.mime or _("(desconocido)")),
                _("Partes: {0}").format(it.num_parts),
                _("Cifrado: {0}").format(_("sí") if it.encrypted else _("no")),
                _("SHA-256: {0}").format(it.sha256 or ""),
            ]
        from app.ui.ui_helpers import formatear_fecha_local
        lineas += [
            _("Creado: {0}").format(formatear_fecha_local(it.created_at) if it.created_at else ""),
            _("Modificado: {0}").format(formatear_fecha_local(it.modified_at) if it.modified_at else ""),
            _("Identificador interno: {0}").format(it.id),
            _("Canal: {0}").format(it.channel_id or ""),
            _("Versión de metadatos: {0}").format(it.meta_version),
        ]
        if partes:
            lineas.append("")
            lineas.append(_("Detalle de las partes:"))
            for p in partes:
                lineas.append(_("  Parte {0}: {1}, mensaje {2}").format(
                    p.orden, self._tam(p.size), p.message_id))
        return "\n".join(lineas)


class PurgarCanalDialog(wx.Dialog):
    """AVANZADO. Lista TODOS los documentos del canal con casillas para marcarlos y borrarlos
    DIRECTAMENTE del canal (sin pasar por la papelera). Para quien sabe lo que hace: sirve para
    purgar restos (índices json acumulados, archivos sueltos, partes colgadas...). Si no sabes lo
    que haces, cierra este diálogo."""

    def __init__(self, parent, servicio, account_id, docs, drive_id=None):
        super().__init__(parent, title=_("Purga avanzada del canal"), size=(720, 560),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
                         name=_("Purga avanzada del canal"))
        self.servicio = servicio
        self.account_id = account_id
        self.drive_id = drive_id
        self._docs = list(docs)
        # El manifiesto vigente (el de mayor message_id) se resalta para no borrarlo por error.
        manifiestos = [d["message_id"] for d in self._docs if d.get("es_manifiesto") and d.get("message_id")]
        self._manifiesto_vigente = max(manifiestos) if manifiestos else None
        s = wx.BoxSizer(wx.VERTICAL)
        aviso = wx.StaticText(self, label=_(
            "ATENCIÓN: diálogo avanzado. Lo que marques aquí se BORRA DIRECTAMENTE del canal, "
            "SIN pasar por la papelera y sin posible recuperación. Es para purgar restos "
            "(índices json de sobra, archivos sueltos, partes colgadas). Si no sabes lo que "
            "haces, cierra esta ventana."))
        aviso.Wrap(680)
        f = aviso.GetFont()
        f.SetWeight(wx.FONTWEIGHT_BOLD)
        aviso.SetFont(f)
        s.Add(aviso, 0, wx.ALL, 8)
        self.clb = AccessibleCheckListBox(self, choices=self._etiquetas(),
                                          name=_("Documentos del canal"))
        s.Add(self.clb, 1, wx.EXPAND | wx.ALL, 8)
        fila = wx.BoxSizer(wx.HORIZONTAL)
        for etq, hnd, nombre in (
                (_("Marcar los &sueltos y los índices viejos"), self._on_marcar_sueltos,
                 _("Marcar lo que no pertenece a ningún archivo de tu nube y los índices sobrantes")),
                (_("&Desmarcar todo"), self._on_desmarcar, _("Quitar todas las marcas")),
                (_("&Eliminar del canal lo marcado"), self._on_eliminar,
                 _("Borrar del canal, sin papelera, los documentos marcados"))):
            b = wx.Button(self, label=etq, name=nombre)
            b.Bind(wx.EVT_BUTTON, hnd)
            fila.Add(b, 0, wx.ALL, 3)
        fila.AddStretchSpacer()
        fila.Add(wx.Button(self, wx.ID_CANCEL, _("Cerra&r")), 0, wx.ALL, 3)
        s.Add(fila, 0, wx.EXPAND)
        self.SetSizer(s)
        self.CenterOnParent()
        if self._docs:
            self.clb.SetSelection(0)
        self.clb.SetFocus()
        try:
            habilitar_escape_cierre(self)
        except Exception:
            pass

    def _etiquetas(self):
        et = []
        for d in self._docs:
            nombre = d.get("file_name") or _("(sin nombre)")
            if d.get("es_manifiesto"):
                if d.get("message_id") == self._manifiesto_vigente:
                    marca = _("índice ACTUAL (mejor no borrar)")
                else:
                    marca = _("índice viejo (sobra)")
            elif d.get("referenciado"):
                marca = _("archivo de tu nube: {0}").format(d.get("item") or "")
            else:
                marca = _("SUELTO (no está en tu nube)")
            et.append(_("{0} — {1}  ·  mensaje {2}").format(nombre, marca, d.get("message_id")))
        return et

    def _on_marcar_sueltos(self, event):
        """Marca lo que NO pertenece a ningún archivo de tu nube, y los índices viejos; deja sin
        marcar el índice vigente y los archivos válidos."""
        n = 0
        for i, d in enumerate(self._docs):
            sobra = (not d.get("referenciado")) and (d.get("message_id") != self._manifiesto_vigente)
            self.clb.Check(i, bool(sobra))
            if sobra:
                n += 1
        speak(_("{0} marcados.").format(n), interrupt=True)

    def _on_desmarcar(self, event):
        for i in range(self.clb.GetCount()):
            self.clb.Check(i, False)
        speak(_("Nada marcado."), interrupt=True)

    def _on_eliminar(self, event):
        marcados = list(self.clb.GetCheckedItems())
        if not marcados:
            notificar(_("No has marcado nada."))
            return
        ids = [self._docs[i]["message_id"] for i in marcados if self._docs[i].get("message_id")]
        if confirmar(self, _("Vas a BORRAR del canal {0} documentos, SIN papelera y sin poder "
                             "recuperarlos. ¿Seguro?").format(len(ids)),
                     _("Purga avanzada del canal")) != wx.ID_YES:
            return
        speak(_("Borrando del canal..."), interrupt=True)
        idset = set(ids)

        def _bg(ctx):
            return self.servicio.purgar_mensajes_canal(self.account_id, ids, drive_id=self.drive_id)

        def _fin(res, err):
            if err:
                mostrar_info(self, _("Error al purgar: {0}").format(err), _("Purga avanzada del canal"))
                return
            # Quitar de la lista local lo ya borrado y refrescar las casillas.
            self._docs = [d for d in self._docs if d.get("message_id") not in idset]
            self.clb.Set(self._etiquetas())
            if self._docs:
                self.clb.SetSelection(0)
            notificar(_("{0} documentos borrados del canal.").format(res or 0))
        task_manager.start_task(_bg, callback=_fin, pass_context=True)


class TransferenciasDialog(wx.Frame):
    """Ventana no modal de transferencias (subidas y descargas) con progreso en vivo.
    Permite volver libremente a Telegram Drive sin bloquearlo, marcar varias con Espacio / Ctrl+A
    y cerrar con Escape, Ctrl+W, Alt+F4 o el botón Cerrar."""

    _ESTADOS_EN_CURSO = ("pendiente", "preparando", "calculando_hash", "dividiendo", "subiendo",
                         "descargando", "reconstruyendo", "verificando", "cancelando")
    _ESTADOS_REINTENTO = ("fallida", "cancelada")
    _ESTADOS_TERMINADOS = ("completada", "cancelada", "fallida")
    _es_ventana_transferencias = True

    def __init__(self, parent, servicio, account_id, drive_id=None):
        super().__init__(parent, title=_("Transferencias"), size=(760, 460),
                         style=wx.DEFAULT_FRAME_STYLE,
                         name=_("Transferencias de Telegram Drive"))
        self._parent_drive = parent
        self.servicio = servicio
        self.account_id = account_id
        self.drive_id = drive_id
        self._items = []
        self._marcados = set()
        self._cerrando = False
        self._nombres_nubes = {}
        nubes = []
        try:
            nubes = list(self.servicio.repo.listar_nubes(self.account_id) or [])
            self._nombres_nubes = {n.id: n.name for n in nubes}
        except Exception:
            nubes = []
        self._panel = wx.Panel(self)
        s = wx.BoxSizer(wx.VERTICAL)
        self.cb_todas_nubes = None
        if len(nubes) > 1:
            self.cb_todas_nubes = wx.CheckBox(
                self._panel,
                label=_("Mostrar transferencias de &todas las nubes"),
                name=_("Mostrar transferencias de todas las nubes"),
            )
            self.cb_todas_nubes.SetHelpText(_(
                "Incluye las subidas y descargas pendientes de otras nubes configuradas en esta cuenta."
            ))
            # Si esta nube no tiene nada en curso pero otra sí, activar automáticamente para no ocultar trabajo activo.
            try:
                activas_actual = sum(
                    1 for t in self.servicio.obtener_transferencias(self.account_id, drive_id=self.drive_id)
                    if t.get("estado") in self._ESTADOS_EN_CURSO
                )
                activas_todas = sum(
                    1 for t in self.servicio.obtener_transferencias(self.account_id, drive_id=None)
                    if t.get("estado") in self._ESTADOS_EN_CURSO
                )
                if activas_actual == 0 and activas_todas > 0:
                    self.cb_todas_nubes.SetValue(True)
            except Exception:
                pass
            self.cb_todas_nubes.Bind(wx.EVT_CHECKBOX, lambda e: self._cargar())
            s.Add(self.cb_todas_nubes, 0, wx.ALL, 6)
        self.lista = AccessibleListCtrl(
            self._panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            name=_("Lista de transferencias"),
            ayuda_texto=_("Lista de transferencias de Telegram Drive. Pulsa Espacio para marcar varias, Ctrl+A para marcar todas, Supr para quitar terminadas y Escape para volver a Telegram Drive."))
        self.lista.InsertColumn(0, _("Estado"), width=180)
        self.lista.InsertColumn(1, _("Nombre"), width=260)
        self.lista.InsertColumn(2, _("Operación"), width=100)
        self.lista.InsertColumn(3, _("Progreso"), width=80)
        self.lista.Bind(wx.EVT_KEY_DOWN, self._on_lista_key)
        self.lista.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self._menu_contextual)
        self.lista.Bind(wx.EVT_CONTEXT_MENU, self._menu_contextual)
        s.Add(self.lista, 1, wx.EXPAND | wx.ALL, 6)
        fila = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_detener = wx.Button(self._panel, label=_("&Detener"), name=_("Detener las transferencias seleccionadas"))
        self.btn_detener.SetHelpText(_("Detiene inmediatamente las transferencias marcadas (o la enfocada) que estén en curso o pendientes."))
        self.btn_detener.Bind(wx.EVT_BUTTON, self._on_detener)
        fila.Add(self.btn_detener, 0, wx.ALL, 3)

        self.btn_detener_todas = wx.Button(self._panel, label=_("De&tener todas..."), name=_("Detener todas las transferencias pendientes o en curso"))
        self.btn_detener_todas.SetHelpText(_("Detiene en bloque todas las transferencias pendientes o en curso de la vista actual."))
        self.btn_detener_todas.Bind(wx.EVT_BUTTON, self._on_detener_todas)
        fila.Add(self.btn_detener_todas, 0, wx.ALL, 3)

        self.btn_reintentar = wx.Button(self._panel, label=_("R&eintentar"), name=_("Reintentar las transferencias seleccionadas"))
        self.btn_reintentar.SetHelpText(_("Vuelve a poner en cola las transferencias fallidas o detenidas marcadas (o la enfocada)."))
        self.btn_reintentar.Bind(wx.EVT_BUTTON, self._on_reintentar)
        fila.Add(self.btn_reintentar, 0, wx.ALL, 3)

        b_quitar = wx.Button(self._panel, label=_("&Quitar de la lista"), name=_("Quitar las transferencias terminadas seleccionadas"))
        b_quitar.SetHelpText(_("Quita de la lista las transferencias completadas, fallidas o detenidas marcadas o enfocada (también con Supr)."))
        b_quitar.Bind(wx.EVT_BUTTON, self._on_quitar)
        fila.Add(b_quitar, 0, wx.ALL, 3)

        b_limpiar = wx.Button(self._panel, label=_("&Limpiar terminadas..."),
                              name=_("Quitar en lote las transferencias completadas, fallidas o canceladas"))
        b_limpiar.SetHelpText(_("Elimina en lote las transferencias ya terminadas de la lista."))
        b_limpiar.Bind(wx.EVT_BUTTON, self._on_limpiar)
        fila.Add(b_limpiar, 0, wx.ALL, 3)

        fila.AddStretchSpacer()
        b_cerrar = wx.Button(self._panel, wx.ID_CLOSE, _("Cerra&r"))
        b_cerrar.SetHelpText(_("Cierra esta ventana y vuelve a Telegram Drive (también Escape o Ctrl+W)."))
        b_cerrar.Bind(wx.EVT_BUTTON, self._on_close)
        fila.Add(b_cerrar, 0, wx.ALL, 3)
        s.Add(fila, 0, wx.EXPAND)
        self._panel.SetSizer(s)
        self.CenterOnParent()
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self._cargar()
        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self._cargar(), self._timer)
        self._timer.Start(1000)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.lista.SetFocus()

    def _on_close(self, event=None):
        if getattr(self, "_cerrando", False):
            return
        self._cerrando = True
        try:
            if hasattr(self, "_timer") and self._timer.IsRunning():
                self._timer.Stop()
        except Exception:
            pass
        p = getattr(self, "_parent_drive", None)
        if p is not None:
            try:
                if getattr(p, "_dlg_transferencias", None) is self:
                    p._dlg_transferencias = None
                if bool(p):
                    p.Raise()
                    p._actualizar_estado()
                    if hasattr(p, "lista") and p.lista:
                        p.lista.SetFocus()
            except Exception:
                pass
        self.Destroy()

    _ESTADOS = None

    def _estado_legible(self, clave):
        mapa = {
            "pendiente": _("Pendiente"), "preparando": _("Preparando"),
            "calculando_hash": _("Calculando hash"), "dividiendo": _("Dividiendo"),
            "subiendo": _("Subiendo"),
            "descargando": _("Descargando"), "reconstruyendo": _("Uniendo"),
            "verificando": _("Verificando"), "pausada": _("Pausada"),
            "cancelando": _("Deteniendo..."), "cancelada": _("Detenida"),
            "completada": _("Completada"), "fallida": _("Fallida"),
        }
        return mapa.get(clave, clave)

    def _celdas(self, t):
        """Devuelve (estado_col, nombre, op, progreso) legibles de una transferencia."""
        op = _("Subida") if t["operacion"] == "upload" else _("Descarga")
        estado = self._estado_legible(t["estado"])
        if t["estado"] == "fallida" and t["error"]:
            estado = _("Fallida: {0}").format(t["error"][:40])
        prog = (f"{t['porcentaje']}%"
                if t["estado"] in ("dividiendo", "subiendo", "descargando", "reconstruyendo",
                                   "calculando_hash", "preparando")
                else "")
        estado_col = f"{_('Marcado')}, {estado}" if t["id"] in self._marcados else estado
        return estado_col, (t["nombre"] or ""), op, prog

    def _drive_id_filtro(self):
        if getattr(self, "cb_todas_nubes", None) is not None and self.cb_todas_nubes.GetValue():
            return None
        return self.drive_id

    def _lectura_fila(self, estado_col, nombre, op, prog, drive_id=None):
        nube_nom = ""
        if self._drive_id_filtro() is None and drive_id:
            nube_nom = self._nombres_nubes.get(drive_id, "")
        partes = [estado_col, nombre, op]
        if nube_nom:
            partes.append(_("Nube: {0}").format(nube_nom))
        if prog:
            partes.append(prog)
        return ". ".join(p for p in partes if p)

    def _actualizar_botones_visibles(self):
        """Muestra 'Detener' / 'Detener todas' solo si hay alguna transferencia en curso, y 'Reintentar' solo si
        hay alguna fallida o detenida/incompleta."""
        hay_en_curso = any(t.get("estado") in self._ESTADOS_EN_CURSO for t in self._items)
        hay_reintento = any(t.get("estado") in self._ESTADOS_REINTENTO for t in self._items)
        cambio = False
        if self.btn_detener.IsShown() != hay_en_curso:
            if not hay_en_curso and self.btn_detener.HasFocus():
                self.lista.SetFocus()
            self.btn_detener.Show(hay_en_curso)
            cambio = True
        if self.btn_detener_todas.IsShown() != hay_en_curso:
            if not hay_en_curso and self.btn_detener_todas.HasFocus():
                self.lista.SetFocus()
            self.btn_detener_todas.Show(hay_en_curso)
            cambio = True
        if self.btn_reintentar.IsShown() != hay_reintento:
            if not hay_reintento and self.btn_reintentar.HasFocus():
                self.lista.SetFocus()
            self.btn_reintentar.Show(hay_reintento)
            cambio = True
        if cambio:
            self._panel.Layout()
            self.Layout()

    def _cargar(self):
        """Refresca la lista. Si el CONJUNTO de transferencias no cambió (mismo orden e ids), solo
        actualiza en el sitio las celdas que varían (estado y progreso) SIN mover el foco: así el
        lector no relee la fila cada segundo mientras sube/baja. Solo reconstruye del todo cuando
        cambian los ids (aparece/termina/desaparece una transferencia)."""
        if not self or getattr(self, "_cerrando", False):
            return
        nuevos = self.servicio.obtener_transferencias(self.account_id, drive_id=self._drive_id_filtro())
        ids_nuevos = [t["id"] for t in nuevos]
        self._marcados &= set(ids_nuevos)
        ids_viejos = [t["id"] for t in self._items]
        if ids_nuevos == ids_viejos and self.lista.GetItemCount() == len(nuevos):
            # Mismo conjunto: actualizar solo celdas modificadas, sin tocar el foco.
            self._items = nuevos
            for i, t in enumerate(nuevos):
                estado_col, nombre, op, prog = self._celdas(t)
                for col, val in ((0, estado_col), (3, prog)):
                    if self.lista.texto_celda_completo(i, col) != val:
                        self.lista.SetItem(i, col, val)
                self.lista.establecer_lectura(
                    i, self._lectura_fila(estado_col, nombre, op, prog, t.get("drive_id"))
                )
            self._actualizar_botones_visibles()
            return
        # El conjunto cambió: reconstruir conservando el foco por id (o en la posición vecina si se quitó).
        foco_id = None
        idx = self.lista.GetFocusedItem()
        if 0 <= idx < len(self._items):
            foco_id = self._items[idx]["id"]
        self.lista.Freeze()
        try:
            self.lista.DeleteAllItems()
            self.lista.limpiar_lecturas()
            self._items = nuevos
            nuevo_foco = None
            for i, t in enumerate(self._items):
                estado_col, nombre, op, prog = self._celdas(t)
                pos = self.lista.InsertItem(i, estado_col)
                self.lista.SetItem(pos, 1, nombre)
                self.lista.SetItem(pos, 2, op)
                self.lista.SetItem(pos, 3, prog)
                self.lista.establecer_lectura(
                    pos, self._lectura_fila(estado_col, nombre, op, prog, t.get("drive_id"))
                )
                if t["id"] == foco_id:
                    nuevo_foco = i
            if self._items:
                if nuevo_foco is None:
                    nuevo_foco = min(max(idx, 0), len(self._items) - 1)
                self.lista.Focus(nuevo_foco)
                self.lista.Select(nuevo_foco)
        finally:
            self.lista.Thaw()
        self._actualizar_botones_visibles()

    def _sel(self):
        idx = self.lista.GetFocusedItem()
        if idx == -1:
            idx = self.lista.GetFirstSelected()
        return self._items[idx] if 0 <= idx < len(self._items) else None

    def _seleccionados(self):
        """Transferencias sobre las que actúan las acciones: las marcadas con Espacio/Ctrl+A;
        si no hay ninguna marcada, la que tiene el foco."""
        marcados = [t for t in self._items if t["id"] in self._marcados]
        if marcados:
            return marcados
        t = self._sel()
        return [t] if t else []

    def _repintar_marca(self, idx, t):
        estado_col, nombre, op, prog = self._celdas(t)
        self.lista.SetItem(idx, 0, estado_col)
        self.lista.establecer_lectura(
            idx, self._lectura_fila(estado_col, nombre, op, prog, t.get("drive_id"))
        )

    def _toggle_marca(self):
        idx = self.lista.GetFocusedItem()
        if idx == -1:
            idx = self.lista.GetFirstSelected()
        if not (0 <= idx < len(self._items)):
            return
        t = self._items[idx]
        if t["id"] in self._marcados:
            self._marcados.discard(t["id"])
            estado = _("sin marcar")
        else:
            self._marcados.add(t["id"])
            estado = _("marcado")
        self._repintar_marca(idx, t)
        speak("{0}, {1}".format(t.get("nombre") or "", estado), interrupt=True)

    def _seleccionar_todo(self):
        if not self._items:
            return
        for idx, t in enumerate(self._items):
            self._marcados.add(t["id"])
            self._repintar_marca(idx, t)
        speak(_("Todo marcado ({0}).").format(len(self._items)), interrupt=True)

    def _desmarcar_todo(self):
        for idx, t in enumerate(self._items):
            self._marcados.discard(t["id"])
            self._repintar_marca(idx, t)
        speak(_("Nada marcado."), interrupt=True)

    def _on_char_hook(self, event):
        code = event.GetKeyCode()
        mod = event.GetModifiers()
        if (code == wx.WXK_ESCAPE and mod == wx.MOD_NONE) or (code in (ord("W"), ord("w")) and mod == wx.MOD_CONTROL):
            self._on_close()
            return
        if code in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE) and mod == wx.MOD_NONE:
            self._on_quitar(None)
            return
        if self.FindFocus() is self.lista:
            if code == wx.WXK_SPACE and mod == wx.MOD_NONE:
                self._toggle_marca()
                return
            if code in (ord("A"), ord("a")) and mod == wx.MOD_CONTROL:
                self._seleccionar_todo()
                return
            if code in (ord("A"), ord("a")) and mod == (wx.MOD_CONTROL | wx.MOD_SHIFT):
                self._desmarcar_todo()
                return
        event.Skip()

    def _on_detener(self, event=None):
        sel = self._seleccionados()
        if not sel:
            speak(_("Selecciona una transferencia para detenerla."), interrupt=True)
            return
        en_curso = [t for t in sel if t.get("estado") in self._ESTADOS_EN_CURSO]
        if not en_curso:
            speak(_("La transferencia enfocada no está en curso.") if len(sel) == 1
                  else _("Ninguna de las transferencias marcadas está en curso."), interrupt=True)
            return
        for t in en_curso:
            self.servicio.cancelar_transferencia(t["id"])
        if len(en_curso) == 1:
            speak(_("Deteniendo transferencia: {0}").format(en_curso[0].get("nombre") or ""), interrupt=True)
        else:
            speak(_("Deteniendo {0} transferencias.").format(len(en_curso)), interrupt=True)
        self._cargar()

    def _on_detener_todas(self, event=None):
        en_curso = sum(1 for t in self._items if t.get("estado") in self._ESTADOS_EN_CURSO)
        if not en_curso:
            speak(_("No hay transferencias pendientes ni en curso."), interrupt=True)
            return
        if confirmar(
            self,
            _("¿Detener todas las transferencias pendientes y en curso ({0})?").format(en_curso),
            _("Detener todas las transferencias"),
        ) != wx.ID_YES:
            return
        n = self.servicio.cancelar_todas_transferencias(self.account_id, drive_id=self._drive_id_filtro())
        notificar(_("{0} transferencias detenidas.").format(n) if n
                  else _("No había transferencias activas que detener."))
        self._cargar()

    def _on_reintentar(self, event=None):
        sel = self._seleccionados()
        if not sel:
            speak(_("Selecciona una transferencia para reintentarla."), interrupt=True)
            return
        reintentables = [t for t in sel if t.get("estado") in self._ESTADOS_REINTENTO]
        if not reintentables:
            speak(_("Solo se pueden reintentar transferencias fallidas o detenidas."), interrupt=True)
            return
        for t in reintentables:
            self.servicio.reintentar_transferencia(t["id"])
        if len(reintentables) == 1:
            speak(_("Reintentando: {0}").format(reintentables[0].get("nombre") or ""), interrupt=True)
        else:
            speak(_("Reintentando {0} transferencias.").format(len(reintentables)), interrupt=True)
        self._cargar()

    def _on_lista_key(self, event):
        code = event.GetKeyCode()
        mod = event.GetModifiers()
        if code in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE) and mod == wx.MOD_NONE:
            self._on_quitar(None)
            return
        event.Skip()

    def _on_quitar(self, event):
        sel = self._seleccionados()
        if not sel:
            speak(_("No hay ninguna transferencia seleccionada."), interrupt=True)
            return
        quitables = [t for t in sel if t.get("estado") in self._ESTADOS_TERMINADOS]
        if not quitables:
            speak(_("La transferencia está en curso; deténla primero para poder quitarla.") if len(sel) == 1
                  else _("Las transferencias marcadas están en curso; deténlas primero para poder quitarlas."),
                  interrupt=True)
            return
        for t in quitables:
            self.servicio.quitar_transferencia(t["id"])
            self._marcados.discard(t["id"])
        self._cargar()
        if len(quitables) == 1:
            nombre = quitables[0].get("nombre") or ""
            speak(_("Transferencia quitada de la lista: {0}").format(nombre) if nombre
                  else _("Transferencia quitada de la lista."), interrupt=True)
        elif len(quitables) < len(sel):
            speak(_("{0} transferencias quitadas de la lista (las que siguen en curso se mantienen).").format(len(quitables)),
                  interrupt=True)
        else:
            speak(_("{0} transferencias quitadas de la lista.").format(len(quitables)), interrupt=True)

    def _menu_contextual(self, event):
        if not self._items:
            return
        menu = wx.Menu()
        t = self._sel()
        if t is not None:
            etiq = _("Desmarcar (Espacio)") if t["id"] in self._marcados else _("Marcar (Espacio)")
            it_marca = menu.Append(wx.ID_ANY, etiq)
            self.Bind(wx.EVT_MENU, lambda e: self._toggle_marca(), it_marca)
        it_todo = menu.Append(wx.ID_ANY, _("Marcar todo (Ctrl+A)"))
        self.Bind(wx.EVT_MENU, lambda e: self._seleccionar_todo(), it_todo)
        if self._marcados:
            it_nada = menu.Append(wx.ID_ANY, _("Desmarcar todo"))
            self.Bind(wx.EVT_MENU, lambda e: self._desmarcar_todo(), it_nada)
        sel = self._seleccionados()
        if any(x.get("estado") in self._ESTADOS_EN_CURSO for x in sel) or any(
                x.get("estado") in self._ESTADOS_REINTENTO for x in sel) or any(
                x.get("estado") in self._ESTADOS_TERMINADOS for x in sel):
            menu.AppendSeparator()
        if any(x.get("estado") in self._ESTADOS_EN_CURSO for x in sel):
            it_det = menu.Append(wx.ID_ANY, _("Detener"))
            self.Bind(wx.EVT_MENU, self._on_detener, it_det)
        if any(x.get("estado") in self._ESTADOS_REINTENTO for x in sel):
            it_rei = menu.Append(wx.ID_ANY, _("Reintentar"))
            self.Bind(wx.EVT_MENU, self._on_reintentar, it_rei)
        if any(x.get("estado") in self._ESTADOS_TERMINADOS for x in sel):
            it_qui = menu.Append(wx.ID_ANY, _("Quitar de la lista (Supr)"))
            self.Bind(wx.EVT_MENU, self._on_quitar, it_qui)
        menu.AppendSeparator()
        it_limp = menu.Append(wx.ID_ANY, _("Limpiar terminadas..."))
        self.Bind(wx.EVT_MENU, self._on_limpiar, it_limp)
        self.lista.PopupMenu(menu)
        menu.Destroy()

    def _on_limpiar(self, event):
        """Quita EN LOTE las transferencias terminadas (completadas, fallidas o canceladas), sin
        tocar las que están en curso. El usuario elige qué grupo con botones accesibles."""
        opciones = [
            (_("Solo las &completadas"), ("completada",)),
            (_("Solo las &fallidas"), ("fallida",)),
            (_("Solo las c&anceladas"), ("cancelada",)),
            (_("&Todas las terminadas"), ("completada", "fallida", "cancelada")),
        ]
        idx = elegir_opcion(self, _("¿Qué transferencias terminadas quieres quitar de la lista?"),
                            _("Limpiar transferencias"), [o[0] for o in opciones])
        if idx is None:
            return
        estados = opciones[idx][1]
        n = self.servicio.limpiar_transferencias(self.account_id, estados, drive_id=self._drive_id_filtro())
        for t in list(self._items):
            if t.get("estado") in estados:
                self._marcados.discard(t["id"])
        notificar(_("{0} transferencias quitadas de la lista.").format(n) if n
                  else _("No había transferencias terminadas que quitar."))
        self._cargar()


class EditarSyncCarpetaDialog(wx.Dialog):
    """Alta o edición de una carpeta del PC sincronizada en una dirección con Telegram Drive."""

    _PERIODICIDADES = [
        (0, True, _("Inmediata en tiempo real (al detectar cambios)")),
        (0, False, _("Solo manual")),
        (5, False, _("Cada 5 minutos")),
        (15, False, _("Cada 15 minutos")),
        (30, False, _("Cada 30 minutos")),
        (60, False, _("Cada hora")),
    ]
    _MODOS = [
        ("sha256", _("SHA-256 (exacto, coincide con Drive)")),
        ("crc32", _("CRC32 (comprobación rápida)")),
    ]

    def __init__(self, parent, svc, account_id, drive_id, carpeta_actual_id=None,
                 carpeta_actual_ruta="/", pair=None):
        titulo = _("Editar carpeta sincronizada") if pair else _("Añadir carpeta del PC a sincronizar")
        super().__init__(parent, title=titulo, size=(580, 420),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER, name=titulo)
        self.svc = svc
        self.account_id = account_id
        self.drive_id = drive_id
        self.carpeta_actual_id = carpeta_actual_id
        self.carpeta_actual_ruta = carpeta_actual_ruta or "/"
        self._pair = pair
        self.datos = None

        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=_("Carpeta de tu PC (solo origen; nunca se modificará):")),
              0, wx.LEFT | wx.TOP, 8)
        fila_dir = wx.BoxSizer(wx.HORIZONTAL)
        self.txt_dir = AccessibleTextCtrl(
            self, value=(pair.local_dir if pair else ""),
            name=_("Carpeta local del PC"),
            ayuda_texto=_("Ruta de la carpeta del ordenador que se copiará y actualizará hacia la nube."))
        fila_dir.Add(self.txt_dir, 1, wx.EXPAND | wx.RIGHT, 5)
        btn_explorar = wx.Button(self, label=_("&Explorar..."), name=_("Elegir carpeta del PC"))
        btn_explorar.Bind(wx.EVT_BUTTON, self._on_explorar)
        fila_dir.Add(btn_explorar, 0)
        s.Add(fila_dir, 0, wx.EXPAND | wx.ALL, 8)

        s.Add(wx.StaticText(self, label=_("Nombre descriptivo:")), 0, wx.LEFT | wx.TOP, 6)
        self.txt_nombre = AccessibleTextCtrl(
            self, value=(pair.nombre if pair else ""),
            name=_("Nombre descriptivo de la sincronización"))
        s.Add(self.txt_nombre, 0, wx.EXPAND | wx.ALL, 8)

        self._destinos = []
        if pair is not None:
            dest_label = _("Carpeta configurada")
            if pair.remote_parent_id:
                it_dest = self.svc.repo.obtener_item(pair.remote_parent_id)
                if it_dest:
                    dest_label = it_dest.path or it_dest.name
            else:
                dest_label = _("Raíz de la nube (/)")
            self._destinos.append((pair.remote_parent_id, dest_label))
        if self.carpeta_actual_id and (pair is None or pair.remote_parent_id != self.carpeta_actual_id):
            self._destinos.append((self.carpeta_actual_id, _("Carpeta actual: {0}").format(self.carpeta_actual_ruta)))
        if not any(d[0] is None for d in self._destinos):
            self._destinos.append((None, _("Raíz de la nube (/)")))

        s.Add(wx.StaticText(self, label=_("Carpeta de destino en Telegram Drive:")), 0, wx.LEFT | wx.TOP, 6)
        self.choice_dest = wx.Choice(self, choices=[d[1] for d in self._destinos],
                                     name=_("Carpeta destino en Drive"))
        self.choice_dest.SetSelection(0)
        s.Add(self.choice_dest, 0, wx.EXPAND | wx.ALL, 8)

        s.Add(wx.StaticText(self, label=_("Método para detectar cambios:")), 0, wx.LEFT | wx.TOP, 6)
        self.choice_hash = wx.Choice(self, choices=[m[1] for m in self._MODOS],
                                     name=_("Método de huella para detectar cambios"))
        idx_hash = 1 if (pair and pair.hash_mode == "crc32") else 0
        self.choice_hash.SetSelection(idx_hash)
        s.Add(self.choice_hash, 0, wx.EXPAND | wx.ALL, 8)

        s.Add(wx.StaticText(self, label=_("Periodicidad de sincronización:")), 0, wx.LEFT | wx.TOP, 6)
        self.choice_int = wx.Choice(self, choices=[p[2] for p in self._PERIODICIDADES],
                                    name=_("Periodicidad de sincronización"))
        if pair is None or bool(getattr(pair, "watch_changes", True)):
            idx_int = 0
        else:
            val_int = int(getattr(pair, "interval_min", 0) or 0)
            idx_int = next(
                (i for i, (m, w, _l) in enumerate(self._PERIODICIDADES) if not w and m == val_int),
                1 if val_int <= 0 else 3,
            )
        self.choice_int.SetSelection(idx_int)
        s.Add(self.choice_int, 0, wx.EXPAND | wx.ALL, 8)

        self.cb_mirror = wx.CheckBox(
            self,
            label=_("Enviar a la Papelera de Drive si elimino un archivo de la carpeta del PC"),
            name=_("Reflejar borrados locales en la Papelera"))
        self.cb_mirror.SetValue(bool(pair.mirror_deletes) if pair else False)
        s.Add(self.cb_mirror, 0, wx.ALL, 8)

        self.cb_enabled = wx.CheckBox(self, label=_("Sincronización activa"),
                                      name=_("Sincronización activa"))
        self.cb_enabled.SetValue(bool(pair.enabled) if pair else True)
        s.Add(self.cb_enabled, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        btns = wx.StdDialogButtonSizer()
        ok = wx.Button(self, wx.ID_OK, _("&Guardar"))
        ok.SetDefault()
        ok.Bind(wx.EVT_BUTTON, self._on_ok)
        btns.AddButton(ok)
        btns.AddButton(wx.Button(self, wx.ID_CANCEL, _("&Cancelar")))
        btns.Realize()
        s.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 8)
        self.SetSizer(s)
        self.Fit()
        self.SetMinSize((560, 420))
        self.CenterOnParent()
        self.txt_dir.SetFocus()

    def _on_explorar(self, event):
        dlg = wx.DirDialog(self, _("Elige la carpeta del PC a sincronizar"))
        if dlg.ShowModal() == wx.ID_OK:
            ruta = dlg.GetPath()
            self.txt_dir.SetValue(ruta)
            if not self.txt_nombre.GetValue().strip():
                import os
                self.txt_nombre.SetValue(os.path.basename(ruta.rstrip("\\/")) or ruta)
        dlg.Destroy()

    def _on_ok(self, event):
        import os
        ruta = self.txt_dir.GetValue().strip()
        if not ruta or not os.path.isdir(ruta):
            mostrar_info(self, _("Elige una carpeta local válida en el ordenador."),
                         _("Carpeta no válida"))
            self.txt_dir.SetFocus()
            return
        nombre = self.txt_nombre.GetValue().strip() or os.path.basename(ruta.rstrip("\\/")) or ruta
        dest_idx = max(0, self.choice_dest.GetSelection())
        hash_idx = max(0, self.choice_hash.GetSelection())
        int_idx = max(0, self.choice_int.GetSelection())
        interval_min, watch_changes, _lbl = self._PERIODICIDADES[int_idx]
        self.datos = {
            "local_dir": ruta,
            "nombre": nombre,
            "remote_parent_id": self._destinos[dest_idx][0],
            "hash_mode": self._MODOS[hash_idx][0],
            "interval_min": interval_min,
            "mirror_deletes": bool(self.cb_mirror.GetValue()),
            "watch_changes": bool(watch_changes),
            "enabled": bool(self.cb_enabled.GetValue()),
        }
        self.EndModal(wx.ID_OK)


class SincronizarCarpetaDialog(wx.Frame):
    """Ventana no modal que gestiona las carpetas del PC sincronizadas (PC → Drive)
    sin bloquear Telegram Drive ni las ventanas de chats."""

    def __init__(self, parent, svc, sync_svc, account_id, drive_id,
                 carpeta_actual_id=None, carpeta_actual_ruta="/", on_refrescar_cb=None):
        super().__init__(parent, title=_("Sincronización de carpetas del PC (PC → Nube)"),
                         size=(780, 440), style=wx.DEFAULT_FRAME_STYLE,
                         name=_("Sincronización de carpetas del PC"))
        self._parent_drive = parent
        self.svc = svc
        self.sync_svc = sync_svc
        self.account_id = account_id
        self.drive_id = drive_id
        self.carpeta_actual_id = carpeta_actual_id
        self.carpeta_actual_ruta = carpeta_actual_ruta or "/"
        self._on_refrescar_cb = on_refrescar_cb
        self._pares = []
        self._filas_estado = []
        self._filas_meta = []
        self._cerrando = False

        self._panel = wx.Panel(self)
        s = wx.BoxSizer(wx.VERTICAL)
        info = wx.StaticText(self._panel, label=_(
            "Copia y actualiza carpetas de tu ordenador hacia esta nube en una sola dirección "
            "(PC → Drive). Si un archivo cambia su huella (SHA-256 o CRC32), se sube la nueva versión."))
        info.Wrap(740)
        s.Add(info, 0, wx.ALL, 8)

        self.lista = AccessibleListCtrl(
            self._panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            name=_("Carpetas sincronizadas"),
            ayuda_texto=_("Lista de carpetas vinculadas para sincronizar hacia esta nube. Elige una y pulsa Sincronizar ahora o gestiona sus ajustes. Escape o Ctrl+W para cerrar."))
        self.lista.InsertColumn(0, _("Nombre"), width=150)
        self.lista.InsertColumn(1, _("Carpeta PC"), width=200)
        self.lista.InsertColumn(2, _("Destino Drive"), width=105)
        self.lista.InsertColumn(3, _("Periodicidad"), width=135)
        self.lista.InsertColumn(4, _("Estado"), width=190)
        self.lista.Bind(wx.EVT_LIST_ITEM_FOCUSED, lambda e: (e.Skip(), self._actualizar_botones_accion()))
        self.lista.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda e: (e.Skip(), self._actualizar_botones_accion()))
        s.Add(self.lista, 1, wx.EXPAND | wx.ALL, 6)

        fila = wx.BoxSizer(wx.HORIZONTAL)
        for etq, hnd, attr in (
                (_("&Añadir carpeta..."), self._on_anadir, None),
                (_("&Sincronizar ahora"), self._on_sincronizar, "btn_sync"),
                (_("&Editar..."), self._on_editar, None),
                (_("&Pausar"), self._on_toggle, "btn_toggle"),
                (_("&Borrar sincronización"), self._on_quitar, None),
                (_("&Ver registro..."), self._on_ver_log, None)):
            b = wx.Button(self._panel, label=etq)
            b.Bind(wx.EVT_BUTTON, hnd)
            if attr:
                setattr(self, attr, b)
            fila.Add(b, 0, wx.ALL, 3)
        fila.AddStretchSpacer()
        b_cerrar = wx.Button(self._panel, wx.ID_CLOSE, _("Cerra&r"))
        b_cerrar.Bind(wx.EVT_BUTTON, self._on_close)
        fila.Add(b_cerrar, 0, wx.ALL, 3)
        s.Add(fila, 0, wx.EXPAND | wx.ALL, 6)

        self._panel.SetSizer(s)
        self.CenterOnParent()
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self._cargar()
        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda e: self._refrescar_estados_en_vivo(), self._timer)
        self._timer.Start(1000)
        self.lista.SetFocus()

    def _on_char_hook(self, event):
        code = event.GetKeyCode()
        mod = event.GetModifiers()
        if (code == wx.WXK_ESCAPE and mod == wx.MOD_NONE) or (code in (ord("W"), ord("w")) and mod == wx.MOD_CONTROL):
            self._on_close()
            return
        event.Skip()

    def _on_close(self, event=None):
        if getattr(self, "_cerrando", False):
            return
        self._cerrando = True
        try:
            if hasattr(self, "_timer") and self._timer.IsRunning():
                self._timer.Stop()
        except Exception:
            pass
        p = getattr(self, "_parent_drive", None)
        if p is not None:
            try:
                if getattr(p, "_dlg_sync_pc", None) is self:
                    p._dlg_sync_pc = None
                if bool(p):
                    p.Raise()
                    p._refrescar(silencioso=True)
                    if hasattr(p, "lista") and p.lista:
                        p.lista.SetFocus()
            except Exception:
                pass
        self.Destroy()

    def cambiar_nube(self, drive_id, carpeta_actual_id=None, carpeta_actual_ruta="/"):
        self.drive_id = drive_id
        self.carpeta_actual_id = carpeta_actual_id
        self.carpeta_actual_ruta = carpeta_actual_ruta or "/"
        self._cargar()

    def _formatear_par(self, p):
        if p.remote_parent_id:
            it_dest = self.svc.repo.obtener_item(p.remote_parent_id)
            dest = (it_dest.path or it_dest.name) if it_dest else _("Carpeta eliminada")
        else:
            dest = "/"
        huella = "CRC32" if p.hash_mode == "crc32" else "SHA-256"
        watch = bool(getattr(p, "watch_changes", True))
        if watch:
            modo = f"{huella} · " + _("Tiempo real")
        elif p.interval_min > 0:
            modo = f"{huella} · " + _("{0} min").format(p.interval_min)
        else:
            modo = f"{huella} · " + _("Manual")
        activo = self.sync_svc.progreso_activo(p.id) if hasattr(self.sync_svc, "progreso_activo") else ""
        if not p.enabled:
            est = _("Pausada")
        elif activo:
            est = activo
        elif p.last_status:
            est = f"{p.last_status} ({p.last_sync_at or ''})".strip()
        else:
            est = _("Vigilando") if watch else (_("Pendiente") if p.interval_min else _("Manual"))
        lectura = f"{p.nombre}. {p.local_dir}. {_('Destino')}: {dest}. {modo}. {est}"
        meta = (p.id, p.nombre, p.local_dir, p.remote_parent_id, p.hash_mode,
                int(p.interval_min or 0), watch, bool(p.enabled))
        return dest, modo, est, lectura, meta

    def _cargar(self):
        if getattr(self, "_cerrando", False):
            return
        foco = None
        sel_idx = self.lista.GetFocusedItem()
        if 0 <= sel_idx < len(self._pares):
            foco = self._pares[sel_idx].id
        self.lista.DeleteAllItems()
        self.lista.limpiar_lecturas()
        self._pares = self.sync_svc.listar_pares(self.account_id, drive_id=self.drive_id)
        self._filas_estado = []
        self._filas_meta = []
        nuevo = 0
        for i, p in enumerate(self._pares):
            dest, modo, est, lectura, meta = self._formatear_par(p)
            pos = self.lista.InsertItem(i, p.nombre)
            self.lista.SetItem(pos, 1, p.local_dir)
            self.lista.SetItem(pos, 2, dest)
            self.lista.SetItem(pos, 3, modo)
            self.lista.SetItem(pos, 4, est)
            self.lista.establecer_lectura(pos, lectura)
            self._filas_estado.append(est)
            self._filas_meta.append(meta)
            if p.id == foco:
                nuevo = i
        if self._pares:
            self.lista.Focus(nuevo)
            self.lista.Select(nuevo)
        self._actualizar_botones_accion()

    def _actualizar_botones_accion(self):
        btn_t = getattr(self, "btn_toggle", None)
        btn_s = getattr(self, "btn_sync", None)
        p = self._sel()
        cambio = False
        if p is None:
            if btn_t is not None:
                btn_t.Enable(False)
            if btn_s is not None:
                btn_s.Enable(False)
            return
        if btn_t is not None:
            btn_t.Enable(True)
            nueva_t = _("&Pausar") if p.enabled else _("&Reanudar")
            if btn_t.GetLabel() != nueva_t:
                btn_t.SetLabel(nueva_t)
                cambio = True
        if btn_s is not None:
            btn_s.Enable(True)
            en_curso = bool(self.sync_svc.progreso_activo(p.id)) if hasattr(self.sync_svc, "progreso_activo") else False
            nueva_s = _("&Detener sincronización") if en_curso else _("&Sincronizar ahora")
            if btn_s.GetLabel() != nueva_s:
                btn_s.SetLabel(nueva_s)
                cambio = True
        if cambio:
            self._panel.Layout()

    def _actualizar_btn_toggle(self):
        self._actualizar_botones_accion()

    def _refrescar_estados_en_vivo(self):
        if getattr(self, "_cerrando", False):
            return
        try:
            pares = self.sync_svc.listar_pares(self.account_id, drive_id=self.drive_id)
        except Exception:
            return
        metas_nuevas = []
        formateados = []
        for p in pares:
            dest, modo, est, lectura, meta = self._formatear_par(p)
            metas_nuevas.append(meta)
            formateados.append((est, lectura))
        if metas_nuevas != self._filas_meta:
            self._cargar()
            return
        self._pares = pares
        for i, (est, lectura) in enumerate(formateados):
            if i < len(self._filas_estado) and est != self._filas_estado[i]:
                self._filas_estado[i] = est
                self.lista.SetItem(i, 4, est)
                self.lista.establecer_lectura(i, lectura)
        self._actualizar_botones_accion()

    def _sel(self):
        idx = self.lista.GetFocusedItem()
        return self._pares[idx] if 0 <= idx < len(self._pares) else None

    def _on_anadir(self, event):
        dlg = EditarSyncCarpetaDialog(
            self, self.svc, self.account_id, self.drive_id,
            carpeta_actual_id=self.carpeta_actual_id,
            carpeta_actual_ruta=self.carpeta_actual_ruta,
        )
        if dlg.ShowModal() == wx.ID_OK and dlg.datos:
            try:
                self.sync_svc.crear_par(
                    self.account_id, self.drive_id, **dlg.datos
                )
                self._cargar()
                speak(_("Carpeta añadida para sincronizar."), interrupt=True)
            except Exception as e:
                mostrar_info(self, str(e), _("Error"))
        dlg.Destroy()

    def _on_editar(self, event):
        p = self._sel()
        if not p:
            return
        dlg = EditarSyncCarpetaDialog(
            self, self.svc, self.account_id, self.drive_id,
            carpeta_actual_id=self.carpeta_actual_id,
            carpeta_actual_ruta=self.carpeta_actual_ruta, pair=p,
        )
        if dlg.ShowModal() == wx.ID_OK and dlg.datos:
            try:
                self.sync_svc.actualizar_par(p.id, **dlg.datos)
                self._cargar()
                speak(_("Configuración guardada."), interrupt=True)
            except Exception as e:
                mostrar_info(self, str(e), _("Error"))
        dlg.Destroy()

    def _on_toggle(self, event):
        p = self._sel()
        if not p:
            return
        nuevo = not p.enabled
        self.sync_svc.actualizar_par(p.id, enabled=nuevo)
        reanudar_run = (
            nuevo
            and hasattr(self.sync_svc, "consumir_pausada_en_curso")
            and self.sync_svc.consumir_pausada_en_curso(p.id)
        )
        self._cargar()
        if reanudar_run:
            p_actual = self.sync_svc.obtener_par(p.id) or p
            self._lanzar_sync_par(p_actual, mensaje_inicio=_("Sincronización reanudada: {0}...").format(p.nombre))
        else:
            speak(_("Sincronización reanudada.") if nuevo else _("Sincronización pausada."), interrupt=True)

    def _on_quitar(self, event):
        p = self._sel()
        if not p:
            return
        if confirmar(self, _("¿Borrar la sincronización «{0}»?\n"
                             "No se borrará ningún archivo ni de tu PC ni de Drive.").format(p.nombre),
                     _("Borrar sincronización")) != wx.ID_YES:
            return
        self.sync_svc.eliminar_par(p.id)
        self._cargar()
        speak(_("Sincronización borrada."), interrupt=True)

    def _on_ver_log(self, event=None):
        p = self._sel()
        dlg = RegistroSyncDialog(
            self, self.sync_svc, self.drive_id,
            pair_id=(p.id if p else None), pair_nombre=(p.nombre if p else ""),
        )
        dlg.ShowModal()
        dlg.Destroy()

    def _on_sincronizar(self, event):
        p = self._sel()
        if not p:
            return
        if hasattr(self.sync_svc, "progreso_activo") and self.sync_svc.progreso_activo(p.id):
            if hasattr(self.sync_svc, "cancelar_par"):
                self.sync_svc.cancelar_par(p.id, motivo="detenida")
            speak(_("Deteniendo sincronización: {0}").format(p.nombre), interrupt=True)
            self._refrescar_estados_en_vivo()
            return
        self._lanzar_sync_par(p)

    def _lanzar_sync_par(self, p, mensaje_inicio: str = ""):
        speak(mensaje_inicio or _("Sincronizando {0} hacia Telegram Drive...").format(p.nombre), interrupt=True)

        def _bg(ctx):
            return self.sync_svc.sincronizar_par(p.id)

        def _fin(res, err):
            if err:
                notificar(_("Error al sincronizar {0}: {1}").format(p.nombre, err))
            elif res and res.get("pausada"):
                notificar(_("Sincronización pausada ({0}).").format(p.nombre))
            elif res and res.get("detenida"):
                notificar(_("Sincronización detenida ({0}).").format(p.nombre))
            elif res and res.get("omitido"):
                notificar(res.get("motivo") or _("Ya hay una sincronización en curso."))
            else:
                r = res or {}
                notificar(_("Sincronización completada ({0}): {1} subidos, {2} actualizados, {3} sin cambios.").format(
                    p.nombre, r.get("subidos", 0), r.get("actualizados", 0), r.get("sin_cambios", 0)))
            if callable(self._on_refrescar_cb):
                try:
                    self._on_refrescar_cb()
                except Exception:
                    pass
            if not self or getattr(self, "_cerrando", False):
                return
            self._cargar()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)
        wx.CallLater(150, lambda: self._refrescar_estados_en_vivo()
                     if (self and not getattr(self, "_cerrando", False)) else None)


class RegistroSyncDialog(wx.Dialog):
    """Muestra el historial/log de sincronizaciones PC → Drive (subidos, errores, etc.)."""

    def __init__(self, parent, sync_svc, drive_id, pair_id=None, pair_nombre=""):
        super().__init__(parent, title=_("Registro de sincronización"),
                         size=(760, 460), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
                         name=_("Registro de sincronización"))
        self.sync_svc = sync_svc
        self.drive_id = drive_id
        self.pair_id = pair_id

        s = wx.BoxSizer(wx.VERTICAL)
        fila_top = wx.BoxSizer(wx.HORIZONTAL)
        fila_top.Add(wx.StaticText(self, label=_("Mostrar:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        opciones = [_("Todas las carpetas de esta nube"), _("Solo errores")]
        if pair_id:
            opciones.insert(0, _("Solo carpeta seleccionada ({0})").format(pair_nombre or pair_id))
        self.choice_filtro = wx.Choice(self, choices=opciones, name=_("Filtro de registro"))
        self.choice_filtro.SetSelection(0)
        self.choice_filtro.Bind(wx.EVT_CHOICE, lambda e: self._cargar())
        fila_top.Add(self.choice_filtro, 1, wx.EXPAND)
        s.Add(fila_top, 0, wx.EXPAND | wx.ALL, 8)

        self.lista = AccessibleListCtrl(
            self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            name=_("Entradas del registro de sincronización"),
            ayuda_texto=_("Historial de archivos subidos, actualizados, errores y resúmenes de cada sincronización."))
        self.lista.InsertColumn(0, _("Fecha y hora"), width=145)
        self.lista.InsertColumn(1, _("Carpeta"), width=130)
        self.lista.InsertColumn(2, _("Resultado"), width=95)
        self.lista.InsertColumn(3, _("Archivo"), width=190)
        self.lista.InsertColumn(4, _("Detalle"), width=190)
        s.Add(self.lista, 1, wx.EXPAND | wx.ALL, 6)

        fila = wx.BoxSizer(wx.HORIZONTAL)
        for etq, hnd in (
                (_("&Actualizar"), lambda e: self._cargar()),
                (_("&Limpiar registro"), self._on_limpiar)):
            b = wx.Button(self, label=etq)
            b.Bind(wx.EVT_BUTTON, hnd)
            fila.Add(b, 0, wx.ALL, 4)
        fila.AddStretchSpacer()
        fila.Add(wx.Button(self, wx.ID_CANCEL, _("Cerra&r")), 0, wx.ALL, 4)
        s.Add(fila, 0, wx.EXPAND | wx.ALL, 6)

        self.SetSizer(s)
        self.CenterOnParent()
        self._cargar()
        self.lista.SetFocus()
        try:
            habilitar_escape_cierre(self)
        except Exception:
            pass

    @staticmethod
    def _accion_legible(clave):
        mapa = {
            "subido": _("Subido"),
            "actualizado": _("Actualizado"),
            "papelera": _("A papelera"),
            "error": _("Error"),
            "pausada": _("Pausada"),
            "detenida": _("Detenida"),
            "resumen": _("Completada"),
        }
        return mapa.get(clave, clave)

    def _cargar(self):
        self.lista.DeleteAllItems()
        self.lista.limpiar_lecturas()
        sel = self.choice_filtro.GetSelection()
        pid = self.pair_id if (self.pair_id and sel == 0) else None
        solo_err = (sel == (2 if self.pair_id else 1))
        entradas = self.sync_svc.listar_logs(drive_id=self.drive_id, pair_id=pid, solo_errores=solo_err)
        for i, e in enumerate(entradas):
            ts = (e["timestamp"] or "").replace("T", " ")
            acc = self._accion_legible(e["accion"])
            carp = e["pair_nombre"] or "-"
            arch = e["rel_path"] or "-"
            det = e["detalle"] or ""
            pos = self.lista.InsertItem(i, ts)
            self.lista.SetItem(pos, 1, carp)
            self.lista.SetItem(pos, 2, acc)
            self.lista.SetItem(pos, 3, arch)
            self.lista.SetItem(pos, 4, det)
            self.lista.establecer_lectura(pos, f"{acc}. {arch}. {carp}. {det}. {ts}".strip(". "))
        if entradas:
            self.lista.Focus(0)
            self.lista.Select(0)

    def _on_limpiar(self, event):
        if confirmar(self, _("¿Vaciar el historial del registro de sincronización de esta nube?"),
                     _("Limpiar registro")) != wx.ID_YES:
            return
        self.sync_svc.limpiar_logs(drive_id=self.drive_id)
        self._cargar()
        speak(_("Registro limpiado."), interrupt=True)


class ConfigurarColumnasDriveDialog(wx.Dialog):
    """Permite activar, desactivar y reordenar las columnas visibles de Telegram Drive
    (sincronizado con la plantilla `tgdrive_items`). Usa AccessibleListCtrl para máxima
    compatibilidad con NVDA y JAWS."""

    def __init__(self, parent):
        super().__init__(parent, title=_("Columnas de Telegram Drive"),
                         size=(660, 480), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
                         name=_("Columnas de Telegram Drive"))
        from app.core.config_manager import config
        from app.core.plantillas import definicion, columnas_de_plantilla, encabezado_campo

        self._def = definicion("tgdrive_items") or {"campos": [("nombre", lambda: _("Nombre"))], "default": "{nombre}", "presets": []}
        self._desc_campos = {c: fn() for c, fn in self._def["campos"]}
        tpl_actual = (config.get("accessibility", "tgdrive_items", "") or self._def["default"]).strip()
        self._filas = self._orden_inicial_desde_plantilla(tpl_actual, columnas_de_plantilla, encabezado_campo)
        self.plantilla_resultante = None

        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=_(
            "Pulsa Espacio para mostrar u ocultar una columna, y usa Subir/Bajar "
            "(o Alt+Arriba / Alt+Abajo) para elegir su orden:")), 0, wx.ALL, 8)

        cuerpo = wx.BoxSizer(wx.HORIZONTAL)
        self.lista_cols = AccessibleListCtrl(
            self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            name=_("Columnas de Telegram Drive"),
            ayuda_texto=_("Espacio alterna si la columna está mostrada u oculta. Alt+Arriba y Alt+Abajo cambian el orden."))
        self.lista_cols.InsertColumn(0, _("Estado"), width=90)
        self.lista_cols.InsertColumn(1, _("Columna"), width=130)
        self.lista_cols.InsertColumn(2, _("Descripción"), width=290)
        self.lista_cols.Bind(wx.EVT_KEY_DOWN, self._on_lista_key)
        cuerpo.Add(self.lista_cols, 1, wx.EXPAND | wx.ALL, 6)

        col_btns = wx.BoxSizer(wx.VERTICAL)
        for etq, hnd in (
                (_("Mostrar / Ocultar (&Espacio)"), lambda e: self._alternar_visible()),
                (_("&Subir"), lambda e: self._mover(-1)),
                (_("&Bajar"), lambda e: self._mover(1)),
                (_("Restaurar por &defecto"), self._on_restaurar)):
            b = wx.Button(self, label=etq)
            b.Bind(wx.EVT_BUTTON, hnd)
            col_btns.Add(b, 0, wx.EXPAND | wx.ALL, 4)
        cuerpo.Add(col_btns, 0, wx.ALL, 4)
        s.Add(cuerpo, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 4)

        s.Add(wx.StaticText(self, label=_("Vista previa:")), 0, wx.LEFT | wx.TOP, 8)
        self.txt_preview = AccessibleTextCtrl(
            self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 70),
            name=_("Vista previa de columnas de Drive"))
        s.Add(self.txt_preview, 0, wx.EXPAND | wx.ALL, 8)

        btns = wx.StdDialogButtonSizer()
        b_ok = wx.Button(self, wx.ID_OK, _("&Guardar"))
        b_ok.SetDefault()
        b_ok.Bind(wx.EVT_BUTTON, self._on_guardar)
        btns.AddButton(b_ok)
        btns.AddButton(wx.Button(self, wx.ID_CANCEL, _("&Cancelar")))
        btns.Realize()
        s.Add(btns, 0, wx.ALIGN_RIGHT | wx.ALL, 8)

        self.SetSizer(s)
        self.CenterOnParent()
        self._poblar_lista(0)
        self.lista_cols.SetFocus()
        try:
            habilitar_escape_cierre(self)
        except Exception:
            pass

    def _orden_inicial_desde_plantilla(self, tpl, columnas_de_plantilla, encabezado_campo):
        activas = [c for c, _e in columnas_de_plantilla(tpl)]
        disponibles = [c for c, _fn in self._def["campos"]]
        vistas = set()
        filas = []
        for c in activas:
            if c in self._desc_campos and c not in vistas:
                vistas.add(c)
                filas.append([c, encabezado_campo(c), self._desc_campos[c], True])
        for c in disponibles:
            if c not in vistas:
                vistas.add(c)
                filas.append([c, encabezado_campo(c), self._desc_campos[c], False])
        return filas

    def _poblar_lista(self, sel=0):
        self.lista_cols.DeleteAllItems()
        self.lista_cols.limpiar_lecturas()
        for i, (_c, enc, desc, act) in enumerate(self._filas):
            est = _("Mostrada") if act else _("Oculta")
            pos = self.lista_cols.InsertItem(i, est)
            self.lista_cols.SetItem(pos, 1, enc)
            self.lista_cols.SetItem(pos, 2, desc)
            self.lista_cols.establecer_lectura(pos, f"{est}. {enc}. {desc}")
        if self._filas:
            idx = max(0, min(sel, len(self._filas) - 1))
            self.lista_cols.Focus(idx)
            self.lista_cols.Select(idx)
            self.lista_cols.EnsureVisible(idx)
        self._refrescar_preview()

    def _idx_sel(self):
        idx = self.lista_cols.GetFocusedItem()
        if idx == wx.NOT_FOUND:
            idx = self.lista_cols.GetFirstSelected()
        return idx if 0 <= idx < len(self._filas) else -1

    def _construir_plantilla(self):
        activas = [c for c, _e, _d, act in self._filas if act]
        if not activas:
            return ""
        partes = []
        for idx, c in enumerate(activas):
            tok = f"{{{c}}}"
            if idx == 0:
                partes.append(tok)
            elif activas[idx - 1] == "marcado":
                partes.append(" " + tok)
            else:
                partes.append(". " + tok)
        return "".join(partes)

    def _refrescar_preview(self):
        from app.core.plantillas import render_ejemplo
        tpl = self._construir_plantilla()
        activas_enc = [enc for _c, enc, _d, act in self._filas if act]
        enc = ", ".join(activas_enc) if activas_enc else _("(ninguna)")
        ej = render_ejemplo("tgdrive_items", tpl) if tpl else ""
        txt = _("Columnas (en orden): {0}").format(enc)
        if ej:
            txt += "\n" + _("Ejemplo de fila: {0}").format(ej)
        self.txt_preview.ChangeValue(txt)

    def _on_lista_key(self, event):
        mod = event.GetModifiers()
        code = event.GetKeyCode()
        if mod == wx.MOD_NONE and code == wx.WXK_SPACE:
            self._alternar_visible()
            return
        if mod == wx.MOD_ALT and code == wx.WXK_UP:
            self._mover(-1)
            return
        if mod == wx.MOD_ALT and code == wx.WXK_DOWN:
            self._mover(1)
            return
        event.Skip()

    def _alternar_visible(self):
        idx = self._idx_sel()
        if idx < 0:
            return
        self._filas[idx][3] = not self._filas[idx][3]
        _c, enc, desc, act = self._filas[idx]
        est = _("Mostrada") if act else _("Oculta")
        self.lista_cols.SetItem(idx, 0, est)
        self.lista_cols.establecer_lectura(idx, f"{est}. {enc}. {desc}")
        self._refrescar_preview()
        speak(f"{enc}: {est.lower()}", interrupt=True)

    def _mover(self, delta: int):
        idx = self._idx_sel()
        if idx < 0:
            return
        nuevo = idx + delta
        if not (0 <= nuevo < len(self._filas)):
            return
        self._filas[idx], self._filas[nuevo] = self._filas[nuevo], self._filas[idx]
        self._poblar_lista(nuevo)
        self.lista_cols.SetFocus()
        speak(_("{0}, posición {1} de {2}").format(
            self._filas[nuevo][1], nuevo + 1, len(self._filas)), interrupt=True)

    def _on_restaurar(self, event):
        from app.core.plantillas import columnas_de_plantilla, encabezado_campo
        self._filas = self._orden_inicial_desde_plantilla(
            self._def["default"], columnas_de_plantilla, encabezado_campo)
        self._poblar_lista(0)
        self.lista_cols.SetFocus()
        speak(_("Columnas restauradas al orden por defecto."), interrupt=True)

    def _on_guardar(self, event):
        tpl = self._construir_plantilla()
        if not tpl:
            mostrar_info(self, _("Marca al menos una columna para mostrar en Telegram Drive."),
                         _("Columnas de Telegram Drive"))
            self.lista_cols.SetFocus()
            return
        from app.core.config_manager import config
        from app.core.event_bus import event_bus
        config.set("accessibility", "tgdrive_items", tpl)
        if all(plant != tpl for _n, plant in self._def.get("presets", [])):
            config.set("accessibility", "tgdrive_items_custom", tpl)
        else:
            config.set("accessibility", "tgdrive_items_custom", "")
        config.save()
        self.plantilla_resultante = tpl
        event_bus.emit("plantillas_actualizadas")
        self.EndModal(wx.ID_OK)


class DebugLogDriveDialog(wx.Dialog):
    """Visor accesible del registro detallado de depuración de Telegram Drive."""

    def __init__(self, parent):
        super().__init__(
            parent,
            title=_("Registro de depuración de Telegram Drive"),
            size=(780, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Registro de depuración de Telegram Drive"),
        )
        from app.services.tgdrive import tgdrive_debug as drv_debug
        self._drv_debug = drv_debug

        s = wx.BoxSizer(wx.VERTICAL)
        ruta = str(drv_debug.ruta_debug_log())
        estado = _("ACTIVADO") if drv_debug.tgdrive_debug_activo() else _("DESACTIVADO (actívalo en Preferencias → Telegram Drive)")
        lbl = wx.StaticText(self, label=_("Estado: {0}\nArchivo: {1}").format(estado, ruta))
        lbl.Wrap(740)
        s.Add(lbl, 0, wx.ALL, 8)

        self.txt_log = AccessibleTextCtrl(
            self,
            value="",
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL,
            name=_("Contenido del registro de depuración"),
            ayuda_texto=_("Muestra los archivos subidos, ignorados (con su motivo) y el tiempo de cada subida."),
        )
        s.Add(self.txt_log, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        fila = wx.BoxSizer(wx.HORIZONTAL)
        b_act = wx.Button(self, label=_("Act&ualizar"))
        b_act.Bind(wx.EVT_BUTTON, lambda e: self._cargar())
        fila.Add(b_act, 0, wx.ALL, 4)

        b_cop = wx.Button(self, label=_("&Copiar todo"))
        b_cop.Bind(wx.EVT_BUTTON, lambda e: copiar_al_portapapeles(
            self.txt_log.GetValue(), _("Registro copiado al portapapeles.")
        ))
        fila.Add(b_cop, 0, wx.ALL, 4)

        b_carp = wx.Button(self, label=_("&Abrir carpeta"))
        b_carp.Bind(wx.EVT_BUTTON, self._on_abrir_carpeta)
        fila.Add(b_carp, 0, wx.ALL, 4)

        b_vac = wx.Button(self, label=_("&Vaciar registro"))
        b_vac.Bind(wx.EVT_BUTTON, self._on_vaciar)
        fila.Add(b_vac, 0, wx.ALL, 4)

        fila.AddStretchSpacer()
        b_cerrar = wx.Button(self, wx.ID_CANCEL, _("Cerra&r"))
        fila.Add(b_cerrar, 0, wx.ALL, 4)
        s.Add(fila, 0, wx.EXPAND | wx.ALL, 4)

        self.SetSizer(s)
        habilitar_escape_cierre(self)
        self.CenterOnParent()
        self._cargar()
        self.txt_log.SetFocus()

    def _cargar(self):
        txt = self._drv_debug.leer_debug_log()
        if not txt:
            txt = _("(El registro de depuración de Telegram Drive está vacío.)")
        self.txt_log.ChangeValue(txt)
        try:
            self.txt_log.SetInsertionPointEnd()
        except Exception:
            pass

    def _on_abrir_carpeta(self, event):
        import os
        carp = str(self._drv_debug.ruta_debug_log().parent)
        try:
            if hasattr(os, "startfile"):
                os.startfile(carp)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", carp])
        except Exception as e:
            mostrar_info(self, str(e), _("Abrir carpeta"))

    def _on_vaciar(self, event):
        if confirmar(self, _("¿Vaciar el archivo de registro de depuración de Telegram Drive?"),
                     _("Vaciar registro")) != wx.ID_YES:
            return
        self._drv_debug.limpiar_debug_log()
        self._cargar()
        speak(_("Registro de depuración vaciado."), interrupt=True)


class CifradoNubeDialog(wx.Dialog):
    """Permite configurar si una nube concreta va sin cifrar, usa la clave global o contraseña propia."""

    _MODOS = ("global", "none", "custom")

    def __init__(self, parent, svc, nube):
        super().__init__(
            parent,
            title=_("Cifrado de la nube: {0}").format(getattr(nube, "name", "") or ""),
            size=(520, 310),
            style=wx.DEFAULT_DIALOG_STYLE,
            name=_("Cifrado de la nube"),
        )
        self.svc = svc
        self.nube = nube

        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(self, label=_(
            "Elige cómo se cifrarán los archivos nuevos que subas a «{0}» (AES-256):"
        ).format(getattr(nube, "name", "") or "")), 0, wx.ALL, 8)

        self.rb_modo = wx.RadioBox(
            self,
            label=_("Modo de cifrado"),
            choices=[
                _("Usar configuración global de Preferencias"),
                _("Sin cifrar (ideal para compartir fácilmente)"),
                _("Cifrar con contraseña propia de esta nube"),
            ],
            majorDimension=1,
            style=wx.RA_SPECIFY_COLS,
            name=_("Modo de cifrado de esta nube"),
        )
        modo_actual = getattr(nube, "enc_mode", "global") or "global"
        self.rb_modo.SetSelection(self._MODOS.index(modo_actual) if modo_actual in self._MODOS else 0)
        self.rb_modo.Bind(wx.EVT_RADIOBOX, lambda e: self._actualizar_visibilidad())
        s.Add(self.rb_modo, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self.lbl_clave = wx.StaticText(self, label=_("Contraseña propia de esta nube:"))
        s.Add(self.lbl_clave, 0, wx.LEFT | wx.TOP, 8)

        clave_act = ""
        try:
            from app.core.security import security
            clave_act = security.obtener_credencial("telegram_drive", f"drive_key_{nube.id}") or ""
        except Exception:
            pass
        self.txt_clave, self.btn_ver_clave = agregar_campo_contrasena(
            self,
            "txt_clave",
            self,
            s,
            value=clave_act,
            name=_("Contraseña de cifrado de esta nube"),
            ayuda_texto=_("Si compartes esta nube cifrada, la otra persona deberá introducir esta misma contraseña."),
        )

        btns = wx.StdDialogButtonSizer()
        b_ok = wx.Button(self, wx.ID_OK, _("&Guardar"))
        b_ok.SetDefault()
        b_ok.Bind(wx.EVT_BUTTON, self._on_guardar)
        b_can = wx.Button(self, wx.ID_CANCEL, _("&Cancelar"))
        btns.AddButton(b_ok)
        btns.AddButton(b_can)
        btns.Realize()
        s.Add(btns, 0, wx.EXPAND | wx.ALL, 10)

        self.SetSizer(s)
        self._actualizar_visibilidad()
        habilitar_escape_cierre(self)
        self.CenterOnParent()
        self.rb_modo.SetFocus()

    def _actualizar_visibilidad(self):
        es_custom = (self._MODOS[self.rb_modo.GetSelection()] == "custom")
        self.lbl_clave.Enable(es_custom)
        self.txt_clave.Enable(es_custom)
        self.btn_ver_clave.Enable(es_custom)

    def _on_guardar(self, event):
        modo = self._MODOS[self.rb_modo.GetSelection()]
        clave = (self.txt_clave.GetValue() or "").strip() if modo == "custom" else ""
        try:
            self.svc.configurar_cifrado_nube(self.nube.id, modo, clave=clave)
        except Exception as e:
            mostrar_info(self, str(e), _("Cifrado de la nube"))
            if modo == "custom":
                self.txt_clave.SetFocus()
            return
        self.EndModal(wx.ID_OK)


def extraer_destino_nube_portapapeles(texto: str) -> dict:
    """Extrae un enlace de invitación de Telegram (`https://t.me/+...`) o un ID numérico
    de canal (`-100...`) desde el portapapeles. Si proviene de «Copiar instrucciones», también
    extrae el nombre de la nube y si está cifrada."""
    import re
    raw = (texto or "").strip()
    if not raw or len(raw) > 8000:
        return {}
    res = {}
    # 1) Enlace de invitación privado (prioritario, permite unirse y resolver el canal automáticamente).
    m_link = re.search(
        r"(https?://(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/)[A-Za-z0-9_-]+/?|(?:t\.me|telegram\.me)/(?:\+|joinchat/)[A-Za-z0-9_-]+/?)",
        raw,
        re.IGNORECASE,
    )
    if m_link:
        lnk = m_link.group(1).rstrip("/")
        if not lnk.lower().startswith("http"):
            lnk = "https://" + lnk
        res["canal"] = lnk
    else:
        # 2) ID numérico de canal/supergrupo (-100...).
        m_id = re.search(r"(?:^|[\s:;,])(-100\d{5,})(?:$|[\s,;])", raw)
        if m_id:
            res["canal"] = m_id.group(1)
    if not res:
        return {}
    m_nom = re.search(r"(?im)^Nube\s+compartida:\s*(.+)$", raw)
    if m_nom:
        nom = m_nom.group(1).strip()
        if nom:
            res["nombre"] = nom[:120]
    if re.search(r"(?i)esta\s+nube\s+está\s+cifrada", raw):
        res["cifrada"] = True
    return res


def _leer_texto_portapapeles() -> str:
    """Lee texto del portapapeles del sistema de forma segura (cadena vacía si falla o no es texto)."""
    try:
        if not wx.TheClipboard.Open():
            return ""
        try:
            if not wx.TheClipboard.IsSupported(wx.DataFormat(wx.DF_TEXT)):
                return ""
            data = wx.TextDataObject()
            if wx.TheClipboard.GetData(data):
                return data.GetText() or ""
        finally:
            wx.TheClipboard.Close()
    except Exception:
        pass
    return ""


class VincularNubeDialog(wx.Dialog):
    """Diálogo accesible para vincular un canal existente (por ID o enlace) y configurar su cifrado."""

    _MODOS = ("global", "none", "custom")

    def __init__(self, parent, nombre_defecto: str = "", svc=None, account_id: int = None):
        super().__init__(
            parent,
            title=_("Vincular canal existente como nube"),
            size=(560, 460),
            style=wx.DEFAULT_DIALOG_STYLE,
            name=_("Vincular canal como nube"),
        )
        self.svc = svc
        self.account_id = account_id
        self._canales_disp = []
        self._nombre_por_canal = False
        self._canal_seleccionado = ""
        self.datos = None
        s = wx.BoxSizer(wx.VERTICAL)

        s.Add(wx.StaticText(self, label=_(
            "Mis canales no asignados a nubes (opcional):"
        )), 0, wx.LEFT | wx.TOP, 8)
        self.choice_canal = wx.Choice(
            self,
            choices=[_("Cargando tus canales...") if (svc and account_id) else _("(Ninguno: introducir ID o enlace abajo)")],
            name=_("Mis canales no asignados"),
        )
        self.choice_canal.SetSelection(0)
        self.choice_canal.SetHelpText(_(
            "Lista tus canales propios o administrados que aún no están asignados a ninguna nube. "
            "Al elegir uno se rellenan su ID y su nombre."
        ))
        self.choice_canal.Bind(wx.EVT_CHOICE, self._on_elegir_canal)
        s.Add(self.choice_canal, 0, wx.EXPAND | wx.ALL, 8)

        s.Add(wx.StaticText(self, label=_(
            "ID del canal privado (-100...) o enlace de invitación (https://t.me/+...):"
        )), 0, wx.LEFT | wx.TOP, 8)
        self.txt_canal = AccessibleTextCtrl(
            self, value="", name=_("ID o enlace del canal"),
            ayuda_texto=_("Pega el ID numérico del canal (-100...) o el enlace de invitación privado que te compartieron, o elige un canal tuyo arriba."),
        )
        s.Add(self.txt_canal, 0, wx.EXPAND | wx.ALL, 8)

        s.Add(wx.StaticText(self, label=_("Nombre para identificar esta nube:")), 0, wx.LEFT, 8)
        self.txt_nombre = AccessibleTextCtrl(
            self, value=nombre_defecto or _("Nube compartida"),
            name=_("Nombre de la nube"),
        )
        s.Add(self.txt_nombre, 0, wx.EXPAND | wx.ALL, 8)

        self.rb_modo = wx.RadioBox(
            self,
            label=_("Cifrado de la nube"),
            choices=[
                _("Usar configuración global de Preferencias"),
                _("Sin cifrar"),
                _("Cifrada con contraseña (introducir abajo)"),
            ],
            majorDimension=1,
            style=wx.RA_SPECIFY_COLS,
            name=_("Cifrado al vincular"),
        )
        self.rb_modo.SetSelection(1)  # Por defecto sin cifrar hasta saber si tiene contraseña
        self.rb_modo.Bind(wx.EVT_RADIOBOX, lambda e: self._sync_clave())
        s.Add(self.rb_modo, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self.lbl_clave = wx.StaticText(self, label=_("Contraseña de cifrado (si está cifrada):"))
        s.Add(self.lbl_clave, 0, wx.LEFT | wx.TOP, 8)
        self.txt_clave, self.btn_ver = agregar_campo_contrasena(
            self, "txt_clave", self, s, value="",
            name=_("Contraseña de la nube compartida"),
        )

        btns = wx.StdDialogButtonSizer()
        b_ok = wx.Button(self, wx.ID_OK, _("&Vincular"))
        b_ok.SetDefault()
        b_ok.Bind(wx.EVT_BUTTON, self._on_ok)
        b_can = wx.Button(self, wx.ID_CANCEL, _("&Cancelar"))
        btns.AddButton(b_ok)
        btns.AddButton(b_can)
        btns.Realize()
        s.Add(btns, 0, wx.EXPAND | wx.ALL, 10)

        self.SetSizer(s)
        self._autocompletar_desde_portapapeles()
        self._sync_clave()
        if self.svc is not None and self.account_id:
            self._cargar_canales_disponibles()
        habilitar_escape_cierre(self)
        self.CenterOnParent()
        self.txt_canal.SetFocus()

    def _cargar_canales_disponibles(self):
        def _bg(ctx):
            if hasattr(self.svc, "canales_disponibles_para_nube"):
                return self.svc.canales_disponibles_para_nube(self.account_id) or []
            return []

        def _fin(lista, err):
            if not self:
                return
            self._canales_disp = list(lista or [])
            if not self._canales_disp:
                self.choice_canal.SetItems([_("(No hay canales disponibles sin nube; usa ID o enlace abajo)")])
                self.choice_canal.SetSelection(0)
                return
            etiquetas = []
            for c in self._canales_disp:
                tit = c.get("titulo") or str(c.get("id"))
                usr = f"@{str(c['username']).lstrip('@')}" if c.get("username") else ""
                det = f"{usr}, ID: {c['id']}" if usr else f"ID: {c['id']}"
                etiquetas.append(f"{tit} ({det})")
            self.choice_canal.SetItems([_("(Ninguno: introducir ID o enlace abajo)")] + etiquetas)
            self.choice_canal.SetSelection(0)

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _on_elegir_canal(self, event=None):
        sel = self.choice_canal.GetSelection()
        if sel <= 0 or (sel - 1) >= len(self._canales_disp):
            if self._canal_seleccionado and self.txt_canal.GetValue().strip() == self._canal_seleccionado:
                self.txt_canal.SetValue("")
            self._canal_seleccionado = ""
            if self._nombre_por_canal:
                self.txt_nombre.SetValue(_("Nube compartida"))
                self._nombre_por_canal = False
            return
        c = self._canales_disp[sel - 1]
        cid_str = str(c.get("id") or "")
        self._canal_seleccionado = cid_str
        self.txt_canal.SetValue(cid_str)
        actual_nom = (self.txt_nombre.GetValue() or "").strip()
        if actual_nom in ("", _("Nube compartida")) or self._nombre_por_canal:
            self.txt_nombre.SetValue((c.get("titulo") or _("Nube compartida")).strip())
            self._nombre_por_canal = True

    def _autocompletar_desde_portapapeles(self):
        datos_clip = extraer_destino_nube_portapapeles(_leer_texto_portapapeles())
        if not datos_clip:
            return
        if datos_clip.get("canal"):
            self.txt_canal.SetValue(datos_clip["canal"])
            try:
                self.txt_canal.SelectAll()
            except Exception:
                pass
        if datos_clip.get("nombre"):
            self.txt_nombre.SetValue(datos_clip["nombre"])
        if datos_clip.get("cifrada"):
            self.rb_modo.SetSelection(2)

    def _sync_clave(self):
        es_custom = (self._MODOS[self.rb_modo.GetSelection()] == "custom")
        self.lbl_clave.Enable(es_custom)
        self.txt_clave.Enable(es_custom)
        self.btn_ver.Enable(es_custom)

    def _on_ok(self, event):
        canal = (self.txt_canal.GetValue() or "").strip()
        if not canal:
            mostrar_info(self, _("Introduce el ID numérico del canal o su enlace de invitación."),
                         _("Dato requerido"))
            self.txt_canal.SetFocus()
            return
        if "t.me/" not in canal.lower() and not canal.lower().startswith("http"):
            try:
                int(canal)
            except ValueError:
                mostrar_info(self, _(
                    "El valor no parece un ID numérico (-100...) ni un enlace de Telegram (https://t.me/+...)."
                ), _("Formato no válido"))
                self.txt_canal.SetFocus()
                return
        modo = self._MODOS[self.rb_modo.GetSelection()]
        clave = (self.txt_clave.GetValue() or "").strip() if modo == "custom" else ""
        if modo == "custom" and not clave:
            mostrar_info(self, _("Introduce la contraseña de cifrado de esta nube."),
                         _("Contraseña requerida"))
            self.txt_clave.SetFocus()
            return
        self.datos = {
            "canal": canal,
            "nombre": (self.txt_nombre.GetValue() or "").strip(),
            "enc_mode": modo,
            "clave": clave,
        }
        self.EndModal(wx.ID_OK)


class CompartirNubeDialog(wx.Dialog):
    """Permite ver con quién está compartida una nube, invitar contactos reales (sin
    ambigüedades), enviar enlaces por chat y gestionar permisos/cifrado."""

    def __init__(self, parent, svc, tg_svc, account_id: int, nube):
        super().__init__(
            parent,
            title=_("Compartir nube: {0}").format(getattr(nube, "name", "") or ""),
            size=(680, 680),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Compartir nube"),
        )
        self.svc = svc
        self.tg_svc = tg_svc
        self.account_id = account_id
        self.nube = nube
        self._contactos = []
        self._filtrados = []
        self._miembros = []
        self._enlace_inv = ""

        s = wx.BoxSizer(wx.VERTICAL)
        info = wx.StaticText(self, label=_(
            "Cualquier persona que tenga acceso a este canal privado podrá vincular esta nube en su "
            "Telegram Drive usando el ID del canal o un enlace de invitación."
        ))
        info.Wrap(640)
        s.Add(info, 0, wx.ALL, 8)

        cid_txt = str(getattr(nube, "channel_id", "") or "")
        s.Add(wx.StaticText(self, label=_("ID del canal de esta nube:")), 0, wx.LEFT, 8)
        row_id = wx.BoxSizer(wx.HORIZONTAL)
        self.txt_cid = AccessibleTextCtrl(
            self, value=cid_txt, style=wx.TE_READONLY,
            name=_("ID numérico del canal"),
        )
        row_id.Add(self.txt_cid, 1, wx.EXPAND | wx.RIGHT, 6)
        b_cop_id = wx.Button(self, label=_("&Copiar ID"))
        b_cop_id.Bind(wx.EVT_BUTTON, lambda e: copiar_al_portapapeles(cid_txt, _("ID del canal copiado.")))
        row_id.Add(b_cop_id, 0)
        s.Add(row_id, 0, wx.EXPAND | wx.ALL, 8)

        row_enc = wx.BoxSizer(wx.HORIZONTAL)
        self.lbl_enc = wx.StaticText(self, label="")
        row_enc.Add(self.lbl_enc, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        b_cif = wx.Button(self, label=_("Configurar ci&frado de esta nube..."))
        b_cif.Bind(wx.EVT_BUTTON, self._on_config_cifrado)
        row_enc.Add(b_cif, 0)
        s.Add(row_enc, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Quién tiene acceso actualmente a esta nube.
        s.Add(wx.StaticText(self, label=_("Personas con acceso actualmente a esta nube:")), 0, wx.LEFT | wx.TOP, 8)
        self.lista_miembros = AccessibleListCtrl(
            self,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            size=(-1, 130),
            name=_("Personas con acceso a la nube"),
            ayuda_texto=_("Muestra quiénes pertenecen ya al canal de esta nube y sus permisos."),
        )
        self.lista_miembros.InsertColumn(0, _("Persona"), width=210)
        self.lista_miembros.InsertColumn(1, _("Usuario / ID"), width=180)
        self.lista_miembros.InsertColumn(2, _("Acceso"), width=190)
        self.lista_miembros.Bind(wx.EVT_LIST_ITEM_FOCUSED, lambda e: (e.Skip(), self._actualizar_botones_miembros()))
        self.lista_miembros.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda e: (e.Skip(), self._actualizar_botones_miembros()))
        s.Add(self.lista_miembros, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)

        row_m = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_perm_miembro = wx.Button(self, label=_("Cambiar &permisos"))
        self.btn_perm_miembro.Bind(wx.EVT_BUTTON, self._on_cambiar_permisos_miembro)
        row_m.Add(self.btn_perm_miembro, 0, wx.ALL, 4)

        self.btn_quitar_miembro = wx.Button(self, label=_("&Quitar acceso..."))
        self.btn_quitar_miembro.Bind(wx.EVT_BUTTON, self._on_quitar_miembro)
        row_m.Add(self.btn_quitar_miembro, 0, wx.ALL, 4)

        b_act_m = wx.Button(self, label=_("Act&ualizar lista"))
        b_act_m.Bind(wx.EVT_BUTTON, lambda e: (self._cargar_miembros(), self._cargar_contactos(forzar_red=True)))
        row_m.Add(b_act_m, 0, wx.ALL, 4)
        s.Add(row_m, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 4)

        # Invitar a un contacto / chat privado o por @usuario/ID exacto.
        s.Add(wx.StaticText(self, label=_("Buscar contacto/chat privado (o escribir @usuario / ID exacto):")), 0, wx.LEFT | wx.TOP, 8)
        self.txt_usuario = AccessibleTextCtrl(
            self, value="", name=_("Buscar contacto o escribir @usuario o ID"),
            ayuda_texto=_("Escribe parte del nombre, teléfono o @usuario para filtrar la lista inferior; para invitar por alias público escribe @ delante (p. ej. @jose_g)."),
        )
        self.txt_usuario.Bind(wx.EVT_TEXT, lambda e: self._filtrar_contactos())
        s.Add(self.txt_usuario, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)

        s.Add(wx.StaticText(self, label=_("Contacto o chat privado seleccionado:")), 0, wx.LEFT | wx.TOP, 8)
        self.choice_contacto = wx.Choice(self, choices=[_("Cargando contactos y chats...")], name=_("Contacto de Telegram"))
        self.choice_contacto.SetSelection(0)
        s.Add(self.choice_contacto, 0, wx.EXPAND | wx.ALL, 8)

        self.rb_perm = wx.RadioBox(
            self,
            label=_("Permisos al añadir al canal"),
            choices=[
                _("Solo lectura (ver y descargar archivos)"),
                _("Lectura y escritura (subir, descargar y borrar)"),
            ],
            majorDimension=1,
            style=wx.RA_SPECIFY_COLS,
            name=_("Permisos del invitado"),
        )
        s.Add(self.rb_perm, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        row_acc = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_invitar = wx.Button(self, label=_("&Añadir al canal"))
        self.btn_invitar.Bind(wx.EVT_BUTTON, self._on_invitar)
        row_acc.Add(self.btn_invitar, 0, wx.ALL, 4)

        self.btn_enviar_chat = wx.Button(self, label=_("En&viar enlace por chat"))
        self.btn_enviar_chat.Bind(wx.EVT_BUTTON, self._on_enviar_enlace_chat)
        row_acc.Add(self.btn_enviar_chat, 0, wx.ALL, 4)

        self.btn_enlace = wx.Button(self, label=_("Copiar &enlace"))
        self.btn_enlace.Bind(wx.EVT_BUTTON, self._on_copiar_enlace)
        row_acc.Add(self.btn_enlace, 0, wx.ALL, 4)

        b_instr = wx.Button(self, label=_("Copiar &instrucciones"))
        b_instr.Bind(wx.EVT_BUTTON, self._on_copiar_instrucciones)
        row_acc.Add(b_instr, 0, wx.ALL, 4)
        s.Add(row_acc, 0, wx.LEFT | wx.RIGHT | wx.TOP, 4)

        row_end = wx.BoxSizer(wx.HORIZONTAL)
        row_end.AddStretchSpacer()
        b_cerrar = wx.Button(self, wx.ID_CLOSE, _("Cerra&r"))
        b_cerrar.Bind(wx.EVT_BUTTON, lambda e: self.EndModal(wx.ID_CLOSE))
        row_end.Add(b_cerrar, 0, wx.ALL, 8)
        s.Add(row_end, 0, wx.EXPAND)

        self.SetSizer(s)
        habilitar_escape_cierre(self)
        self.CenterOnParent()
        self._refrescar_texto_cifrado()
        self._actualizar_botones_miembros()
        self._cargar_miembros()
        self._cargar_contactos()
        self.txt_cid.SetFocus()

    def _refrescar_texto_cifrado(self):
        actual = self.svc.repo.obtener_nube(self.nube.id) or self.nube
        self.nube = actual
        cif, clave = self.svc.resolver_cifrado_nube(self.account_id, self.nube.id)
        modo = getattr(actual, "enc_mode", "global") or "global"
        if modo == "none":
            txt = _("Cifrado de esta nube: Sin cifrar")
        elif modo == "custom":
            txt = _("Cifrado de esta nube: Con contraseña propia ({0})").format(
                _("configurada") if clave else _("sin clave")
            )
        else:
            txt = _("Cifrado de esta nube: Global ({0})").format(_("activado") if cif else _("desactivado"))
        self.lbl_enc.SetLabel(txt)
        self.Layout()

    @staticmethod
    def _normalizar_username(raw_usr: str) -> str:
        from .ui_helpers import normalizar_username_contacto
        return normalizar_username_contacto(raw_usr)

    @classmethod
    def _etiqueta_contacto(cls, c: dict) -> str:
        from .ui_helpers import etiqueta_contacto
        return etiqueta_contacto(c)

    def _cargar_contactos(self, forzar_red: bool = False):
        def _bg(ctx):
            from .ui_helpers import cargar_contactos_y_chats
            return cargar_contactos_y_chats(self.tg_svc, self.account_id, forzar_red=forzar_red)

        def _fin(lista, err):
            if not self:
                return
            self._contactos = list(lista or [])
            self._filtrar_contactos()

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _filtrar_contactos(self):
        from .ui_helpers import coincide_busqueda_contacto
        q = (self.txt_usuario.GetValue() or "").strip()
        if not self._contactos:
            self._filtrados = []
            self.choice_contacto.SetItems([_("(No hay contactos; usa @usuario exacto o ID arriba)")])
            self.choice_contacto.SetSelection(0)
            return
        if q:
            coinc = [c for c in self._contactos if coincide_busqueda_contacto(c, q)]
        else:
            coinc = list(self._contactos)
        self._filtrados = coinc
        if not coinc:
            self.choice_contacto.SetItems([_("(Ningún contacto coincide con «{0}»)").format(q)])
            self.choice_contacto.SetSelection(0)
            return
        etiquetas = [self._etiqueta_contacto(c) for c in coinc]
        if q and len(coinc) == 1:
            self.choice_contacto.SetItems(etiquetas)
            self.choice_contacto.SetSelection(0)
            return
        cabecera = (
            _("({0} coincidencias: elige una...)").format(len(coinc))
            if q else _("({0} contactos y chats: elige uno...)").format(len(coinc))
        )
        self.choice_contacto.SetItems([cabecera] + etiquetas)
        self.choice_contacto.SetSelection(0)

    def _cargar_miembros(self):
        cid = getattr(self.nube, "channel_id", None)
        if not cid:
            return

        def _bg(ctx):
            promocionados = []
            try:
                if hasattr(self.svc, "procesar_promociones_pendientes"):
                    promocionados = self.svc.procesar_promociones_pendientes(
                        self.account_id, drive_id=self.nube.id, tg_svc=self.tg_svc
                    ) or []
            except Exception:
                promocionados = []
            miembros = self.tg_svc.obtener_miembros(self.account_id, int(cid), limit=200) or []
            pendientes = []
            try:
                if hasattr(self.svc, "listar_promociones_pendientes"):
                    pendientes = self.svc.listar_promociones_pendientes(self.account_id, self.nube.id) or []
            except Exception:
                pendientes = []
            return miembros, pendientes, promocionados

        def _fin(res, err):
            if not self:
                return
            self.lista_miembros.DeleteAllItems()
            self.lista_miembros.limpiar_lecturas()
            self._miembros = []
            if err:
                pos = self.lista_miembros.InsertItem(0, _("No se pudieron cargar los miembros"))
                self.lista_miembros.SetItem(pos, 1, "")
                self.lista_miembros.SetItem(pos, 2, str(err)[:80])
                self.lista_miembros.establecer_lectura(pos, _("No se pudieron cargar los miembros"))
                self._actualizar_botones_miembros()
                return
            lista, pendientes, promocionados = res
            activos = [m for m in (lista or []) if str(m.get("rol") or "").lower() not in ("left", "banned")]
            mapa_roles = {
                "owner": _("Propietario"),
                "administrator": _("Lectura y escritura"),
                "member": _("Solo lectura"),
                "restricted": _("Restringido"),
            }
            for m in activos:
                self._miembros.append(m)
                rol_raw = str(m.get("rol") or "").lower()
                rol_txt = mapa_roles.get(rol_raw, rol_raw or _("Miembro"))
                if "tú" in str(m.get("presencia") or "").lower():
                    rol_txt = _("{0} (tú)").format(rol_txt)
                usr_id = self._normalizar_username(m.get("username") or "") or f"ID: {m.get('id')}"
                nom = m.get("nombre") or usr_id
                idx = self.lista_miembros.InsertItem(len(self._miembros) - 1, nom)
                self.lista_miembros.SetItem(idx, 1, usr_id)
                self.lista_miembros.SetItem(idx, 2, rol_txt)
                self.lista_miembros.establecer_lectura(idx, f"{nom}. {usr_id}. {rol_txt}")
            for p in (pendientes or []):
                p_nom = p.get("target_name") or (
                    f"@{p['target_username']}" if p.get("target_username") else (
                        f"ID: {p['target_user_id']}" if p.get("target_user_id") else _("Enlace de escritura")
                    )
                )
                p_usr = (
                    f"@{p['target_username']}" if p.get("target_username")
                    else (f"ID: {p['target_user_id']}" if p.get("target_user_id") else _("Cualquier invitado con enlace"))
                )
                p_rol = _("Pendiente de escritura (al entrar por enlace)")
                pos = self.lista_miembros.InsertItem(self.lista_miembros.GetItemCount(), p_nom)
                self.lista_miembros.SetItem(pos, 1, p_usr)
                self.lista_miembros.SetItem(pos, 2, p_rol)
                self.lista_miembros.establecer_lectura(pos, f"{p_nom}. {p_usr}. {p_rol}")
            if self._miembros:
                self.lista_miembros.Focus(0)
                self.lista_miembros.Select(0)
            self._actualizar_botones_miembros()
            if promocionados:
                noms = ", ".join(x.get("nombre") or str(x.get("user_id")) for x in promocionados)
                notificar_inclusivo(
                    _("Permisos de escritura concedidos automáticamente a: {0}.").format(noms),
                    titulo=_("Permisos de nube compartida"),
                    sonido="tgdrive_share_promoted",
                )

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _miembro_sel(self):
        idx = self.lista_miembros.GetFocusedItem()
        if idx == -1:
            idx = self.lista_miembros.GetFirstSelected()
        if 0 <= idx < len(self._miembros):
            return self._miembros[idx]
        return None

    def _actualizar_botones_miembros(self):
        m = self._miembro_sel()
        es_gestionable = bool(m and str(m.get("rol") or "").lower() != "owner" and "tú" not in str(m.get("presencia") or "").lower())
        self.btn_perm_miembro.Enable(es_gestionable)
        self.btn_quitar_miembro.Enable(es_gestionable)
        if m and es_gestionable:
            es_admin = (str(m.get("rol") or "").lower() == "administrator")
            self.btn_perm_miembro.SetLabel(_("Pasar a solo &lectura") if es_admin else _("Dar escritura (&admin)"))
            self.Layout()

    def _on_cambiar_permisos_miembro(self, event):
        m = self._miembro_sel()
        if not m:
            return
        cid = int(self.nube.channel_id)
        uid = int(m["id"])
        nom = m.get("nombre") or str(uid)
        es_admin = (str(m.get("rol") or "").lower() == "administrator")

        def _bg(ctx):
            if es_admin:
                return self.tg_svc.degradar_admin(self.account_id, cid, uid)
            return self.tg_svc.promover_admin(
                self.account_id,
                cid,
                uid,
                privilegios={
                    "can_manage_chat": True,
                    "can_post_messages": True,
                    "can_edit_messages": True,
                    "can_delete_messages": True,
                },
            )

        def _fin(res, err):
            if not self:
                return
            if err:
                mostrar_info(self, str(err), _("Permisos de la nube"))
                return
            notificar(_("Permisos de {0} actualizados a {1}.").format(
                nom, _("solo lectura") if es_admin else _("lectura y escritura")
            ))
            self._cargar_miembros()

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _on_quitar_miembro(self, event):
        m = self._miembro_sel()
        if not m:
            return
        nom = m.get("nombre") or str(m.get("id"))
        if confirmar(
            self,
            _("¿Quitar el acceso de «{0}» a la nube «{1}»?").format(nom, self.nube.name),
            _("Quitar acceso"),
        ) != wx.ID_YES:
            return
        cid = int(self.nube.channel_id)
        uid = int(m["id"])

        def _bg(ctx):
            self.tg_svc.banear_miembro(self.account_id, cid, uid)
            try:
                self.tg_svc.desbanear_miembro(self.account_id, cid, uid)
            except Exception:
                pass
            return True

        def _fin(res, err):
            if not self:
                return
            if err:
                mostrar_info(self, str(err), _("Quitar acceso"))
                return
            notificar(_("Se quitó el acceso de {0} a esta nube.").format(nom))
            self._cargar_miembros()

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _on_config_cifrado(self, event):
        dlg = CifradoNubeDialog(self, self.svc, self.nube)
        if dlg.ShowModal() == wx.ID_OK:
            self._refrescar_texto_cifrado()
            speak(_("Configuración de cifrado guardada."), interrupt=True)
        dlg.Destroy()

    def _contacto_en_choice(self):
        if not self._filtrados:
            return None
        sel = self.choice_contacto.GetSelection()
        if len(self._filtrados) == 1 and self.choice_contacto.GetCount() == 1:
            return self._filtrados[0] if sel == 0 else None
        if 1 <= sel <= len(self._filtrados):
            return self._filtrados[sel - 1]
        return None

    def _usuario_objetivo(self):
        c = self._contacto_en_choice()
        if c is not None:
            return int(c["id"]), self._etiqueta_contacto(c), None
        manual = (self.txt_usuario.GetValue() or "").strip()
        if not manual:
            return None, "", "empty"
        try:
            uid = int(manual)
            return uid, f"ID {uid}", None
        except ValueError:
            pass
        if manual.startswith("@") and len(manual) > 1:
            return manual.lstrip("@"), manual, None
        if len(self._filtrados) > 1:
            return None, manual, "ambiguous"
        return None, manual, "not_found"

    def _explicar_seleccion_contacto(self, motivo: str, texto: str):
        if motivo == "ambiguous":
            mostrar_info(
                self,
                _("Hay {0} contactos que coinciden con «{1}». Elige exactamente con cuál quieres compartir en la lista desplegable de abajo.").format(
                    len(self._filtrados), texto
                ),
                _("Varios contactos coinciden"),
            )
            self.choice_contacto.SetFocus()
        elif motivo == "not_found":
            mostrar_info(
                self,
                _("No se encontró ningún contacto llamado «{0}». Para invitar a un usuario público por su alias escribe @ delante (p. ej. @usuario), o usa «Copiar enlace».").format(texto),
                _("Contacto no encontrado"),
            )
            self.txt_usuario.SetFocus()
        else:
            mostrar_info(
                self,
                _("Elige un contacto en la lista o escribe su @usuario (con @) o ID numérico."),
                _("Contacto requerido"),
            )
            self.choice_contacto.SetFocus()

    def _on_invitar(self, event):
        objetivo, nombre_obj, motivo = self._usuario_objetivo()
        if objetivo is None:
            self._explicar_seleccion_contacto(motivo, nombre_obj)
            return
        cid = int(self.nube.channel_id)
        escritura = (self.rb_perm.GetSelection() == 1)
        perm_txt = _("lectura y escritura") if escritura else _("solo lectura")
        if confirmar(
            self,
            _("¿Añadir a {0} a la nube «{1}» con permiso de {2}?").format(nombre_obj, self.nube.name, perm_txt),
            _("Confirmar acceso a la nube"),
        ) != wx.ID_YES:
            return
        speak(_("Añadiendo a {0} al canal de la nube...").format(nombre_obj), interrupt=True)

        def _bg(ctx):
            import time as _t
            try:
                self.tg_svc.añadir_miembros(self.account_id, cid, [objetivo])
            except Exception as e_add:
                if "ALREADY" not in type(e_add).__name__.upper() and "USER_ALREADY_PARTICIPANT" not in str(e_add).upper():
                    raise
            if escritura:
                privs = {
                    "can_manage_chat": True,
                    "can_post_messages": True,
                    "can_edit_messages": True,
                    "can_delete_messages": True,
                }
                try:
                    self.tg_svc.promover_admin(self.account_id, cid, objetivo, privilegios=privs)
                except Exception as e_pr:
                    if "USER_NOT_PARTICIPANT" in str(e_pr).upper() or "UserNotParticipant" in type(e_pr).__name__:
                        _t.sleep(0.6)
                        try:
                            self.tg_svc.promover_admin(self.account_id, cid, objetivo, privilegios=privs)
                        except Exception:
                            if hasattr(self.svc, "registrar_promocion_pendiente"):
                                self.svc.registrar_promocion_pendiente(
                                    self.account_id, self.nube.id, cid,
                                    target_user_id=(objetivo if isinstance(objetivo, int) else None),
                                    target_username=(objetivo if isinstance(objetivo, str) else ""),
                                    target_name=nombre_obj,
                                )
                            return "pendiente"
                    else:
                        raise
            return "ok"

        def _fin(res, err):
            if not self:
                return
            if err:
                msg = str(err)
                if "PRIVACY" in msg.upper():
                    if confirmar(
                        self,
                        _("Este usuario restringe que le añadan directamente por privacidad.\n\n"
                          "¿Quieres enviarle el enlace de invitación por chat privado ahora{0}?").format(
                            _(" y concederle escritura automáticamente al entrar") if escritura else ""
                        ),
                        _("Privacidad de Telegram"),
                    ) == wx.ID_YES:
                        self._enviar_enlace_a_objetivo(objetivo, nombre_obj, con_escritura=escritura)
                    return
                mostrar_info(self, msg, _("No se pudo añadir al canal"))
                return
            if res == "pendiente":
                notificar(_("{0} añadido. Recibirá permisos de escritura en cuanto termine de entrar.").format(nombre_obj))
            else:
                notificar(_("{0} añadido a la nube «{1}» ({2}).").format(nombre_obj, self.nube.name, perm_txt))
            self._cargar_miembros()

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _enviar_enlace_a_objetivo(self, objetivo, nombre_obj: str, con_escritura: bool):
        cid = int(self.nube.channel_id)
        cif, _clv = self.svc.resolver_cifrado_nube(self.account_id, self.nube.id)
        speak(_("Enviando invitación por chat a {0}...").format(nombre_obj), interrupt=True)

        def _bg(ctx):
            enlace = self.tg_svc.crear_enlace_invitacion(
                self.account_id, cid, nombre=f"Drive: {self.nube.name}"
            )
            if con_escritura and hasattr(self.svc, "registrar_promocion_pendiente"):
                self.svc.registrar_promocion_pendiente(
                    self.account_id,
                    self.nube.id,
                    cid,
                    target_user_id=(objetivo if isinstance(objetivo, int) else None),
                    target_username=(objetivo if isinstance(objetivo, str) else ""),
                    target_name=nombre_obj,
                    invite_link=enlace or "",
                )
            partes = [
                _("Nube compartida: {0}").format(self.nube.name),
                _("Enlace de invitación: {0}").format(enlace),
                _("ID del canal: {0}").format(cid),
                _(
                    "En TelegramAccess abre Telegram Drive → Nube → «Vincular canal existente como nube...» "
                    "(el enlace se detectará automáticamente del portapapeles si lo copias)."
                ),
            ]
            if cif:
                partes.append(_("Esta nube está cifrada: te pasaré la contraseña aparte."))
            self.tg_svc.enviar_mensaje(self.account_id, objetivo, "\n".join(partes))
            return enlace

        def _fin(enlace, err):
            if not self:
                return
            if err:
                mostrar_info(self, str(err), _("Enviar enlace por chat"))
                return
            self._enlace_inv = enlace or ""
            if con_escritura:
                notificar(_("Invitación enviada a {0}. Al entrar al canal recibirá permisos de lectura y escritura automáticamente.").format(nombre_obj))
            else:
                notificar(_("Invitación enviada por chat a {0}.").format(nombre_obj))
            self._cargar_miembros()

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _on_enviar_enlace_chat(self, event):
        objetivo, nombre_obj, motivo = self._usuario_objetivo()
        if objetivo is None:
            self._explicar_seleccion_contacto(motivo, nombre_obj)
            return
        escritura = (self.rb_perm.GetSelection() == 1)
        extra = _("\n\nAl entrar recibirá automáticamente permisos de lectura y escritura.") if escritura else ""
        if confirmar(
            self,
            _("¿Generar el enlace de invitación de «{0}» y enviárselo por chat privado a {1}?{2}").format(
                self.nube.name, nombre_obj, extra
            ),
            _("Enviar invitación por chat"),
        ) != wx.ID_YES:
            return
        self._enviar_enlace_a_objetivo(objetivo, nombre_obj, con_escritura=escritura)

    def _on_copiar_enlace(self, event):
        cid = int(self.nube.channel_id)
        escritura = (self.rb_perm.GetSelection() == 1)
        c_sel = self._contacto_en_choice()
        speak(_("Generando enlace de invitación..."), interrupt=True)

        def _bg(ctx):
            enlace = self.tg_svc.crear_enlace_invitacion(
                self.account_id, cid, nombre=f"Drive: {self.nube.name}"
            )
            if escritura and hasattr(self.svc, "registrar_promocion_pendiente"):
                self.svc.registrar_promocion_pendiente(
                    self.account_id,
                    self.nube.id,
                    cid,
                    target_user_id=(int(c_sel["id"]) if c_sel else None),
                    target_username=(c_sel.get("username", "") if c_sel else ""),
                    target_name=(c_sel.get("nombre", "") if c_sel else ""),
                    invite_link=enlace or "",
                )
            return enlace

        def _fin(enlace, err):
            if not self:
                return
            if err:
                mostrar_info(self, str(err), _("Enlace de invitación"))
                return
            self._enlace_inv = enlace or ""
            msg = (
                _("Enlace copiado. Quien entre con él recibirá permisos de lectura y escritura automáticamente.")
                if escritura else _("Enlace de invitación copiado al portapapeles.")
            )
            copiar_al_portapapeles(self._enlace_inv, msg)
            if escritura:
                self._cargar_miembros()

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _on_copiar_instrucciones(self, event):
        cif, _clv = self.svc.resolver_cifrado_nube(self.account_id, self.nube.id)
        cid_txt = str(getattr(self.nube, "channel_id", "") or "")
        escritura = (self.rb_perm.GetSelection() == 1)
        c_sel = self._contacto_en_choice()

        def _aplicar(enlace_txt: str):
            partes = [
                _("Nube compartida: {0}").format(self.nube.name),
                _("ID del canal: {0}").format(cid_txt),
            ]
            if enlace_txt:
                partes.append(_("Enlace de invitación: {0}").format(enlace_txt))
            partes.append(_(
                "En TelegramAccess abre Telegram Drive → Nube → «Vincular canal existente como nube...» "
                "y pega el enlace o el ID."
            ))
            if cif:
                partes.append(_("Nota: esta nube está cifrada; pídele la contraseña por separado."))
            msg = (
                _("Instrucciones copiadas (con escritura automática al entrar por el enlace).")
                if (escritura and enlace_txt) else _("Instrucciones de acceso copiadas al portapapeles.")
            )
            copiar_al_portapapeles("\n".join(partes), msg)

        if escritura and not self._enlace_inv:
            def _bg(ctx):
                enlace = self.tg_svc.crear_enlace_invitacion(
                    self.account_id, int(cid_txt), nombre=f"Drive: {self.nube.name}"
                )
                if hasattr(self.svc, "registrar_promocion_pendiente"):
                    self.svc.registrar_promocion_pendiente(
                        self.account_id,
                        self.nube.id,
                        int(cid_txt),
                        target_user_id=(int(c_sel["id"]) if c_sel else None),
                        target_username=(c_sel.get("username", "") if c_sel else ""),
                        target_name=(c_sel.get("nombre", "") if c_sel else ""),
                        invite_link=enlace or "",
                    )
                return enlace

            def _fin(enlace, err):
                if not self:
                    return
                if not err and enlace:
                    self._enlace_inv = enlace
                    _aplicar(self._enlace_inv)
                    self._cargar_miembros()
                else:
                    _aplicar(self._enlace_inv)

            task_manager.start_task(_bg, callback=_fin, pass_context=True)
            return

        if escritura and self._enlace_inv and hasattr(self.svc, "registrar_promocion_pendiente"):
            try:
                self.svc.registrar_promocion_pendiente(
                    self.account_id,
                    self.nube.id,
                    int(cid_txt),
                    target_user_id=(int(c_sel["id"]) if c_sel else None),
                    target_username=(c_sel.get("username", "") if c_sel else ""),
                    target_name=(c_sel.get("nombre", "") if c_sel else ""),
                    invite_link=self._enlace_inv,
                )
            except Exception:
                pass
        _aplicar(self._enlace_inv)


