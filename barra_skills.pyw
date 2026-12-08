"""SkillDock — barra vertical de skills (Tkinter, sem dependências).

Lista todas as skills, mostra a função ao passar o mouse e permite ativar/desativar.
Desativar move a pasta para ~/.skilldock/disabled (reversível, registrado em journal.json).
Skills que vêm de plugins do Claude aparecem travadas: quem liga/desliga é o Claude.

Arrancar: pythonw.exe barra_skills.pyw   (ou "Abrir barra de skills.vbs")
"""
import json
import os
import sys
import threading
import tkinter as tk
from tkinter import messagebox

# Declarar DPI ANTES de criar qualquer janela: sem isso o Windows multiplica as
# coordenadas pelo fator de escala (1,25 nesta máquina) e a barra cai fora do lugar.
try:
    import ctypes as _ctypes

    try:
        _ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        _ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Empacotado (PyInstaller): o diretório do .exe é a "pasta do app". Sem isto o
# arranque pelo Startup deixaria o cwd em C:\Windows\System32.
if getattr(sys, "frozen", False):
    try:
        os.chdir(os.path.dirname(os.path.abspath(sys.executable)))
    except OSError:
        pass

from skilldock import (claude_state, discovery, github_skills, paths, registry,  # noqa: E402
                       toggle, traducoes, translate, tray)

# ----------------------------------------------------------------- aparência
BG = "#16161b"
BG_LINHA = "#1c1c23"
BG_HOVER = "#282833"
BG_TOPO = "#101014"
FG = "#e8e8ef"
FG_APAGADO = "#8b8b98"
FG_DESLIGADA = "#5d5d68"
VERDE = "#3ddc84"
VERMELHO = "#ff5f56"
AMBAR = "#e0a33e"
AZUL = "#5aa9e6"
LARGURA = 302
ALTURA_LINHA = 32
ALTURA_TOPO = 42
MARGEM = 8


def cor_do_risco(risco):
    if risco == "high":
        return VERMELHO
    if risco == "medium":
        return AMBAR
    return VERDE


ROTULO_TIPO = {"document": "texto", "code": "código", "hybrid": "misto", "mcp": "mcp",
               "?": "?"}


def tipo_em_portugues(kind):
    return ROTULO_TIPO.get(kind, kind[:5])


ROTULO_RISCO = {"low": "baixo", "medium": "médio", "high": "alto"}


def risco_em_portugues(risco):
    return ROTULO_RISCO.get(risco, risco)


def registrar_erro(onde):
    """Com pythonw não há console: sem isso um erro desaparece sem deixar rastro."""
    import datetime
    import traceback
    try:
        caminho = os.path.join(paths.state_dir(), "barra_erros.log")
        with open(caminho, "a", encoding="utf-8") as fh:
            fh.write("%s [%s]\n%s\n" % (datetime.datetime.now().isoformat(timespec="seconds"),
                                        onde, traceback.format_exc()))
    except OSError:
        pass


def dpi_do_sistema():
    try:
        import ctypes

        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        ctypes.windll.user32.ReleaseDC(0, hdc)
        return dpi or 96
    except Exception:
        return 96


def instancia_unica():
    """Impede duas barras ao mesmo tempo (mutex nomeado). None = já há uma."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW(None, False, "SkillDockBarraUnica")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return True
    except Exception:
        return True


def ficheiro_de_inicio():
    """Atalho na pasta Startup do usuário (sem admin, fácil de remover)."""
    base = os.environ.get("APPDATA", "")
    return os.path.join(base, "Microsoft", "Windows", "Start Menu", "Programs",
                        "Startup", "SkillDock.vbs")


def inicio_automatico_ligado():
    return os.path.isfile(ficheiro_de_inicio())


def _pythonw():
    """Prefere pythonw.exe — com python.exe apareceria uma janela de consola no login."""
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        candidato = exe[:-len("python.exe")] + "pythonw.exe"
        if os.path.isfile(candidato):
            return candidato
    return exe


def _comando_arranque():
    """Linha de comando do arranque automático (serve para o .py e para o .exe)."""
    if getattr(sys, "frozen", False):        # empacotado: o executável é o próprio app
        return '"%s" --oculto' % sys.executable
    return '"%s" "%s" --oculto' % (_pythonw(), os.path.abspath(__file__))


def ligar_inicio_automatico(ligar):
    """Cria/remove um .vbs no Startup que arranca a barra em modo ocioso (oculta)."""
    caminho = ficheiro_de_inicio()
    if not ligar:
        if os.path.isfile(caminho):
            os.remove(caminho)
        return
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as fh:
        fh.write("' Arranque automático do SkillDock em modo ocioso (só ícone na bandeja).\n"
                 "' Para desligar: apague este ficheiro ou use o menu do ícone.\n")
        fh.write('Set sh = CreateObject("WScript.Shell")\n')
        fh.write('sh.Run %s, 0, False\n' % _comando_arranque())


class Dica:
    """Caixa que aparece ao passar o mouse, com a função da skill."""

    def __init__(self, raiz):
        self.raiz = raiz
        self.janela = None
        self.agendado = None

    def agendar(self, texto, x, y):
        self.cancelar()
        self.agendado = self.raiz.after(320, lambda: self.mostrar(texto, x, y))

    def cancelar(self):
        if self.agendado:
            try:
                self.raiz.after_cancel(self.agendado)
            except Exception:
                pass
            self.agendado = None
        self.esconder()

    def esconder(self):
        if self.janela is not None:
            try:
                self.janela.destroy()
            except Exception:
                pass
            self.janela = None

    def mostrar(self, secoes, x=None, y=None):
        """secoes = [(texto, cor, tamanho_fonte, peso), ...]

        Posiciona-se ao LADO da barra (esquerda de preferência), nunca por cima dela —
        em cima da barra o texto fica ilegível e a barra ainda lhe passa à frente.
        """
        self.esconder()
        janela = tk.Toplevel(self.raiz)
        janela.overrideredirect(True)
        janela.attributes("-topmost", True)
        moldura = tk.Frame(janela, bg="#3a3a48", bd=0)
        moldura.pack()
        caixa = tk.Frame(moldura, bg="#22222c")
        caixa.pack(padx=1, pady=1)
        total = len(secoes)
        for indice, (texto, cor, tamanho, peso) in enumerate(secoes):
            if not texto:                       # entrada vazia = espaçador entre blocos
                tk.Frame(caixa, bg="#22222c", height=6).pack(fill="x")
                continue
            tk.Label(caixa, text=texto, bg="#22222c", fg=cor, justify="left",
                     wraplength=340, font=("Segoe UI", tamanho, peso),
                     padx=10, pady=2).pack(anchor="w", fill="x")
        janela.update_idletasks()
        largura = janela.winfo_width()
        altura = janela.winfo_height()
        tela_w = self.raiz.winfo_screenwidth()
        tela_h = self.raiz.winfo_screenheight()

        # rect da barra, nas mesmas coordenadas (processo DPI-aware)
        try:
            bx = self.raiz.winfo_rootx()
            by = self.raiz.winfo_rooty()
            bw = self.raiz.winfo_width()
        except tk.TclError:
            bx, by, bw = 0, 0, 0

        # ao lado da barra: à esquerda se couber, senão à direita
        pos_x = bx - largura - 8
        if pos_x < 4:
            pos_x = min(bx + bw + 8, tela_w - largura - 4)
            if pos_x < 4:
                pos_x = 4

        alvo_y = y if y is not None else (by + 40)
        pos_y = int(min(max(alvo_y - 30, 8), tela_h - altura - 48))
        janela.geometry("+%d+%d" % (int(pos_x), int(pos_y)))
        janela.after(6000, self.esconder)  # nunca fica preso na tela
        self.janela = janela
        self.trazer_para_frente()

    def trazer_para_frente(self):
        """Garante que o tooltip fica acima da barra (que se reafirma topmost a cada 1,5 s)."""
        if self.janela is None:
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            self.janela.lift()
            hwnd = user32.GetParent(self.janela.winfo_id()) or self.janela.winfo_id()
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
        except Exception:
            pass


class BarraSkills:
    def __init__(self, iniciar_oculto=False):
        # A ordem importa: no Windows, overrideredirect ANTES da janela ser mapeada
        # deixa-a invisível (existe, responde, tem conteúdo, mas o DWM não a compõe).
        self.raiz = tk.Tk()
        try:
            self.raiz.tk.call("tk", "scaling", dpi_do_sistema() / 72.0)
        except tk.TclError:
            pass
        self.raiz.withdraw()
        self.raiz.configure(bg=BG, highlightthickness=1, highlightbackground="#34343f")
        self.lado_direito = True
        self._arrastando = None
        self._confirmou = False
        self.linhas = []
        self._ativo = not iniciar_oculto          # modo ocioso = janela escondida
        self._ultima_verificacao = 0.0
        self._assinatura = None
        self.estado = {"skills": [], "verificando": True}
        self.dica = Dica(self.raiz)
        self.con = registry.connect()
        self.bandeja = None

        self._construir()
        self._posicionar()
        if not iniciar_oculto:
            self._mostrar_janela()
        # A verificação inicial acontece nos dois modos (visível e ocioso).
        self.raiz.after(80, self._verificar_em_segundo_plano)
        self._iniciar_bandeja()
        self.raiz.after(200, self._manter_no_topo)
        self.raiz.after(400, self._ler_bandeja)
        self.raiz.after(30000, self._vigiar_pastas)

    # ------------------------------------------------------------ janela
    def _mostrar_janela(self):
        self.raiz.deiconify()
        self.raiz.update_idletasks()
        try:
            self.raiz.overrideredirect(True)
        except tk.TclError:
            pass
        self.raiz.attributes("-topmost", True)
        self.raiz.lift()
        self.raiz.after(250, self._ajustar_tamanho)
        self.raiz.after(900, self._garantir_visivel)

    def _construir(self):
        self.topo = tk.Frame(self.raiz, bg=BG_TOPO, height=ALTURA_TOPO)
        self.topo.pack(fill="x", side="top")
        self.topo.pack_propagate(False)

        self.titulo = tk.Label(self.topo, text="SKILLDOCK", bg=BG_TOPO, fg=FG_APAGADO,
                               font=("Segoe UI Semibold", 8), anchor="w")
        self.titulo.pack(side="left", padx=(10, 4))

        faixa_busca = tk.Frame(self.raiz, bg=BG_TOPO)
        faixa_busca.pack(fill="x")
        self.filtro = tk.StringVar()
        self.entrada_busca = tk.Entry(faixa_busca, textvariable=self.filtro, bg="#22222c",
                                      fg=FG, insertbackground=FG, relief="flat",
                                      font=("Segoe UI", 9))
        self.entrada_busca.pack(side="left", fill="x", expand=True, padx=(8, 4), pady=(0, 7))
        self.entrada_busca.bind("<KeyRelease>", lambda e: self._desenhar())
        btn_github = tk.Label(faixa_busca, text="GitHub", bg="#22222c", fg="#8fb8e0",
                              font=("Segoe UI", 8, "bold"), padx=6, cursor="hand2")
        btn_github.pack(side="right", padx=(0, 8), pady=(0, 7))
        btn_github.bind("<Button-1>", lambda e: self._abrir_github())
        btn_github.bind("<Enter>", lambda e: btn_github.configure(fg=FG))
        btn_github.bind("<Leave>", lambda e: btn_github.configure(fg="#8fb8e0"))

        fechar = tk.Label(self.topo, text="✕", bg=BG_TOPO, fg=FG_APAGADO,
                          font=("Segoe UI", 10), cursor="hand2", padx=6)
        fechar.pack(side="right")
        fechar.bind("<Button-1>", lambda e: self._esconder_barra())
        fechar.bind("<Enter>", lambda e: fechar.configure(fg=VERMELHO))
        fechar.bind("<Leave>", lambda e: fechar.configure(fg=FG_APAGADO))

        lado = tk.Label(self.topo, text="⇄", bg=BG_TOPO, fg=FG_APAGADO,
                        font=("Segoe UI", 10), cursor="hand2", padx=6)
        lado.pack(side="right")
        lado.bind("<Button-1>", lambda e: self._trocar_lado())
        lado.bind("<Enter>", lambda e: lado.configure(fg=FG))
        lado.bind("<Leave>", lambda e: lado.configure(fg=FG_APAGADO))

        recarregar = tk.Label(self.topo, text="⟳", bg=BG_TOPO, fg=FG_APAGADO,
                              font=("Segoe UI", 11), cursor="hand2", padx=6)
        recarregar.pack(side="right")
        recarregar.bind("<Button-1>", lambda e: self._verificar_em_segundo_plano())
        recarregar.bind("<Enter>", lambda e: recarregar.configure(fg=FG))
        recarregar.bind("<Leave>", lambda e: recarregar.configure(fg=FG_APAGADO))

        for widget in (self.topo, self.titulo):
            widget.bind("<Button-1>", self._iniciar_arrasto)
            widget.bind("<B1-Motion>", self._arrastar)
            widget.bind("<ButtonRelease-1>", self._guardar_posicao)

        self.rodape = tk.Label(self.raiz, text="", bg=BG_TOPO, fg=FG_APAGADO,
                               font=("Segoe UI", 8), anchor="w", padx=10, height=2)
        self.rodape.pack(fill="x", side="bottom")

        corpo = tk.Frame(self.raiz, bg=BG)
        corpo.pack(fill="both", expand=True)
        self.tela = tk.Canvas(corpo, bg=BG, highlightthickness=0, bd=0)
        self.tela.pack(side="left", fill="both", expand=True)
        self.lista = tk.Frame(self.tela, bg=BG)
        self._item = self.tela.create_window((0, 0), window=self.lista, anchor="nw")
        self.lista.bind("<Configure>", self._atualizar_rolagem)
        self.tela.bind("<Configure>",
                       lambda e: self.tela.itemconfigure(self._item, width=e.width))
        self.raiz.bind_all("<MouseWheel>", self._rolar)

    def _atualizar_rolagem(self, _evento=None):
        self.tela.configure(scrollregion=self.tela.bbox("all"))

    def _rolar(self, evento):
        caixa = self.tela.bbox("all")
        if caixa and caixa[3] > self.tela.winfo_height():
            self.tela.yview_scroll(int(-evento.delta / 120), "units")

    # ------------------------------------------------------------ arrastar / posição
    def _iniciar_arrasto(self, evento):
        self._arrastando = (evento.x_root - self.raiz.winfo_x(),
                            evento.y_root - self.raiz.winfo_y())

    def _arrastar(self, evento):
        if not self._arrastando:
            return
        x = evento.x_root - self._arrastando[0]
        y = evento.y_root - self._arrastando[1]
        esq, topo, largura, altura = self._area_de_trabalho()
        x = max(esq - LARGURA + 60, min(x, esq + largura - 60))
        y = max(topo, min(y, topo + altura - 40))
        self.raiz.geometry("+%d+%d" % (x, y))

    def _area_de_trabalho(self):
        """Área útil do monitor principal, nas MESMAS coordenadas do Tk."""
        try:
            import ctypes

            class RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            ret = RECT()
            ok = ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(ret), 0)
            if ok and ret.right > ret.left:
                return ret.left, ret.top, ret.right - ret.left, ret.bottom - ret.top
        except Exception:
            pass
        return 0, 0, self.raiz.winfo_screenwidth(), self.raiz.winfo_screenheight()

    def _posicionar(self):
        esq, topo, largura_area, altura_area = self._area_de_trabalho()
        altura = min(len(self.estado["skills"]) * ALTURA_LINHA + ALTURA_TOPO + 46,
                     altura_area - 120)
        altura = max(altura, 240)
        x = (esq + largura_area - LARGURA - 12) if self.lado_direito else (esq + 12)
        y = max(topo + 40, min(topo + 90, topo + altura_area - altura - 20))
        forcado = os.environ.get("SKILLDOCK_BAR_POS")
        if forcado:
            try:
                x, y = [int(parte) for parte in forcado.split(",")]
            except ValueError:
                pass
        else:
            guardada = self._ler_posicao()
            if guardada:
                x, y = guardada
        self.raiz.geometry("%dx%d+%d+%d" % (LARGURA, altura, x, y))
        self._pedido = (LARGURA, altura)

    def _ajustar_tamanho(self):
        """Corrige o tamanho quando o Windows cria a janela escalada (80% nesta máquina).

        Sintoma: pedimos 302 px e a janela nasce com 242, cortando os interruptores.
        Medimos o rect real e reescalamos o pedido até bater certo.
        """
        try:
            import ctypes

            class RECT(ctypes.Structure):
                _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                            ("r", ctypes.c_long), ("b", ctypes.c_long)]

            pedido = getattr(self, "_pedido", (LARGURA, 240))
            hwnd = ctypes.windll.user32.GetParent(self.raiz.winfo_id()) or self.raiz.winfo_id()
            ret = RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(ret))
            real = ret.r - ret.l
            if real <= 0:
                return
            fator = LARGURA / float(real)
            try:
                with open(os.path.join(paths.state_dir(), "barra_geometria.log"), "a",
                          encoding="utf-8") as fh:
                    fh.write("ajuste: winfo=%dx%d real=%d fator=%.3f\n"
                             % (self.raiz.winfo_width(), self.raiz.winfo_height(), real, fator))
            except OSError:
                pass
            if abs(fator - 1.0) < 0.03:
                return
            nova_largura = int(pedido[0] * fator)
            nova_altura = int(pedido[1] * fator)
            self._pedido = (nova_largura, nova_altura)
            self.raiz.geometry("%dx%d" % (nova_largura, nova_altura))
            self.raiz.update_idletasks()
            self.raiz.update()
        except Exception:
            registrar_erro("ajustar tamanho")

    def _ficheiro_posicao(self):
        return os.path.join(paths.state_dir(), "barra.json")

    def _ler_posicao(self):
        try:
            with open(self._ficheiro_posicao(), "r", encoding="utf-8") as fh:
                dados = json.load(fh)
            return int(dados["x"]), int(dados["y"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _guardar_posicao(self, _evento=None):
        try:
            with open(self._ficheiro_posicao(), "w", encoding="utf-8") as fh:
                json.dump({"x": self.raiz.winfo_x(), "y": self.raiz.winfo_y(),
                           "lado_direito": self.lado_direito}, fh)
        except OSError:
            pass

    def _trocar_lado(self):
        self.lado_direito = not self.lado_direito
        self._posicionar()
        self._guardar_posicao()
        self.raiz.after(300, self._garantir_visivel)

    # ------------------------------------------------------------ auto-verificação
    def _cor_da_tela(self, x, y):
        """COLORREF do pixel (x,y) da tela. -1 se não der para ler."""
        try:
            import ctypes

            gdi = ctypes.windll.gdi32
            user32 = ctypes.windll.user32
            hdc_tela = user32.GetDC(0)
            hdc_mem = gdi.CreateCompatibleDC(hdc_tela)
            bmp = gdi.CreateCompatibleBitmap(hdc_tela, 4, 4)
            anterior = gdi.SelectObject(hdc_mem, bmp)
            gdi.BitBlt(hdc_mem, 0, 0, 4, 4, hdc_tela, int(x), int(y), 0x00CC0020)
            cor = gdi.GetPixel(hdc_mem, 1, 1)
            gdi.SelectObject(hdc_mem, anterior)
            gdi.DeleteObject(bmp)
            gdi.DeleteDC(hdc_mem)
            user32.ReleaseDC(0, hdc_tela)
            return cor
        except Exception:
            return -1

    def _esta_desenhada(self):
        """Confirma pelos pixels da tela que a barra está mesmo visível.

        Necessário porque neste PC o Windows reporta a janela como visível no lugar
        certo e mesmo assim o DWM não a desenha (perto da borda direita, dois monitores).
        A API mente; os pixels não.
        """
        cor = self._cor_da_tela(self.raiz.winfo_rootx() + 8, self.raiz.winfo_rooty() + 8)
        if cor == -1:
            return True
        return cor == 0x141010  # BG_TOPO #101014 em COLORREF (R|G<<8|B<<16)

    def _garantir_visivel(self, tentativas=10):
        if self._esta_desenhada():
            return True
        for _ in range(tentativas):
            x = self.raiz.winfo_x() - 160
            if x < 4:
                break
            self._mover_para(x)
            if self._esta_desenhada():
                self._avancar_ate_limite()
                self._registrar_posicao_final()
                return True
        self._registrar_posicao_final()
        return False

    def _mover_para(self, x):
        self.raiz.geometry("+%d+%d" % (x, self.raiz.winfo_y()))
        self.raiz.update_idletasks()
        self.raiz.update()
        import time
        time.sleep(0.18)  # espera real: sem isso os pixels lidos são do lugar antigo
        self.raiz.update()

    def _avancar_ate_limite(self):
        esq, _topo, largura, _altura = self._area_de_trabalho()
        while True:
            novo = self.raiz.winfo_x() + 40
            if novo + LARGURA > esq + largura:
                return
            self._mover_para(novo)
            if not self._esta_desenhada():
                self._mover_para(novo - 40)
                return

    def _registrar_posicao_final(self):
        try:
            with open(os.path.join(paths.state_dir(), "barra_geometria.log"), "w",
                      encoding="utf-8") as fh:
                fh.write("posicao final desenhada: x=%d y=%d\n"
                         % (self.raiz.winfo_x(), self.raiz.winfo_y()))
        except OSError:
            pass

    def _manter_no_topo(self):
        """Reafirma o topo: entre janelas topmost ganha a última ativada.

        Em modo ocioso (janela escondida) não faz nada — é aqui que o app deixaria
        de ser leve se insistisse.
        """
        if not self._ativo:
            self.raiz.after(5000, self._manter_no_topo)
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = user32.GetParent(self.raiz.winfo_id()) or self.raiz.winfo_id()
            user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
            self.raiz.lift()
            # Depois da barra, o tooltip — senão a barra passa-lhe à frente.
            self.dica.trazer_para_frente()
        except Exception:
            pass
        self.raiz.after(1500, self._manter_no_topo)

    # ------------------------------------------------------------ dados
    def _assinatura_pastas(self):
        """Fotografia barata dos diretórios de skills: só os nomes das pastas."""
        partes = []
        for fonte in paths.skill_sources():
            caminho = fonte["path"]
            try:
                partes.append((caminho, tuple(sorted(os.listdir(caminho)))))
            except OSError:
                partes.append((caminho, ()))
        return tuple(partes)

    def _vigiar_pastas(self):
        """A cada 30 s (só com a barra visível): nova skill na pasta → verifica sozinho.

        Reagenda PRIMEIRO: se algo falhar, a cadeia não morre em silêncio.
        """
        self.raiz.after(30000, self._vigiar_pastas)
        try:
            if not self._ativo:
                return
            assinatura = self._assinatura_pastas()
            if self._assinatura is None:
                self._assinatura = assinatura
                return
            if assinatura != self._assinatura:
                self._assinatura = assinatura
                try:
                    with open(os.path.join(paths.state_dir(), "vigia.log"), "a",
                              encoding="utf-8") as fh:
                        fh.write("pasta mudou -> verificando\n")
                except OSError:
                    pass
                self._verificar_em_segundo_plano()
        except Exception:
            registrar_erro("vigiar pastas")

    def _verificar_em_segundo_plano(self):
        self.rodape.configure(text="verificando o computador…")
        threading.Thread(target=self._verificar, daemon=True).start()

    def _verificar(self):
        con = registry.connect()  # a conexão tem de nascer dentro desta thread
        try:
            dados = discovery.scan_to_db(con)
        except Exception:
            registrar_erro("verificação")
            self.raiz.after(0, self._falhou_verificacao)
            return
        finally:
            con.close()
        self.raiz.after(0, lambda: self._mostrar(dados))

    def _falhou_verificacao(self):
        self.estado["verificando"] = False
        self.rodape.configure(text="erro na verificação — ver barra_erros.log")
        self._desenhar()

    def _mostrar(self, dados):
        desativadas = {item["name"]: item for item in toggle.disabled_entries()}
        skills = []
        for skill in dados["skills"]:
            skills.append({
                "name": skill["name"], "kind": skill["kind"], "version": skill["version"],
                "hash": skill["hash"],
                "description": skill["description"], "risk": skill["risk"],
                "permissions": skill["permissions"], "path": skill.get("folder"),
                "enabled": True, "plugin": None, "travada": False,
            })

        nomes_ativos = {s["name"] for s in skills}
        for nome, entrada in desativadas.items():
            if nome in nomes_ativos:
                continue
            skills.append({
                "name": nome, "kind": "?", "version": "-",
                "description": "Desativada por você. Está em %s" % entrada["quarantine"],
                "risk": "low", "permissions": {}, "path": entrada["original"],
                "enabled": False, "plugin": None, "travada": False,
            })
        skills.sort(key=lambda s: (not s["enabled"], s["name"].lower()))

        # Estado real do Claude: plugins e as skills que eles trazem.
        ligados = claude_state.enabled_plugins()
        expandidos = {p["id"] for p in self.estado.get("plugins", []) if p.get("expandido")}
        plugins = {}
        for item in claude_state.plugin_skill_dirs():
            chave = "%s@%s" % (item["plugin"], item["marketplace"])
            entrada = plugins.setdefault(chave, {"id": chave, "skills": [],
                                                 "expandido": chave in expandidos})
            if item["name"] not in entrada["skills"]:
                entrada["skills"].append(item["name"])
        for chave, entrada in plugins.items():
            plugin, _, mercado = chave.partition("@")
            estado_plugin = claude_state.plugin_is_enabled(plugin, mercado, ligados)
            entrada["enabled"] = estado_plugin is not False
            entrada["skills"].sort()

        self.estado["skills"] = skills
        self.estado["plugins"] = sorted(plugins.values(),
                                        key=lambda p: (not p["enabled"], p["id"].lower()))
        self.estado["verificando"] = False
        import time
        self._ultima_verificacao = time.time()
        self._assinatura = self._assinatura_pastas()
        self._desenhar()
        self._posicionar()

    # ------------------------------------------------------------ desenho
    def _desenhar(self):
        self.dica.cancelar()
        for linha in self.linhas:
            linha.destroy()
        self.linhas = []

        skills = self.estado["skills"]
        termo = ""
        if hasattr(self, "filtro"):
            termo = self.filtro.get().strip().lower()
        if termo:
            skills = [s for s in skills
                      if termo in s["name"].lower()
                      or termo in (s.get("description") or "").lower()]
        ativas = sum(1 for s in skills if s["enabled"])
        if termo:
            self.titulo.configure(text="SKILLDOCK 0.3 · %d achada(s)" % len(skills))
        else:
            self.titulo.configure(text="SKILLDOCK 0.3 · %d/%d" % (ativas, len(skills)))

        if not skills:
            vazio = tk.Label(self.lista,
                             text="verificando…" if self.estado["verificando"]
                             else "nenhuma skill encontrada",
                             bg=BG, fg=FG_APAGADO, font=("Segoe UI", 9))
            vazio.pack(pady=20)
            self.linhas.append(vazio)
            self.rodape.configure(text="")
            return

        plugins = self.estado.get("plugins") or []
        if plugins:
            desligados = sum(1 for p in plugins if not p["enabled"])
            aberto = bool(self.estado.get("plugins_aberto"))
            resumo = "PLUGINS DO CLAUDE · %d" % len(plugins)
            if desligados:
                resumo += "  ·  %d DESLIGADO%s" % (desligados, "S" if desligados > 1 else "")
            resumo += "  " + ("▲" if aberto else "▼")
            faixa = tk.Label(self.lista, text=resumo, bg="#1a1a22",
                             fg=AZUL if desligados else "#6a6a78",
                             font=("Segoe UI", 7, "bold"), anchor="w", padx=6)
            faixa.pack(fill="x", padx=(MARGEM, MARGEM), pady=(0, 3))
            faixa.bind("<Button-1>", lambda e: self._alternar_plugins())
            self.linhas.append(faixa)
            if aberto:
                for plugin in plugins:
                    self.linhas.append(self._criar_linha_plugin(plugin))
                    if plugin.get("expandido"):
                        for nome in plugin["skills"]:
                            self.linhas.append(self._criar_sub_linha(nome, plugin))

        for skill in skills:
            self.linhas.append(self._criar_linha(skill))

        self.rodape.configure(text="clique no interruptor · arraste o topo para mover")

    def _alternar_plugins(self):
        self.estado["plugins_aberto"] = not self.estado.get("plugins_aberto")
        self._desenhar()
        self._posicionar()

    def _criar_linha_plugin(self, plugin):
        cor_texto = FG if plugin["enabled"] else FG_DESLIGADA
        linha = tk.Frame(self.lista, bg=BG_LINHA, height=ALTURA_LINHA)
        linha.pack(fill="x", padx=(MARGEM, MARGEM), pady=1)
        linha.pack_propagate(False)

        seta = tk.Label(linha, text="▼" if plugin.get("expandido") else "▶", bg=BG_LINHA,
                        fg="#4a4a56", font=("Segoe UI", 7), width=2)
        seta.pack(side="left", padx=(4, 2))

        nome = tk.Label(linha, text=plugin["id"][:26], bg=BG_LINHA, fg=cor_texto,
                        font=("Segoe UI", 9), anchor="w")
        nome.pack(side="left", fill="x", expand=True)

        quantos = tk.Label(linha, text="%d skills" % len(plugin["skills"]), bg=BG_LINHA,
                           fg="#4a4a56", font=("Segoe UI", 7))
        quantos.pack(side="right", padx=(2, 8))

        estado = tk.Label(linha, text="ligado" if plugin["enabled"] else "desligado",
                          bg=BG_LINHA, fg=AZUL if plugin["enabled"] else "#6a4a4a",
                          font=("Segoe UI", 7, "bold"))
        estado.pack(side="right", padx=(0, 6))

        def entrar(_evento, skill=None):
            for w in (linha, seta, nome, quantos, estado):
                w.configure(bg=BG_HOVER)
            texto = ("%s\n%s\n\n%d skills dentro deste plugin.\n"
                     "Quem ativa/desativa é o Claude (Settings > Plugins)."
                     % (plugin["id"], "ligado" if plugin["enabled"] else "desligado",
                        len(plugin["skills"])))
            self.dica.agendar([(texto, FG, 9, "normal")],
                              self.raiz.winfo_pointerx(), self.raiz.winfo_pointery())

        def sair(_evento):
            for w in (linha, seta, nome, quantos, estado):
                w.configure(bg=BG_LINHA)
            self.dica.cancelar()

        def clicar(_evento):
            plugin["expandido"] = not plugin.get("expandido")
            self._desenhar()
            self._posicionar()

        for widget in (linha, seta, nome, quantos, estado):
            widget.bind("<Enter>", entrar)
            widget.bind("<Leave>", sair)
            widget.bind("<Button-1>", clicar)
        return linha

    def _criar_sub_linha(self, nome_skill, plugin):
        linha = tk.Frame(self.lista, bg=BG, height=26)
        linha.pack(fill="x", padx=(MARGEM, MARGEM), pady=0)
        linha.pack_propagate(False)
        ponto = tk.Label(linha, text="·", bg=BG, fg="#3f3f4a", font=("Segoe UI", 10))
        ponto.pack(side="left", padx=(22, 4))
        rotulo = tk.Label(linha, text=nome_skill[:30], bg=BG,
                          fg=FG_APAGADO if plugin["enabled"] else FG_DESLIGADA,
                          font=("Segoe UI", 8), anchor="w")
        rotulo.pack(side="left", fill="x", expand=True)

        def entrar(_evento):
            for w in (linha, rotulo):
                w.configure(bg=BG_HOVER)
            self.dica.agendar([("%s\nplugin: %s\n\nHerdada do plugin; não é movida por aqui."
                                % (nome_skill, plugin["id"]), FG, 9, "normal")],
                              self.raiz.winfo_pointerx(), self.raiz.winfo_pointery())

        def sair(_evento):
            for w in (linha, rotulo):
                w.configure(bg=BG)
            self.dica.cancelar()

        for widget in (linha, ponto, rotulo):
            widget.bind("<Enter>", entrar)
            widget.bind("<Leave>", sair)
        return linha

    def _criar_linha(self, skill):
        cor_texto = FG if skill["enabled"] else FG_DESLIGADA
        linha = tk.Frame(self.lista, bg=BG_LINHA, height=ALTURA_LINHA)
        linha.pack(fill="x", padx=(MARGEM, MARGEM), pady=1)
        linha.pack_propagate(False)

        if skill["travada"]:
            cor_ponto = AZUL if skill["enabled"] else "#3f3f4a"
        else:
            cor_ponto = cor_do_risco(skill["risk"]) if skill["enabled"] else "#3f3f4a"
        ponto = tk.Canvas(linha, width=12, height=12, bg=BG_LINHA, highlightthickness=0)
        ponto.create_oval(2, 2, 10, 10, fill=cor_ponto, outline="")
        ponto.pack(side="left", padx=(6, 4))

        interruptor = tk.Canvas(linha, width=32, height=16, bg=BG_LINHA,
                                highlightthickness=0,
                                cursor="arrow" if skill["travada"] else "hand2")
        self._desenhar_interruptor(interruptor, skill, BG_LINHA)
        interruptor.pack(side="right", padx=(2, 7))
        interruptor.bind("<Button-1>", lambda e, s=skill: self._alternar(s))

        nome = tk.Label(linha, text=skill["name"][:30], bg=BG_LINHA, fg=cor_texto,
                        font=("Segoe UI", 9), anchor="w")
        nome.pack(side="left", fill="x", expand=True)

        etiqueta = tk.Label(linha, text="plug" if skill["travada"] else tipo_em_portugues(skill["kind"]),
                            bg=BG_LINHA,
                            fg="#3f5f7a" if skill["travada"] else "#4a4a56",
                            font=("Segoe UI", 7), anchor="e")
        etiqueta.pack(side="right", padx=(0, 2))

        def entrar(_evento, linha=linha, skill=skill):
            for w in (linha, ponto, nome, etiqueta, interruptor):
                w.configure(bg=BG_HOVER)
            self._desenhar_interruptor(interruptor, skill, BG_HOVER)
            self.dica.agendar(self._secoes_dica(skill),
                              self.raiz.winfo_pointerx(), self.raiz.winfo_pointery())

        def sair(_evento):
            for w in (linha, ponto, nome, etiqueta, interruptor):
                w.configure(bg=BG_LINHA)
            self._desenhar_interruptor(interruptor, skill, BG_LINHA)
            self.dica.cancelar()

        for widget in (linha, ponto, nome, etiqueta, interruptor):
            widget.bind("<Enter>", entrar)
            widget.bind("<Leave>", sair)
        return linha

    def _desenhar_interruptor(self, canvas, skill, fundo):
        canvas.delete("all")
        canvas.configure(bg=fundo)
        if skill["travada"]:
            cor = AZUL if skill["enabled"] else "#3a3a46"
            canvas.create_rectangle(2, 3, 30, 13, fill=cor, outline="")
            canvas.create_oval(20, 3, 30, 13, fill=cor, outline="")
            canvas.create_oval(3, 3, 13, 13, fill=cor, outline="")
            if skill["enabled"]:
                canvas.create_oval(19, 3, 29, 13, fill="#123449", outline="")
            return
        if skill["enabled"]:
            canvas.create_rectangle(2, 3, 30, 13, fill=VERDE, outline="")
            canvas.create_oval(20, 3, 30, 13, fill=VERDE, outline="")
            canvas.create_oval(3, 3, 13, 13, fill=VERDE, outline="")
            canvas.create_oval(19, 3, 29, 13, fill="#0f3d25", outline="")
        else:
            canvas.create_rectangle(2, 3, 30, 13, fill="#3a3a46", outline="")
            canvas.create_oval(2, 3, 12, 13, fill="#3a3a46", outline="")
            canvas.create_oval(20, 3, 30, 13, fill="#3a3a46", outline="")
            canvas.create_oval(3, 3, 13, 13, fill="#7c7c8a", outline="")

    def _secoes_dica(self, skill):
        """Monta o tooltip: nome, estado, resumo em pt-BR, original e caminho."""
        secoes = [("%s   v%s" % (skill["name"], skill["version"]), FG, 10, "bold")]
        estado = "ativada" if skill["enabled"] else "desativada"
        secoes.append(("tipo: %s · risco: %s · %s"
                       % (tipo_em_portugues(skill["kind"]),
                          risco_em_portugues(skill["risk"]), estado), FG_APAGADO, 8, "normal"))
        if skill.get("plugin"):
            secoes.append(("plugin: %s (%s no Claude)"
                           % (skill["plugin"], "ativado" if skill["enabled"] else "desativado"),
                           AZUL, 8, "normal"))

        resumo, atual = traducoes.resumo(skill["name"], skill.get("hash"))
        if resumo:
            secoes.append(("", FG, 4, "normal"))
            secoes.append((resumo, "#d7ecd9", 9, "normal"))
            if not atual:
                secoes.append(("(resumo da versão anterior da skill)", AMBAR, 7, "normal"))
        elif not skill.get("plugin") and not translate.parece_portugues(skill["description"]):
            secoes.append(("", FG, 4, "normal"))
            secoes.append(("(sem resumo em português — skill nova ou ainda não traduzida)",
                           "#8f8f9d", 8, "normal"))
        if skill["description"]:
            secoes.append(("", FG, 4, "normal"))
            secoes.append(("original: " + skill["description"], "#8f8f9d", 8, "normal"))
        if skill["permissions"]:
            secoes.append(("", FG, 4, "normal"))
            secoes.append(("permissões pedidas: %s" % ", ".join(sorted(skill["permissions"])),
                           FG_APAGADO, 8, "normal"))
        if skill["path"]:
            secoes.append(("", FG, 4, "normal"))
            secoes.append((skill["path"], "#6f6f7d", 7, "normal"))
        if skill["travada"]:
            secoes.append(("", FG, 4, "normal"))
            secoes.append(("quem ativa/desativa é o Claude — Settings > Plugins",
                           AMBAR, 8, "normal"))
        return secoes

    # ------------------------------------------------------------ ações
    def _alternar(self, skill):
        if skill["travada"]:
            messagebox.showinfo(
                "SkillDock",
                "'%s' vem do plugin %s.\n\nQuem ativa/desativa é o Claude:\n"
                "Settings > Plugins (ou ~/.claude/settings.json, chave enabledPlugins).\n\n"
                "O SkillDock não mexe aqui." % (skill["name"], skill["plugin"]),
                parent=self.raiz)
            return
        if skill["enabled"] and not self._confirmou:
            resposta = messagebox.askyesno(
                "SkillDock",
                "Desativar '%s'?\n\nA pasta vai para:\n%s\n\n"
                "É reversível: o interruptor ativa de novo. Nada é apagado."
                % (skill["name"], os.path.join(toggle.quarantine_dir(), skill["name"])),
                parent=self.raiz)
            if not resposta:
                return
            self._confirmou = True
        try:
            if skill["enabled"]:
                resultado = toggle.disable(skill["name"], skill["path"])
                registry.log_event(self.con, "disable",
                                   "%s -> %s" % (skill["name"], resultado["to"]))
            else:
                resultado = toggle.enable(skill["name"])
                registry.log_event(self.con, "enable",
                                   "%s <- %s" % (skill["name"], resultado["to"]))
        except toggle.ToggleError as exc:
            messagebox.showerror("SkillDock", "%s\n\n%s" % (exc.code, exc.message),
                                 parent=self.raiz)
            return
        except OSError as exc:
            registrar_erro("mover pasta")
            messagebox.showerror("SkillDock", "falhou ao mover a pasta:\n%s" % exc,
                                 parent=self.raiz)
            return
        except Exception:
            registrar_erro("alternar skill")
            messagebox.showerror("SkillDock", "erro inesperado — ver barra_erros.log",
                                 parent=self.raiz)
            return
        self._verificar_em_segundo_plano()

    def _mostrar_barra(self, _evento=None):
        """Sai do modo ocioso: reaparece, volta ao topo e atualiza se estiver velho."""
        self._ativo = True
        try:
            self.raiz.deiconify()
            self.raiz.overrideredirect(True)
            self.raiz.attributes("-topmost", True)
            self.raiz.lift()
        except tk.TclError:
            pass
        self._posicionar()
        self.raiz.after(250, self._ajustar_tamanho)
        self.raiz.after(600, self._garantir_visivel)
        import time
        if time.time() - self._ultima_verificacao > 60:
            self._verificar_em_segundo_plano()

    def _esconder_barra(self, _evento=None):
        """Modo ocioso: sai da tela mas continua na bandeja. Não encerra o app."""
        self._ativo = False
        self.dica.cancelar()
        self.raiz.withdraw()

    def _atualizar_menu_bandeja(self):
        if self.bandeja is None:
            return
        estado = "LIGADO" if inicio_automatico_ligado() else "DESLIGADO"
        self.bandeja.atualizar_itens([
            "Mostrar a barra", "Esconder a barra (modo ocioso)", "Verificar de novo", None,
            "Iniciar com o Windows: %s" % estado, None, "Sair"])

    def _sair(self, _evento=None):
        try:
            if self.bandeja:
                self.bandeja.parar()
        except Exception:
            pass
        self.raiz.destroy()

    # ------------------------------------------------------------ bandeja
    def _iniciar_bandeja(self):
        try:
            self.bandeja = tray.Bandeja(["Mostrar a barra"],
                                        dica="SkillDock — skills do computador")
            self._atualizar_menu_bandeja()
            if not self.bandeja.iniciar():
                registrar_erro("bandeja: %s" % getattr(self.bandeja, "_erro", "?"))
                self.bandeja = None
        except Exception:
            registrar_erro("iniciar bandeja")
            self.bandeja = None

    def _ler_bandeja(self):
        if self.bandeja is not None:
            for comando in self.bandeja.consumir():
                if comando in (-1, 0):        # clique esquerdo ou "Mostrar"
                    self._mostrar_barra()
                elif comando == 1:
                    self._esconder_barra()
                elif comando == 2:
                    self._verificar_em_segundo_plano()
                elif comando == 4:            # iniciar com o Windows
                    try:
                        ligar_inicio_automatico(not inicio_automatico_ligado())
                    except OSError:
                        registrar_erro("inicio automatico")
                    self._atualizar_menu_bandeja()
                elif comando == 6:
                    self._sair()
                    return
        # em modo ocioso podemos respirar mais devagar
        self.raiz.after(300 if self._ativo else 800, self._ler_bandeja)

    def _abrir_github(self):
        JanelaGitHub(self)

    def correr(self):
        self.raiz.mainloop()


class JanelaGitHub:
    """Buscar skills no GitHub e instalar dali — sem sair da barra."""

    def __init__(self, barra):
        self.barra = barra
        self.janela = tk.Toplevel(barra.raiz)
        self.janela.title("SkillDock — buscar no GitHub")
        self.janela.geometry("640x540")
        self.janela.configure(bg=BG)
        self.janela.attributes("-topmost", True)

        topo = tk.Frame(self.janela, bg=BG_TOPO)
        topo.pack(fill="x")
        self.termo = tk.StringVar(value="")
        entrada = tk.Entry(topo, textvariable=self.termo, bg="#22222c", fg=FG,
                           insertbackground=FG, relief="flat", font=("Segoe UI", 10))
        entrada.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=10)
        entrada.bind("<Return>", lambda e: self.buscar())
        entrada.focus_set()
        botao = tk.Label(topo, text="Buscar", bg=AZUL, fg="#0b1620",
                         font=("Segoe UI", 9, "bold"), padx=10, pady=3, cursor="hand2")
        botao.pack(side="right", padx=(0, 10), pady=10)
        botao.bind("<Button-1>", lambda e: self.buscar())

        self.aviso = tk.Label(self.janela, text="Dica: procure por 'seo', 'video', 'pdf'…",
                              bg=BG, fg=FG_APAGADO, font=("Segoe UI", 8), anchor="w")
        self.aviso.pack(fill="x", padx=10, pady=(6, 2))

        corpo = tk.Frame(self.janela, bg=BG)
        corpo.pack(fill="both", expand=True, padx=8, pady=6)

        def _rolavel(pai):
            tela = tk.Canvas(pai, bg=BG, highlightthickness=0)
            tela.pack(side="left", fill="both", expand=True)
            barra = tk.Scrollbar(pai, command=tela.yview, width=10)
            barra.pack(side="right", fill="y")
            tela.configure(yscrollcommand=barra.set)
            interno = tk.Frame(tela, bg=BG)
            item = tela.create_window((0, 0), window=interno, anchor="nw")
            interno.bind("<Configure>",
                         lambda e: tela.configure(scrollregion=tela.bbox("all")))
            tela.bind("<Configure>", lambda e: tela.itemconfigure(item, width=e.width))
            return interno

        self.lista = _rolavel(corpo)
        self._repos = []
        self._temporarios = []
        self.janela.protocol("WM_DELETE_WINDOW", self.fechar)

    def fechar(self):
        """Apaga os zips extraídos antes de fechar a janela."""
        for caminho in self._temporarios:
            try:
                import shutil as _sh
                _sh.rmtree(caminho, ignore_errors=True)
            except Exception:
                pass
        self._temporarios = []
        self.janela.destroy()

    def _limpar_temporarios_antigos(self):
        for caminho in self._temporarios:
            try:
                import shutil as _sh
                _sh.rmtree(caminho, ignore_errors=True)
            except Exception:
                pass
        self._temporarios = []

    # ------------------------------------------------------------ ações
    def buscar(self):
        termo = self.termo.get().strip()
        if not termo:
            self.aviso.configure(text="digite algo para procurar")
            return
        self._limpar_temporarios_antigos()
        self.aviso.configure(text="procurando '%s' no GitHub…" % termo)
        threading.Thread(target=self._buscar, args=(termo,), daemon=True).start()

    def _buscar(self, termo):
        try:
            achados = github_skills.procurar(termo, limite=12)
        except Exception as exc:
            self.janela.after(0, lambda: self.aviso.configure(text="falhou: %s" % exc))
            return
        self.janela.after(0, lambda: self._mostrar_repos(achados))

    def _mostrar_repos(self, achados):
        for w in self.lista.winfo_children():
            w.destroy()
        self._repos = achados
        if not achados:
            self.aviso.configure(text="nada encontrado")
            return
        self.aviso.configure(text="%d repositórios — clique para ver as skills" % len(achados))
        for repo in achados:
            linha = tk.Frame(self.lista, bg=BG_LINHA)
            linha.pack(fill="x", pady=2)
            titulo = tk.Label(linha, text="%s   ★%d" % (repo["full_name"], repo["estrelas"]),
                              bg=BG_LINHA, fg=FG, font=("Segoe UI", 9, "bold"), anchor="w")
            titulo.pack(fill="x", padx=8, pady=(5, 0))
            desc = tk.Label(linha, text=(repo["descricao"] or "")[:150], bg=BG_LINHA,
                            fg=FG_APAGADO, font=("Segoe UI", 8), anchor="w",
                            justify="left", wraplength=590)
            desc.pack(fill="x", padx=8, pady=(0, 5))
            for widget in (linha, titulo, desc):
                widget.bind("<Button-1>", lambda e, r=repo: self.ver_skills(r))
                widget.bind("<Enter>", lambda e, l=linha: l.configure(bg=BG_HOVER))
                widget.bind("<Leave>", lambda e, l=linha: l.configure(bg=BG_LINHA))

    def ver_skills(self, repo):
        self.aviso.configure(text="baixando %s para listar as skills…" % repo["full_name"])
        threading.Thread(target=self._ver_skills, args=(repo,), daemon=True).start()

    def _ver_skills(self, repo):
        try:
            raiz = github_skills.baixar_repo(repo["full_name"], repo["ramo"])
            self._temporarios.append(raiz)
            achadas = github_skills.encontrar_skills(raiz)
        except Exception as exc:
            self.janela.after(0, lambda: self.aviso.configure(text="falhou: %s" % exc))
            return
        self.janela.after(0, lambda: self._mostrar_skills(repo, achadas, raiz))

    def _mostrar_skills(self, repo, achadas, raiz):
        for w in self.lista.winfo_children():
            w.destroy()
        self._repo_atual = repo
        self._achadas = achadas
        self._raiz_atual = raiz

        voltar = tk.Label(self.lista, text="‹ voltar aos repositórios", bg=BG, fg="#8fb8e0",
                          font=("Segoe UI", 8, "bold"), anchor="w", cursor="hand2")
        voltar.pack(fill="x", padx=6, pady=(2, 4))
        voltar.bind("<Button-1>", lambda e: self._mostrar_repos(self._repos))

        if not achadas:
            self.aviso.configure(text="este repositório não tem pastas de skill")
            return
        self.aviso.configure(text="%s — %d skill(s)" % (repo["full_name"], len(achadas)))

        if len(achadas) > 12:                 # filtro só quando vale a pena
            self._filtro_repo = tk.StringVar(value="")
            campo = tk.Entry(self.lista, textvariable=self._filtro_repo, bg="#22222c",
                             fg=FG, insertbackground=FG, relief="flat",
                             font=("Segoe UI", 9))
            campo.pack(fill="x", padx=6, pady=(0, 6))
            campo.bind("KeyRelease", lambda e: self._render_linhas_skills())
            campo.focus_set()
        else:
            self._filtro_repo = None

        self._caixa_skills = tk.Frame(self.lista, bg=BG)
        self._caixa_skills.pack(fill="both", expand=True)
        self._render_linhas_skills()

    def _render_linhas_skills(self):
        caixa = getattr(self, "_caixa_skills", None)
        if caixa is None:
            return
        for w in caixa.winfo_children():
            w.destroy()
        termo = ""
        if getattr(self, "_filtro_repo", None) is not None:
            termo = self._filtro_repo.get().strip().lower()
        mostradas = [s for s in self._achadas
                     if not termo or termo in s["name"].lower()
                     or termo in (s.get("description") or "").lower()]
        if not mostradas:
            tk.Label(caixa, text="nenhuma skill com esse nome", bg=BG, fg=FG_APAGADO,
                     font=("Segoe UI", 8)).pack(pady=10)
        for skill in mostradas:
            linha = tk.Frame(caixa, bg=BG_LINHA)
            linha.pack(fill="x", pady=1)
            rotulo = tk.Label(linha, text=skill["name"][:32], bg=BG_LINHA, fg=FG,
                              font=("Segoe UI", 9), anchor="w")
            rotulo.pack(side="left", padx=(8, 4), pady=4)
            instalar = tk.Label(linha, text="instalar", bg="#25402f", fg=VERDE,
                                font=("Segoe UI", 8, "bold"), padx=8, cursor="hand2")
            instalar.pack(side="right", padx=8, pady=4)
            instalar.bind("<Button-1>",
                          lambda e, s=skill: self._instalar(s, self._raiz_atual))

    def _instalar(self, skill, raiz):
        conteudo = github_skills.resumo_conteudo(skill["pasta"])
        repo = getattr(self, "_repo_atual", {}).get("full_name", "repositório")
        linhas = ["Instalar '%s'?" % skill["name"], "", "de: %s" % repo]
        linhas.append("tamanho: %d ficheiro(s), %.1f KB" % (conteudo["total"],
                                                          conteudo["tamanho"] / 1024.0))
        if conteudo["codigo"]:
            linhas.append("atenção: %d ficheiro(s) de código (.py/.js/.exe…)" % conteudo["codigo"])
        linhas.append("")
        linhas.append("Vai para ~/.claude/skills. Não executo nada — só copio.")
        linhas.append("Se já existir skill com este nome, a atual vai para backup.")
        resposta = messagebox.askyesno("Instalar skill", "\n".join(linhas), parent=self.janela)
        if not resposta:
            return
        try:
            plano = github_skills.instalar(skill["pasta"], nome=skill["name"])
        except Exception as exc:
            messagebox.showerror("SkillDock", "falhou: %s" % exc, parent=self.janela)
            return
        self.aviso.configure(text="instalada em %s" % plano["destino"])
        self.barra._verificar_em_segundo_plano()


if __name__ == "__main__":
    if instancia_unica() is None:
        sys.exit(0)                       # já há uma barra aberta
    BarraSkills(iniciar_oculto="--oculto" in sys.argv).correr()
