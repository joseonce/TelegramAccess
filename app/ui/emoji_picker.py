# -*- coding: utf-8 -*-
"""Selector accesible de emojis/emoticonos para campos de redacción.

Se activa con Ctrl+Mayús+E (personalizable en el editor de atajos con la acción 'insertar_emoji')
o desde el menú de acciones de la conversación. Permite buscar por nombre o palabras clave en
español (sin importar tildes), filtrar por categoría, recordar los usados recientemente e
insertar el emoji elegido exactamente en la posición del cursor.
"""
import unicodedata
import wx

from app.core.config_manager import config
from app.core.speech import notificar, speak
from app.ui.accessible_controls import AccessibleListCtrl, AccessibleTextCtrl

try:
    _
except NameError:
    _ = lambda x: x


# Cada entrada: (emoji, categoria_clave, nombre_legible, palabras_clave_extra)
_CATALOGO_EMOJIS = [
    # Caras y emociones
    ("😀", "caras", "Cara sonriente", "sonrisa feliz alegre contento"),
    ("😁", "caras", "Cara radiante con ojos sonrientes", "sonrisa risa feliz dientes"),
    ("😂", "caras", "Cara llorando de risa", "risa carcajada gracia lol"),
    ("🤣", "caras", "Cara revolviéndose de la risa", "risa carcajada humor"),
    ("😊", "caras", "Cara sonriente con ojos alegres", "sonrisa amable rubor tierno"),
    ("😇", "caras", "Cara sonriente con aureola", "angel bueno inocente"),
    ("🙂", "caras", "Cara ligeramente sonriente", "sonrisa cordial"),
    ("😉", "caras", "Cara guiñando el ojo", "guino complicidad broma"),
    ("😌", "caras", "Cara de alivio", "paz calma tranquilo alivio"),
    ("😍", "caras", "Cara sonriente con ojos de corazón", "amor enamorado encanta"),
    ("🥰", "caras", "Cara sonriente con corazones", "carino amor tierno abrazo"),
    ("😘", "caras", "Cara mandando un beso", "beso amor carino"),
    ("😋", "caras", "Cara saboreando comida", "rico delicioso lengua"),
    ("😜", "caras", "Cara sacando la lengua y guiñando", "broma loco travieso"),
    ("🤪", "caras", "Cara chiflada", "loco divertido gracioso"),
    ("😎", "caras", "Cara sonriente con gafas de sol", "genial guay cool gafas"),
    ("🤩", "caras", "Cara con estrellas en los ojos", "wow genial estrella fascinado"),
    ("🥳", "caras", "Cara de fiesta", "fiesta cumpleanos celebracion gorro"),
    ("🤔", "caras", "Cara pensativa", "pensando duda reflexion hmm"),
    ("🤨", "caras", "Cara con ceja alzada", "sospecha incredulo duda"),
    ("😐", "caras", "Cara neutral", "serio sin expresion"),
    ("🙄", "caras", "Cara con ojos en blanco", "fastidio pereza ironia"),
    ("😴", "caras", "Cara durmiendo", "sueno dormir cansado zzz"),
    ("🤒", "caras", "Cara con termómetro", "enfermo fiebre malo"),
    ("🤕", "caras", "Cara con venda en la cabeza", "golpe herido dolor"),
    ("🤢", "caras", "Cara con náuseas", "asco vomito malo"),
    ("🥵", "caras", "Cara acalorada", "calor sudor verano"),
    ("🥶", "caras", "Cara helada", "frio hielo invierno"),
    ("😮", "caras", "Cara con la boca abierta", "sorpresa asombro oh"),
    ("😱", "caras", "Cara gritando de miedo", "miedo susto impacto wow"),
    ("😳", "caras", "Cara sonrojada", "verguenza sorpresa timido"),
    ("🥺", "caras", "Cara suplicante", "por favor tierno ojitos"),
    ("😢", "caras", "Cara llorando", "triste lagrima pena"),
    ("😭", "caras", "Cara llorando fuerte", "llanto mucha pena desconsolado"),
    ("😤", "caras", "Cara resoplando por la nariz", "enfado triunfo orgullo"),
    ("😠", "caras", "Cara enfadada", "enfado molesto rabia"),
    ("😡", "caras", "Cara muy enfadada", "furioso ira enojo"),
    ("🤯", "caras", "Cabeza explotando", "alucinante mente sorprendido"),
    ("🤗", "caras", "Cara dando un abrazo", "abrazo carino acogedor"),
    ("🤫", "caras", "Cara pidiendo silencio", "silencio secreto shh"),
    ("🤭", "caras", "Cara con la mano sobre la boca", "ups risa discreta"),
    ("🫡", "caras", "Cara haciendo saludo militar", "saludo respeto recibido"),

    # Gestos y manos
    ("👍", "gestos", "Pulgar hacia arriba", "ok bien de acuerdo me gusta"),
    ("👎", "gestos", "Pulgar hacia abajo", "mal no me gusta desacuerdo"),
    ("👌", "gestos", "Mano haciendo señal de perfecto", "ok perfecto genial"),
    ("✌️", "gestos", "Mano haciendo señal de victoria", "paz victoria dos"),
    ("🤞", "gestos", "Dedos cruzados", "suerte ojala deseo"),
    ("🤝", "gestos", "Apretón de manos", "acuerdo trato saludo"),
    ("👏", "gestos", "Manos aplaudiendo", "aplauso bravo enhorabuena felicidades"),
    ("🙌", "gestos", "Manos levantadas celebrando", "hurra celebracion alegria"),
    ("🙏", "gestos", "Manos juntas", "gracias por favor rezo ruego"),
    ("👋", "gestos", "Mano saludando", "hola adios saludo"),
    ("💪", "gestos", "Brazo haciendo fuerza", "fuerza animo gimnasio poder"),
    ("👉", "gestos", "Dedo señalando a la derecha", "mirar aqui flecha"),
    ("👈", "gestos", "Dedo señalando a la izquierda", "atras flecha"),
    ("☝️", "gestos", "Dedo índice hacia arriba", "atencion idea uno"),
    ("🫶", "gestos", "Manos formando un corazón", "amor carino abrazo"),

    # Corazones y amor
    ("❤️", "corazones", "Corazón rojo", "amor querer corazon rojo"),
    ("🧡", "corazones", "Corazón naranja", "amor amistad"),
    ("💛", "corazones", "Corazón amarillo", "amor amistad oro"),
    ("💚", "corazones", "Corazón verde", "amor esperanza naturaleza"),
    ("💙", "corazones", "Corazón azul", "amor confianza cielo"),
    ("💜", "corazones", "Corazón morado", "amor violeta"),
    ("🖤", "corazones", "Corazón negro", "oscuro humor"),
    ("🤍", "corazones", "Corazón blanco", "paz pureza"),
    ("💔", "corazones", "Corazón roto", "pena desamor tristeza"),
    ("💖", "corazones", "Corazón brillante", "brillo ilusion amor"),
    ("💘", "corazones", "Corazón con flecha", "enamorado cupido"),
    ("💋", "corazones", "Marca de beso", "beso labios"),

    # Celebración, objetos y trabajo
    ("🎉", "objetos", "Cañón de confeti", "fiesta celebracion felicidades cumpleanos"),
    ("🎊", "objetos", "Bola de confeti", "fiesta celebrar"),
    ("🎂", "objetos", "Tarta de cumpleaños", "cumpleanos pastel tarta velas"),
    ("🎁", "objetos", "Regalo envuelto", "regalo sorpresa cumpleanos"),
    ("🏆", "objetos", "Trofeo", "premio ganador campeon exito"),
    ("🥇", "objetos", "Medalla de oro", "primero ganador"),
    ("🔥", "objetos", "Fuego", "genial intenso trending calor"),
    ("⭐", "objetos", "Estrella", "favorito destacado genial"),
    ("🌟", "objetos", "Estrella brillante", "brillo magia especial"),
    ("✨", "objetos", "Destellos", "magia limpio nuevo especial"),
    ("⚡", "objetos", "Rayo", "rapido energia electricidad"),
    ("💡", "objetos", "Bombilla", "idea ocurrencia luz pensar"),
    ("📌", "objetos", "Chincheta", "fijar nota recordar importante"),
    ("📝", "objetos", "Bloc de notas y lápiz", "escribir nota apunte lista"),
    ("📅", "objetos", "Calendario", "fecha cita agenda dia"),
    ("⏰", "objetos", "Despertador", "hora tiempo alarma prisa"),
    ("🎵", "objetos", "Nota musical", "musica cancion audio"),
    ("🎧", "objetos", "Auriculares", "musica escuchar podcast audio"),
    ("🎤", "objetos", "Micrófono", "voz grabar cantar podcast"),
    ("📷", "objetos", "Cámara de fotos", "foto imagen captura"),
    ("💻", "objetos", "Ordenador portátil", "pc trabajo codigo tecnologia"),
    ("📱", "objetos", "Teléfono móvil", "movil celular llamar"),

    # Símbolos y señales
    ("✅", "simbolos", "Marca de verificación verde", "hecho si correcto confirmado ok"),
    ("❌", "simbolos", "Cruz roja", "no error cancelar mal prohibido"),
    ("⚠️", "simbolos", "Señal de advertencia", "cuidado alerta aviso peligro"),
    ("❗", "simbolos", "Signo de exclamación rojo", "importante atencion alerta"),
    ("❓", "simbolos", "Signo de interrogación rojo", "pregunta duda ayuda"),
    ("💯", "simbolos", "Cien puntos", "perfecto total cien acuerdo"),
    ("🔴", "simbolos", "Círculo rojo", "rojo directo grabando parar"),
    ("🟢", "simbolos", "Círculo verde", "verde conectado libre activo"),
    ("🔵", "simbolos", "Círculo azul", "azul punto"),

    # Naturaleza y animales
    ("☀️", "naturaleza", "Sol", "dia buen tiempo calor verano"),
    ("🌙", "naturaleza", "Luna creciente", "noche buenas noches dormir"),
    ("🌈", "naturaleza", "Arcoíris", "colores esperanza"),
    ("🌧️", "naturaleza", "Nube con lluvia", "lluvia tiempo mal"),
    ("❄️", "naturaleza", "Copo de nieve", "frio invierno navidad"),
    ("🌸", "naturaleza", "Flor de cerezo", "primavera flor bonito"),
    ("🌹", "naturaleza", "Rosa", "flor amor detalle"),
    ("🐶", "naturaleza", "Cara de perro", "perro mascota guau"),
    ("🐱", "naturaleza", "Cara de gato", "gato mascota miau"),

    # Comida y bebida
    ("☕", "comida", "Taza de café caliente", "cafe desayuno te descanso"),
    ("🍺", "comida", "Jarra de cerveza", "cerveza quedar bar brindis"),
    ("🍷", "comida", "Copa de vino", "vino cena brindis"),
    ("🥂", "comida", "Copas brindando", "brindis celebracion fin de ano"),
    ("🍕", "comida", "Porción de pizza", "pizza cena comida"),
    ("🍔", "comida", "Hamburguesa", "comida cena rapida"),
]

_MAPA_CATEGORIAS = [
    ("todas", _("Todas")),
    ("recientes", _("Recientes")),
    ("caras", _("Caras y emociones")),
    ("gestos", _("Gestos y manos")),
    ("corazones", _("Corazones y amor")),
    ("objetos", _("Objetos y celebración")),
    ("simbolos", _("Símbolos y señales")),
    ("naturaleza", _("Naturaleza y animales")),
    ("comida", _("Comida y bebida")),
]

_POR_EMOJI = {e: (cat, nom, kw) for e, cat, nom, kw in _CATALOGO_EMOJIS}


def _normalizar_busqueda(texto: str) -> str:
    txt = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(ch for ch in txt if unicodedata.category(ch) != "Mn")


def _emojis_recientes() -> list:
    raw = config.get("general", "recent_emojis", []) or []
    return [str(x) for x in raw if str(x) in _POR_EMOJI]


def _registrar_emoji_reciente(emoji: str):
    rec = [e for e in _emojis_recientes() if e != emoji]
    rec.insert(0, emoji)
    config.set("general", "recent_emojis", rec[:20])


class EmojiPickerDialog(wx.Dialog):
    """Diálogo accesible con buscador y categorías para elegir e insertar un emoji."""

    def __init__(self, parent):
        super().__init__(
            parent,
            title=_("Insertar emoji"),
            size=(560, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Selector de emojis"),
        )
        self.selected_emoji = ""
        self.selected_name = ""
        self._filtrados = []

        s = wx.BoxSizer(wx.VERTICAL)

        fila_filtros = wx.BoxSizer(wx.HORIZONTAL)
        fila_filtros.Add(wx.StaticText(self, label=_("&Buscar:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.txt_buscar = AccessibleTextCtrl(
            self,
            name=_("Buscar emoji por nombre"),
            ayuda_texto=_("Escribe palabras en español como sonrisa, corazón, aplauso o fuego para filtrar los emojis. Pulsa Flecha abajo para pasar a la lista."),
        )
        self.txt_buscar.Bind(wx.EVT_TEXT, lambda e: self._refrescar())
        self.txt_buscar.Bind(wx.EVT_KEY_DOWN, self._on_buscar_key)
        fila_filtros.Add(self.txt_buscar, 1, wx.EXPAND | wx.RIGHT, 10)

        fila_filtros.Add(wx.StaticText(self, label=_("Ca&tegoría:")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.choice_cat = wx.Choice(
            self,
            choices=[etq for _k, etq in _MAPA_CATEGORIAS],
            name=_("Categoría de emojis"),
        )
        self.choice_cat.SetSelection(0)
        self.choice_cat.Bind(wx.EVT_CHOICE, lambda e: self._refrescar())
        fila_filtros.Add(self.choice_cat, 0, wx.ALIGN_CENTER_VERTICAL)
        s.Add(fila_filtros, 0, wx.EXPAND | wx.ALL, 8)

        self.lista = AccessibleListCtrl(
            self,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.BORDER_SUNKEN,
            name=_("Lista de emojis"),
            ayuda_texto=_("Muestra los emojis disponibles. Pulsa Intro para insertar el seleccionado en el mensaje."),
        )
        self.lista.InsertColumn(0, _("Emoji"), width=70)
        self.lista.InsertColumn(1, _("Descripción"), width=420)
        self.lista.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self._aceptar())
        s.Add(self.lista, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        fin = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_insertar = wx.Button(self, wx.ID_OK, _("&Insertar"), name=_("Insertar emoji seleccionado"))
        self.btn_insertar.SetDefault()
        self.btn_insertar.Bind(wx.EVT_BUTTON, lambda e: self._aceptar())
        fin.Add(self.btn_insertar, 0, wx.ALL, 6)

        btn_cancelar = wx.Button(self, wx.ID_CANCEL, _("&Cancelar"))
        fin.Add(btn_cancelar, 0, wx.ALL, 6)
        s.Add(fin, 0, wx.ALIGN_RIGHT | wx.RIGHT | wx.BOTTOM, 4)

        self.SetSizer(s)
        self.SetEscapeId(wx.ID_CANCEL)
        self._refrescar()
        self.CenterOnParent()
        self.txt_buscar.SetFocus()

    def _on_buscar_key(self, event):
        code = event.GetKeyCode()
        if code == wx.WXK_DOWN and self.lista.GetItemCount() > 0:
            self.lista.SetFocus()
            if self.lista.GetFocusedItem() == -1:
                self.lista.Focus(0)
                self.lista.Select(0)
            return
        if code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) and event.GetModifiers() == wx.MOD_NONE:
            if self.lista.GetItemCount() > 0:
                self._aceptar()
                return
        event.Skip()

    def _refrescar(self):
        cat_idx = self.choice_cat.GetSelection()
        cat_clave = _MAPA_CATEGORIAS[cat_idx][0] if 0 <= cat_idx < len(_MAPA_CATEGORIAS) else "todas"
        q = _normalizar_busqueda(self.txt_buscar.GetValue().strip())

        if cat_clave == "recientes":
            base = [(e, *_POR_EMOJI[e]) for e in _emojis_recientes()]
        elif cat_clave == "todas":
            rec_set = _emojis_recientes()
            rec_items = [(e, *_POR_EMOJI[e]) for e in rec_set]
            rec_map = set(rec_set)
            base = rec_items + [it for it in _CATALOGO_EMOJIS if it[0] not in rec_map]
        else:
            base = [it for it in _CATALOGO_EMOJIS if it[1] == cat_clave]

        if q:
            terminos = [t for t in q.split() if t]
            filtrados = []
            for e, cat, nom, kw in base:
                blob = _normalizar_busqueda(f"{e} {nom} {kw}")
                if all(t in blob for t in terminos):
                    filtrados.append((e, nom))
        else:
            filtrados = [(e, nom) for e, _cat, nom, _kw in base]

        self._filtrados = filtrados
        self.lista.DeleteAllItems()
        self.lista.limpiar_lecturas()
        for i, (em, nom) in enumerate(filtrados):
            nom_tr = _(nom)
            self.lista.InsertItem(i, em)
            self.lista.SetItem(i, 1, nom_tr)
            self.lista.establecer_lectura(i, f"{em}, {nom_tr}")
        if filtrados:
            self.lista.Focus(0)
            self.lista.Select(0)
        self.btn_insertar.Enable(bool(filtrados))

    def _aceptar(self):
        idx = self.lista.GetFocusedItem()
        if idx == -1 and self._filtrados:
            idx = 0
        if not (0 <= idx < len(self._filtrados)):
            speak(_("No hay ningún emoji que coincida con la búsqueda."), interrupt=True)
            return
        em, nom = self._filtrados[idx]
        self.selected_emoji = em
        self.selected_name = _(nom)
        _registrar_emoji_reciente(em)
        self.EndModal(wx.ID_OK)


def abrir_selector_emoji(text_ctrl):
    """Abre el selector de emojis y pega el elegido en la posición actual del cursor."""
    if text_ctrl is None or not bool(text_ctrl):
        return
    parent = text_ctrl.GetTopLevelParent()
    dlg = EmojiPickerDialog(parent)
    try:
        if dlg.ShowModal() == wx.ID_OK and dlg.selected_emoji:
            emoji = dlg.selected_emoji
            nom = dlg.selected_name
            ini, fin = text_ctrl.GetSelection()
            if ini != fin:
                text_ctrl.Replace(ini, fin, emoji)
            else:
                text_ctrl.WriteText(emoji)
            text_ctrl.SetFocus()
            notificar(_("Emoji insertado: {0}").format(nom or emoji))
    finally:
        dlg.Destroy()


def instalar_selector_emoji(text_ctrl):
    """Activa Ctrl+Mayús+E (o el atajo configurado en 'insertar_emoji') sobre un campo de texto."""
    if text_ctrl is None or getattr(text_ctrl, "_emoji_picker_instalado", False):
        return
    text_ctrl._emoji_picker_instalado = True

    hook_previo = getattr(text_ctrl, "_char_hook_handler", None)

    def _on_char_hook(event):
        try:
            from app.ui.shortcut_manager import shortcut_manager
            if hasattr(shortcut_manager, "evento_coincide"):
                if shortcut_manager.evento_coincide("insertar_emoji", event):
                    abrir_selector_emoji(text_ctrl)
                    return
            elif event.GetKeyCode() in (ord('E'), ord('e')) and event.GetModifiers() == (wx.MOD_CONTROL | wx.MOD_SHIFT):
                abrir_selector_emoji(text_ctrl)
                return
        except Exception:
            if event.GetKeyCode() in (ord('E'), ord('e')) and event.GetModifiers() == (wx.MOD_CONTROL | wx.MOD_SHIFT):
                abrir_selector_emoji(text_ctrl)
                return
        if hook_previo:
            hook_previo(event)
        else:
            event.Skip()

    text_ctrl._char_hook_handler = _on_char_hook
    text_ctrl.Bind(wx.EVT_CHAR_HOOK, _on_char_hook)
