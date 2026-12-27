#!/usr/bin/env python3
"""キーマップのソースから、レイヤーごとの ASCII 図を docs/keymaps/ に生成する。

使い方:
    python3 tools/gen_keymaps.py            図を生成し、不要になった図を消す
    python3 tools/gen_keymaps.py --check    何も書き込まず、図が最新かどうかを調べる

出力先は docs/keymaps/<キーボード>/<番号>-<レイヤー名>.txt。dotfiles の kbd コマンドが
このパスと、1 行目の見出しの形に依存している。

図の読み方:
    上段      キー。OS が JIS 配列の設定のときに入力される文字を表示する
    下段      同時に押される修飾 (C- S- A- W-)、またはホールド時の動作 (Alt、L1 など)
    L1        押しているあいだレイヤー 1 になる。下段が To なら、押すとレイヤー 1 に移り、離しても戻らない
    MsUp など マウスカーソルの移動。Clk1 は左クリック、Clk2 は右クリック、WhUp と WhDn はホイール
    ___  xx   透過 (KC_TRNS) と無効 (KC_NO)
    Yen       円記号。KC_RO の \\ と区別するため、文字ではなく名前で表示する

キーボードを追加する手順:
    1. KEYBOARDS に、名前、入力のパス、形式、物理配列、レイヤー名を足す。
       形式は keymap_c、bmp_json、via_json のどれか。ほかの形式なら読み取り関数を書き、
       PARSERS に足す。
    2. keymap_c と bmp_json では、QMK の keyboard.json (または info.json) にある LAYOUT の
       座標を写して物理配列を書く。キーは LAYOUT の引数の順に並べる。via_json では、
       VIA の定義ファイルのパスを書く。
    3. 独自キーコードがあれば対応表を書き、custom に渡す。VIA のマクロは VIA_MACROS に足す。
    4. python3 tools/gen_keymaps.py を実行する。未知のキーコードがあればエラーになるので、
       BASIC_LABELS、JIS_CHARS、ALIASES のどれかに足す。
    5. 生成された図を入力ファイルと見比べ、図もコミットする。
"""

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = "docs/keymaps"
GENERATE_COMMAND = "python3 tools/gen_keymaps.py"

UNIT_COLS = 5
ROW_LINES = 3
LABEL_WIDTH = 4
MAX_WIDTH = 80
UNUSED_LAYER = "unused"


class KeymapError(Exception):
    pass


# ---------------------------------------------------------------------------
# 物理配列
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Key:
    # 行番号 -> (左端, 右端)。単位は u。複数の行にまたがるキーは要素が 2 つ以上になる
    spans: dict
    # 図の上で左に寄せる桁数
    shift: int = 0


def keys_in_row(row, x, widths, shift=0):
    keys = []
    for width in widths:
        keys.append(Key({row: (x, x + width)}, shift))
        x += width
    return keys


# 出典: qmk_firmware 0.31.1 (08e5fcfdf44c73fbbc8887b100fccd00006aa02e)
#       keyboards/crkbd/info.json の LAYOUT_split_3x6_3
# 縦ずれ (y の小数部) と、親指の 1.5u キーの高さは省略している。
CRKBD_LAYOUT = [
    *keys_in_row(0, 0, [1] * 6), *keys_in_row(0, 9, [1] * 6),
    *keys_in_row(1, 0, [1] * 6), *keys_in_row(1, 9, [1] * 6),
    *keys_in_row(2, 0, [1] * 6), *keys_in_row(2, 9, [1] * 6),
    *keys_in_row(3, 4, [1] * 3), *keys_in_row(3, 8, [1] * 3),
]

# 出典: qmk_firmware 0.31.1 (08e5fcfdf44c73fbbc8887b100fccd00006aa02e)
#       keyboards/salicylic_acid3/7skb/rev1/keyboard.json の LAYOUT
# そのまま描くと 81 桁になるので、右手側を 1 桁だけ左に寄せる。
SEVEN_SKB_LAYOUT = [
    *keys_in_row(0, 0, [1] * 6), *keys_in_row(0, 7, [1] * 9, shift=1),
    *keys_in_row(1, 0, [1.5] + [1] * 5), *keys_in_row(1, 7.5, [1] * 7 + [1.5], shift=1),
    *keys_in_row(2, 0, [1.75] + [1] * 5), *keys_in_row(2, 7.75, [1] * 6 + [2.25], shift=1),
    *keys_in_row(3, 0, [2.25] + [1] * 5), *keys_in_row(3, 8.25, [1] * 5 + [1.75, 1], shift=1),
    *keys_in_row(4, 1.5, [1, 1.5, 1.5, 1.25]), *keys_in_row(4, 7.75, [1.25, 2, 1.5, 1], shift=1),
]


# ---------------------------------------------------------------------------
# 独自キーコード: 名前 -> (上段, 下段)
# ---------------------------------------------------------------------------

# users/r_okm/r_okm.c の動作を手で写した表。
# 注意: r_okm.c の動作だけを変えても、このスクリプトは検出できず、--check も成功する。
#       r_okm.c を変えたら、この表も直して図を生成し直すこと。
R_OKM_KEYCODES = {
    "ARROW_1": ("->", ""),
    "ARROW_2": ("=>", ""),
    "Z_TAB": ("Tab", "A-"),
    "Z_UP": ("Up", ""),
    "Z_DOWN": ("Down", ""),
    "Z_LEFT": ("Left", ""),
    "Z_RIGHT": ("Rght", ""),
    "X_ONE": ("1", "W-"),
    "X_TWO": ("2", "W-"),
    "X_THREE": ("3", "W-"),
    "X_FOUR": ("4", "W-"),
    "X_FIVE": ("5", "W-"),
    "X_SIX": ("6", "W-"),
    "X_SEVEN": ("7", "W-"),
    "ESC_MHEN": ("Esc+", "Mhen"),
}

BMP_KEYCODES = {
    "AD_WO_L": ("Adv", "new"),  # ホワイトリストなしのアドバタイズ
    "ADV_ID1": ("Adv", "ID1"),
    "ADV_ID2": ("Adv", "ID2"),
    "ENT_WEB": ("Web", "cfg"),
    "SEL_BLE": ("BLE", ""),
    "SEL_USB": ("USB", ""),
    "ENT_SLP": ("Slp", ""),
    "BATT_LV": ("Batt", "lv"),
    # QMK の LCS_T(kc) とは別物で、BMP 側に登録した Ctrl+Shift+T のマクロ
    "LCS_T": ("T", "C-S-"),
}

# キーは VIA のマクロの中身。番号をキーにすると、中身だけが変わったときに検出できない。
VIA_MACROS = {
    "{KC_ESC}{KC_MHEN}": ("Esc+", "Mhen"),
    "{KC_MINS}>": ("->", ""),
}


# ---------------------------------------------------------------------------
# 対象キーボード
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Keyboard:
    name: str
    source: str
    format: str
    # Key のリスト。via_json では VIA の定義ファイルのパス
    layout: object
    # 添字がレイヤー番号になる
    layers: tuple
    # ソースに書かれているはずの LAYOUT 名
    layout_name: str = ""
    custom: dict = field(default_factory=dict)


KEYBOARDS = [
    Keyboard(
        name="crkbd",
        source="keyboards/crkbd/keymaps/r_okm/keymap.c",
        format="keymap_c",
        layout=CRKBD_LAYOUT,
        layout_name="LAYOUT_split_3x6_3",
        layers=("qwerty", "fn", "number", "device", "starrail"),
        custom=R_OKM_KEYCODES,
    ),
    Keyboard(
        name="crkbd-bmp",
        source="keyboards/crkbd/keymaps/r_okm/bmp.conf.d/KEYMAP.JSN",
        format="bmp_json",
        layout=CRKBD_LAYOUT,
        layout_name="LAYOUT_split_3x6_3",
        layers=("qwerty", "fn", "number", "device"),
        custom={**R_OKM_KEYCODES, **BMP_KEYCODES},
    ),
    Keyboard(
        name="7skb",
        source="keyboards/salicylic_acid3/7skb/keymaps/r_okm/keymap.c",
        format="keymap_c",
        layout=SEVEN_SKB_LAYOUT,
        layout_name="LAYOUT",
        layers=("qwerty", "fn", "number", "device"),
        custom=R_OKM_KEYCODES,
    ),
    Keyboard(
        name="j67g",
        source="via/j67g/j67g.layout.json",
        format="via_json",
        layout="via/j67g/definition.json",
        layers=("qwerty", "fn", "number", UNUSED_LAYER),
    ),
]


# ---------------------------------------------------------------------------
# キーコードの表
# ---------------------------------------------------------------------------

BASIC_LABELS = {
    "KC_ESC": "Esc", "KC_TAB": "Tab", "KC_ENT": "Ent", "KC_SPC": "Spc", "KC_BSPC": "BS", "KC_DEL": "Del",
    "KC_INS": "Ins", "KC_HOME": "Home", "KC_END": "End", "KC_PGUP": "PgUp", "KC_PGDN": "PgDn",
    "KC_LEFT": "Left", "KC_DOWN": "Down", "KC_UP": "Up", "KC_RGHT": "Rght",
    "KC_LCTL": "Ctrl", "KC_LSFT": "Shft", "KC_LALT": "Alt", "KC_LGUI": "Win",
    "KC_RCTL": "RCtl", "KC_RSFT": "RSft", "KC_RALT": "RAlt", "KC_RGUI": "RWin",
    "KC_APP": "App", "KC_CAPS": "Caps", "KC_PSCR": "PScr",
    "KC_GRV": "ZkHk", "KC_INT2": "Kana", "KC_INT4": "Henk", "KC_INT5": "Mhen",
    "QK_BOOT": "Boot",
    "MS_UP": "MsUp", "MS_DOWN": "MsDn", "MS_LEFT": "MsLt", "MS_RGHT": "MsRt", "MS_BTN1": "Clk1", "MS_BTN2": "Clk2",
    "MS_WHLU": "WhUp", "MS_WHLD": "WhDn",
    **{f"KC_{c}": c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    **{f"KC_F{n}": f"F{n}" for n in range(1, 25)},
}

# JIS 配列の OS で入力される文字: 基本キーコード -> (無シフト, シフト)
JIS_CHARS = {
    "KC_1": ("1", "!"), "KC_2": ("2", '"'), "KC_3": ("3", "#"), "KC_4": ("4", "$"), "KC_5": ("5", "%"),
    "KC_6": ("6", "&"), "KC_7": ("7", "'"), "KC_8": ("8", "("), "KC_9": ("9", ")"), "KC_0": ("0", None),
    "KC_MINS": ("-", "="), "KC_EQL": ("^", "~"), "KC_INT3": ("Yen", "|"),
    "KC_LBRC": ("@", "`"), "KC_RBRC": ("[", "{"),
    "KC_SCLN": (";", "+"), "KC_QUOT": (":", "*"), "KC_NUHS": ("]", "}"),
    "KC_COMM": (",", "<"), "KC_DOT": (".", ">"), "KC_SLSH": ("/", "?"), "KC_INT1": ("\\", "_"),
}

ALIASES = {
    "_______": "KC_TRNS", "XXXXXXX": "KC_NO",
    "KC_RIGHT": "KC_RGHT", "KC_BSLS": "KC_NUHS",
    "KC_RO": "KC_INT1", "KC_KANA": "KC_INT2", "KC_JYEN": "KC_INT3", "KC_HENK": "KC_INT4", "KC_MHEN": "KC_INT5",
    "RESET": "QK_BOOT",
    # 出典: qmk_firmware 0.31.1 の quantum/keymap_extras/keymap_japanese.h
    **{f"JP_{c}": f"KC_{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
    "JP_ZKHK": "KC_GRV", "JP_MINS": "KC_MINS", "JP_CIRC": "KC_EQL", "JP_YEN": "KC_INT3",
    "JP_AT": "KC_LBRC", "JP_LBRC": "KC_RBRC", "JP_EISU": "KC_CAPS",
    "JP_SCLN": "KC_SCLN", "JP_COLN": "KC_QUOT", "JP_RBRC": "KC_NUHS",
    "JP_COMM": "KC_COMM", "JP_DOT": "KC_DOT", "JP_SLSH": "KC_SLSH", "JP_BSLS": "KC_INT1",
    "JP_MHEN": "KC_INT5", "JP_HENK": "KC_INT4", "JP_KANA": "KC_INT2",
    "JP_EXLM": "S(KC_1)", "JP_DQUO": "S(KC_2)", "JP_HASH": "S(KC_3)", "JP_DLR": "S(KC_4)", "JP_PERC": "S(KC_5)",
    "JP_AMPR": "S(KC_6)", "JP_QUOT": "S(KC_7)", "JP_LPRN": "S(KC_8)", "JP_RPRN": "S(KC_9)",
    "JP_EQL": "S(KC_MINS)", "JP_TILD": "S(KC_EQL)", "JP_PIPE": "S(KC_INT3)",
    "JP_GRV": "S(KC_LBRC)", "JP_LCBR": "S(KC_RBRC)",
    "JP_PLUS": "S(KC_SCLN)", "JP_ASTR": "S(KC_QUOT)", "JP_RCBR": "S(KC_NUHS)",
    "JP_LABK": "S(KC_COMM)", "JP_RABK": "S(KC_DOT)", "JP_QUES": "S(KC_SLSH)", "JP_UNDS": "S(KC_INT1)",
}

MOD_FUNCTIONS = {
    "C": "C", "LCTL": "C", "S": "S", "LSFT": "S", "A": "A", "LALT": "A", "G": "W", "LGUI": "W",
    "LCS": "CS", "LCA": "CA", "LSA": "SA", "LCAG": "CAW", "SGUI": "SW",
}

# ホールド時の動作は、同時押しの修飾 (A- など) と区別できるようにキー名で表示する
HOLD_MODS = {"LCTL", "LSFT", "LALT", "LGUI", "RCTL", "RSFT", "RALT", "RGUI"}


# ---------------------------------------------------------------------------
# キーコード -> ラベル
# ---------------------------------------------------------------------------


def split_top_level(text):
    """括弧の深さ 0 にあるカンマで区切る。"""
    parts, depth, start = [], 0, 0
    for i, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth < 0:
                raise KeymapError(f"括弧の対応が取れない: {text.strip()[:60]}")
        elif char == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    if depth:
        raise KeymapError(f"括弧の対応が取れない: {text.strip()[:60]}")
    parts.append(text[start:].strip())
    return parts


class Labeler:
    """1 つのキーマップのキーコードを (上段, 下段) に直す。"""

    def __init__(self, custom, layer_count, layer_numbers=None, macros=None):
        self.custom = custom
        self.layer_count = layer_count
        self.layer_numbers = layer_numbers or {}
        self.macros = macros

    def label(self, keycode):
        label = self._label(keycode)
        for text in label:
            if len(text) > LABEL_WIDTH or not (text.isascii() and text.isprintable()):
                raise KeymapError(f"{keycode}: ラベル {text!r} が ASCII {LABEL_WIDTH} 文字に収まらない")
        return label

    def _label(self, keycode):
        if keycode in self.custom:
            return self.custom[keycode]
        name, args = self._parse_call(keycode)
        if name == "MO" and len(args) == 1:
            return self._layer(args[0]), ""
        if name == "TO" and len(args) == 1:
            return self._layer(args[0]), "To"
        if name == "LT" and len(args) == 2:
            return self._basic_label(args[1]), self._layer(args[0])
        if name == "MT" and len(args) == 2:
            return self._basic_label(args[1]), self._hold_mod(args[0].removeprefix("MOD_"), keycode)
        if name.endswith("_T") and name[:-2] in HOLD_MODS and len(args) == 1:
            return self._basic_label(args[0]), self._hold_mod(name[:-2], keycode)
        if name == "MACRO" and len(args) == 1 and self.macros is not None:
            return self._macro(args[0])

        base, mods = self._resolve(keycode)
        if base in ("KC_TRNS", "KC_NO"):
            if mods:
                raise KeymapError(f"{keycode}: 透過や無効のキーに修飾は付けられない")
            return ("___" if base == "KC_TRNS" else "xx"), ""
        if base in JIS_CHARS:
            plain, shifted = JIS_CHARS[base]
            if mods == {"S"} and shifted:
                return shifted, ""
            top = plain
        elif base in BASIC_LABELS:
            top = BASIC_LABELS[base]
        else:
            raise KeymapError(f"未知のキーコード: {keycode}")
        return top, "".join(f"{mod}-" for mod in "CSAW" if mod in mods)

    @staticmethod
    def _parse_call(keycode):
        match = re.fullmatch(r"(\w+)\s*(?:\((.*)\))?", keycode, re.DOTALL)
        if not match:
            raise KeymapError(f"キーコードとして読めない: {keycode!r}")
        name, args = match.groups()
        return name, [] if args is None else split_top_level(args)

    def _resolve(self, keycode):
        """別名と修飾をほどき、(基本キーコード, 修飾の集合) を返す。"""
        name, args = self._parse_call(keycode)
        if not args:
            if name in ALIASES:
                return self._resolve(ALIASES[name])
            return name, set()
        if name in MOD_FUNCTIONS and len(args) == 1:
            base, mods = self._resolve(args[0])
            return base, mods | set(MOD_FUNCTIONS[name])
        raise KeymapError(f"未知のキーコード: {keycode}")

    def _basic_label(self, keycode):
        """LT と MT のタップ側。QMK では修飾付きのキーを指定できない。"""
        base, mods = self._resolve(keycode)
        if mods or base in ("KC_TRNS", "KC_NO"):
            raise KeymapError(f"{keycode}: タップ側に指定できるのは基本キーコードだけ")
        return self._label(base)[0]

    def _hold_mod(self, mod, keycode):
        if mod not in HOLD_MODS:
            raise KeymapError(f"未知の修飾: {keycode}")
        return BASIC_LABELS[f"KC_{mod}"]

    def _layer(self, text):
        number = int(text) if text.isdecimal() else self.layer_numbers.get(text)
        if number is None or number >= self.layer_count:
            raise KeymapError(f"存在しないレイヤー: {text}")
        return f"L{number}"

    def _macro(self, text):
        if not text.isdecimal() or int(text) >= len(self.macros):
            raise KeymapError(f"存在しないマクロ: MACRO({text})")
        source = self.macros[int(text)]
        if source not in VIA_MACROS:
            raise KeymapError(f"MACRO({text}) = {source!r} の表示名がない。VIA_MACROS に足す")
        return VIA_MACROS[source]


# ---------------------------------------------------------------------------
# 入力の読み取り
# ---------------------------------------------------------------------------


@dataclass
class Keymap:
    keys: list
    # レイヤー番号順。各レイヤーは keys と同じ順のキーコード
    layers: list
    labeler: Labeler


def read_text(path):
    try:
        return (ROOT / path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise KeymapError(f"{path} を読めない: {error}") from error


def read_json(path):
    try:
        data = json.loads(read_text(path))
    except json.JSONDecodeError as error:
        raise KeymapError(f"{path} が JSON として正しくない: {error}") from error
    if not isinstance(data, dict):
        raise KeymapError(f"{path} の最上位がオブジェクトでない")
    return data


def check_layers(layers):
    if not isinstance(layers, list) or not all(
        isinstance(layer, list) and all(isinstance(keycode, str) for keycode in layer) for layer in layers
    ):
        raise KeymapError("layers が文字列の配列の配列でない")
    return layers


def strip_comments(text):
    pattern = re.compile(
        r'("(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')|//(?:\\\n|[^\n])*|/\*.*?\*/', re.DOTALL
    )
    return pattern.sub(lambda match: match.group(1) or " ", text)


def parse_enums(text):
    """enum の値を集める。レイヤーと無関係な enum で止まらないよう、読めない値は飛ばす。"""
    values = {}
    for block in re.findall(r"\benum\b[^{;()]*\{([^{}]*)\}", text):
        if "#" in block:
            continue
        value = -1
        for item in split_top_level(block):
            name, _, expression = (part.strip() for part in item.partition("="))
            if expression:
                value = int(expression) if expression.isdecimal() else None
            elif value is not None:
                value += 1
            if name and value is not None:
                values[name] = value
    return values


def parse_keymap_c(keyboard):
    text = strip_comments(read_text(keyboard.source))
    blocks = re.findall(r"\bkeymaps\s*(?:\[[^\]]*\]\s*)+=\s*\{([^{}]*)\}", text)
    if len(blocks) != 1:
        raise KeymapError(f"keymaps の定義を 1 つに決められない ({len(blocks)} 個)。中に波括弧があると読めない")
    block = blocks[0]
    directive = re.search(r"^[ \t]*#.*", block, re.MULTILINE)
    if directive:
        raise KeymapError(f"keymaps の中のプリプロセッサ命令には対応していない: {directive.group().strip()}")
    enums = parse_enums(text)

    found = {}
    entries = split_top_level(block)
    if not entries[-1]:
        entries.pop()
    for entry in entries:
        match = re.fullmatch(r"\[\s*(\w+)\s*\]\s*=\s*(\w+)\s*\((.*)\)", entry, re.DOTALL)
        if not match:
            raise KeymapError(f"レイヤーの定義を読めない: {entry[:60]!r}")
        layer, layout_name, body = match.groups()
        number = int(layer) if layer.isdecimal() else enums.get(layer)
        if number is None:
            raise KeymapError(f"レイヤー {layer} の番号を enum から決められない")
        if number in found:
            raise KeymapError(f"レイヤー {number} の定義が重複している")
        if layout_name != keyboard.layout_name:
            raise KeymapError(f"レイヤー {layer} の配列が {keyboard.layout_name} でない: {layout_name}")
        if not layer.isdecimal() and number < len(keyboard.layers):
            expected = keyboard.layers[number]
            if layer.strip("_").lower() != expected:
                raise KeymapError(f"レイヤー {number} の名前が KEYBOARDS と違う: {layer} と {expected}")
        found[number] = split_top_level(body)
    if sorted(found) != list(range(len(found))):
        raise KeymapError(f"レイヤー番号が連続していない: {sorted(found)}")

    layers = [found[number] for number in range(len(found))]
    return Keymap(keyboard.layout, layers, Labeler(keyboard.custom, len(layers), enums))


def parse_bmp_json(keyboard):
    data = read_json(keyboard.source)
    if data.get("layout") != keyboard.layout_name:
        raise KeymapError(f"配列が {keyboard.layout_name} でない: {data.get('layout')}")
    layers = check_layers(data.get("layers"))
    return Keymap(keyboard.layout, layers, Labeler(keyboard.custom, len(layers)))


def parse_via_definition(path):
    """VIA の定義から (行数, 列数, [((行, 列), Key), ...]) を返す。"""
    data = read_json(path)
    try:
        rows, cols = data["matrix"]["rows"], data["matrix"]["cols"]
        layout_rows = data["layouts"]["keymap"]
    except (KeyError, TypeError) as error:
        raise KeymapError(f"{path} に matrix か layouts.keymap がない") from error

    keys, seen = [], set()
    for y, layout_row in enumerate(layout_rows):
        x, props = 0, {}
        for item in layout_row:
            if isinstance(item, dict):
                unknown = set(item) - {"x", "w", "h", "x2", "y2", "w2", "h2"}
                if unknown:
                    raise KeymapError(f"{path}: 対応していない配列の指定: {sorted(unknown)}")
                props.update(item)
                continue
            match = re.fullmatch(r"(\d+),(\d+)", item)
            if not match:
                raise KeymapError(f"{path}: 「行,列」でないラベル: {item!r}")
            position = int(match[1]), int(match[2])
            if position[0] >= rows or position[1] >= cols or position in seen:
                raise KeymapError(f"{path}: 行列の範囲外か重複しているラベル: {item}")
            seen.add(position)

            x += props.get("x", 0)
            width, height = props.get("w", 1), props.get("h", 1)
            rects = [(x, y, width, height)]
            if props.keys() & {"x2", "y2", "w2", "h2"}:
                rects.append(
                    (x + props.get("x2", 0), y + props.get("y2", 0), props.get("w2", width), props.get("h2", height))
                )
            spans = {}
            for left, top, rect_width, rect_height in rects:
                if top != int(top) or rect_height != int(rect_height):
                    raise KeymapError(f"{path}: 行に収まらないキー: {item}")
                for row in range(int(top), int(top + rect_height)):
                    old = spans.get(row, (left, left + rect_width))
                    spans[row] = min(old[0], left), max(old[1], left + rect_width)
            keys.append((position, Key(spans)))
            x += width
            props = {}
    return rows, cols, keys


def parse_via_json(keyboard):
    rows, cols, positioned_keys = parse_via_definition(keyboard.layout)
    data = read_json(keyboard.source)
    macros = data.get("macros")
    if not isinstance(macros, list) or not all(isinstance(macro, str) for macro in macros):
        raise KeymapError("macros が文字列の配列でない")

    physical = [row * cols + col for (row, col), _ in positioned_keys]
    layers = []
    for number, layer in enumerate(check_layers(data.get("layers"))):
        if len(layer) != rows * cols:
            raise KeymapError(f"レイヤー {number} の要素数が {rows}x{cols} と一致しない: {len(layer)}")
        for index in sorted(set(range(rows * cols)) - set(physical)):
            if layer[index] != "KC_NO":
                position = f"{index // cols},{index % cols}"
                raise KeymapError(f"レイヤー {number}: 物理キーのない {position} が KC_NO でない: {layer[index]}")
        layers.append([layer[index] for index in physical])
    keys = [key for _, key in positioned_keys]
    return Keymap(keys, layers, Labeler(keyboard.custom, len(layers), macros=macros))


PARSERS = {
    "keymap_c": parse_keymap_c,
    "bmp_json": parse_bmp_json,
    "via_json": parse_via_json,
}


# ---------------------------------------------------------------------------
# 描画
# ---------------------------------------------------------------------------


def render(keys, labels):
    def column(x, key):
        return math.floor(x * UNIT_COLS + 0.5) - key.shift

    width = max(column(right, key) for key in keys for _, right in key.spans.values()) + 1
    height = (max(row for key in keys for row in key.spans) + 1) * ROW_LINES + 1
    canvas = [[" "] * width for _ in range(height)]

    def put(line, col, char):
        # 隣のキーの角を辺で上書きしない
        if canvas[line][col] != "+":
            canvas[line][col] = char

    for key in keys:
        for row, (x0, x1) in key.spans.items():
            top, left, right = row * ROW_LINES, column(x0, key), column(x1, key)
            for line in (top, top + ROW_LINES):
                for col in range(left + 1, right):
                    put(line, col, "-")
                canvas[line][left] = canvas[line][right] = "+"
            for line in range(top + 1, top + ROW_LINES):
                put(line, left, "|")
                put(line, right, "|")

    for key, label in zip(keys, labels):
        rows = sorted(key.spans)
        # 複数の行にまたがるキーは、行の境の線を消してつなげる
        for upper, lower in zip(rows, rows[1:]):
            line = lower * ROW_LINES
            (a0, a1), (b0, b1) = key.spans[upper], key.spans[lower]
            left, right = column(max(a0, b0), key), column(min(a1, b1), key)
            for col in range(left + 1, right):
                canvas[line][col] = " "
            if a0 == b0:
                canvas[line][left] = "|"
            if a1 == b1:
                canvas[line][right] = "|"
        top, left = rows[0] * ROW_LINES, column(key.spans[rows[0]][0], key)
        for offset, text in enumerate(label, start=1):
            for i, char in enumerate(text, start=1):
                canvas[top + offset][left + i] = char

    return ["".join(line).rstrip() for line in canvas]


def generate_keyboard(keyboard):
    """{出力先の相対パス: 内容} を返す。"""
    keymap = PARSERS[keyboard.format](keyboard)
    if len(keymap.layers) != len(keyboard.layers):
        raise KeymapError(f"レイヤー数が KEYBOARDS と違う: {len(keymap.layers)} と {len(keyboard.layers)}")

    labels = []
    for number, keycodes in enumerate(keymap.layers):
        if len(keycodes) != len(keymap.keys):
            raise KeymapError(f"レイヤー {number} のキー数が {len(keymap.keys)} でない: {len(keycodes)}")
        try:
            labels.append([keymap.labeler.label(keycode) for keycode in keycodes])
        except KeymapError as error:
            raise KeymapError(f"レイヤー {number}: {error}") from error

    files = {}
    for number, name in enumerate(keyboard.layers):
        lines = [f"{keyboard.name}  {number}:{name.upper()}"]
        if name == UNUSED_LAYER:
            if any(label != ("___", "") for label in labels[number]):
                raise KeymapError(f"レイヤー {number} は {UNUSED_LAYER} だが、透過でないキーがある")
            if any(f"L{number}" in label for layer_labels in labels for label in layer_labels):
                raise KeymapError(f"レイヤー {number} は {UNUSED_LAYER} だが、ほかのキーから参照されている")
            lines.append("All keys are transparent (KC_TRNS).")
        else:
            lines += render(keymap.keys, labels[number])
        for line in lines:
            if len(line) > MAX_WIDTH or not line.isascii():
                raise KeymapError(f"レイヤー {number}: {MAX_WIDTH} 桁の ASCII に収まらない行: {line}")
        files[f"{keyboard.name}/{number}-{name}.txt"] = "\n".join(lines) + "\n"
    return files


# ---------------------------------------------------------------------------
# 書き込みと検査
# ---------------------------------------------------------------------------


def check(expected, existing):
    problems = []
    for path, content in expected.items():
        if path not in existing:
            problems.append(f"不足: {OUTPUT_DIR}/{path}")
        elif (ROOT / OUTPUT_DIR / path).read_bytes() != content.encode("ascii"):
            problems.append(f"差分あり: {OUTPUT_DIR}/{path}")
    problems += [f"余分: {OUTPUT_DIR}/{path}" for path in sorted(existing - expected.keys())]
    if not problems:
        print(f"{OUTPUT_DIR} は最新 ({len(expected)} ファイル)")
        return 0
    print("\n".join(problems), file=sys.stderr)
    print(f"\n直し方: 次のコマンドを実行し、{OUTPUT_DIR} の変更をコミットする\n    {GENERATE_COMMAND}", file=sys.stderr)
    return 1


def write(expected, existing):
    for path, content in expected.items():
        target = ROOT / OUTPUT_DIR / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("ascii"))
    print(f"{OUTPUT_DIR} に {len(expected)} ファイルを生成した")

    unknown = []
    for path in sorted(existing - expected.keys()):
        # 手で置かれたファイルを消さないよう、生成物の名前の形をしたものだけを消す
        if not re.fullmatch(r"[^/]+/\d+-[^/]+\.txt", path):
            unknown.append(path)
            continue
        target = ROOT / OUTPUT_DIR / path
        target.unlink()
        if not any(target.parent.iterdir()):
            target.parent.rmdir()
        print(f"削除: {OUTPUT_DIR}/{path}")
    for path in unknown:
        print(f"生成物でないファイルがある。手で移すか消す: {OUTPUT_DIR}/{path}", file=sys.stderr)
    return 1 if unknown else 0


def main():
    parser = argparse.ArgumentParser(description="キーマップの ASCII 図を生成する")
    parser.add_argument("--check", action="store_true", help="何も書き込まず、図が最新かどうかを調べる")
    args = parser.parse_args()

    expected, errors = {}, []
    for keyboard in KEYBOARDS:
        try:
            expected.update(generate_keyboard(keyboard))
        except KeymapError as error:
            errors.append(f"エラー: {keyboard.name} ({keyboard.source}): {error}")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1

    output = ROOT / OUTPUT_DIR
    existing = {path.relative_to(output).as_posix() for path in output.rglob("*") if not path.is_dir()}
    return check(expected, existing) if args.check else write(expected, existing)


if __name__ == "__main__":
    sys.exit(main())
