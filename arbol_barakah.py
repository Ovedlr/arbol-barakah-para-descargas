# -*- coding: utf-8 -*-
"""
Árbol de Navidad Barakah
Widget de escritorio para Windows: árbol animado, nieve y mensajes programados.
Corporación Cultural y Artística Barakah · Diciembre de 2026 · versión 1.0.0
Requisitos: Python 3.9+ (Tkinter incluido). Opcional: pystray y Pillow (icono junto al reloj).
"""
import datetime as dt
import json
import math
import os
import queue
import random
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

ES_WINDOWS = sys.platform.startswith("win")
if ES_WINDOWS:
    import ctypes
    from ctypes import wintypes
    try:
        import winreg
    except ImportError:  # pragma: no cover
        winreg = None

from PIL import Image, ImageDraw
import render3d as r3d
import remoto

try:
    import pystray
    HAY_BANDEJA = True
except Exception:
    HAY_BANDEJA = False

APP_NOMBRE = "Árbol de Navidad Barakah"
APP_ID = "ArbolBarakah"
VERSION = "2.3.0"
PUERTO = 47653  # candado de instancia única (solo en este equipo, 127.0.0.1)

# Paleta oficial Barakah
DORADO = "#faba2f"        # principal
DORADO_CLARO = "#fecb4a"  # brillos
MORADO = "#301638"        # fondo
NEGRO = "#000000"
BLANCO = "#ffffff"
CLAVE = "#ff00fe"         # color que Windows vuelve transparente (no se usa en ningún dibujo)
FUENTE = "Segoe UI" if ES_WINDOWS else "DejaVu Sans"

MENSAJES_ORIGINALES = [
    "Que la magia de la Navidad ilumine cada uno de tus pasos. ¡Felices fiestas te desea Barakah!",
    "Por un nuevo año lleno de música, escenarios y mucha danza. ¡Feliz Navidad, te desea Barakah!",
    "Gracias por llenar este año de arte y pasión. ¡Feliz Navidad y próspero Año Nuevo, te desea Barakah!",
    "Que nunca falten motivos para bailar y celebrar. ¡Feliz Navidad, te desea Barakah!",
    "Descansa, disfruta y recarga energía para seguir brillando en escena. ¡Felices fiestas, te desea Barakah!",
]
INTERVALOS = (5, 10, 15, 20, 30, 45, 60)   # minutos entre mensajes

FLUIDEZ_FPS = {"ahorro": 12, "normal": 24, "alta": 40}


# ----------------------------------------------------------------------------
# Utilidades generales
# ----------------------------------------------------------------------------
def recurso(nombre):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, nombre)


def carpeta_config():
    if ES_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.path.join(os.path.expanduser("~"), ".config")
    ruta = os.path.join(base, APP_ID)
    os.makedirs(ruta, exist_ok=True)
    return ruta


RUTA_CONFIG = os.path.join(carpeta_config(), "config.json")


def mezclar(c1, c2, t):
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3))


VERSION_CONFIG = 3


def config_por_defecto():
    return {
        "version": VERSION_CONFIG, "primera_vez": True,
        "mostrar_arbol": True, "escala": 69, "opacidad": 100, "paleta": "barakah", "regalos": True,
        "x": None, "y": None, "encima": False, "atravesable": False,
        "nieve": True, "nieve_cantidad": 78, "nieve_velocidad": 4, "nieve_zona": "arbol",
        "modo_discreto": True, "fluidez": "normal", "inicio_windows": True,
        # Mensajes: textos fijos de Barakah, por turnos, todos los días
        "mensajes_activos": True, "msg_intervalo": 10, "msg_estilo": "globo",
        "msg_cierre": "auto", "msg_segundos": 25, "msg_indice": 0,
    }


def cargar_config():
    cfg = config_por_defecto()
    if os.path.exists(RUTA_CONFIG):
        try:
            with open(RUTA_CONFIG, "r", encoding="utf-8") as f:
                datos = json.load(f)
            if datos.get("version") != VERSION_CONFIG:
                return cfg           # configuración de una versión anterior: valores nuevos
            for k, v in datos.items():
                if k in cfg and k != "version":
                    cfg[k] = v
            if cfg["msg_intervalo"] not in INTERVALOS:
                cfg["msg_intervalo"] = 10
            cfg["msg_indice"] = max(0, int(cfg["msg_indice"]))
        except Exception:
            try:
                os.replace(RUTA_CONFIG, RUTA_CONFIG + ".danado")
            except OSError:
                pass
            cfg = config_por_defecto()
    return cfg


def guardar_config(cfg):
    tmp = RUTA_CONFIG + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, RUTA_CONFIG)
    except OSError:
        pass


# ----------------------------------------------------------------------------
# Funciones propias de Windows
# ----------------------------------------------------------------------------
if ES_WINDOWS:
    user32 = ctypes.windll.user32

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]


def activar_dpi():
    if not ES_WINDOWS:
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def area_trabajo(root, x=None, y=None):
    """Área útil (sin barra de tareas) del monitor que contiene (x, y)."""
    if ES_WINDOWS:
        try:
            if x is not None:
                mon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
            else:
                mon = user32.MonitorFromPoint(wintypes.POINT(0, 0), 1)
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                r = mi.rcWork
                return r.left, r.top, r.right, r.bottom
        except Exception:
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 40


def punto_visible(root, x, y):
    if ES_WINDOWS:
        try:
            return bool(user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 0))
        except Exception:
            return True
    return 0 <= x < root.winfo_screenwidth() and 0 <= y < root.winfo_screenheight()


def hwnd_de(win):
    if not ES_WINDOWS:
        return None
    try:
        win.update_idletasks()
        h = user32.GetParent(win.winfo_id())
        return h or win.winfo_id()
    except Exception:
        return None


def estilo_ventana(win, atravesable=False, sin_activar=False):
    """Oculta la ventana de Alt+Tab y, si se pide, deja pasar los clics."""
    if not ES_WINDOWS:
        return
    h = hwnd_de(win)
    if not h:
        return
    GWL_EXSTYLE = -20
    WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x80000, 0x20
    WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x80, 0x40000, 0x08000000
    try:
        st = user32.GetWindowLongW(h, GWL_EXSTYLE)
        st |= WS_EX_LAYERED | WS_EX_TOOLWINDOW
        st &= ~WS_EX_APPWINDOW
        st = (st | WS_EX_TRANSPARENT) if atravesable else (st & ~WS_EX_TRANSPARENT)
        if sin_activar:
            st |= WS_EX_NOACTIVATE
        user32.SetWindowLongW(h, GWL_EXSTYLE, st)
    except Exception:
        pass


def ventana_activa():
    if not ES_WINDOWS:
        return None
    try:
        return user32.GetForegroundWindow()
    except Exception:
        return None


def devolver_foco(previa):
    """Si nuestra ventana robó el foco al aparecer, se lo devuelve a la anterior."""
    if ES_WINDOWS and previa:
        try:
            if user32.GetForegroundWindow() != previa:
                user32.SetForegroundWindow(previa)
        except Exception:
            pass


def pantalla_completa(propias):
    """True si hay una presentación, juego, video o app en pantalla completa."""
    if not ES_WINDOWS:
        return False
    try:
        estado = ctypes.c_int(0)
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(estado)) == 0:
            if estado.value in (2, 3, 4):  # ocupado, D3D a pantalla completa, presentación
                return True
    except Exception:
        pass
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd or hwnd in propias:
            return False
        clase = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, clase, 256)
        if clase.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return False
        if user32.IsZoomed(hwnd):  # una ventana maximizada no es pantalla completa
            return False
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        mon = user32.MonitorFromWindow(hwnd, 2)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(mon, ctypes.byref(mi))
        m = mi.rcMonitor
        return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
    except Exception:
        return False


# ----------------------------------------------------------------------------
# Ventana con transparencia por píxel (bordes suaves, sombras y brillos reales)
# ----------------------------------------------------------------------------
if ES_WINDOWS:
    gdi32 = ctypes.windll.gdi32

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    class BLENDFUNCTION(ctypes.Structure):
        _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                    ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
        wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
        ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
    user32.UpdateLayeredWindow.restype = wintypes.BOOL
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]


class VentanaCapa:
    """Ventana sin bordes que muestra una imagen BGRA premultiplicada con
    transparencia por píxel (UpdateLayeredWindow). Los píxeles transparentes
    dejan pasar los clics al escritorio."""

    def __init__(self, root, cursor=""):
        w = self.win = tk.Toplevel(root)
        w.withdraw()
        w.overrideredirect(True)
        w.configure(bg="black")
        self.marco = tk.Frame(w, bg="black", highlightthickness=0, bd=0, cursor=cursor)
        self.marco.pack(fill="both", expand=True)
        self.ulw = ES_WINDOWS
        self.hwnd = None
        self.ancho = self.alto = 0
        self.x = self.y = 0
        self.alfa = 255
        self.visible = False
        self.atravesable = False
        self.sin_activar = False
        self.ultimo = None
        self._dc = self._mem = self._bmp = self._viejo = None
        self._bits = None
        self._widgets = [self.marco]
        if not self.ulw:  # respaldo para pruebas fuera de Windows
            self.label = tk.Label(self.marco, bd=0, highlightthickness=0, bg=CLAVE, cursor=cursor)
            self.label.pack()
            self._widgets.append(self.label)
            self._foto = None

    def bind(self, evento, funcion):
        for wd in self._widgets:
            wd.bind(evento, funcion)

    def estilo(self, atravesable=None, sin_activar=None):
        if atravesable is not None:
            self.atravesable = bool(atravesable)
        if sin_activar is not None:
            self.sin_activar = bool(sin_activar)
        if self.hwnd:
            estilo_ventana(self.win, atravesable=self.atravesable, sin_activar=self.sin_activar)

    def _preparar_dib(self, w, h):
        self._liberar_dib()
        self._dc = user32.GetDC(None)
        self._mem = gdi32.CreateCompatibleDC(self._dc)
        bi = BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.biWidth, bi.biHeight = w, -h
        bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
        bits = ctypes.c_void_p()
        self._bmp = gdi32.CreateDIBSection(self._mem, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
        self._viejo = gdi32.SelectObject(self._mem, self._bmp)
        self._bits = bits

    def _liberar_dib(self):
        if self._mem:
            try:
                gdi32.SelectObject(self._mem, self._viejo)
                gdi32.DeleteObject(self._bmp)
                gdi32.DeleteDC(self._mem)
                user32.ReleaseDC(None, self._dc)
            except Exception:
                pass
        self._dc = self._mem = self._bmp = self._viejo = None
        self._bits = None

    def _activar_capa(self):
        """Prepara la ventana para UpdateLayeredWindow (reinicia el estilo de capa)."""
        self.hwnd = hwnd_de(self.win)
        if not self.hwnd:
            return
        GWL_EXSTYLE, WS_EX_LAYERED = -20, 0x80000
        st = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, st & ~WS_EX_LAYERED)
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, st | WS_EX_LAYERED)
        estilo_ventana(self.win, atravesable=self.atravesable, sin_activar=self.sin_activar)

    def mostrar(self):
        if self.visible:
            return
        self.visible = True
        if self.ulw:
            try:
                self.win.attributes("-alpha", 0.0)  # evita un parpadeo negro al aparecer
            except tk.TclError:
                pass
        self.win.deiconify()
        self.win.update_idletasks()
        if self.ulw:
            self._activar_capa()
            if self.ultimo is not None:
                self.pintar(self.ultimo, self.x, self.y)

    def ocultar(self):
        if self.visible:
            self.visible = False
            try:
                self.win.withdraw()
            except tk.TclError:
                pass

    def mover(self, x, y):
        self.x, self.y = int(x), int(y)
        try:
            self.win.geometry("+%d+%d" % (self.x, self.y))
        except tk.TclError:
            pass

    def pintar(self, arr, x, y):
        h, w = arr.shape[:2]
        self.ultimo = arr
        x, y = int(x), int(y)
        if (w, h) != (self.ancho, self.alto) or (x, y) != (self.x, self.y):
            self.ancho, self.alto, self.x, self.y = w, h, x, y
            self.win.geometry("%dx%d+%d+%d" % (w, h, x, y))
            self.marco.config(width=w, height=h)
            if self.ulw:
                self._preparar_dib(w, h)
        if not self.visible:
            return
        if self.ulw:
            if not self._bits:
                self._preparar_dib(w, h)
            if not self.hwnd:
                self._activar_capa()
            ctypes.memmove(self._bits, arr.ctypes.data, w * h * 4)
            mezcla = BLENDFUNCTION(0, 0, max(0, min(255, int(self.alfa))), 1)
            user32.UpdateLayeredWindow(self.hwnd, self._dc, ctypes.byref(wintypes.POINT(x, y)),
                                       ctypes.byref(wintypes.SIZE(w, h)), self._mem,
                                       ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(mezcla), 2)
        else:
            from PIL import ImageTk
            img = Image.new("RGBA", (w, h), CLAVE)
            img.alpha_composite(r3d.premult_a_pil(arr))
            self._foto = ImageTk.PhotoImage(img)
            self.label.configure(image=self._foto)

    def destruir(self):
        self._liberar_dib()
        try:
            self.win.destroy()
        except tk.TclError:
            pass


# Inicio con Windows (registro del usuario, no requiere permisos de administrador)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def comando_inicio():
    if getattr(sys, "frozen", False):
        return '"%s"' % sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    return '"%s" "%s"' % (exe, os.path.abspath(__file__))


def leer_inicio():
    if not (ES_WINDOWS and winreg):
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, APP_ID)[0]
    except OSError:
        return None


def fijar_inicio(activar):
    if not (ES_WINDOWS and winreg):
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if activar:
                winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, comando_inicio())
            else:
                try:
                    winreg.DeleteValue(k, APP_ID)
                except OSError:
                    pass
        return True
    except OSError:
        return False


# ----------------------------------------------------------------------------
# Instancia única: si ya está abierta, al abrirla de nuevo se muestra el panel
# ----------------------------------------------------------------------------
def instancia_unica(cola):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        except OSError:
            pass
    try:
        s.bind(("127.0.0.1", PUERTO))
    except OSError:
        s.close()
        try:
            c = socket.create_connection(("127.0.0.1", PUERTO), timeout=2)
            c.sendall(b"panel")
            c.close()
        except OSError:
            pass
        return None
    s.listen(2)

    def servir():
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                break
            try:
                if conn.recv(16).startswith(b"panel"):
                    cola.put("panel")
            except OSError:
                pass
            finally:
                conn.close()

    threading.Thread(target=servir, daemon=True).start()
    return s


# ----------------------------------------------------------------------------
# Icono (bandeja del sistema y archivo .ico)
# ----------------------------------------------------------------------------
def imagen_icono(tam=64):
    img = Image.new("RGBA", (tam, tam), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = tam / 64.0
    d.polygon([(32 * u, 14 * u), (12 * u, 38 * u), (52 * u, 38 * u)], fill="#227a4e")
    d.polygon([(32 * u, 22 * u), (8 * u, 52 * u), (56 * u, 52 * u)], fill="#17583a")
    d.rectangle([22 * u, 52 * u, 42 * u, 62 * u], fill=MORADO, outline=DORADO)
    for (x, y, c) in [(24, 44, DORADO), (38, 46, BLANCO), (30, 34, DORADO_CLARO), (40, 36, DORADO)]:
        d.ellipse([(x - 3) * u, (y - 3) * u, (x + 3) * u, (y + 3) * u], fill=c)
    pts = []
    for k in range(10):
        ang = -math.pi / 2 + k * math.pi / 5
        r = (11 if k % 2 == 0 else 4.5) * u
        pts.append((32 * u + r * math.cos(ang), 12 * u + r * math.sin(ang)))
    d.polygon(pts, fill=DORADO)
    return img


# ----------------------------------------------------------------------------
# Mensaje en pantalla (notificación con guirnalda que se desliza desde la derecha)
# ----------------------------------------------------------------------------
DURACION_ENTRADA = 1.0  # segundos que tarda la notificación en deslizarse


class Aviso:
    def __init__(self, app, msg, al_cerrar):
        self.app, self.msg, self.al_cerrar = app, msg, al_cerrar
        self.cerrado = False
        self._temporizador = None
        previa = ventana_activa()
        estilo = msg.get("estilo", "globo")
        self.arr, ancho, alto, _ = r3d.render_tarjeta(msg["texto"], estilo, app.dpi, recurso("recursos"),
                                                      nota_clic=msg.get("cierre") == "clic")
        self.capa = VentanaCapa(app.root, cursor="hand2")
        self.win = self.capa.win
        self.capa.estilo(atravesable=False, sin_activar=True)
        self.capa.win.attributes("-topmost", True)
        self.ancho = ancho
        x, y = self._posicion(ancho, alto, estilo)
        self.x_final, self.y = x, y
        l, t, r, bb = area_trabajo(app.root, x + ancho // 2, y + alto // 2)
        self.x_inicio = r  # entra desde el borde derecho de la pantalla
        self.capa.alfa = 0
        self.capa.pintar(self.arr, self.x_inicio, y)
        self.capa.mostrar()
        self.capa.bind("<Button-1>", lambda e: self.cerrar())
        devolver_foco(previa)
        self._t0 = time.time()
        self._deslizar()
        if msg.get("cierre", "auto") == "auto":
            seg = max(3, int(msg.get("segundos", 25) or 25))
            self._temporizador = self.win.after(seg * 1000, self.cerrar)

    def _posicion(self, ancho, alto, estilo):
        tx, ty, tw, th = self.app.geo_arbol()
        s = self.app.escala_total()
        l, t, r, b = area_trabajo(self.app.root, tx + tw // 2, ty + th // 2)
        x = tx + tw // 2 - ancho // 2
        margen = int(18 * self.app.dpi)
        y = ty + int((r3d.ESTRELLA[1] - 34) * s) - (alto - margen)
        if y < t + 4:  # sin espacio arriba: al lado del árbol
            y = ty + int(40 * s)
            x = tx - ancho + int(20 * s) if tx - ancho >= l else tx + tw - int(20 * s)
        x = max(l, min(x, r - ancho))
        y = max(t, min(y, b - alto))
        return x, y

    def _repintar(self):
        try:
            self.capa.pintar(self.arr, self.capa.x, self.capa.y)
        except tk.TclError:
            pass

    def _deslizar(self):
        """Entrada de derecha a izquierda durante 1 segundo (frena suave al llegar)."""
        if self.cerrado:
            return
        p = min(1.0, (time.time() - self._t0) / DURACION_ENTRADA)
        e = 1 - (1 - p) ** 3
        x = int(self.x_inicio + (self.x_final - self.x_inicio) * e)
        self.capa.alfa = min(255, int(255 * min(1.0, p * 3)))
        try:
            self.capa.mover(x, self.y)
            self.capa.pintar(self.arr, x, self.y)
        except tk.TclError:
            return
        if p < 1.0:
            self.win.after(16, self._deslizar)

    def cerrar(self, inmediato=False):
        if self.cerrado:
            return
        self.cerrado = True
        if self._temporizador:
            try:
                self.win.after_cancel(self._temporizador)
            except tk.TclError:
                pass
        if inmediato:
            self._destruir()
        else:
            self._desvanecer(9)

    def _desvanecer(self, paso):
        self.capa.alfa = int(255 * paso / 10.0)
        self._repintar()
        if paso > 0:
            self.win.after(25, lambda: self._desvanecer(paso - 1))
        else:
            self._destruir()

    def _destruir(self):
        self.capa.destruir()
        self.al_cerrar(self)


# ----------------------------------------------------------------------------
# Aplicación principal
# ----------------------------------------------------------------------------
class AppArbol:
    def __init__(self):
        activar_dpi()
        self.cola = queue.Queue()
        self.candado = instancia_unica(self.cola)
        if not self.candado:
            sys.exit(0)
        self.cfg = cargar_config()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NOMBRE)
        ico = recurso("arbol_barakah.ico")
        if ES_WINDOWS and os.path.exists(ico):
            try:
                self.root.iconbitmap(default=ico)
            except tk.TclError:
                pass
        self.dpi = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        self.t = 0.0
        self._t_prev = time.perf_counter()
        self.oculto_pantalla = False
        self.aviso = None
        self.pendientes = []
        # Mensajes: lista remota (panel de Barakah) con copia local; respaldo: MENSAJES_ORIGINALES
        self.remoto = remoto.Remoto(carpeta_config(), VERSION, MENSAJES_ORIGINALES)
        self.remoto.consultar(latido=True)
        self.panel = None
        self.icono = None
        self.overlay = None
        self.copos_overlay = []
        self._guardado = None
        self._redib = None
        self._arrastre = None
        self.proximo = time.time() + 60       # primer mensaje un minuto después de abrir
        self.capa = VentanaCapa(self.root, cursor="fleur")
        self.capa.bind("<ButtonPress-1>", self._presionar)
        self.capa.bind("<B1-Motion>", self._arrastrar)
        self.capa.bind("<ButtonRelease-1>", self._soltar)
        self.capa.bind("<Double-Button-1>", lambda e: self.abrir_panel())
        self.capa.bind("<Button-3>", self._menu_contextual)
        self.arbol = self.capa.win
        self.construir_escena()
        self.colocar()
        self.aplicar_todo()
        self.iniciar_bandeja()
        self.sincronizar_inicio()
        self.root.after(60, self.tick)
        self.root.after(150, self.atender_cola)
        self.root.after(1500, self.revisar_pantalla)
        self.root.after(2500, self.revisar_mensajes)
        if self.cfg.get("primera_vez"):
            self.root.after(1800, self.bienvenida)

    # ---------------- árbol ----------------
    def escala_total(self):
        return max(0.5, min(2.0, self.cfg["escala"] / 100.0)) * self.dpi

    def construir_escena(self):
        self.escena = r3d.Escena(self.escala_total(), self.cfg.get("paleta", "barakah"),
                                 bool(self.cfg.get("regalos", True)), recurso("recursos"))
        self.W, self.H = self.escena.W, self.escena.H
        self._nieve_escena()

    def geo_arbol(self):
        x = self.cfg["x"] if self.cfg["x"] is not None else 0
        y = self.cfg["y"] if self.cfg["y"] is not None else 0
        return int(x), int(y), self.W, self.H

    def colocar(self, preset=None):
        if preset or self.cfg["x"] is None:
            if self.cfg["x"] is not None:
                l, t, r, b = area_trabajo(self.root, self.cfg["x"] + self.W // 2, self.cfg["y"] + self.H // 2)
            else:
                l, t, r, b = area_trabajo(self.root)
            preset = preset or "inf_der"
            margen = int(8 * self.dpi)
            pos = {
                "inf_der": (r - self.W - margen, b - self.H),
                "inf_izq": (l + margen, b - self.H),
                "sup_der": (r - self.W - margen, t + margen),
                "sup_izq": (l + margen, t + margen),
                "centro": ((l + r - self.W) // 2, (t + b - self.H) // 2),
            }[preset]
            self.cfg["x"], self.cfg["y"] = int(pos[0]), int(pos[1])
            self.guardar()
        x, y = self.cfg["x"], self.cfg["y"]
        if not punto_visible(self.root, x + self.W // 2, y + self.H // 2):
            self.cfg["x"] = None
            return self.colocar("inf_der")
        l, t, r, b = area_trabajo(self.root, x + self.W // 2, y + self.H // 2)
        x = max(l, min(x, r - self.W)) if r - l >= self.W else x
        y = max(t, min(y, b - self.H)) if b - t >= self.H else y
        self.cfg["x"], self.cfg["y"] = int(x), int(y)
        self.capa.mover(x, y)

    def redibujar(self):
        if self._redib:
            self.root.after_cancel(self._redib)
        self._redib = self.root.after(260, self._redibujar_ya)

    def _redibujar_ya(self):
        self._redib = None
        viejo_w, viejo_h = self.W, self.H
        self.construir_escena()
        if self.cfg["x"] is not None:  # la base del árbol queda en el mismo sitio
            self.cfg["x"] = int(self.cfg["x"] + viejo_w / 2 - self.W / 2)
            self.cfg["y"] = int(self.cfg["y"] + viejo_h - self.H)
        self.colocar()

    def _presionar(self, e):
        self._arrastre = (e.x_root - self.cfg["x"], e.y_root - self.cfg["y"])

    def _arrastrar(self, e):
        if self._arrastre:
            self.cfg["x"], self.cfg["y"] = e.x_root - self._arrastre[0], e.y_root - self._arrastre[1]
            self.capa.mover(self.cfg["x"], self.cfg["y"])

    def _soltar(self, e):
        if self._arrastre:
            self._arrastre = None
            self.guardar()

    def _menu_contextual(self, e):
        m = tk.Menu(self.arbol, tearoff=0)
        m.add_command(label="Abrir opciones…", command=self.abrir_panel)
        m.add_command(label="Ver un mensaje de prueba", command=lambda: self.probar())
        m.add_separator()
        m.add_command(label="Desactivar nieve" if self.cfg["nieve"] else "Activar nieve",
                      command=lambda: self.set("nieve", not self.cfg["nieve"]))
        m.add_command(label="Ocultar el árbol", command=lambda: self.set("mostrar_arbol", False))
        if HAY_BANDEJA:
            m.add_command(label="Volver atravesable (los clics pasan)",
                          command=lambda: self.set("atravesable", True))
        m.add_separator()
        m.add_command(label="Salir", command=self.salir)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            m.grab_release()

    # ---------------- nieve ----------------
    def _nieve_escena(self):
        activa = bool(self.cfg["nieve"]) and self.cfg["nieve_zona"] == "arbol"
        self.escena.nieve(min(150, int(self.cfg["nieve_cantidad"])) if activa else 0)

    def preparar_nieve(self):
        self._nieve_escena()
        if self.cfg["nieve"] and self.cfg["nieve_zona"] == "escritorio":
            self._crear_overlay(int(self.cfg["nieve_cantidad"]))
        else:
            self._quitar_overlay()
        self.actualizar_visibilidad()

    def _nuevo_copo(self, canvas, ancho, alto, escala):
        r = random.uniform(1.0, 2.8) * escala
        x = random.uniform(0, ancho)
        y = random.uniform(-alto, alto)
        color = random.choice([BLANCO, "#f3f6ff", "#e3eaf7"])
        item = canvas.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="")
        return [item, x, y, r, random.uniform(0.6, 1.3), random.uniform(0.2, 0.9),
                random.uniform(0.5, 1.6), random.uniform(0, 6.28)]

    def _crear_overlay(self, cant):
        if self.overlay is None:
            o = self.overlay = tk.Toplevel(self.root)
            o.overrideredirect(True)
            o.configure(bg=CLAVE)
            o.attributes("-topmost", True)
            if ES_WINDOWS:
                o.attributes("-transparentcolor", CLAVE)
            self.ov_w, self.ov_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            o.geometry("%dx%d+0+0" % (self.ov_w, self.ov_h))
            self.ov_canvas = tk.Canvas(o, bg=CLAVE, highlightthickness=0, bd=0,
                                       width=self.ov_w, height=self.ov_h)
            self.ov_canvas.pack()
            o.update_idletasks()
            estilo_ventana(o, atravesable=True, sin_activar=True)
        for f in self.copos_overlay:
            self.ov_canvas.delete(f[0])
        self.copos_overlay = [self._nuevo_copo(self.ov_canvas, self.ov_w, self.ov_h, self.dpi)
                              for _ in range(min(300, cant))]

    def _quitar_overlay(self):
        if self.overlay is not None:
            try:
                self.overlay.destroy()
            except tk.TclError:
                pass
        self.overlay = None
        self.copos_overlay = []

    def _mover_overlay(self, dt_s):
        vel = self.cfg["nieve_velocidad"] / 4.0
        t, escala, canvas = self.t, self.dpi, self.ov_canvas
        for f in self.copos_overlay:
            f[2] += 38.0 * f[4] * vel * escala * dt_s
            f[1] += math.sin(t * f[6] + f[7]) * f[5] * 18.0 * escala * dt_s
            if f[2] - f[3] > self.ov_h:
                f[2] = -f[3] - random.uniform(0, 30)
                f[1] = random.uniform(0, self.ov_w)
            r = f[3]
            canvas.coords(f[0], f[1] - r, f[2] - r, f[1] + r, f[2] + r)

    # ---------------- animación ----------------
    def tick(self):
        ahora = time.perf_counter()
        dt_s = min(0.1, ahora - self._t_prev)
        self._t_prev = ahora
        self.t += dt_s
        visible = self.cfg["mostrar_arbol"] and not self.oculto_pantalla
        try:
            if visible:
                self.escena.mover_nieve(self.t, dt_s, self.cfg["nieve_velocidad"] / 4.0)
                self.capa.pintar(self.escena.cuadro(self.t), self.cfg["x"], self.cfg["y"])
            if self.overlay is not None and not self.oculto_pantalla:
                self._mover_overlay(dt_s)
        except tk.TclError:
            pass
        activo = visible or (self.overlay is not None and not self.oculto_pantalla)
        fps = FLUIDEZ_FPS.get(self.cfg.get("fluidez"), 24) if activo else 4
        espera = max(5, int(1000 / fps - (time.perf_counter() - ahora) * 1000))
        self.root.after(espera, self.tick)

    # ---------------- visibilidad y ajustes ----------------
    def aplicar_todo(self):
        self.aplicar_opacidad()
        self.arbol.attributes("-topmost", bool(self.cfg["encima"]))
        self.preparar_nieve()
        self.aplicar_atravesable()

    def aplicar_opacidad(self):
        self.capa.alfa = int(255 * max(0.2, min(1.0, self.cfg["opacidad"] / 100.0)))

    def aplicar_atravesable(self):
        if not HAY_BANDEJA:
            self.cfg["atravesable"] = False
        self.capa.estilo(atravesable=bool(self.cfg["atravesable"]))

    def actualizar_visibilidad(self):
        mostrar = self.cfg["mostrar_arbol"] and not self.oculto_pantalla
        try:
            if mostrar:
                if not self.capa.visible:
                    self.capa.mostrar()
                    self.arbol.attributes("-topmost", bool(self.cfg["encima"]))
            else:
                self.capa.ocultar()
            if self.overlay is not None:
                if self.oculto_pantalla:
                    self.overlay.withdraw()
                elif self.overlay.state() == "withdrawn":
                    self.overlay.deiconify()
                    self.overlay.attributes("-topmost", True)
                    estilo_ventana(self.overlay, atravesable=True, sin_activar=True)
        except tk.TclError:
            pass

    def set(self, clave, valor):
        if self.cfg.get(clave) == valor:
            return
        self.cfg[clave] = valor
        if clave in ("escala", "paleta", "regalos"):
            self.redibujar()
        elif clave == "opacidad":
            self.aplicar_opacidad()
        elif clave == "encima":
            self.arbol.attributes("-topmost", bool(valor))
        elif clave == "atravesable":
            self.aplicar_atravesable()
        elif clave == "mostrar_arbol":
            self.actualizar_visibilidad()
        elif clave in ("nieve", "nieve_cantidad", "nieve_zona"):
            self.preparar_nieve()
        elif clave == "msg_intervalo":
            self.reprogramar()
        elif clave == "modo_discreto" and not valor and self.oculto_pantalla:
            self.oculto_pantalla = False
            self.actualizar_visibilidad()
            self.mostrar_siguiente()
        self.guardar()
        self._refrescar_controles()

    def _refrescar_controles(self):
        if self.icono is not None:
            try:
                self.icono.update_menu()
            except Exception:
                pass
        if self.panel is not None:
            self.panel.refrescar()

    def guardar(self):
        if self._guardado:
            self.root.after_cancel(self._guardado)
        self._guardado = self.root.after(500, self.guardar_ya)

    def guardar_ya(self):
        self._guardado = None
        guardar_config(self.cfg)

    def hwnds_propios(self):
        hs = set()
        for w in (self.arbol, self.overlay, self.aviso.win if self.aviso and not self.aviso.cerrado else None,
                  self.panel.win if self.panel else None):
            if w is not None:
                try:
                    h = hwnd_de(w)
                    if h:
                        hs.add(h)
                except tk.TclError:
                    pass
        return hs

    def revisar_pantalla(self):
        oculto = bool(self.cfg["modo_discreto"]) and pantalla_completa(self.hwnds_propios())
        if oculto != self.oculto_pantalla:
            self.oculto_pantalla = oculto
            if oculto and self.aviso is not None:  # el mensaje espera a que termine
                self.pendientes.insert(0, self.aviso.msg)
                self.aviso.cerrar(inmediato=True)
            self.actualizar_visibilidad()
            if not oculto:
                self.root.after(1200, self.mostrar_siguiente)
        self.root.after(1500, self.revisar_pantalla)

    # ---------------- mensajes ----------------
    def revisar_mensajes(self):
        """Un mensaje de Barakah cada N minutos, por turnos, todos los días."""
        if self.remoto.recoger():
            # Lista nueva desde el panel: la rotación vuelve al primer mensaje (el más reciente insertado)
            self.cfg["msg_indice"] = 0
            self.guardar()
        elif self.remoto.toca_consultar():
            self.remoto.consultar(latido=False)
        ahora = time.time()
        if self.cfg["mensajes_activos"] and ahora >= self.proximo:
            self.proximo = ahora + int(self.cfg["msg_intervalo"]) * 60
            ya_en_cola = any(m.get("rotacion") for m in self.pendientes)
            if not ya_en_cola:  # tras una pantalla completa larga, no se acumulan
                self.pendientes.append(self._mensaje(self.cfg["msg_indice"], rotacion=True))
                self.cfg["msg_indice"] = (self.cfg["msg_indice"] + 1) % len(self.remoto.mensajes)
                self.guardar()
        self.mostrar_siguiente()
        self.root.after(5000, self.revisar_mensajes)

    def _mensaje(self, indice, rotacion=False):
        lista = self.remoto.mensajes or MENSAJES_ORIGINALES
        return {"texto": lista[indice % len(lista)],
                "estilo": self.cfg["msg_estilo"], "cierre": self.cfg["msg_cierre"],
                "segundos": int(self.cfg["msg_segundos"]), "rotacion": rotacion}

    def reprogramar(self):
        self.proximo = time.time() + int(self.cfg["msg_intervalo"]) * 60

    def mostrar_siguiente(self):
        if self.aviso is not None or self.oculto_pantalla or not self.pendientes:
            return
        msg = self.pendientes.pop(0)
        self.aviso = Aviso(self, msg, self._aviso_cerrado)

    def _aviso_cerrado(self, aviso):
        if self.aviso is aviso:
            self.aviso = None
        self.root.after(800, self.mostrar_siguiente)

    def probar(self, msg=None):
        if msg is None:
            msg = self._mensaje(random.randrange(len(self.remoto.mensajes or MENSAJES_ORIGINALES)))
        if self.aviso is not None:
            self.aviso.cerrar(inmediato=True)
        self.pendientes.insert(0, msg)
        if self.oculto_pantalla:
            return
        self.root.after(100, self.mostrar_siguiente)

    def bienvenida(self):
        self.cfg["primera_vez"] = False
        if self.cfg.get("inicio_windows", True):   # se abre solo al encender el computador
            fijar_inicio(True)
            self.cfg["inicio_windows"] = leer_inicio() is not None or not ES_WINDOWS
        self.guardar()
        self.pendientes.insert(0, {
            "texto": "¡Hola! Soy el árbol de Navidad de Barakah. Arrástrame con el mouse a donde "
                     "quieras. Haz doble clic o clic derecho sobre mí para ver las opciones.",
            "estilo": "globo", "cierre": "auto", "segundos": 15})
        self.mostrar_siguiente()

    # ---------------- panel, bandeja e inicio ----------------
    def abrir_panel(self):
        if self.panel is not None:
            try:
                self.panel.win.deiconify()
                self.panel.win.lift()
                self.panel.win.focus_force()
                return
            except tk.TclError:
                self.panel = None
        self.panel = Panel(self)

    def iniciar_bandeja(self):
        if not HAY_BANDEJA:
            return

        def accion(nombre):
            return lambda icon, item: self.cola.put(nombre)

        menu = pystray.Menu(
            pystray.MenuItem("Abrir opciones", accion("panel"), default=True),
            pystray.MenuItem("Mostrar el árbol", accion("arbol"),
                             checked=lambda item: bool(self.cfg["mostrar_arbol"])),
            pystray.MenuItem("Nieve", accion("nieve"), checked=lambda item: bool(self.cfg["nieve"])),
            pystray.MenuItem("Atravesable (los clics pasan)", accion("atravesable"),
                             checked=lambda item: bool(self.cfg["atravesable"])),
            pystray.MenuItem("Ver un mensaje de prueba", accion("probar")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir", accion("salir")),
        )
        try:
            self.icono = pystray.Icon(APP_ID, imagen_icono(64), APP_NOMBRE, menu)
            threading.Thread(target=self.icono.run, daemon=True).start()
        except Exception:
            self.icono = None

    def atender_cola(self):
        try:
            while True:
                a = self.cola.get_nowait()
                if a == "panel":
                    self.abrir_panel()
                elif a == "arbol":
                    self.set("mostrar_arbol", not self.cfg["mostrar_arbol"])
                elif a == "nieve":
                    self.set("nieve", not self.cfg["nieve"])
                elif a == "atravesable":
                    self.set("atravesable", not self.cfg["atravesable"])
                elif a == "probar":
                    self.probar()
                elif a == "salir":
                    self.salir()
                    return
        except queue.Empty:
            pass
        self.root.after(150, self.atender_cola)

    def sincronizar_inicio(self):
        """Si el usuario movió el .exe, actualiza la ruta de inicio automático."""
        actual = leer_inicio()
        if not self.cfg.get("primera_vez"):
            self.cfg["inicio_windows"] = actual is not None
        if actual is not None and actual != comando_inicio():
            fijar_inicio(True)

    def restaurar(self):
        x, y = self.cfg["x"], self.cfg["y"]
        inicio = self.cfg["inicio_windows"]
        self.cfg = config_por_defecto()
        self.cfg.update({"primera_vez": False, "x": x, "y": y, "inicio_windows": inicio})
        self._redibujar_ya()
        self.aplicar_todo()
        self.reprogramar()
        self.guardar()

    def salir(self):
        self.guardar_ya()
        if self.icono is not None:
            try:
                self.icono.stop()
            except Exception:
                pass
        try:
            self.candado.close()
        except Exception:
            pass
        self.root.destroy()

    def ejecutar(self):
        self.root.mainloop()


# ----------------------------------------------------------------------------
# Panel de opciones
# ----------------------------------------------------------------------------
class Panel:
    def __init__(self, app):
        self.app = app
        self.cfg = app.cfg
        self._cargando = True
        self.v = {}
        self.sel = None
        d = app.dpi
        w = self.win = tk.Toplevel(app.root)
        w.title("Opciones · " + APP_NOMBRE)
        w.geometry("%dx%d" % (int(760 * d), int(680 * d)))
        w.minsize(int(620 * d), int(560 * d))
        w.configure(bg="#f7f3fa")
        self._estilos()
        cab = tk.Frame(w, bg=MORADO)
        cab.pack(fill="x")
        tk.Label(cab, text="✦  Árbol de Navidad Barakah", bg=MORADO, fg=DORADO,
                 font=(FUENTE, 14, "bold")).pack(side="left", padx=14, pady=10)
        tk.Label(cab, text="Panel de opciones · v" + VERSION, bg=MORADO, fg=BLANCO,
                 font=(FUENTE, 9)).pack(side="right", padx=14)
        nb = ttk.Notebook(w)
        nb.pack(fill="both", expand=True, padx=10, pady=(10, 4))
        self._tab_arbol(nb)
        self._tab_nieve(nb)
        self._tab_mensajes(nb)
        self._tab_general(nb)
        pie = ttk.Frame(w)
        pie.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Label(pie, text="Los cambios se guardan solos.", style="Nota.TLabel").pack(side="left")
        ttk.Button(pie, text="Cerrar panel", command=self.cerrar).pack(side="right")
        w.protocol("WM_DELETE_WINDOW", self.cerrar)
        self._cargando = False
        w.lift()
        w.focus_force()

    def _estilos(self):
        st = ttk.Style(self.win)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        fondo = "#f7f3fa"
        st.configure(".", background=fondo, font=(FUENTE, 10))
        st.configure("TFrame", background=fondo)
        st.configure("TLabel", background=fondo, foreground="#1d0d22")
        st.configure("Nota.TLabel", foreground="#6b5873", font=(FUENTE, 9))
        st.configure("Titulo.TLabel", foreground=MORADO, font=(FUENTE, 11, "bold"))
        st.configure("TLabelframe", background=fondo)
        st.configure("TLabelframe.Label", background=fondo, foreground=MORADO, font=(FUENTE, 10, "bold"))
        st.configure("TCheckbutton", background=fondo)
        st.configure("TRadiobutton", background=fondo)
        st.configure("TNotebook", background=fondo)
        st.configure("TNotebook.Tab", padding=(14, 6), font=(FUENTE, 10, "bold"))
        st.map("TNotebook.Tab", background=[("selected", DORADO)], foreground=[("selected", MORADO)])
        st.configure("Oro.TButton", background=DORADO, foreground=MORADO, font=(FUENTE, 10, "bold"))
        st.map("Oro.TButton", background=[("active", DORADO_CLARO)])
        st.configure("Treeview", rowheight=int(24 * self.app.dpi))
        st.configure("Treeview.Heading", font=(FUENTE, 9, "bold"))

    # Variables enlazadas a la configuración
    def _var(self, clave, tipo):
        v = tipo(value=self.cfg[clave])
        v.trace_add("write", lambda *a, k=clave, vv=v: self._cambio(k, vv))
        self.v[clave] = v
        return v

    def _cambio(self, clave, var):
        if self._cargando:
            return
        try:
            valor = var.get()
        except tk.TclError:
            return
        if isinstance(var, tk.IntVar):
            valor = int(round(float(valor)))
        self.app.set(clave, valor)

    def refrescar(self):
        self._cargando = True
        try:
            for k, v in self.v.items():
                try:
                    v.set(self.app.cfg[k])
                except tk.TclError:
                    pass
            self.cfg = self.app.cfg
        finally:
            self._cargando = False

    def _escala(self, padre, fila, texto, clave, de, a, sufijo=""):
        ttk.Label(padre, text=texto).grid(row=fila, column=0, sticky="w", pady=6)
        var = self._var(clave, tk.IntVar)
        ttk.Scale(padre, from_=de, to=a, variable=var, orient="horizontal").grid(
            row=fila, column=1, sticky="ew", padx=10)
        etiqueta = ttk.Label(padre, width=7)
        etiqueta.grid(row=fila, column=2, sticky="w")

        def mostrar(*_):
            try:
                etiqueta.config(text="%d%s" % (int(round(float(var.get()))), sufijo))
            except (tk.TclError, ValueError):
                pass
        var.trace_add("write", mostrar)
        mostrar()

    def _tab_arbol(self, nb):
        f = ttk.Frame(nb, padding=16)
        nb.add(f, text="Árbol")
        f.columnconfigure(1, weight=1)
        ttk.Checkbutton(f, text="Mostrar el árbol en el escritorio",
                        variable=self._var("mostrar_arbol", tk.BooleanVar)).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        self._escala(f, 1, "Tamaño", "escala", 50, 200, " %")
        self._escala(f, 2, "Opacidad", "opacidad", 30, 100, " %")
        ttk.Label(f, text="Adornos").grid(row=3, column=0, sticky="w", pady=6)
        est = ttk.Frame(f)
        est.grid(row=3, column=1, columnspan=2, sticky="w", padx=10)
        v = self._var("paleta", tk.StringVar)
        ttk.Radiobutton(est, text="Barakah (dorado y morado)", value="barakah", variable=v).pack(side="left", padx=(0, 14))
        ttk.Radiobutton(est, text="Clásico (rojo y dorado)", value="clasica", variable=v).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(est, text="Regalos al pie", variable=self._var("regalos", tk.BooleanVar)).pack(side="left")
        lf = ttk.LabelFrame(f, text="Posición", padding=10)
        lf.grid(row=4, column=0, columnspan=3, sticky="ew", pady=12)
        botones = [("↖ Arriba izquierda", "sup_izq"), ("↗ Arriba derecha", "sup_der"),
                   ("✛ Centro", "centro"), ("↙ Abajo izquierda", "inf_izq"),
                   ("↘ Abajo derecha", "inf_der")]
        for i, (txt, clave) in enumerate(botones):
            ttk.Button(lf, text=txt, command=lambda c=clave: self.app.colocar(c)).grid(
                row=i // 3, column=i % 3, padx=4, pady=4, sticky="ew")
        for i in range(3):
            lf.columnconfigure(i, weight=1)
        ttk.Label(lf, text="También puedes arrastrar el árbol con el mouse.",
                  style="Nota.TLabel").grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Checkbutton(f, text="Mantenerlo siempre encima de las ventanas",
                        variable=self._var("encima", tk.BooleanVar)).grid(
            row=5, column=0, columnspan=3, sticky="w", pady=4)
        cb = ttk.Checkbutton(f, text="Atravesable: los clics pasan a través del árbol",
                             variable=self._var("atravesable", tk.BooleanVar))
        cb.grid(row=6, column=0, columnspan=3, sticky="w", pady=4)
        nota = ("Con esta opción el árbol no se puede arrastrar. Para quitarla, usa el icono del "
                "árbol junto al reloj de Windows." if HAY_BANDEJA else
                "No disponible: falta el icono junto al reloj (pystray).")
        if not HAY_BANDEJA:
            cb.state(["disabled"])
        ttk.Label(f, text=nota, style="Nota.TLabel", wraplength=int(560 * self.app.dpi)).grid(
            row=7, column=0, columnspan=3, sticky="w")

    def _tab_nieve(self, nb):
        f = ttk.Frame(nb, padding=16)
        nb.add(f, text="Nieve")
        f.columnconfigure(1, weight=1)
        ttk.Checkbutton(f, text="Activar la nieve", variable=self._var("nieve", tk.BooleanVar)).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        self._escala(f, 1, "Cantidad de copos", "nieve_cantidad", 10, 300)
        self._escala(f, 2, "Velocidad", "nieve_velocidad", 1, 10)
        ttk.Label(f, text="Dónde cae").grid(row=3, column=0, sticky="nw", pady=6)
        z = ttk.Frame(f)
        z.grid(row=3, column=1, columnspan=2, sticky="w", padx=10, pady=6)
        v = self._var("nieve_zona", tk.StringVar)
        ttk.Radiobutton(z, text="Alrededor del árbol", value="arbol", variable=v).pack(anchor="w")
        ttk.Radiobutton(z, text="En todo el escritorio (no bloquea los clics)", value="escritorio",
                        variable=v).pack(anchor="w", pady=(4, 0))
        ttk.Label(f, text="Alrededor del árbol se dibujan como máximo 150 copos y en todo el "
                          "escritorio, 300, para no cargar el computador.",
                  style="Nota.TLabel", wraplength=int(560 * self.app.dpi)).grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(10, 0))

    def _tab_mensajes(self, nb):
        f = ttk.Frame(nb, padding=16)
        nb.add(f, text="Mensajes")
        ttk.Checkbutton(f, text="Mostrar los mensajes de Barakah",
                        variable=self._var("mensajes_activos", tk.BooleanVar)).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Label(f, text="Frecuencia").grid(row=1, column=0, sticky="w", pady=6)
        fr = ttk.Frame(f)
        fr.grid(row=1, column=1, sticky="w", padx=10)
        ttk.Label(fr, text="Un mensaje cada").pack(side="left")
        ttk.Spinbox(fr, values=INTERVALOS, width=4, state="readonly",
                    textvariable=self._var("msg_intervalo", tk.IntVar)).pack(side="left", padx=6)
        ttk.Label(fr, text="minutos, todos los días").pack(side="left")
        ttk.Label(f, text="Se cierra").grid(row=2, column=0, sticky="w", pady=6)
        ci = ttk.Frame(f)
        ci.grid(row=2, column=1, sticky="w", padx=10)
        v = self._var("msg_cierre", tk.StringVar)
        ttk.Radiobutton(ci, text="Con un clic", value="clic", variable=v).pack(side="left", padx=(0, 14))
        ttk.Radiobutton(ci, text="Sola, después de", value="auto", variable=v).pack(side="left")
        ttk.Spinbox(ci, from_=5, to=120, increment=5, width=5,
                    textvariable=self._var("msg_segundos", tk.IntVar)).pack(side="left", padx=6)
        ttk.Label(ci, text="segundos").pack(side="left")
        ttk.Label(f, text="Los cinco mensajes de Barakah aparecen por turnos. Sus textos vienen "
                          "incluidos en la aplicación y no se pueden editar ni borrar.",
                  style="Nota.TLabel", wraplength=int(560 * self.app.dpi)).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(14, 6))
        self.lbl_proximo = ttk.Label(f, text="", style="Titulo.TLabel")
        self.lbl_proximo.grid(row=5, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Button(f, text="Ver un mensaje ahora", style="Oro.TButton",
                   command=lambda: self.app.probar()).grid(row=6, column=0, columnspan=2, sticky="w", pady=8)
        self._actualizar_proximo()

    def _actualizar_proximo(self):
        try:
            if not self.app.cfg["mensajes_activos"]:
                texto = "Mensajes desactivados."
            else:
                cuando = dt.datetime.fromtimestamp(self.app.proximo)
                hora = cuando.strftime("%I:%M %p").lstrip("0").replace("AM", "a. m.").replace("PM", "p. m.")
                texto = "Próximo mensaje: %s" % hora
            self.lbl_proximo.config(text=texto)
            self.win.after(5000, self._actualizar_proximo)
        except tk.TclError:
            pass

    def _tab_general(self, nb):
        f = ttk.Frame(nb, padding=16)
        nb.add(f, text="General")
        self.v_inicio = tk.BooleanVar(value=leer_inicio() is not None)
        cb = ttk.Checkbutton(f, text="Abrir el árbol automáticamente al encender el computador",
                             variable=self.v_inicio, command=self._cambiar_inicio)
        cb.pack(anchor="w", pady=4)
        if not ES_WINDOWS:
            cb.state(["disabled"])
        ttk.Checkbutton(f, text="Modo discreto: ocultarlo durante presentaciones, videos y juegos "
                                "en pantalla completa",
                        variable=self._var("modo_discreto", tk.BooleanVar)).pack(anchor="w", pady=4)
        flu = ttk.LabelFrame(f, text="Fluidez de la animación", padding=10)
        flu.pack(fill="x", pady=12)
        v = self._var("fluidez", tk.StringVar)
        for valor, txt in (("ahorro", "Ahorro (portátiles con batería)"), ("normal", "Normal"),
                           ("alta", "Alta")):
            ttk.Radiobutton(flu, text=txt, value=valor, variable=v).pack(side="left", padx=(0, 16))
        b = ttk.Frame(f)
        b.pack(fill="x", pady=12)
        ttk.Button(b, text="Restaurar valores de fábrica", command=self._restaurar).pack(side="left")
        ttk.Button(b, text="Cerrar el árbol (salir)", command=self.app.salir).pack(side="right")
        ttk.Label(f, text="Privacidad: el árbol recibe los mensajes de Barakah por internet y, al abrirse, envía un "
                          "registro anónimo (identificador aleatorio, versión y sistema) a la Corporación Cultural y "
                          "Artística Barakah para contar instalaciones. No se guardan nombres, correos, direcciones IP ni archivos.",
                  style="Nota.TLabel", wraplength=int(600 * self.app.dpi)).pack(anchor="w", pady=(18, 0))
        ttk.Label(f, text="Configuración guardada en: " + RUTA_CONFIG, style="Nota.TLabel",
                  wraplength=int(600 * self.app.dpi)).pack(anchor="w", pady=(18, 0))

    def _cambiar_inicio(self):
        activar = bool(self.v_inicio.get())
        if fijar_inicio(activar):
            self.app.cfg["inicio_windows"] = activar
            self.app.guardar()
        else:
            self.v_inicio.set(not activar)
            messagebox.showwarning(APP_NOMBRE, "No se pudo cambiar el inicio automático.", parent=self.win)

    def _restaurar(self):
        if messagebox.askyesno(APP_NOMBRE, "¿Restaurar los valores de fábrica? La posición del árbol "
                                           "se conserva.", parent=self.win):
            self.app.restaurar()
            self.cfg = self.app.cfg
            self.refrescar()

    def cerrar(self):
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.app.panel = None


def main():
    try:
        AppArbol().ejecutar()
    except SystemExit:
        raise
    except Exception as e:  # muestra el error en lugar de cerrarse en silencio
        import traceback
        ruta = os.path.join(carpeta_config(), "error.log")
        with open(ruta, "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP_NOMBRE, "Ocurrió un error y el árbol se cerró.\n\n%s\n\n"
                                             "Detalle guardado en:\n%s" % (e, ruta))
        except Exception:
            pass


if __name__ == "__main__":
    main()
