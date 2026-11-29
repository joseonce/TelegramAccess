# -*- coding: utf-8 -*-
"""Diálogos accesibles para llamadas de voz y videollamadas de Telegram.

Incluye:
- TelegramCallDialog: ventana de llamada activa con temporizador, silencio, cámara y colgar.
- TelegramIncomingCallDialog: aviso de llamada entrante con timbrado y opciones de respuesta.
- TelegramDispositivosLlamadaDialog: selector de micrófono y cámara.
"""
import app.core.i18n
import wx
import os
import logging
import threading
from typing import Optional

from app.core.speech import speak, notificar
from app.core.event_bus import event_bus
from app.core.task_manager import task_manager
from app.core.config_manager import config
from app.services.telegram.telegram_service import telegram_service

log = logging.getLogger(__name__)


class VideoPanel(wx.Panel):
    """Panel accesible para mostrar el vídeo entrante del interlocutor en tiempo real."""

    def __init__(self, parent, size=(480, 270)):
        super().__init__(parent, size=size, name=_("Visor de vídeo del interlocutor"))
        self.SetBackgroundColour(wx.Colour(0, 0, 0))
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self._bmp: Optional[wx.Bitmap] = None
        self._pending_paint = False

        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_ERASE_BACKGROUND, lambda evt: None)

    def actualizar_frame(self, raw_bytes: bytes, width: int, height: int):
        """Convierte el frame I420 YUV420p en RGB y actualiza el mapa de bits en el hilo de UI."""
        try:
            import numpy as np
            y_size = width * height
            uv_size = (width // 2) * (height // 2)
            if len(raw_bytes) < y_size + 2 * uv_size:
                return

            y = np.frombuffer(raw_bytes, dtype=np.uint8, count=y_size, offset=0).reshape((height, width)).astype(np.int32)
            u = np.frombuffer(raw_bytes, dtype=np.uint8, count=uv_size, offset=y_size).reshape((height // 2, width // 2))
            v = np.frombuffer(raw_bytes, dtype=np.uint8, count=uv_size, offset=y_size + uv_size).reshape((height // 2, width // 2))

            u_up = np.repeat(np.repeat(u, 2, axis=0), 2, axis=1).astype(np.int32) - 128
            v_up = np.repeat(np.repeat(v, 2, axis=0), 2, axis=1).astype(np.int32) - 128

            if u_up.shape[0] != height:
                u_up = u_up[:height, :]
                v_up = v_up[:height, :]
            if u_up.shape[1] != width:
                u_up = u_up[:, :width]
                v_up = v_up[:, :width]

            # Conversión fija entera BT.601
            r = np.clip(y + ((359 * v_up) >> 8), 0, 255).astype(np.uint8)
            g = np.clip(y - ((88 * u_up + 183 * v_up) >> 8), 0, 255).astype(np.uint8)
            b = np.clip(y + ((454 * u_up) >> 8), 0, 255).astype(np.uint8)

            rgb = np.dstack((r, g, b))
            bmp = wx.Bitmap.FromBuffer(width, height, rgb.tobytes())
            if bmp.IsOk():
                self._bmp = bmp
                self.Refresh(False)
        except Exception as e:
            log.debug(f"Error procesando frame de vídeo: {e}")

    def _on_paint(self, event):
        dc = wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(wx.Colour(0, 0, 0)))
        dc.Clear()

        if self._bmp and self._bmp.IsOk():
            client_w, client_h = self.GetClientSize()
            bmp_w = self._bmp.GetWidth()
            bmp_h = self._bmp.GetHeight()

            if bmp_w > 0 and bmp_h > 0 and client_w > 0 and client_h > 0:
                scale = min(client_w / bmp_w, client_h / bmp_h)
                dest_w = max(1, int(bmp_w * scale))
                dest_h = max(1, int(bmp_h * scale))
                dest_x = (client_w - dest_w) // 2
                dest_y = (client_h - dest_h) // 2

                if dest_w == bmp_w and dest_h == bmp_h:
                    dc.DrawBitmap(self._bmp, dest_x, dest_y, False)
                else:
                    img = self._bmp.ConvertToImage()
                    scaled_img = img.Rescale(dest_w, dest_h, wx.IMAGE_QUALITY_FAST)
                    dc.DrawBitmap(wx.Bitmap(scaled_img), dest_x, dest_y, False)
        else:
            dc.SetTextForeground(wx.Colour(160, 160, 160))
            txt = _("Esperando señal de vídeo del interlocutor...")
            w, h = dc.GetTextExtent(txt)
            cw, ch = self.GetClientSize()
            dc.DrawText(txt, max(0, (cw - w) // 2), max(0, (ch - h) // 2))


class TelegramDispositivosLlamadaDialog(wx.Dialog):
    """Diálogo accesible para seleccionar el micrófono, altavoces y la cámara activa."""

    def __init__(self, parent, mic_idx: Optional[int] = None, cam_idx: Optional[int] = None,
                 speaker_idx: Optional[int] = None):
        super().__init__(
            parent,
            title=_("Configuración de dispositivos de llamada"),
            size=(520, 320),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=_("Configuración de dispositivos de audio y vídeo")
        )
        self.CentreOnParent()

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        # 1. Microfono de entrada
        lbl_mic = wx.StaticText(panel, label=_("&Micrófono de entrada:"))
        vbox.Add(lbl_mic, 0, wx.ALL, 6)

        self.mics = telegram_service.obtener_dispositivos_audio()
        opciones_mic = [m["title"] for m in self.mics] or [_("Predeterminado del sistema")]
        self.cb_mic = wx.Choice(panel, choices=opciones_mic, name=_("Seleccionar micrófono"))
        if mic_idx is None:
            conf_m = config.get("calls", "microphone_idx", None)
            if conf_m is not None and 0 <= int(conf_m) < len(opciones_mic):
                mic_idx = int(conf_m)
            else:
                focus_idx = next((i for i, m in enumerate(self.mics) if "focusrite" in m["title"].lower()), 0)
                mic_idx = focus_idx
        if self.mics and mic_idx is not None and 0 <= mic_idx < len(self.mics):
            self.cb_mic.SetSelection(mic_idx)
        else:
            self.cb_mic.SetSelection(0)
        vbox.Add(self.cb_mic, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # 2. Altavoces / Auriculares de salida
        lbl_spk = wx.StaticText(panel, label=_("&Altavoces / Auriculares de salida:"))
        vbox.Add(lbl_spk, 0, wx.ALL, 6)

        self.speakers = telegram_service.obtener_dispositivos_altavoces()
        opciones_spk = [s["title"] for s in self.speakers] or [_("Predeterminado del sistema")]
        self.cb_spk = wx.Choice(panel, choices=opciones_spk, name=_("Seleccionar altavoces o auriculares"))
        if speaker_idx is None:
            conf_s = config.get("calls", "speaker_idx", None)
            if conf_s is not None and 0 <= int(conf_s) < len(opciones_spk):
                speaker_idx = int(conf_s)
            else:
                focus_spk = next((i for i, s in enumerate(self.speakers) if "focusrite" in s["title"].lower()), 0)
                speaker_idx = focus_spk
        if self.speakers and speaker_idx is not None and 0 <= speaker_idx < len(self.speakers):
            self.cb_spk.SetSelection(speaker_idx)
        else:
            self.cb_spk.SetSelection(0)
        vbox.Add(self.cb_spk, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # 3. Camara de video
        lbl_cam = wx.StaticText(panel, label=_("&Cámara de vídeo:"))
        vbox.Add(lbl_cam, 0, wx.ALL, 6)

        self.cams = telegram_service.obtener_dispositivos_camara()
        opciones_cam = [c["title"] for c in self.cams] or [_("Sin cámara detectada")]
        self.cb_cam = wx.Choice(panel, choices=opciones_cam, name=_("Seleccionar cámara"))
        if cam_idx is None:
            conf_c = config.get("calls", "camera_idx", None)
            if conf_c is not None and 0 <= int(conf_c) < len(opciones_cam):
                cam_idx = int(conf_c)
            else:
                cam_idx = 0
        if self.cams and cam_idx is not None and 0 <= cam_idx < len(self.cams):
            self.cb_cam.SetSelection(cam_idx)
        else:
            self.cb_cam.SetSelection(0)
        vbox.Add(self.cb_cam, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # Botones
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
        btn_ok = wx.Button(panel, wx.ID_OK, _("&Aceptar"))
        btn_cancel = wx.Button(panel, wx.ID_CANCEL, _("&Cancelar"))
        btn_ok.SetDefault()
        btn_sizer.Add(btn_ok, 0, wx.ALL, 6)
        btn_sizer.Add(btn_cancel, 0, wx.ALL, 6)
        vbox.Add(btn_sizer, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        panel.SetSizer(vbox)
        vbox.Fit(self)

    def get_selected_indices(self):
        m_sel = self.cb_mic.GetSelection()
        s_sel = self.cb_spk.GetSelection()
        c_sel = self.cb_cam.GetSelection()
        m_idx = m_sel if (self.mics and 0 <= m_sel < len(self.mics)) else 0
        s_idx = s_sel if (self.speakers and 0 <= s_sel < len(self.speakers)) else 0
        c_idx = c_sel if (self.cams and 0 <= c_sel < len(self.cams)) else 0
        try:
            config.set("calls", "microphone_idx", m_idx)
            config.set("calls", "speaker_idx", s_idx)
            config.set("calls", "camera_idx", c_idx)
            config.save()
        except Exception as e:
            log.warning(f"Error guardando dispositivos en config: {e}")
        return m_idx, c_idx, s_idx


class TelegramCallDialog(wx.Dialog):
    """Ventana accesible para gestionar una llamada de voz o videollamada activa."""

    def __init__(self, parent, account_id: int, chat_id: int, peer_name: str,
                 con_video: bool = False, es_entrante: bool = False):
        tipo_str = _("Videollamada") if con_video else _("Llamada")
        dialog_size = (680, 560) if con_video else (640, 420)
        super().__init__(
            parent,
            title=f"{tipo_str}: {peer_name}",
            size=dialog_size,
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            name=f"{tipo_str} con {peer_name}"
        )
        self.CentreOnParent()

        self.account_id = account_id
        self.chat_id = chat_id
        self.peer_name = peer_name
        self.con_video = con_video
        self.es_entrante = es_entrante

        conf_m = config.get("calls", "microphone_idx", None)
        conf_s = config.get("calls", "speaker_idx", None)
        conf_c = config.get("calls", "camera_idx", None)
        self.mic_idx: Optional[int] = int(conf_m) if conf_m is not None else None
        self.speaker_idx: Optional[int] = int(conf_s) if conf_s is not None else None
        self.cam_idx: Optional[int] = int(conf_c) if conf_c is not None else None

        if self.mic_idx is None:
            mics = telegram_service.obtener_dispositivos_audio()
            if mics:
                f_idx = next((i for i, m in enumerate(mics) if "focusrite" in m.get("title", "").lower()), None)
                if f_idx is not None:
                    self.mic_idx = f_idx

        if self.speaker_idx is None:
            spks = telegram_service.obtener_dispositivos_altavoces()
            if spks:
                f_s_idx = next((i for i, s in enumerate(spks) if "focusrite" in s.get("title", "").lower()), None)
                if f_s_idx is not None:
                    self.speaker_idx = f_s_idx

        self.silenciado = False
        self.grabando = False
        self.ruta_grabacion = None
        self.duracion_segundos = 0
        self._conectado = False
        self._colgado = False
        self._recibiendo_video = False

        self._frame_lock = threading.Lock()
        self._ultimo_frame = None
        self._frame_en_cola = False

        self._crear_ui()
        self._iniciar_temporizador()

        # Suscribir eventos
        event_bus.subscribe("telegram_call_ended", self._on_call_ended_event)
        event_bus.subscribe("telegram_call_frame", self._on_call_frame_event)

        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)

        # Iniciar llamada o responder en segundo plano
        self._conectar_en_segundo_plano()

    def _crear_ui(self):
        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        # Título / Interlocutor
        txt_tipo = _("Videollamada con {0}") if self.con_video else _("Llamada de voz con {0}")
        self.lbl_titulo = wx.StaticText(panel, label=txt_tipo.format(self.peer_name))
        font_titulo = self.lbl_titulo.GetFont()
        font_titulo.SetPointSize(font_titulo.GetPointSize() + 2)
        font_titulo.SetWeight(wx.FONTWEIGHT_BOLD)
        self.lbl_titulo.SetFont(font_titulo)
        vbox.Add(self.lbl_titulo, 0, wx.ALL, 8)

        # Estado de la conexión
        self.lbl_estado = wx.StaticText(panel, label=_("Conectando llamada..."), name=_("Estado de la llamada"))
        vbox.Add(self.lbl_estado, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # Duración
        self.lbl_duracion = wx.StaticText(panel, label=_("Duración: 00:00"), name=_("Duración de la llamada"))
        font_dur = self.lbl_duracion.GetFont()
        font_dur.SetWeight(wx.FONTWEIGHT_BOLD)
        self.lbl_duracion.SetFont(font_dur)
        vbox.Add(self.lbl_duracion, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # Dispositivos activos
        self.lbl_dispositivos = wx.StaticText(
            panel,
            label=_("Micrófono: Iniciando... | Altavoces: Iniciando... | Vídeo: {0}").format(_("Activado") if self.con_video else _("Desactivado")),
            name=_("Dispositivos en uso")
        )
        vbox.Add(self.lbl_dispositivos, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        # Visor de vídeo del interlocutor
        self.video_panel = VideoPanel(panel, size=(480, 270))
        if not self.con_video:
            self.video_panel.Hide()
        vbox.Add(self.video_panel, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Barra de botones de control
        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        # Botón Silenciar / Reactivar micro (Alt+S)
        self.btn_mute = wx.Button(panel, label=_("&Silenciar micrófono (Alt+S)"), name=_("Silenciar micrófono"))
        self.btn_mute.Bind(wx.EVT_BUTTON, self._on_toggle_mute)
        self.btn_mute.Disable()
        btn_sizer.Add(self.btn_mute, 0, wx.ALL, 4)

        # Botón Alternar cámara (Alt+C)
        lbl_cam_btn = _("&Apagar cámara (Alt+C)") if self.con_video else _("&Encender cámara (Alt+C)")
        self.btn_cam = wx.Button(panel, label=lbl_cam_btn, name=_("Alternar cámara de vídeo"))
        self.btn_cam.Bind(wx.EVT_BUTTON, self._on_toggle_cam)
        self.btn_cam.Disable()
        btn_sizer.Add(self.btn_cam, 0, wx.ALL, 4)

        # Botón Grabar llamada (Alt+G)
        self.btn_grabar = wx.Button(panel, label=_("&Grabar llamada (Alt+G)"), name=_("Grabar conversación de la llamada"))
        self.btn_grabar.Bind(wx.EVT_BUTTON, self._on_toggle_grabar)
        self.btn_grabar.Disable()
        btn_sizer.Add(self.btn_grabar, 0, wx.ALL, 4)

        # Botón Carpeta de grabaciones
        self.btn_carpeta = wx.Button(panel, label=_("&Grabaciones..."), name=_("Abrir carpeta de grabaciones"))
        self.btn_carpeta.Bind(wx.EVT_BUTTON, self._on_abrir_carpeta_grabaciones)
        btn_sizer.Add(self.btn_carpeta, 0, wx.ALL, 4)

        # Botón Seleccionar dispositivos (Alt+D)
        self.btn_dispositivos = wx.Button(panel, label=_("&Dispositivos... (Alt+D)"), name=_("Configurar dispositivos"))
        self.btn_dispositivos.Bind(wx.EVT_BUTTON, self._on_config_dispositivos)
        btn_sizer.Add(self.btn_dispositivos, 0, wx.ALL, 4)

        # Botón Colgar (Alt+X / Escape)
        self.btn_colgar = wx.Button(panel, label=_("&Colgar llamada (Escape)"), name=_("Colgar y finalizar llamada"))
        self.btn_colgar.Bind(wx.EVT_BUTTON, self._on_colgar)
        self.btn_colgar.SetDefault()
        btn_sizer.Add(self.btn_colgar, 0, wx.ALL, 4)

        vbox.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 8)

        panel.SetSizer(vbox)
        self.vbox = vbox

    def _iniciar_temporizador(self):
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_timer, self.timer)

    def _on_timer(self, event):
        if not self._conectado:
            return
        self.duracion_segundos += 1
        mins = self.duracion_segundos // 60
        segs = self.duracion_segundos % 60
        self.lbl_duracion.SetLabel(_("Duración: {0:02d}:{1:02d}").format(mins, segs))

    def _conectar_en_segundo_plano(self):
        speak(_("Conectando llamada..."), interrupt=True)

        def _bg(ctx):
            if self.es_entrante:
                return telegram_service.responder_llamada(
                    self.account_id, self.chat_id, con_video=self.con_video,
                    mic_idx=self.mic_idx, cam_idx=self.cam_idx, speaker_idx=self.speaker_idx
                )
            else:
                return telegram_service.iniciar_llamada(
                    self.account_id, self.chat_id, con_video=self.con_video,
                    mic_idx=self.mic_idx, cam_idx=self.cam_idx, speaker_idx=self.speaker_idx
                )

        def _finish(res, err):
            if self._colgado:
                return
            if err:
                log.error(f"Error conectando llamada: {err}")
                self.lbl_estado.SetLabel(_("Error al conectar: {0}").format(err))
                speak(_("No se pudo conectar la llamada: {0}").format(err), interrupt=True)
                notificar(_("Error al conectar llamada: {0}").format(err))
                self.btn_colgar.SetLabel(_("&Cerrar"))
                return

            self._conectado = True
            self.timer.Start(1000)
            self.btn_mute.Enable()
            self.btn_cam.Enable()
            self.btn_grabar.Enable()

            self.lbl_estado.SetLabel(_("En llamada"))
            mic_nombre = res.get("mic", _("Predeterminado")) if isinstance(res, dict) else _("Predeterminado")
            spk_nombre = res.get("speaker", _("Predeterminado")) if isinstance(res, dict) else _("Predeterminado")
            cam_str = _("Activada") if self.con_video else _("Desactivada")
            self.lbl_dispositivos.SetLabel(_("Micrófono: {0} | Altavoces: {1} | Vídeo: {2}").format(mic_nombre, spk_nombre, cam_str))

            speak(_("Llamada conectada. Duración iniciada."), interrupt=True)
            self.btn_mute.SetFocus()

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_call_frame_event(self, account_id: int, chat_id: int, raw_bytes: bytes, width: int, height: int, **kwargs):
        """Manejador del bus para frames de vídeo WebRTC recibidos del interlocutor."""
        if account_id == self.account_id and chat_id == self.chat_id:
            if not self._recibiendo_video:
                self._recibiendo_video = True
                def _activar_panel():
                    if hasattr(self, "video_panel") and not self.video_panel.IsShown():
                        self.video_panel.Show()
                        self.vbox.Layout()
                        self.Layout()
                    speak(_("Señal de vídeo del interlocutor recibida."), interrupt=False)
                wx.CallAfter(_activar_panel)

            with self._frame_lock:
                self._ultimo_frame = (raw_bytes, width, height)
                if not self._frame_en_cola:
                    self._frame_en_cola = True
                    wx.CallAfter(self._procesar_siguiente_frame)

    def _procesar_siguiente_frame(self):
        """Pinta el frame más reciente evitando saturación de la cola de eventos GUI."""
        frame_info = None
        with self._frame_lock:
            self._frame_en_cola = False
            frame_info = self._ultimo_frame
        if frame_info and hasattr(self, "video_panel") and self.video_panel.IsShown():
            raw_bytes, w, h = frame_info
            self.video_panel.actualizar_frame(raw_bytes, w, h)

    def _on_toggle_mute(self, event):
        if not self._conectado:
            return
        nuevo_silencio = not self.silenciado

        def _bg(ctx):
            return telegram_service.silenciar_microfono(self.account_id, self.chat_id, silenciar=nuevo_silencio)

        def _finish(res, err):
            if err:
                notificar(_("Error al silenciar micrófono: {0}").format(err))
                return
            self.silenciado = nuevo_silencio
            if self.silenciado:
                self.btn_mute.SetLabel(_("&Reactivar micrófono (Alt+S)"))
                self.lbl_estado.SetLabel(_("En llamada (Micrófono silenciado)"))
                speak(_("Micrófono silenciado."), interrupt=True)
            else:
                self.btn_mute.SetLabel(_("&Silenciar micrófono (Alt+S)"))
                self.lbl_estado.SetLabel(_("En llamada"))
                speak(_("Micrófono activado."), interrupt=True)

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_toggle_cam(self, event):
        if not self._conectado:
            return
        nueva_cam = not self.con_video

        def _bg(ctx):
            return telegram_service.alternar_camara(
                self.account_id, self.chat_id, encender=nueva_cam,
                mic_idx=self.mic_idx, cam_idx=self.cam_idx, speaker_idx=self.speaker_idx
            )

        def _finish(res, err):
            if err:
                notificar(_("Error al cambiar cámara: {0}").format(err))
                return
            self.con_video = nueva_cam
            if self.con_video:
                if not self.video_panel.IsShown():
                    self.video_panel.Show()
                    self.vbox.Layout()
                    self.Layout()
                self.btn_cam.SetLabel(_("&Apagar cámara (Alt+C)"))
                cam_str = _("Activada")
                speak(_("Cámara encendida."), interrupt=True)
            else:
                if not self._recibiendo_video and self.video_panel.IsShown():
                    self.video_panel.Hide()
                    self.vbox.Layout()
                    self.Layout()
                self.btn_cam.SetLabel(_("&Encender cámara (Alt+C)"))
                cam_str = _("Desactivada")
                speak(_("Cámara apagada."), interrupt=True)

            mics = telegram_service.obtener_dispositivos_audio()
            spks = telegram_service.obtener_dispositivos_altavoces()
            mic_nombre = mics[self.mic_idx]["title"] if (mics and self.mic_idx is not None and 0 <= self.mic_idx < len(mics)) else _("Predeterminado")
            spk_nombre = spks[self.speaker_idx]["title"] if (spks and self.speaker_idx is not None and 0 <= self.speaker_idx < len(spks)) else _("Predeterminado")
            self.lbl_dispositivos.SetLabel(_("Micrófono: {0} | Altavoces: {1} | Vídeo: {2}").format(mic_nombre, spk_nombre, cam_str))

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_config_dispositivos(self, event):
        dlg = TelegramDispositivosLlamadaDialog(
            self, mic_idx=self.mic_idx, cam_idx=self.cam_idx, speaker_idx=self.speaker_idx
        )
        if dlg.ShowModal() == wx.ID_OK:
            m_idx, c_idx, s_idx = dlg.get_selected_indices()
            self.mic_idx = m_idx
            self.cam_idx = c_idx
            self.speaker_idx = s_idx
            if self._conectado:
                speak(_("Aplicando nuevos dispositivos..."), interrupt=True)
                def _bg(ctx):
                    return telegram_service.alternar_camara(
                        self.account_id, self.chat_id, encender=self.con_video,
                        mic_idx=self.mic_idx, cam_idx=self.cam_idx, speaker_idx=self.speaker_idx
                    )
                def _finish(res, err):
                    if err:
                        notificar(_("Error al aplicar dispositivos: {0}").format(err))
                    else:
                        speak(_("Dispositivos actualizados correctamente."), interrupt=True)
                        mics = telegram_service.obtener_dispositivos_audio()
                        spks = telegram_service.obtener_dispositivos_altavoces()
                        mic_nom = mics[self.mic_idx]["title"] if (mics and self.mic_idx is not None and 0 <= self.mic_idx < len(mics)) else _("Predeterminado")
                        spk_nom = spks[self.speaker_idx]["title"] if (spks and self.speaker_idx is not None and 0 <= self.speaker_idx < len(spks)) else _("Predeterminado")
                        cam_str = _("Activada") if self.con_video else _("Desactivada")
                        self.lbl_dispositivos.SetLabel(_("Micrófono: {0} | Altavoces: {1} | Vídeo: {2}").format(mic_nom, spk_nom, cam_str))
                task_manager.start_task(_bg, callback=_finish, pass_context=True)
        dlg.Destroy()

    def _on_toggle_grabar(self, event):
        if not self._conectado:
            return
        if not self.grabando:
            self.btn_grabar.Disable()
            tipo_fmt = _("vídeo (.mp4)") if self.con_video else _("audio (.mp3)")
            speak(_("Iniciando grabación de llamada de {0}...").format(tipo_fmt), interrupt=True)
            def _bg(ctx):
                return telegram_service.iniciar_grabacion_llamada(
                    self.account_id, self.chat_id, self.peer_name,
                    con_video=self.con_video, mic_idx=self.mic_idx
                )
            def _finish(res, err):
                self.btn_grabar.Enable()
                if err:
                    notificar(_("Error al iniciar grabación: {0}").format(err))
                    speak(_("No se pudo iniciar la grabación: {0}").format(err), interrupt=True)
                    return
                self.grabando = True
                self.ruta_grabacion = res
                self.btn_grabar.SetLabel(_("&Detener grabación (Alt+G)"))
                self.lbl_estado.SetLabel(_("En llamada (Grabando conversación...)"))
                tipo_fmt = _("vídeo (.mp4)") if self.con_video else _("audio (.mp3)")
                speak(_("Grabación de {0} iniciada.").format(tipo_fmt), interrupt=True)
                notificar(_("Grabando llamada en: {0}").format(os.path.basename(res)))
            task_manager.start_task(_bg, callback=_finish, pass_context=True)
        else:
            self.btn_grabar.Disable()
            speak(_("Deteniendo grabación..."), interrupt=True)
            def _bg(ctx):
                return telegram_service.detener_grabacion_llamada(self.account_id, self.chat_id)
            def _finish(res, err):
                self.btn_grabar.Enable()
                self.grabando = False
                self.btn_grabar.SetLabel(_("&Grabar llamada (Alt+G)"))
                self.lbl_estado.SetLabel(_("En llamada"))
                if err:
                    notificar(_("Error al detener grabación: {0}").format(err))
                else:
                    nom = os.path.basename(self.ruta_grabacion or '')
                    if self.ruta_grabacion and os.path.exists(self.ruta_grabacion) and os.path.getsize(self.ruta_grabacion) > 500:
                        speak(_("Grabación guardada: {0}").format(nom), interrupt=True)
                        notificar(_("Grabación guardada: {0}").format(nom))
                    else:
                        speak(_("Grabación finalizada."), interrupt=True)
                        notificar(_("Grabación finalizada."))
            task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_abrir_carpeta_grabaciones(self, event):
        carpeta = telegram_service.obtener_carpeta_grabaciones()
        try:
            os.startfile(carpeta)
            speak(_("Abriendo carpeta de grabaciones."), interrupt=True)
        except Exception as e:
            notificar(_("Error al abrir carpeta: {0}").format(e))

    def _on_colgar(self, event):
        if self._colgado:
            self.Destroy()
            return
        self._colgado = True
        if hasattr(self, "timer") and self.timer.IsRunning():
            self.timer.Stop()

        if self.grabando:
            try:
                telegram_service.detener_grabacion_llamada(self.account_id, self.chat_id)
            except Exception:
                pass
            self.grabando = False

        speak(_("Colgando llamada..."), interrupt=True)

        def _bg(ctx):
            telegram_service.colgar_llamada(self.account_id, self.chat_id)
            return True

        def _finish(res, err):
            if self.ruta_grabacion and os.path.exists(self.ruta_grabacion) and os.path.getsize(self.ruta_grabacion) > 500:
                nom = os.path.basename(self.ruta_grabacion)
                speak(_("Llamada finalizada. Grabación guardada: {0}").format(nom), interrupt=True)
            else:
                speak(_("Llamada finalizada."), interrupt=True)
            self._limpiar_y_cerrar()

        task_manager.start_task(_bg, callback=_finish, pass_context=True)

    def _on_call_ended_event(self, account_id: int, chat_id: int, **kwargs):
        if account_id == self.account_id and chat_id == self.chat_id:
            wx.CallAfter(self._cerrar_por_evento_remoto)

    def _cerrar_por_evento_remoto(self):
        if self._colgado:
            return
        self._colgado = True
        if hasattr(self, "timer") and self.timer.IsRunning():
            self.timer.Stop()
        if self.grabando:
            try:
                telegram_service.detener_grabacion_llamada(self.account_id, self.chat_id)
            except Exception:
                pass
            self.grabando = False
        self.lbl_estado.SetLabel(_("Llamada terminada por el interlocutor"))
        speak(_("La llamada ha terminado."), interrupt=True)
        self._limpiar_y_cerrar()

    def _limpiar_y_cerrar(self):
        event_bus.unsubscribe("telegram_call_ended", self._on_call_ended_event)
        event_bus.unsubscribe("telegram_call_frame", self._on_call_frame_event)
        if hasattr(self, "timer") and self.timer.IsRunning():
            self.timer.Stop()
        if self.IsModal():
            self.EndModal(wx.ID_OK)
        else:
            self.Destroy()

    def _on_char_hook(self, event):
        key = event.GetKeyCode()
        if key == wx.WXK_ESCAPE:
            self._on_colgar(None)
            return
        elif event.AltDown() and key in (ord('G'), ord('g')):
            self._on_toggle_grabar(None)
            return
        elif event.AltDown() and key in (ord('S'), ord('s'), ord('M'), ord('m')):
            self._on_toggle_mute(None)
            return
        elif event.AltDown() and key in (ord('C'), ord('c')):
            self._on_toggle_cam(None)
            return
        elif event.AltDown() and key in (ord('D'), ord('d')):
            self._on_config_dispositivos(None)
            return
        event.Skip()

    def _on_close(self, event):
        self._on_colgar(None)


class TelegramIncomingCallDialog(wx.Dialog):
    """Diálogo accesible para alertar de una llamada entrante."""

    def __init__(self, parent, account_id: int, chat_id: int, peer_name: str):
        super().__init__(
            parent,
            title=_("Llamada entrante: {0}").format(peer_name),
            size=(480, 220),
            style=wx.DEFAULT_DIALOG_STYLE | wx.STAY_ON_TOP,
            name=_("Llamada entrante de Telegram")
        )
        self.CentreOnScreen()

        self.account_id = account_id
        self.chat_id = chat_id
        self.peer_name = peer_name
        self._respondida = False

        self._crear_ui()

        # Anunciar y timbrar
        speak(_("Llamada entrante de {0}. Pulse Enter para responder con audio o Escape para rechazar.").format(peer_name), interrupt=True)
        event_bus.emit("sound_trigger", "notification")

        # Temporizador de timbre continuo cada 3.5 segundos
        self.timer_timbre = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_timbre, self.timer_timbre)
        self.timer_timbre.Start(3500)

        # Escuchar si cuelga antes de responder
        event_bus.subscribe("telegram_call_ended", self._on_remote_ended)

        self.Bind(wx.EVT_CLOSE, self._on_rechazar)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)

    def _crear_ui(self):
        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        lbl_aviso = wx.StaticText(panel, label=_("Llamada entrante de:\n{0}").format(self.peer_name))
        font = lbl_aviso.GetFont()
        font.SetPointSize(font.GetPointSize() + 2)
        font.SetWeight(wx.FONTWEIGHT_BOLD)
        lbl_aviso.SetFont(font)
        vbox.Add(lbl_aviso, 0, wx.ALL, 15)

        lbl_instruccion = wx.StaticText(
            panel,
            label=_("Elija una opción para responder o rechace la llamada.")
        )
        vbox.Add(lbl_instruccion, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

        vbox.AddStretchSpacer(1)

        btn_sizer = wx.BoxSizer(wx.HORIZONTAL)

        # Responder con audio (Default / Enter)
        self.btn_audio = wx.Button(panel, label=_("&Responder con audio (Enter)"), name=_("Responder con audio"))
        self.btn_audio.SetDefault()
        self.btn_audio.Bind(wx.EVT_BUTTON, self._on_responder_audio)
        btn_sizer.Add(self.btn_audio, 0, wx.ALL, 6)

        # Responder con vídeo
        self.btn_video = wx.Button(panel, label=_("Responder con &vídeo (Alt+V)"), name=_("Responder con vídeo"))
        self.btn_video.Bind(wx.EVT_BUTTON, self._on_responder_video)
        btn_sizer.Add(self.btn_video, 0, wx.ALL, 6)

        # Rechazar
        self.btn_rechazar = wx.Button(panel, label=_("Re&chazar (Escape)"), name=_("Rechazar llamada"))
        self.btn_rechazar.Bind(wx.EVT_BUTTON, self._on_rechazar)
        btn_sizer.Add(self.btn_rechazar, 0, wx.ALL, 6)

        vbox.Add(btn_sizer, 0, wx.ALIGN_CENTER | wx.ALL, 10)
        panel.SetSizer(vbox)

    def _on_timbre(self, event):
        event_bus.emit("sound_trigger", "notification")

    def _detener_timbre(self):
        if hasattr(self, "timer_timbre") and self.timer_timbre.IsRunning():
            self.timer_timbre.Stop()
        event_bus.unsubscribe("telegram_call_ended", self._on_remote_ended)

    def _on_responder_audio(self, event):
        self._detener_timbre()
        self._respondida = True
        parent = self.GetParent()
        acc_id = self.account_id
        c_id = self.chat_id
        p_name = self.peer_name
        self.Destroy()

        # Abrir la ventana de llamada activa
        dlg = TelegramCallDialog(parent, acc_id, c_id, p_name, con_video=False, es_entrante=True)
        dlg.Show()

    def _on_responder_video(self, event):
        self._detener_timbre()
        self._respondida = True
        parent = self.GetParent()
        acc_id = self.account_id
        c_id = self.chat_id
        p_name = self.peer_name
        self.Destroy()

        dlg = TelegramCallDialog(parent, acc_id, c_id, p_name, con_video=True, es_entrante=True)
        dlg.Show()

    def _on_rechazar(self, event):
        self._detener_timbre()
        if not self._respondida:
            speak(_("Llamada rechazada."), interrupt=True)
            def _bg(ctx):
                telegram_service.colgar_llamada(self.account_id, self.chat_id)
                return True
            task_manager.start_task(_bg, pass_context=True)
        self.Destroy()

    def _on_remote_ended(self, account_id: int, chat_id: int, **kwargs):
        if account_id == self.account_id and chat_id == self.chat_id:
            wx.CallAfter(self._cerrar_cancelada)

    def _cerrar_cancelada(self):
        self._detener_timbre()
        speak(_("Llamada perdida de {0}.").format(self.peer_name), interrupt=True)
        self.Destroy()

    def _on_char_hook(self, event):
        key = event.GetKeyCode()
        if key == wx.WXK_ESCAPE:
            self._on_rechazar(None)
            return
        elif key == wx.WXK_RETURN:
            self._on_responder_audio(None)
            return
        event.Skip()
