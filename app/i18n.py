
# app/i18n.py

"""MrCoopersPDF – Internationalization (i18n) module."""
import contextlib
import json
import locale
import logging
import os
import shutil
import sys
import threading
from typing import Callable

_log = logging.getLogger(__name__)

_TRANSLATIONS: dict = {}
_LANG: str = "en"

_CONFIG_LOCK = threading.RLock()

_LEGACY_CONFIG = os.path.join(os.path.expanduser("~"), ".MrCoopersPDF_config.json")
_LEGACY_SIGNATURE = os.path.join(os.path.expanduser("~"), ".MrCoopersPDF_signature.png")


def _resolve_config_paths() -> tuple[str, str]:
    """Return (config_path, signature_path)."""
    if os.path.isfile(_LEGACY_CONFIG):
        return _LEGACY_CONFIG, _LEGACY_SIGNATURE
    if sys.platform in ("win32", "darwin"):
        return _LEGACY_CONFIG, _LEGACY_SIGNATURE
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    d = os.path.join(xdg, "MrCoopersPDF")
    return os.path.join(d, "config.json"), os.path.join(d, "signature.png")


_CONFIG_PATH, _SIGNATURE_PATH = _resolve_config_paths()


_SIG_I18N = {
    "en": {
        "edit.paste_image": "Paste Image",
        "edit.paste_image.btn": "Paste image from clipboard (Ctrl+V)",
        "edit.paste_image.none": "No image found on the clipboard. Copy an image or take a screenshot first.",
        "edit.paste_image.no_pdf": "Open a PDF first.",
        "edit.paste_image.failed": "Could not read the clipboard image.",
        "edit.paste_image.done": "Pasted {n} image(s) - drag to move, drag the corner handles to resize.",
        "edit.paste_image.hint": "Tip: press Ctrl+V to paste an image from the clipboard onto the page.",
        "viewer.add_signature": "Add Signature",
        "edit.signature.saved_tab": "My Signatures",
        "edit.signature.new_tab": "Create / Import",
        "edit.signature.no_saved": "No saved signatures yet. Create or import one!",
        "edit.signature.delete_confirm": "Delete this saved signature?",
        "edit.signature.filter": "Signatures (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "Signature name (optional):",
        "edit.signature.place_hint": "Left-click on page to place signature. Right-click to cancel.",
        "edit.signature.resize_hint": "Drag handles to resize. Click outside or press Enter to apply.",
        "viewer.sig_placed": "✔ Signature added (Ctrl+Z to undo, Ctrl+S to save)",
        "edit.mode.highlight": "Highlight Text",
        "edit.mode.highlight_rect": "Highlight Rectangle",
        "edit.hint.highlight": "Drag across text or click a word to highlight it (snaps to lines).",
        "edit.hint.highlight_rect": "Drag across any area to draw a highlight rectangle box.",
    },
    "pt": {
        "edit.paste_image": "Colar Imagem",
        "edit.paste_image.btn": "Colar imagem da área de transferência (Ctrl+V)",
        "edit.paste_image.none": "Nenhuma imagem na área de transferência. Copie uma imagem ou faça uma captura de ecrã primeiro.",
        "edit.paste_image.no_pdf": "Abra primeiro um PDF.",
        "edit.paste_image.failed": "Não foi possível ler a imagem da área de transferência.",
        "edit.paste_image.done": "{n} imagem(ns) colada(s) - arraste para mover, arraste os cantos para redimensionar.",
        "edit.paste_image.hint": "Dica: prima Ctrl+V para colar uma imagem da área de transferência na página.",
        "viewer.add_signature": "Adicionar Assinatura",
        "edit.signature.saved_tab": "Minhas Assinaturas",
        "edit.signature.new_tab": "Criar / Importar",
        "edit.signature.no_saved": "Ainda não tem assinaturas guardadas. Crie ou importe uma!",
        "edit.signature.delete_confirm": "Eliminar esta assinatura guardada?",
        "edit.signature.filter": "Assinaturas (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "Nome da assinatura (opcional):",
        "edit.signature.place_hint": "Clique com o botão esquerdo para posicionar. Botão direito para cancelar.",
        "edit.signature.resize_hint": "Arraste os cantos para redimensionar. Clique fora ou prima Enter para aplicar.",
        "viewer.sig_placed": "✔ Assinatura adicionada (Ctrl+Z para anular, Ctrl+S para guardar)",
        "edit.mode.highlight": "Realçar Texto",
        "edit.mode.highlight_rect": "Realçar Retângulo",
        "edit.hint.highlight": "Arraste sobre o texto ou clique numa palavra para realçar.",
        "edit.hint.highlight_rect": "Arraste para desenhar uma caixa retangular de realce.",
    },
    "es": {
        "edit.paste_image": "Pegar imagen",
        "edit.paste_image.btn": "Pegar imagen del portapapeles (Ctrl+V)",
        "edit.paste_image.none": "No hay ninguna imagen en el portapapeles. Copia una imagen o haz una captura primero.",
        "edit.paste_image.no_pdf": "Abre primero un PDF.",
        "edit.paste_image.failed": "No se pudo leer la imagen del portapapeles.",
        "edit.paste_image.done": "{n} imagen(es) pegada(s): arrastra para mover, arrastra las esquinas para cambiar el tamaño.",
        "edit.paste_image.hint": "Consejo: pulsa Ctrl+V para pegar una imagen del portapapeles en la página.",
        "viewer.add_signature": "Añadir Firma",
        "edit.signature.saved_tab": "Mis Firmas",
        "edit.signature.new_tab": "Crear / Importar",
        "edit.signature.no_saved": "Aún no hay firmas guardadas. ¡Cree o importe una!",
        "edit.signature.delete_confirm": "¿Eliminar esta firma guardada?",
        "edit.signature.filter": "Firmas (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "Nombre de la firma (opcional):",
        "edit.signature.place_hint": "Clic izquierdo para colocar. Clic derecho para cancelar.",
        "edit.signature.resize_hint": "Arrastre para redimensionar. Clic fuera o Enter para aplicar.",
        "viewer.sig_placed": "✔ Firma añadida (Ctrl+Z para deshacer, Ctrl+S para guardar)",
        "edit.mode.highlight": "Resaltar Texto",
        "edit.mode.highlight_rect": "Resaltar Rectángulo",
        "edit.hint.highlight": "Arrastre sobre el texto o haga clic para resaltarlo.",
        "edit.hint.highlight_rect": "Arrastre para dibujar un cuadro rectangular de resaltado.",
    },
    "fr": {
        "edit.paste_image": "Coller l'image",
        "edit.paste_image.btn": "Coller l'image du presse-papiers (Ctrl+V)",
        "edit.paste_image.none": "Aucune image dans le presse-papiers. Copiez une image ou faites une capture d'écran d'abord.",
        "edit.paste_image.no_pdf": "Ouvrez d'abord un PDF.",
        "edit.paste_image.failed": "Impossible de lire l'image du presse-papiers.",
        "edit.paste_image.done": "{n} image(s) collée(s) - faites glisser pour déplacer, tirez sur les coins pour redimensionner.",
        "edit.paste_image.hint": "Astuce : appuyez sur Ctrl+V pour coller une image du presse-papiers sur la page.",
        "viewer.add_signature": "Ajouter une signature",
        "edit.signature.saved_tab": "Mes signatures",
        "edit.signature.new_tab": "Créer / Importer",
        "edit.signature.no_saved": "Aucune signature enregistrée. Créez ou importez-en une !",
        "edit.signature.delete_confirm": "Supprimer cette signature ?",
        "edit.signature.filter": "Signatures (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "Nom de la signature (facultatif) :",
        "edit.signature.place_hint": "Clic gauche pour placer. Clic droit pour annuler.",
        "edit.signature.resize_hint": "Glissez les poignées pour redimensionner. Cliquez dehors ou Entrée pour appliquer.",
        "viewer.sig_placed": "✔ Signature ajoutée (Ctrl+Z pour annuler, Ctrl+S pour enregistrer)",
        "edit.mode.highlight": "Surligner Texte",
        "edit.mode.highlight_rect": "Surligner Rectangle",
        "edit.hint.highlight": "Glissez sur le texte ou cliquez sur un mot pour le surligner.",
        "edit.hint.highlight_rect": "Glissez sur une zone pour dessiner un rectangle de surlignage.",
    },
    "de": {
        "edit.paste_image": "Bild einfügen",
        "edit.paste_image.btn": "Bild aus der Zwischenablage einfügen (Strg+V)",
        "edit.paste_image.none": "Kein Bild in der Zwischenablage. Kopieren Sie zuerst ein Bild oder erstellen Sie einen Screenshot.",
        "edit.paste_image.no_pdf": "Öffnen Sie zuerst ein PDF.",
        "edit.paste_image.failed": "Das Bild aus der Zwischenablage konnte nicht gelesen werden.",
        "edit.paste_image.done": "{n} Bild(er) eingefügt - zum Verschieben ziehen, an den Ecken zur Größenänderung ziehen.",
        "edit.paste_image.hint": "Tipp: Mit Strg+V ein Bild aus der Zwischenablage auf die Seite einfügen.",
        "viewer.add_signature": "Signatur hinzufügen",
        "edit.signature.saved_tab": "Meine Signaturen",
        "edit.signature.new_tab": "Erstellen / Importieren",
        "edit.signature.no_saved": "Noch keine Signaturen gespeichert. Erstellen oder importieren Sie eine!",
        "edit.signature.delete_confirm": "Diese gespeicherte Signatur löschen?",
        "edit.signature.filter": "Signaturen (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "Signaturname (optional):",
        "edit.signature.place_hint": "Linksklick zum Platzieren. Rechtsklick zum Abbrechen.",
        "edit.signature.resize_hint": "Griffe ziehen zum Skalieren. Außerhalb klicken oder Enter zum Anwenden.",
        "viewer.sig_placed": "✔ Signatur hinzugefügt (Strg+Z zum Rückgängigmachen, Strg+S zum Speichern)",
        "edit.mode.highlight": "Text hervorheben",
        "edit.mode.highlight_rect": "Rechteck hervorheben",
        "edit.hint.highlight": "Über Text ziehen oder Wort anklicken zum Hervorheben.",
        "edit.hint.highlight_rect": "Über einen Bereich ziehen, um ein Markierungsrechteck zu zeichnen.",
    },
    "zh": {
        "edit.paste_image": "粘贴图片",
        "edit.paste_image.btn": "从剪贴板粘贴图片 (Ctrl+V)",
        "edit.paste_image.none": "剪贴板中没有图片。请先复制图片或截图。",
        "edit.paste_image.no_pdf": "请先打开 PDF。",
        "edit.paste_image.failed": "无法读取剪贴板中的图片。",
        "edit.paste_image.done": "已粘贴 {n} 张图片 - 拖动可移动，拖动角点可调整大小。",
        "edit.paste_image.hint": "提示：按 Ctrl+V 可将剪贴板中的图片粘贴到页面上。",
        "viewer.add_signature": "添加签名",
        "edit.signature.saved_tab": "我的签名",
        "edit.signature.new_tab": "创建 / 导入",
        "edit.signature.no_saved": "尚无保存的签名。请创建或导入一个！",
        "edit.signature.delete_confirm": "确定删除此保存的签名吗？",
        "edit.signature.filter": "签名 (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "签名名称（可选）：",
        "edit.signature.place_hint": "左键点击页面放置签名，右键取消。",
        "edit.signature.resize_hint": "拖动手柄调整大小，点击空白处或回车确认。",
        "viewer.sig_placed": "✔ 已添加签名（Ctrl+Z 撤销，Ctrl+S 保存）",
        "edit.mode.highlight": "高亮文本",
        "edit.mode.highlight_rect": "矩形高亮",
        "edit.hint.highlight": "拖动选择文本或点击单词以高亮显示（按行对齐）。",
        "edit.hint.highlight_rect": "在任意区域拖动以绘制矩形高亮框。",
    },
    "it": {
        "edit.paste_image": "Incolla immagine",
        "edit.paste_image.btn": "Incolla immagine dagli appunti (Ctrl+V)",
        "edit.paste_image.none": "Nessuna immagine negli appunti. Copia prima un'immagine o fai uno screenshot.",
        "edit.paste_image.no_pdf": "Apri prima un PDF.",
        "edit.paste_image.failed": "Impossibile leggere l'immagine dagli appunti.",
        "edit.paste_image.done": "{n} immagine/i incollata/e - trascina per spostare, trascina gli angoli per ridimensionare.",
        "edit.paste_image.hint": "Suggerimento: premi Ctrl+V per incollare sulla pagina un'immagine dagli appunti.",
        "viewer.add_signature": "Aggiungi firma",
        "edit.signature.saved_tab": "Le mie firme",
        "edit.signature.new_tab": "Crea / Importa",
        "edit.signature.no_saved": "Nessuna firma salvata. Creane o importane una!",
        "edit.signature.delete_confirm": "Eliminare questa firma salvata?",
        "edit.signature.filter": "Firme (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "Nome della firma (facoltativo):",
        "edit.signature.place_hint": "Clic sinistro per posizionare. Clic destro per annullare.",
        "edit.signature.resize_hint": "Trascina per ridimensionare. Clic fuori o Invio per applicare.",
        "viewer.sig_placed": "✔ Firma aggiunta (Ctrl+Z per annullare, Ctrl+S per salvare)",
        "edit.mode.highlight": "Evidenzia Testo",
        "edit.mode.highlight_rect": "Evidenzia Rettangolo",
        "edit.hint.highlight": "Trascina sul testo o clicca su una parola per evidenziare.",
        "edit.hint.highlight_rect": "Trascina su un'area per disegnare un rettangolo di evidenziazione.",
    },
    "nl": {
        "edit.paste_image": "Afbeelding plakken",
        "edit.paste_image.btn": "Afbeelding van klembord plakken (Ctrl+V)",
        "edit.paste_image.none": "Geen afbeelding op het klembord. Kopieer eerst een afbeelding of maak een schermafbeelding.",
        "edit.paste_image.no_pdf": "Open eerst een PDF.",
        "edit.paste_image.failed": "De afbeelding op het klembord kon niet worden gelezen.",
        "edit.paste_image.done": "{n} afbeelding(en) geplakt - sleep om te verplaatsen, sleep de hoeken om het formaat te wijzigen.",
        "edit.paste_image.hint": "Tip: druk op Ctrl+V om een afbeelding van het klembord op de pagina te plakken.",
        "viewer.add_signature": "Handtekening toevoegen",
        "edit.signature.saved_tab": "Mijn handtekeningen",
        "edit.signature.new_tab": "Maken / Importeren",
        "edit.signature.no_saved": "Nog geen opgeslagen handtekeningen. Maak of importeer er een!",
        "edit.signature.delete_confirm": "Deze opgeslagen handtekening verwijderen?",
        "edit.signature.filter": "Handtekeningen (*.png *.svg *.jpg *.jpeg *.webp)",
        "edit.signature.name_prompt": "Naam van handtekening (optioneel):",
        "edit.signature.place_hint": "Linksklik om te plaatsen. Rechtsklik om te annuleren.",
        "edit.signature.resize_hint": "Versleep handgrepen om te vergroten/verkleinen. Klik buiten of druk op Enter.",
        "viewer.sig_placed": "✔ Handtekening toegevoegd (Ctrl+Z om ongedaan te maken, Ctrl+S om op te slaan)",
        "edit.mode.highlight": "Tekst markeren",
        "edit.mode.highlight_rect": "Rechthoek markeren",
        "edit.hint.highlight": "Sleep over tekst of klik op een woord om te markeren.",
        "edit.hint.highlight_rect": "Sleep over een gebied om een markeerrechthoek te tekenen.",
    },
}


def _load_translations():
    global _TRANSLATIONS
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "app", "translations.json")
    if not os.path.isfile(path):
        path = os.path.join(os.path.dirname(__file__), "translations.json")
    with open(path, "r", encoding="utf-8") as f:
        _TRANSLATIONS = json.load(f)

    for lang_code, dict_vals in _SIG_I18N.items():
        if lang_code in _TRANSLATIONS:
            _TRANSLATIONS[lang_code].update(dict_vals)
        elif "en" in _TRANSLATIONS:
            _TRANSLATIONS.setdefault(lang_code, {}).update(dict_vals)


def _detect_system_language() -> str:
    loc = ""
    try:
        if sys.platform == "win32":
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            _WIN_LANG = {
                0x0816: "pt", 0x0416: "pt",
                0x0C0A: "es", 0x040A: "es", 0x080A: "es",
                0x040C: "fr", 0x080C: "fr", 0x0C0C: "fr",
                0x0407: "de", 0x0807: "de", 0x0C07: "de",
                0x0804: "zh", 0x0404: "zh", 0x1004: "zh",
                0x0410: "it", 0x0810: "it",
                0x0413: "nl", 0x0813: "nl",
            }
            primary = lang_id & 0x03FF
            _WIN_PRIMARY = {
                0x16: "pt", 0x0A: "es", 0x0C: "fr", 0x07: "de",
                0x04: "zh", 0x10: "it", 0x13: "nl",
            }
            lang = _WIN_LANG.get(lang_id) or _WIN_PRIMARY.get(primary)
            if lang:
                return lang
        try:
            loc = locale.getlocale()[0] or ""
        except Exception:
            loc = ""
    except Exception:
        pass
    for code in ("pt", "es", "fr", "de", "zh", "it", "nl"):
        if loc.startswith(code):
            return code
    return "en"


def _load_config_language() -> str:
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            return cfg.get("language", "")
    except Exception:
        return ""


def _atomic_write_config(cfg: dict):
    """Write config atomically: write to temp file, then rename."""
    import tempfile
    dir_name = os.path.dirname(_CONFIG_PATH)
    os.makedirs(dir_name, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=dir_name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        os.replace(tmp, _CONFIG_PATH)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _update_config(mutator: Callable[[dict], None]) -> None:
    with _CONFIG_LOCK:
        cfg: dict = {}
        corrupt = False
        try:
            with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except FileNotFoundError:
            cfg = {}
        except Exception:
            cfg = {}
            corrupt = True
        if not isinstance(cfg, dict):
            cfg = {}
            corrupt = True
        if corrupt:
            try:
                if os.path.isfile(_CONFIG_PATH) and os.path.getsize(_CONFIG_PATH) > 0:
                    from datetime import datetime
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    backup_path = _CONFIG_PATH + f".corrupt-{ts}.bak"
                    with contextlib.suppress(Exception):
                        shutil.copy2(_CONFIG_PATH, backup_path)
                        _log.warning("config.json appeared corrupt; saved backup to %s", backup_path)
            except OSError:
                pass
        mutator(cfg)
        _atomic_write_config(cfg)


def _save_config_language(lang: str):
    _update_config(lambda cfg: cfg.__setitem__("language", lang))


def get_highlight_opacity() -> float:
    """Return the persisted highlight opacity in [0.05, 1.0], defaulting to 0.45."""
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            val = json.load(f).get("highlight_opacity", 0.45)
        return max(0.05, min(1.0, float(val)))
    except Exception:
        return 0.45


def set_highlight_opacity(opacity: float) -> None:
    """Persist the highlight opacity preference in [0.05, 1.0] across restarts."""
    clamped = round(max(0.05, min(1.0, float(opacity))), 4)
    with contextlib.suppress(Exception):
        _update_config(lambda cfg: cfg.__setitem__("highlight_opacity", clamped))


def init():
    """Initialize i18n: load translations and set language."""
    global _LANG
    _load_translations()
    saved = _load_config_language()
    if saved and saved in _TRANSLATIONS:
        _LANG = saved
    else:
        _LANG = _detect_system_language()


def set_language(lang: str):
    global _LANG
    _LANG = lang
    _save_config_language(lang)


def get_language() -> str:
    return _LANG


def available_languages() -> list[str]:
    return list(_TRANSLATIONS.keys())


def t(key: str, **kwargs) -> str:
    """Get translated string by key. Supports format kwargs and an optional ``default=`` fallback
    (used instead of showing the raw key when no translation exists)."""
    default = kwargs.pop("default", None)
    val = _TRANSLATIONS.get(_LANG, {}).get(key)
    if val is None:
        val = _TRANSLATIONS.get("en", {}).get(key)
    if val is None:
        val = default if default is not None else key
    if kwargs:
        try:
            return val.format(**kwargs)
        except Exception:
            return val
    return val


_RECENT_FILES_MIN = 1
_RECENT_FILES_MAX = 200
_DEFAULT_MAX_RECENT = 100
_MAX_RECENT = _DEFAULT_MAX_RECENT


def _get_max_recent() -> int:
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return _DEFAULT_MAX_RECENT
    val = cfg.get("max_recent_files", _DEFAULT_MAX_RECENT)
    try:
        n = int(val)
    except (TypeError, ValueError):
        return _DEFAULT_MAX_RECENT
    return max(_RECENT_FILES_MIN, min(_RECENT_FILES_MAX, n))


def get_recent_files() -> list[str]:
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            recents = cfg.get("recent_files", [])
    except Exception:
        return []
    if not isinstance(recents, list):
        return []
    valid: list[str] = []
    seen: set[str] = set()
    changed = False
    for p in recents:
        if not isinstance(p, str):
            changed = True
            continue
        np = os.path.normpath(os.path.abspath(p))
        nc = os.path.normcase(np)
        if nc in seen:
            changed = True
            continue
        if os.path.lexists(np) and not os.path.isdir(np):
            seen.add(nc)
            valid.append(np)
            if np != p:
                changed = True
        else:
            changed = True
    if changed:
        try:
            _update_config(lambda c: c.__setitem__("recent_files", valid))
        except Exception:
            pass
    return valid


def add_recent_file(path: str):
    if not path or not isinstance(path, str):
        return
    path = os.path.normpath(os.path.abspath(path))
    if os.path.isdir(path):
        return

    def _mutate(cfg: dict) -> None:
        recents = cfg.get("recent_files", [])
        if not isinstance(recents, list):
            recents = []
        norm_target = os.path.normcase(path)
        cleaned: list[str] = [path]
        seen: set[str] = {norm_target}
        for p in recents:
            if not isinstance(p, str):
                continue
            np = os.path.normpath(os.path.abspath(p))
            nc = os.path.normcase(np)
            if nc not in seen:
                seen.add(nc)
                cleaned.append(np)
        cfg["recent_files"] = cleaned[:_get_max_recent()]

    _update_config(_mutate)


# ── Multiple Signatures Management ───────────────────────────────────────────

def get_signatures_dir() -> str:
    """Directory where saved signatures (PNG/SVG) are stored."""
    if sys.platform in ("win32", "darwin"):
        d = os.path.join(os.path.expanduser("~"), ".MrCoopersPDF_signatures")
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
            os.path.expanduser("~"), ".config"
        )
        d = os.path.join(xdg, "MrCoopersPDF", "signatures")
    os.makedirs(d, exist_ok=True)
    return d


def get_saved_signatures() -> list[dict]:
    """Return all saved signatures as a list of dicts: [{'id': ..., 'name': ..., 'path': ..., 'type': ...}]."""
    sig_dir = get_signatures_dir()
    if os.path.isfile(_SIGNATURE_PATH):
        legacy_dest = os.path.join(sig_dir, "default_signature.png")
        if not os.path.exists(legacy_dest):
            with contextlib.suppress(Exception):
                shutil.copy2(_SIGNATURE_PATH, legacy_dest)

    signatures = []
    valid_exts = {".png", ".svg", ".webp", ".jpg", ".jpeg"}
    try:
        filenames = sorted(os.listdir(sig_dir))
    except OSError:
        filenames = []

    for fn in filenames:
        ext = os.path.splitext(fn)[1].lower()
        if ext in valid_exts:
            fp = os.path.join(sig_dir, fn)
            if os.path.isfile(fp):
                name_clean = os.path.splitext(fn)[0].replace("_", " ").title()
                try:
                    mtime = os.path.getmtime(fp)
                except OSError:
                    mtime = 0
                signatures.append({
                    "id": fn,
                    "name": name_clean,
                    "path": fp,
                    "type": ext.lstrip(".").upper(),
                    "mtime": mtime,
                })
    signatures.sort(key=lambda s: s.get("mtime", 0), reverse=True)
    return signatures


def save_new_signature(src_path: str, display_name: str = "") -> str:
    """Save an image or SVG file into the persistent signatures repository."""
    sig_dir = get_signatures_dir()
    ext = os.path.splitext(src_path)[1].lower()
    if not ext:
        ext = ".png"
    import time
    ts = int(time.time() * 1000)
    clean_name = "".join(c for c in (display_name or "signature") if c.isalnum() or c in ("-", "_")).strip()
    if not clean_name:
        clean_name = "signature"
    dest = os.path.join(sig_dir, f"{clean_name}_{ts}{ext}")
    shutil.copy2(src_path, dest)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    with contextlib.suppress(Exception):
        shutil.copy2(src_path, _SIGNATURE_PATH)
    return dest


def delete_saved_signature(path: str) -> bool:
    """Delete a saved signature file from the persistent signatures repository."""
    try:
        if os.path.isfile(path):
            os.remove(path)
            return True
    except OSError:
        pass
    return False


def get_saved_signature() -> str | None:
    """Return path to the most recent saved signature image, or None."""
    sigs = get_saved_signatures()
    if sigs:
        return sigs[0]["path"]
    if os.path.isfile(_SIGNATURE_PATH):
        return _SIGNATURE_PATH
    return None


def save_signature(img_path: str):
    """Backwards-compatibility wrapper for saving signature."""
    save_new_signature(img_path)


def clear_saved_signature():
    """Remove legacy saved signature."""
    try:
        os.remove(_SIGNATURE_PATH)
    except OSError:
        pass


init()


