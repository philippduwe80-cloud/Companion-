"""Messskripte für M1.1: prüfen, ob die Nord2 Bild- und Sprachverarbeitung schaffen.

Aufruf: ``python -m companion.bench {info,thermal,mic,stt,pose} …``
(Anleitung: docs/TESTING.md, Abschnitt „Messungen M1.1“).

Die Messungen ändern nichts am System und speichern nur ein JSON-Ergebnis
unter ``runtime/bench/``. Rohaudio wird nur mit ``--save-wav`` gespeichert.
Schwere Pakete (OpenCV, MediaPipe, faster-whisper) werden erst bei Bedarf
importiert; ``info``, ``thermal`` und ``mic`` laufen mit der
Standardbibliothek direkt in Termux.
"""
