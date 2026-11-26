#!/usr/bin/env python3
"""Atajo para ejecutar el analizador canónico desde la raíz del repositorio.

Uso:
    python analizar.py [carpeta_de_resultados]

Si no se indica una carpeta se usa ``docker/resultados``. La implementación
real está en ``docker/analisis/analizar.py`` para no duplicar código.
"""

from pathlib import Path
import runpy
import sys


def main() -> None:
    raiz = Path(__file__).resolve().parent
    canonico = raiz / "docker" / "analisis" / "analizar.py"
    argumentos = sys.argv[1:] or ["docker/resultados"]
    sys.argv = [str(canonico), *argumentos]
    runpy.run_path(str(canonico), run_name="__main__")


if __name__ == "__main__":
    main()
