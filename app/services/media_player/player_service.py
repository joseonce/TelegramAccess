# -*- coding: utf-8 -*-
"""
Servicio central de reproducción multimedia.
Administra el motor activo, la cola de reproducción y el historial.
Ejecuta la carga de contenidos en segundo plano para no congelar la UI.
"""

from app.core.plataforma import llamar_en_ui
from app.core.speech import speak
import logging
import threading
from typing import Optional, Dict, Any, Callable

from app.core.config_manager import config
from app.core.event_bus import event_bus
from app.core.task_manager import task_manager
from .backends import crear_backend
from .player_queue import PlayerQueue
from .player_history import PlayerHistory

log = logging.getLogger(__name__)

class PlayerService:
    """Servicio principal del reproductor multimedia."""
    
    def __init__(self):
        self.backend = crear_backend()
        self.cola = PlayerQueue()
        self.historial = PlayerHistory()

        # Restaurar el volumen y la velocidad de la sesión anterior en el motor, para
        # que la reproducción empiece tal y como el usuario lo dejó (no solo el slider).
        try:
            self.backend.establecer_volumen(float(config.get("media_player", "volume", 0.8)))
        except (TypeError, ValueError):
            pass
        try:
            self.backend.establecer_velocidad(float(config.get("media_player", "speed", 1.0)))
        except (TypeError, ValueError):
            pass
        
        # Pista actual cargada
        self.current_url: Optional[str] = None
        self.current_title: Optional[str] = None
        self.current_service_origin: str = ""
        self.current_account_origin_id: Optional[int] = None
        # Enlace ORIGINAL del servicio (YouTube/SoundCloud...) que se está reproduciendo. La pista
        # cargada (current_url) es el WAV temporal resuelto, así que para saber si ya está sonando
        # un enlace concreto guardamos aparte el enlace de origen.
        self.current_source_link: str = ""
        
        # Bloqueo interno para evitar concurrencia en la carga
        self._load_lock = threading.Lock()
        
        # Guardado automático de progreso periódico
        self._timer_interval = 5.0 # Guardar progreso cada 5 segundos
        self._save_progress_timer: Optional[threading.Timer] = None
        # Contador de paradas manuales para distinguir fin natural de pista vs F4/detener
        self._manual_stop_seq = 0

    def cargar_async(
        self,
        media_url: str,
        title: str,
        service_origin: str = "",
        account_origin_id: Optional[int] = None,
        source_link: str = "",
        resume: bool = True,
        callback: Optional[Callable[[bool], None]] = None
    ):
        """Carga una pista en segundo plano y avisa al finalizar.

        Si `resume` es True y hay una posición guardada para esa pista, se reanuda ahí. Si es
        False, empieza desde el principio y OLVIDA la posición previa (para que no vuelva a
        ofrecer continuar desde un punto que el usuario decidió descartar). La decisión de
        reanudar o empezar de cero la toma la interfaz preguntando al usuario."""
        def _bg_load(ctx):
            with self._load_lock:
                log.info(f"Cargando asíncronamente en backend: {title} ({media_url})")

                # Detener guardados previos antes de cargar nuevo
                self._stop_save_progress_timer()

                # Cargar en el motor
                exito = self.backend.cargar(media_url)

                if exito:
                    self.current_url = media_url
                    self.current_title = title
                    self.current_service_origin = service_origin
                    self.current_account_origin_id = account_origin_id
                    self.current_source_link = source_link or ""

                    if resume:
                        # Recuperar posición guardada de SQLite y saltar a ella.
                        last_pos = self.historial.obtener_progreso(media_url)
                        if last_pos > 0.0:
                            log.info(f"Recuperando posición anterior: {last_pos} segundos")
                            self.backend.seek(last_pos)
                    else:
                        # Empezar desde el principio: olvidar cualquier posición guardada.
                        try:
                            self.historial.borrar_progreso(media_url)
                        except Exception:
                            pass

                    # Iniciar timer de guardado de progreso periódico
                    self._start_save_progress_timer()

                return exito

        def _on_load_finish(exito, error):
            status = exito if not error else False
            if status:
                event_bus.emit("player_state_changed", "cargado")
            else:
                detalle = error or self.backend.ultimo_error() or "Error desconocido"
                log.error(f"Fallo al cargar medio: {detalle}")
                event_bus.emit("player_error", str(detalle))
                
            if callback:
                callback(status)

        # Usar el task_manager global
        task_manager.start_task(
            _bg_load,
            callback=_on_load_finish,
            pass_context=True
        )

    def cargar_y_reproducir(
        self,
        media_url: str,
        title: str,
        service_origin: str = "",
        account_origin_id: Optional[int] = None,
        source_link: str = "",
        resume: bool = True
    ):
        """Carga una pista y, en cuanto esté lista, comienza a reproducirla."""
        def _cb(exito):
            if exito:
                llamar_en_ui(self.reproducir)
        self.cargar_async(media_url, title, service_origin=service_origin,
                          account_origin_id=account_origin_id, source_link=source_link,
                          resume=resume, callback=_cb)

    def esta_reproduciendo_enlace(self, source_link: str) -> bool:
        """True si ahora mismo está SONANDO (reproduciendo, en pausa o cargando) ese enlace. OJO:
        tras detener, el backend queda en estado 'detenido' (no 'inactivo'), por eso se comprueban
        explícitamente los estados activos y no '!= inactivo' (si no, el menú seguía en 'Detener')."""
        if not source_link or not self.current_source_link:
            return False
        try:
            estado = self.backend.obtener_estado()
        except Exception:
            estado = "inactivo"
        return estado in ("reproduciendo", "pausado", "esperando") and self.current_source_link == source_link

    def detener_y_olvidar(self):
        """Detiene la reproducción y OLVIDA la posición guardada de la pista (al volver a
        reproducirla, empieza desde el principio). Limpia también el enlace en curso para que el
        menú vuelva a ofrecer 'Reproducir'."""
        self._manual_stop_seq += 1
        url = self.current_url
        self._stop_save_progress_timer()
        try:
            if self.backend.obtener_estado() != "inactivo":
                self.backend.detener()
                event_bus.emit("player_state_changed", "detenido")
        except Exception:
            pass
        if url:
            try:
                self.historial.borrar_progreso(url)
            except Exception:
                pass
        self.current_source_link = ""
        self.current_url = None

    def detener_y_limpiar(self):
        """Detiene la reproducción, GUARDA la posición actual (para poder retomarla después) y
        LIMPIA la sesión: libera la pista del motor y olvida current_url/source_link. Así, al
        abrir el reproductor no aparece ni se reanuda lo último que sonó. La posición queda en el
        historial; cuando el usuario vuelva a reproducir ese mismo audio/vídeo, la interfaz le
        preguntará si quiere continuar desde ahí o empezar desde el principio."""
        self._manual_stop_seq += 1
        self._stop_save_progress_timer()
        try:
            self.guardar_posicion_actual(finalizado=False)
        except Exception:
            pass
        try:
            # Liberar la pista del motor para dejar el reproductor en estado inactivo
            # (si solo se 'detuviera', seguiría cargada y se podría reanudar sin querer).
            self.backend.cerrar()
        except Exception:
            pass
        self.current_url = None
        self.current_title = None
        self.current_source_link = ""
        self.current_service_origin = ""
        self.current_account_origin_id = None
        event_bus.emit("player_state_changed", "detenido")

    def reproducir(self):
        """Inicia o reanuda la reproducción."""
        if self.backend.obtener_estado() != "inactivo":
            self.backend.reproducir()
            self._start_save_progress_timer()
            event_bus.emit("player_state_changed", "reproduciendo")

    def pausar(self):
        """Pausa la pista actual."""
        if self.backend.obtener_estado() == "reproduciendo":
            self.backend.pausar()
            self._stop_save_progress_timer()
            self.guardar_posicion_actual()
            event_bus.emit("player_state_changed", "pausado")

    def alternar_pausa(self):
        """Alterna entre reproducción y pausa."""
        estado = self.backend.obtener_estado()
        if estado == "reproduciendo":
            self.pausar()
            speak(_("Pausado."), interrupt=True)
        elif estado in ("pausado", "cargado", "detenido"):
            self.reproducir()
            speak(_("Reproduciendo."), interrupt=True)
        else:
            speak(_("No hay ningún medio reproduciéndose."), interrupt=True)

    def detener(self):
        """Detiene la reproducción actual."""
        self._manual_stop_seq += 1
        if self.backend.obtener_estado() != "inactivo":
            self._stop_save_progress_timer()
            self.guardar_posicion_actual(finalizado=False)
            self.backend.detener()
            event_bus.emit("player_state_changed", "detenido")

    def detener_con_aviso(self):
        """Detiene la reproducción y anuncia la detención por voz."""
        if self.backend.obtener_estado() != "inactivo":
            self.detener()
            speak(_("Reproducción detenida."), interrupt=True)
        else:
            speak(_("No hay ningún medio reproduciéndose."), interrupt=True)

    def esta_activo(self) -> bool:
        """True si hay un medio cargado (reproduciéndose o pausado)."""
        try:
            return self.backend.obtener_estado() in ("reproduciendo", "pausado", "cargado")
        except Exception:
            return False

    def esta_reproduciendo(self) -> bool:
        """True solo si hay audio reproduciéndose activamente."""
        try:
            return self.backend.obtener_estado() == "reproduciendo"
        except Exception:
            return False

    def manejar_flecha_audio(self, es_derecha: bool, ctrl: bool = False, shift: bool = False) -> bool:
        """Avanza o retrocede si hay reproducción activa según modificadores:
        - Sin modificadores: 5 s (solo mientras se está reproduciendo activamente).
        - Shift+Flecha: 5 s (reproduciendo o en pausa).
        - Ctrl+Flecha: 15 s (reproduciendo o en pausa).
        - Ctrl+Shift+Flecha: 30 s (reproduciendo o en pausa).
        Devuelve True si consumió la acción.
        """
        if not ctrl and not shift:
            if not self.esta_reproduciendo():
                return False
            paso = 5.0
        else:
            if not self.esta_activo():
                return False
            if ctrl and shift:
                paso = 30.0
            elif ctrl:
                paso = 15.0
            else:
                paso = 5.0
        if es_derecha:
            self.avanzar(paso)
        else:
            self.retroceder(paso)
        return True

    def seek(self, segundos: float):
        """Salta a un segundo concreto."""
        if self.backend.obtener_estado() != "inactivo":
            self.backend.seek(segundos)
            self.guardar_posicion_actual()
            event_bus.emit("player_pos_changed", segundos)

    def avanzar_segundos(self, segundos: float):
        """Avanza la reproducción N segundos."""
        if self.backend.obtener_estado() != "inactivo":
            pos = self.backend.obtener_posicion()
            dur = self.backend.obtener_duracion()
            nueva = pos + segundos
            if dur > 0:
                nueva = min(nueva, dur)
            self.seek(nueva)

    def retroceder_segundos(self, segundos: float):
        """Retrocede la reproducción N segundos."""
        if self.backend.obtener_estado() != "inactivo":
            pos = self.backend.obtener_posicion()
            self.seek(max(0.0, pos - segundos))

    def avanzar(self, segundos: float = 5.0):
        """Avanza N segundos (por defecto 5s) e informa la posición."""
        if self.backend.obtener_estado() != "inactivo":
            self.avanzar_segundos(segundos)
            pos = self.backend.obtener_posicion()
            dur = self.backend.obtener_duracion()
            m, s = int(pos) // 60, int(pos) % 60
            if dur > 0:
                dm, ds = int(dur) // 60, int(dur) % 60
                speak(_("{0}:{1:02d} de {2}:{3:02d}").format(m, s, dm, ds), interrupt=True)
            else:
                speak(f"{m}:{s:02d}", interrupt=True)
        else:
            speak(_("No hay ningún medio reproduciéndose."), interrupt=True)

    def retroceder(self, segundos: float = 5.0):
        """Retrocede N segundos (por defecto 5s) e informa la posición."""
        if self.backend.obtener_estado() != "inactivo":
            self.retroceder_segundos(segundos)
            pos = self.backend.obtener_posicion()
            dur = self.backend.obtener_duracion()
            m, s = int(pos) // 60, int(pos) % 60
            if dur > 0:
                dm, ds = int(dur) // 60, int(dur) % 60
                speak(_("{0}:{1:02d} de {2}:{3:02d}").format(m, s, dm, ds), interrupt=True)
            else:
                speak(f"{m}:{s:02d}", interrupt=True)
        else:
            speak(_("No hay ningún medio reproduciéndose."), interrupt=True)

    def establecer_volumen(self, vol: float):
        """Ajusta el volumen global del reproductor (0.0 a 1.0)."""
        vol = max(0.0, min(1.0, vol))
        self.backend.establecer_volumen(vol)
        config.set_diferido("media_player", "volume", vol)
        event_bus.emit("player_vol_changed", vol)

    def subir_volumen(self, delta: float = 0.05):
        """Sube el volumen del reproductor un 5% y lo verbaliza."""
        vol = min(1.0, self.backend.obtener_volumen() + delta)
        self.establecer_volumen(vol)
        speak(f"{int(vol * 100)} %", interrupt=True)

    def bajar_volumen(self, delta: float = 0.05):
        """Baja el volumen del reproductor un 5% y lo verbaliza."""
        vol = max(0.0, self.backend.obtener_volumen() - delta)
        self.establecer_volumen(vol)
        speak(f"{int(vol * 100)} %", interrupt=True)

    def establecer_velocidad(self, speed: float):
        """Establece la velocidad de reproducción sin distorsión (0.5 a 2.0)."""
        speed = max(0.5, min(2.0, speed))
        self.backend.establecer_velocidad(speed)
        config.set_diferido("media_player", "speed", speed)
        event_bus.emit("player_speed_changed", speed)

    def subir_velocidad(self, delta: float = 0.25):
        """Aumenta la velocidad de reproducción en 0.25x y la verbaliza."""
        vel = min(2.0, self.backend.obtener_velocidad() + delta)
        self.establecer_velocidad(vel)
        speak(f"{vel:.2f}x", interrupt=True)

    def bajar_velocidad(self, delta: float = 0.25):
        """Reduce la velocidad de reproducción en 0.25x y la verbaliza."""
        vel = max(0.5, self.backend.obtener_velocidad() - delta)
        self.establecer_velocidad(vel)
        speak(f"{vel:.2f}x", interrupt=True)

    def alternar_velocidad_rapida(self):
        """Alterna cíclicamente entre 1.0x, 1.5x y 2.0x y lo verbaliza."""
        vel = round(float(self.backend.obtener_velocidad()), 2)
        if vel < 1.45:
            nueva = 1.5
        elif vel < 1.95:
            nueva = 2.0
        else:
            nueva = 1.0
        self.establecer_velocidad(nueva)
        speak(f"{nueva:.2f}x", interrupt=True)

    def alternar_velocidad_preset(self, velocidad: float):
        """Fija una velocidad predefinida (p. ej. 1.5x o 2.0x) o vuelve a 1.0x si ya está activa."""
        objetivo = round(float(velocidad), 2)
        actual = round(float(self.backend.obtener_velocidad()), 2)
        nueva = 1.0 if abs(actual - objetivo) < 0.05 else objetivo
        self.establecer_velocidad(nueva)
        speak(f"{nueva:.2f}x", interrupt=True)

    def reproducir_siguiente(self) -> bool:
        """Avanza al siguiente elemento de la cola si existe y lo carga."""
        siguiente = self.cola.avanzar()
        if siguiente:
            self.cargar_async(
                siguiente["media_url"],
                siguiente["title"],
                siguiente["service_origin"],
                siguiente["account_origin_id"],
                callback=lambda exito: self.reproducir() if exito else None
            )
            return True
        return False

    def reproducir_anterior(self) -> bool:
        """Retrocede al anterior elemento de la cola si existe y lo carga."""
        anterior = self.cola.retroceder()
        if anterior:
            self.cargar_async(
                anterior["media_url"],
                anterior["title"],
                anterior["service_origin"],
                anterior["account_origin_id"],
                callback=lambda exito: self.reproducir() if exito else None
            )
            return True
        return False

    def guardar_posicion_actual(self, finalizado: bool = False):
        """Persiste el progreso actual en base de datos SQLite."""
        if not self.current_url:
            return
            
        pos = self.backend.obtener_posicion()
        dur = self.backend.obtener_duracion()
        
        # Si la duración es válida y estamos al final, marcar como terminado
        if dur > 0.0 and abs(pos - dur) < 2.0:
            finalizado = True
            
        self.historial.guardar_progreso(
            self.current_url,
            self.current_title or _("Sin título"),
            self.current_service_origin,
            self.current_account_origin_id,
            pos,
            dur,
            finished=finalizado
        )

    def _start_save_progress_timer(self):
        """Inicia el timer periódico para autoguardado de progreso en disco."""
        self._stop_save_progress_timer()
        if config.get("media_player", "save_progress", True):
            self._save_progress_timer = threading.Timer(
                self._timer_interval, 
                self._save_progress_tick
            )
            self._save_progress_timer.daemon = True
            self._save_progress_timer.start()

    def _stop_save_progress_timer(self):
        """Cancela el timer periódico."""
        if self._save_progress_timer:
            self._save_progress_timer.cancel()
            self._save_progress_timer = None

    def _save_progress_tick(self):
        """Tick del timer asíncrono para guardar posición."""
        try:
            if self.backend.obtener_estado() == "reproduciendo":
                self.guardar_posicion_actual()
        except Exception as e:
            log.error(f"Error en timer de autoguardado: {e}")
            
        # Reencolar si seguimos activos
        if self.backend.obtener_estado() == "reproduciendo":
            self._start_save_progress_timer()

    def obtener_informacion(self) -> Dict[str, Any]:
        """Obtiene un diccionario detallado con la posición, duración, etc."""
        pos = self.backend.obtener_posicion()
        dur = self.backend.obtener_duracion()
        pct = 0.0
        if dur > 0.0:
            pct = (pos / dur) * 100.0
            
        return {
            "title": self.current_title or "Ninguno",
            "media_url": self.current_url or "",
            "position": pos,
            "duration": dur,
            "percentage": pct,
            "state": self.backend.obtener_estado(),
            "volume": self.backend.obtener_volumen(),
            "speed": self.backend.obtener_velocidad()
        }

    def cerrar(self):
        """Cierra el reproductor y detiene timers."""
        self._stop_save_progress_timer()
        self.guardar_posicion_actual()
        self.backend.cerrar()
        self.current_url = None
        self.current_title = None

# Instancia global única del reproductor multimedia
player_service = PlayerService()
