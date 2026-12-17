# -*- coding: utf-8 -*-
"""
Motor de render del Árbol de Navidad Barakah.
Dibuja un árbol con volumen (agujas iluminadas, puntas nevadas, profundidad),
esferas brillantes, estrella facetada, luces con resplandor, regalos y nieve.
Trabaja con imágenes premultiplicadas BGRA (formato que usa Windows para la
transparencia por píxel con UpdateLayeredWindow).
"""
import math
import os
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W0, H0 = 300, 470          # lienzo lógico (se multiplica por la escala)
CX = 150.0
APEX, BOTTOM, RMAX = 86.0, 392.0, 128.0
ESTRELLA = (150.0, 62.0)
SS = 2                     # supermuestreo para bordes suaves

PALETAS = {
    # Paleta oficial Barakah: dorado #faba2f, dorado brillo #fecb4a, morado #301638, blanco
    "barakah": [(250, 186, 47), (100, 40, 118), (254, 214, 120), (238, 234, 244),
                (232, 160, 30), (128, 56, 148)],
    "clasica": [(200, 20, 34), (250, 186, 47), (220, 34, 44), (236, 236, 242),
                (170, 14, 26), (254, 214, 120)],
}
LUZ = np.array([-0.5, -0.62, 0.6], dtype=np.float32)
LUZ /= np.linalg.norm(LUZ)


# ---------------------------------------------------------------------------
# utilidades
# ---------------------------------------------------------------------------
def _mezcla(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _escalar(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)


def _verde(b):
    paradas = [(0.0, (3, 16, 9)), (0.4, (10, 50, 28)), (0.75, (24, 86, 46)),
               (1.0, (48, 120, 64)), (1.3, (96, 160, 98))]
    if b <= paradas[0][0]:
        return paradas[0][1]
    for (b0, c0), (b1, c1) in zip(paradas, paradas[1:]):
        if b <= b1:
            return _mezcla(c0, c1, (b - b0) / (b1 - b0))
    return paradas[-1][1]


def radio(y):
    t = (y - APEX) / (BOTTOM - APEX)
    if t <= 0:
        return 0.0
    t = min(t, 1.0)
    f = (t * 6.0 + 0.3) % 1.0
    return RMAX * (t ** 0.88) * (0.64 + 0.36 * f ** 0.75)


def a_premult(img):
    """PIL RGBA -> numpy float32 BGRA premultiplicado."""
    a = np.asarray(img.convert("RGBA"), dtype=np.float32)
    al = a[..., 3:4] / 255.0
    out = np.empty_like(a)
    out[..., 0] = a[..., 2] * al[..., 0]
    out[..., 1] = a[..., 1] * al[..., 0]
    out[..., 2] = a[..., 0] * al[..., 0]
    out[..., 3] = a[..., 3]
    return out


def premult_a_pil(arr):
    """numpy BGRA premultiplicado (uint8 o float) -> PIL RGBA."""
    a = arr.astype(np.float32)
    al = np.maximum(a[..., 3:4], 1e-3) / 255.0
    rgb = np.clip(a[..., [2, 1, 0]] / al, 0, 255)
    rgb[a[..., 3] < 0.5] = 0
    return Image.fromarray(np.dstack([rgb, a[..., 3]]).astype(np.uint8), "RGBA")


def _suave(capa, r):
    return capa.convert("RGBa").filter(ImageFilter.GaussianBlur(r)).convert("RGBA")


def resplandor(radio_px, color, dureza=0.45, nucleo=0.0):
    """Sprite de luz (gaussiano) premultiplicado, listo para sumar."""
    R = max(2, int(math.ceil(radio_px)))
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1].astype(np.float32)
    d = np.sqrt(xx * xx + yy * yy) / radio_px
    g = np.exp(-(d / dureza) ** 2)
    if nucleo:
        g = g + nucleo * np.exp(-(d / (dureza * 0.25)) ** 2)
    g = np.clip(g, 0, 1) * (d < 1.0)
    g[g < 0.025] = 0
    out = np.zeros((2 * R + 1, 2 * R + 1, 4), np.float32)
    out[..., 0] = color[2] * g
    out[..., 1] = color[1] * g
    out[..., 2] = color[0] * g
    out[..., 3] = 255 * g
    return out


def destello(largo_px, grosor_px, color, brazos=4, angulo=0.0):
    """Sprite de destello en cruz (efecto de brillo de joya)."""
    R = max(3, int(math.ceil(largo_px)))
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1].astype(np.float32)
    g = np.zeros_like(xx)
    for k in range(brazos // 2):
        a = angulo + k * math.pi / (brazos // 2)
        u = xx * math.cos(a) + yy * math.sin(a)
        v = -xx * math.sin(a) + yy * math.cos(a)
        g += np.exp(-(v / grosor_px) ** 2) * np.clip(1 - np.abs(u) / largo_px, 0, 1) ** 2
    d = np.sqrt(xx * xx + yy * yy)
    g += np.exp(-(d / (grosor_px * 2.2)) ** 2)
    g = np.clip(g, 0, 1)
    g[g < 0.025] = 0
    out = np.zeros((2 * R + 1, 2 * R + 1, 4), np.float32)
    out[..., 0] = color[2] * g
    out[..., 1] = color[1] * g
    out[..., 2] = color[0] * g
    out[..., 3] = 255 * g
    return out


def sumar(dst, spr, cx, cy, k):
    """Suma (luz) un sprite premultiplicado sobre dst (float32), centrado en cx, cy."""
    if k <= 0.003:
        return
    h, w = spr.shape[:2]
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(dst.shape[1], x0 + w), min(dst.shape[0], y0 + h)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sub = dst[dy0:dy1, dx0:dx1]
    tmp = sub.astype(np.float32)
    tmp += spr[dy0 - y0:dy1 - y0, dx0 - x0:dx1 - x0] * k
    np.minimum(tmp, 255.0, out=tmp)
    np.minimum(tmp[..., :3], tmp[..., 3:4], out=tmp[..., :3])
    sub[...] = tmp


def sobre(dst, spr, cx, cy, k=1.0):
    """Pone un sprite premultiplicado encima de dst (composición normal)."""
    h, w = spr.shape[:2]
    x0, y0 = int(round(cx - w / 2)), int(round(cy - h / 2))
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(dst.shape[1], x0 + w), min(dst.shape[0], y0 + h)
    if dx1 <= dx0 or dy1 <= dy0:
        return
    sub = dst[dy0:dy1, dx0:dx1]
    parte = spr[dy0 - y0:dy1 - y0, dx0 - x0:dx1 - x0]
    if k != 1.0:
        parte = parte * k
    tmp = sub.astype(np.float32)
    tmp *= (1.0 - parte[..., 3:4] * (1.0 / 255.0))
    tmp += parte
    sub[...] = tmp


# ---------------------------------------------------------------------------
# fuentes de la marca (Cinzel y Montserrat, licencia OFL) con respaldo de Windows
# ---------------------------------------------------------------------------
_CACHE_FUENTES = {}


def fuente(nombre, tam, peso, carpeta):
    clave = (nombre, int(tam), peso)
    if clave in _CACHE_FUENTES:
        return _CACHE_FUENTES[clave]
    f = None
    ruta = os.path.join(carpeta or "", nombre + ".ttf")
    try:
        f = ImageFont.truetype(ruta, int(tam))
        try:
            f.set_variation_by_axes([peso])
        except Exception:
            pass
    except Exception:
        windir = os.environ.get("WINDIR", r"C:\Windows")
        alternas = {"Cinzel": ["georgiab.ttf", "georgia.ttf"],
                    "Montserrat": ["seguisb.ttf" if peso >= 600 else "segoeui.ttf", "arial.ttf"]}
        for alt in alternas.get(nombre, []) + ["DejaVuSans.ttf"]:
            for base in (os.path.join(windir, "Fonts"), "/usr/share/fonts/truetype/dejavu"):
                try:
                    f = ImageFont.truetype(os.path.join(base, alt), int(tam))
                    break
                except Exception:
                    continue
            if f:
                break
    if f is None:
        try:
            f = ImageFont.load_default(int(tam))
        except TypeError:
            f = ImageFont.load_default()
    _CACHE_FUENTES[clave] = f
    return f


# ---------------------------------------------------------------------------
# esferas (bolitas) con sombreado, reflejo especular y brillo
# ---------------------------------------------------------------------------
def render_esfera(R, color, escarcha, rng):
    S = int(math.ceil(R)) * 2 + 4
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    c = S / 2.0
    dx, dy = (xx + 0.5 - c) / R, (yy + 0.5 - c) / R
    d2 = dx * dx + dy * dy
    borde = np.clip((1 - np.sqrt(d2)) * R + 0.5, 0, 1)
    nz = np.sqrt(np.clip(1 - d2, 0, 1))
    difusa = np.clip(dx * LUZ[0] + dy * LUZ[1] + nz * LUZ[2], 0, 1)
    rz = 2 * nz * nz - 1
    rx, ry = 2 * nz * dx, 2 * nz * dy
    esp = np.clip(rx * LUZ[0] + ry * LUZ[1] + rz * LUZ[2], 0, 1)
    l2 = np.array([0.55, 0.45, 0.7], np.float32)
    l2 /= np.linalg.norm(l2)
    esp2 = np.clip(rx * l2[0] + ry * l2[1] + rz * l2[2], 0, 1)
    fres = (1 - nz) ** 2.5
    col = np.array(color, np.float32)
    rgb = col[None, None, :] * (0.16 + 0.95 * difusa[..., None])
    rgb += 255 * (esp ** 70)[..., None] * 1.0
    rgb += 255 * (esp ** 9)[..., None] * 0.22
    rgb += np.array([255, 205, 130], np.float32) * ((esp2 ** 45) * 0.55)[..., None]
    rgb += np.array([255, 200, 120], np.float32) * (fres * np.clip(dy + 0.2, 0, 1) * 0.35)[..., None]
    if escarcha:
        ruido = np.random.default_rng(rng.randint(0, 10 ** 6)).random(d2.shape)
        chispa = (ruido > 0.965) * (0.35 + 0.9 * difusa)
        rgb += 255 * chispa[..., None] * 0.55
    rgb = np.clip(rgb, 0, 255)
    img = Image.fromarray(np.dstack([rgb, borde * 255]).astype(np.uint8), "RGBA")
    # tapa dorada
    pad = int(R * 0.45) + 2
    lienzo = Image.new("RGBA", (S, S + pad), (0, 0, 0, 0))
    lienzo.paste(img, (0, pad))
    dr = ImageDraw.Draw(lienzo)
    tw, th = R * 0.46, R * 0.32
    x0, y0 = c - tw / 2, pad + c - R - th * 0.55
    pasos = max(4, int(tw))
    for i in range(pasos):
        f = i / (pasos - 1)
        luz = 0.55 + 0.75 * math.exp(-((f - 0.3) / 0.25) ** 2)
        dr.line([(x0 + f * tw, y0), (x0 + f * tw, y0 + th)], fill=_escalar((214, 160, 50), luz) + (255,),
                width=max(1, int(tw / pasos) + 1))
    dr.arc([c - tw * 0.22, y0 - th * 0.9, c + tw * 0.22, y0 + th * 0.2], 180, 360,
           fill=(230, 190, 90, 255), width=max(1, int(R * 0.07)))
    return lienzo, pad


# ---------------------------------------------------------------------------
# escena completa
# ---------------------------------------------------------------------------
class Escena:
    def __init__(self, escala, paleta="barakah", regalos=True, carpeta_fuentes=None, semilla=2026):
        self.s = float(escala)
        self.paleta = paleta if paleta in PALETAS else "barakah"
        self.regalos = regalos
        self.fuentes = carpeta_fuentes
        self.W, self.H = int(W0 * self.s), int(H0 * self.s)
        self.rng = random.Random(semilla)
        self._construir()
        self.nieve(0)

    # ---------- construcción estática ----------
    def _construir(self):
        k = self.s * SS
        Wb, Hb = int(W0 * k), int(H0 * k)
        rng = self.rng
        P = lambda x, y: (x * k, y * k)

        suelo = Image.new("RGBA", (Wb, Hb), (0, 0, 0, 0))
        self._dibujar_suelo(suelo, k, rng)

        atras = Image.new("RGBA", (Wb, Hb), (0, 0, 0, 0))
        frente = Image.new("RGBA", (Wb, Hb), (0, 0, 0, 0))
        # silueta interior oscura para que no se vea a través del árbol
        izq, der = [], []
        y = APEX + 6
        while y <= BOTTOM - 4:
            r = radio(y) * 0.8
            izq.append(P(CX - r, y))
            der.append(P(CX + r, y))
            y += 2
        ImageDraw.Draw(atras).polygon(izq + der[::-1], fill=(6, 26, 15, 255))
        ImageDraw.Draw(atras).rectangle([*P(CX - 7, BOTTOM - 20), *P(CX + 7, BOTTOM + 8)],
                                        fill=(58, 36, 20, 255))
        ramas = self._ramas(rng)
        da, df = ImageDraw.Draw(atras), ImageDraw.Draw(frente)
        for z, tallo, agujas in ramas:
            d = da if z < -0.2 else df
            d.line([P(*tallo[0]), P(*tallo[1])], fill=_verde(0.25 + 0.2 * z) + (255,),
                   width=max(1, int(1.4 * k)))
            for (x0, y0, x1, y1, col, ancho) in agujas:
                d.line([P(x0, y0), P(x1, y1)], fill=col + (255,), width=max(1, int(ancho * k)))
        arbol = Image.alpha_composite(_suave(atras, 0.9 * k), frente)

        # luces: bombillos fijos + halo cálido estático (las luces titilan encima)
        self.luces = []
        bombillos = Image.new("RGBA", (Wb, Hb), (0, 0, 0, 0))
        db = ImageDraw.Draw(bombillos)
        for _ in range(78):
            y = rng.uniform(APEX + 16, BOTTOM - 8)
            r = radio(y)
            th = rng.uniform(-1.35, 1.35)
            z = math.cos(th)
            x = CX + r * 0.86 * math.sin(th)
            yy = y + r * 0.06 * z
            rb = 1.3 + 0.5 * z
            db.ellipse([*P(x - rb, yy - rb), *P(x + rb, yy + rb)], fill=(255, 238, 196, 255))
            self.luces.append((x, yy, z, rng.uniform(0, 6.28), rng.uniform(1.2, 3.4),
                               rng.random() < 0.18))
        halo = _suave(bombillos, 3.5 * k)
        arbol = Image.alpha_composite(arbol, self._tenir(halo, (255, 190, 90), 0.55))
        arbol = Image.alpha_composite(arbol, bombillos)

        # guirnaldas de cuentas doradas
        self._guirnaldas(arbol, k)

        # esferas
        self.esferas = []
        colores = PALETAS[self.paleta]
        puestos = []
        intentos = 0
        while len(puestos) < 25 and intentos < 4000:
            intentos += 1
            y = rng.uniform(APEX + 30, BOTTOM - 16)
            r = radio(y)
            th = rng.uniform(-1.15, 1.15)
            z = math.cos(th)
            t = (y - APEX) / (BOTTOM - APEX)
            R = rng.uniform(7.0, 10.5) * (0.78 + 0.3 * z) * (0.7 + 0.42 * t)
            x = CX + r * 0.84 * math.sin(th)
            yy = y + r * 0.06 * z + 3
            if any((x - a) ** 2 + (yy - b) ** 2 < ((R + c) * 1.08) ** 2 for a, b, c, _ in puestos):
                continue
            puestos.append((x, yy, R, z))
        puestos.sort(key=lambda p: p[3])
        for i, (x, yy, R, z) in enumerate(puestos):
            color = colores[i % len(colores)]
            spr, pad = render_esfera(R * k, color, rng.random() < 0.3, rng)
            arbol.alpha_composite(spr, (int(x * k - spr.width / 2), int(yy * k - spr.height / 2 - pad / 2)))
            self.esferas.append((x - R * 0.38, yy - R * 0.42, R, rng.uniform(0, 6.28), rng.uniform(0.35, 0.8)))

        self._estrella(arbol, k)

        base = Image.alpha_composite(suelo, arbol)
        if self.regalos:
            self._regalos(base, k, rng)
        base = base.resize((self.W, self.H), Image.LANCZOS)
        b = a_premult(base)
        b[b[..., 3] < 6] = 0      # los bordes casi invisibles no capturan clics
        self.base = np.ascontiguousarray(b.astype(np.uint8))

        # sprites animados (a escala final)
        s = self.s
        self.spr_luz = [resplandor((7 + 5 * z) * s, (255, 200, 110), 0.42, 0.9) for z in (0.0, 0.5, 1.0)]
        self.spr_luz_viva = resplandor(9 * s, (255, 236, 200), 0.38, 1.2)
        self.spr_halo = resplandor(64 * s, (255, 196, 96), 0.5, 0.0)
        self.spr_glare = destello(46 * s, 1.1 * s, (255, 238, 190), 4, 0.0)
        self.spr_glare2 = destello(24 * s, 0.9 * s, (255, 230, 170), 4, math.pi / 4)
        self.spr_brillo = [destello(R * s * 1.5, 0.6 * s, (255, 250, 235), 4, 0.0) for R in (6, 8, 10)]
        self.spr_rayos = self._rayos(s)
        self.spr_chispa = destello(5 * s, 0.5 * s, (255, 255, 255), 4, 0.0)
        self.spr_copos = [resplandor(r * s, (255, 255, 255), 0.62, 0.0) for r in (1.3, 1.8, 2.4, 3.0)]
        self.spr_bokeh = [resplandor(r * s, (240, 246, 255), 0.85, 0.0) * 0.32 for r in (5.5, 7.5)]
        for b in self.spr_bokeh:
            b[b[..., 3] < 6] = 0

    @staticmethod
    def _tenir(capa, color, fuerza):
        a = np.asarray(capa, dtype=np.float32)
        out = np.zeros_like(a)
        out[..., 0], out[..., 1], out[..., 2] = color
        out[..., 3] = np.clip(a[..., 3] * fuerza, 0, 255)
        return Image.fromarray(out.astype(np.uint8), "RGBA")

    def _ramas(self, rng):
        ramas = []
        y = APEX + 3
        while y < BOTTOM:
            r = radio(y)
            t = (y - APEX) / (BOTTOM - APEX)
            if r > 1.5:
                n = 3 + int(r * 0.3)
                desfase = rng.random() * 6.283
                for i in range(n):
                    th = desfase + 6.283 * i / n + rng.uniform(-0.18, 0.18)
                    z, sx = math.cos(th), math.sin(th)
                    L = r * rng.uniform(0.9, 1.1)
                    punta = (CX + L * sx, y + r * 0.1 * z + r * 0.14 * abs(sx) + rng.uniform(-1.5, 1.5) + 2)
                    base = (CX + 0.42 * L * sx, y - r * 0.14 + r * 0.05 * z)
                    fr = (t * 6.0 + 0.3) % 1.0           # posición dentro del piso
                    luz = (0.6 + 0.28 * z - 0.26 * sx + 0.12 * (1 - t)) * (0.55 + 0.5 * fr ** 0.7)
                    prof = 0.32 + 0.68 * ((z + 1) / 2) ** 0.8
                    vx, vy = punta[0] - base[0], punta[1] - base[1]
                    largo = math.hypot(vx, vy) or 1.0
                    rocio = largo < 0.35 * L
                    ang0 = math.atan2(vy, vx)
                    agujas = []
                    m = 4 + int(L / 9)
                    for j in range(m):
                        sp = 0.12 + 0.88 * (j + rng.random() * 0.6) / m
                        px, py = base[0] + vx * sp, base[1] + vy * sp
                        for q in range(8):
                            if rocio:
                                ang = rng.uniform(-math.pi, math.pi) * 0.9 + math.pi / 2 * 0.25
                            else:
                                lado = 1 if q % 2 else -1
                                ang = ang0 + lado * rng.uniform(0.45, 1.05)
                            ln = rng.uniform(3.4, 7.0) * (0.55 + 0.45 * sp) * (0.8 + 0.25 * t)
                            ex, ey = px + math.cos(ang) * ln, py + math.sin(ang) * ln + 1.0
                            b = luz * prof * rng.uniform(0.82, 1.18)
                            col = _verde(b)
                            if sp > 0.8 and rng.random() < 0.11 * (0.5 + 0.5 * z) * (1.0 if luz > 0.5 else 0.4):
                                col = _mezcla(col, (214, 228, 232), rng.uniform(0.35, 0.7) * prof)
                            agujas.append((px, py, ex, ey, col, 1.2 if z > -0.2 else 1.05))
                    ramas.append((z, (base, punta), agujas))
            y += 4.6
        ramas.sort(key=lambda r: r[0])
        return ramas

    def _guirnaldas(self, img, k):
        d = ImageDraw.Draw(img)
        for y_ini, caida in ((142, 34), (214, 40), (290, 46)):
            u = 0.0
            while u <= 1.0:
                th = -1.3 + 2.6 * u
                y = y_ini + caida * u + 7 * math.sin(math.pi * u)
                r = radio(y) * 0.9
                z = math.cos(th)
                if z > 0.15:
                    x = CX + r * math.sin(th)
                    yy = y + r * 0.06 * z
                    rb = 1.35 * k
                    luz = 0.55 + 0.45 * z
                    d.ellipse([x * k - rb, yy * k - rb, x * k + rb, yy * k + rb],
                              fill=_escalar((214, 150, 36), luz) + (255,))
                    rh = rb * 0.45
                    d.ellipse([x * k - rb * 0.4 - rh, yy * k - rb * 0.4 - rh, x * k - rb * 0.4 + rh,
                               yy * k - rb * 0.4 + rh], fill=(255, 240, 190, 255))
                u += 0.012

    def _estrella(self, img, k):
        cx, cy = ESTRELLA
        Ro, Ri, h = 25.0, 10.5, 11.0
        pts = []
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            r = Ro if i % 2 == 0 else Ri
            pts.append((r * math.cos(a), r * math.sin(a)))
        capa = Image.new("RGBA", img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(capa)
        for i in range(10):
            p1, p2 = pts[i], pts[(i + 1) % 10]
            a = np.array([p1[0], p1[1], 0.0])
            b = np.array([p2[0], p2[1], 0.0])
            c = np.array([0.0, 0.0, h])
            n = np.cross(b - c, a - c)
            n /= np.linalg.norm(n)
            if n[2] < 0:
                n = -n
            luz = float(np.dot(n, LUZ))
            col = _mezcla((150, 92, 10), (250, 186, 47), luz * 1.4) if luz < 0.7 else \
                _mezcla((250, 186, 47), (255, 244, 200), (luz - 0.7) / 0.3)
            d.polygon([((cx + p1[0]) * k, (cy + p1[1]) * k), ((cx + p2[0]) * k, (cy + p2[1]) * k),
                       (cx * k, cy * k)], fill=col + (255,))
        contorno = [((cx + x) * k, (cy + y) * k) for x, y in pts]
        d.line(contorno + [contorno[0]], fill=(255, 220, 130, 255), width=max(1, int(0.8 * k)), joint="curve")
        img.alpha_composite(capa)

    def _rayos(self, s):
        R = int(78 * s)
        base = Image.new("L", (2 * R + 1, 2 * R + 1), 0)
        d = ImageDraw.Draw(base)
        rng = random.Random(7)
        for i in range(12):
            a = i * math.pi / 6 + rng.uniform(-0.05, 0.05)
            L = R * rng.uniform(0.6, 1.0)
            w = 0.035
            d.polygon([(R + math.cos(a - w) * 6 * s, R + math.sin(a - w) * 6 * s),
                       (R + math.cos(a) * L, R + math.sin(a) * L),
                       (R + math.cos(a + w) * 6 * s, R + math.sin(a + w) * 6 * s)], fill=150)
        base = base.filter(ImageFilter.GaussianBlur(1.2 * s))
        yy, xx = np.mgrid[-R:R + 1, -R:R + 1].astype(np.float32)
        caida = np.clip(1 - np.sqrt(xx * xx + yy * yy) / R, 0, 1) ** 1.5
        cuadros = []
        for f in range(24):
            g = np.asarray(base.rotate(f * 30.0 / 24, resample=Image.BICUBIC), np.float32) / 255.0 * caida
            spr = np.zeros(g.shape + (4,), np.float32)
            spr[..., 0], spr[..., 1], spr[..., 2], spr[..., 3] = 150 * g, 215 * g, 255 * g, 255 * g
            cuadros.append(spr)
        return cuadros

    def _dibujar_suelo(self, img, k, rng):
        nieve = Image.new("L", img.size, 0)
        d = ImageDraw.Draw(nieve)
        d.ellipse([18 * k, 410 * k, 282 * k, 462 * k], fill=255)
        for _ in range(9):
            x = rng.uniform(75, 225)
            w = rng.uniform(26, 48)
            d.ellipse([(x - w) * k, rng.uniform(402, 414) * k, (x + w) * k, 450 * k], fill=255)
        mascara = nieve.filter(ImageFilter.GaussianBlur(3.5 * k))
        yy = np.linspace(0, 1, img.size[1])[:, None]
        tono = np.empty((img.size[1], img.size[0], 3), np.float32)
        claro, sombra = np.array([248, 251, 255]), np.array([196, 212, 236])
        mezcla = np.clip((yy - 0.86) / 0.13, 0, 1)
        tono[:] = (claro + (sombra - claro) * mezcla[..., None])
        capa = Image.fromarray(np.dstack([tono, np.asarray(mascara)]).astype(np.uint8), "RGBA")
        # sombra azulada bajo el árbol y los regalos
        sombra_c = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sombra_c).ellipse([52 * k, 398 * k, 248 * k, 430 * k], fill=(70, 90, 130, 150))
        sombra_c = _suave(sombra_c, 7 * k)
        img.alpha_composite(capa)
        img.alpha_composite(sombra_c)
        # brillos de escarcha fijos
        dr = ImageDraw.Draw(img)
        self.chispas = []
        for _ in range(60):
            x, y = rng.uniform(30, 270), rng.uniform(416, 456)
            if ((x - 150) / 130) ** 2 + ((y - 436) / 24) ** 2 > 1:
                continue
            r = rng.uniform(0.4, 0.9) * k
            dr.ellipse([x * k - r, y * k - r, x * k + r, y * k + r], fill=(255, 255, 255, 255))
            if rng.random() < 0.4:
                self.chispas.append((x, y, rng.uniform(0, 6.28), rng.uniform(0.6, 1.6)))

    def _caja(self, img, k, x, yb, w, h, dp, color, cinta, logo=False):
        d = ImageDraw.Draw(img)
        ox, oy = dp * 0.62, -dp * 0.5
        K = lambda pts: [(a * k, b * k) for a, b in pts]
        frente = [(x, yb - h), (x + w, yb - h), (x + w, yb), (x, yb)]
        techo = [(x, yb - h), (x + w, yb - h), (x + w + ox, yb - h + oy), (x + ox, yb - h + oy)]
        lado = [(x + w, yb - h), (x + w + ox, yb - h + oy), (x + w + ox, yb + oy), (x + w, yb)]
        self._poligono_grad(img, K(frente), _escalar(color, 1.02), _escalar(color, 0.72), True)
        self._poligono_grad(img, K(techo), _escalar(color, 1.25), _escalar(color, 1.05), True)
        self._poligono_grad(img, K(lado), _escalar(color, 0.62), _escalar(color, 0.45), False)
        # cintas
        cw = w * 0.15
        cx = x + w * 0.5
        bh = cw * 0.9 if logo else cw
        by = yb - h * 0.74 if logo else yb - h * 0.5
        fin_cinta = by if logo else yb   # con logo, la cinta vertical llega solo hasta la franja
        self._poligono_grad(img, K([(cx - cw / 2, yb - h), (cx + cw / 2, yb - h), (cx + cw / 2, fin_cinta),
                                    (cx - cw / 2, fin_cinta)]), _escalar(cinta, 1.08), _escalar(cinta, 0.9), True)
        self._poligono_grad(img, K([(cx - cw / 2, yb - h), (cx + cw / 2, yb - h),
                                    (cx + cw / 2 + ox, yb - h + oy), (cx - cw / 2 + ox, yb - h + oy)]),
                            _escalar(cinta, 1.3), _escalar(cinta, 1.1), True)
        my = yb - h + oy / 2
        self._poligono_grad(img, K([(x + ox / 2 - cw * 0.0, my - cw * 0.35), (x + w + ox / 2, my - cw * 0.35),
                                    (x + w + ox / 2, my + cw * 0.35), (x + ox / 2, my + cw * 0.35)]),
                            _escalar(cinta, 1.25), _escalar(cinta, 1.05), True)
        self._poligono_grad(img, K([(x, by - bh / 2), (x + w, by - bh / 2), (x + w, by + bh / 2),
                                    (x, by + bh / 2)]), _escalar(cinta, 1.12), _escalar(cinta, 0.78), True)
        self._poligono_grad(img, K([(x + w, by - bh / 2), (x + w + ox, by - bh / 2 + oy),
                                    (x + w + ox, by + bh / 2 + oy), (x + w, by + bh / 2)]),
                            _escalar(cinta, 0.7), _escalar(cinta, 0.52), True)
        d.line([(x * k, (by - bh / 2 + bh * 0.22) * k), ((x + w) * k, (by - bh / 2 + bh * 0.22) * k)],
               fill=_escalar(cinta, 1.35) + (200,), width=max(1, int(0.6 * k)))
        if logo:
            ruta = os.path.join(self.fuentes or "", "logo_barakah.png")
            try:
                marca = Image.open(ruta).convert("RGBA")
                alto_libre = (yb - 3) - (by + bh / 2 + 3)
                ancho_max = w * 0.9
                esc = min(ancho_max / marca.width, alto_libre / marca.height)
                mw, mh = max(1, int(marca.width * esc * k)), max(1, int(marca.height * esc * k))
                marca = marca.resize((mw, mh), Image.LANCZOS)
                mx = int((x + w / 2) * k - mw / 2)
                my2 = int(((by + bh / 2 + 3) + (yb - 3)) / 2 * k - mh / 2)
                img.alpha_composite(marca, (mx, my2))
            except Exception:
                f = fuente("Cinzel", 9 * k, 700, self.fuentes)
                d.text(((x + w / 2) * k, (by + bh / 2 + yb) / 2 * k), "BARAKAH", font=f,
                       fill=(250, 186, 47, 255), anchor="mm")
        # moño
        nx, ny = cx + ox * 0.5, yb - h + oy * 0.5
        for lado_m in (-1, 1):
            rx, ry = w * 0.2, w * 0.1
            pts, hueco = [], []
            for i in range(40):
                u = 2 * math.pi * i / 40
                ex, ey = rx * math.cos(u), ry * math.sin(u)
                ang = math.radians(-24) * lado_m
                px = nx + lado_m * rx * 0.95 + ex * math.cos(ang) - ey * math.sin(ang)
                py = ny - ry * 0.7 + ex * math.sin(ang) + ey * math.cos(ang)
                pts.append((px * k, py * k))
                hueco.append(((nx + lado_m * rx * 0.95) * k + (px * k - (nx + lado_m * rx * 0.95) * k) * 0.5,
                              (ny - ry * 0.7) * k + (py * k - (ny - ry * 0.7) * k) * 0.45))
            self._poligono_grad(img, pts, _escalar(cinta, 1.3), _escalar(cinta, 0.85), True)
            d.polygon(hueco, fill=_escalar(cinta, 0.55) + (255,))
        for lado_m in (-1, 1):
            d.polygon(K([(nx, ny), (nx + lado_m * w * 0.08, ny + h * 0.18), (nx + lado_m * w * 0.15, ny + h * 0.15),
                         (nx + lado_m * w * 0.03, ny)]), fill=_escalar(cinta, 0.9) + (255,))
        rr = w * 0.05
        self._poligono_grad(img, K([(nx - rr, ny - rr), (nx + rr, ny - rr), (nx + rr, ny + rr), (nx - rr, ny + rr)]),
                            _escalar(cinta, 1.3), _escalar(cinta, 0.9), True)

    @staticmethod
    def _poligono_grad(img, pts, c1, c2, vertical=True):
        mascara = Image.new("L", img.size, 0)
        ImageDraw.Draw(mascara).polygon(pts, fill=255)
        caja = mascara.getbbox()
        if not caja:
            return
        x0, y0, x1, y1 = caja
        w, h = x1 - x0, y1 - y0
        n = h if vertical else w
        rampa = np.linspace(0, 1, max(2, n))
        a, b = np.array(c1, np.float32), np.array(c2, np.float32)
        cols = a + (b - a) * rampa[:, None]
        if vertical:
            arr = np.repeat(cols[:, None, :], w, axis=1)
        else:
            arr = np.repeat(cols[None, :, :], h, axis=0)
        grad = Image.fromarray(np.dstack([arr, np.full((h, w), 255)]).astype(np.uint8), "RGBA")
        capa = Image.new("RGBA", img.size, (0, 0, 0, 0))
        capa.paste(grad, (x0, y0), mascara.crop(caja))
        img.alpha_composite(capa)

    def _regalos(self, img, k, rng):
        if self.paleta == "clasica":
            caja1, caja2, caja3 = (196, 22, 34), (236, 236, 242), (250, 186, 47)
            c1, c2, c3 = (250, 186, 47), (196, 22, 34), (196, 22, 34)
        else:
            caja1, caja2, caja3 = (88, 34, 104), (240, 236, 246), (236, 168, 34)
            c1, c2, c3 = (250, 186, 47), (250, 186, 47), (96, 38, 112)
        sombras = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ds = ImageDraw.Draw(sombras)
        for (x0, x1, yb) in ((52, 128, 440), (98, 212, 456), (194, 262, 444)):
            ds.ellipse([x0 * k, (yb - 6) * k, x1 * k, (yb + 6) * k], fill=(30, 30, 60, 140))
        img.alpha_composite(_suave(sombras, 3 * k))
        self._caja(img, k, 58, 438, 58, 40, 16, caja3, c3)
        self._caja(img, k, 194, 442, 50, 34, 14, caja2, c2)
        self._caja(img, k, 102, 455, 96, 56, 18, caja1, c1, logo=True)

    # ---------- nieve dentro de la ventana ----------
    def nieve(self, cantidad):
        n = max(0, int(cantidad))
        r = np.random.default_rng(11)
        self.n_copos = n
        self.fx = r.uniform(0, self.W, n).astype(np.float32)
        self.fy = r.uniform(-self.H, self.H, n).astype(np.float32)
        self.fv = r.uniform(0.55, 1.35, n).astype(np.float32)
        self.famp = r.uniform(0.2, 0.9, n).astype(np.float32)
        self.ffr = r.uniform(0.5, 1.6, n).astype(np.float32)
        self.fph = r.uniform(0, 6.28, n).astype(np.float32)
        self.ftipo = r.integers(0, 4, n)
        self.fbokeh = r.random(n) < 0.1
        self.fv[self.fbokeh] *= 1.5

    def mover_nieve(self, t, dt, vel):
        if not self.n_copos:
            return
        s = self.s
        self.fy += 38.0 * self.fv * vel * s * dt
        self.fx += np.sin(t * self.ffr + self.fph) * self.famp * 18.0 * s * dt
        caidos = self.fy > self.H + 8 * s
        if caidos.any():
            self.fy[caidos] = -8 * s - np.random.random(caidos.sum()) * 30
            self.fx[caidos] = np.random.random(caidos.sum()) * self.W
        self.fx[self.fx < -6] += self.W + 10
        self.fx[self.fx > self.W + 6] -= self.W + 10

    # ---------- cuadro animado ----------
    def cuadro(self, t, con_nieve=True):
        f = self.base.copy()
        s = self.s
        ex, ey = ESTRELLA[0] * s, ESTRELLA[1] * s
        pulso = 0.5 + 0.5 * math.sin(t * 1.9)
        sumar(f, self.spr_halo, ex, ey, 0.42 + 0.28 * pulso)
        sumar(f, self.spr_rayos[int(t * 3.2) % len(self.spr_rayos)], ex, ey, 0.55 + 0.35 * pulso)
        sumar(f, self.spr_glare, ex, ey, 0.55 + 0.45 * pulso)
        sumar(f, self.spr_glare2, ex, ey, 0.35 + 0.4 * (0.5 + 0.5 * math.sin(t * 2.7 + 1)))
        for (x, y, z, fase, vel, viva) in self.luces:
            if viva:
                b = max(0.0, math.sin(t * vel * 1.6 + fase)) ** 3
                sumar(f, self.spr_luz_viva, x * s, y * s, 0.15 + 0.95 * b)
            else:
                b = 0.5 + 0.5 * math.sin(t * vel + fase)
                spr = self.spr_luz[0 if z < 0.35 else (1 if z < 0.75 else 2)]
                sumar(f, spr, x * s, y * s, (0.28 + 0.5 * b * b) * (0.55 + 0.45 * z))
        for (x, y, R, fase, vel) in self.esferas:
            b = max(0.0, math.sin(t * vel + fase)) ** 10
            if b > 0.02:
                spr = self.spr_brillo[0 if R < 7 else (1 if R < 8.5 else 2)]
                sumar(f, spr, x * s, y * s, b)
        for (x, y, fase, vel) in self.chispas:
            b = max(0.0, math.sin(t * vel + fase)) ** 14
            if b > 0.02:
                sumar(f, self.spr_chispa, x * s, y * s, b)
        if con_nieve and self.n_copos:
            for i in range(self.n_copos):
                if self.fbokeh[i]:
                    sobre(f, self.spr_bokeh[self.ftipo[i] % 2], self.fx[i], self.fy[i])
                else:
                    sobre(f, self.spr_copos[self.ftipo[i]], self.fx[i], self.fy[i])
        return f


# ---------------------------------------------------------------------------
# tarjetas de mensaje (globo y notificación discreta)
# ---------------------------------------------------------------------------
def _partir(texto, f, ancho):
    lineas = []
    for parrafo in texto.split("\n"):
        actual = ""
        for palabra in parrafo.split():
            prueba = (actual + " " + palabra).strip()
            if f.getlength(prueba) <= ancho or not actual:
                actual = prueba
            else:
                lineas.append(actual)
                actual = palabra
        lineas.append(actual)
    return lineas


def render_tarjeta(texto, estilo, s, carpeta_fuentes, nota_clic=False):
    """Notificación con guirnalda. Devuelve (BGRA premultiplicado uint8, ancho, alto, 0)."""
    k = s * 2
    ancho = 340
    f = fuente("Montserrat", 13 * k, 500, carpeta_fuentes)
    fn = fuente("Montserrat", 9.5 * k, 400, carpeta_fuentes)
    lineas = _partir(texto, f, (ancho - 44) * k)
    alto_l = 19.5
    m = 16                      # margen para sombra y guirnalda
    gw = ancho + 20             # ancho de la guirnalda
    guir = None
    try:
        g = Image.open(os.path.join(carpeta_fuentes, "guirnalda.png")).convert("RGBA")
        gh = int(gw * k * g.height / g.width)
        guir = g.resize((int(gw * k), gh), Image.LANCZOS)
    except Exception:
        pass
    gh_l = guir.height / k if guir else 0
    top = 24                    # parte de la guirnalda que sobresale por encima de la tarjeta
    y_enc = top + gh_l * 0.80 if guir else 22  # el encabezado empieza bajo la guirnalda
    alto = (y_enc - top) + 34 + len(lineas) * alto_l + (18 if nota_clic else 4) + 14
    Wc, Hc = int((ancho + 2 * m) * k), int((alto + top + m) * k)
    x0, y0, x1, y1 = m * k, top * k, (m + ancho) * k, (top + alto) * k
    forma = Image.new("L", (Wc, Hc), 0)
    ImageDraw.Draw(forma).rounded_rectangle([x0, y0, x1, y1], radius=16 * k, fill=255)
    img = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 0))
    sombra = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 0))
    sombra.paste((0, 0, 0, 150), (0, int(4 * k)), forma)
    img.alpha_composite(_suave(sombra, 8 * k))
    yy = np.linspace(0, 1, Hc)[:, None, None]
    arriba, abajo = np.array([78, 34, 92], np.float32), np.array([36, 14, 44], np.float32)
    rgb = np.broadcast_to(arriba + (abajo - arriba) * yy, (Hc, Wc, 3))
    img.alpha_composite(Image.fromarray(np.dstack([rgb, np.asarray(forma)]).astype(np.uint8), "RGBA"))
    contorno = Image.new("L", (Wc, Hc), 0)
    ImageDraw.Draw(contorno).rounded_rectangle([x0, y0, x1, y1], radius=16 * k, outline=255,
                                               width=max(1, int(1.6 * k)))
    oro = Image.new("RGBA", (Wc, Hc), (250, 186, 47, 0))
    oro.putalpha(contorno)
    img.alpha_composite(oro)
    d = ImageDraw.Draw(img)
    # encabezado: logo horizontal a la izquierda y botón de cerrar a la derecha
    yh = (top + y_enc - top + 12) * k
    try:
        lg = Image.open(os.path.join(carpeta_fuentes, "logo_barakah.png")).convert("RGBA")
        lh = int(20 * k)
        lg = lg.resize((int(lh * lg.width / lg.height), lh), Image.LANCZOS)
        img.alpha_composite(lg, (int(x0 + 18 * k), int(yh - lh / 2)))
    except Exception:
        d.text((x0 + 18 * k, yh), "BARAKAH", font=fuente("Cinzel", 14 * k, 700, carpeta_fuentes),
               fill=(250, 186, 47, 255), anchor="lm")
    cx, cy, r = x1 - 20 * k, yh, 7 * k
    d.ellipse([cx - r - 3 * k, cy - r - 3 * k, cx + r + 3 * k, cy + r + 3 * k], fill=(255, 255, 255, 28))
    for sg in (1, -1):
        d.line([(cx - r * .6, cy - sg * r * .6), (cx + r * .6, cy + sg * r * .6)],
               fill=(254, 203, 74, 235), width=max(1, int(1.6 * k)))
    # separador dorado que se desvanece
    sep_y = yh + 17 * k
    tramos = 60
    for i in range(tramos):
        a = 1 - abs((i + 0.5) / tramos * 2 - 1)
        xa = x0 + (18 + (ancho - 36) * i / tramos) * k
        xb = x0 + (18 + (ancho - 36) * (i + 1) / tramos) * k
        d.line([(xa, sep_y), (xb, sep_y)], fill=(250, 186, 47, int(190 * a)), width=max(1, int(k * 0.8)))
    y = sep_y + 12 * k
    for ln in lineas:
        d.text((x0 + 22 * k, y), ln, font=f, fill=(255, 255, 255, 255))
        y += alto_l * k
    if nota_clic:
        d.text((x1 - 20 * k, y + 4 * k), "Clic para cerrar", font=fn, fill=(200, 180, 210, 255), anchor="ra")
    if guir:  # la guirnalda cuelga del borde superior, con una leve sombra
        sg = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 0))
        sa = Image.new("RGBA", guir.size, (0, 0, 0, 0))
        sa.putalpha(guir.getchannel("A").point(lambda v: int(v * 0.45)))
        sg.alpha_composite(sa, (int((m - 10) * k), int(2 * k + 3 * k)))
        img.alpha_composite(_suave(sg, 3 * k))
        img.alpha_composite(guir, (int((m - 10) * k), int(2 * k)))
    img = img.resize((Wc // 2, Hc // 2), Image.LANCZOS)
    return np.ascontiguousarray(a_premult(img).astype(np.uint8)), img.width, img.height, 0


def _estrellita(d, cx, cy, r):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.42
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=(250, 186, 47, 255))
