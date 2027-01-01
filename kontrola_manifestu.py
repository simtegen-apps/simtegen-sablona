"""CI gate: the code must not contradict data-manifest.json.

Version 1 is a deliberately crude, deterministic heuristic: it greps the
deployed files for patterns that would mean network calls or browser storage
the manifest does not declare. It cannot prove compliance -- it exists so the
manifest cannot drift from reality *silently*, which is the failure mode that
turns a policy document into an aggravating circumstance. The legal template
itself is written and frozen by a human lawyer, never generated.

Stdlib only, so the CI step needs nothing but python3.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# The messages carry Czech diacritics; a Windows console defaulting to a
# legacy codepage must not turn a failed check into a UnicodeEncodeError.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

WEB = Path("web")
MANIFEST = Path("data-manifest.json")

# Patterns that mean an outbound request from the page (loading a foreign
# resource or calling out). Plain links (<a href="http...">) are fine -- the
# user clicks them; resources load without asking.
NETWORK_PATTERNS = (
    "fetch(",
    "XMLHttpRequest",
    "sendBeacon",
    "new WebSocket",
    '<script src="http',
    "<script src='http",
    'href="http',  # only checked inside <link ...> lines, see below
    "@import url(http",
    '<img src="http',
    "<img src='http",
)

STORAGE_PATTERNS = (
    "localStorage",
    "sessionStorage",
    "indexedDB",
    "document.cookie",
    # A form draft simtegen.js keeps in the browser (SimteGen.formular):
    # the product asks for it with this attribute, so the product declares it.
    "data-koncept",
)


LEGAL_PAGES = ("zasady.html",)

# Design system v5 („Dílna“; v2 was „Mřížka a papír“). The files are template
# infrastructure (the builder refreshes them on every build); produkt.css
# is the product's only design input.
NAVRH_SOUBORY = (
    "web/styl.css", "web/produkt.css", "web/simtegen.js",
    "web/pismo/schibsted-grotesk.woff2", "web/pismo/plex-mono-400.woff2", "web/pismo/plex-mono-500.woff2",
    "web/pismo/bricolage-grotesque.woff2", "web/pismo/bricolage-grotesque-ext.woff2",
    "web/ikony.svg",
)
_IKONA = re.compile(r"ikony\.svg#([A-Za-z0-9_-]+)")


def _nezname_ikony() -> list[str]:
    """An icon from the set that is not in it draws nothing — an empty
    square where the button's picture should be, and nobody notices until a
    customer does. The set is the template's (web/ikony.svg, refreshed by
    every build), so a name the builder made up fails here."""
    sada = WEB / "ikony.svg"
    if not sada.exists():
        return []
    zname = set(re.findall(r'<symbol id="([^"]+)"', sada.read_text(encoding="utf-8")))
    chyby: list[str] = []
    for path in sorted(p for p in WEB.rglob("*") if p.suffix in (".html", ".js") and p.is_file()):
        for jmeno in sorted(set(_IKONA.findall(path.read_text(encoding="utf-8", errors="replace"))) - zname):
            chyby.append(f"{path}: ikona „{jmeno}“ v sadě web/ikony.svg není — vyber ze seznamu v DESIGN.md "
                         "(Ikony), nebo nakresli vlastní inline SVG stejným stylem.")
    return chyby
PRAVNI_STRANKY = LEGAL_PAGES
_BARVA = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\s*\(")
_STYL_ATRIBUT = re.compile(r"""\sstyle\s*=\s*("[^"]*"|'[^']*')""", re.IGNORECASE)
_STYL_BLOK = re.compile(r"<style\b[^>]*>(.*?)</style\b[^>]*>", re.IGNORECASE | re.DOTALL)
_SVG_BARVA = re.compile(r"""\s(?:fill|stroke|stop-color)\s*=\s*("[^"]*"|'[^']*')""", re.IGNORECASE)
PAPIR_SVETLY, PAPIR_TMAVY = "#f6f4ef", "#161513"


def _jas(hex_barva: str) -> float:
    h = hex_barva.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    kanaly = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        kanaly.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * kanaly[0] + 0.7152 * kanaly[1] + 0.0722 * kanaly[2]


def kontrast(a: str, b: str) -> float:
    la, lb = sorted((_jas(a), _jas(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _zkontroluj_produkt_css() -> list[str]:
    """produkt.css: only --barva-produktu (light and dark) and readable on
    the paper in both schemes — the product's colour is a pointer and a
    word like „Dnes“, so it must pass as text. A file without a dark colour
    is judged by what the dark scheme then shows: the light one."""
    cesta = WEB / "produkt.css"
    if not cesta.exists():
        return []
    text = re.sub(r"/\*.*?\*/", "", cesta.read_text(encoding="utf-8"), flags=re.DOTALL)
    chyby: list[str] = []
    deklarace = re.findall(r"([-\w]+)\s*:\s*([^;{}]+);", text)
    for nazev, _ in deklarace:
        if nazev != "--barva-produktu":
            chyby.append(f"web/produkt.css smí nastavit jen --barva-produktu, ne {nazev}.")
    zbytek = re.sub(r"[-\w]+\s*:\s*[^;{}]+;", "", text)
    zbytek = re.sub(r"@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)", "", zbytek)
    if re.sub(r"[\s{}]|:root", "", zbytek):
        chyby.append("web/produkt.css obsahuje něco jiného než :root s --barva-produktu "
                     "(a volitelně totéž v @media (prefers-color-scheme: dark)).")
    tmavy = re.search(r"@media[^{]*dark[^{]*\{(.*)\}", text, re.DOTALL)
    svetla_cast = text[:tmavy.start()] if tmavy else text
    svetla = None
    for cast, papir, rezim in ((svetla_cast, PAPIR_SVETLY, "světlém"),
                               (tmavy.group(1) if tmavy else "", PAPIR_TMAVY, "tmavém")):
        m = re.search(r"--barva-produktu\s*:\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\s*;", cast)
        if not m:
            if rezim == "světlém":
                chyby.append("web/produkt.css nemá --barva-produktu jako #hex.")
            elif svetla:
                # No colour of its own for the dark scheme: the dark paper
                # then shows the light one — the main button, the pointer
                # and words like „Dnes“ in a colour made for a light ground.
                # Nothing measured it before, because nothing was declared.
                k = kontrast(svetla, papir)
                if k < 4.5:
                    chyby.append(f"web/produkt.css nemá barvu pro tmavý režim a světlá {svetla} má na tmavém "
                                 f"papíře kontrast jen {k:.1f}:1 — doplň @media (prefers-color-scheme: dark) "
                                 "se světlejší --barva-produktu (aspoň 4.5:1).")
            continue
        if rezim == "světlém":
            svetla = m.group(1)
        k = kontrast(m.group(1), papir)
        if k < 4.5:
            chyby.append(f"Barva produktu {m.group(1)} má v {rezim} režimu na papíře kontrast {k:.1f}:1 "
                         "— potřeba aspoň 4.5:1 (tmavší ve světlém, světlejší v tmavém).")
    return chyby


# The browser's own dialogs: grey boxes outside the design, foreign in the
# Google Play app, blocking the page. simtegen.js has SimteGen.potvrd /
# zeptej / vratitelne instead. obj.confirm( (a library method) is not one.
_NATIVNI_DIALOG = re.compile(r"(?<![\w.$])(?:window\.)?(confirm|prompt|alert)\s*\(")
# Infrastructure scripts are ours and refreshed every build.
_SKRIPTY_SABLONY = {"simtegen.js", "play.js", "sw.js"}


def _nativni_dialogy() -> list[str]:
    chyby: list[str] = []
    for path in sorted(list(WEB.glob("*.html")) + list(WEB.glob("*.js"))):
        if path.name in PRAVNI_STRANKY or path.name in _SKRIPTY_SABLONY:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        nalezy = sorted({m.group(1) for m in _NATIVNI_DIALOG.finditer(text)})
        if nalezy:
            chyby.append(f"{path}: {', '.join(n + '()' for n in nalezy)} — okno prohlížeče mimo design; "
                         "použij SimteGen.potvrd / SimteGen.zeptej, u mazání raději SimteGen.vratitelne "
                         "(viz DESIGN.md, Potvrzení a vrácení).")
    return chyby


def _barvy_v_html(text: str) -> list[str]:
    nalezy: list[str] = []
    for m in list(_STYL_ATRIBUT.finditer(text)) + list(_SVG_BARVA.finditer(text)):
        hodnota = m.group(1)[1:-1]
        if _BARVA.search(hodnota):
            nalezy.append(m.group(0).strip()[:60])
    for m in _STYL_BLOK.finditer(text):
        if _BARVA.search(m.group(1)):
            nalezy.append("<style> s barvou")
    return nalezy


# Inline scripts that are code, not data (JSON-LD, import maps are data).
# The end tag as browsers read it: `</script >` or `</script x>` closes a
# script too. CodeQL (py/bad-tag-filter) flags a bare `</script>` — rightly
# for a sanitizer; here it would only miss a script's end, but the alert
# failed every product PR carrying this file (Pneusklad #29, 13. 11. 2026).
_SKRIPT_KOD = re.compile(
    r'<script(?![^>]*\bsrc=)(?![^>]*(?:ld\+json|importmap|application/json))([^>]*)>(.*?)</script\b[^>]*>',
    re.S | re.I)


def _zkontroluj_syntaxi() -> list[str]:
    """Every script the browser or the Pages runtime will parse, through
    `node --check`. Pneusklad's Build 15 (10. 11. 2026) passed CI, the
    reviewer and deploy verification with an object key written as
    "a" + "b": the whole main script died on a SyntaxError and the app
    rendered nothing for anyone. Syntax is not taste — a machine says it.
    Without node (never on CI, where wrangler needs it) the check is
    skipped, not failed: it must not block a builder's machine."""
    import subprocess
    import tempfile

    try:
        import vizualni_kontrola
    except ModuleNotFoundError:
        return ["syntaxi skriptů nejde zkontrolovat: chybí vizualni_kontrola.py — je součást šablony "
                "(stavitel ho obnovuje při stavbě)."]

    node = vizualni_kontrola.najdi_program("node")
    if not node:
        print("Kontrola syntaxe skriptů přeskočena: chybí node.")
        return []
    kusy: list[tuple[str, str, str]] = []  # (where, code, suffix)
    for path in sorted(WEB.glob("*.html")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for i, m in enumerate(_SKRIPT_KOD.finditer(text), 1):
            modul = "module" in m.group(1).lower()
            kusy.append((f"{path} (skript {i})", m.group(2), ".mjs" if modul else ".js"))
    for path in sorted(WEB.glob("*.js")):
        kusy.append((str(path), path.read_text(encoding="utf-8", errors="replace"), ".js"))
    funkce = Path("functions")
    if funkce.is_dir():
        for path in sorted(funkce.rglob("*.js")):
            kusy.append((str(path), path.read_text(encoding="utf-8", errors="replace"), ".mjs"))
    chyby: list[str] = []
    with tempfile.TemporaryDirectory(prefix="simtegen-syntaxe-") as tmp:
        for n, (kde, kod, pripona) in enumerate(kusy):
            soubor = Path(tmp) / f"k{n}{pripona}"
            soubor.write_text(kod, encoding="utf-8")
            r = subprocess.run([node, "--check", str(soubor)], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            if r.returncode != 0:
                radky = [x for x in (r.stderr or "").splitlines() if x.strip()]
                chyba = next((x for x in radky if "Error" in x), radky[-1] if radky else "?")
                misto = radky[0].rsplit(":", 1)[-1] if radky else "?"
                chyby.append(f"{kde}: syntaktická chyba na řádku {misto} — {chyba.strip()} "
                             "(skript by v prohlížeči nespustil nic)")
    return chyby


def _zkontroluj_design() -> list[str]:
    """The deterministic part of the design bar (v3). The taste part — the
    four states, detail that carries information, a tool screen that is
    really a drawing — is the reviewer's, from screenshots; one main
    action and readable text are measured by vizualni_kontrola.py."""
    chyby: list[str] = []
    for rel in NAVRH_SOUBORY:
        if not Path(rel).exists():
            chyby.append(f"{rel} chybí — návrhový systém v5 je součást každého produktu "
                         "(stavitel ho obnovuje ze šablony).")
    styl = WEB / "styl.css"
    if styl.exists() and "simtegen-navrh v5" not in styl.read_text(encoding="utf-8")[:200]:
        chyby.append("web/styl.css není návrhový systém v5 — v produktu se neupravuje, obnoví ho stavba.")
    chyby += _zkontroluj_produkt_css()
    chyby += _nativni_dialogy()
    chyby += _nezname_ikony()
    chyby += _zkontroluj_syntaxi()
    for path in sorted(WEB.glob("*.html")):
        if path.name in PRAVNI_STRANKY or path.name == "offline.html":
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for odkaz, co in (('href="styl.css"', "styl.css"), ('href="produkt.css"', "produkt.css"),
                          ('src="simtegen.js"', "simtegen.js (úvodní obrazovka s logem)")):
            if odkaz not in text:
                chyby.append(f"{path}: nenačítá {co} (viz Kostra v DESIGN.md).")
        if 'name="viewport"' not in text:
            chyby.append(f"{path}: chybí <meta name=\"viewport\"> — není to mobilní stránka.")
        if 'name="application-name"' not in text:
            chyby.append(f"{path}: chybí <meta name=\"application-name\"> — název produktu pro úvodní obrazovku.")
        # Mandatory reporting: simtegen.js opens the form for any element with
        # this class; a page without one leaves the customer no way to tell us.
        if "nahlasit-chybu" not in text:
            chyby.append(f"{path}: chybí tlačítko „Nahlásit chybu“ (class=\"nahlasit-chybu\") — "
                         "hlášení chyb je povinné na každé stránce aplikace.")
        if '<link rel="stylesheet" href="http' in text or "@import" in text:
            chyby.append(f"{path}: externí styl/písmo — produkty jsou bez závislostí.")
        for nalez in _barvy_v_html(text):
            chyby.append(f"{path}: barva zapsaná přímo v HTML ({nalez}) — barvy jsou jen ve styl.css "
                         "a produkt.css, použij třídu nebo proměnnou.")
    return chyby

def _zkontroluj_bezpecnost(manifest: dict, preskocit: set[Path]) -> list[str]:
    """bezpecnostni_kontrola.py: who may call which endpoint, SQL only with
    bound values, customer data filtered by uzivatel_id, no HTML or code
    built from text, no keys in the repository, the CSP header. Infra like
    this checker — the build refreshes it, so every product gets the rules."""
    if not Path("bezpecnostni_kontrola.py").exists():
        return ["chybí bezpecnostni_kontrola.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import bezpecnostni_kontrola

    try:
        # Template files keep their exceptions only with the template's
        # content (kontroly_ze_sablony, C-03) — the same verdict the CI gate
        # gives, here already in the builder's pre-check. A product whose
        # copy predates it falls back to the check by name; CI does not.
        import kontroly_ze_sablony

        zkontroluj = kontroly_ze_sablony.bezpecnost_podle_obsahu
    except (ImportError, AttributeError):
        zkontroluj = bezpecnostni_kontrola.zkontroluj_vse
    chyby, upozorneni = zkontroluj(Path.cwd(), manifest, preskocit)
    for u in upozorneni:
        print("Upozornění: bezpečnost:", u)
    return [f"bezpečnost: {c}" for c in chyby]


def _zkontroluj_vzhled() -> list[str]:
    """The rendered page (vizualni_kontrola.py): no sideways scroll at 360–1440
    px, labels, thumb-sized targets, contrast in light and dark. Mandatory on
    GitHub Actions, where Chrome always exists — a check that silently skips
    in CI would be a rule that looks enforced and is not. Elsewhere a missing
    browser skips it; VIZUALNI_KONTROLA=vypnuto skips it too, outside CI only
    (the template's own tests run this checker dozens of times)."""
    import os

    v_ci = os.environ.get("GITHUB_ACTIONS") == "true"
    if not v_ci and os.environ.get("VIZUALNI_KONTROLA") == "vypnuto":
        return []
    if not Path("vizualni_kontrola.py").exists():
        return ["chybí vizualni_kontrola.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import vizualni_kontrola

    problemy, _, poznamka = vizualni_kontrola.zkontroluj(Path.cwd(), povinne=v_ci)
    if poznamka and not problemy:
        print("Vizuální kontrola:", poznamka)
    return [f"vzhled: {p}" for p in problemy]


def _zkontroluj_safari() -> list[str]:
    """The pages in WebKit as an iPhone (webkit_kontrola.py) — the browser
    of every iPhone customer, which no other check renders. CI only; an
    install that fails is a note, not a blocked deploy."""
    if not Path("webkit_kontrola.py").exists():
        return ["chybí webkit_kontrola.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    import webkit_kontrola

    problemy, poznamka = webkit_kontrola.zkontroluj(Path.cwd())
    if poznamka and not problemy:
        print("Safari (WebKit):", poznamka)
    return [f"safari: {p}" for p in problemy]


def _zkontroluj_aplikaci(manifest: dict) -> list[str]:
    """The installable-app module (vykresli_aplikaci.py): off without an
    `aplikace` section; on, every generated file must equal the generator."""
    if "aplikace" not in manifest:
        return []
    try:
        import vykresli_aplikaci
    except ImportError:
        return ["data-manifest.json zapíná modul aplikace, ale chybí vykresli_aplikaci.py "
                "(obnoví ho příští stavba ze šablony)."]
    return vykresli_aplikaci.zkontroluj(manifest)


def _zkontroluj_seo(manifest: dict) -> list[str]:
    """Search and link-preview tags (vykresli_seo.py): in every product,
    the block in index.html and robots/sitemap equal to the generator."""
    try:
        import vykresli_seo
    except ImportError:
        return ["chybí vykresli_seo.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    return vykresli_seo.zkontroluj(manifest)


def _zkontroluj_napovedu() -> list[str]:
    """The help page (vykresli_napovedu.py): when napoveda.json exists,
    valid, and web/napoveda.html plus the footer link equal to the
    generator. Without it nothing — SimteGen's pre-check asks the builder."""
    if not Path("napoveda.json").exists():
        return []
    try:
        import vykresli_napovedu
    except ImportError:
        return ["chybí vykresli_napovedu.py — je součást šablony (stavitel ho obnovuje při stavbě)."]
    return vykresli_napovedu.zkontroluj(Path.cwd())


def _bez_seo(path: Path, text: str) -> str:
    """web/index.html without the generated SEO block, for the scans: its
    canonical <link href="https://…"> is not a request, and nothing can
    hide in the block, because _zkontroluj_seo proves it equals the
    generator. Only the files that proof covers: index.html, and a language
    page carrying the generator's stamp (without it the page is the product's
    own and is scanned whole)."""
    try:
        import vykresli_seo
    except ImportError:
        return text
    if path != WEB / "index.html" and not vykresli_seo.nase_stranka(path):
        return text
    return vykresli_seo.bez_bloku(text)


def _generovane(manifest: dict) -> set[Path]:
    """Files owned by a generator that proves them separately — the service
    worker has to fetch and cache, which the scans below would flag."""
    try:
        import vykresli_aplikaci
    except ImportError:
        return set()
    return vykresli_aplikaci.generovane_soubory(manifest)


def _zkontroluj_jazyky() -> list[str]:
    """Languages (DESIGN.md, Jazyky): the dictionary is complete and the
    keys the pages use exist — shared with the other template."""
    try:
        import kontrola_jazyku
    except ImportError:
        return ["kontrola_jazyku.py chybí — je to infrastruktura šablony, obnoví ji stavba"]
    return kontrola_jazyku.zkontroluj(WEB)


def _upozorni_na_inline() -> None:
    """bezpecnostni_kontrola.inline_skripty: pages with inline scripts or
    on…= handlers. Printed, never a failure — builder-made pages have them,
    and each one keeps 'unsafe-inline' in the CSP. A product that clears
    the list can then drop it."""
    if not Path("bezpecnostni_kontrola.py").exists():
        return
    import bezpecnostni_kontrola

    for radek in bezpecnostni_kontrola.inline_skripty(Path.cwd()):
        print("Upozornění: bezpečnost:", radek)


def main() -> int:
    if not MANIFEST.exists():
        print("CHYBA: chybí data-manifest.json.")
        return 1
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    violations: list[str] = []
    preskocit = _generovane(manifest)

    for path in sorted(WEB.rglob("*")):
        if path in preskocit:
            continue
        if not path.is_file() or path.suffix.lower() not in (
            ".html", ".htm", ".js", ".css", ".mjs",
        ):
            continue
        text = _bez_seo(path, path.read_text(encoding="utf-8", errors="replace"))
        lines = text.splitlines()

        # simtegen.js is template infra (refreshed every build): its only
        # request is the report form to the product's own /api/ — not a call
        # out. Everything else on the page is still scanned.
        if manifest.get("externi_pozadavky") == "zadne" and path.name != "simtegen.js":
            for number, line in enumerate(lines, 1):
                for pattern in NETWORK_PATTERNS:
                    if pattern == 'href="http':
                        # An external stylesheet is a request; a plain link is not.
                        if "<link" in line and pattern in line:
                            violations.append(f"{path}:{number}: externí <link> ({line.strip()[:80]})")
                        continue
                    if pattern in line:
                        violations.append(f"{path}:{number}: {pattern} ({line.strip()[:80]})")

        # simtegen.js stores only the drafts a product asks for with
        # data-koncept — that attribute is what the scan looks for in the
        # product's own files.
        if not manifest.get("uloziste_v_prohlizeci") and path.name != "simtegen.js":
            for number, line in enumerate(lines, 1):
                for pattern in STORAGE_PATTERNS:
                    if pattern in line:
                        violations.append(f"{path}:{number}: {pattern} ({line.strip()[:80]})")

    _upozorni_na_inline()
    violations += _zkontroluj_design()
    violations += _zkontroluj_aplikaci(manifest)
    violations += _zkontroluj_seo(manifest)
    violations += _zkontroluj_napovedu()
    violations += _zkontroluj_jazyky()
    violations += _zkontroluj_bezpecnost(manifest, preskocit)
    violations += _zkontroluj_vzhled()
    violations += _zkontroluj_safari()
    if violations:
        print("Kód se rozešel s data-manifest.json nebo s DESIGN.md:")
        for violation in violations:
            print(" -", violation)
        print("Buď to z kódu odstraň, nebo to deklaruj v manifestu (a v zásadách).")
        return 1
    print("Manifest souhlasí s kódem.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
