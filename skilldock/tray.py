"""Ícone na bandeja do Windows, sem dependências externas (Shell_NotifyIcon via ctypes).

Uso:
    from skilldock import tray
    t = tray.Bandeja(["Abrir a barra", "Verificar de novo", "Sair"])
    t.iniciar()
    cmd = t.consumir()   # chamar periodicamente na thread do Tk (nunca bloqueia)
    t.parar()

O ícone vive numa thread própria com a sua bomba de mensagens; o que ele produz
fica numa fila simples que a thread principal (Tk) lê. Assim o Tk nunca é tocado
de fora da sua thread.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Protótipos explícitos: sem eles o ctypes assume int de 32 bits e um handle de
# 64 bits estoura com OverflowError.
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                   wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                   wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.LoadIconW.restype = wintypes.HICON
user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                  wintypes.LPARAM]
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t,
                               wintypes.LPCWSTR]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.c_void_p]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                              ctypes.c_int, ctypes.c_int, wintypes.UINT]

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
LR_DEFAULTSIZE = 0x0040

WM_APP = 0x8000
WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x0001, 0x0002, 0x0004
MF_STRING, MF_SEPARATOR = 0x0000, 0x0800
TPM_RETURNCMD, TPM_RIGHTBUTTON = 0x0100, 0x0002
GWLP_WNDPROC = -4
HWND_MESSAGE = wintypes.HWND(-3)
IDI_APPLICATION = 32512


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class Bandeja:
    """Ícone na bandeja com menu de contexto."""

    def __init__(self, itens, dica="SkillDock"):
        self.itens = list(itens)          # rótulos do menu, na ordem
        self.dica = dica[:127]
        self._fila = []
        self._trava = threading.Lock()
        self._hwnd = None
        self._proc = None                 # manter referência: senão o GC leva o callback
        self._pronto = threading.Event()
        self._erro = None
        self._thread = None

    # ------------------------------------------------------------ público
    def iniciar(self, timeout=5.0):
        self._thread = threading.Thread(target=self._bombear, daemon=True)
        self._thread.start()
        self._pronto.wait(timeout)
        return self._erro is None

    def consumir(self):
        """Devolve a lista de comandos pendentes (índices do menu; -1 = clique no ícone)."""
        with self._trava:
            itens = self._fila[:]
            self._fila.clear()
        return itens

    def atualizar_itens(self, itens):
        """Troca os rótulos do menu — o menu é construído de novo a cada clique direito."""
        self.itens = list(itens)

    def parar(self):
        if self._hwnd:
            dados = self._dados_icon()
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(dados))
            self._hwnd = None

    # ------------------------------------------------------------ interno
    def _carregar_icone(self):
        """Ícone próprio do SkillDock; cai para o do sistema se não carregar."""
        try:
            from . import icon

            caminho = icon.garantir_ico()
            hicon = user32.LoadImageW(None, caminho, IMAGE_ICON, 0, 0,
                                     LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if hicon:
                return hicon
        except Exception:
            pass
        return user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))

    def _dados_icon(self):
        dados = NOTIFYICONDATAW()
        dados.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        dados.hWnd = self._hwnd
        dados.uID = 1
        dados.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        dados.uCallbackMessage = WM_APP + 1
        dados.hIcon = self._carregar_icone()
        dados.szTip = self.dica
        return dados

    def _registrar(self, texto):
        """Deixa rasto do que a bandeja fez (com pythonw não há console)."""
        try:
            import os
            from .paths import state_dir
            with open(os.path.join(state_dir(), "bandeja.log"), "a", encoding="utf-8") as fh:
                fh.write("%s\n" % texto)
        except OSError:
            pass

    def _enfileirar(self, valor):
        with self._trava:
            self._fila.append(valor)

    def _menu(self):
        menu = user32.CreatePopupMenu()
        for indice, rotulo in enumerate(self.itens):
            if rotulo is None:
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            else:
                user32.AppendMenuW(menu, MF_STRING, 100 + indice, rotulo)
        ponto = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(ponto))
        # Sem SetForegroundWindow o menu não fecha ao clicar fora (bug clássico da bandeja).
        user32.SetForegroundWindow(self._hwnd)
        escolha = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON,
                                        ponto.x, ponto.y, 0, self._hwnd, None)
        user32.PostMessageW(self._hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)
        if escolha >= 100:
            self._enfileirar(escolha - 100)

    def _ao_receber(self, hwnd, msg, wparam, lparam):
        if msg == WM_APP + 1:
            if lparam in (WM_RBUTTONUP, WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                if lparam == WM_RBUTTONUP:
                    self._menu()
                else:
                    self._enfileirar(-1)   # clique esquerdo: ação principal
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _bombear(self):
        try:
            hinst = kernel32.GetModuleHandleW(None)
            self._proc = WNDPROC(self._ao_receber)
            hwnd = user32.CreateWindowExW(0, "STATIC", "SkillDockBandeja", 0,
                                          0, 0, 0, 0, HWND_MESSAGE, None, hinst, None)
            if not hwnd:
                self._erro = "CreateWindowEx falhou"
                self._pronto.set()
                return
            self._hwnd = hwnd
            user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC,
                                     ctypes.cast(self._proc, ctypes.c_void_p))
            dados = self._dados_icon()
            if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(dados)):
                self._erro = "Shell_NotifyIcon falhou"
                self._pronto.set()
                return
            self._registrar("icone adicionado hwnd=%s hIcon=%s" % (hwnd, dados.hIcon))
            self._pronto.set()
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # a bandeja nunca pode derrubar a aplicação
            self._erro = str(exc)
            self._pronto.set()
