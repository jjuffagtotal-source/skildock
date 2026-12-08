"""Entrypoint de exemplo. Não faz nada de perigoso: só existe para o DSC ter o que validar."""
import os


def check_services():
    return ["exemplo: sc.exe query seria chamado aqui"]


def read_drivers(path="C:/Windows/System32/drivers/etc"):
    try:
        return sorted(os.listdir(path))
    except OSError as exc:
        return ["erro: %s" % exc]


if __name__ == "__main__":
    print("serviços:", check_services())
    print("drivers:", read_drivers()[:5])
