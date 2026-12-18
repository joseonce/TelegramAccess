# -*- coding: utf-8 -*-
"""Ventana del explorador de Telegram Drive: la nube personal de TelegramAccess.

Interfaz plenamente accesible (wxPython) para navegar por la jerarquía virtual, subir y
descargar, crear/renombrar/mover/copiar/eliminar y gestionar la papelera y las
transferencias. Las operaciones de red NUNCA bloquean la interfaz: se encolan en el
servicio, que trabaja en segundo plano y avisa con wx.CallAfter. Todos los atajos tienen
también su entrada de menú (el usuario no está obligado a conocerlos).
"""
import os
import wx

from app.core.config_manager import config
from app.core.event_bus import event_bus
from app.core.speech import speak, notificar, notificar_inclusivo
from app.core.task_manager import task_manager
from .accessible_controls import (AccessibleListCtrl, CustomTextEntryDialog, mostrar_info,
                                   confirmar)
from .tgdrive_dialogs import (ConflictoDialog, PropiedadesDialog, TransferenciasDialog,
                              EntradaItemDialog, PurgarCanalDialog, SincronizarCarpetaDialog,
                              ConfigurarColumnasDriveDialog, CompartirNubeDialog,
                              CifradoNubeDialog, VincularNubeDialog, DebugLogDriveDialog,
                              CONF_AMBOS, CONF_OMITIR)
from .ui_helpers import formatear_tiempo_relativo, navegar_por_letra_lista

from app.services.tgdrive.tgdrive_service import tgdrive_service
from app.services.tgdrive.tgdrive_sync import tgdrive_sync


class TelegramDriveFrame(wx.Frame):
    """Ventana independiente (no modal) para que TelegramAccess siga usándose durante las
    transferencias. Una por cuenta de Telegram."""

    def __init__(self, parent, account_id: int, on_cerrar_cb=None, drive_id=None):
        super().__init__(parent, title=_("Telegram Drive"), size=(900, 600),
                         name=_("Telegram Drive"))
        self.account_id = account_id
        self._on_cerrar_cb = on_cerrar_cb
        self.svc = tgdrive_service
        self.repo = tgdrive_service.repo
        nube_ini = (self.repo.obtener_nube(drive_id) if drive_id
                    else self.repo.asegurar_nube_por_defecto(account_id))
        self.drive_id = nube_ini.id if nube_ini else None
        self._drive_nombre = nube_ini.name if nube_ini else _("Telegram Drive")
        # Estado de navegación.
        self._ultima_carpeta_por_nube = dict(config.get("telegram_drive", "ultimas_carpetas", {}) or {})
        self._carpeta_actual = None          # UUID de la carpeta (None = raíz)
        self._carpeta_papelera = None        # UUID de la carpeta dentro de Papelera (None = raíz papelera)
        self._historial = [None]
        self._hist_pos = 0
        self._restaurar_carpeta_nube(self.drive_id)
        self._modo = "normal"                # normal | trash | search
        self._busqueda = ""
        self._items = []
        self._tamanos_carpetas = {}
        self._portapapeles = None            # (accion, [item_ids])
        self._seq_portapapeles_win = None    # secuencia del portapapeles de Windows al copiar/cortar en Drive
        self._marcados = set()               # ids de elementos marcados con la casilla (Espacio)
        self._plantilla_actual = None        # cadena de plantilla con la que se pintaron las columnas
        self._dlg_transferencias = None      # ventana no modal de transferencias, si está abierta
        self._dlg_sync_pc = None             # ventana no modal de sincronización PC → Nube, si está abierta
        self._busq_letra = {"prefijo": "", "ts": 0.0}
        self._seq_subido_visto = getattr(self.svc, "_ultimo_subido_seq", 0)
        self._pendiente_foco_subido = None
        self._panel = wx.Panel(self)
        self._construir_ui()
        self._crear_menu()
        self._registrar_atajos()
        self.svc.set_callback_ui(self._on_cambio_servicio)
        event_bus.subscribe("tgdrive_prefs_changed", self._on_prefs_cambiadas)
        event_bus.subscribe("plantillas_actualizadas", self._on_plantillas_actualizadas)
        event_bus.subscribe("tgdrive_share_promoted", self._on_share_promoted)
        self.Bind(wx.EVT_CLOSE, self._on_cerrar)
        self.Bind(wx.EVT_ACTIVATE, self._on_activar_drive)
        # Reanudar lo pendiente de sesiones anteriores (si el origen sigue existiendo) y avisar.
        try:
            _res = self.svc.reanudar_pendientes() or {}
        except Exception:
            _res = {}
        if _res.get("pendientes"):
            wx.CallAfter(notificar, _("Reanudando {0} transferencias pendientes.").format(_res["pendientes"]))
        if _res.get("huerfanas"):
            wx.CallAfter(notificar, _("{0} subidas no se pueden reanudar: su archivo de origen ya no existe.").format(_res["huerfanas"]))
        self.CenterOnScreen()
        try:
            tgdrive_sync.iniciar_planificador()
        except Exception:
            pass
        # Comprobar canal al abrir (en segundo plano para no bloquear).
        wx.CallAfter(self._asegurar_canal)

    # Clave de la plantilla de lectura/columnas del Drive (editable en el editor de plantillas).
    _CLAVE_PLANTILLA = "tgdrive_items"
    # Ancho por defecto de cada columna según el campo.
    _ANCHOS = {"marcado": 80, "nombre": 320, "tipo": 90, "tam": 90, "modificado": 150,
               "descripcion": 240, "estado": 110}

    # ------------------------------------------------------------- construcción
    def _construir_ui(self):
        s = wx.BoxSizer(wx.VERTICAL)
        self.lbl_ruta = wx.StaticText(self._panel, label=_("Ubicación: /"))
        s.Add(self.lbl_ruta, 0, wx.ALL, 6)
        self.lista = AccessibleListCtrl(
            self._panel, style=wx.LC_REPORT | wx.BORDER_SUNKEN,
            name=_("Contenido de Telegram Drive"),
            ayuda_texto=_(
                "Lista de archivos y carpetas de Telegram Drive. Intro para abrir carpeta o descargar, Retroceso para subir un nivel, F5 para actualizar, Espacio para marcar varios, Ctrl+U para subir, Ctrl+D para descargar, Supr para papelera, Mayús+Supr para eliminar definitivamente y Aplicaciones o Mayús+F10 para más opciones."
            ))
        # Las COLUMNAS (y su orden) salen de la plantilla configurable "Telegram Drive (nube)".
        self._cols = self._crear_columnas()
        self.lista.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self._abrir())
        self.lista.Bind(wx.EVT_LIST_ITEM_RIGHT_CLICK, self._menu_contextual)
        self.lista.Bind(wx.EVT_CONTEXT_MENU, self._menu_contextual)
        self.lista.Bind(wx.EVT_CHAR, self._on_list_char)
        self.lista.SetDropTarget(_DriveDropTarget(self))
        s.Add(self.lista, 1, wx.EXPAND | wx.ALL, 6)
        self._panel.SetSizer(s)
        # Barra de estado real (se lee con Ctrl+Mayús+B). El texto útil lo pone _actualizar_estado.
        self.CreateStatusBar(1)
        self._texto_estado = ""

    def _plantilla_str(self):
        """Cadena de plantilla activa (la que el usuario configuró, o la de por defecto)."""
        from app.core.config_manager import config
        from app.core.plantillas import definicion
        d = definicion(self._CLAVE_PLANTILLA)
        return (config.get("accessibility", self._CLAVE_PLANTILLA, "") or (d["default"] if d else "")).strip()

    def _crear_columnas(self):
        """(Re)crea las columnas de la lista a partir de la plantilla. Devuelve [(campo, encabezado)]."""
        from app.core.plantillas import columnas_de_plantilla, definicion
        plantilla = self._plantilla_str()
        cols = columnas_de_plantilla(plantilla)
        if not cols:
            d = definicion(self._CLAVE_PLANTILLA)
            cols = columnas_de_plantilla(d["default"]) if d else [("nombre", _("Nombre"))]
        while self.lista.GetColumnCount() > 0:
            self.lista.DeleteColumn(0)
        for i, (campo, encabezado) in enumerate(cols):
            self.lista.InsertColumn(i, encabezado, width=self._ANCHOS.get(campo, 130))
        self._plantilla_actual = plantilla
        return cols

    def _datos_item(self, it):
        """Diccionario campo -> valor para una fila, con TODOS los campos que puede usar la
        plantilla (el que no aparezca en la plantilla, simplemente no se muestra ni se lee)."""
        estados = {
            "normal": "",
            "trash": "" if getattr(self, "_modo", "normal") == "trash" else _("En la papelera"),
            "deleted": _("Eliminándose"),
        }
        estado_txt = estados.get(it.estado, "")
        marca_txt = _("Marcado") if it.id in self._marcados else ""
        if it.es_carpeta:
            tams = getattr(self, "_tamanos_carpetas", None)
            tam_txt = self._tam(tams[it.id]) if (tams and it.id in tams) else ""
        else:
            tam_txt = self._tam(it.size)
        return {
            "marcado": marca_txt,
            "nombre": it.name,
            "tipo": _("Carpeta") if it.es_carpeta else _("Archivo"),
            "tam": tam_txt,
            "modificado": formatear_tiempo_relativo(it.modified_at) if it.modified_at else "",
            "descripcion": it.descripcion or "",
            "estado": estado_txt,
        }

    # Atajos con CONTROL: van por la tabla de aceleradores (funcionan con cualquier foco). wx no
    # interpreta nombres de tecla en español tras "\t", así que se enlazan por id y la etiqueta del
    # menú solo muestra el hint en español entre paréntesis. Las teclas SUELTAS o con Alt/Mayús
    # (Retroceso, Supr, Alt+flechas, Alt+Intro) NO van aquí: el ListCtrl se las come antes de que
    # el acelerador actúe; se gestionan en _on_char_hook (que recibe la tecla antes que el control).
    _ATAJOS = {
        "subir_arch": (wx.ACCEL_CTRL, ord("U")),
        "subir_carp": (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord("U")),
        "descargar": (wx.ACCEL_CTRL, ord("D")),
        "nueva_carp": (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord("N")),
        "cerrar": (wx.ACCEL_CTRL, ord("W")),
        "renombrar": (wx.ACCEL_CTRL, wx.WXK_F2),
        "cortar": (wx.ACCEL_CTRL, ord("X")),
        "copiar": (wx.ACCEL_CTRL, ord("C")),
        "pegar": (wx.ACCEL_CTRL, ord("V")),
        "sel_todo": (wx.ACCEL_CTRL, ord("A")),
        "refrescar": (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord("R")),
        "buscar": (wx.ACCEL_CTRL, ord("F")),
        "leer_estado": (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord("B")),
        "cambiar_nube": (wx.ACCEL_CTRL | wx.ACCEL_SHIFT, ord("D")),
    }

    def _crear_menu(self):
        self._ids = {}
        barra = wx.MenuBar()
        m_archivo = wx.Menu()
        self._add(m_archivo, _("Subir archivos... (Ctrl+U)"), self._subir_archivos, "subir_arch")
        self._add(m_archivo, _("Subir una carpeta... (Ctrl+Mayús+U)"), self._subir_carpeta, "subir_carp")
        self._add(m_archivo, _("Descargar selección (Ctrl+D)"), self._descargar, "descargar")
        self._add(m_archivo, _("Nueva carpeta... (Ctrl+Mayús+N)"), self._nueva_carpeta, "nueva_carp")
        m_archivo.AppendSeparator()
        self._add(m_archivo, _("Abrir la carpeta de descargas"), self._abrir_carpeta_descargas)
        self._add(m_archivo, _("Propiedades (Alt+Intro)"), self._propiedades, "propiedades")
        m_archivo.AppendSeparator()
        self._add(m_archivo, _("Cerrar (Ctrl+W)"), lambda e: self.Close(), "cerrar")
        barra.Append(m_archivo, _("&Archivo"))

        m_editar = wx.Menu()
        self._add(m_editar, _("Cambiar el nombre... (F2 / Ctrl+F2)"), self._renombrar, "renombrar")
        self._add(m_editar, _("Cambiar la descripción..."), self._cambiar_descripcion)
        self._add(m_editar, _("Cortar (Ctrl+X)"), self._cortar, "cortar")
        self._add(m_editar, _("Copiar (Ctrl+C)"), self._copiar, "copiar")
        self._add(m_editar, _("Pegar (Ctrl+V)"), self._pegar, "pegar")
        self._add(m_editar, _("Marcar todo (Ctrl+A)"), self._seleccionar_todo, "sel_todo")
        self._add(m_editar, _("Desmarcar todo"), self._desmarcar_todo)
        m_editar.AppendSeparator()
        self._add(m_editar, _("Enviar a la papelera (Supr)"), self._a_papelera, "papelera")
        self._add(m_editar, _("Eliminar definitivamente (Mayús+Supr)"), self._eliminar_definitivo, "eliminar")
        barra.Append(m_editar, _("&Editar"))

        m_ver = wx.Menu()
        self._add(m_ver, _("Actualizar (F5 / Ctrl+Mayús+R)"), self._refrescar_y_sincronizar_canal, "refrescar")
        self._add(m_ver, _("Buscar... (Ctrl+F)"), self._buscar, "buscar")
        self._add(m_ver, _("Subir a la carpeta anterior (Retroceso)"), self._subir_nivel, "subir_nivel")
        self._add(m_ver, _("Ir atrás (Alt+Izquierda)"), self._atras, "atras")
        self._add(m_ver, _("Ir adelante (Alt+Derecha)"), self._adelante, "adelante")
        m_ver.AppendSeparator()
        self._it_ver_papelera = self._add(
            m_ver, _("Papelera"), self._on_toggle_papelera, kind=wx.ITEM_CHECK)
        self._add(m_ver, _("Transferencias..."), self._abrir_transferencias)
        self._add(m_ver, _("Registro de depuración de Drive..."), self._abrir_debug_log)
        m_ver.AppendSeparator()
        self._add(m_ver, _("Columnas..."), self._configurar_columnas)
        m_ver.AppendSeparator()
        self._add(m_ver, _("Leer la barra de estado (Ctrl+Mayús+B)"), self._leer_barra_estado, "leer_estado")
        barra.Append(m_ver, _("&Ver"))

        m_papelera = wx.Menu()
        self._add(m_papelera, _("Restaurar seleccionado"), self._restaurar)
        self._add(m_papelera, _("Vaciar la papelera"), self._vaciar_papelera)
        barra.Append(m_papelera, _("&Papelera"))

        m_nube = wx.Menu()
        self._add(m_nube, _("Cambiar de nube... (Ctrl+Mayús+D)"), self._cambiar_nube, "cambiar_nube")
        self._add(m_nube, _("Nueva nube (canal privado)..."), self._crear_nueva_nube)
        self._add(m_nube, _("Vincular canal existente como nube..."), self._vincular_canal_nube)
        self._add(m_nube, _("Compartir esta nube..."), self._compartir_nube)
        self._add(m_nube, _("Cifrado de esta nube..."), self._configurar_cifrado_nube)
        self._add(m_nube, _("Renombrar esta nube..."), self._renombrar_nube)
        self._add(m_nube, _("Marcar como nube predeterminada"), self._marcar_nube_predeterminada)
        m_nube.AppendSeparator()
        self._add(m_nube, _("Sincronizar carpetas del PC (PC → Nube)..."), self._abrir_sync_pc)
        self._add(m_nube, _("Sincronizar carpetas del PC ahora"), self._sincronizar_pc_ahora)
        m_nube.AppendSeparator()
        self._add(m_nube, _("Revisar y reparar el canal..."), self._revisar_canal)
        self._add(m_nube, _("Listar TODO el canal (purga avanzada)..."), self._purgar_canal)
        self._add(m_nube, _("Reconstruir el índice desde el canal..."), self._reconstruir_indice)
        self._add(m_nube, _("Exportar el índice al canal"), self._exportar_indice)
        self._add(m_nube, _("Reintentar eliminaciones pendientes"), self._reintentar_eliminaciones)
        m_nube.AppendSeparator()
        self._add(m_nube, _("Eliminar esta nube por completo..."), self._eliminar_drive)
        barra.Append(m_nube, _("&Nube"))
        self.SetMenuBar(barra)
        self._sincronizar_menu_ver()

    def _add(self, menu, etiqueta, handler, clave=None, kind=wx.ITEM_NORMAL):
        """Añade un ítem de menú y lo enlaza. Si `clave` está en _ATAJOS, reutiliza su id para
        que la tabla de aceleradores dispare el mismo handler. Todos los handlers aceptan un
        argumento de evento (métodos con `event=None` o lambdas `lambda e: ...`)."""
        item_id = wx.ID_ANY
        if clave is not None:
            ref = wx.NewIdRef()
            self._ids[clave] = int(ref)
            item_id = ref
        it = menu.Append(item_id, etiqueta, kind=kind)
        self.Bind(wx.EVT_MENU, lambda e: handler(e), it)
        return it

    def _registrar_atajos(self):
        """Construye la tabla de aceleradores a partir de _ATAJOS (funciona con cualquier foco
        dentro de la ventana, no solo sobre la lista)."""
        entradas = []
        for clave, (flags, code) in self._ATAJOS.items():
            if clave in self._ids:
                entradas.append(wx.AcceleratorEntry(flags, code, self._ids[clave]))
        self.SetAcceleratorTable(wx.AcceleratorTable(entradas))
        # Teclas SUELTAS o con Alt/Mayús: aquí, porque el ListCtrl se las quedaría antes que la
        # tabla de aceleradores (por eso Retroceso no subía de nivel). El char hook recibe la
        # tecla antes que el control con foco.
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)

    def _on_char_hook(self, event):
        if not self.IsActive():
            event.Skip()
            return
        code = event.GetKeyCode()
        mod = event.GetModifiers()
        if code == wx.WXK_ESCAPE:
            if self._modo == "trash":
                self._ver_normal(anunciar=True)
                return
            self.Close()
        elif code == wx.WXK_SPACE and mod == wx.MOD_NONE and self.FindFocus() is self.lista:
            # El AccessibleListCtrl se come el Espacio; lo interceptamos aquí para marcar.
            self._toggle_marca()
        elif code == wx.WXK_BACK and mod == wx.MOD_NONE:
            self._subir_nivel()
        elif code == wx.WXK_LEFT and mod == wx.MOD_ALT:
            self._atras()
        elif code == wx.WXK_RIGHT and mod == wx.MOD_ALT:
            self._adelante()
        elif code in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE) and (mod & ~wx.MOD_SHIFT) == wx.MOD_NONE:
            shift_activo = bool(mod & wx.MOD_SHIFT) or event.ShiftDown() or bool(wx.GetKeyState(wx.WXK_SHIFT))
            if not shift_activo:
                try:
                    import sys, ctypes
                    if sys.platform == "win32":
                        shift_activo = bool(ctypes.windll.user32.GetAsyncKeyState(0x10) & 0x8000)
                except Exception:
                    pass
            if shift_activo:
                self._eliminar_definitivo()
            else:
                self._a_papelera()
        elif code == wx.WXK_F5 and mod == wx.MOD_NONE:
            self._refrescar_y_sincronizar_canal(event)
        elif code == wx.WXK_F2 and mod == wx.MOD_NONE:
            self._manejar_f2()
        elif code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and mod == wx.MOD_ALT:
            self._propiedades()
        else:
            event.Skip()

    # ------------------------------------------------------------- canal y nubes
    def _nube_actual(self):
        if self.drive_id:
            n = self.repo.obtener_nube(self.drive_id)
            if n:
                self._drive_nombre = n.name
                return n
        n = self.repo.asegurar_nube_por_defecto(self.account_id)
        if n:
            self.drive_id = n.id
            self._drive_nombre = n.name
        return n

    def _guardar_carpeta_actual_nube(self, drive_id=None):
        did = drive_id or self.drive_id
        if not did:
            return
        mapa = getattr(self, "_ultima_carpeta_por_nube", None)
        if mapa is None:
            mapa = self._ultima_carpeta_por_nube = {}
        if self._carpeta_actual:
            mapa[did] = self._carpeta_actual
        else:
            mapa.pop(did, None)
        try:
            config.set("telegram_drive", "ultimas_carpetas", dict(mapa))
        except Exception:
            pass

    def _restaurar_carpeta_nube(self, drive_id):
        if not drive_id:
            self._carpeta_actual = None
            self._historial = [None]
            self._hist_pos = 0
            return
        mapa = getattr(self, "_ultima_carpeta_por_nube", None) or {}
        fid = mapa.get(drive_id)
        if not fid:
            self._carpeta_actual = None
            self._historial = [None]
            self._hist_pos = 0
            return
        # Construir la cadena válida de carpetas padre -> actual para que Alt+Izquierda funcione natural.
        cadena = []
        visto = set()
        cur_id = fid
        valido = True
        while cur_id is not None:
            if cur_id in visto:
                valido = False
                break
            visto.add(cur_id)
            it = self.repo.obtener_item(cur_id)
            if (not it or not it.es_carpeta or it.estado != "normal"
                    or it.account_id != self.account_id or it.drive_id != drive_id):
                valido = False
                break
            cadena.append(it.id)
            cur_id = it.parent_id
        if not valido or not cadena:
            self._carpeta_actual = None
            self._historial = [None]
            self._hist_pos = 0
            return
        cadena.reverse()
        self._carpeta_actual = fid
        self._historial = [None] + cadena
        self._hist_pos = len(self._historial) - 1

    def _activar_nube(self, nube):
        self._guardar_carpeta_actual_nube(self.drive_id)
        self.drive_id = nube.id
        self._drive_nombre = nube.name
        self._carpeta_papelera = None
        self._restaurar_carpeta_nube(nube.id)
        self._modo = "normal"
        self._marcados.clear()
        dlg_sync = getattr(self, "_dlg_sync_pc", None)
        try:
            if dlg_sync is not None and bool(dlg_sync):
                dlg_sync.cambiar_nube(nube.id, None, "/")
        except Exception:
            pass
        self._refrescar()
        self._sincronizar_canal_en_segundo_plano(anunciar=False)

    def _cambiar_nube(self, event=None):
        nubes = self.repo.listar_nubes(self.account_id)
        if not nubes:
            self._asegurar_canal()
            return
        opciones = []
        idx_actual = 0
        for i, n in enumerate(nubes):
            et = n.name + (_(" (predeterminada)") if n.is_default else "")
            if n.id == self.drive_id:
                et += _(" [actual]")
                idx_actual = i
            opciones.append(et)
        dlg = wx.SingleChoiceDialog(
            self, _("Elige la nube que quieres abrir:"), _("Cambiar de nube"), opciones)
        dlg.SetSelection(idx_actual)
        if dlg.ShowModal() == wx.ID_OK:
            elegida = nubes[dlg.GetSelection()]
            dlg.Destroy()
            if elegida.id != self.drive_id:
                self._activar_nube(elegida)
                speak(_("Nube cambiada a {0}.").format(elegida.name), interrupt=True)
        else:
            dlg.Destroy()

    def _crear_nueva_nube(self, event=None):
        dlg = CustomTextEntryDialog(
            self, _("Nombre para la nueva nube (se creará un canal privado nuevo):"),
            _("Nueva nube"), value=_("Mi nube"))
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        nombre = dlg.GetValue().strip()
        dlg.Destroy()
        if not nombre:
            return
        speak(_("Creando la nueva nube «{0}»...").format(nombre), interrupt=True)

        def _bg(ctx):
            return self.svc.crear_nube(self.account_id, nombre)

        def _fin(nube, err):
            if err:
                notificar(_("No se pudo crear la nube: {0}").format(err))
                return
            self._activar_nube(nube)
            notificar(_("Nube «{0}» creada y lista.").format(nube.name))
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _vincular_canal_nube(self, event=None):
        dlg = VincularNubeDialog(self, svc=self.svc, account_id=self.account_id)
        if dlg.ShowModal() != wx.ID_OK or not dlg.datos:
            dlg.Destroy()
            return
        datos = dict(dlg.datos)
        dlg.Destroy()
        speak(_("Vinculando canal y buscando su índice..."), interrupt=True)

        def _bg(ctx):
            nube = self.svc.vincular_canal_nube(
                self.account_id,
                datos["canal"],
                nombre=datos["nombre"],
                enc_mode=datos["enc_mode"],
                clave_cifrado=datos["clave"],
            )
            info_rec = {}
            try:
                info_rec = self.svc.reconstruir_indice(
                    self.account_id,
                    channel_id=nube.channel_id,
                    drive_id=nube.id,
                    nombre_nube=nube.name,
                ) or {}
            except ValueError:
                pass
            return (self.repo.obtener_nube(nube.id) or nube), info_rec

        def _fin(res, err):
            if err:
                mostrar_info(self, str(err), _("Vincular canal"))
                return
            nube, info_rec = res
            self._activar_nube(nube)
            rol = getattr(nube, "role_status", "owner") or "owner"
            if rol in ("owner", "write"):
                notificar_inclusivo(
                    _("Nube «{0}» vinculada con permisos de lectura y escritura.").format(nube.name),
                    titulo=_("Telegram Drive"),
                    sonido="tgdrive_write_granted",
                )
            else:
                notificar_inclusivo(
                    _(
                        "Nube «{0}» vinculada en modo solo lectura. Si te invitaron con permiso de escritura, "
                        "se activará automáticamente cuando el propietario se conecte."
                    ).format(nube.name),
                    titulo=_("Telegram Drive"),
                    sonido="tgdrive_write_granted",
                )
            # Si el manifiesto indica contenido cifrado y esta nube quedó sin clave configurada, ofrecer configurarla.
            if info_rec.get("cloud_encrypted"):
                cif, clv = self.svc.resolver_cifrado_nube(self.account_id, nube.id)
                if not cif or not clv:
                    if confirmar(
                        self,
                        _("Esta nube contiene archivos cifrados. ¿Quieres configurar su contraseña ahora?"),
                        _("Nube cifrada"),
                    ) == wx.ID_YES:
                        self._configurar_cifrado_nube()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _compartir_nube(self, event=None):
        nube = self._nube_actual()
        if not nube or not nube.channel_id:
            mostrar_info(self, _("Primero configura o abre una nube válida."), _("Compartir nube"))
            return
        from app.services.telegram.telegram_service import telegram_service
        dlg = CompartirNubeDialog(self, self.svc, telegram_service, self.account_id, nube)
        dlg.ShowModal()
        dlg.Destroy()
        self._nube_actual()

    def _configurar_cifrado_nube(self, event=None):
        nube = self._nube_actual()
        if not nube:
            mostrar_info(self, _("Primero configura o abre una nube válida."), _("Cifrado de la nube"))
            return
        dlg = CifradoNubeDialog(self, self.svc, nube)
        if dlg.ShowModal() == wx.ID_OK:
            self._nube_actual()
            speak(_("Configuración de cifrado guardada para «{0}».").format(nube.name), interrupt=True)
        dlg.Destroy()

    def _abrir_debug_log(self, event=None):
        dlg = DebugLogDriveDialog(self)
        dlg.ShowModal()
        dlg.Destroy()

    def _renombrar_nube(self, event=None):
        nube = self._nube_actual()
        if not nube:
            return
        dlg = CustomTextEntryDialog(
            self, _("Nuevo nombre para esta nube:"), _("Renombrar nube"), value=nube.name)
        if dlg.ShowModal() == wx.ID_OK:
            nuevo = dlg.GetValue().strip()
            if nuevo and nuevo != nube.name:
                self.repo.renombrar_nube(nube.id, nuevo)
                self._drive_nombre = nuevo
                self.svc._sincronizar_cfg_predeterminada(self.account_id)
                self._aplicar_titulo_ruta()
                self._actualizar_estado()
                speak(_("Nube renombrada a {0}.").format(nuevo), interrupt=True)
        dlg.Destroy()

    def _marcar_nube_predeterminada(self, event=None):
        nube = self._nube_actual()
        if not nube:
            return
        self.repo.establecer_nube_por_defecto(self.account_id, nube.id)
        self.svc._sincronizar_cfg_predeterminada(self.account_id)
        notificar(_("«{0}» marcada como nube predeterminada.").format(nube.name))

    def _abrir_sync_pc(self, event=None):
        nube = self._nube_actual()
        if not nube:
            self._asegurar_canal()
            return
        dlg = getattr(self, "_dlg_sync_pc", None)
        try:
            if dlg is not None and bool(dlg):
                dlg.cambiar_nube(
                    nube.id,
                    carpeta_actual_id=(self._carpeta_actual if self._modo == "normal" else None),
                    carpeta_actual_ruta=self._ruta_actual(),
                )
                dlg.Raise()
                if hasattr(dlg, "lista") and dlg.lista:
                    dlg.lista.SetFocus()
                return
        except Exception:
            pass
        dlg = SincronizarCarpetaDialog(
            self, self.svc, tgdrive_sync, self.account_id, nube.id,
            carpeta_actual_id=(self._carpeta_actual if self._modo == "normal" else None),
            carpeta_actual_ruta=self._ruta_actual(),
            on_refrescar_cb=lambda: self._refrescar(silencioso=True) if self else None,
        )
        self._dlg_sync_pc = dlg
        dlg.Show()
        dlg.Raise()

    def _sincronizar_pc_ahora(self, event=None):
        nube = self._nube_actual()
        if not nube:
            return
        pares = tgdrive_sync.listar_pares(self.account_id, drive_id=nube.id)
        activos = [p for p in pares if p.enabled]
        if not activos:
            self._abrir_sync_pc()
            return
        speak(_("Sincronizando {0} carpeta(s) del PC...").format(len(activos)), interrupt=True)

        def _bg(ctx):
            tot = {"subidos": 0, "actualizados": 0, "sin_cambios": 0, "errores": 0}
            for p in activos:
                try:
                    r = tgdrive_sync.sincronizar_par(p.id)
                    if r and not r.get("omitido"):
                        for k in tot:
                            tot[k] += int(r.get(k, 0))
                except Exception:
                    tot["errores"] += 1
            return tot

        def _fin(tot, err):
            if not self:
                return
            if err:
                notificar(_("Error al sincronizar carpetas: {0}").format(err))
            else:
                r = tot or {}
                notificar(_("Sincronización PC → Nube terminada: {0} subidos, {1} actualizados, {2} sin cambios.").format(
                    r.get("subidos", 0), r.get("actualizados", 0), r.get("sin_cambios", 0)))
            self._refrescar(silencioso=True)
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _asegurar_canal(self):
        """Si la cuenta no tiene canal de almacenamiento, ofrece crearlo o reconstruir el
        índice desde un canal existente."""
        if self.svc.obtener_channel_id(self.account_id, drive_id=self.drive_id) is not None:
            self._nube_actual()
            self._refrescar()
            self._mantenimiento_apertura()
            return
        opciones = [_("Crear un canal privado nuevo para la nube"),
                    _("Ya tengo un canal: reconstruir el índice desde él"),
                    _("Ahora no")]
        dlg = wx.SingleChoiceDialog(self, _(
            "Telegram Drive necesita un canal privado donde guardar tus archivos. Solo tú "
            "tendrás acceso (no aparece en búsquedas). ¿Qué quieres hacer?"),
            _("Configurar Telegram Drive"), opciones)
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        sel = dlg.GetSelection()
        dlg.Destroy()
        if sel == 0:
            self._crear_canal()
        elif sel == 1:
            self._reconstruir_indice()

    def _crear_canal(self):
        speak(_("Creando el canal privado..."), interrupt=True)

        def _bg(ctx):
            return self.svc.crear_canal(self.account_id, drive_id=self.drive_id)

        def _fin(cid, err):
            if err:
                notificar(_("No se pudo crear el canal: {0}").format(err))
            else:
                self._nube_actual()
                notificar(_("Canal privado creado. Ya puedes subir archivos."))
                self._refrescar()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _mantenimiento_apertura(self):
        """Tareas silenciosas al abrir con canal ya configurado (en segundo plano, best-effort):
        aplicar la retención de la papelera, reintentar eliminaciones y sincronizar cambios
        de nubes compartidas si hay un manifiesto más reciente en el canal."""
        did = self.drive_id

        def _bg(ctx):
            purgados = self.svc.purgar_papelera_caducada(self.account_id, drive_id=did)
            self.svc.reintentar_eliminaciones(self.account_id, drive_id=did)
            act = False
            promocionados = []
            try:
                res_sync = self.svc.sincronizar_indice_si_hay_cambios(self.account_id, drive_id=did) or {}
                act = bool(res_sync.get("actualizado"))
            except Exception:
                pass
            try:
                if hasattr(self.svc, "procesar_promociones_pendientes"):
                    promocionados = self.svc.procesar_promociones_pendientes(self.account_id) or []
            except Exception:
                promocionados = []
            concedidas = []
            try:
                if hasattr(self.svc, "verificar_permisos_nubes_compartidas"):
                    concedidas = self.svc.verificar_permisos_nubes_compartidas(self.account_id) or []
            except Exception:
                concedidas = []
            try:
                self._limpiar_previews_antiguos()
            except Exception:
                pass
            return purgados, act, promocionados, concedidas

        def _fin(res, err):
            if err or not res:
                return
            purgados, act, promocionados, concedidas = res
            if purgados:
                notificar(_("Se vaciaron {0} elementos caducados de la papelera.").format(purgados))
            if promocionados:
                noms = ", ".join(x.get("nombre") or str(x.get("user_id")) for x in promocionados)
                notificar_inclusivo(
                    _("Permisos de escritura concedidos automáticamente a: {0}.").format(noms),
                    titulo=_("Permisos de nube compartida"),
                    sonido="tgdrive_share_promoted",
                )
            if concedidas:
                noms_n = ", ".join(f"«{x.get('drive_name') or ''}»" for x in concedidas)
                notificar_inclusivo(
                    _("Ya tienes permisos de lectura y escritura (subir y eliminar archivos) en {0}.").format(noms_n),
                    titulo=_("Permisos de nube compartida"),
                    sonido="tgdrive_write_granted",
                )
            if (purgados or act) and self._modo in ("trash", "normal"):
                self._refrescar(silencioso=True)
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _on_share_promoted(self, *args, **kwargs):
        acc = args[0] if len(args) > 0 else kwargs.get("account_id")
        did = args[1] if len(args) > 1 else kwargs.get("drive_id")
        nombre = args[2] if len(args) > 2 else kwargs.get("nombre", "")
        if acc != self.account_id:
            return
        # Si la ventana principal ya escucha el evento global, evitar aviso y sonido duplicados.
        padre = self.GetParent() if hasattr(self, "GetParent") else None
        if padre is not None and hasattr(padre, "_on_tg_evt_share_promoted"):
            return
        nube = self.repo.obtener_nube(did) if did else None
        nube_nom = nube.name if nube else _("Telegram Drive")
        wx.CallAfter(
            notificar_inclusivo,
            _("{0} se unió a «{1}» y recibió permisos de lectura y escritura automáticamente.").format(
                nombre or _("El invitado"), nube_nom
            ),
            titulo=_("Permisos de nube compartida"),
            sonido="tgdrive_share_promoted",
        )

    def _sincronizar_canal_en_segundo_plano(self, anunciar: bool = False):
        did = self.drive_id
        if not did:
            return

        def _bg(ctx):
            res = self.svc.sincronizar_indice_si_hay_cambios(self.account_id, drive_id=did) or {}
            promocionados = []
            try:
                if hasattr(self.svc, "procesar_promociones_pendientes"):
                    promocionados = self.svc.procesar_promociones_pendientes(self.account_id, drive_id=did) or []
            except Exception:
                promocionados = []
            concedidas = []
            try:
                if hasattr(self.svc, "verificar_permisos_nubes_compartidas"):
                    concedidas = self.svc.verificar_permisos_nubes_compartidas(self.account_id, drive_id=did) or []
            except Exception:
                concedidas = []
            return res, promocionados, concedidas

        def _fin(pack, err):
            if not self or err or not pack:
                return
            res, promocionados, concedidas = pack
            if promocionados:
                noms = ", ".join(x.get("nombre") or str(x.get("user_id")) for x in promocionados)
                notificar_inclusivo(
                    _("Permisos de escritura concedidos automáticamente a: {0}.").format(noms),
                    titulo=_("Permisos de nube compartida"),
                    sonido="tgdrive_share_promoted",
                )
            if concedidas:
                noms_n = ", ".join(f"«{x.get('drive_name') or ''}»" for x in concedidas)
                notificar_inclusivo(
                    _("Ya tienes permisos de lectura y escritura (subir y eliminar archivos) en {0}.").format(noms_n),
                    titulo=_("Permisos de nube compartida"),
                    sonido="tgdrive_write_granted",
                )
            if res and res.get("actualizado"):
                self._refrescar(silencioso=(not anunciar))
                if anunciar:
                    speak(_("Lista actualizada desde el canal."), interrupt=False)

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _refrescar_y_sincronizar_canal(self, event=None):
        self._refrescar(event)
        self._sincronizar_canal_en_segundo_plano(anunciar=True)

    # ------------------------------------------------------------- listado
    def _refrescar(self, event=None, silencioso=False, foco_id=None):
        """Recarga la vista actual (normal, papelera o búsqueda) sin mover el foco al azar. Si
        `silencioso`, la recolocación del foco no la anuncia el lector (para los refrescos de
        FONDO cuando termina una transferencia: la novedad entra sin releerte el elemento)."""
        if foco_id is None:
            foco_id = self._id_enfocado()
        # Si el usuario cambió la plantilla, rehacer las columnas.
        if self._plantilla_str() != self._plantilla_actual:
            self._cols = self._crear_columnas()
        self.lista.DeleteAllItems()
        self.lista.limpiar_lecturas()
        if self._modo == "trash":
            if self._carpeta_papelera is not None:
                c_tr = self.repo.obtener_item(self._carpeta_papelera)
                if not c_tr or c_tr.estado != "trash":
                    self._carpeta_papelera = None
            self._items = self.repo.listar_papelera(self.account_id, self._carpeta_papelera, drive_id=self.drive_id)
            self._ubicacion = self._ruta_papelera()
        elif self._modo == "search":
            self._items = self.repo.buscar(self.account_id, self._busqueda, drive_id=self.drive_id)
            self._ubicacion = _("Búsqueda: {0}").format(self._busqueda)
        else:
            self._items = self.repo.listar(self.account_id, self._carpeta_actual, drive_id=self.drive_id)
            self._ubicacion = self._ruta_actual()
        if config.get("telegram_drive", "mostrar_tamano_carpetas", False):
            ids_carp = [it.id for it in self._items if it.es_carpeta]
            est_carp = "trash" if self._modo == "trash" else "normal"
            self._tamanos_carpetas = self.repo.tamanos_carpetas(
                self.account_id, ids_carp, estado=est_carp, drive_id=self.drive_id
            )
        else:
            self._tamanos_carpetas = {}
        self.lbl_ruta.SetLabel(_("Ubicación: {0}").format(self._ubicacion))
        # El título o la barra de estado muestran la ruta según la preferencia elegida.
        self._aplicar_titulo_ruta()
        self._sincronizar_menu_ver()
        nuevo_foco = 0
        for i, it in enumerate(self._items):
            self._pintar_fila(i, it)
            if it.id == foco_id:
                nuevo_foco = i
        if self._items:
            self._enfocar_fila(nuevo_foco, silencioso)
        self._actualizar_estado()
        if event is not None and not silencioso:
            speak(_("Actualizado: {0} elementos.").format(len(self._items)), interrupt=True)
        try:
            import time as _time_drv
            self._listo_para_activar = True
            self._ultimo_refresco_ts = _time_drv.monotonic()
        except Exception:
            pass

    def _enfocar_fila(self, idx, silencioso=False):
        """Coloca foco+selección en una fila. Si `silencioso`, usa la marca de ventana que hace
        que el complemento de NVDA NO relea el elemento (misma técnica que la lista principal)."""
        if not silencioso:
            self.lista.Focus(idx)
            self.lista.Select(idx)
            self.lista.EnsureVisible(idx)
            return
        try:
            self.lista._silencioso = True
            self.lista._marcar_movimiento_silencioso(True)
            self.lista.Focus(idx)
            self.lista.Select(idx)
            self.lista.EnsureVisible(idx)
            wx.CallAfter(lambda: setattr(self.lista, "_silencioso", False))
            wx.CallLater(150, lambda: self.lista._marcar_movimiento_silencioso(False))
        except Exception:
            self.lista.Focus(idx)
            self.lista.Select(idx)

    def _pintar_fila(self, i, it):
        """Pinta una fila usando las columnas de la plantilla y fija la lectura con la propia
        plantilla (así lo que se lee y en qué orden es lo que el usuario configuró)."""
        from app.core.plantillas import pulir_lectura
        from collections import defaultdict
        datos = self._datos_item(it)
        pos = self.lista.InsertItem(i, datos.get(self._cols[0][0], "") if self._cols else it.name)
        col_mod = None
        for col, (campo, _enc) in enumerate(self._cols):
            if campo == "modificado":
                col_mod = col
            if col == 0:
                continue
            self.lista.SetItem(pos, col, datos.get(campo, ""))
        if col_mod is not None and it.modified_at:
            self.lista.establecer_fecha(pos, col_mod, it.modified_at, datos.get("modificado", ""))
        try:
            lectura = pulir_lectura(self._plantilla_str().format_map(defaultdict(str, datos)))
        except Exception:
            lectura = it.name
        self.lista.establecer_lectura(pos, lectura)

    def _on_list_char(self, event):
        """Navegación rápida al escribir una o varias letras iniciales del nombre."""
        navegar_por_letra_lista(
            self.lista,
            event,
            len(self._items),
            lambda idx: self._items[idx].name,
            self._busq_letra,
            msg_no_encontrado=_("No hay ningún elemento que empiece por «{0}»."),
        )

    def _configurar_columnas(self, event=None):
        dlg = ConfigurarColumnasDriveDialog(self)
        if dlg.ShowModal() == wx.ID_OK:
            self._refrescar(silencioso=True)
            speak(_("Columnas de Telegram Drive actualizadas."), interrupt=True)
        dlg.Destroy()

    @staticmethod
    def _mostrar_ruta_en():
        """Devuelve dónde prefiere el usuario ver la ruta actual: 'title' o 'status'."""
        val = config.get("telegram_drive", "mostrar_ruta_en", "title")
        return val if val in ("title", "status") else "title"

    def _aplicar_titulo_ruta(self):
        """Actualiza el título de la ventana según nube activa y si la ruta va en título o barra de estado."""
        ubicacion = getattr(self, "_ubicacion", "/") or "/"
        multi = len(self.repo.listar_nubes(self.account_id)) > 1
        base = f"{_('Telegram Drive')} ({self._drive_nombre})" if multi and getattr(self, "_drive_nombre", "") else _("Telegram Drive")
        if self._mostrar_ruta_en() == "status":
            self.SetTitle(base)
        else:
            self.SetTitle(f"{base} — {ubicacion}")

    def _on_prefs_cambiadas(self, *args, **kwargs):
        wx.CallAfter(self._refrescar_titulo_estado)

    def _on_plantillas_actualizadas(self, *args, **kwargs):
        wx.CallAfter(self._recargar_plantillas_drive)

    def _recargar_plantillas_drive(self):
        if not self:
            return
        self._refrescar(silencioso=True)

    def _refrescar_titulo_estado(self):
        if not self:
            return
        self._aplicar_titulo_ruta()
        self._refrescar(silencioso=True)

    def _on_activar_drive(self, event):
        event.Skip()
        if event.GetActive():
            wx.CallAfter(self._restaurar_foco_al_activar)

    def _restaurar_foco_al_activar(self):
        if not self or not self.IsEnabled() or not self.IsActive():
            return
        if getattr(self, "_listo_para_activar", False):
            try:
                import time as _time_drv
                if (_time_drv.monotonic() - getattr(self, "_ultimo_refresco_ts", 0.0)) > 0.4:
                    pend = getattr(self, "_pendiente_foco_subido", None)
                    foco_dest = None
                    if (pend and self._modo == "normal"
                            and pend[0] == self.drive_id and pend[1] == self._carpeta_actual):
                        foco_dest = pend[2]
                        self._pendiente_foco_subido = None
                    self._refrescar(silencioso=True, foco_id=foco_dest)
            except Exception:
                pass
        foco = wx.Window.FindFocus()
        if foco is None or foco is self or foco is getattr(self, "_panel", None):
            if getattr(self, "lista", None):
                self.lista.SetFocus()

    def _on_cerrar(self, event):
        self._guardar_carpeta_actual_nube(self.drive_id)
        try:
            config.save()
        except Exception:
            pass
        for ev_nom, fn in (
                ("tgdrive_prefs_changed", self._on_prefs_cambiadas),
                ("plantillas_actualizadas", self._on_plantillas_actualizadas),
                ("tgdrive_share_promoted", self._on_share_promoted)):
            try:
                event_bus.unsubscribe(ev_nom, fn)
            except Exception:
                pass
        dlg_tr = getattr(self, "_dlg_transferencias", None)
        if dlg_tr is not None:
            try:
                if bool(dlg_tr):
                    dlg_tr.Destroy()
            except Exception:
                pass
            self._dlg_transferencias = None
        dlg_sync = getattr(self, "_dlg_sync_pc", None)
        if dlg_sync is not None:
            try:
                if bool(dlg_sync):
                    dlg_sync.Destroy()
            except Exception:
                pass
            self._dlg_sync_pc = None
        cb = getattr(self, "_on_cerrar_cb", None)
        if callable(cb):
            try:
                estaba_activa = bool(self.IsActive())
            except Exception:
                estaba_activa = False
            wx.CallAfter(cb, estaba_activa)
        event.Skip()

    def _actualizar_estado(self):
        """Compone la barra de estado con información ÚTIL y la guarda para poder leerla con
        Ctrl+Mayús+B: ubicación (si está configurada en barra de estado), elementos a la vista,
        marcados, transferencias en curso y el tamaño total de la nube."""
        try:
            partes = []
            if self._mostrar_ruta_en() == "status":
                partes.append(_("Ubicación: {0}").format(getattr(self, "_ubicacion", "/")))
            partes.append(_("{0} elementos a la vista").format(len(self._items)))
            marcados = self._contar_marcados()
            if marcados:
                partes.append(_("{0} marcados").format(marcados))
            _estados_act = ("pendiente", "preparando", "calculando_hash",
                            "dividiendo", "subiendo", "descargando", "reconstruyendo")
            _todas_tr = self.svc.obtener_transferencias(self.account_id, drive_id=None)
            activas = sum(
                1 for t in _todas_tr
                if t.get("drive_id") == self.drive_id and t["estado"] in _estados_act
            )
            activas_otras = sum(
                1 for t in _todas_tr
                if t.get("drive_id") != self.drive_id and t["estado"] in _estados_act
            )
            if activas:
                partes.append(_("{0} transferencias en curso").format(activas))
            if activas_otras:
                partes.append(_("{0} en curso en otras nubes").format(activas_otras))
            sync_act = tgdrive_sync.contar_activos(self.drive_id)
            if sync_act:
                partes.append(_("{0} carpeta(s) sincronizándose").format(sync_act))
            c = self.repo.contar(self.account_id, drive_id=self.drive_id)
            etiq_nube = self._drive_nombre if len(self.repo.listar_nubes(self.account_id)) > 1 else _("nube")
            partes.append(_("{0}: {1} carpetas, {2} archivos, {3}").format(
                etiq_nube, c["carpetas"], c["archivos"], self._tam(c["bytes"])))
            self._texto_estado = " · ".join(partes)
            self.SetStatusText(self._texto_estado)
        except Exception:
            pass

    def _contar_marcados(self):
        return sum(1 for it in self._items if it.id in self._marcados)

    def _leer_barra_estado(self, event=None):
        """Verbaliza la barra de estado (Ctrl+Mayús+B), como en la ventana principal."""
        speak(self._texto_estado or _("La barra de estado está vacía."), interrupt=True)

    # ------------------------------------------------------------- marcado (casillas)
    def _toggle_marca(self, event=None):
        """Marca o desmarca el elemento con foco (barra espaciadora). El AccessibleListCtrl se
        come el Espacio, así que esto se llama desde el char hook, ANTES que la lista."""
        idx = self.lista.GetFocusedItem()
        if not (0 <= idx < len(self._items)):
            return
        it = self._items[idx]
        if it.id in self._marcados:
            self._marcados.discard(it.id)
            estado = _("sin marcar")
        else:
            self._marcados.add(it.id)
            estado = _("marcado")
        self._repintar_marca(idx, it)
        self._actualizar_estado()
        speak("{0}, {1}".format(it.name, estado), interrupt=True)

    def _repintar_marca(self, idx, it):
        """Actualiza la celda 'Marcado' (si existe en la plantilla) y la lectura de la fila."""
        from app.core.plantillas import pulir_lectura
        from collections import defaultdict
        datos = self._datos_item(it)
        for col, (campo, _enc) in enumerate(self._cols):
            if campo == "marcado":
                self.lista.SetItem(idx, col, datos["marcado"])
        try:
            self.lista.establecer_lectura(
                idx, pulir_lectura(self._plantilla_str().format_map(defaultdict(str, datos))))
        except Exception:
            pass

    def _on_cambio_servicio(self):
        """Lo llama el servicio (vía wx.CallAfter) en cada cambio de transferencia. Cuando termina
        una subida actualiza la lista y sitúa el foco sobre el archivo recién subido; en los tics
        intermedios solo actualiza la barra de estado para no interrumpir la lectura."""
        if not self:
            return
        ult = getattr(self.svc, "_ultimo_subido", None)
        if ult and len(ult) == 5 and ult[4] > getattr(self, "_seq_subido_visto", 0):
            acc_u, did_u, pid_u, iid_u, seq_u = ult
            self._seq_subido_visto = seq_u
            if acc_u == self.account_id and did_u == self.drive_id:
                if self._modo == "normal" and pid_u == self._carpeta_actual:
                    sil = not bool(self.IsActive())
                    self._pendiente_foco_subido = (did_u, pid_u, iid_u) if sil else None
                    self._refrescar(silencioso=sil, foco_id=iid_u)
                    return
                self._pendiente_foco_subido = (did_u, pid_u, iid_u)
                if self._modo == "normal" and config.get("telegram_drive", "mostrar_tamano_carpetas", False):
                    self._refrescar(silencioso=True)
                    return
        if self._modo == "normal":
            try:
                ids_ahora = [it.id for it in self.repo.listar(self.account_id, self._carpeta_actual, drive_id=self.drive_id)]
            except Exception:
                ids_ahora = None
            if ids_ahora is not None and ids_ahora != [it.id for it in self._items]:
                self._refrescar(silencioso=True)   # refresco de fondo: no releer el foco
                return
        self._actualizar_estado()

    # ------------------------------------------------------------- navegación
    def _ruta_actual(self):
        if self._carpeta_actual is None:
            return "/"
        it = self.repo.obtener_item(self._carpeta_actual)
        return it.path if it else "/"

    def _ruta_papelera(self):
        """Construye la ruta visible dentro de la papelera respetando su árbol."""
        if not getattr(self, "_carpeta_papelera", None):
            return _("Papelera")
        partes = []
        actual_id = self._carpeta_papelera
        visitados = set()
        while actual_id and actual_id not in visitados:
            visitados.add(actual_id)
            it = self.repo.obtener_item(actual_id)
            if not it or it.estado != "trash":
                break
            partes.append(it.name)
            actual_id = it.parent_id
        if not partes:
            return _("Papelera")
        partes.reverse()
        return _("Papelera") + " / " + " / ".join(partes)

    def _abrir(self):
        it = self._sel()
        if not it:
            return
        if it.es_carpeta:
            if self._modo == "trash":
                self._carpeta_papelera = it.id
                self._refrescar()
            else:
                self._navegar_a(it.id)
        elif it.es_archivo:
            self._descargar()

    def _navegar_a(self, carpeta_id, foco_id=None):
        self._carpeta_actual = carpeta_id
        # Recortar historial adelante y añadir.
        self._historial = self._historial[:self._hist_pos + 1]
        self._historial.append(carpeta_id)
        self._hist_pos = len(self._historial) - 1
        self._modo = "normal"
        self._guardar_carpeta_actual_nube(self.drive_id)
        self._refrescar(foco_id=foco_id)

    def _subir_nivel(self):
        if self._modo == "trash":
            salido_id = getattr(self, "_carpeta_papelera", None)
            if salido_id is None:
                self._ver_normal()
                return
            it = self.repo.obtener_item(salido_id)
            padre_id = it.parent_id if it else None
            padre = self.repo.obtener_item(padre_id) if padre_id else None
            self._carpeta_papelera = padre.id if (padre and padre.estado == "trash") else None
            self._refrescar(foco_id=salido_id)
            return
        if self._modo != "normal":
            self._ver_normal()
            return
        if self._carpeta_actual is None:
            return
        salido_id = self._carpeta_actual
        it = self.repo.obtener_item(salido_id)
        self._navegar_a(it.parent_id if it else None, foco_id=salido_id)

    def _atras(self):
        if self._hist_pos > 0:
            salido_id = self._carpeta_actual
            self._hist_pos -= 1
            destino_id = self._historial[self._hist_pos]
            foco_id = None
            if salido_id:
                it_salido = self.repo.obtener_item(salido_id)
                if it_salido and it_salido.parent_id == destino_id:
                    foco_id = salido_id
            self._carpeta_actual = destino_id
            self._modo = "normal"
            self._guardar_carpeta_actual_nube(self.drive_id)
            self._refrescar(foco_id=foco_id)

    def _adelante(self):
        if self._hist_pos < len(self._historial) - 1:
            self._hist_pos += 1
            self._carpeta_actual = self._historial[self._hist_pos]
            self._modo = "normal"
            self._guardar_carpeta_actual_nube(self.drive_id)
            self._refrescar()

    def _sincronizar_menu_ver(self):
        """Mantiene sincronizada la marca de Papelera en el menú Ver según el modo activo."""
        it = getattr(self, "_it_ver_papelera", None)
        if it is not None:
            try:
                it.Check(self._modo == "trash")
            except Exception:
                pass

    def _on_toggle_papelera(self, event=None):
        """Alterna entre la Papelera y la vista de archivos desde el menú Ver."""
        if self._modo == "trash":
            self._ver_normal(anunciar=True)
        else:
            self._ver_papelera()

    def _ver_papelera(self, event=None):
        self._carpeta_papelera = None
        self._modo = "trash"
        self._refrescar()
        if not self._items:
            speak(_("La papelera está vacía."), interrupt=True)

    def _ver_normal(self, event=None, anunciar=False):
        self._carpeta_papelera = None
        self._modo = "normal"
        self._refrescar()
        if anunciar and not self._items:
            speak(_("Carpeta vacía: {0}").format(self._ubicacion), interrupt=True)

    # ------------------------------------------------------------- selección
    def _sel(self):
        idx = self.lista.GetFocusedItem()
        return self._items[idx] if 0 <= idx < len(self._items) else None

    def _seleccionados(self):
        """Elementos sobre los que actúan las operaciones: los MARCADOS con la casilla
        (barra espaciadora) que estén a la vista; si no hay ninguno marcado, el que tiene foco."""
        marcados = [it for it in self._items if it.id in self._marcados]
        if marcados:
            return marcados
        return [self._sel()] if self._sel() else []

    def _id_enfocado(self):
        it = self._sel()
        return it.id if it else None

    def _seleccionar_todo(self, event=None):
        """Marca TODOS los elementos de la vista (Ctrl+A)."""
        for it in self._items:
            self._marcados.add(it.id)
        for idx, it in enumerate(self._items):
            self._repintar_marca(idx, it)
        self._actualizar_estado()
        speak(_("Todo marcado ({0}).").format(len(self._items)), interrupt=True)

    def _desmarcar_todo(self, event=None):
        for idx, it in enumerate(self._items):
            self._marcados.discard(it.id)
            self._repintar_marca(idx, it)
        self._actualizar_estado()
        speak(_("Nada marcado."), interrupt=True)

    # ------------------------------------------------------------- operaciones locales
    def _nueva_carpeta(self, event=None):
        if self._modo != "normal":
            return
        dlg = EntradaItemDialog(self, _("Nueva carpeta"), pedir_nombre=True)
        if dlg.ShowModal() == wx.ID_OK:
            nombre = dlg.nombre
            desc = dlg.descripcion
            if nombre:
                try:
                    if self.repo.existe_nombre(self.account_id, self._carpeta_actual, nombre, drive_id=self.drive_id):
                        notificar(_("Ya existe algo con ese nombre."))
                    else:
                        nueva = self.repo.crear_carpeta(
                            self.account_id, self._carpeta_actual, nombre,
                            self.svc.obtener_channel_id(self.account_id, drive_id=self.drive_id),
                            desc, drive_id=self.drive_id)
                        notificar(_("Carpeta creada."))
                        self._refrescar(foco_id=getattr(nueva, "id", None))
                        self.lista.SetFocus()
                except Exception as e:
                    log.exception("Error al crear carpeta en Telegram Drive: %s", e)
                    notificar(_("Error al crear la carpeta: {0}").format(e))
        dlg.Destroy()

    def _cambiar_descripcion(self, event=None):
        it = self._sel()
        if not it:
            return
        dlg = EntradaItemDialog(self, _("Descripción de «{0}»").format(it.name),
                                pedir_nombre=False, descripcion=it.descripcion or "")
        if dlg.ShowModal() == wx.ID_OK:
            self.repo.establecer_descripcion(it.id, dlg.descripcion)
            notificar(_("Descripción guardada."))
            self._refrescar()
        dlg.Destroy()

    def _manejar_f2(self):
        """En Telegram Drive, F2 pausa la reproducción si hay audio sonando; si no, renombra el elemento."""
        from app.services.media_player.player_service import player_service
        from app.services.media_player.player2_service import player2_service
        if player_service.esta_reproduciendo():
            player_service.alternar_pausa()
            return
        try:
            if player2_service.backend.obtener_estado() == "reproduciendo":
                player2_service.pausar()
                speak(_("Pausado."), interrupt=True)
                return
        except Exception:
            pass
        if self._modo == "trash":
            notificar(_("Restaura primero el elemento para cambiarle el nombre."))
            return
        if not self._sel():
            if player_service.esta_activo():
                player_service.alternar_pausa()
            else:
                speak(_("No hay ningún elemento seleccionado."), interrupt=True)
            return
        self._renombrar()

    def _renombrar(self, event=None):
        it = self._sel()
        if not it:
            return
        dlg = CustomTextEntryDialog(self, _("Nuevo nombre:"), _("Cambiar el nombre"),
                                    value=it.name)
        if dlg.ShowModal() == wx.ID_OK:
            nuevo = dlg.GetValue().strip()
            if nuevo and nuevo != it.name:
                if self.repo.existe_nombre(self.account_id, it.parent_id, nuevo, drive_id=self.drive_id):
                    notificar(_("Ya existe algo con ese nombre en la carpeta."))
                else:
                    self.repo.renombrar(it.id, nuevo)
                    notificar(_("Renombrado."))
                    self._refrescar()
        dlg.Destroy()

    @staticmethod
    def _clipboard_seq():
        """Número de secuencia del portapapeles de Windows para detectar copias externas posteriores."""
        try:
            import sys, ctypes
            if sys.platform == "win32":
                return int(ctypes.windll.user32.GetClipboardSequenceNumber())
        except Exception:
            pass
        return None

    @staticmethod
    def _rutas_portapapeles_sistema():
        """Devuelve rutas locales existentes copiadas en el portapapeles del sistema (Explorador)."""
        rutas = []
        try:
            if wx.TheClipboard.Open():
                try:
                    if wx.TheClipboard.IsSupported(wx.DataFormat(wx.DF_FILENAME)):
                        data = wx.FileDataObject()
                        if wx.TheClipboard.GetData(data):
                            rutas = [r for r in (data.GetFilenames() or []) if r and os.path.exists(r)]
                finally:
                    wx.TheClipboard.Close()
        except Exception:
            pass
        return rutas

    def _subir_desde_rutas_sistema(self, rutas):
        """Encola archivos y carpetas locales (pegados o soltados desde el Explorador) en la
        carpeta actual de Telegram Drive."""
        validas = [r for r in (rutas or []) if r and os.path.exists(r)]
        if not validas:
            return False
        if self._modo != "normal":
            notificar(_("Vuelve a una carpeta normal para pegar aquí archivos o carpetas del Explorador."))
            return True
        if self.svc.obtener_channel_id(self.account_id, drive_id=self.drive_id) is None:
            self._asegurar_canal()
            return True
        archivos = [r for r in validas if os.path.isfile(r)]
        carpetas = [r for r in validas if os.path.isdir(r)]
        if archivos:
            self._encolar_subidas(archivos, self._carpeta_actual, "")
        for carpeta in carpetas:
            self._encolar_carpeta(carpeta, self._carpeta_actual, "")
        return True

    def _cortar(self, event=None):
        sel = self._seleccionados()
        if sel:
            self._portapapeles = ("cortar", [i.id for i in sel])
            self._seq_portapapeles_win = self._clipboard_seq()
            speak(_("{0} elementos cortados.").format(len(sel)), interrupt=True)

    def _copiar(self, event=None):
        sel = self._seleccionados()
        if sel:
            self._portapapeles = ("copiar", [i.id for i in sel])
            self._seq_portapapeles_win = self._clipboard_seq()
            speak(_("{0} elementos copiados.").format(len(sel)), interrupt=True)

    def _pegar(self, event=None):
        seq_ahora = self._clipboard_seq()
        win_cambio = (
            self._seq_portapapeles_win is None
            or seq_ahora is None
            or seq_ahora != self._seq_portapapeles_win
        )
        if not self._portapapeles or win_cambio:
            rutas_sistema = self._rutas_portapapeles_sistema()
            if rutas_sistema:
                self._subir_desde_rutas_sistema(rutas_sistema)
                return
        if not self._portapapeles or self._modo != "normal":
            return
        accion, ids = self._portapapeles
        hechos = 0
        for iid in ids:
            try:
                if accion == "copiar":
                    self.repo.copiar(iid, self._carpeta_actual)
                else:
                    self.repo.mover(iid, self._carpeta_actual)
                hechos += 1
            except ValueError as e:
                notificar(str(e))
        if accion == "cortar":
            self._portapapeles = None
        notificar(_("{0} elementos pegados.").format(hechos))
        self._refrescar()

    def _a_papelera(self, event=None):
        sel = self._seleccionados()
        if not sel or self._modo != "normal":
            return
        from app.core.config_manager import config
        if config.get("telegram_drive", "confirmar_borrado", True):
            if confirmar(self, _("¿Enviar {0} elementos a la papelera?").format(len(sel)),
                         _("Papelera")) != wx.ID_YES:
                return
        for it in sel:
            self.repo.a_papelera(it.id)
        notificar(_("Enviado a la papelera."))
        self._refrescar()

    def _restaurar(self, event=None):
        if self._modo != "trash":
            notificar(_("Abre la papelera para restaurar."))
            return
        for it in self._seleccionados():
            self.repo.restaurar(it.id)
        notificar(_("Restaurado."))
        self._refrescar()

    def _eliminar_definitivo(self, event=None):
        sel = self._seleccionados()
        if not sel:
            return
        if confirmar(self, _("¿Eliminar DEFINITIVAMENTE {0} elementos? No se puede deshacer.").format(len(sel)),
                     _("Eliminar definitivamente")) != wx.ID_YES:
            return
        ids = [i.id for i in sel]
        for iid in ids:
            self._marcados.discard(iid)
        speak(_("Eliminando..."), interrupt=True)

        did = self.drive_id

        def _bg(ctx):
            for iid in ids:
                self.svc.eliminar_definitivo(self.account_id, iid, drive_id=did)
            return True

        def _fin(res, err):
            if not self:
                return
            if err:
                notificar(_("Error al eliminar: {0}").format(err))
            else:
                notificar(_("Eliminado definitivamente."))
            self._refrescar()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _vaciar_papelera(self, event=None):
        if confirmar(self, _("¿Vaciar la papelera? Se eliminarán definitivamente todos sus elementos."),
                     _("Vaciar papelera")) != wx.ID_YES:
            return
        speak(_("Vaciando la papelera..."), interrupt=True)

        did = self.drive_id

        def _bg(ctx):
            return self.svc.vaciar_papelera(self.account_id, drive_id=did)

        def _fin(n, err):
            notificar(_("Papelera vaciada.") if not err else _("Error: {0}").format(err))
            self._refrescar()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _propiedades(self, event=None):
        it = self._sel()
        if not it:
            return
        partes = self.repo.obtener_partes(it.id) if it.es_archivo else []
        dlg = PropiedadesDialog(self, it, partes)
        dlg.ShowModal()
        dlg.Destroy()

    def _buscar(self, event=None):
        dlg = CustomTextEntryDialog(self, _("Buscar por nombre:"), _("Buscar"),
                                    ok_label=_("&Buscar"))
        if dlg.ShowModal() == wx.ID_OK:
            texto = dlg.GetValue().strip()
            if texto:
                self._busqueda = texto
                self._modo = "search"
                self._refrescar()
        dlg.Destroy()

    # ------------------------------------------------------------- subidas/descargas
    def _subir_archivos(self, event=None):
        if self._modo != "normal":
            self._ver_normal()
        if self.svc.obtener_channel_id(self.account_id, drive_id=self.drive_id) is None:
            self._asegurar_canal()
            return
        dlg = wx.FileDialog(self, _("Elige archivos para subir"),
                            style=wx.FD_OPEN | wx.FD_MULTIPLE | wx.FD_FILE_MUST_EXIST)
        if dlg.ShowModal() == wx.ID_OK:
            rutas = dlg.GetPaths()
            desc = self._pedir_descripcion_opcional(
                _("Descripción para los archivos (opcional):")) if rutas else ""
            self._encolar_subidas(rutas, self._carpeta_actual, desc)
        dlg.Destroy()

    def _subir_carpeta(self, event=None):
        if self.svc.obtener_channel_id(self.account_id, drive_id=self.drive_id) is None:
            self._asegurar_canal()
            return
        dlg = wx.DirDialog(self, _("Elige una carpeta para subir (con su estructura)"))
        if dlg.ShowModal() == wx.ID_OK:
            raiz_local = dlg.GetPath()
            desc = self._pedir_descripcion_opcional(
                _("Descripción para la carpeta (opcional):"))
            self._encolar_carpeta(raiz_local, self._carpeta_actual, desc)
        dlg.Destroy()

    def _pedir_descripcion_opcional(self, etiqueta):
        """Muestra un diálogo para poner una descripción opcional. Devuelve el texto ('' si se
        deja vacío o se cancela)."""
        dlg = EntradaItemDialog(self, _("Descripción (opcional)"), pedir_nombre=False,
                                etiqueta_desc=etiqueta)
        desc = dlg.descripcion if dlg.ShowModal() == wx.ID_OK else ""
        dlg.Destroy()
        return desc

    def _encolar_subidas(self, rutas, parent_id, descripcion=""):
        """Encola varios archivos resolviendo los conflictos de nombre (una sola pregunta si
        el usuario marca 'aplicar a todos'). La descripción, si la hay, se aplica a cada uno."""
        decision_global = None
        encolados = 0
        for ruta in rutas:
            nombre = os.path.basename(ruta)
            if self.repo.existe_nombre(self.account_id, parent_id, nombre, drive_id=self.drive_id):
                dec = decision_global
                if dec is None:
                    dlg = ConflictoDialog(self, nombre)
                    if dlg.ShowModal() != wx.ID_OK:
                        dlg.Destroy()
                        break  # cancelar todo
                    dec = dlg.decision
                    if dlg.a_todos:
                        decision_global = dec
                    dlg.Destroy()
                if dec == CONF_OMITIR:
                    continue
                if dec == CONF_AMBOS:
                    nombre = self.repo.nombre_disponible(self.account_id, parent_id, nombre, drive_id=self.drive_id)
                # CONF_REEMPLAZAR: se sube con el mismo nombre (quedan ambos; el borrado del
                # viejo se deja al usuario para no destruir datos sin control).
            self.svc.encolar_subida(self.account_id, parent_id, ruta, nombre, descripcion, drive_id=self.drive_id)
            encolados += 1
        if encolados:
            notificar(_("Subida iniciada en segundo plano ({0} archivo(s)). Consulta el progreso en Ver → Transferencias.").format(encolados))

    def _encolar_carpeta(self, raiz_local, parent_id, descripcion=""):
        """Sube una carpeta completa conservando su estructura: crea las carpetas virtuales y
        encola cada archivo. Recorre el árbol local. La descripción se pone en la carpeta raíz."""
        nombre_base = os.path.basename(raiz_local.rstrip("\\/")) or "carpeta"
        nombre_raiz = self.repo.nombre_disponible(self.account_id, parent_id, nombre_base, drive_id=self.drive_id)
        cid = self.svc.obtener_channel_id(self.account_id, drive_id=self.drive_id)
        mapa = {raiz_local: self.repo.crear_carpeta(
            self.account_id, parent_id, nombre_raiz, cid, descripcion, drive_id=self.drive_id).id}
        total = 0
        for dir_actual, subdirs, ficheros in os.walk(raiz_local):
            padre_id = mapa.get(dir_actual)
            if padre_id is None:
                continue
            for sub in subdirs:
                ruta_sub = os.path.join(dir_actual, sub)
                nueva = self.repo.crear_carpeta(self.account_id, padre_id, sub, cid, drive_id=self.drive_id)
                mapa[ruta_sub] = nueva.id
            for f in ficheros:
                self.svc.encolar_subida(self.account_id, padre_id, os.path.join(dir_actual, f), f,
                                        drive_id=self.drive_id)
                total += 1
        notificar(_("Carpeta añadida: {0} archivos en cola.").format(total))
        self._refrescar()

    def _descargar(self, event=None):
        sel = self._seleccionados()
        if not sel:
            return
        dlg = wx.DirDialog(self, _("Elige dónde guardar la descarga"))
        if dlg.ShowModal() != wx.ID_OK:
            dlg.Destroy()
            return
        destino = dlg.GetPath()
        dlg.Destroy()
        total = 0
        for it in sel:
            total += self._encolar_descarga_recursiva(it, destino)
        notificar(_("{0} archivos añadidos a la cola de descarga.").format(total))

    def _encolar_descarga_recursiva(self, it, carpeta_destino):
        """Encola la descarga de un archivo, o de todos los de una carpeta conservando la
        estructura en disco."""
        if it.es_archivo:
            self.svc.encolar_descarga(self.account_id, it.id, carpeta_destino)
            return 1
        sub = os.path.join(carpeta_destino, it.name)
        os.makedirs(sub, exist_ok=True)
        n = 0
        hijos = (
            self.repo.listar_papelera(self.account_id, it.id, drive_id=self.drive_id)
            if getattr(it, "estado", None) == "trash"
            else self.repo.listar(self.account_id, it.id, drive_id=self.drive_id)
        )
        for hijo in hijos:
            n += self._encolar_descarga_recursiva(hijo, sub)
        return n

    def _abrir_carpeta_descargas(self, event=None):
        ruta = self.svc.carpeta_descargas()
        try:
            os.startfile(ruta)
        except Exception:
            mostrar_info(self, ruta, _("Carpeta de descargas"))

    @staticmethod
    def _carpeta_previews():
        from app.core.paths import get_data_path
        ruta = get_data_path("temp") / "tgdrive_preview"
        ruta.mkdir(parents=True, exist_ok=True)
        return ruta

    def _limpiar_previews_antiguos(self, max_edad_seg: int = 86400):
        import shutil
        import time as _t
        base = self._carpeta_previews()
        ahora = _t.time()
        for entrada in base.iterdir():
            try:
                if ahora - entrada.stat().st_mtime > max_edad_seg:
                    if entrada.is_dir():
                        shutil.rmtree(entrada, ignore_errors=True)
                    else:
                        entrada.unlink(missing_ok=True)
            except Exception:
                pass

    @staticmethod
    def _lanzar_archivo_sistema(ruta: str):
        if hasattr(os, "startfile"):
            os.startfile(ruta)  # type: ignore[attr-defined]
        else:
            import subprocess
            subprocess.Popen(["xdg-open", ruta])

    def _abrir_archivo(self, event=None):
        """Descarga temporalmente el archivo enfocado (si no está ya en caché) y lo abre con la
        aplicación predeterminada del sistema."""
        it = self._sel()
        if not it or not it.es_archivo:
            return
        from app.core.file_safety import es_extension_activa
        if es_extension_activa(it.name):
            notificar(_(
                "Por seguridad, «{0}» no se abre directamente desde la aplicación (es un ejecutable o script). "
                "Descárgalo con Ctrl+D si deseas revisarlo en tu carpeta."
            ).format(it.name))
            return

        seguro = self.svc._nombre_archivo_seguro(it.name)
        carp_item = self._carpeta_previews() / it.id
        carp_item.mkdir(parents=True, exist_ok=True)
        cand = carp_item / seguro
        if cand.is_file() and (it.size <= 0 or cand.stat().st_size == int(it.size)):
            try:
                self._lanzar_archivo_sistema(str(cand))
                speak(_("Abriendo {0}...").format(it.name), interrupt=True)
                return
            except Exception as e:
                notificar(_("No se pudo abrir el archivo: {0}").format(e))
                return

        # Limpiar intentos previos en esa subcarpeta para evitar colisiones «nombre (2).ext».
        for viejo in list(carp_item.iterdir()):
            try:
                if viejo.is_file():
                    viejo.unlink()
            except Exception:
                pass

        speak(_("Descargando «{0}» en carpeta temporal para abrirlo...").format(it.name), interrupt=True)

        def _bg(ctx):
            return self.svc.descargar_item(self.account_id, it.id, str(carp_item))

        def _fin(ruta, err):
            if not self:
                return
            if err:
                mostrar_info(self, str(err), _("Abrir archivo"))
                return
            if not ruta or not os.path.isfile(ruta):
                return
            try:
                self._lanzar_archivo_sistema(ruta)
                speak(_("Abriendo {0}...").format(it.name), interrupt=True)
            except Exception as e:
                notificar(_("No se pudo abrir el archivo: {0}").format(e))

        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    # ------------------------------------------------------------- transferencias / índice
    def _abrir_transferencias(self, event=None):
        dlg = getattr(self, "_dlg_transferencias", None)
        try:
            if dlg is not None and bool(dlg):
                dlg.Raise()
                if hasattr(dlg, "lista") and dlg.lista:
                    dlg.lista.SetFocus()
                return
        except Exception:
            pass
        dlg = TransferenciasDialog(self, self.svc, self.account_id, drive_id=self.drive_id)
        self._dlg_transferencias = dlg
        dlg.Show()
        dlg.Raise()
        self._actualizar_estado()

    def _reconstruir_indice(self, event=None):
        if confirmar(self, _("Se buscará tu canal de Telegram Drive y se reconstruirá desde él la "
                             "lista de archivos. Esto reemplaza el índice local. ¿Continuar?"),
                     _("Reconstruir índice")) != wx.ID_YES:
            return
        speak(_("Buscando el canal y reconstruyendo el índice..."), interrupt=True)

        did = self.drive_id

        def _bg(ctx):
            # Las situaciones ESPERADAS (no hay canal, no hay índice en el canal) se devuelven como
            # aviso, no como excepción, para no ensuciar el log con un ERROR con traza.
            try:
                return {"ok": self.svc.reconstruir_indice(self.account_id, drive_id=did)}
            except ValueError as e:
                return {"aviso": str(e)}

        def _fin(res, err):
            if err:
                mostrar_info(self, str(err), _("Reconstruir índice"))
                return
            if res and res.get("aviso"):
                # Mensaje CLARO y modal (una notificación se puede perder): p. ej. cuando no hay
                # ningún canal para reconstruir.
                mostrar_info(self, res["aviso"], _("Reconstruir índice"))
                return
            datos = (res or {}).get("ok") or {}
            if datos.get("drive_id"):
                self.drive_id = datos["drive_id"]
                self._drive_nombre = datos.get("drive_name") or self._drive_nombre
            notificar(_("Índice reconstruido: {0} elementos.").format(datos.get("items", 0)))
            self._carpeta_actual = None
            self._historial = [None]
            self._hist_pos = 0
            self._refrescar()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _exportar_indice(self, event=None):
        speak(_("Exportando el índice al canal..."), interrupt=True)
        did = self.drive_id

        def _bg(ctx):
            return self.svc.exportar_indice(self.account_id, drive_id=did)

        def _fin(res, err):
            notificar(_("Índice exportado al canal.") if not err
                      else _("Error: {0}").format(err))
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _revisar_canal(self, event=None):
        """Revisa el canal frente al índice y ofrece borrar del canal lo que no cuadra
        (huérfanos) y quitar del índice los archivos rotos (con partes que faltan)."""
        speak(_("Revisando el canal, un momento..."), interrupt=True)
        did = self.drive_id

        def _bg(ctx):
            return self.svc.revisar_canal(self.account_id, drive_id=did)

        def _fin(res, err):
            if err:
                mostrar_info(self, str(err), _("Revisar el canal"))
                return
            orf = res.get("orfanos", [])
            rotos = res.get("items_rotos", [])
            resumen = _("El canal tiene {0} documentos; {1} coinciden con tu índice.\n\n"
                        "Documentos huérfanos (no corresponden a ningún archivo): {2}\n"
                        "Archivos con partes que faltan en el canal: {3}").format(
                            res.get("total_canal", 0), res.get("referenciados", 0),
                            len(orf), len(rotos))
            if not orf and not rotos:
                mostrar_info(self, resumen + "\n\n" + _("Todo está en orden."), _("Revisar el canal"))
                return
            acciones = []
            if orf and confirmar(
                    self, resumen + "\n\n" + _("¿Borrar del canal esos {0} documentos huérfanos? "
                                              "(no le corresponden a ningún archivo tuyo)").format(len(orf)),
                    _("Revisar el canal")) == wx.ID_YES:
                acciones.append(("orfanos", orf))
            if rotos and confirmar(
                    self, _("¿Quitar del índice esos {0} archivos rotos? Les faltan partes en el "
                            "canal, así que no se podrían descargar enteros.").format(len(rotos)),
                    _("Revisar el canal")) == wx.ID_YES:
                acciones.append(("rotos", rotos))
            if not acciones:
                return
            speak(_("Reparando..."), interrupt=True)

            def _bg2(ctx):
                n_o = n_r = 0
                for tipo, datos in acciones:
                    if tipo == "orfanos":
                        n_o = self.svc.limpiar_orfanos_canal(self.account_id, datos, drive_id=did)
                    else:
                        n_r = self.svc.quitar_items_rotos(self.account_id, datos)
                return (n_o, n_r)

            def _fin2(res2, err2):
                if err2:
                    notificar(_("Error al reparar: {0}").format(err2))
                else:
                    n_o, n_r = res2 or (0, 0)
                    notificar(_("Reparado: {0} huérfanos borrados del canal, {1} archivos rotos "
                                "quitados del índice.").format(n_o, n_r))
                self._refrescar()
            task_manager.start_task(_bg2, callback=_fin2, pass_context=True)
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _purgar_canal(self, event=None):
        """AVANZADO: lista TODO el canal y abre el diálogo de purga (borrado directo, sin
        papelera). Se avisa antes de entrar."""
        if confirmar(self, _("Vas a abrir la PURGA AVANZADA: lista todo lo que hay en el canal "
                             "para borrarlo directamente, SIN papelera. Es para quien sabe lo que "
                             "hace (limpiar índices json de sobra, archivos sueltos, partes "
                             "colgadas). ¿Continuar?"),
                     _("Purga avanzada del canal")) != wx.ID_YES:
            return
        speak(_("Leyendo todo el canal, puede tardar..."), interrupt=True)
        did = self.drive_id

        def _bg(ctx):
            return self.svc.listar_canal_detallado(self.account_id, drive_id=did)

        def _fin(docs, err):
            if err:
                mostrar_info(self, str(err), _("Purga avanzada del canal"))
                return
            if not docs:
                mostrar_info(self, _("El canal no tiene documentos."), _("Purga avanzada del canal"))
                return
            dlg = PurgarCanalDialog(self, self.svc, self.account_id, docs, drive_id=did)
            dlg.ShowModal()
            dlg.Destroy()
            self._refrescar()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _reintentar_eliminaciones(self, event=None):
        did = self.drive_id

        def _bg(ctx):
            return self.svc.reintentar_eliminaciones(self.account_id, drive_id=did)

        def _fin(n, err):
            notificar(_("{0} eliminaciones pendientes resueltas.").format(n or 0)
                      if not err else _("Error: {0}").format(err))
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _eliminar_drive(self, event=None):
        """Elimina POR COMPLETO la nube actual: borra el canal privado (con TODOS los archivos) y
        su índice local. Es IRREVERSIBLE, así que se avisa MUY claramente y se pide confirmar dos
        veces."""
        did = self.drive_id
        nom = getattr(self, "_drive_nombre", _("Telegram Drive"))
        c = self.repo.contar(self.account_id, drive_id=did)
        aviso = _(
            "Vas a ELIMINAR por completo la nube «{0}».\n\n"
            "Se borrará su canal privado de Telegram y con él TODOS sus archivos "
            "({1} archivos, {2} carpetas, {3}). Esta acción NO se puede deshacer y NO hay "
            "papelera que valga: se pierde todo.\n\n¿Seguro que quieres continuar?").format(
                nom, c["archivos"], c["carpetas"], self._tam(c["bytes"]))
        if confirmar(self, aviso, _("Eliminar nube")) != wx.ID_YES:
            return
        if confirmar(self, _("Última confirmación: se perderá TODO lo que tienes en «{0}». "
                             "¿Eliminar definitivamente?").format(nom),
                     _("Eliminar nube")) != wx.ID_YES:
            return
        speak(_("Eliminando nube «{0}»...").format(nom), interrupt=True)

        def _bg(ctx):
            return self.svc.eliminar_drive_completo(self.account_id, borrar_canal=True, drive_id=did)

        def _fin(res, err):
            if err:
                notificar(_("No se pudo eliminar la nube: {0}").format(err))
                self._refrescar()
            else:
                notificar(_("Nube «{0}» eliminada.").format(nom))
                restantes = self.repo.listar_nubes(self.account_id)
                if restantes:
                    self._activar_nube(restantes[0])
                else:
                    self.Close()
        task_manager.start_task(_bg, callback=_fin, pass_context=True)

    def _menu_contextual(self, event):
        it = self._sel()
        menu = wx.Menu()
        if self._modo == "trash":
            if it and it.es_carpeta:
                self._add(menu, _("Abrir"), lambda e=None: self._abrir())
            if it and it.es_archivo:
                self._add(menu, _("Abrir archivo (carpeta temporal)"), self._abrir_archivo)
                self._add(menu, _("Descargar"), self._descargar)
            self._add(menu, _("Restaurar"), self._restaurar)
            self._add(menu, _("Eliminar definitivamente"), self._eliminar_definitivo)
        else:
            if it and it.es_carpeta:
                self._add(menu, _("Abrir"), lambda e=None: self._abrir())
            if it and it.es_archivo:
                self._add(menu, _("Abrir archivo (carpeta temporal)"), self._abrir_archivo)
                self._add(menu, _("Descargar (Ctrl+D)"), self._descargar)
            self._add(menu, _("Cambiar el nombre..."), self._renombrar)
            self._add(menu, _("Cambiar la descripción..."), self._cambiar_descripcion)
            self._add(menu, _("Cortar"), self._cortar)
            self._add(menu, _("Copiar"), self._copiar)
            self._add(menu, _("Pegar"), self._pegar)
            self._add(menu, _("Enviar a la papelera (Supr)"), self._a_papelera)
            self._add(menu, _("Eliminar definitivamente (Mayús+Supr)"), self._eliminar_definitivo)
            self._add(menu, _("Propiedades"), self._propiedades)
        self.lista.PopupMenu(menu)
        menu.Destroy()

    @staticmethod
    def _tam(n):
        n = float(n or 0)
        for u in ("B", "KB", "MB", "GB", "TB"):
            if n < 1024 or u == "TB":
                return f"{int(n)} {u}" if u == "B" else f"{n:.1f} {u}"
            n /= 1024
        return ""


class _DriveDropTarget(wx.FileDropTarget):
    """Permite soltar archivos o carpetas desde el Explorador sobre la lista de Telegram Drive."""

    def __init__(self, frame):
        super().__init__()
        self._frame = frame

    def OnDropFiles(self, x, y, filenames):
        return bool(self._frame._subir_desde_rutas_sistema(filenames))
