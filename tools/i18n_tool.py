# -*- coding: utf-8 -*-
"""
Herramienta de internacionalización (i18n) para TelegramAccess.

Uso:
    python tools/i18n_tool.py --extract
    python tools/i18n_tool.py --translate en pt
    python tools/i18n_tool.py --compile
    python tools/i18n_tool.py --all en pt
"""

import argparse
import ast
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import polib

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

LOCALES_DIR = ROOT_DIR / "data" / "locales"
POT_PATH = LOCALES_DIR / "telegramaccess.pot"
DOMAIN = "telegramaccess"

PLACEHOLDER_RE = re.compile(r"\{[^{}]*\}|https?://[^\s,]+")
AMP_MNEMONIC_RE = re.compile(r"(?<!&)&(?!&)(?=\w)")


def extraer_cadenas_ast() -> dict:
    """Extrae todas las cadenas literales pasadas a _(...) o _t(...) en main.py y app/."""
    encontradas = {}  # msgid -> list[(relpath, lineno)]
    archivos = [ROOT_DIR / "main.py"] + sorted((ROOT_DIR / "app").rglob("*.py"))

    for path in archivos:
        if not path.is_file():
            continue
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(path))
        rel = path.relative_to(ROOT_DIR).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in ("_", "_t") and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str) and arg0.value:
                        encontradas.setdefault(arg0.value, []).append((rel, node.lineno))
    return encontradas


def generar_pot() -> Path:
    """Genera data/locales/telegramaccess.pot desde cero con todas las cadenas encontradas."""
    LOCALES_DIR.mkdir(parents=True, exist_ok=True)
    cadenas = extraer_cadenas_ast()

    pot = polib.POFile()
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M+0000")
    pot.metadata = {
        "Project-Id-Version": "TelegramAccess",
        "POT-Creation-Date": ahora,
        "PO-Revision-Date": "YEAR-MO-DA HO:MI+ZONE",
        "Last-Translator": "TelegramAccess Team",
        "Language-Team": "es",
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
        "X-Generator": "TelegramAccess i18n_tool.py",
    }

    for msgid, occs in sorted(cadenas.items(), key=lambda kv: kv[1][0]):
        occs_unicas = [(f, str(ln)) for f, ln in sorted(set(occs))]
        flags = ["python-brace-format"] if PLACEHOLDER_RE.search(msgid) else []
        pot.append(polib.POEntry(msgid=msgid, msgstr="", occurrences=occs_unicas, flags=flags))

    pot.save(str(POT_PATH))
    print(f"[EXTRACT] {len(pot)} cadenas guardadas en {POT_PATH}")
    return POT_PATH


def _preparar_para_traducir(texto: str):
    """Separa atajo tras tabulador, limpia aceleradores '&' y enmascara placeholders/saltos."""
    atajo = ""
    cuerpo = texto
    if "\t" in texto:
        idx = texto.rfind("\t")
        posible_atajo = texto[idx + 1:]
        if any(k in posible_atajo for k in ("Ctrl", "Alt", "Shift", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12")):
            cuerpo = texto[:idx]
            atajo = "\t" + posible_atajo

    # Conservar && literal y quitar & acelerador en mitad de palabra para no romper la traducción
    cuerpo = cuerpo.replace("&&", "__AMP2__")
    cuerpo = AMP_MNEMONIC_RE.sub("", cuerpo)
    cuerpo = cuerpo.replace("__AMP2__", "&")

    placeholders = []

    def _reemp(m):
        idx = len(placeholders)
        placeholders.append(m.group(0))
        return f"XPLH{idx}X"

    enmascarado = PLACEHOLDER_RE.sub(_reemp, cuerpo)
    enmascarado = enmascarado.replace("\n", " XNLX ")
    return enmascarado, placeholders, atajo


def _restaurar_traducido(trad: str, placeholders: list, atajo: str) -> str:
    res = trad
    res = re.sub(r"\s*XNLX\s*", "\n", res)
    for idx, ph in enumerate(placeholders):
        # Acepta ligeras variaciones de espaciado/mayúsculas que a veces introduce el traductor
        res = re.sub(rf"XPLH\s*{idx}\s*X", lambda _m, p=ph: p, res, flags=re.IGNORECASE)
    return res + atajo


def _placeholders_validos(orig: str, trad: str) -> bool:
    return sorted(PLACEHOLDER_RE.findall(orig)) == sorted(PLACEHOLDER_RE.findall(trad))


def traducir_idioma(lang: str, forzar: bool = False):
    """Sincroniza el .po de `lang` con el .pot y traduce automáticamente entradas pendientes."""
    if not POT_PATH.is_file():
        generar_pot()

    pot = polib.pofile(str(POT_PATH))
    po_dir = LOCALES_DIR / lang / "LC_MESSAGES"
    po_dir.mkdir(parents=True, exist_ok=True)
    po_path = po_dir / f"{DOMAIN}.po"

    if po_path.is_file() and not forzar:
        po = polib.pofile(str(po_path))
        po.merge(pot)
    else:
        po = polib.POFile()
        po.metadata = dict(pot.metadata)
        po.metadata["Language"] = lang
        for entry in pot:
            po.append(polib.POEntry(
                msgid=entry.msgid,
                msgstr="",
                occurrences=entry.occurrences,
                flags=entry.flags,
            ))

    pendientes = [e for e in po if not e.obsolete and (not e.msgstr.strip() or forzar)]
    print(f"[TRANSLATE:{lang}] Total entradas: {len(po)} | Pendientes: {len(pendientes)}")
    if not pendientes:
        po.save(str(po_path))
        return po_path

    from app.services.translation.providers.google_translation_provider import GoogleTranslationProvider
    prov = GoogleTranslationProvider()

    # Agrupar en lotes usando separador seguro
    SEP = "\n@@@\n"
    BATCH_SIZE = 18
    lotes = [pendientes[i:i + BATCH_SIZE] for i in range(0, len(pendientes), BATCH_SIZE)]

    def _traducir_uno(entry):
        enm, phs, atajo = _preparar_para_traducir(entry.msgid)
        if not enm.strip():
            return entry.msgid
        for intento in range(3):
            try:
                raw = prov.traducir(enm, "es", lang)
                cand = _restaurar_traducido(raw, phs, atajo).strip()
                if cand and _placeholders_validos(entry.msgid, cand):
                    return cand
            except Exception:
                time.sleep(0.5 * (intento + 1))
        return entry.msgid

    def _procesar_lote(lote):
        preparados = [_preparar_para_traducir(e.msgid) for e in lote]
        bloque = SEP.join(p[0] for p in preparados)
        try:
            raw = prov.traducir(bloque, "es", lang)
            partes = re.split(r"\n*\s*@@@\s*\n*", raw)
            if len(partes) == len(lote):
                resultados = []
                for entry, part, (_enm, phs, atajo) in zip(lote, partes, preparados):
                    cand = _restaurar_traducido(part, phs, atajo).strip()
                    if cand and _placeholders_validos(entry.msgid, cand):
                        resultados.append((entry, cand))
                    else:
                        resultados.append((entry, _traducir_uno(entry)))
                return resultados
        except Exception:
            pass
        # Fallback individual si el lote falló o cambió el número de separadores
        return [(entry, _traducir_uno(entry)) for entry in lote]

    completados = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_procesar_lote, lote) for lote in lotes]
        for fut in as_completed(futs):
            for entry, trad in fut.result():
                entry.msgstr = trad
                completados += 1
            if completados % 180 == 0 or completados == len(pendientes):
                print(f"  [{lang}] {completados}/{len(pendientes)} traducidas...")

    # Validación final estricta de placeholders
    corregidos = 0
    for entry in po:
        if entry.msgstr and not _placeholders_validos(entry.msgid, entry.msgstr):
            entry.msgstr = entry.msgid
            corregidos += 1
    if corregidos:
        print(f"  [{lang}] Avisos: {corregidos} entradas revertidas por inconsistencia de placeholders.")

    po.save(str(po_path))
    print(f"[TRANSLATE:{lang}] Guardado en {po_path}")
    return po_path


def compilar_mo():
    """Compila todos los .po de TelegramAccess a .mo."""
    total = 0
    for po_path in sorted(LOCALES_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.po")):
        po = polib.pofile(str(po_path))
        mo_path = po_path.with_suffix(".mo")
        po.save_as_mofile(str(mo_path))
        traducidas = sum(1 for e in po if not e.obsolete and e.msgstr.strip())
        print(f"[COMPILE] {po_path.parent.parent.name}: {traducidas}/{len(po)} -> {mo_path}")
        total += 1
    return total


def main():
    parser = argparse.ArgumentParser(description="Herramienta i18n de TelegramAccess")
    parser.add_argument("--extract", action="store_true", help="Extrae cadenas a telegramaccess.pot")
    parser.add_argument("--translate", nargs="+", metavar="LANG", help="Traduce a los idiomas indicados (ej: en pt)")
    parser.add_argument("--compile", action="store_true", help="Compila archivos .po a .mo")
    parser.add_argument("--all", nargs="+", metavar="LANG", help="Ejecuta extract + translate + compile")
    parser.add_argument("--force", action="store_true", help="Retraduce también cadenas ya traducidas")
    args = parser.parse_args()

    if args.all:
        generar_pot()
        for lang in args.all:
            traducir_idioma(lang, forzar=args.force)
        compilar_mo()
        return

    if args.extract:
        generar_pot()
    if args.translate:
        for lang in args.translate:
            traducir_idioma(lang, forzar=args.force)
    if args.compile:
        compilar_mo()


if __name__ == "__main__":
    main()
