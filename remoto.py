"""Mensajes remotos y latido anónimo del Árbol de Navidad Barakah.

Al abrirse, la app hace UNA consulta al servidor "Árbol Barakah" (Google Apps Script):
  GET <URL_SERVIDOR>?accion=inicio&id=<aleatorio>&v=<versión>&so=win
El servidor registra el latido (identificador aleatorio, versión y sistema; nada más)
y responde la lista ordenada de mensajes activos. Después, cada 3 horas, solo pide
los mensajes (accion=mensajes), sin registrar otra apertura.

Sin internet, o si el servidor falla, la app usa la última lista guardada y, si no hay,
los mensajes originales que trae dentro. Del servidor solo se acepta texto.
"""
import json
import os
import ssl
import threading
import time
import urllib.parse
import urllib.request
import uuid

# URL /exec del servidor "Árbol Barakah". Vacía = la app funciona solo con los mensajes internos.
URL_SERVIDOR = "https://script.google.com/macros/s/AKfycbyJQGNbmEmSgc7DeTihQcUYNfRa0GoChsjRrWjSRYmJNy43Y5nxvO7Dmvm0TZBuRds_/exec"

INTERVALO_CONSULTA = 10 * 60   # segundos entre consultas de mensajes mientras la app está abierta
TIEMPO_ESPERA = 10              # segundos máximos por consulta
MAX_MENSAJES = 60
MAX_TEXTO = 240


def _limpiar(texto):
    """Solo texto plano: sin caracteres de control, espacios normalizados y largo máximo."""
    if not isinstance(texto, str):
        return ""
    t = "".join(c for c in texto if c == "\n" or (ord(c) >= 32 and ord(c) != 127))
    t = " ".join(t.split())
    return t[:MAX_TEXTO].strip()


def validar_respuesta(datos):
    """Devuelve (version, [mensajes]) si la respuesta del servidor es válida; si no, None."""
    if not isinstance(datos, dict) or datos.get("ok") is not True:
        return None
    d = datos.get("data")
    if not isinstance(d, dict) or not isinstance(d.get("mensajes"), list):
        return None
    try:
        version = int(d.get("version", 0))
    except (TypeError, ValueError):
        return None
    mensajes = [m for m in (_limpiar(x) for x in d["mensajes"][:MAX_MENSAJES]) if len(m) >= 3]
    return version, mensajes


class Remoto:
    def __init__(self, carpeta, version_app, originales):
        self.carpeta = carpeta
        self.version_app = version_app
        self.originales = list(originales)
        self.ruta_id = os.path.join(carpeta, "equipo.id")
        self.ruta_cache = os.path.join(carpeta, "mensajes_remotos.json")
        self._resultado = None
        self._lock = threading.Lock()
        self.ultima_consulta = 0.0
        self.version, self.mensajes = self._leer_cache()

    # ---------- identificador anónimo ----------
    def id_equipo(self):
        """32 caracteres hexadecimales al azar. Se crea una vez y no cambia al restaurar los valores de fábrica."""
        try:
            with open(self.ruta_id, "r", encoding="ascii") as f:
                v = f.read().strip().lower()
            if len(v) == 32 and all(c in "0123456789abcdef" for c in v):
                return v
        except OSError:
            pass
        v = uuid.uuid4().hex
        try:
            with open(self.ruta_id, "w", encoding="ascii") as f:
                f.write(v)
        except OSError:
            pass
        return v

    # ---------- copia local ----------
    def _leer_cache(self):
        try:
            with open(self.ruta_cache, "r", encoding="utf-8") as f:
                c = json.load(f)
            r = validar_respuesta({"ok": True, "data": c})
            if r and r[1]:
                return r
        except (OSError, ValueError):
            pass
        return 0, list(self.originales)

    def _guardar_cache(self, version, mensajes):
        tmp = self.ruta_cache + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": version, "mensajes": mensajes,
                           "guardado": time.strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.ruta_cache)
        except OSError:
            pass

    # ---------- consultas (en un hilo, para no congelar el árbol) ----------
    def consultar(self, latido):
        if not URL_SERVIDOR:
            return
        self.ultima_consulta = time.time()
        threading.Thread(target=self._consultar, args=(latido,), daemon=True).start()

    def _consultar(self, latido):
        if latido:
            q = {"accion": "inicio", "id": self.id_equipo(), "v": self.version_app,
                 "so": "win" if os.name == "nt" else "otro"}
        else:
            q = {"accion": "mensajes"}
        url = URL_SERVIDOR + ("&" if "?" in URL_SERVIDOR else "?") + urllib.parse.urlencode(q)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ArbolBarakah/" + self.version_app})
            with urllib.request.urlopen(req, timeout=TIEMPO_ESPERA, context=ssl.create_default_context()) as r:
                datos = json.loads(r.read(200_000).decode("utf-8"))
        except Exception:
            return   # sin internet o servidor caído: se conserva la lista actual
        r = validar_respuesta(datos)
        if r is not None:
            with self._lock:
                self._resultado = r

    def recoger(self):
        """Llamar desde el hilo de la interfaz. Devuelve True si la lista cambió."""
        with self._lock:
            r, self._resultado = self._resultado, None
        if r is None:
            return False
        version, mensajes = r
        if not mensajes:
            mensajes = list(self.originales)   # lista remota vacía: mensajes internos
        if version == self.version and mensajes == self.mensajes:
            return False
        self.version, self.mensajes = version, mensajes
        self._guardar_cache(version, mensajes)
        return True

    def toca_consultar(self):
        return bool(URL_SERVIDOR) and time.time() - self.ultima_consulta >= INTERVALO_CONSULTA
