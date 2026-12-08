"""Gera o ícone do SkillDock (ICO 32x32) sem bibliotecas externas.

O Windows não desenha nada na bandeja se o HICON for NULL — e o ícone genérico do
sistema nem sempre carrega. Aqui o ícone é desenhado pixel a pixel e gravado num
ficheiro .ico, que a bandeja carrega com LoadImage.
"""
from __future__ import annotations

import os
import struct

from .paths import state_dir

LADO = 32


def _pixels():
    """Devolve uma matriz LADO x LADO de (B, G, R, A)."""
    fundo = (0x1b, 0x16, 0x16, 255)      # #16161b em BGR
    verde = (0x84, 0xdc, 0x3d, 255)      # #3ddc84 em BGR
    escuro = (0x1b, 0x16, 0x16, 255)
    nenhum = (0, 0, 0, 0)
    imagem = [[nenhum for _ in range(LADO)] for _ in range(LADO)]

    def dentro_arredondado(x, y, x0, y0, x1, y1, raio):
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return False
        for cx, cy in ((x0 + raio, y0 + raio), (x1 - raio, y0 + raio),
                       (x0 + raio, y1 - raio), (x1 - raio, y1 - raio)):
            perto_x = (x < x0 + raio and cx == x0 + raio) or (x > x1 - raio and cx == x1 - raio)
            perto_y = (y < y0 + raio and cy == y0 + raio) or (y > y1 - raio and cy == y1 - raio)
            if perto_x and perto_y:
                if (x - cx) ** 2 + (y - cy) ** 2 > raio ** 2:
                    return False
        return True

    # fundo: quadrado arredondado escuro
    for y in range(LADO):
        for x in range(LADO):
            if dentro_arredondado(x, y, 1, 1, 30, 30, 7):
                imagem[y][x] = fundo
    # a "barra": coluna verde com três marcas
    for y in range(LADO):
        for x in range(LADO):
            if dentro_arredondado(x, y, 9, 5, 22, 26, 4):
                imagem[y][x] = verde
    for centro_y in (10, 16, 22):
        for y in range(centro_y - 1, centro_y + 2):
            for x in range(13, 19):
                if 0 <= y < LADO:
                    imagem[y][x] = escuro
    return imagem


def caminho_ico():
    return os.path.join(state_dir(), "skilldock.ico")


def garantir_ico(recriar=False):
    """Grava o .ico (uma vez) e devolve o caminho."""
    caminho = caminho_ico()
    if os.path.isfile(caminho) and not recriar and os.path.getsize(caminho) > 100:
        return caminho

    imagem = _pixels()
    # BITMAPINFOHEADER: altura a dobrar porque inclui a máscara AND
    cabecalho = struct.pack("<IiiHHIIiiII", 40, LADO, LADO * 2, 1, 32, 0,
                            LADO * LADO * 4 + LADO * LADO // 8, 0, 0, 0, 0)
    xor = bytearray()
    for y in range(LADO - 1, -1, -1):          # BMP é de baixo para cima
        for x in range(LADO):
            b, g, r, a = imagem[y][x]
            xor += bytes((b, g, r, a))
    mascara = bytes(LADO * LADO // 8)          # tudo 0 = opaco (o alfa manda)
    dados = cabecalho + bytes(xor) + mascara

    cabecalho_ico = struct.pack("<HHH", 0, 1, 1)
    entrada = struct.pack("<BBBBHHII", LADO, LADO, 0, 0, 1, 32, len(dados), 22)
    with open(caminho, "wb") as fh:
        fh.write(cabecalho_ico + entrada + dados)
    return caminho
