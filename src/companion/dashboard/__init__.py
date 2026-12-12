"""Dashboard (M1.6, D10/D14).

- ``feed``: Modul im Server-Knoten (nur Standardbibliothek). Startet den
  Dashboard-Prozess und schreibt Zustand und Ereignisse als JSON-Zeilen in
  dessen stdin.
- ``state``: Zustand des Dashboards aus diesen Zeilen (Standardbibliothek).
- ``app``, ``runner``: FastAPI-Anwendung und Prozess
  (``python -m companion.dashboard``), nur mit dem Extra ``dashboard``
  (Debian-proot).
"""
