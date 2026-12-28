import os
from copy import deepcopy

from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, 
                               QPushButton, QGroupBox, QLineEdit, QFileDialog,
                               QTabWidget, QWidget, QScrollArea, QSpinBox, QComboBox,
                               QTextEdit, QFrame, QRadioButton,
                               QButtonGroup, QGridLayout, QCheckBox, QMessageBox,
                               QDoubleSpinBox, QTableWidget, QTableWidgetItem,
                               QHeaderView, QAbstractItemView)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence
from src.ui.styles import Styles
from src.ui.app_info_widget import AppInfoWidget
from src.ui.app_theme import POENAVI_THEME, POETORE_THEME
from src.ui.dialog_theme import (
    POENAVI_DIALOG_THEME,
    DialogTheme,
    apply_dialog_theme,
    build_dialog_stylesheet,
)
from src.ui.hotkey_duplicate_dialog import (
    clear_hotkey_conflict_highlights,
    show_hotkey_duplicate_dialog,
)
from src.utils.zone_data_poe2 import DEFAULT_ZONE_DATA_POE2
from src.utils.guide_data import (
    LEAGUE_BONUS_REWARD_LABEL,
    POE2_DRAFT_ACTS,
    get_act2_route_guides_for_edit,
    is_poe2_second_visit_zone,
    poe2_act4_return_guide_flag_key,
    poe2_act4_return_guide_label,
    get_poe2_draft_provisional_name,
    get_visit_guide_for_edit,
    load_guide_data,
    normalize_league_bonus_reward,
    parse_poe2_draft_slot_id,
    poe2_draft_slot_count,
    poe2_draft_slot_id,
    poe2_draft_slot_label,
    save_guide_data,
    set_act2_route_guides_for_edit,
    set_visit_guide_for_edit,
    set_zone_league_bonus_reward,
    upsert_poe2_draft_entry,
)
from src.utils.poe2_act2_levels import (
    ACT2_ROUTE_LABELS,
    act2_route_guide_options,
)
from src.utils.poe2_act5_fallback import (
    POE2_ACT5_UNKNOWN_START_GUIDE_ID,
    POE2_ACT5_UNKNOWN_START_OBJECTIVE_TITLE,
)
from src.utils.poe_version_data import POE1, POE2, POE_VERSION_ORDER, get_act_list, get_poe_label, get_town_zones
from src.utils.zone_master_data import load_zone_master_data, save_zone_master_data
from src.utils.config_manager import ConfigManager
from src.utils.area_notes import get_area_note, set_area_note
from src.utils.gem_resolver import load_gem_names_en
from src.utils.gem_shop_search import (
    build_unique_gem_search_terms,
    validate_gem_shop_search_term_override,
)
from src.ui.window_flags import (
    MINI_TOPMOST_ALWAYS,
    MINI_TOPMOST_NEVER,
    MINI_TOPMOST_POE_ONLY,
    TOPMOST_ALWAYS,
    TOPMOST_NEVER,
    TOPMOST_POE_ONLY,
    mini_topmost_mode_from_config,
    topmost_mode_from_config,
)

from src.app_mode import POENAVI_MODE, POETORE_MODE, normalize_app_mode
from src.utils.feature_support import (
    DEFAULT_POETORE_CAPTURE_CHAT,
    POETORE,
    POETORE_CAPTURE_CHAT,
    POETORE_CLOSE_CHAT,
    is_feature_supported,
)


def _flag_guide_header(zone_id: str) -> str:
    """編集画面上で、フラグ別ガイドに付随するルート条件も明示する。"""
    if zone_id in ("act8_area13", "act8_area14"):
        return "🚩 フラグ別ガイド（通常ルート、かつ以下のフラグ成立時）"
    return "🚩 フラグ別ガイド"


def _mini_navi_flag_section_title(zone_id: str, flag_key: str) -> str:
    return_label = poe2_act4_return_guide_label(zone_id, flag_key)
    if return_label:
        return return_label
    if zone_id in ("act8_area13", "act8_area14"):
        return f"通常ルート、かつフラグ成立時: {flag_key}"
    return f"フラグ別: {flag_key}"


def _guide_dev_editor_enabled(poe_version: str, zone_id: str) -> bool:
    """開発用起動時だけ、明示的に許可した公式ガイド編集UIを表示する。"""
    if poe_version == POE2:
        return (
            os.environ.get("POENAVI_POE2_GUIDE_DEV") == "1"
            and zone_id.startswith("poe2_")
        )
    if poe_version != POE1:
        return False
    if os.environ.get("POENAVI_POE1_GUIDE_DEV") == "1":
        return zone_id.startswith("act")
    if os.environ.get("POENAVI_ACT1_GUIDE_DEV") == "1" and zone_id.startswith("act1_"):
        return True
    return os.environ.get("POENAVI_GUIDE_DEV_ZONE_ID", "").strip() == zone_id


def _act1_guide_dev_editor_enabled(poe_version: str, zone_id: str) -> bool:
    """旧テスト・呼び出し向けの互換ラッパー。"""
    return _guide_dev_editor_enabled(poe_version, zone_id)


def _apply_poENavi_editor_theme(
    dialog,
    *,
    title_label,
    cancel_button,
    save_button,
    muted_labels=(),
):
    """ガイド／メモ編集画面の標準部品だけを共通テーマへ移行する。"""
    dialog.theme = POENAVI_DIALOG_THEME
    apply_dialog_theme(dialog, dialog.theme)

    for widget_type in (
        QScrollArea,
        QTextEdit,
        QLineEdit,
        QGroupBox,
        QRadioButton,
        QCheckBox,
        QSpinBox,
        QDoubleSpinBox,
        QFrame,
    ):
        for widget in dialog.findChildren(widget_type):
            widget.setStyleSheet("")

    for label in dialog.findChildren(QLabel):
        label.setStyleSheet("")
    title_label.setProperty("uiRole", "title")
    for label in muted_labels:
        label.setProperty("uiRole", "muted")

    for button in dialog.findChildren(QPushButton):
        # 文字色パレットは、データとして意味のある色なので局所スタイルを残す。
        if not button.text():
            continue
        button.setStyleSheet("")
        if button.text() == "✕":
            button.setProperty("buttonRole", "danger")
        elif button.property("buttonRole") is None:
            button.setProperty("buttonRole", "secondary")

    cancel_button.setProperty("buttonRole", "secondary")
    save_button.setProperty("buttonRole", "primary")

def _spinbox_style(width=55, height=28):
    """SpinBox共通スタイル（ボタン押しやすい版）"""
    return f"""
        QSpinBox, QDoubleSpinBox {{
            background: rgba(26,26,26,200); color: {Styles.TEXT_COLOR}; 
            border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; 
            padding: 2px; padding-right: 22px;
            min-width: {width}px; min-height: {height}px;
        }}
        QSpinBox::up-button, QDoubleSpinBox::up-button {{
            subcontrol-origin: border; subcontrol-position: top right;
            width: 20px; height: 13px;
            background: rgba(80,80,80,220);
            border: 1px solid rgba(176,255,123,0.3);
            border-radius: 0 3px 0 0;
        }}
        QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover {{ background: rgba(120,120,120,220); }}
        QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
            image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
            border-bottom: 4px solid {Styles.TEXT_COLOR}; width: 0; height: 0;
        }}
        QSpinBox::down-button, QDoubleSpinBox::down-button {{
            subcontrol-origin: border; subcontrol-position: bottom right;
            width: 20px; height: 13px;
            background: rgba(80,80,80,220);
            border: 1px solid rgba(176,255,123,0.3);
            border-radius: 0 0 3px 0;
        }}
        QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: rgba(120,120,120,220); }}
        QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
            image: none; border-left: 4px solid transparent; border-right: 4px solid transparent;
            border-top: 4px solid {Styles.TEXT_COLOR}; width: 0; height: 0;
        }}
    """

POETORE_CAPTURE_CHAT_LABEL = "ぽえとれ検索（チャット経由）"
POETORE_CLOSE_CHAT_LABEL = "ぽえとれを閉じる（チャット経由）"
POETORE_CAPTURE_CHAT_TOOLTIP = (
    "入力欄が空でも、いったんチャットを閉じてから使用してください。"
    "Enterを送るため、入力中のメッセージが送信されることがあります。"
)


class HotkeyButton(QPushButton):
    def __init__(self, key_text):
        super().__init__(key_text if key_text != "none" else "なし")
        self.key_text = key_text
        self.setCheckable(True)
        self.setStyleSheet(Styles.BUTTON)
        self.toggled.connect(self.on_toggle)

    def on_toggle(self, checked):
        if checked:
            self.setText("Press any key...")
            self.grabKeyboard() # Qtの入力独占
        else:
            self.setText(self.key_text if self.key_text != "none" else "なし")
            self.releaseKeyboard()

    def keyPressEvent(self, event):
        if not self.isChecked():
            super().keyPressEvent(event)
            return

        key = event.key()
        modifiers = event.modifiers()
        
        if key == Qt.Key_Escape:
            self.setChecked(False)
            return

        # Delete/Backspaceでバインド解除
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.key_text = "none"
            self.setChecked(False)
            return

        # 修飾キー単体除外
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            return

        # ここで確実にテキスト化する
        # modifiers は KeyboardModifier 型なので int に変換が必要な場合があるが、
        # Qt6 (PySide6) では | 演算子がオーバーロードされているためそのまま使えるはずだが、
        # エラーメッセージを見る限り型不一致が起きているため、QKeyCombination を経由するか、
        # intへの明示的なキャストなどを試みる。
        
        # PySide6 6.0+ では QKeySequence(QKeyCombination) が推奨されるが、
        # シンプルに int キャストして渡すのが最も互換性が高い。
        
        combo = key | modifiers.value
        sequence = QKeySequence(combo)
        text = sequence.toString(QKeySequence.PortableText) 
        
        if not text:
             # それでもだめならキーコードから文字を取得
             try:
                 text = QKeySequence(key).toString()
             except:
                 pass

        # F1~F12などが空になる場合があるため、明示的にハンドル
        if not text:
            if Qt.Key_F1 <= key <= Qt.Key_F12:
                text = f"F{key - Qt.Key_F1 + 1}"
        
        if text:
            self.key_text = text
            self.setChecked(False)
        else:
            # 認識できなかった場合
            print(f"Unknown key: {key}")
            self.setChecked(False)


class TriggerKeyButton(HotkeyButton):
    """修飾キーを含めず、AUTO-HIDEの通常キーだけを取得する。"""

    def keyPressEvent(self, event):
        if not self.isChecked():
            super().keyPressEvent(event)
            return
        key = event.key()
        if key == Qt.Key_Escape:
            self.setChecked(False)
            return
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.key_text = "none"
            self.setChecked(False)
            return
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            return
        text = QKeySequence(key).toString(QKeySequence.PortableText)
        if not text and Qt.Key_F1 <= key <= Qt.Key_F12:
            text = f"F{key - Qt.Key_F1 + 1}"
        if text:
            self.key_text = text
        self.setChecked(False)


class AutoHideHotkeyWidget(QWidget):
    """保持キー選択＋通常キー入力。通常モードでは単独キーも許可する。"""

    INPUT_WIDTH = 275

    def __init__(
        self, hotkey="ctrl+d", parent=None, theme=POETORE_THEME,
        allow_no_modifier=False, allow_multiple_modifiers=False,
        allow_shift=False,
    ):
        super().__init__(parent)
        self.allow_no_modifier = allow_no_modifier
        self.allow_multiple_modifiers = allow_multiple_modifiers
        self.allow_shift = allow_shift
        self.setFixedWidth(self.INPUT_WIDTH + (52 if allow_shift else 0))
        modifier, trigger = self._split_hotkey(hotkey)
        selected_modifiers = self._hotkey_modifiers(hotkey)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.modifier_group = QButtonGroup(self)
        self.modifier_group.setExclusive(not self.allow_multiple_modifiers)
        self.ctrl_button = QPushButton("Ctrl")
        self.alt_button = QPushButton("Alt")
        modifier_buttons = [("ctrl", self.ctrl_button), ("alt", self.alt_button)]
        self.shift_button = None
        if self.allow_shift:
            self.shift_button = QPushButton("Shift")
            modifier_buttons.append(("shift", self.shift_button))
        self.no_modifier_button = None
        if self.allow_no_modifier:
            self.no_modifier_button = QPushButton("なし")
            modifier_buttons.append(("none", self.no_modifier_button))
        for name, button in modifier_buttons:
            button.setObjectName(f"autoHide{name.title()}Modifier")
            button.setCheckable(True)
            button.setFixedWidth(48)
            button.setStyleSheet(
                f"QPushButton {{ background-color: {theme.panel}; "
                f"color: {theme.accent}; "
                f"border: 1px solid {theme.accent}; "
                "border-radius: 4px; padding: 5px 10px; font-weight: bold; }"
                f"QPushButton:hover {{ border-color: {theme.text}; }}"
                f"QPushButton:checked {{ background-color: {theme.accent}; "
                f"color: {theme.background}; }}"
            )
            button.setProperty("modifier", name)
            self.modifier_group.addButton(button)
            layout.addWidget(button)
        if self.allow_multiple_modifiers:
            for name, button in modifier_buttons:
                button.setChecked(
                    name in selected_modifiers
                    or (name == "none" and not selected_modifiers)
                )
                button.clicked.connect(
                    lambda checked, item=name: self._on_multi_modifier_clicked(
                        item, checked
                    )
                )
        else:
            selected_button = self.ctrl_button
            if modifier == "alt":
                selected_button = self.alt_button
            elif modifier is None and self.no_modifier_button is not None:
                selected_button = self.no_modifier_button
            selected_button.setChecked(True)

        self.key_button = TriggerKeyButton(trigger)
        self.key_button.setObjectName("autoHideTriggerKey")
        self.key_button.setToolTip(
            "通常キーを1つ入力してください（修飾キーは左で選択）"
            if self.allow_no_modifier
            else "通常キーを1つ入力してください（Ctrl / Altは左で選択）"
        )
        layout.addWidget(self.key_button, 1)

    @staticmethod
    def _split_hotkey(hotkey):
        tokens = [token.strip() for token in str(hotkey or "").split("+") if token.strip()]
        normalized = {token.casefold() for token in tokens}
        modifier = (
            "alt" if "alt" in normalized
            else "ctrl" if normalized & {"ctrl", "control"}
            else None
        )
        trigger = next(
            (token for token in reversed(tokens)
             if token.casefold() not in {"ctrl", "control", "alt", "shift", "win", "meta"}),
            "d",
        )
        return modifier, trigger

    @staticmethod
    def _hotkey_modifiers(hotkey):
        normalized = {
            token.strip().casefold()
            for token in str(hotkey or "").split("+")
            if token.strip()
        }
        if "control" in normalized:
            normalized.add("ctrl")
        return tuple(
            modifier for modifier in ("ctrl", "alt", "shift")
            if modifier in normalized
        )

    @property
    def modifier(self):
        checked = self.modifier_group.checkedButton()
        value = checked.property("modifier") if checked is not None else "ctrl"
        return None if value == "none" else value

    @property
    def modifiers(self):
        if not self.allow_multiple_modifiers:
            return () if self.modifier is None else (self.modifier,)
        buttons = {
            "ctrl": self.ctrl_button,
            "alt": self.alt_button,
            "shift": self.shift_button,
        }
        return tuple(
            name for name in ("ctrl", "alt", "shift")
            if buttons[name] is not None and buttons[name].isChecked()
        )

    @property
    def key_text(self):
        trigger = str(self.key_button.key_text or "").strip()
        if not trigger or trigger.casefold() == "none":
            return "none"
        # 通常キー欄で修飾キー付き入力をしても、選択中の保持キーだけを採用する。
        _, trigger = self._split_hotkey(trigger)
        modifiers = self.modifiers
        return "+".join((*modifiers, trigger)) if modifiers else trigger

    def set_modifier(self, modifier):
        normalized = str(modifier).casefold()
        if self.allow_multiple_modifiers:
            selected = set(self._hotkey_modifiers(normalized))
            self.ctrl_button.setChecked("ctrl" in selected)
            self.alt_button.setChecked("alt" in selected)
            if self.shift_button is not None:
                self.shift_button.setChecked("shift" in selected)
            if self.no_modifier_button is not None:
                self.no_modifier_button.setChecked(not selected)
            return
        if normalized in {"none", "なし"} and self.no_modifier_button is not None:
            self.no_modifier_button.setChecked(True)
        else:
            (self.alt_button if normalized == "alt" else self.ctrl_button).setChecked(True)

    def _on_multi_modifier_clicked(self, name, checked):
        if not self.allow_multiple_modifiers:
            return
        if name == "none" and checked:
            self.ctrl_button.setChecked(False)
            self.alt_button.setChecked(False)
            if self.shift_button is not None:
                self.shift_button.setChecked(False)
            return
        if name != "none" and checked and self.no_modifier_button is not None:
            self.no_modifier_button.setChecked(False)
        if name != "none" and not self.modifiers and self.no_modifier_button is not None:
            self.no_modifier_button.setChecked(True)

    def set_key(self, key):
        _, trigger = self._split_hotkey(key)
        self.key_button.key_text = trigger
        self.key_button.setText(trigger)

class RichTextEdit(QTextEdit):
    """HTML出力対応のリッチテキストエディタ"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(True)
    
    def set_from_html(self, html: str):
        """保存済みHTML（改行=\n）を読み込む"""
        if not html:
            self.clear()
            return
        # 全角スペースをnbspに変換（HTMLの空白折りたたみを防止）
        converted = html.replace("\u3000", "&nbsp;&nbsp;")
        # \nをbrに変換してHTMLとして読み込み
        self.setHtml(converted.replace("\n", "<br>"))
    
    def to_storage_html(self) -> str:
        """保存用HTML文字列を生成（Qtの冗長なHTMLをクリーンアップ）"""
        from src.utils.area_notes import qt_html_to_storage_html

        return qt_html_to_storage_html(self.toHtml())


class AreaNoteDialog(QDialog):
    """エリアに紐づく色付きエリアメモ編集画面。"""

    COLORS = [
        ("#ff6666", "赤"),
        ("#4488ff", "青"),
        ("#ff8800", "オレンジ"),
        ("#44cc44", "緑"),
        ("#dddd44", "黄"),
        ("#dd66ff", "紫"),
        ("#ffffff", "白"),
    ]

    def __init__(self, parent, zone_name: str, content: str):
        super().__init__(parent)
        self.setWindowTitle(f"エリアメモ — {zone_name}")
        self.resize(520, 360)

        layout = QVBoxLayout(self)
        self.title_label = QLabel(f"📝 {zone_name} のエリアメモ")
        self.title_label.setStyleSheet(
            f"color: {Styles.TEXT_COLOR}; font-size: 14px; font-weight: bold;"
        )
        layout.addWidget(self.title_label)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(5)
        for color_code, color_name in self.COLORS:
            button = QPushButton()
            button.setFixedSize(22, 22)
            button.setToolTip(color_name)
            button.setStyleSheet(
                f"QPushButton {{ background: {color_code}; border: 1px solid #777; "
                "border-radius: 3px; } QPushButton:hover { border: 2px solid white; }"
            )
            button.clicked.connect(lambda checked=False, color=color_code: self._set_color(color))
            toolbar.addWidget(button)
        reset_button = QPushButton("標準色")
        reset_button.setToolTip("選択範囲の文字色を標準色へ戻します")
        reset_button.clicked.connect(lambda: self._set_color(POENAVI_DIALOG_THEME.text))
        toolbar.addWidget(reset_button)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        self.text_edit = RichTextEdit()
        self.text_edit.setStyleSheet(
            f"QTextEdit {{ background: #1a1a1a; color: {Styles.TEXT_COLOR}; "
            "border: 1px solid #4b6b3b; padding: 7px; font-size: 13px; }"
        )
        self.text_edit.set_from_html(content)
        layout.addWidget(self.text_edit)

        self.footer_layout = QHBoxLayout()
        self.footer_layout.addStretch()
        self.cancel_button = QPushButton("キャンセル")
        self.cancel_button.clicked.connect(self.reject)
        self.save_button = QPushButton("保存")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        self.footer_layout.addWidget(self.cancel_button)
        self.footer_layout.addWidget(self.save_button)
        layout.addLayout(self.footer_layout)

        _apply_poENavi_editor_theme(
            self,
            title_label=self.title_label,
            cancel_button=self.cancel_button,
            save_button=self.save_button,
        )

    def _set_color(self, color: str):
        from PySide6.QtGui import QColor

        cursor = self.text_edit.textCursor()
        char_format = cursor.charFormat()
        char_format.setForeground(QColor(color))
        cursor.mergeCharFormat(char_format)
        self.text_edit.mergeCurrentCharFormat(char_format)

    def content(self) -> str:
        return self.text_edit.to_storage_html()


class GuideEditorDialog(QDialog):
    """個別エリアのガイドデータ編集ダイアログ"""
    
    COLORS = [
        ("#ff6666", "赤"),
        ("#4488ff", "青"),
        ("#ff8800", "オレンジ"),
        ("#44cc44", "緑"),
        ("#dddd44", "黄"),
        ("#dd66ff", "紫"),
        ("#ffffff", "白"),
    ]
    
    def __init__(self, parent, zone_name: str, guide: dict, guide_v2: dict = None, zone_id: str = "", route_guides: dict = None, flag_guides: dict = None):
        super().__init__(parent)
        self.setWindowTitle(f"ガイド編集 — {zone_name}")
        self.resize(550, 620)
        self.guide_v2 = guide_v2 or {}
        self._existing_mini_navi = guide.get("mini_navi") if isinstance(guide, dict) else None
        self._existing_v2_mini_navi = self.guide_v2.get("mini_navi") if isinstance(self.guide_v2, dict) else None
        self._existing_summary = guide.get("summary", "") if isinstance(guide, dict) else ""
        self._existing_v2_summary = self.guide_v2.get("summary", "") if isinstance(self.guide_v2, dict) else ""
        self.zone_id = zone_id
        self.is_poe2_zone = self.zone_id.startswith("poe2_") if self.zone_id else False
        self.is_poe2_second_visit = is_poe2_second_visit_zone(self.zone_id)
        self.route_guides = route_guides or {}  # {"~library_detour": {...}, "~library_detour@2": {...}}
        self.flag_guides = flag_guides or {}
        self.primary_flag_key = (
            ""
            if self.is_poe2_second_visit
            else (
                poe2_act4_return_guide_flag_key(self.zone_id)
                or next(iter(self.flag_guides.keys()), "")
            )
        )
        if self.is_poe2_zone and not self.is_poe2_second_visit and self.primary_flag_key and not guide_v2:
            self.guide_v2 = self.flag_guides.get(self.primary_flag_key, {})
        
        main_layout = QVBoxLayout(self)
        self.title_label = QLabel(f"ガイド編集 — {zone_name}")
        main_layout.addWidget(self.title_label)
        
        # スクロール対応
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("""
            QScrollArea { border: none; }
            QScrollBar:vertical { width: 6px; background: transparent; }
            QScrollBar::handle:vertical { background: rgba(176,255,123,0.3); border-radius: 3px; }
        """)
        scroll_widget = QWidget()
        layout = QVBoxLayout(scroll_widget)
        
        text_style = f"""
            QTextEdit {{ 
                background: rgba(26,26,26,200); color: {Styles.TEXT_COLOR}; 
                border: 1px solid rgba(176,255,123,0.3); border-radius: 4px; 
                padding: 5px; font-size: 12px;
                font-family: "MS Gothic", "Yu Gothic", "Meiryo", monospace;
            }}
        """
        label_style = f"color: {Styles.TEXT_COLOR}; font-size: 12px; font-weight: bold;"
        radio_style = f"""
            QRadioButton {{ 
                color: {Styles.TEXT_COLOR}; font-size: 20px; 
                padding: 6px 10px;
                background: rgba(40,40,40,180);
                border: 1px solid rgba(176,255,123,0.2);
                border-radius: 4px;
                min-width: 36px; min-height: 28px;
            }}
            QRadioButton:checked {{ 
                background: rgba(176,255,123,0.2);
                border: 2px solid {Styles.TEXT_COLOR};
            }}
            QRadioButton:hover {{ 
                background: rgba(80,80,80,200);
            }}
            QRadioButton::indicator {{ width: 0; height: 0; }}
        """
        
        is_poe2_zone = self.is_poe2_zone
        self.direction_group = None
        if not is_poe2_zone:
            # ── 基本方向 ──
            dir_group_box = QGroupBox("🧭 基本方向（シンプルなマップ向け）")
            dir_group_box.setStyleSheet(f"""
                QGroupBox {{ color: {Styles.TEXT_COLOR}; border: 1px solid rgba(176,255,123,0.3); 
                    border-radius: 4px; margin-top: 8px; font-size: 11px; font-weight: bold; }}
                QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; }}
            """)
            dir_layout = QGridLayout(dir_group_box)
            dir_layout.setSpacing(2)
            
            self.direction_group = QButtonGroup(self)
            # 方向定義: (row, col, label, value)
            directions = [
                (0, 0, "↖", "nw"), (0, 1, "↑", "n"), (0, 2, "↗", "ne"),
                (1, 0, "←", "w"),  (1, 1, "—", "none"), (1, 2, "→", "e"),
                (2, 0, "↙", "sw"), (2, 1, "↓", "s"), (2, 2, "↘", "se"),
            ]
            current_dir = guide.get("direction", "none")
            
            for row, col, label, value in directions:
                rb = QRadioButton(label)
                rb.setStyleSheet(radio_style)
                rb.setProperty("dir_value", value)
                if value == current_dir:
                    rb.setChecked(True)
                self.direction_group.addButton(rb)
                dir_layout.addWidget(rb, row, col, Qt.AlignCenter)
            
            dir_desc = QLabel("中央「—」= 該当なし（複雑なマップ → ガイド参照を表示）")
            dir_desc.setStyleSheet("color: #888888; font-size: 10px;")
            dir_desc.setWordWrap(True)
            dir_layout.addWidget(dir_desc, 3, 0, 1, 3)
            
            layout.addWidget(dir_group_box)
        
        # 目標。Act5未登録ガイドだけは長文の心得を部分着色できる。
        self.objective_supports_colors = (
            self.zone_id == POE2_ACT5_UNKNOWN_START_GUIDE_ID
        )
        objective_label = (
            f"📋 {POE2_ACT5_UNKNOWN_START_OBJECTIVE_TITLE}"
            if self.objective_supports_colors
            else "📋 目標 / やること"
        )
        layout.addWidget(QLabel(objective_label))
        layout.itemAt(layout.count()-1).widget().setStyleSheet(label_style)
        if self.objective_supports_colors:
            objective_toolbar = QHBoxLayout()
            objective_toolbar.setSpacing(4)
            for color_code, color_name in self.COLORS:
                color_button = QPushButton()
                color_button.setObjectName(
                    f"act5ObjectiveColorButton_{color_code[1:]}"
                )
                color_button.setFixedSize(22, 22)
                color_button.setToolTip(f"{color_name} ({color_code})")
                color_button.setStyleSheet(f"""
                    QPushButton {{
                        background: {color_code};
                        border: 2px solid rgba(255,255,255,0.3);
                        border-radius: 3px;
                    }}
                    QPushButton:hover {{ border: 2px solid #ffffff; }}
                """)
                color_button.clicked.connect(
                    lambda checked=False, color=color_code:
                    self._apply_color_to(self.objective_edit, color)
                )
                objective_toolbar.addWidget(color_button)
            reset_objective_color = QPushButton("✕")
            reset_objective_color.setObjectName("act5ObjectiveColorResetButton")
            reset_objective_color.setFixedSize(22, 22)
            reset_objective_color.setToolTip("色をリセット")
            reset_objective_color.setStyleSheet(f"""
                QPushButton {{
                    background: rgba(40,40,40,200); color: #888;
                    border: 1px solid rgba(176,255,123,0.3);
                    border-radius: 3px; font-size: 11px;
                }}
                QPushButton:hover {{ background: rgba(80,80,80,200); }}
            """)
            reset_objective_color.clicked.connect(
                lambda checked=False:
                self._apply_color_to(self.objective_edit, "#ffffff")
            )
            objective_toolbar.addWidget(reset_objective_color)
            objective_toolbar.addStretch()
            layout.addLayout(objective_toolbar)

            self.objective_edit = RichTextEdit()
            self.objective_edit.set_from_html(guide.get("objective", ""))
            self.objective_edit.setFixedHeight(300)
        else:
            self.objective_edit = QTextEdit()
            self.objective_edit.setPlainText(guide.get("objective", ""))
            self.objective_edit.setFixedHeight(50)
        self.objective_edit.setStyleSheet(text_style)
        layout.addWidget(self.objective_edit)
        
        # レイアウト情報
        layout.addWidget(QLabel("🗺️ レイアウト情報"))
        layout.itemAt(layout.count()-1).widget().setStyleSheet(label_style)
        
        # ── ツールバー ──
        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)
        
        # カラーボタン
        for color_code, color_name in self.COLORS:
            cbtn = QPushButton()
            cbtn.setFixedSize(22, 22)
            cbtn.setToolTip(f"{color_name} ({color_code})")
            cbtn.setStyleSheet(f"""
                QPushButton {{ 
                    background: {color_code}; 
                    border: 2px solid rgba(255,255,255,0.3); 
                    border-radius: 3px;
                }}
                QPushButton:hover {{ border: 2px solid #ffffff; }}
            """)
            cbtn.clicked.connect(lambda checked, c=color_code: self._set_color(c))
            toolbar.addWidget(cbtn)
        
        # 色リセットボタン
        reset_color_btn = QPushButton("✕")
        reset_color_btn.setFixedSize(22, 22)
        reset_color_btn.setToolTip("色をリセット")
        reset_color_btn.setStyleSheet(f"""
            QPushButton {{ 
                background: rgba(40,40,40,200); color: #888; 
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; font-size: 11px;
            }}
            QPushButton:hover {{ background: rgba(80,80,80,200); }}
        """)
        reset_color_btn.clicked.connect(self._reset_color)
        toolbar.addWidget(reset_color_btn)
        
        toolbar.addStretch()
        layout.addLayout(toolbar)
        
        # リッチテキストエディタ
        self.layout_edit = RichTextEdit()
        self.layout_edit.set_from_html(guide.get("layout", ""))
        self.layout_edit.setFixedHeight(200)
        self.layout_edit.setStyleSheet(text_style)
        layout.addWidget(self.layout_edit)
        self._active_editor = self.layout_edit  # ツールバーの対象
        
        # Tips
        layout.addWidget(QLabel("💡 Tips / 注意点"))
        layout.itemAt(layout.count()-1).widget().setStyleSheet(label_style)
        tips_toolbar = QHBoxLayout()
        tips_toolbar.setSpacing(4)
        for color_code, color_name in self.COLORS:
            cbtn = QPushButton()
            cbtn.setFixedSize(22, 22)
            cbtn.setToolTip(f"{color_name} ({color_code})")
            cbtn.setStyleSheet(f"""
                QPushButton {{ 
                    background: {color_code}; 
                    border: 2px solid rgba(255,255,255,0.3); 
                    border-radius: 3px;
                }}
                QPushButton:hover {{ border: 2px solid #ffffff; }}
            """)
            cbtn.clicked.connect(lambda checked, c=color_code: self._set_color_tips(c))
            tips_toolbar.addWidget(cbtn)
        reset_tips_color_btn = QPushButton("✕")
        reset_tips_color_btn.setFixedSize(22, 22)
        reset_tips_color_btn.setToolTip("色をリセット")
        reset_tips_color_btn.setStyleSheet(f"""
            QPushButton {{ 
                background: rgba(40,40,40,200); color: #888; 
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; font-size: 11px;
            }}
            QPushButton:hover {{ background: rgba(80,80,80,200); }}
        """)
        reset_tips_color_btn.clicked.connect(self._reset_color_tips)
        tips_toolbar.addWidget(reset_tips_color_btn)
        tips_toolbar.addStretch()
        layout.addLayout(tips_toolbar)
        self.tips_edit = RichTextEdit()
        self.tips_edit.set_from_html(guide.get("tips", ""))
        self.tips_edit.setFixedHeight(200)
        self.tips_edit.setStyleSheet(text_style)
        layout.addWidget(self.tips_edit)
        
        # ── 2回目の訪問ガイド ──
        separator = QFrame()
        separator.setFrameShape(QFrame.HLine)
        separator.setStyleSheet("color: rgba(176,255,123,0.3);")
        layout.addWidget(separator)
        
        # zone_idからPoE1/PoE2に応じた補助ガイド説明を動的生成
        is_poe2_zone = self.zone_id.startswith("poe2_") if self.zone_id else False
        if self.is_poe2_second_visit:
            v2_label_closed = "▶ 2回目のガイド（このエリアに2回目以降に訪れた場合はこちらを表示）"
            v2_label_open = "▼ 2回目のガイド（このエリアに2回目以降に訪れた場合はこちらを表示）"
        elif is_poe2_zone:
            flag_label = (
                poe2_act4_return_guide_label(
                    self.zone_id, self.primary_flag_key,
                )
                or "フラグ進行後のガイド"
            )
            v2_label_closed = f"▶ {flag_label}"
            v2_label_open = f"▼ {flag_label}"
        else:
            act_num = int(self.zone_id.split("_")[0].replace("act", "")) if self.zone_id and self.zone_id.startswith("act") else 1
            act_range = "Act6-10" if act_num >= 6 else "Act1-5"
            v2_desc = f"{act_range}の間で、このエリアに２回以上訪れた場合はこちらを表示"
            v2_label_closed = f"▶ 2回目のガイド（{v2_desc}）"
            v2_label_open = f"▼ 2回目のガイド（{v2_desc}）"
        self._v2_label_closed = v2_label_closed
        self._v2_label_open = v2_label_open
        self.v2_toggle_btn = QPushButton(v2_label_open if self.guide_v2 else v2_label_closed)
        self.v2_toggle_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {Styles.TEXT_COLOR}; border: none; 
                font-size: 11px; font-weight: bold; text-align: left; padding: 2px; }}
            QPushButton:hover {{ color: #ffffff; }}
        """)
        self.v2_toggle_btn.clicked.connect(self._toggle_v2)
        layout.addWidget(self.v2_toggle_btn)
        
        self.v2_frame = QFrame()
        v2_layout = QVBoxLayout(self.v2_frame)
        v2_layout.setContentsMargins(10, 0, 0, 0)
        v2_layout.setSpacing(5)
        
        self.v2_direction_group = None
        if not is_poe2_zone:
            # 基本方向（2回目）
            v2_dir_group_box = QGroupBox("🧭 基本方向（2回目）")
            v2_dir_group_box.setStyleSheet(f"""
                QGroupBox {{ color: {Styles.TEXT_COLOR}; border: 1px solid rgba(176,255,123,0.3); 
                    border-radius: 4px; margin-top: 8px; font-size: 11px; font-weight: bold; }}
                QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; }}
            """)
            v2_dir_layout = QGridLayout(v2_dir_group_box)
            v2_dir_layout.setSpacing(2)
            
            self.v2_direction_group = QButtonGroup(self)
            v2_directions = [
                (0, 0, "↖", "nw"), (0, 1, "↑", "n"), (0, 2, "↗", "ne"),
                (1, 0, "←", "w"),  (1, 1, "—", "none"), (1, 2, "→", "e"),
                (2, 0, "↙", "sw"), (2, 1, "↓", "s"), (2, 2, "↘", "se"),
                (1, 3, "同上", "inherit"),
            ]
            v2_current_dir = self.guide_v2.get("direction", "inherit")
            
            for row, col, label, value in v2_directions:
                rb = QRadioButton(label)
                rb.setStyleSheet(radio_style if label != "同上" else f"""
                    QRadioButton {{ 
                        color: {Styles.TEXT_COLOR}; font-size: 11px; 
                        padding: 6px 8px; background: rgba(40,40,40,180);
                        border: 1px solid rgba(176,255,123,0.2); border-radius: 4px;
                        min-width: 36px; min-height: 28px;
                    }}
                    QRadioButton:checked {{ background: rgba(176,255,123,0.2); border: 2px solid {Styles.TEXT_COLOR}; }}
                    QRadioButton:hover {{ background: rgba(80,80,80,200); }}
                    QRadioButton::indicator {{ width: 0; height: 0; }}
                """)
                rb.setProperty("dir_value", value)
                if value == v2_current_dir:
                    rb.setChecked(True)
                self.v2_direction_group.addButton(rb)
                v2_dir_layout.addWidget(rb, row, col, Qt.AlignCenter)
            
            v2_dir_desc = QLabel("「同上」= 1回目と同じ方向を使用")
            v2_dir_desc.setStyleSheet("color: #888888; font-size: 10px;")
            v2_dir_layout.addWidget(v2_dir_desc, 3, 0, 1, 4)
            
            v2_layout.addWidget(v2_dir_group_box)
        
        v2_layout.addWidget(QLabel("📋 目標 / やること"))
        v2_layout.itemAt(v2_layout.count()-1).widget().setStyleSheet(label_style)
        self.v2_objective_edit = QTextEdit()
        self.v2_objective_edit.setPlainText(self.guide_v2.get("objective", ""))
        self.v2_objective_edit.setFixedHeight(50)
        self.v2_objective_edit.setStyleSheet(text_style)
        v2_layout.addWidget(self.v2_objective_edit)
        
        v2_layout.addWidget(QLabel("🗺️ レイアウト情報"))
        v2_layout.itemAt(v2_layout.count()-1).widget().setStyleSheet(label_style)
        
        # ── カラーパレット（2回目用） ──
        v2_toolbar = QHBoxLayout()
        v2_toolbar.setSpacing(4)
        for color_code, color_name in self.COLORS:
            cbtn = QPushButton()
            cbtn.setFixedSize(22, 22)
            cbtn.setToolTip(f"{color_name} ({color_code})")
            cbtn.setStyleSheet(f"""
                QPushButton {{ 
                    background: {color_code}; 
                    border: 2px solid rgba(255,255,255,0.3); 
                    border-radius: 3px;
                }}
                QPushButton:hover {{ border: 2px solid #ffffff; }}
            """)
            cbtn.clicked.connect(lambda checked, c=color_code: self._set_color_v2(c))
            v2_toolbar.addWidget(cbtn)
        v2_reset_btn = QPushButton("✕")
        v2_reset_btn.setFixedSize(22, 22)
        v2_reset_btn.setToolTip("色をリセット")
        v2_reset_btn.setStyleSheet(f"""
            QPushButton {{ 
                background: rgba(40,40,40,200); color: #888; 
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; font-size: 11px;
            }}
            QPushButton:hover {{ background: rgba(80,80,80,200); }}
        """)
        v2_reset_btn.clicked.connect(self._reset_color_v2)
        v2_toolbar.addWidget(v2_reset_btn)
        v2_toolbar.addStretch()
        v2_layout.addLayout(v2_toolbar)
        
        self.v2_layout_edit = RichTextEdit()
        self.v2_layout_edit.set_from_html(self.guide_v2.get("layout", ""))
        self.v2_layout_edit.setFixedHeight(150)
        self.v2_layout_edit.setStyleSheet(text_style)
        v2_layout.addWidget(self.v2_layout_edit)
        
        v2_layout.addWidget(QLabel("💡 Tips / 注意点"))
        v2_layout.itemAt(v2_layout.count()-1).widget().setStyleSheet(label_style)
        tips_toolbar_v2 = QHBoxLayout()
        tips_toolbar_v2.setSpacing(4)
        for color_code, color_name in self.COLORS:
            cbtn = QPushButton()
            cbtn.setFixedSize(22, 22)
            cbtn.setToolTip(f"{color_name} ({color_code})")
            cbtn.setStyleSheet(f"""
                QPushButton {{ 
                    background: {color_code}; 
                    border: 2px solid rgba(255,255,255,0.3); 
                    border-radius: 3px;
                }}
                QPushButton:hover {{ border: 2px solid #ffffff; }}
            """)
            cbtn.clicked.connect(lambda checked, c=color_code: self._set_color_v2_tips(c))
            tips_toolbar_v2.addWidget(cbtn)
        reset_v2_tips_color_btn = QPushButton("✕")
        reset_v2_tips_color_btn.setFixedSize(22, 22)
        reset_v2_tips_color_btn.setToolTip("色をリセット")
        reset_v2_tips_color_btn.setStyleSheet(f"""
            QPushButton {{ 
                background: rgba(40,40,40,200); color: #888; 
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; font-size: 11px;
            }}
            QPushButton:hover {{ background: rgba(80,80,80,200); }}
        """)
        reset_v2_tips_color_btn.clicked.connect(self._reset_color_v2_tips)
        tips_toolbar_v2.addWidget(reset_v2_tips_color_btn)
        tips_toolbar_v2.addStretch()
        v2_layout.addLayout(tips_toolbar_v2)
        self.v2_tips_edit = RichTextEdit()
        self.v2_tips_edit.set_from_html(self.guide_v2.get("tips", ""))
        self.v2_tips_edit.setFixedHeight(60)
        self.v2_tips_edit.setStyleSheet(text_style)
        v2_layout.addWidget(self.v2_tips_edit)
        
        layout.addWidget(self.v2_frame)
        self.v2_frame.setVisible(bool(self.guide_v2))
        
        # ── フラグ別ガイド（PoE1用） ──
        self.flag_editors = {}  # {flag_key: {"objective": QTextEdit, "layout": RichTextEdit, "tips": QTextEdit, "direction": QButtonGroup}}
        if self.flag_guides and not self.is_poe2_zone:
            flag_separator = QFrame()
            flag_separator.setFrameShape(QFrame.HLine)
            flag_separator.setStyleSheet("color: rgba(176,255,123,0.5);")
            layout.addWidget(flag_separator)

            flag_header = QLabel(_flag_guide_header(self.zone_id))
            flag_header.setStyleSheet(f"color: #ffc832; font-size: 13px; font-weight: bold;")
            layout.addWidget(flag_header)

            for flag_key, fguide in sorted(self.flag_guides.items()):
                fg_box = QGroupBox(flag_key)
                fg_box.setStyleSheet(f"""
                    QGroupBox {{ color: {Styles.TEXT_COLOR}; border: 1px solid rgba(176,255,123,0.3);
                        border-radius: 4px; margin-top: 8px; font-size: 11px; font-weight: bold; }}
                    QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; }}
                """)
                fg_layout = QVBoxLayout(fg_box)
                fg_layout.setSpacing(5)

                f_dir_label = QLabel("🧭 基本方向")
                f_dir_label.setStyleSheet(label_style)
                fg_layout.addWidget(f_dir_label)
                f_dir_grid = QGridLayout()
                f_dir_grid.setSpacing(2)
                f_dir_group = QButtonGroup(self)
                f_directions = [
                    (0, 0, "↖", "nw"), (0, 1, "↑", "n"), (0, 2, "↗", "ne"),
                    (1, 0, "←", "w"),  (1, 1, "—", "none"), (1, 2, "→", "e"),
                    (2, 0, "↙", "sw"), (2, 1, "↓", "s"), (2, 2, "↘", "se"),
                    (1, 3, "同上", "inherit"),
                ]
                f_current_dir = fguide.get("direction", "inherit")
                for f_row, f_col, f_label, f_value in f_directions:
                    f_rb = QRadioButton(f_label)
                    f_rb.setStyleSheet(radio_style if f_label != "同上" else f"""
                        QRadioButton {{
                            color: {Styles.TEXT_COLOR}; font-size: 11px;
                            padding: 6px 8px; background: rgba(40,40,40,180);
                            border: 1px solid rgba(176,255,123,0.2); border-radius: 4px;
                            min-width: 36px; min-height: 28px;
                        }}
                        QRadioButton:checked {{ background: rgba(176,255,123,0.2); border: 2px solid {Styles.TEXT_COLOR}; }}
                        QRadioButton:hover {{ background: rgba(80,80,80,200); }}
                        QRadioButton::indicator {{ width: 0; height: 0; }}
                    """)
                    f_rb.setProperty("dir_value", f_value)
                    if f_value == f_current_dir:
                        f_rb.setChecked(True)
                    f_dir_group.addButton(f_rb)
                    f_dir_grid.addWidget(f_rb, f_row, f_col, Qt.AlignCenter)
                fg_layout.addLayout(f_dir_grid)


                fg_layout.addWidget(QLabel("📋 目標 / やること"))
                fg_layout.itemAt(fg_layout.count()-1).widget().setStyleSheet(label_style)
                f_obj = QTextEdit()
                f_obj.setPlainText(fguide.get("objective", ""))
                f_obj.setFixedHeight(50)
                f_obj.setStyleSheet(text_style)
                fg_layout.addWidget(f_obj)

                fg_layout.addWidget(QLabel("🗺️ レイアウト"))
                fg_layout.itemAt(fg_layout.count()-1).widget().setStyleSheet(label_style)
                f_lay = RichTextEdit()
                f_lay.set_from_html(fguide.get("layout", ""))
                f_lay.setFixedHeight(120)
                f_lay.setStyleSheet(text_style)
                fg_layout.addWidget(f_lay)

                fg_layout.addWidget(QLabel("💡 Tips / 注意点"))
                fg_layout.itemAt(fg_layout.count()-1).widget().setStyleSheet(label_style)
                f_tips = RichTextEdit()
                f_tips.set_from_html(fguide.get("tips", ""))
                f_tips.setFixedHeight(50)
                f_tips.setStyleSheet(text_style)
                fg_layout.addWidget(f_tips)

                layout.addWidget(fg_box)
                self.flag_editors[flag_key] = {"objective": f_obj, "layout": f_lay, "tips": f_tips, "direction": f_dir_group}

        # ── ルート別ガイド ──
        self.route_editors = {}  # {suffix: {"objective": QTextEdit, "layout": RichTextEdit, "tips": RichTextEdit, "direction": QButtonGroup}}
        self.route_flag_editors = {}  # {(suffix, flag_key): {"objective": QTextEdit, "layout": RichTextEdit, "tips": RichTextEdit, "direction": QButtonGroup}}
        if self.route_guides:
            route_separator = QFrame()
            route_separator.setFrameShape(QFrame.HLine)
            route_separator.setStyleSheet("color: rgba(176,255,123,0.5);")
            layout.addWidget(route_separator)
            
            route_header = QLabel("📍 ルート別ガイド")
            route_header.setStyleSheet(f"color: #ffc832; font-size: 13px; font-weight: bold;")
            layout.addWidget(route_header)
            
            # ルート名の表示マッピング
            route_display = {
                "~library_detour": "図書館ルート 1回目",
                "~library_detour@2": "図書館ルート 2回目",
                "~underbelly": "裏道ルート 1回目",
                "~underbelly@2": "裏道ルート 2回目",
            }
            
            for suffix, rguide in sorted(self.route_guides.items()):
                display = route_display.get(suffix, suffix)
                rg_box = QGroupBox(display)
                rg_box.setStyleSheet(f"""
                    QGroupBox {{ color: {Styles.TEXT_COLOR}; border: 1px solid rgba(176,255,123,0.3); 
                        border-radius: 4px; margin-top: 8px; font-size: 11px; font-weight: bold; }}
                    QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; }}
                """)
                rg_layout = QVBoxLayout(rg_box)
                rg_layout.setSpacing(5)
                
                rg_layout.addWidget(QLabel("📋 目標"))
                rg_layout.itemAt(rg_layout.count()-1).widget().setStyleSheet(label_style)
                r_obj = QTextEdit()
                r_obj.setPlainText(rguide.get("objective", ""))
                r_obj.setFixedHeight(50)
                r_obj.setStyleSheet(text_style)
                rg_layout.addWidget(r_obj)
                
                rg_layout.addWidget(QLabel("🗺️ レイアウト"))
                rg_layout.itemAt(rg_layout.count()-1).widget().setStyleSheet(label_style)
                r_lay = RichTextEdit()
                r_lay.set_from_html(rguide.get("layout", ""))
                r_lay.setFixedHeight(120)
                r_lay.setStyleSheet(text_style)
                rg_layout.addWidget(r_lay)
                
                rg_layout.addWidget(QLabel("💡 Tips"))
                rg_layout.itemAt(rg_layout.count()-1).widget().setStyleSheet(label_style)
                r_tips = RichTextEdit()
                r_tips.set_from_html(rguide.get("tips", ""))
                r_tips.setFixedHeight(50)
                r_tips.setStyleSheet(text_style)
                rg_layout.addWidget(r_tips)
                
                # 基本方向（9方向ラジオボタン）
                r_dir_label = QLabel("🧭 基本方向")
                r_dir_label.setStyleSheet(label_style)
                rg_layout.addWidget(r_dir_label)
                r_dir_grid = QGridLayout()
                r_dir_grid.setSpacing(2)
                r_dir_group = QButtonGroup(self)
                r_directions = [
                    (0, 0, "↖", "nw"), (0, 1, "↑", "n"), (0, 2, "↗", "ne"),
                    (1, 0, "←", "w"),  (1, 1, "—", "none"), (1, 2, "→", "e"),
                    (2, 0, "↙", "sw"), (2, 1, "↓", "s"), (2, 2, "↘", "se"),
                ]
                r_current_dir = rguide.get("direction", "none")
                for r_row, r_col, r_label, r_value in r_directions:
                    r_rb = QRadioButton(r_label)
                    r_rb.setStyleSheet(radio_style)
                    r_rb.setProperty("dir_value", r_value)
                    if r_value == r_current_dir:
                        r_rb.setChecked(True)
                    r_dir_group.addButton(r_rb)
                    r_dir_grid.addWidget(r_rb, r_row, r_col, Qt.AlignCenter)
                rg_layout.addLayout(r_dir_grid)

                route_flags = rguide.get("flags", {}) if isinstance(rguide.get("flags", {}), dict) else {}
                for flag_key, flag_guide in sorted(route_flags.items()):
                    if not isinstance(flag_guide, dict):
                        continue
                    rf_box = QGroupBox(f"🚩 条件分岐: {flag_key}")
                    rf_box.setStyleSheet(f"""
                        QGroupBox {{ color: {Styles.TEXT_COLOR}; border: 1px solid rgba(255,200,50,0.35);
                            border-radius: 4px; margin-top: 8px; font-size: 11px; font-weight: bold; }}
                        QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; }}
                    """)
                    rf_layout = QVBoxLayout(rf_box)
                    rf_layout.setSpacing(5)

                    rf_layout.addWidget(QLabel("📋 目標"))
                    rf_layout.itemAt(rf_layout.count()-1).widget().setStyleSheet(label_style)
                    rf_obj = QTextEdit()
                    rf_obj.setPlainText(flag_guide.get("objective", ""))
                    rf_obj.setFixedHeight(50)
                    rf_obj.setStyleSheet(text_style)
                    rf_layout.addWidget(rf_obj)

                    rf_layout.addWidget(QLabel("🗺️ レイアウト"))
                    rf_layout.itemAt(rf_layout.count()-1).widget().setStyleSheet(label_style)
                    rf_lay = RichTextEdit()
                    rf_lay.set_from_html(flag_guide.get("layout", ""))
                    rf_lay.setFixedHeight(120)
                    rf_lay.setStyleSheet(text_style)
                    rf_layout.addWidget(rf_lay)

                    rf_layout.addWidget(QLabel("💡 Tips"))
                    rf_layout.itemAt(rf_layout.count()-1).widget().setStyleSheet(label_style)
                    rf_tips = RichTextEdit()
                    rf_tips.set_from_html(flag_guide.get("tips", ""))
                    rf_tips.setFixedHeight(50)
                    rf_tips.setStyleSheet(text_style)
                    rf_layout.addWidget(rf_tips)

                    rf_dir_label = QLabel("🧭 基本方向")
                    rf_dir_label.setStyleSheet(label_style)
                    rf_layout.addWidget(rf_dir_label)
                    rf_dir_grid = QGridLayout()
                    rf_dir_grid.setSpacing(2)
                    rf_dir_group = QButtonGroup(self)
                    rf_directions = [
                        (0, 0, "↖", "nw"), (0, 1, "↑", "n"), (0, 2, "↗", "ne"),
                        (1, 0, "←", "w"),  (1, 1, "—", "none"), (1, 2, "→", "e"),
                        (2, 0, "↙", "sw"), (2, 1, "↓", "s"), (2, 2, "↘", "se"),
                        (1, 3, "同上", "inherit"),
                    ]
                    rf_current_dir = flag_guide.get("direction", "inherit")
                    for rf_row, rf_col, rf_label, rf_value in rf_directions:
                        rf_rb = QRadioButton(rf_label)
                        rf_rb.setStyleSheet(radio_style if rf_label != "同上" else f"""
                            QRadioButton {{ color: {Styles.TEXT_COLOR}; font-size: 11px; padding: 6px 8px;
                                background: rgba(40,40,40,180); border: 1px solid rgba(176,255,123,0.2);
                                border-radius: 4px; min-width: 36px; min-height: 28px; }}
                            QRadioButton:checked {{ background: rgba(176,255,123,0.2); border: 2px solid {Styles.TEXT_COLOR}; }}
                            QRadioButton:hover {{ background: rgba(80,80,80,200); }}
                            QRadioButton::indicator {{ width: 0; height: 0; }}
                        """)
                        rf_rb.setProperty("dir_value", rf_value)
                        if rf_value == rf_current_dir:
                            rf_rb.setChecked(True)
                        rf_dir_group.addButton(rf_rb)
                        rf_dir_grid.addWidget(rf_rb, rf_row, rf_col, Qt.AlignCenter)
                    rf_layout.addLayout(rf_dir_grid)

                    rg_layout.addWidget(rf_box)
                    self.route_flag_editors[(suffix, flag_key)] = {"objective": rf_obj, "layout": rf_lay, "tips": rf_tips, "direction": rf_dir_group}

                layout.addWidget(rg_box)
                self.route_editors[suffix] = {"objective": r_obj, "layout": r_lay, "tips": r_tips, "direction": r_dir_group}
        
        layout.addStretch()
        scroll.setWidget(scroll_widget)
        main_layout.addWidget(scroll)
        
        # OK/Cancel
        self.footer_layout = QHBoxLayout()
        self.footer_layout.addStretch()
        self.cancel_button = QPushButton("キャンセル")
        self.cancel_button.clicked.connect(self.reject)
        self.save_button = QPushButton("保存")
        self.save_button.clicked.connect(self.accept)
        self.footer_layout.addWidget(self.cancel_button)
        self.footer_layout.addWidget(self.save_button)
        main_layout.addLayout(self.footer_layout)

        _apply_poENavi_editor_theme(
            self,
            title_label=self.title_label,
            cancel_button=self.cancel_button,
            save_button=self.save_button,
        )
    
    def _toggle_bold(self):
        """選択テキストの太字をトグル"""
        from PySide6.QtGui import QTextCharFormat
        cursor = self._active_editor.textCursor()
        if not cursor.hasSelection():
            return
        fmt = QTextCharFormat()
        current = cursor.charFormat()
        if current.fontWeight() == QFont.Weight.Bold:
            fmt.setFontWeight(QFont.Weight.Normal)
        else:
            fmt.setFontWeight(QFont.Weight.Bold)
        cursor.mergeCharFormat(fmt)
    
    def _apply_color_to(self, editor, color: str):
        """指定エディタの選択テキストに色を適用"""
        from PySide6.QtGui import QTextCharFormat, QColor
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        cursor.mergeCharFormat(fmt)
    
    def _apply_reset_to(self, editor):
        """指定エディタの選択テキストの色をデフォルトに戻す"""
        from PySide6.QtGui import QTextCharFormat, QColor
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(POENAVI_DIALOG_THEME.text))
        cursor.mergeCharFormat(fmt)
    
    def _set_color(self, color: str):
        self._apply_color_to(self._active_editor, color)
    
    def _reset_color(self):
        self._apply_reset_to(self._active_editor)
    
    def _set_color_v2(self, color: str):
        self._apply_color_to(self.v2_layout_edit, color)
    
    def _reset_color_v2(self):
        self._apply_reset_to(self.v2_layout_edit)

    def _set_color_tips(self, color: str):
        self._apply_color_to(self.tips_edit, color)

    def _reset_color_tips(self):
        self._apply_reset_to(self.tips_edit)

    def _set_color_v2_tips(self, color: str):
        self._apply_color_to(self.v2_tips_edit, color)

    def _reset_color_v2_tips(self):
        self._apply_reset_to(self.v2_tips_edit)
    
    def _toggle_v2(self):
        """2回目セクションの表示切替"""
        visible = not self.v2_frame.isVisible()
        self.v2_frame.setVisible(visible)
        self.v2_toggle_btn.setText(self._v2_label_open if visible else self._v2_label_closed)
    
    def get_guide(self) -> dict:
        result = {
            "objective": (
                self.objective_edit.to_storage_html()
                if self.objective_supports_colors
                else self.objective_edit.toPlainText().strip()
            ),
            "layout": self.layout_edit.to_storage_html(),
            "tips": self.tips_edit.to_storage_html(),
        }
        if self.direction_group is not None:
            direction = "none"
            checked = self.direction_group.checkedButton()
            if checked:
                direction = checked.property("dir_value")
            result["direction"] = direction
        if self._existing_summary:
            result["summary"] = self._existing_summary
        if self._existing_mini_navi:
            result["mini_navi"] = self._existing_mini_navi
        return result
    
    def get_guide_v2(self) -> dict:
        """2回目/フラグ進行後ガイドを取得（空なら空dict）"""
        result = {
            "objective": self.v2_objective_edit.toPlainText().strip(),
            "layout": self.v2_layout_edit.to_storage_html(),
            "tips": self.v2_tips_edit.to_storage_html(),
        }
        if self.v2_direction_group is not None:
            v2_direction = "inherit"
            checked = self.v2_direction_group.checkedButton()
            if checked:
                v2_direction = checked.property("dir_value")
            if v2_direction != "inherit":
                result["direction"] = v2_direction
        if self._existing_v2_summary:
            result["summary"] = self._existing_v2_summary
        if self._existing_v2_mini_navi:
            result["mini_navi"] = self._existing_v2_mini_navi
        
        if any(v for v in [result["objective"], result["layout"], result["tips"], result.get("summary", ""), result.get("mini_navi")]):
            return result
        if "direction" in result:
            return result
        return {}

    def get_route_guides(self) -> dict:
        """ルート別ガイドデータを取得 {suffix: {objective, layout, tips, direction, flags}}"""
        result = {}
        for suffix, editors in self.route_editors.items():
            r_direction = "none"
            checked = editors["direction"].checkedButton()
            if checked:
                r_direction = checked.property("dir_value")
            g = {
                "objective": editors["objective"].toPlainText().strip(),
                "layout": editors["layout"].to_storage_html(),
                "tips": editors["tips"].to_storage_html(),
                "direction": r_direction,
            }
            source_route = self.route_guides.get(suffix, {}) if isinstance(self.route_guides.get(suffix, {}), dict) else {}
            existing_mini = source_route.get("mini_navi")
            if existing_mini:
                g["mini_navi"] = existing_mini

            route_flags = source_route.get("flags", {}) if isinstance(source_route.get("flags", {}), dict) else {}
            new_flags = dict(route_flags)
            for (editor_suffix, flag_key), flag_editors in self.route_flag_editors.items():
                if editor_suffix != suffix:
                    continue
                direction = "inherit"
                checked = flag_editors["direction"].checkedButton()
                if checked:
                    direction = checked.property("dir_value")
                fg = {
                    "objective": flag_editors["objective"].toPlainText().strip(),
                    "layout": flag_editors["layout"].to_storage_html(),
                    "tips": flag_editors["tips"].to_storage_html(),
                }
                if direction != "inherit":
                    fg["direction"] = direction
                existing_flag_mini = route_flags.get(flag_key, {}).get("mini_navi") if isinstance(route_flags.get(flag_key, {}), dict) else None
                if existing_flag_mini:
                    fg["mini_navi"] = existing_flag_mini
                new_flags[flag_key] = fg
            if new_flags:
                g["flags"] = new_flags

            if any(v for v in g.values()):
                result[suffix] = g
            else:
                result[suffix] = g  # 空でも保持（キーは残す）
        return result

    def get_flag_guides(self) -> dict:
        """フラグ別ガイドデータを取得 {flag_key: {objective, layout, tips, direction}}"""
        result = {}
        for flag_key, editors in self.flag_editors.items():
            direction = "inherit"
            checked = editors["direction"].checkedButton()
            if checked:
                direction = checked.property("dir_value")
            g = {
                "objective": editors["objective"].toPlainText().strip(),
                "layout": editors["layout"].to_storage_html(),
                "tips": editors["tips"].to_storage_html(),
            }
            if direction != "inherit":
                g["direction"] = direction
            existing_mini = self.flag_guides.get(flag_key, {}).get("mini_navi") if isinstance(self.flag_guides.get(flag_key, {}), dict) else None
            if existing_mini:
                g["mini_navi"] = existing_mini
            if any(v for v in g.values()):
                result[flag_key] = g
            else:
                result[flag_key] = g  # 空でも枠を保持
        return result


class GuideSummaryEditorDialog(QDialog):
    """PoE2用: エリアごとの中級者向けサマリー編集ダイアログ"""

    COLORS = GuideEditorDialog.COLORS

    def __init__(
        self, parent, zone_name: str, entry: dict, zone_id: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle(f"要約編集 — {zone_name}")
        self.resize(520, 460)

        self.entry = entry if isinstance(entry, dict) else {}
        self.zone_id = zone_id
        self.default_guide = self.entry.get("default", {}) if isinstance(self.entry.get("default", {}), dict) else {}
        self.flag_guides = self.entry.get("flags", {}) if isinstance(self.entry.get("flags", {}), dict) else {}
        self.flag_editors = {}
        self.summary_count_labels = {}

        main_layout = QVBoxLayout(self)
        self.title_label = QLabel(f"要約編集 — {zone_name}")
        main_layout.addWidget(self.title_label)

        self.hint_label = QLabel("中級者向け表示で使う要点だけを書きます。未入力の場合は通常ガイドを表示します。")
        self.hint_label.setStyleSheet("color: #888888; font-size: 11px;")
        self.hint_label.setWordWrap(True)
        main_layout.addWidget(self.hint_label)

        text_style = f"""
            QTextEdit {{
                background: rgba(26,26,26,200); color: {Styles.TEXT_COLOR};
                border: 1px solid rgba(176,255,123,0.3); border-radius: 4px;
                padding: 6px; font-size: 12px;
                font-family: "MS Gothic", "Yu Gothic", "Meiryo", monospace;
            }}
        """
        label_style = f"color: {Styles.TEXT_COLOR}; font-size: 12px; font-weight: bold;"

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setSpacing(8)

        default_header = self._build_summary_header("通常時 summary", "default", label_style)
        body_layout.addLayout(default_header)
        self.default_summary_edit = RichTextEdit()
        self.default_summary_edit.set_from_html(self.default_guide.get("summary", ""))
        self.default_summary_edit.setFixedHeight(90)
        self.default_summary_edit.setStyleSheet(text_style)
        self.default_summary_edit.textChanged.connect(lambda key="default", editor=self.default_summary_edit: self._update_summary_count(key, editor))
        body_layout.addLayout(self._build_color_toolbar(self.default_summary_edit))
        body_layout.addWidget(self.default_summary_edit)
        self._update_summary_count("default", self.default_summary_edit)

        for flag_key, guide in self.flag_guides.items():
            if not isinstance(guide, dict):
                continue
            flag_label = (
                poe2_act4_return_guide_label(self.zone_id, flag_key)
                or f"フラグ進行後 summary: {flag_key}"
            )
            flag_header = self._build_summary_header(flag_label, flag_key, label_style)
            body_layout.addLayout(flag_header)
            edit = RichTextEdit()
            edit.set_from_html(guide.get("summary", ""))
            edit.setFixedHeight(90)
            edit.setStyleSheet(text_style)
            edit.textChanged.connect(lambda key=flag_key, editor=edit: self._update_summary_count(key, editor))
            body_layout.addLayout(self._build_color_toolbar(edit))
            body_layout.addWidget(edit)
            self.flag_editors[flag_key] = edit
            self._update_summary_count(flag_key, edit)

        body_layout.addStretch()
        scroll.setWidget(body)
        main_layout.addWidget(scroll)

        self.footer_layout = QHBoxLayout()
        self.footer_layout.addStretch()
        self.cancel_button = QPushButton("キャンセル")
        self.cancel_button.clicked.connect(self.reject)
        self.footer_layout.addWidget(self.cancel_button)
        self.save_button = QPushButton("保存")
        self.save_button.clicked.connect(self.accept)
        self.footer_layout.addWidget(self.save_button)
        main_layout.addLayout(self.footer_layout)

        _apply_poENavi_editor_theme(
            self,
            title_label=self.title_label,
            cancel_button=self.cancel_button,
            save_button=self.save_button,
            muted_labels=(self.hint_label,),
        )
        self._update_summary_count("default", self.default_summary_edit)
        for key, editor in self.flag_editors.items():
            self._update_summary_count(key, editor)

    def _build_summary_header(self, title: str, key: str, label_style: str):
        header = QHBoxLayout()
        title_label = QLabel(title)
        title_label.setStyleSheet(label_style)
        header.addWidget(title_label)
        header.addStretch()
        count_label = QLabel("0文字")
        count_label.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        header.addWidget(count_label)
        self.summary_count_labels[key] = count_label
        return header

    def _update_summary_count(self, key: str, editor):
        label = self.summary_count_labels.get(key)
        if label is None:
            return
        count = len(editor.toPlainText())
        if count <= 80:
            color = "#aaaaaa"
        elif count <= 140:
            color = "#dddd44"
        else:
            color = "#ff8888"
        label.setText(f"{count}文字")
        label.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: {'bold' if count > 140 else 'normal'};")

    def _build_color_toolbar(self, editor):
        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)
        for color_code, color_name in self.COLORS:
            cbtn = QPushButton()
            cbtn.setFixedSize(22, 22)
            cbtn.setToolTip(f"{color_name} ({color_code})")
            cbtn.setStyleSheet(f"""
                QPushButton {{
                    background: {color_code};
                    border: 2px solid rgba(255,255,255,0.3);
                    border-radius: 3px;
                }}
                QPushButton:hover {{ border: 2px solid #ffffff; }}
            """)
            cbtn.clicked.connect(lambda checked, e=editor, c=color_code: self._apply_color_to(e, c))
            toolbar.addWidget(cbtn)

        reset_color_btn = QPushButton("✕")
        reset_color_btn.setFixedSize(22, 22)
        reset_color_btn.setToolTip("色をリセット")
        reset_color_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(40,40,40,200); color: #888;
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; font-size: 11px;
            }}
            QPushButton:hover {{ background: rgba(80,80,80,200); }}
        """)
        reset_color_btn.clicked.connect(lambda checked, e=editor: self._reset_color(e))
        toolbar.addWidget(reset_color_btn)
        toolbar.addStretch()
        return toolbar

    def _apply_color_to(self, editor, color: str):
        from PySide6.QtGui import QTextCharFormat, QColor
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        cursor.mergeCharFormat(fmt)

    def _reset_color(self, editor):
        from PySide6.QtGui import QTextCharFormat, QColor
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(POENAVI_DIALOG_THEME.text))
        cursor.mergeCharFormat(fmt)

    def apply_to_entry(self, entry: dict) -> dict:
        result = entry if isinstance(entry, dict) else {}
        if "default" not in result or not isinstance(result.get("default"), dict):
            result = {"default": dict(result) if result else {}, "flags": {}}
        if "flags" not in result or not isinstance(result.get("flags"), dict):
            result["flags"] = {}

        default_summary = self.default_summary_edit.to_storage_html()
        if default_summary:
            result["default"]["summary"] = default_summary
        else:
            result["default"].pop("summary", None)

        for flag_key, edit in self.flag_editors.items():
            if flag_key not in result["flags"] or not isinstance(result["flags"].get(flag_key), dict):
                result["flags"][flag_key] = {}
            summary = edit.to_storage_html()
            if summary:
                result["flags"][flag_key]["summary"] = summary
            else:
                result["flags"][flag_key].pop("summary", None)
        return result


class Act2RouteGuideEditorDialog(QDialog):
    """PoE2 Act 2終端エリアの3つの遷移先ガイドをまとめて編集する。"""

    _RICH_FIELDS = (
        ("layout", "🗺️ レイアウト情報", 125),
        ("tips", "💡 Tips / 注意点", 90),
        ("summary", "📝 要約版ガイド", 100),
    )

    def __init__(
        self,
        parent,
        zone_name: str,
        zone_id: str,
        base_guide: dict,
        route_guides: dict,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Act2 分岐ガイド編集 — {zone_name}")
        self.resize(700, 760)
        self.zone_id = zone_id
        self.base_guide = deepcopy(base_guide) if isinstance(base_guide, dict) else {}
        self._existing_route_guides = (
            deepcopy(route_guides) if isinstance(route_guides, dict) else {}
        )
        self.pattern_editors = {}
        self._normalized_base = self._normalize_guide(self.base_guide)

        layout = QVBoxLayout(self)
        self.title_label = QLabel(f"Act2 分岐ガイド編集 — {zone_name}")
        layout.addWidget(self.title_label)
        self.hint_label = QLabel(
            "この終端を攻略した後、次に向かう系統ごとの本文・みにナビ・"
            "読み上げを編集します。未変更項目は通常ガイドを継承します。"
        )
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        self.tabs = QTabWidget()
        for route_key in act2_route_guide_options(zone_id):
            self.tabs.addTab(
                self._build_pattern_tab(route_key),
                f"次: {ACT2_ROUTE_LABELS[route_key]}",
            )
        layout.addWidget(self.tabs)

        footer = QHBoxLayout()
        footer.addStretch()
        self.cancel_button = QPushButton("キャンセル")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        self.save_button = QPushButton("保存")
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self.accept)
        footer.addWidget(self.save_button)
        layout.addLayout(footer)

        _apply_poENavi_editor_theme(
            self,
            title_label=self.title_label,
            cancel_button=self.cancel_button,
            save_button=self.save_button,
            muted_labels=(self.hint_label,),
        )

    @staticmethod
    def _normalize_rich_text(value) -> str:
        editor = RichTextEdit()
        editor.set_from_html(value if isinstance(value, str) else "")
        result = editor.to_storage_html()
        editor.deleteLater()
        return result

    @classmethod
    def _normalize_guide(cls, guide: dict) -> dict:
        mini_navi = guide.get("mini_navi", {})
        if not isinstance(mini_navi, dict):
            mini_navi = {}
        return {
            "objective": str(guide.get("objective", "") or "").strip(),
            "layout": cls._normalize_rich_text(guide.get("layout", "")),
            "tips": cls._normalize_rich_text(guide.get("tips", "")),
            "summary": cls._normalize_rich_text(guide.get("summary", "")),
            "mini_navi": {
                "text": cls._normalize_rich_text(mini_navi.get("text", "")),
                "voice_text": str(mini_navi.get("voice_text", "") or "").strip(),
            },
        }

    def _merged_pattern(self, route_key: str) -> dict:
        result = deepcopy(self.base_guide)
        override = self._existing_route_guides.get(route_key, {})
        if not isinstance(override, dict):
            return result
        result.update(deepcopy(override))
        base_mini = self.base_guide.get("mini_navi", {})
        override_mini = override.get("mini_navi", {})
        if isinstance(base_mini, dict) and isinstance(override_mini, dict):
            result["mini_navi"] = {**base_mini, **override_mini}
        return result

    def _build_pattern_tab(self, route_key: str) -> QWidget:
        pattern = self._merged_pattern(route_key)
        mini_navi = pattern.get("mini_navi", {})
        if not isinstance(mini_navi, dict):
            mini_navi = {}

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body_layout = QVBoxLayout(body)

        destination = QLabel(
            f"次の案内先: {ACT2_ROUTE_LABELS[route_key]}"
        )
        destination.setProperty("uiRole", "sectionTitle")
        body_layout.addWidget(destination)

        body_layout.addWidget(QLabel("📋 目標 / やること"))
        objective = QTextEdit()
        objective.setPlainText(pattern.get("objective", ""))
        objective.setFixedHeight(75)
        body_layout.addWidget(objective)

        editors = {"objective": objective}
        for key, label, height in self._RICH_FIELDS:
            body_layout.addWidget(QLabel(label))
            editor = RichTextEdit()
            editor.set_from_html(pattern.get(key, ""))
            editor.setFixedHeight(height)
            body_layout.addWidget(editor)
            editors[key] = editor

        body_layout.addWidget(QLabel("🧭 みにナビ本文"))
        mini_text = RichTextEdit()
        mini_text.set_from_html(mini_navi.get("text", ""))
        mini_text.setFixedHeight(115)
        body_layout.addWidget(mini_text)
        editors["mini_text"] = mini_text

        body_layout.addWidget(QLabel("🔊 読み上げ文"))
        voice_text = QTextEdit()
        voice_text.setPlainText(mini_navi.get("voice_text", ""))
        voice_text.setFixedHeight(105)
        body_layout.addWidget(voice_text)
        editors["voice_text"] = voice_text

        body_layout.addStretch()
        scroll.setWidget(body)
        self.pattern_editors[route_key] = editors
        return scroll

    def route_guides(self) -> dict:
        """通常ガイドとの差分だけを、遷移先キーごとに返す。"""
        result = {}
        editable_top = {"objective", "layout", "tips", "summary", "mini_navi"}
        for route_key, editors in self.pattern_editors.items():
            existing = self._existing_route_guides.get(route_key, {})
            variant = {
                key: deepcopy(value)
                for key, value in existing.items()
                if key not in editable_top
            } if isinstance(existing, dict) else {}

            current = {
                "objective": editors["objective"].toPlainText().strip(),
                "layout": editors["layout"].to_storage_html(),
                "tips": editors["tips"].to_storage_html(),
                "summary": editors["summary"].to_storage_html(),
            }
            for key, value in current.items():
                if value != self._normalized_base[key]:
                    variant[key] = value

            current_mini = {
                "text": editors["mini_text"].to_storage_html(),
                "voice_text": editors["voice_text"].toPlainText().strip(),
            }
            base_mini = self._normalized_base["mini_navi"]
            existing_mini = existing.get("mini_navi", {}) if isinstance(existing, dict) else {}
            mini_variant = {
                key: deepcopy(value)
                for key, value in existing_mini.items()
                if key not in {"text", "voice_text"}
            } if isinstance(existing_mini, dict) else {}
            for key, value in current_mini.items():
                if value != base_mini[key]:
                    mini_variant[key] = value
            if mini_variant:
                variant["mini_navi"] = mini_variant

            if variant:
                result[route_key] = variant
        return result


class LeagueBonusRewardEditorDialog(QDialog):
    """PoE2エリア単位のリーグ固定報酬を編集する。"""

    def __init__(self, parent, zone_name: str, current_reward):
        super().__init__(parent)
        self.setWindowTitle(f"固定報酬編集 — {zone_name}")
        self.resize(520, 190)
        self.setStyleSheet(Styles.MAIN_WINDOW)

        layout = QVBoxLayout(self)
        title = QLabel(LEAGUE_BONUS_REWARD_LABEL)
        title.setStyleSheet(
            "color:#8ff0b4; font-size:13px; font-weight:bold;"
        )
        layout.addWidget(title)

        note = QLabel(
            "パッチ0.5.4の実績を参考表示します。空欄で保存すると、このエリアでは非表示になります。"
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#aaaaaa; font-size:11px;")
        layout.addWidget(note)

        reward = normalize_league_bonus_reward(current_reward)
        self.reward_edit = QLineEdit(reward["text"] if reward else "")
        self.reward_edit.setObjectName("leagueBonusRewardEdit")
        self.reward_edit.setPlaceholderText("例: 変成のオーブ")
        layout.addWidget(self.reward_edit)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel_button = QPushButton("キャンセル")
        cancel_button.clicked.connect(self.reject)
        save_button = QPushButton("保存")
        save_button.setProperty("buttonRole", "primary")
        save_button.clicked.connect(self.accept)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)
        apply_dialog_theme(self, POENAVI_DIALOG_THEME)

    def reward_text(self) -> str:
        return self.reward_edit.text().strip()


class MiniNaviEditorDialog(QDialog):
    """PoE1／PoE2のガイド構造を共通編集する、みになびダイアログ。"""

    COLORS = GuideEditorDialog.COLORS

    def __init__(
        self,
        parent,
        zone_name: str,
        sections: list[dict],
        *,
        show_direction: bool = True,
        show_voice_text: bool = False,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"みになび編集 — {zone_name}")
        self.resize(520, 560)
        self.setStyleSheet(Styles.MAIN_WINDOW)
        self.sections = sections
        self.show_direction = show_direction
        self.show_voice_text = show_voice_text
        self.section_editors = []

        main_layout = QVBoxLayout(self)

        text_style = f"""
            QTextEdit {{
                background: rgba(26,26,26,200); color: {Styles.TEXT_COLOR};
                border: 1px solid rgba(176,255,123,0.3); border-radius: 4px;
                padding: 6px; font-size: 12px;
                font-family: "MS Gothic", "Yu Gothic", "Meiryo", monospace;
            }}
        """
        label_style = f"color: {Styles.TEXT_COLOR}; font-size: 12px; font-weight: bold;"
        radio_style = f"""
            QRadioButton {{
                color: {Styles.TEXT_COLOR}; font-size: 20px;
                padding: 6px 10px;
                background: rgba(40,40,40,180);
                border: 1px solid rgba(176,255,123,0.2);
                border-radius: 4px;
                min-width: 36px; min-height: 28px;
            }}
            QRadioButton:checked {{
                background: rgba(176,255,123,0.2);
                border: 2px solid {Styles.TEXT_COLOR};
            }}
            QRadioButton:hover {{ background: rgba(80,80,80,200); }}
            QRadioButton::indicator {{ width: 0; height: 0; }}
        """

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; }")
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setSpacing(10)

        for section in self.sections:
            box = QGroupBox(section["title"])
            box.setStyleSheet(f"""
                QGroupBox {{ color: {Styles.TEXT_COLOR}; border: 1px solid rgba(176,255,123,0.3);
                    border-radius: 4px; margin-top: 8px; font-size: 11px; font-weight: bold; }}
                QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 0 5px; }}
            """)
            layout = QVBoxLayout(box)
            layout.setSpacing(6)

            guide = section.get("guide", {}) if isinstance(section.get("guide"), dict) else {}
            mini = guide.get("mini_navi", {}) if isinstance(guide, dict) else {}
            if not isinstance(mini, dict):
                mini = {"text": str(mini)} if mini else {}

            direction_group = None
            if self.show_direction:
                dir_label = QLabel("🧭 基本方向")
                dir_label.setStyleSheet(label_style)
                layout.addWidget(dir_label)
                dir_grid = QGridLayout()
                dir_grid.setSpacing(2)
                direction_group = QButtonGroup(self)
                directions = [
                    (0, 0, "↖", "nw"), (0, 1, "↑", "n"), (0, 2, "↗", "ne"),
                    (1, 0, "←", "w"),  (1, 1, "—", "none"), (1, 2, "→", "e"),
                    (2, 0, "↙", "sw"), (2, 1, "↓", "s"), (2, 2, "↘", "se"),
                ]
                allow_inherit = not (
                    section.get("kind") == "default"
                    or (
                        section.get("kind") == "visit"
                        and section.get("visit") == 1
                        and not section.get("route")
                    )
                )
                if allow_inherit:
                    directions.append((1, 3, "同上", "inherit"))
                current_dir = mini.get("direction", guide.get("direction", "inherit" if allow_inherit else "none"))
                for row, col, label, value in directions:
                    rb = QRadioButton(label)
                    rb.setStyleSheet(radio_style if label != "同上" else f"""
                        QRadioButton {{ color: {Styles.TEXT_COLOR}; font-size: 11px; padding: 6px 8px;
                            background: rgba(40,40,40,180); border: 1px solid rgba(176,255,123,0.2);
                            border-radius: 4px; min-width: 36px; min-height: 28px; }}
                        QRadioButton:checked {{ background: rgba(176,255,123,0.2); border: 2px solid {Styles.TEXT_COLOR}; }}
                        QRadioButton:hover {{ background: rgba(80,80,80,200); }}
                        QRadioButton::indicator {{ width: 0; height: 0; }}
                    """)
                    rb.setProperty("dir_value", value)
                    if value == current_dir:
                        rb.setChecked(True)
                    direction_group.addButton(rb)
                    dir_grid.addWidget(rb, row, col, Qt.AlignCenter)
                layout.addLayout(dir_grid)

            text_header = QHBoxLayout()
            text_label = QLabel("みになび本文")
            text_label.setStyleSheet(label_style)
            text_header.addWidget(text_label)
            text_header.addStretch()
            count_label = QLabel("0文字")
            count_label.setStyleSheet("color: #aaaaaa; font-size: 11px;")
            text_header.addWidget(count_label)
            layout.addLayout(text_header)

            editor = RichTextEdit()
            editor.set_from_html(mini.get("text", ""))
            editor.setFixedHeight(90)
            editor.setStyleSheet(text_style)
            editor.textChanged.connect(lambda e=editor, l=count_label: self._update_count(e, l))
            layout.addLayout(self._build_color_toolbar(editor))
            layout.addWidget(editor)
            self._update_count(editor, count_label)

            voice_editor = None
            if self.show_voice_text:
                voice_label = QLabel("読み上げ文")
                voice_label.setStyleSheet(label_style)
                layout.addWidget(voice_label)
                voice_editor = QTextEdit()
                voice_editor.setPlainText(mini.get("voice_text", ""))
                voice_editor.setFixedHeight(75)
                voice_editor.setStyleSheet(text_style)
                layout.addWidget(voice_editor)

            body_layout.addWidget(box)
            self.section_editors.append({
                "section": section,
                "editor": editor,
                "direction": direction_group,
                "voice_editor": voice_editor,
            })

        body_layout.addStretch()
        scroll.setWidget(body)
        main_layout.addWidget(scroll)

        button_row = QHBoxLayout()
        button_row.addStretch()
        cancel_btn = QPushButton("キャンセル")
        cancel_btn.setStyleSheet(Styles.BUTTON)
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(cancel_btn)
        save_btn = QPushButton("保存")
        save_btn.setStyleSheet(Styles.BUTTON)
        save_btn.clicked.connect(self.accept)
        button_row.addWidget(save_btn)
        main_layout.addLayout(button_row)

    def _update_count(self, editor, label):
        count = len(editor.toPlainText())
        if count <= 80:
            color = "#aaaaaa"
        elif count <= 140:
            color = "#dddd44"
        else:
            color = "#ff8888"
        label.setText(f"{count}文字")
        label.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: {'bold' if count > 140 else 'normal'};")

    def _build_color_toolbar(self, editor):
        toolbar = QHBoxLayout()
        toolbar.setSpacing(4)
        for color_code, color_name in self.COLORS:
            cbtn = QPushButton()
            cbtn.setFixedSize(22, 22)
            cbtn.setToolTip(f"{color_name} ({color_code})")
            cbtn.setStyleSheet(f"""
                QPushButton {{ background: {color_code}; border: 2px solid rgba(255,255,255,0.3); border-radius: 3px; }}
                QPushButton:hover {{ border: 2px solid #ffffff; }}
            """)
            cbtn.clicked.connect(lambda checked, e=editor, c=color_code: self._apply_color_to(e, c))
            toolbar.addWidget(cbtn)
        reset_btn = QPushButton("✕")
        reset_btn.setFixedSize(22, 22)
        reset_btn.setToolTip("色をリセット")
        reset_btn.setStyleSheet(f"""
            QPushButton {{ background: rgba(40,40,40,200); color: #888;
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; font-size: 11px; }}
            QPushButton:hover {{ background: rgba(80,80,80,200); }}
        """)
        reset_btn.clicked.connect(lambda checked, e=editor: self._reset_color(e))
        toolbar.addWidget(reset_btn)
        toolbar.addStretch()
        return toolbar

    def _apply_color_to(self, editor, color: str):
        from PySide6.QtGui import QTextCharFormat, QColor
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        cursor.mergeCharFormat(fmt)

    def _reset_color(self, editor):
        from PySide6.QtGui import QTextCharFormat, QColor
        cursor = editor.textCursor()
        if not cursor.hasSelection():
            return
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(Styles.TEXT_COLOR))
        cursor.mergeCharFormat(fmt)

    def apply_to_sections(self):
        for item in self.section_editors:
            guide = item["section"].get("guide")
            if not isinstance(guide, dict):
                continue
            text = item["editor"].to_storage_html()
            existing_mini = guide.get("mini_navi")
            voice_editor = item.get("voice_editor")
            replaced_keys = {"text", "direction"}
            if voice_editor is not None:
                replaced_keys.add("voice_text")
            preserved_mini = (
                {
                    key: value
                    for key, value in existing_mini.items()
                    if key not in replaced_keys
                }
                if isinstance(existing_mini, dict)
                else {}
            )
            if voice_editor is not None:
                voice_text = voice_editor.toPlainText().strip()
                if voice_text:
                    preserved_mini["voice_text"] = voice_text
            if item["direction"] is None:
                if text:
                    preserved_mini["text"] = text
                if preserved_mini:
                    guide["mini_navi"] = preserved_mini
                else:
                    guide.pop("mini_navi", None)
                continue
            checked = item["direction"].checkedButton()
            direction = checked.property("dir_value") if checked else "none"
            # みになび編集画面の「基本方向」は、通常ガイド側の方向にも同期する。
            # 「同上」は方向を明示保存せず、通常ガイド/1回目側の方向へフォールバックさせる。
            if direction == "inherit":
                guide.pop("direction", None)
                if text:
                    preserved_mini["text"] = text
                if preserved_mini:
                    guide["mini_navi"] = preserved_mini
                else:
                    guide.pop("mini_navi", None)
            else:
                # 特に本文0文字の2回目ガイドでは、mini_navi.directionだけだと別の編集/保存経路で
                # 方向変更が保存されていないように見えるため、セクション本体のdirectionも正とする。
                guide["direction"] = direction
                if text or direction != "none":
                    preserved_mini.update({"text": text, "direction": direction})
                    guide["mini_navi"] = preserved_mini
                elif preserved_mini:
                    guide["mini_navi"] = preserved_mini
                else:
                    guide.pop("mini_navi", None)


class GemShopSearchTermOverridesDialog(QWidget):
    """ショップ検索用の短縮語上書きを一覧で確認・編集する。"""

    def __init__(self, parent=None, term_overrides=None, theme: DialogTheme | None = None):
        super().__init__(parent)
        self.theme = theme
        if self.theme is not None:
            self.setProperty("density", "compact")
        self._gem_names_en = load_gem_names_en()
        self._automatic_terms = build_unique_gem_search_terms(self._gem_names_en, minimum_length=4)
        self._term_overrides = dict(term_overrides or {})
        self._term_edits = {}
        self._row_by_gem_key = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        hint = QLabel(
            "ジェム取得支援機能において自動で生成するジェムのRegexについて、カスタマイズができます。"
            "上書き欄が空欄なら自動短縮語を使います。"
            "上書きは正式名に含まれる、他ジェムと重複しない4文字以上の語だけ保存できます。"
        )
        hint.setWordWrap(True)
        if self.theme is not None:
            hint.setProperty("uiRole", "muted")
        else:
            hint.setStyleSheet(f"color: {Styles.TEXT_COLOR}; font-size: 11px;")
        layout.addWidget(hint)

        filters = QHBoxLayout()
        filters.addWidget(QLabel("絞り込み:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("正式名・自動短縮語・上書き短縮語を検索")
        self.search_edit.textChanged.connect(self._apply_filter)
        filters.addWidget(self.search_edit, stretch=1)
        self.changed_only_checkbox = QCheckBox("変更済みのみ")
        self.changed_only_checkbox.toggled.connect(self._apply_filter)
        filters.addWidget(self.changed_only_checkbox)
        self.reset_all_button = QPushButton("すべて自動へ戻す")
        if self.theme is not None:
            self.reset_all_button.setProperty("buttonRole", "danger")
        self.reset_all_button.clicked.connect(self._reset_all_overrides)
        filters.addWidget(self.reset_all_button)
        layout.addLayout(filters)

        table = QTableWidget(len(self._gem_names_en), 3)
        table.setHorizontalHeaderLabels(["正式名", "自動短縮語", "上書き短縮語"])
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.setColumnWidth(0, 279)
        table.setColumnWidth(1, 130)
        table.setColumnWidth(2, 150)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Interactive)
        if self.theme is None:
            table.setStyleSheet("""
                QTableWidget { background: #1a1a1a; color: #e9ffbd; gridline-color: #454545; }
                QTableWidget::item { padding: 4px; }
                QTableWidget::item:alternate { background: #202020; }
                QHeaderView::section { background: #29351e; color: #b0ff7b; padding: 5px; border: 1px solid #537336; }
            """)
        self._table = table

        for row, (gem_key, gem_name) in enumerate(sorted(self._gem_names_en.items(), key=lambda item: item[1])):
            name_item = QTableWidgetItem(gem_name)
            name_item.setData(Qt.UserRole, gem_key)
            table.setItem(row, 0, name_item)
            table.setItem(row, 1, QTableWidgetItem(self._automatic_terms.get(gem_key, "")))
            term_edit = QLineEdit(self._term_overrides.get(gem_key, ""))
            term_edit.setPlaceholderText("空欄: 自動")
            term_edit.textChanged.connect(self._apply_filter)
            table.setCellWidget(row, 2, term_edit)
            self._term_edits[gem_key] = term_edit
            self._row_by_gem_key[gem_key] = row
            table.setRowHeight(
                row,
                max(self.theme.compact_row_height, 28) if self.theme else 28,
            )
        layout.addWidget(table)
        self._apply_filter()

    def get_term_overrides(self) -> dict[str, str]:
        valid_overrides, _ = self._collect_term_overrides()
        return valid_overrides

    def _collect_term_overrides(self) -> tuple[dict[str, str], list[str]]:
        valid_overrides = {}
        invalid_names = []
        for gem_key, term_edit in self._term_edits.items():
            term = term_edit.text().strip()
            if not term:
                continue
            valid_term = validate_gem_shop_search_term_override(
                gem_key,
                term,
                self._gem_names_en,
                minimum_length=4,
            )
            if valid_term is None:
                invalid_names.append(self._gem_names_en[gem_key])
            else:
                valid_overrides[gem_key] = valid_term
        return valid_overrides, invalid_names

    def validate_term_overrides(self) -> bool:
        _, invalid_names = self._collect_term_overrides()
        if invalid_names:
            QMessageBox.warning(
                self,
                "短縮語を確認してください",
                "次の短縮語は保存できません。正式名に含まれる、他ジェムと重複しない4文字以上の語を入力してください。\n\n"
                + "、".join(invalid_names[:10]),
            )
            return False
        return True

    def _apply_filter(self):
        query = self.search_edit.text().strip().casefold()
        changed_only = self.changed_only_checkbox.isChecked()
        for gem_key, row in self._row_by_gem_key.items():
            override = self._term_edits[gem_key].text().strip()
            searchable = " ".join((
                self._gem_names_en[gem_key],
                self._automatic_terms.get(gem_key, ""),
                override,
            )).casefold()
            visible = (not query or query in searchable) and (not changed_only or bool(override))
            self._table.setRowHidden(row, not visible)

    def _reset_all_overrides(self):
        answer = QMessageBox.question(
            self,
            "すべて自動へ戻す",
            "すべての上書き短縮語を空欄に戻します。設定を保存するまで変更は反映されません。",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        for term_edit in self._term_edits.values():
            term_edit.clear()
        self._apply_filter()


class SettingsDialog(QDialog):
    @staticmethod
    def _style_sheet():
        return build_dialog_stylesheet(POENAVI_DIALOG_THEME)

    def __init__(
        self,
        parent=None,
        current_config=None,
        update_check_callback=None,
        guide_progress_reset_callback=None,
        guide_preview_callback=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("設定")
        self.resize(630, 600)
        self.setObjectName("settingsDialog")
        self.theme = POENAVI_DIALOG_THEME
        apply_dialog_theme(self, self.theme)
        
        self.current_config = current_config or {}
        self.update_check_callback = update_check_callback
        self.guide_progress_reset_callback = guide_progress_reset_callback
        self.guide_preview_callback = guide_preview_callback
        self.hotkeys = self.current_config.get("hotkeys", {
            "start_stop": "F7",
            "reset": "F8",
            "lap": "none",
            "undo_lap": "none",
            "click_through": "F6",
            "logout": "none",
            "exit": "F5",
            "monastery": "F12",
            "search_string_test": "F4",
            "poetore_capture": "alt+d",
            POETORE_CAPTURE_CHAT: DEFAULT_POETORE_CAPTURE_CHAT,
            "poetore_auto_hide": "ctrl+d",
            "poetore_close": "alt+w",
            POETORE_CLOSE_CHAT: "none",
            "map_check": "alt+f",
            "gem_shop_search": "F2",
            "cheat_sheets_toggle": "shift+space",
        })
        self.poe_version = self.current_config.get("poe_version", POE1)
        self.poe_version_mode = self.current_config.get("poe_version_mode", "ask")
        zone_master_data = load_zone_master_data()
        self.zone_data_by_version = zone_master_data["zone_data_by_version"]
        self.town_zones_by_version = zone_master_data["town_zones_by_version"]
        self._initial_zone_data_by_version = deepcopy(self.zone_data_by_version)
        self._initial_town_zones_by_version = deepcopy(self.town_zones_by_version)
        self.zone_data_changed = False
        self.guide_data_changed = False
        self.zone_data = self.zone_data_by_version.get(self.poe_version, {})
        self.guide_data = load_guide_data(self.poe_version)
        
        self.setup_ui()
        dev_probe_zone_id = "act1_area1" if self.poe_version == POE1 else "poe2_"
        if _guide_dev_editor_enabled(self.poe_version, dev_probe_zone_id):
            self.resize(860, 600)
        
    def setup_ui(self):
        theme = self.theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.title_label = QLabel("設定")
        self.title_label.setProperty("uiRole", "title")
        layout.addWidget(self.title_label)
        
        # タブ切り替え
        tabs = QTabWidget()
        
        # ── Tab 1: General ──
        general_tab = QScrollArea()
        general_tab.setWidgetResizable(True)
        general_content = QWidget()
        general_layout = QVBoxLayout(general_content)
        general_tab.setWidget(general_content)
        
        # 共通スタイル
        group_style = ""
        checkbox_style = ""
        combo_style = ""
        
        # ━━━━━ 1. PoE ログファイル ━━━━━
        log_group = QGroupBox("PoE ログファイル")
        log_group.setStyleSheet(group_style)
        log_layout = QVBoxLayout(log_group)

        self.log_path_edits = {
            POE1: QLineEdit(self.current_config.get("client_log_paths", {}).get(POE1, "")),
            POE2: QLineEdit(self.current_config.get("client_log_paths", {}).get(POE2, "")),
        }
        for version, label_text in ((POE1, "PoE1ログファイル:"), (POE2, "PoE2ログファイル:")):
            row = QHBoxLayout()
            label = QLabel(label_text)
            label.setStyleSheet(f"color: {theme.text}; font-size: 13px;")
            row.addWidget(label)
            edit = self.log_path_edits[version]
            edit.setPlaceholderText("C:\\Program Files (x86)\\...\\logs\\Client.txt")
            edit.setStyleSheet(f"""
                QLineEdit {{ 
                    background: #151A15; color: {theme.text};
                    border: 1px solid #596359; border-radius: 4px; padding: 5px; font-size: 13px;
                }}
            """)
            row.addWidget(edit)
            browse_btn = QPushButton("参照")
            browse_btn.setStyleSheet(Styles.BUTTON)
            browse_btn.clicked.connect(lambda checked, v=version: self.browse_log_file(v))
            row.addWidget(browse_btn)
            log_layout.addLayout(row)

        general_layout.addWidget(log_group)

        # ━━━━━ 起動設定 ━━━━━
        startup_group = QGroupBox("起動設定")
        startup_group.setStyleSheet(group_style)
        startup_layout = QVBoxLayout(startup_group)

        version_label = QLabel("PoEバージョン")
        version_label.setStyleSheet(f"color: {theme.text}; font-size: 13px; font-weight: 600;")
        startup_layout.addWidget(version_label)

        self.poe_version_group = QButtonGroup(self)
        self.poe_version_radios = {}
        radio_style = ""
        for version in POE_VERSION_ORDER:
            radio = QRadioButton(get_poe_label(version))
            radio.setChecked(version == self.poe_version)
            radio.toggled.connect(lambda checked, v=version: self._on_poe_version_changed(v, checked))
            radio.setStyleSheet(radio_style)
            startup_layout.addWidget(radio)
            self.poe_version_group.addButton(radio)
            self.poe_version_radios[version] = radio

        app_mode_label = QLabel("起動モード")
        app_mode_label.setStyleSheet(f"color: {theme.text}; font-size: 13px; font-weight: 600;")
        startup_layout.addWidget(app_mode_label)
        startup_config = self.current_config.get("startup")
        if not isinstance(startup_config, dict):
            startup_config = {}
        preferred_mode = normalize_app_mode(
            startup_config.get("preferred_mode", POENAVI_MODE)
        )
        self.app_mode_group = QButtonGroup(self)
        self.app_mode_radios = {}
        for mode, label in (
            (POENAVI_MODE, "ぽえなび"),
            (POETORE_MODE, "ぽえとれ"),
        ):
            radio = QRadioButton(label)
            radio.setChecked(mode == preferred_mode)
            radio.setStyleSheet(radio_style)
            startup_layout.addWidget(radio)
            self.app_mode_group.addButton(radio)
            self.app_mode_radios[mode] = radio

        self.skip_startup_selector_checkbox = QCheckBox("次回からこの設定で直接起動")
        self.skip_startup_selector_checkbox.setChecked(
            self.poe_version_mode in POE_VERSION_ORDER
            and not bool(startup_config.get("show_mode_selector", True))
        )
        Styles.apply_checkbox_style(self.skip_startup_selector_checkbox)
        startup_layout.addWidget(self.skip_startup_selector_checkbox)
        self.startup_change_note = QLabel(
            "PoEバージョン・起動モードの変更は、次回起動時から適用されます。"
        )
        self.startup_change_note.setWordWrap(True)
        self.startup_change_note.setStyleSheet(
            f"color: {theme.muted_text}; font-size: 13px;"
        )
        startup_layout.addWidget(self.startup_change_note)
        general_layout.addWidget(startup_group)
        self._refresh_app_mode_availability()
        
        # ━━━━━ 2. ホットキー ━━━━━
        group = QGroupBox("ホットキー")
        group.setStyleSheet(group_style)
        group_layout = QVBoxLayout(group)
        
        hotkey_hint = QLabel("※ DeleteまたはBackspaceで解除できます")
        hotkey_hint.setStyleSheet(f"color: {theme.muted_text}; font-size: 13px;")
        group_layout.addWidget(hotkey_hint)
        
        h_layout1 = QHBoxLayout()
        h_layout1.addWidget(QLabel("開始/停止:"))
        self.start_stop_btn = HotkeyButton(self.hotkeys.get("start_stop", "F1"))
        h_layout1.addWidget(self.start_stop_btn)
        group_layout.addLayout(h_layout1)
        
        h_layout2 = QHBoxLayout()
        h_layout2.addWidget(QLabel("リセット:"))
        self.reset_btn = HotkeyButton(self.hotkeys.get("reset", "F2"))
        h_layout2.addWidget(self.reset_btn)
        group_layout.addLayout(h_layout2)
        
        h_layout3 = QHBoxLayout()
        h_layout3.addWidget(QLabel("ラップ（次のAct）:"))
        self.lap_btn = HotkeyButton(self.hotkeys.get("lap", "none"))
        h_layout3.addWidget(self.lap_btn)
        group_layout.addLayout(h_layout3)
        
        h_layout4 = QHBoxLayout()
        h_layout4.addWidget(QLabel("ラップ取消:"))
        self.undo_lap_btn = HotkeyButton(self.hotkeys.get("undo_lap", "none"))
        h_layout4.addWidget(self.undo_lap_btn)
        group_layout.addLayout(h_layout4)
        
        h_layout5 = QHBoxLayout()
        h_layout5.addWidget(QLabel("クリックスルー:"))
        self.click_through_btn = HotkeyButton(self.hotkeys.get("click_through", "F6"))
        h_layout5.addWidget(self.click_through_btn)
        group_layout.addLayout(h_layout5)
        
        h_layout6 = QHBoxLayout()
        h_layout6.addWidget(QLabel("ログアウト（TCP切断）:"))
        self.logout_btn = HotkeyButton(self.hotkeys.get("logout", "none"))
        h_layout6.addWidget(self.logout_btn)
        group_layout.addLayout(h_layout6)

        h_layout_exit = QHBoxLayout()
        h_layout_exit.addWidget(QLabel("キャラクター選択へ戻る（/exit）:"))
        self.exit_btn = HotkeyButton(self.hotkeys.get("exit", "F5"))
        h_layout_exit.addWidget(self.exit_btn)
        group_layout.addLayout(h_layout_exit)

        self.monastery_row = QWidget()
        h_layout8 = QHBoxLayout(self.monastery_row)
        h_layout8.setContentsMargins(0, 0, 0, 0)
        h_layout8.addWidget(QLabel("修道院へ移動（/monastery）:"))
        self.monastery_btn = HotkeyButton(self.hotkeys.get("monastery", "F12"))
        h_layout8.addWidget(self.monastery_btn)
        group_layout.addWidget(self.monastery_row)

        h_layout9 = QHBoxLayout()
        h_layout9.addWidget(QLabel("検索文字列の貼り付け:"))
        self.search_string_test_btn = HotkeyButton(self.hotkeys.get("search_string_test", "F4"))
        h_layout9.addWidget(self.search_string_test_btn)
        group_layout.addLayout(h_layout9)

        h_layout10 = QHBoxLayout()
        h_layout10.addWidget(QLabel("ぽえとれ検索（操作モード）:"))
        self.poetore_capture_btn = AutoHideHotkeyWidget(
            self.hotkeys.get("poetore_capture", "alt+d"),
            theme=POENAVI_THEME,
            allow_no_modifier=True,
        )
        h_layout10.addWidget(self.poetore_capture_btn)
        group_layout.addLayout(h_layout10)

        self.poetore_capture_chat_row = QWidget()
        poetore_capture_chat_layout = QHBoxLayout(self.poetore_capture_chat_row)
        poetore_capture_chat_layout.setContentsMargins(0, 0, 0, 0)
        poetore_capture_chat_label = QLabel(f"{POETORE_CAPTURE_CHAT_LABEL}:")
        poetore_capture_chat_label.setToolTip(POETORE_CAPTURE_CHAT_TOOLTIP)
        poetore_capture_chat_layout.addWidget(poetore_capture_chat_label)
        self.poetore_capture_chat_btn = HotkeyButton(
            self.hotkeys.get(POETORE_CAPTURE_CHAT, DEFAULT_POETORE_CAPTURE_CHAT)
        )
        self.poetore_capture_chat_btn.setToolTip(POETORE_CAPTURE_CHAT_TOOLTIP)
        poetore_capture_chat_layout.addWidget(self.poetore_capture_chat_btn)
        group_layout.addWidget(self.poetore_capture_chat_row)

        poetore_auto_hide_layout = QHBoxLayout()
        poetore_auto_hide_layout.addWidget(QLabel("ぽえとれ検索（AUTO-HIDE）:"))
        self.poetore_auto_hide_btn = AutoHideHotkeyWidget(
            self.hotkeys.get("poetore_auto_hide", "ctrl+d"),
            theme=POENAVI_THEME,
        )
        poetore_auto_hide_layout.addWidget(self.poetore_auto_hide_btn)
        group_layout.addLayout(poetore_auto_hide_layout)

        poetore_close_layout = QHBoxLayout()
        poetore_close_layout.addWidget(QLabel("ぽえとれを閉じる:"))
        self.poetore_close_btn = HotkeyButton(
            self.hotkeys.get("poetore_close", "alt+w")
        )
        poetore_close_layout.addWidget(self.poetore_close_btn)
        group_layout.addLayout(poetore_close_layout)

        self.poetore_close_chat_row = QWidget()
        poetore_close_chat_layout = QHBoxLayout(self.poetore_close_chat_row)
        poetore_close_chat_layout.setContentsMargins(0, 0, 0, 0)
        poetore_close_chat_layout.addWidget(QLabel(f"{POETORE_CLOSE_CHAT_LABEL}:"))
        self.poetore_close_chat_btn = HotkeyButton(
            self.hotkeys.get(POETORE_CLOSE_CHAT, "none")
        )
        poetore_close_chat_layout.addWidget(self.poetore_close_chat_btn)
        group_layout.addWidget(self.poetore_close_chat_row)

        self.map_check_row = QWidget()
        map_check_layout = QHBoxLayout(self.map_check_row)
        map_check_layout.setContentsMargins(0, 0, 0, 0)
        map_check_layout.addWidget(QLabel("Map Modチェック:"))
        self.map_check_btn = HotkeyButton(self.hotkeys.get("map_check", "alt+f"))
        map_check_layout.addWidget(self.map_check_btn)
        group_layout.addWidget(self.map_check_row)

        self.gem_shop_search_settings = QWidget()
        gem_shop_search_settings_layout = QVBoxLayout(self.gem_shop_search_settings)
        gem_shop_search_settings_layout.setContentsMargins(0, 0, 0, 0)

        h_layout11 = QHBoxLayout()
        h_layout11.addWidget(QLabel("ジェムショップ検索（長押し）:"))
        self.gem_shop_search_btn = HotkeyButton(self.hotkeys.get("gem_shop_search", "F2"))
        h_layout11.addWidget(self.gem_shop_search_btn)
        gem_shop_search_settings_layout.addLayout(h_layout11)

        gem_search_hold_layout = QHBoxLayout()
        gem_search_hold_layout.addWidget(QLabel("ジェムショップ検索の長押し時間:"))
        self.gem_shop_search_hold_seconds_spin = QDoubleSpinBox()
        self.gem_shop_search_hold_seconds_spin.setRange(0.2, 2.0)
        self.gem_shop_search_hold_seconds_spin.setSingleStep(0.1)
        self.gem_shop_search_hold_seconds_spin.setDecimals(1)
        self.gem_shop_search_hold_seconds_spin.setSuffix(" 秒")
        self.gem_shop_search_hold_seconds_spin.setValue(
            self.current_config.get("gem_shop_search_hold_seconds", 0.4)
        )
        self.gem_shop_search_hold_seconds_spin.setStyleSheet(_spinbox_style(85))
        gem_search_hold_layout.addWidget(self.gem_shop_search_hold_seconds_spin)
        gem_search_hold_layout.addStretch()
        gem_shop_search_settings_layout.addLayout(gem_search_hold_layout)

        self.gem_shop_search_include_reward_purchases_cb = QCheckBox("報酬から選ばなかったジェムをRegexに含める")
        self.gem_shop_search_include_reward_purchases_cb.setChecked(
            self.current_config.get("gem_shop_search_include_reward_purchases", True)
        )
        Styles.apply_checkbox_style(self.gem_shop_search_include_reward_purchases_cb)
        gem_shop_search_settings_layout.addWidget(self.gem_shop_search_include_reward_purchases_cb)
        group_layout.addWidget(self.gem_shop_search_settings)
        h_layout12 = QHBoxLayout()
        h_layout12.addWidget(QLabel("Cheat sheets表示:"))
        self.cheat_sheets_toggle_btn = HotkeyButton(
            self.hotkeys.get("cheat_sheets_toggle", "shift+space")
        )
        h_layout12.addWidget(self.cheat_sheets_toggle_btn)
        group_layout.addLayout(h_layout12)
        
        self.logout_enabled_cb = QCheckBox("ログアウト機能を有効にする（TCP切断）")
        self.logout_enabled_cb.setChecked(self.current_config.get("logout_enabled", True))
        Styles.apply_checkbox_style(self.logout_enabled_cb)
        group_layout.addWidget(self.logout_enabled_cb)

        self.stash_tab_scroll_enabled_cb = QCheckBox(
            "Ctrl＋マウスホイールでスタッシュタブを切り替える"
        )
        self.stash_tab_scroll_enabled_cb.setChecked(
            self.current_config.get("stash_tab_scroll_enabled", True)
        )
        self.stash_tab_scroll_enabled_cb.setToolTip(
            "Awakened PoE Tradeと同じ補助機能です。スタッシュ内ではPoE本体の操作に任せ、\n"
            "カーソルがスタッシュ外にある時だけ左右キーを送信します。PoE1が最前面の時だけ有効です。"
        )
        Styles.apply_checkbox_style(self.stash_tab_scroll_enabled_cb)
        group_layout.addWidget(self.stash_tab_scroll_enabled_cb)

        general_layout.addWidget(group)
        
        # ━━━━━ 3. タイマー表示 ━━━━━
        timer_group = QGroupBox("タイマー表示")
        timer_group.setStyleSheet(group_style)
        timer_layout = QVBoxLayout(timer_group)
        
        # タイマーサイズ
        timer_size_row = QHBoxLayout()
        timer_size_label = QLabel("タイマーサイズ:")
        timer_size_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        timer_size_row.addWidget(timer_size_label)
        
        self.timer_size_combo = QComboBox()
        self.timer_size_combo.addItem("大", "large")
        self.timer_size_combo.addItem("中", "medium")
        self.timer_size_combo.addItem("小", "small")
        self.timer_size_combo.addItem("オフ", "off")
        self.timer_size_combo.setFixedWidth(100)
        self.timer_size_combo.setStyleSheet(combo_style)
        current_timer_size = self.current_config.get("timer_size", "large")
        idx = self.timer_size_combo.findData(current_timer_size)
        if idx >= 0:
            self.timer_size_combo.setCurrentIndex(idx)
        timer_size_row.addWidget(self.timer_size_combo)
        timer_size_row.addStretch()
        timer_layout.addLayout(timer_size_row)
        
        # リセット確認ダイアログ
        self.confirm_reset_cb = QCheckBox("タイマーリセット時に確認ダイアログを表示する")
        self.confirm_reset_cb.setChecked(self.current_config.get("confirm_reset", True))
        Styles.apply_checkbox_style(self.confirm_reset_cb)
        timer_layout.addWidget(self.confirm_reset_cb)
        
        general_layout.addWidget(timer_group)
        
        # ━━━━━ 4. ガイド表示 ━━━━━
        font_group = QGroupBox("ガイド表示")
        font_group.setStyleSheet(group_style)
        font_group_layout = QVBoxLayout(font_group)
        
        font_row = QHBoxLayout()
        font_label = QLabel("フォントサイズ:")
        font_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        font_row.addWidget(font_label)
        
        self.guide_font_spin = QSpinBox()
        self.guide_font_spin.setRange(8, 20)
        self.guide_font_spin.setValue(self.current_config.get("guide_font_size", 12))
        self.guide_font_spin.setSuffix(" px")
        self.guide_font_spin.setFixedWidth(100)
        self.guide_font_spin.setStyleSheet(_spinbox_style(width=80, height=30))
        font_row.addWidget(self.guide_font_spin)
        font_row.addStretch()
        font_group_layout.addLayout(font_row)
        
        # ルート選択
        poe1_only_tag_style = """
            QLabel {
                color: #111111;
                background: #b0ff7b;
                border-radius: 4px;
                padding: 2px 6px;
                font-size: 10px;
                font-weight: bold;
            }
        """
        self.poe1_route_act3_row_widget = QWidget()
        poe1_route_act3_row = QHBoxLayout(self.poe1_route_act3_row_widget)
        poe1_route_act3_row.setContentsMargins(0, 0, 0, 0)
        route_poe1_tag = QLabel("PoE1専用")
        route_poe1_tag.setStyleSheet(poe1_only_tag_style)
        poe1_route_act3_row.addWidget(route_poe1_tag)
        poe1_route_act3_label = QLabel("Act3 ルート:")
        poe1_route_act3_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        poe1_route_act3_row.addWidget(poe1_route_act3_label)
        self.poe1_route_act3_combo = QComboBox()
        self.poe1_route_act3_combo.addItem("通常ルート（図書館スキップ）", "standard")
        self.poe1_route_act3_combo.addItem("図書館寄り道ルート", "library_detour")
        self.poe1_route_act3_combo.setStyleSheet(combo_style)
        cur3 = ConfigManager.effective_poe1_route_act3(self.current_config)
        idx3 = self.poe1_route_act3_combo.findData(cur3)
        if idx3 >= 0:
            self.poe1_route_act3_combo.setCurrentIndex(idx3)
        poe1_route_act3_row.addWidget(self.poe1_route_act3_combo)
        poe1_route_act3_row.addStretch()
        font_group_layout.addWidget(self.poe1_route_act3_row_widget)
        
        self.poe1_route_act8_row_widget = QWidget()
        poe1_route_act8_row = QHBoxLayout(self.poe1_route_act8_row_widget)
        poe1_route_act8_row.setContentsMargins(0, 0, 0, 0)
        route_poe1_tag2 = QLabel("PoE1専用")
        route_poe1_tag2.setStyleSheet(poe1_only_tag_style)
        poe1_route_act8_row.addWidget(route_poe1_tag2)
        poe1_route_act8_label = QLabel("Act8 ルート:")
        poe1_route_act8_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        poe1_route_act8_row.addWidget(poe1_route_act8_label)
        self.poe1_route_act8_combo = QComboBox()
        self.poe1_route_act8_combo.addItem("通常ルート", "standard")
        self.poe1_route_act8_combo.addItem("隠れた裏道（The Hidden Underbelly）ルート", "underbelly")
        self.poe1_route_act8_combo.setStyleSheet(combo_style)
        cur8 = ConfigManager.effective_poe1_route_act8(self.current_config)
        idx8 = self.poe1_route_act8_combo.findData(cur8)
        if idx8 >= 0:
            self.poe1_route_act8_combo.setCurrentIndex(idx8)
        poe1_route_act8_row.addWidget(self.poe1_route_act8_combo)
        poe1_route_act8_row.addStretch()
        font_group_layout.addWidget(self.poe1_route_act8_row_widget)
        self._refresh_version_specific_controls()
        
        general_layout.addWidget(font_group)
        
        # ━━━━━ 5. マップ表示 ━━━━━
        map_group = QGroupBox("マップ表示")
        map_group.setStyleSheet(group_style)
        map_layout = QVBoxLayout(map_group)

        self.auto_open_map_check = QCheckBox("エリア移動時にマップレイアウトの拡大画像を自動で開く")
        Styles.apply_checkbox_style(self.auto_open_map_check)
        self.auto_open_map_check.setChecked(self.current_config.get("auto_open_map", False))
        map_layout.addWidget(self.auto_open_map_check)

        self.auto_position_map_check = QCheckBox("マップレイアウトの拡大画像を開く際、ぽえなびの隣に自動配置する")
        Styles.apply_checkbox_style(self.auto_position_map_check)
        self.auto_position_map_check.setChecked(self.current_config.get("auto_position_map", True))
        map_layout.addWidget(self.auto_position_map_check)

        general_layout.addWidget(map_group)

        self.voicevox_group = QGroupBox("VOICEVOX読み上げ")
        self.voicevox_group.setStyleSheet(group_style)
        voicevox_layout = QVBoxLayout(self.voicevox_group)
        voicevox_config = self.current_config.get("voicevox", {})
        if not isinstance(voicevox_config, dict):
            voicevox_config = {}
        self.voicevox_enabled_cb = QCheckBox("エリアのガイドをVOICEVOXで読み上げる")
        Styles.apply_checkbox_style(self.voicevox_enabled_cb)
        self.voicevox_enabled_cb.setChecked(voicevox_config.get("enabled", False))
        voicevox_layout.addWidget(self.voicevox_enabled_cb)
        for label_text, attr_name, key, minimum, maximum, default, step, decimals, suffix in (
            ("読み上げ速度:", "voicevox_speed_spin", "speed_scale", 0.5, 2.0, 1.2, 0.05, 2, " 倍"),
            (
                "読点の無音時間の長さ:",
                "voicevox_pause_length_spin",
                "pause_length_scale",
                0.0,
                2.0,
                1.5,
                0.05,
                2,
                " 倍",
            ),
            (
                "文末の無音時間の長さ:",
                "voicevox_post_phoneme_spin",
                "post_phoneme_length",
                0.0,
                1.5,
                0.3,
                0.01,
                2,
                " 秒",
            ),
            ("読み上げ音量:", "voicevox_volume_spin", "volume_scale", 0.0, 2.0, 1.0, 0.1, 1, " 倍"),
        ):
            row = QHBoxLayout()
            label = QLabel(label_text)
            label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
            row.addWidget(label)
            spin = QDoubleSpinBox()
            spin.setRange(minimum, maximum)
            spin.setSingleStep(step)
            spin.setDecimals(decimals)
            spin.setSuffix(suffix)
            spin.setValue(voicevox_config.get(key, default))
            spin.setStyleSheet(_spinbox_style(width=75))
            setattr(self, attr_name, spin)
            row.addWidget(spin)
            row.addStretch()
            voicevox_layout.addLayout(row)
        note = QLabel("VOICEVOXを起動してから使用してください。接続できない場合、読み上げだけをスキップします。")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {theme.muted_text}; font-size: 13px;")
        voicevox_layout.addWidget(note)
        self.voicevox_group.setVisible(self.poe_version == POE2)
        general_layout.addWidget(self.voicevox_group)
        
        # ━━━━━ 6. ウィンドウ設定 ━━━━━
        window_group = QGroupBox("ウィンドウ設定（本体）")
        window_group.setStyleSheet(group_style)
        window_layout = QVBoxLayout(window_group)
        window_layout.setSpacing(10)
        
        # 透過率
        opacity_row = QHBoxLayout()
        opacity_label = QLabel("透過率:")
        opacity_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        opacity_row.addWidget(opacity_label)

        from PySide6.QtWidgets import QSlider
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(5, 100)
        self.opacity_slider.setValue(self.current_config.get("window_opacity", 100))
        self.opacity_slider.setFixedWidth(200)
        self.opacity_slider.setStyleSheet(f"""
            QSlider::groove:horizontal {{ background: #555; height: 6px; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {theme.accent}; width: 16px; margin: -5px 0; border-radius: 8px; }}
        """)
        opacity_row.addWidget(self.opacity_slider)

        self.opacity_value_label = QLabel(f"{self.opacity_slider.value()}%")
        self.opacity_value_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        self.opacity_value_label.setFixedWidth(40)
        opacity_row.addWidget(self.opacity_value_label)
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_value_label.setText(f"{v}%"))
        opacity_row.addStretch()
        window_layout.addLayout(opacity_row)
        
        # 文字透過率
        text_opacity_row = QHBoxLayout()
        text_opacity_label = QLabel("文字透過率:")
        text_opacity_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        text_opacity_row.addWidget(text_opacity_label)

        from PySide6.QtWidgets import QSlider as _QSlider
        self.text_opacity_slider = _QSlider(Qt.Horizontal)
        self.text_opacity_slider.setRange(0, 100)
        self.text_opacity_slider.setValue(self.current_config.get("text_opacity", 100))
        self.text_opacity_slider.setFixedWidth(200)
        self.text_opacity_slider.setStyleSheet(f"""
            QSlider::groove:horizontal {{ background: #555; height: 6px; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {theme.accent}; width: 16px; margin: -5px 0; border-radius: 8px; }}
        """)
        text_opacity_row.addWidget(self.text_opacity_slider)

        self.text_opacity_value_label = QLabel(f"{self.text_opacity_slider.value()}%")
        self.text_opacity_value_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        self.text_opacity_value_label.setFixedWidth(40)
        text_opacity_row.addWidget(self.text_opacity_value_label)
        self.text_opacity_slider.valueChanged.connect(lambda v: self.text_opacity_value_label.setText(f"{v}%"))
        text_opacity_row.addStretch()
        window_layout.addLayout(text_opacity_row)
        
        # ウィンドウロック
        self.window_lock_check = QCheckBox("ウィンドウの移動・リサイズを禁止する")
        Styles.apply_checkbox_style(self.window_lock_check)
        self.window_lock_check.setChecked(self.current_config.get("window_locked", False))
        window_layout.addWidget(self.window_lock_check)

        topmost_row = QHBoxLayout()
        topmost_label = QLabel("前面表示:")
        topmost_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        topmost_row.addWidget(topmost_label)
        self.topmost_mode_combo = QComboBox()
        self.topmost_mode_combo.addItem(
            "PoEがアクティブな時だけ最前面", TOPMOST_POE_ONLY
        )
        self.topmost_mode_combo.addItem("常に最前面", TOPMOST_ALWAYS)
        self.topmost_mode_combo.addItem("最前面にしない", TOPMOST_NEVER)
        current_topmost_index = self.topmost_mode_combo.findData(
            topmost_mode_from_config(self.current_config)
        )
        self.topmost_mode_combo.setCurrentIndex(max(0, current_topmost_index))
        self.topmost_mode_combo.setFixedWidth(250)
        self.topmost_mode_combo.setStyleSheet(combo_style)
        topmost_row.addWidget(self.topmost_mode_combo)
        topmost_row.addStretch()
        window_layout.addLayout(topmost_row)
        
        # 右端配置チェックボックス
        self.snap_right_edge_cb = QCheckBox("起動時にモニター右端に配置")
        self.snap_right_edge_cb.setChecked(self.current_config.get("snap_to_right_edge", False))
        Styles.apply_checkbox_style(self.snap_right_edge_cb)
        window_layout.addWidget(self.snap_right_edge_cb)

        self.reset_window_position_on_startup_cb = QCheckBox(
            "起動時にウィンドウ位置を毎回初期化する"
        )
        self.reset_window_position_on_startup_cb.setChecked(
            self.current_config.get("reset_window_position_on_startup", False)
        )
        self.reset_window_position_on_startup_cb.setToolTip(
            "保存済みのサイズを維持し、起動するたびに指定モニターの右上へ戻します。"
        )
        Styles.apply_checkbox_style(self.reset_window_position_on_startup_cb)
        window_layout.addWidget(self.reset_window_position_on_startup_cb)
        
        # モニター選択
        monitor_row = QHBoxLayout()
        monitor_label = QLabel("起動時の配置先:")
        monitor_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        monitor_row.addWidget(monitor_label)
        self.monitor_combo = QComboBox()
        self.monitor_combo.setStyleSheet(combo_style)
        from PySide6.QtWidgets import QApplication
        screens = QApplication.screens()
        current_monitor = self.current_config.get("display_monitor", 0)
        for i, screen in enumerate(screens):
            geo = screen.geometry()
            name = f"モニター {i + 1}（{geo.width()}x{geo.height()}）"
            if screen == QApplication.primaryScreen():
                name += " [メイン]"
            self.monitor_combo.addItem(name, i)
        if 0 <= current_monitor < len(screens):
            self.monitor_combo.setCurrentIndex(current_monitor)
        monitor_row.addWidget(self.monitor_combo)
        monitor_row.addStretch()
        window_layout.addLayout(monitor_row)
        
        # チェックボックスとモニター選択の連動
        self._monitor_label = monitor_label
        def _update_monitor_enabled(_checked=False):
            enabled = (
                self.snap_right_edge_cb.isChecked()
                or self.reset_window_position_on_startup_cb.isChecked()
            )
            self.monitor_combo.setEnabled(enabled)
            self._monitor_label.setStyleSheet(
                f"color: {self.theme.text}; font-size: 12px;" if enabled
                else "color: #555555; font-size: 12px;"
            )
        _update_monitor_enabled()
        self.snap_right_edge_cb.toggled.connect(_update_monitor_enabled)
        self.reset_window_position_on_startup_cb.toggled.connect(
            _update_monitor_enabled
        )
        
        general_layout.addWidget(window_group)

        # ━━━━━ 7. みになびウィンドウ設定 ━━━━━
        mini_navi_window_group = QGroupBox("ウィンドウ設定（みになび）")
        mini_navi_window_group.setStyleSheet(group_style)
        mini_navi_window_layout = QVBoxLayout(mini_navi_window_group)
        mini_navi_window_layout.setSpacing(10)

        mini_navi_config = self.current_config.get("mini_guide_overlay", {})
        mini_navi_display_mode_row = QHBoxLayout()
        mini_navi_display_mode_label = QLabel("表示形式:")
        mini_navi_display_mode_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        mini_navi_display_mode_row.addWidget(mini_navi_display_mode_label)
        self.mini_navi_display_mode_combo = QComboBox()
        self.mini_navi_display_mode_combo.addItem("標準", "standard")
        self.mini_navi_display_mode_combo.addItem("コンパクト", "compact")
        display_mode = mini_navi_config.get("display_mode", "standard") if isinstance(mini_navi_config, dict) else "standard"
        self.mini_navi_display_mode_combo.setCurrentIndex(
            max(0, self.mini_navi_display_mode_combo.findData(display_mode))
        )
        self.mini_navi_display_mode_combo.setFixedWidth(120)
        self.mini_navi_display_mode_combo.setStyleSheet(combo_style)
        mini_navi_display_mode_row.addWidget(self.mini_navi_display_mode_combo)
        mini_navi_display_mode_row.addStretch()
        mini_navi_window_layout.addLayout(mini_navi_display_mode_row)

        self._reset_mini_navi_position = False
        mini_navi_position_row = QHBoxLayout()
        self.reset_mini_navi_position_button = QPushButton("みになび位置をリセット")
        self.reset_mini_navi_position_button.setToolTip(
            "標準・コンパクト両方の保存位置を消し、次回表示時に既定位置へ戻します"
        )
        self.reset_mini_navi_position_button.clicked.connect(
            self._mark_mini_navi_position_for_reset
        )
        self.mini_navi_position_reset_note = QLabel("")
        self.mini_navi_position_reset_note.setStyleSheet(
            f"color: {theme.muted_text}; font-size: 12px;"
        )
        mini_navi_position_row.addWidget(self.reset_mini_navi_position_button)
        mini_navi_position_row.addWidget(self.mini_navi_position_reset_note)
        mini_navi_position_row.addStretch()
        mini_navi_window_layout.addLayout(mini_navi_position_row)

        mini_navi_font_size = int(mini_navi_config.get("font_size", 15)) if isinstance(mini_navi_config, dict) else 15
        mini_navi_font_row = QHBoxLayout()
        mini_navi_font_label = QLabel("フォントサイズ:")
        mini_navi_font_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        mini_navi_font_row.addWidget(mini_navi_font_label)
        self.mini_navi_font_size_combo = QComboBox()
        self.mini_navi_font_size_combo.addItem("小", 15)
        self.mini_navi_font_size_combo.addItem("中", 18)
        self.mini_navi_font_size_combo.addItem("大", 22)
        self.mini_navi_font_size_combo.setFixedWidth(100)
        self.mini_navi_font_size_combo.setStyleSheet(combo_style)
        if mini_navi_font_size <= 16:
            self.mini_navi_font_size_combo.setCurrentIndex(self.mini_navi_font_size_combo.findData(15))
        elif mini_navi_font_size <= 20:
            self.mini_navi_font_size_combo.setCurrentIndex(self.mini_navi_font_size_combo.findData(18))
        else:
            self.mini_navi_font_size_combo.setCurrentIndex(self.mini_navi_font_size_combo.findData(22))
        mini_navi_font_row.addWidget(self.mini_navi_font_size_combo)
        mini_navi_font_row.addStretch()
        mini_navi_window_layout.addLayout(mini_navi_font_row)

        # みになび専用のウィンドウ透過率
        mini_navi_window_opacity_row = QHBoxLayout()
        mini_navi_window_opacity_label = QLabel("ウィンドウ透過率:")
        mini_navi_window_opacity_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        mini_navi_window_opacity_row.addWidget(mini_navi_window_opacity_label)
        self.mini_navi_window_opacity_slider = QSlider(Qt.Horizontal)
        self.mini_navi_window_opacity_slider.setRange(5, 100)
        self.mini_navi_window_opacity_slider.setValue(int(mini_navi_config.get("window_opacity", 100)) if isinstance(mini_navi_config, dict) else 100)
        self.mini_navi_window_opacity_slider.setFixedWidth(200)
        self.mini_navi_window_opacity_slider.setStyleSheet(f"""
            QSlider::groove:horizontal {{ background: #555; height: 6px; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {theme.accent}; width: 16px; margin: -5px 0; border-radius: 8px; }}
        """)
        mini_navi_window_opacity_row.addWidget(self.mini_navi_window_opacity_slider)
        self.mini_navi_window_opacity_value_label = QLabel(f"{self.mini_navi_window_opacity_slider.value()}%")
        self.mini_navi_window_opacity_value_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        self.mini_navi_window_opacity_value_label.setFixedWidth(40)
        mini_navi_window_opacity_row.addWidget(self.mini_navi_window_opacity_value_label)
        self.mini_navi_window_opacity_slider.valueChanged.connect(lambda v: self.mini_navi_window_opacity_value_label.setText(f"{v}%"))
        mini_navi_window_opacity_row.addStretch()
        mini_navi_window_layout.addLayout(mini_navi_window_opacity_row)

        # みになび専用の文字透過率
        mini_navi_text_opacity_row = QHBoxLayout()
        mini_navi_text_opacity_label = QLabel("文字透過率:")
        mini_navi_text_opacity_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        mini_navi_text_opacity_row.addWidget(mini_navi_text_opacity_label)
        self.mini_navi_text_opacity_slider = QSlider(Qt.Horizontal)
        self.mini_navi_text_opacity_slider.setRange(0, 100)
        self.mini_navi_text_opacity_slider.setValue(int(mini_navi_config.get("text_opacity", 100)) if isinstance(mini_navi_config, dict) else 100)
        self.mini_navi_text_opacity_slider.setFixedWidth(200)
        self.mini_navi_text_opacity_slider.setStyleSheet(f"""
            QSlider::groove:horizontal {{ background: #555; height: 6px; border-radius: 3px; }}
            QSlider::handle:horizontal {{ background: {theme.accent}; width: 16px; margin: -5px 0; border-radius: 8px; }}
        """)
        mini_navi_text_opacity_row.addWidget(self.mini_navi_text_opacity_slider)
        self.mini_navi_text_opacity_value_label = QLabel(f"{self.mini_navi_text_opacity_slider.value()}%")
        self.mini_navi_text_opacity_value_label.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        self.mini_navi_text_opacity_value_label.setFixedWidth(40)
        mini_navi_text_opacity_row.addWidget(self.mini_navi_text_opacity_value_label)
        self.mini_navi_text_opacity_slider.valueChanged.connect(lambda v: self.mini_navi_text_opacity_value_label.setText(f"{v}%"))
        mini_navi_text_opacity_row.addStretch()
        mini_navi_window_layout.addLayout(mini_navi_text_opacity_row)

        mini_navi_topmost_row = QHBoxLayout()
        mini_navi_topmost_label = QLabel("前面表示:")
        mini_navi_topmost_label.setStyleSheet(
            f"color: {theme.text}; font-size: 12px;"
        )
        mini_navi_topmost_row.addWidget(mini_navi_topmost_label)
        self.mini_navi_topmost_mode_combo = QComboBox()
        self.mini_navi_topmost_mode_combo.addItem(
            "PoEがアクティブな時だけ最前面", MINI_TOPMOST_POE_ONLY
        )
        self.mini_navi_topmost_mode_combo.addItem("常に最前面", MINI_TOPMOST_ALWAYS)
        self.mini_navi_topmost_mode_combo.addItem("最前面にしない", MINI_TOPMOST_NEVER)
        current_topmost_mode = mini_topmost_mode_from_config(self.current_config)
        current_topmost_index = self.mini_navi_topmost_mode_combo.findData(current_topmost_mode)
        self.mini_navi_topmost_mode_combo.setCurrentIndex(max(0, current_topmost_index))
        self.mini_navi_topmost_mode_combo.setFixedWidth(250)
        self.mini_navi_topmost_mode_combo.setStyleSheet(combo_style)
        mini_navi_topmost_row.addWidget(self.mini_navi_topmost_mode_combo)
        mini_navi_topmost_row.addStretch()
        mini_navi_window_layout.addLayout(mini_navi_topmost_row)

        self.mini_navi_fade_enabled_cb = QCheckBox("一定時間経過で薄く表示する（自動フェード。ウィンドウロック中のみ）")
        self.mini_navi_fade_enabled_cb.setChecked(bool(mini_navi_config.get("fade_enabled", True)) if isinstance(mini_navi_config, dict) else True)
        Styles.apply_checkbox_style(self.mini_navi_fade_enabled_cb)
        mini_navi_window_layout.addWidget(self.mini_navi_fade_enabled_cb)

        general_layout.addWidget(mini_navi_window_group)
        
        # 街エリア設定
        town_group = QGroupBox("街エリア（ガイド更新スキップ）")
        town_group.setStyleSheet(group.styleSheet())
        town_layout = QVBoxLayout(town_group)
        
        town_desc = QLabel("ここに登録したエリアに入った時、攻略ガイドは更新されません（前のエリアのガイドを維持）")
        town_desc.setStyleSheet(f"color: {theme.muted_text}; font-size: 13px;")
        town_desc.setWordWrap(True)
        town_layout.addWidget(town_desc)
        
        default_towns = get_town_zones(self.poe_version)
        current_towns = self.town_zones_by_version.get(self.poe_version, default_towns)
        
        self.town_zones_edit = QTextEdit()
        self.town_zones_edit.setPlainText("\n".join(current_towns))
        self.town_zones_edit.setFixedHeight(100)
        self.town_zones_edit.setStyleSheet(f"""
            QTextEdit {{ 
                background: rgba(26,26,26,200); color: {theme.text};
                border: 1px solid rgba(176,255,123,0.3); border-radius: 4px; 
                padding: 5px; font-size: 11px;
            }}
        """)
        town_layout.addWidget(self.town_zones_edit)
        
        town_group.setVisible(False)  # 一般ユーザーには非表示（機能は残す）
        general_layout.addWidget(town_group)
        settings_note = QLabel(
            "変更は保存後すぐ反映されます。起動モードを変更した場合は、"
            "保存後に再起動を確認します。"
        )
        settings_note.setObjectName("generalSettingsSaveNote")
        settings_note.setStyleSheet(f"color: {theme.muted_text}; font-size: 13px;")
        settings_note.setWordWrap(True)
        general_layout.addWidget(settings_note)
        general_layout.addStretch()
        
        tabs.addTab(general_tab, "基本設定")
        from src.ui.custom_command_settings import CustomCommandSettingsWidget
        self.custom_commands_widget = CustomCommandSettingsWidget(
            self.current_config.get("custom_commands", []), theme=self.theme
        )
        tabs.insertTab(1, self.custom_commands_widget, "任意コマンド設定")
        
        # ── Tab 2: Zone Info ──
        zone_tab = QWidget()
        zone_layout = QVBoxLayout(zone_tab)

        self.zone_scroll = QScrollArea()
        self.zone_scroll.setWidgetResizable(True)
        self.zone_scroll.setStyleSheet("""
            QScrollArea { border: none; }
            QScrollBar:vertical { width: 8px; background: #222; }
            QScrollBar::handle:vertical { background: #555; border-radius: 4px; }
        """)

        self.zone_scroll_widget = QWidget()
        self.zone_scroll_inner = QVBoxLayout(self.zone_scroll_widget)
        self.zone_scroll_inner.setSpacing(5)
        self.zone_spinboxes = {}
        self._rebuild_zone_tab()

        self.zone_scroll.setWidget(self.zone_scroll_widget)
        zone_layout.addWidget(self.zone_scroll)
        
        tabs.addTab(zone_tab, "エリア情報")

        # === その他タブ ===
        other_tab = QWidget()
        other_layout = QVBoxLayout(other_tab)
        other_layout.setContentsMargins(20, 20, 20, 20)

        guide_reset_group = QGroupBox("ガイド進行のリセット")
        guide_reset_group.setStyleSheet(group_style)
        guide_reset_layout = QVBoxLayout(guide_reset_group)
        self.guide_reset_description = QLabel()
        self.guide_reset_description.setObjectName("guideProgressResetDescription")
        self.guide_reset_description.setWordWrap(True)
        self.guide_reset_description.setStyleSheet(f"color: {theme.text}; font-size: 12px;")
        self._update_guide_reset_description()
        guide_reset_layout.addWidget(self.guide_reset_description)

        self.guide_progress_reset_btn = QPushButton("ガイド進行を初期状態に戻す")
        self.guide_progress_reset_btn.setObjectName("guideProgressResetButton")
        self.guide_progress_reset_btn.setStyleSheet(Styles.BUTTON)
        self.guide_progress_reset_btn.setEnabled(self.guide_progress_reset_callback is not None)
        self.guide_progress_reset_btn.clicked.connect(self._confirm_guide_progress_reset)
        guide_reset_layout.addWidget(self.guide_progress_reset_btn)
        other_layout.addWidget(guide_reset_group)
        other_layout.addStretch()

        # === アプリ情報タブ（ぽえとれ設定と共通） ===
        about_tab = AppInfoWidget(
            self.theme,
            update_check_callback=self.update_check_callback,
        )
        self.app_disclaimer_label = about_tab.disclaimer_label

        term_review_tab = QWidget()
        term_review_layout = QVBoxLayout(term_review_tab)
        term_review_layout.setContentsMargins(0, 0, 0, 0)
        self.gem_shop_search_term_review = GemShopSearchTermOverridesDialog(
            term_review_tab,
            self.current_config.get("gem_shop_search_term_overrides", {}),
            theme=self.theme,
        )
        term_review_layout.addWidget(self.gem_shop_search_term_review)
        self.settings_tabs = tabs
        self.term_review_tab = term_review_tab
        self.other_tab = other_tab
        self.about_tab = about_tab
        self._refresh_version_specific_tabs()

        layout.addWidget(tabs)

        # OK/Cancel
        self.footer_layout = QHBoxLayout()
        self.ok_btn = QPushButton("保存")
        self.ok_btn.setProperty("buttonRole", "primary")
        self.ok_btn.clicked.connect(self.accept)

        self.cancel_btn = QPushButton("キャンセル")
        self.cancel_btn.setProperty("buttonRole", "secondary")
        self.cancel_btn.clicked.connect(self.reject)

        self.footer_layout.addStretch()
        self.footer_layout.addWidget(self.cancel_btn)
        self.footer_layout.addWidget(self.ok_btn)
        layout.addLayout(self.footer_layout)

        self.guide_progress_reset_btn.setProperty("buttonRole", "danger")
        self._clear_legacy_control_styles(self)

    @staticmethod
    def _clear_legacy_control_styles(root: QWidget) -> None:
        """対象設定画面内だけ、旧インラインQSSを共通テーマへ委譲する。"""
        from PySide6.QtWidgets import QSlider

        widget_types = (
            QCheckBox,
            QComboBox,
            QDoubleSpinBox,
            QGroupBox,
            QLineEdit,
            QPushButton,
            QRadioButton,
            QScrollArea,
            QSlider,
            QSpinBox,
            QTableWidget,
            QTabWidget,
            QTextEdit,
        )
        for widget_type in widget_types:
            for widget in root.findChildren(widget_type):
                widget.setStyleSheet("")

    def _update_guide_reset_description(self):
        description = (
            "ガイド進行制御に用いるフラグ等の状態は、新しいキャラクターの開始時に"
            "自動で検知して、初期状態にするため、通常は操作不要です。\n"
            "にもかかわらず、フラグ等の状態が前のキャラクターから残っていると思われる場合は、"
            "以下のボタンを押して初期状態に戻してください。タイマーの記録やぽえなびの設定は"
            "変更されません。"
        )
        if self.poe_version == POE1:
            description += (
                "\n\nなお、Act 6以降を攻略中の場合、リセット後にぽえなび本体のガイドタイル右側に"
                "表示されている「Act 1-5」のトグルをクリックして「Act 6-10」表示へ"
                "切り替えてください。"
            )
        self.guide_reset_description.setText(description)

    def _refresh_version_specific_tabs(self):
        for tab in (self.term_review_tab, self.other_tab, self.about_tab):
            index = self.settings_tabs.indexOf(tab)
            if index >= 0:
                self.settings_tabs.removeTab(index)
        if self.poe_version == POE1:
            self.settings_tabs.addTab(self.term_review_tab, "Regex短縮設定")
        self.settings_tabs.addTab(self.other_tab, "その他")
        self.settings_tabs.addTab(self.about_tab, "アプリ情報")
        self._update_guide_reset_description()

    def _confirm_guide_progress_reset(self):
        answer = QMessageBox.question(
            self,
            "ガイド進行を初期状態に戻す",
            "ガイドの訪問回数と進行状況を初期状態に戻します。\n"
            "タイマーの記録や設定は変更されません。実行しますか？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes or self.guide_progress_reset_callback is None:
            return
        self.guide_progress_reset_callback(self.poe_version)
        QMessageBox.information(
            self,
            "リセット完了",
            "ガイド進行を初期状態に戻しました。",
        )
    
    def browse_log_file(self, poe_version=None):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Client.txt", "", "Log files (*.txt);;All files (*)"
        )
        if path:
            target_version = poe_version or self.poe_version
            self.log_path_edits[target_version].setText(path)
    
    def _create_small_action_button(self, text: str, tooltip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setFixedSize(30, 26)
        btn.setToolTip(tooltip)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(40,40,40,200); color: {self.theme.text};
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px;
                font-size: 11px; font-weight: bold;
            }}
            QPushButton:hover {{ background: rgba(80,80,80,200); }}
        """)
        return btn

    def _poe1_route_suffixes_for_zone(self, zone_id: str) -> list[str]:
        if zone_id == "act3_area14":
            return ["~library_detour", "~library_detour@2"]
        if zone_id in ("act8_area8", "act8_area10", "act8_area11", "act8_area12",
                       "act8_area13", "act8_area14", "act8_area15", "act8_area16",
                       "act8_area17", "act8_area18", "act8_area19", "act8_area20"):
            return ["~underbelly", "~underbelly@2"]
        return []

    def _open_mini_navi_editor(self, name_edit: QLineEdit, zone_id: str = ""):
        """現在のPoEバージョンのガイド構造で、みになびを編集する。"""
        zone_name = name_edit.text().strip()
        is_draft = parse_poe2_draft_slot_id(zone_id) is not None
        if not zone_name and is_draft:
            zone_name = poe2_draft_slot_label(zone_id)
        if not zone_name or not zone_id:
            return

        if self.poe_version == POE2 and is_poe2_second_visit_zone(zone_id):
            guide_v1 = deepcopy(get_visit_guide_for_edit(self.guide_data, zone_id, visit=1))
            guide_v2 = deepcopy(get_visit_guide_for_edit(self.guide_data, zone_id, visit=2))
            sections = [
                {
                    "kind": "visit",
                    "title": "1回目",
                    "visit": 1,
                    "route": "",
                    "guide": guide_v1,
                },
                {
                    "kind": "visit",
                    "title": "2回目",
                    "visit": 2,
                    "route": "",
                    "guide": guide_v2,
                },
            ]
            dialog = MiniNaviEditorDialog(
                self,
                f"{zone_name} ({zone_id})",
                sections,
                show_direction=False,
                show_voice_text=True,
            )
            if dialog.exec():
                dialog.apply_to_sections()
                set_visit_guide_for_edit(self.guide_data, zone_id, guide_v1, visit=1)
                set_visit_guide_for_edit(self.guide_data, zone_id, guide_v2, visit=2)
                if is_draft:
                    upsert_poe2_draft_entry(
                        self.guide_data,
                        zone_id,
                        provisional_name=name_edit.text(),
                    )
                self._save_edited_guide_data()
            return

        if self.poe_version == POE2:
            raw_entry = self.guide_data.get(zone_id, {})
            if not isinstance(raw_entry, dict):
                raw_entry = {}
            if is_draft or "default" in raw_entry or "flags" in raw_entry:
                default_guide = raw_entry.setdefault("default", {})
                if not isinstance(default_guide, dict):
                    default_guide = {}
                    raw_entry["default"] = default_guide
                flags = raw_entry.setdefault("flags", {})
                if not isinstance(flags, dict):
                    flags = {}
                    raw_entry["flags"] = flags
            else:
                default_guide = raw_entry
                flags = {}

            sections = [{
                "kind": "default",
                "title": "通常時",
                "guide": default_guide,
            }]
            for flag_key, flag_guide in sorted(flags.items()):
                if isinstance(flag_guide, dict):
                    sections.append({
                        "kind": "flag",
                        "title": (
                            poe2_act4_return_guide_label(zone_id, flag_key)
                            or f"フラグ進行後: {flag_key}"
                        ),
                        "flag_key": flag_key,
                        "guide": flag_guide,
                    })

            dialog = MiniNaviEditorDialog(
                self,
                f"{zone_name} ({zone_id})",
                sections,
                show_direction=False,
                show_voice_text=True,
            )
            if dialog.exec():
                dialog.apply_to_sections()
                self.guide_data[zone_id] = raw_entry
                if is_draft:
                    upsert_poe2_draft_entry(
                        self.guide_data,
                        zone_id,
                        provisional_name=name_edit.text(),
                    )
                self._save_edited_guide_data()
            return

        if self.poe_version != POE1:
            return

        sections = []
        guide_v1 = get_visit_guide_for_edit(self.guide_data, zone_id, visit=1)
        guide_v2 = get_visit_guide_for_edit(self.guide_data, zone_id, visit=2)
        sections.append({"kind": "visit", "title": "1回目", "visit": 1, "route": "", "guide": guide_v1})
        sections.append({"kind": "visit", "title": "2回目", "visit": 2, "route": "", "guide": guide_v2})

        for suffix in self._poe1_route_suffixes_for_zone(zone_id):
            route_name = suffix[1:].split("@")[0]
            visit = 2 if suffix.endswith("@2") else 1
            display_route = {"library_detour": "図書館ルート", "underbelly": "裏道ルート"}.get(route_name, route_name)
            route_guide = get_visit_guide_for_edit(self.guide_data, zone_id, visit=visit, route=route_name)
            sections.append({
                "kind": "route",
                "title": f"{display_route} {visit}回目",
                "visit": visit,
                "route": route_name,
                "guide": route_guide,
            })
            if zone_id == "act8_area14" and route_name == "underbelly":
                flag_key = "act8_lunaristemple2_enter+act8_solaristemple2_enter"
                route_flags = route_guide.setdefault("flags", {})
                if isinstance(route_flags, dict):
                    flag_guide = route_flags.setdefault(flag_key, {})
                    sections.append({
                        "kind": "route_flag",
                        "title": f"{display_route} {visit}回目 条件分岐: {flag_key}",
                        "visit": visit,
                        "route": route_name,
                        "flag_key": flag_key,
                        "guide": flag_guide,
                    })

        base_flags = guide_v1.get("flags", {}) if isinstance(guide_v1.get("flags", {}), dict) else {}
        if zone_id == "act1_area12":
            base_flags.setdefault("act1_shipgraveyardcave_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act2_area7":
            base_flags.setdefault("act2_westernforest_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act2_area8":
            base_flags.setdefault("act2_weaverschambers_enter+act2_wetlands_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act3_area11":
            base_flags.setdefault("act3_solaris_enter+act3_lunaris_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act4_area6":
            base_flags.setdefault("act4_grandarena_enter+act4_kaomstronghold_enter", {})
            base_flags.setdefault("act4_grandarena_enter", {})
            base_flags.setdefault("act4_kaomstronghold_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act5_area7":
            base_flags.setdefault("act5_reliquary_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act6_area10":
            base_flags.setdefault("act6_wetlands_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act7_area2":
            base_flags.setdefault("act7_crypt_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act7_area10":
            base_flags.setdefault("act7_dreadthicket_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act8_area13":
            base_flags.setdefault("act8_lunaristemple2_enter+act8_solaristemple2_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act8_area14":
            base_flags.setdefault("act8_bloodaqueduct_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act9_area2":
            base_flags.setdefault("act9_oasis_enter", {})
            guide_v1["flags"] = base_flags
        if zone_id == "act10_area3":
            base_flags.setdefault("act10_controlblocks_enter", {})
            base_flags.setdefault("act10_controlblocks_enter+act10_ossuary_enter", {})
            base_flags.setdefault("act10_controlblocks_enter+act10_ossuary_enter+act10_desecratedchambers_enter", {})
            guide_v1["flags"] = base_flags
        for flag_key, flag_guide in sorted(base_flags.items()):
            if isinstance(flag_guide, dict):
                sections.append({
                    "kind": "flag",
                    "title": _mini_navi_flag_section_title(zone_id, flag_key),
                    "flag_key": flag_key,
                    "guide": flag_guide,
                })

        dialog = MiniNaviEditorDialog(self, f"{zone_name} ({zone_id})", sections)
        if dialog.exec():
            dialog.apply_to_sections()
            set_visit_guide_for_edit(self.guide_data, zone_id, guide_v1, visit=1)
            set_visit_guide_for_edit(self.guide_data, zone_id, guide_v2, visit=2)
            for section in sections:
                if section.get("kind") == "route":
                    set_visit_guide_for_edit(
                        self.guide_data,
                        zone_id,
                        section["guide"],
                        visit=section["visit"],
                        route=section["route"],
                    )
                elif section.get("kind") == "route_flag":
                    route_guide = get_visit_guide_for_edit(self.guide_data, zone_id, visit=section["visit"], route=section["route"])
                    route_flags = route_guide.setdefault("flags", {})
                    if isinstance(route_flags, dict):
                        route_flags[section["flag_key"]] = section["guide"]
                    set_visit_guide_for_edit(
                        self.guide_data,
                        zone_id,
                        route_guide,
                        visit=section["visit"],
                        route=section["route"],
                    )
            self._save_edited_guide_data()

    def _open_league_bonus_reward_editor(
        self, name_edit: QLineEdit, zone_id: str = ""
    ):
        """PoE2のエリア単位固定報酬だけを編集して即時保存する。"""
        zone_name = name_edit.text().strip()
        if (
            self.poe_version != POE2
            or not zone_name
            or not zone_id.startswith("poe2_")
        ):
            return
        entry = self.guide_data.get(zone_id, {})
        current_reward = (
            entry.get("league_bonus_reward") if isinstance(entry, dict) else None
        )
        dialog = LeagueBonusRewardEditorDialog(
            self, f"{zone_name} ({zone_id})", current_reward,
        )
        if dialog.exec():
            set_zone_league_bonus_reward(
                self.guide_data, zone_id, dialog.reward_text(),
            )
            self._save_edited_guide_data()

    def _open_act2_route_guide_editor(
        self, name_edit: QLineEdit, zone_id: str = ""
    ):
        """PoE2 Act 2終端エリアの3パターン分岐ガイドを編集する。"""
        zone_name = name_edit.text().strip()
        if (
            self.poe_version != POE2
            or not zone_name
            or not act2_route_guide_options(zone_id)
        ):
            return
        entry = self.guide_data.get(zone_id, {})
        if not isinstance(entry, dict):
            entry = {}
        base_guide = entry.get("default", entry)
        if not isinstance(base_guide, dict):
            base_guide = {}
        dialog = Act2RouteGuideEditorDialog(
            self,
            f"{zone_name} ({zone_id})",
            zone_id,
            base_guide,
            get_act2_route_guides_for_edit(self.guide_data, zone_id),
        )
        if dialog.exec():
            set_act2_route_guides_for_edit(
                self.guide_data, zone_id, dialog.route_guides(),
            )
            self._save_edited_guide_data()

    def _add_zone_row(self, act_name, act_layout, act_widgets):
        """エリア行を動的追加"""
        # 自動発番: act{N}_area_new_{連番}
        act_num = act_name.split()[1]
        new_count = sum(1 for _, zid in act_widgets if zid.startswith(f"act{act_num}_area_new_")) + 1 if act_widgets else 1
        zone_id = f"act{act_num}_area_new_{new_count}"
        
        row = QHBoxLayout()
        row.setSpacing(5)
        
        name_edit = QLineEdit("")
        name_edit.setFixedWidth(200)
        name_edit.setPlaceholderText("エリア名")
        name_edit.setStyleSheet(f"""
            QLineEdit {{ 
                background: rgba(26,26,26,200); color: {self.theme.text};
                border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; 
                padding: 3px 5px; font-size: 11px;
            }}
        """)
        row.addWidget(name_edit)
        
        row.addStretch()
        
        # Insert before the "+" button (last widget)
        act_layout.insertLayout(act_layout.count() - 1, row)
        act_widgets.append((name_edit, zone_id))
    
    def _open_summary_editor(self, name_edit: QLineEdit, zone_id: str = ""):
        """PoE2の中級者向けサマリー編集ダイアログを開く"""
        zone_name = name_edit.text().strip()
        if not zone_name or not zone_id or not zone_id.startswith("poe2_"):
            return
        raw_entry = self.guide_data.get(zone_id, {})
        dialog = GuideSummaryEditorDialog(
            self, f"{zone_name} ({zone_id})", raw_entry, zone_id=zone_id,
        )
        if dialog.exec():
            self.guide_data[zone_id] = dialog.apply_to_entry(raw_entry)
            self._save_edited_guide_data()

    def _open_guide_editor(self, name_edit: QLineEdit, zone_id: str = ""):
        """ガイドデータ編集ダイアログを開く"""
        zone_name = name_edit.text().strip()
        if not zone_name and parse_poe2_draft_slot_id(zone_id) is not None:
            zone_name = poe2_draft_slot_label(zone_id)
        if not zone_name or not zone_id:
            return
        
        guide_key = zone_id
        display_name = f"{zone_name} ({zone_id})"
        is_poe2_zone = zone_id.startswith("poe2_")

        v2_key = f"{guide_key}@2"
        
        # ルート別ガイドの収集
        route_guides = {}
        route_suffixes = []
        # Act3: 帝国の庭園のみルート別
        if zone_id == "act3_area14":
            route_suffixes = ["~library_detour", "~library_detour@2"]
        # Act8: 裏道ルートで異なるガイドが必要な全エリア
        elif zone_id in ("act8_area8", "act8_area10", "act8_area11", "act8_area12",
                          "act8_area13", "act8_area14", "act8_area15", "act8_area16",
                          "act8_area17", "act8_area18", "act8_area19", "act8_area20"):
            route_suffixes = ["~underbelly", "~underbelly@2"]
        for suffix in route_suffixes:
            route_name = suffix[1:].split("@")[0]
            visit = 2 if suffix.endswith("@2") else 1
            route_guides[suffix] = get_visit_guide_for_edit(self.guide_data, guide_key, visit=visit, route=route_name)
        if zone_id == "act8_area14":
            flag_key = "act8_lunaristemple2_enter+act8_solaristemple2_enter"
            for suffix in ("~underbelly", "~underbelly@2"):
                if suffix in route_guides:
                    flags = route_guides[suffix].setdefault("flags", {})
                    if isinstance(flags, dict):
                        flags.setdefault(flag_key, {})
        
        raw_entry = self.guide_data.get(guide_key, {})
        flag_guides = {}
        is_poe2_second_visit = is_poe2_second_visit_zone(zone_id)
        if is_poe2_second_visit:
            base_guide = get_visit_guide_for_edit(self.guide_data, guide_key, visit=1)
            flag_guide = get_visit_guide_for_edit(self.guide_data, guide_key, visit=2)
        elif is_poe2_zone and isinstance(raw_entry, dict) and ("default" in raw_entry or "flags" in raw_entry):
            base_guide = raw_entry.get("default", {})
            flag_guides = raw_entry.get("flags", {}) if isinstance(raw_entry.get("flags", {}), dict) else {}
            flag_guide = next(iter(flag_guides.values()), {}) if flag_guides else {}
        elif is_poe2_zone:
            base_guide = raw_entry
            flag_guide = self.guide_data.get(v2_key, {})
        else:
            base_guide = get_visit_guide_for_edit(self.guide_data, guide_key, visit=1)
            flag_guides = base_guide.get("flags", {}) if isinstance(base_guide.get("flags", {}), dict) else {}
            if zone_id == "act1_area12":
                flag_guides.setdefault("act1_shipgraveyardcave_enter", {})
            if zone_id == "act2_area7":
                flag_guides.setdefault("act2_westernforest_enter", {})
            if zone_id == "act2_area8":
                flag_guides.setdefault("act2_weaverschambers_enter+act2_wetlands_enter", {})
            if zone_id == "act3_area11":
                flag_guides.setdefault("act3_solaris_enter+act3_lunaris_enter", {})
            if zone_id == "act4_area6":
                flag_guides.setdefault("act4_grandarena_enter+act4_kaomstronghold_enter", {})
                flag_guides.setdefault("act4_grandarena_enter", {})
                flag_guides.setdefault("act4_kaomstronghold_enter", {})
            if zone_id == "act5_area7":
                flag_guides.setdefault("act5_reliquary_enter", {})
            if zone_id == "act6_area10":
                flag_guides.setdefault("act6_wetlands_enter", {})
            if zone_id == "act7_area2":
                flag_guides.setdefault("act7_crypt_enter", {})
            if zone_id == "act7_area10":
                flag_guides.setdefault("act7_dreadthicket_enter", {})
            if zone_id == "act8_area13":
                flag_guides.setdefault("act8_lunaristemple2_enter+act8_solaristemple2_enter", {})
            if zone_id == "act8_area14":
                flag_guides.setdefault("act8_bloodaqueduct_enter", {})
            if zone_id == "act9_area2":
                flag_guides.setdefault("act9_oasis_enter", {})
            if zone_id == "act10_area3":
                flag_guides.setdefault("act10_controlblocks_enter", {})
                flag_guides.setdefault("act10_controlblocks_enter+act10_ossuary_enter", {})
                flag_guides.setdefault("act10_controlblocks_enter+act10_ossuary_enter+act10_desecratedchambers_enter", {})
            flag_guide = get_visit_guide_for_edit(self.guide_data, guide_key, visit=2)

        dialog = GuideEditorDialog(self, display_name, base_guide, flag_guide, zone_id=zone_id, route_guides=route_guides, flag_guides=flag_guides)
        if dialog.exec():
            guide = dialog.get_guide()
            guide_v2 = dialog.get_guide_v2()
            if is_poe2_second_visit:
                set_visit_guide_for_edit(self.guide_data, guide_key, guide, visit=1)
                set_visit_guide_for_edit(self.guide_data, guide_key, guide_v2, visit=2)
                if v2_key in self.guide_data:
                    del self.guide_data[v2_key]
            elif is_poe2_zone:
                if any(v for v in guide.values()) or guide_v2:
                    entry = {
                        key: deepcopy(value)
                        for key, value in raw_entry.items()
                        if key not in {"default", "flags"}
                    }
                    entry.update({"default": guide, "flags": {}})
                    for existing_flag_key, existing_flag_guide in flag_guides.items():
                        entry["flags"][existing_flag_key] = existing_flag_guide
                    if dialog.primary_flag_key:
                        if guide_v2:
                            entry["flags"][dialog.primary_flag_key] = guide_v2
                        elif not poe2_act4_return_guide_label(
                            zone_id, dialog.primary_flag_key,
                        ):
                            entry["flags"].pop(dialog.primary_flag_key, None)
                    self.guide_data[guide_key] = entry
                elif guide_key in self.guide_data:
                    del self.guide_data[guide_key]
                if v2_key in self.guide_data:
                    del self.guide_data[v2_key]
            else:
                new_flag_guides = dialog.get_flag_guides()
                if new_flag_guides:
                    guide["flags"] = new_flag_guides
                elif "flags" in guide:
                    guide.pop("flags", None)
                set_visit_guide_for_edit(self.guide_data, guide_key, guide, visit=1)
                set_visit_guide_for_edit(self.guide_data, guide_key, guide_v2, visit=2)
                # 旧フラットキーが残っている場合は削除して、新visits構造を正とする
                if v2_key in self.guide_data:
                    del self.guide_data[v2_key]
            
            # ルート別ガイド保存
            for suffix, rguide in dialog.get_route_guides().items():
                route_name = suffix[1:].split("@")[0]
                visit = 2 if suffix.endswith("@2") else 1
                set_visit_guide_for_edit(self.guide_data, guide_key, rguide, visit=visit, route=route_name)
                # 旧フラットキーが残っている場合は削除して、新visits構造を正とする
                rkey = f"{guide_key}{suffix}"
                if rkey in self.guide_data:
                    del self.guide_data[rkey]
            
            # ガイド編集のSaveで即座にファイル保存（Settings画面のSaveを待たない）
            if parse_poe2_draft_slot_id(guide_key) is not None:
                upsert_poe2_draft_entry(
                    self.guide_data,
                    guide_key,
                    provisional_name=name_edit.text(),
                )
            self._save_edited_guide_data()

    def _save_edited_guide_data(self):
        """編集済みガイドを保存し、呼び出し元へ再読込の必要性を伝える。"""
        save_guide_data(self.guide_data, self.poe_version)
        self.guide_data_changed = True
    
    def _default_zone_data_for_version(self, poe_version: str):
        return self.zone_data_by_version.get(poe_version, DEFAULT_ZONE_DATA_POE2 if poe_version != POE1 else {})

    def _save_current_zone_ui_to_memory(self):
        if not hasattr(self, "zone_spinboxes"):
            return
        # 設定画面に表示していない章・互換用エリアまで保存時に消さない。
        # 現在のUIで編集対象になっている章だけを差し替える。
        zone_data = deepcopy(self.zone_data)
        for act_name, widgets in self.zone_spinboxes.items():
            zones = []
            for _name_edit, zone_id in widgets:
                source_entry = None
                for z in self.zone_data.get(act_name, []):
                    if z.get("id") == zone_id:
                        source_entry = dict(z)
                        break
                if source_entry:
                    zones.append(source_entry)
            zone_data[act_name] = zones
        self.zone_data_by_version[self.poe_version] = zone_data

    def _rebuild_zone_tab(self):
        while self.zone_scroll_inner.count():
            item = self.zone_scroll_inner.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget():
                        child.widget().deleteLater()

        self.zone_spinboxes = {}
        if self.poe_version == POE2 and _guide_dev_editor_enabled(
            self.poe_version, POE2_ACT5_UNKNOWN_START_GUIDE_ID
        ):
            special_group = QGroupBox("Act 5（未登録エリア用）")
            special_layout = QVBoxLayout(special_group)
            special_layout.setSpacing(2)
            special_row = QHBoxLayout()
            special_row.setSpacing(5)

            special_name = QLineEdit("Act5開始（最初の未登録エリア）")
            special_name.setReadOnly(True)
            special_name.setFixedWidth(260)
            special_name.setToolTip(
                "Act4クリア後に開始候補を検知し、以後の未登録Act5/6エリアへ表示します"
            )
            special_row.addWidget(special_name)

            guide_button = QPushButton("ガイド編集")
            guide_button.setObjectName(
                f"guideEditButton_{POE2_ACT5_UNKNOWN_START_GUIDE_ID}"
            )
            guide_button.setToolTip("Act5開始時の暫定ガイドを編集")
            guide_button.setFixedWidth(90)
            guide_button.setStyleSheet(Styles.BUTTON)
            guide_button.clicked.connect(
                lambda checked=False, editor=special_name:
                self._open_guide_editor(
                    editor, POE2_ACT5_UNKNOWN_START_GUIDE_ID
                )
            )
            special_row.addWidget(guide_button)

            mini_navi_button = QPushButton("みになび編集")
            mini_navi_button.setObjectName(
                f"miniNaviEditButton_{POE2_ACT5_UNKNOWN_START_GUIDE_ID}"
            )
            mini_navi_button.setToolTip("Act5開始時のみになび・読み上げを編集")
            mini_navi_button.setFixedWidth(100)
            mini_navi_button.setStyleSheet(Styles.BUTTON)
            mini_navi_button.clicked.connect(
                lambda checked=False, editor=special_name:
                self._open_mini_navi_editor(
                    editor, POE2_ACT5_UNKNOWN_START_GUIDE_ID
                )
            )
            special_row.addWidget(mini_navi_button)

            preview_button = QPushButton("本体でプレビュー")
            preview_button.setObjectName("act5UnknownGuidePreviewButton")
            preview_button.setToolTip(
                "設定画面を閉じ、ぽえなび本体へ一時表示します"
            )
            preview_button.setFixedWidth(125)
            preview_button.setStyleSheet(Styles.BUTTON)
            preview_button.setEnabled(callable(self.guide_preview_callback))
            preview_button.clicked.connect(self._preview_act5_unknown_guide)
            special_row.addWidget(preview_button)
            special_row.addStretch()
            special_layout.addLayout(special_row)
            self.zone_scroll_inner.addWidget(special_group)

        self.poe2_draft_name_edits = {}
        if self.poe_version == POE2 and POE2_DRAFT_ACTS and _guide_dev_editor_enabled(
            self.poe_version, poe2_draft_slot_id(POE2_DRAFT_ACTS[0], 1)
        ):
            for act in POE2_DRAFT_ACTS:
                slot_ids = [
                    poe2_draft_slot_id(act, slot)
                    for slot in range(1, poe2_draft_slot_count(act) + 1)
                ]
                if not any(slot_id in self.guide_data for slot_id in slot_ids):
                    continue
                draft_group = QGroupBox(f"Act {act}（下書きスロット）")
                draft_group.setObjectName(f"poe2DraftAct{act}Group")
                draft_layout = QVBoxLayout(draft_group)
                draft_layout.setSpacing(2)
                draft_note = QLabel(
                    "正式エリア未登録の作業枠です。仮エリア名・ガイド・みになびを保存できます。"
                )
                draft_note.setWordWrap(True)
                draft_note.setProperty("uiRole", "muted")
                draft_layout.addWidget(draft_note)
                for slot in range(1, poe2_draft_slot_count(act) + 1):
                    slot_id = poe2_draft_slot_id(act, slot)
                    draft_row = QHBoxLayout()
                    draft_row.setSpacing(5)

                    name_edit = QLineEdit(
                        get_poe2_draft_provisional_name(self.guide_data, slot_id)
                    )
                    name_edit.setObjectName(f"draftNameEdit_{slot_id}")
                    name_edit.setPlaceholderText(f"Act{act} 仮名 {slot:02d}")
                    name_edit.setFixedWidth(260)
                    name_edit.editingFinished.connect(
                        lambda sid=slot_id, editor=name_edit:
                        self._on_draft_name_editing_finished(sid, editor)
                    )
                    self.poe2_draft_name_edits[slot_id] = name_edit
                    draft_row.addWidget(name_edit)

                    guide_button = QPushButton("ガイド編集")
                    guide_button.setObjectName(f"guideEditButton_{slot_id}")
                    guide_button.setToolTip(f"{slot_id} のガイドを編集")
                    guide_button.setFixedWidth(90)
                    guide_button.setStyleSheet(Styles.BUTTON)
                    guide_button.clicked.connect(
                        lambda checked=False, editor=name_edit, sid=slot_id:
                        self._open_guide_editor(editor, sid)
                    )
                    draft_row.addWidget(guide_button)

                    mini_navi_button = QPushButton("みになび編集")
                    mini_navi_button.setObjectName(f"miniNaviEditButton_{slot_id}")
                    mini_navi_button.setToolTip(f"{slot_id} のみになび・読み上げを編集")
                    mini_navi_button.setFixedWidth(100)
                    mini_navi_button.setStyleSheet(Styles.BUTTON)
                    mini_navi_button.clicked.connect(
                        lambda checked=False, editor=name_edit, sid=slot_id:
                        self._open_mini_navi_editor(editor, sid)
                    )
                    draft_row.addWidget(mini_navi_button)

                    preview_button = QPushButton("本体でプレビュー")
                    preview_button.setObjectName(f"draftPreviewButton_{slot_id}")
                    preview_button.setToolTip(
                        "設定画面を閉じ、ぽえなび本体へ一時表示します"
                    )
                    preview_button.setFixedWidth(125)
                    preview_button.setStyleSheet(Styles.BUTTON)
                    preview_button.setEnabled(callable(self.guide_preview_callback))
                    preview_button.clicked.connect(
                        lambda checked=False, sid=slot_id, editor=name_edit:
                        self._preview_draft_guide(sid, editor)
                    )
                    draft_row.addWidget(preview_button)
                    draft_row.addStretch()
                    draft_layout.addLayout(draft_row)

                self.zone_scroll_inner.addWidget(draft_group)

        for act_name in get_act_list(self.poe_version):
            act_group = QGroupBox(act_name)
            act_group.setStyleSheet(f"""
                QGroupBox {{ 
                    color: {self.theme.text};
                    border: 1px solid rgba(176,255,123,0.3); 
                    border-radius: 4px; 
                    margin-top: 8px; 
                    font-weight: bold;
                }}
                QGroupBox::title {{ 
                    subcontrol-origin: margin; 
                    subcontrol-position: top left; 
                    padding: 0 5px; 
                }}
            """)
            act_layout = QVBoxLayout(act_group)
            act_layout.setSpacing(2)

            zones = self.zone_data.get(act_name, [])
            act_widgets = []

            for z in zones:
                if z.get("hidden", False):
                    continue
                zone_id = z.get("id", "")
                row = QHBoxLayout()
                row.setSpacing(5)
                show_dev_editors = _guide_dev_editor_enabled(
                    self.poe_version, zone_id,
                )

                level = z.get("level", 0)
                level_suffix = " [Lv動的]" if level == 0 else f" [Lv{level}]"
                name_edit = QLineEdit(f"{z.get('zone', '')}{level_suffix}")
                name_edit.setFixedWidth(260)
                name_edit.setReadOnly(True)
                name_edit.setToolTip("エリアレベルは訪問順で変動" if level == 0 else f"推奨エリアレベル: {level}")
                name_edit.setStyleSheet(f"""
                    QLineEdit {{ 
                        background: rgba(26,26,26,200); color: {self.theme.text};
                        border: 1px solid rgba(176,255,123,0.3); border-radius: 3px; 
                        padding: 3px 5px; font-size: 11px;
                    }}
                """)
                row.addWidget(name_edit)

                memo_button = QPushButton("📝 エリアメモ")
                memo_button.setToolTip(f"{z.get('zone', '')} のエリアメモを編集します")
                memo_button.setFixedWidth(105)
                memo_button.setStyleSheet(Styles.BUTTON)
                memo_button.clicked.connect(
                    lambda checked=False, zid=zone_id, zname=z.get("zone", ""):
                    self._open_area_note_editor(zid, zname)
                )
                row.addWidget(memo_button)

                if show_dev_editors:
                    guide_button = QPushButton("ガイド編集")
                    guide_button.setObjectName(f"guideEditButton_{zone_id}")
                    guide_button.setToolTip("公式ガイドを編集")
                    guide_button.setFixedWidth(90)
                    guide_button.setStyleSheet(Styles.BUTTON)
                    guide_button.clicked.connect(
                        lambda checked=False, editor=name_edit, zid=zone_id:
                        self._open_guide_editor(editor, zid)
                    )
                    row.addWidget(guide_button)

                    mini_navi_button = QPushButton("みになび編集")
                    mini_navi_button.setObjectName(f"miniNaviEditButton_{zone_id}")
                    mini_navi_button.setToolTip("みになびを編集")
                    mini_navi_button.setFixedWidth(100)
                    mini_navi_button.setStyleSheet(Styles.BUTTON)
                    mini_navi_button.clicked.connect(
                        lambda checked=False, editor=name_edit, zid=zone_id:
                        self._open_mini_navi_editor(editor, zid)
                    )
                    row.addWidget(mini_navi_button)

                    if self.poe_version == POE2:
                        if act2_route_guide_options(zone_id):
                            route_guide_button = QPushButton("分岐ガイド")
                            route_guide_button.setObjectName(
                                f"act2RouteGuideButton_{zone_id}"
                            )
                            route_guide_button.setToolTip(
                                "攻略順に応じた3パターンのガイドを編集"
                            )
                            route_guide_button.setFixedWidth(90)
                            route_guide_button.setStyleSheet(Styles.BUTTON)
                            route_guide_button.clicked.connect(
                                lambda checked=False, editor=name_edit, zid=zone_id:
                                self._open_act2_route_guide_editor(editor, zid)
                            )
                            row.addWidget(route_guide_button)

                        reward_button = QPushButton("固定報酬")
                        reward_button.setObjectName(
                            f"leagueBonusRewardButton_{zone_id}"
                        )
                        reward_button.setToolTip("リーグ固定報酬を編集")
                        reward_button.setFixedWidth(85)
                        reward_button.setStyleSheet(Styles.BUTTON)
                        reward_button.clicked.connect(
                            lambda checked=False, editor=name_edit, zid=zone_id:
                            self._open_league_bonus_reward_editor(editor, zid)
                        )
                        row.addWidget(reward_button)

                row.addStretch()
                act_layout.addLayout(row)
                act_widgets.append((name_edit, zone_id))

            add_btn = QPushButton("+ エリア追加")
            add_btn.setFixedWidth(120)
            add_btn.setStyleSheet(f"""
                QPushButton {{ 
                    background: transparent; color: rgba(176,255,123,0.6); 
                    border: 1px dashed rgba(176,255,123,0.3); border-radius: 3px; 
                    padding: 3px; font-size: 10px;
                }}
                QPushButton:hover {{ color: {self.theme.text}; }}
            """)
            add_btn.clicked.connect(lambda checked, an=act_name, al=act_layout, aw=act_widgets: self._add_zone_row(an, al, aw))
            add_btn.setEnabled(False)
            add_btn.setVisible(False)
            act_layout.addWidget(add_btn)

            self.zone_scroll_inner.addWidget(act_group)
            self.zone_spinboxes[act_name] = act_widgets

        self.zone_scroll_inner.addStretch()
        if hasattr(self, "theme"):
            self._clear_legacy_control_styles(self.zone_scroll_widget)

    def _on_draft_name_editing_finished(
        self, slot_id: str, name_edit: QLineEdit
    ):
        """仮名入力の確定時、変更があった場合のみ保存する。"""
        if upsert_poe2_draft_entry(self.guide_data, slot_id, name_edit.text()):
            self._save_edited_guide_data()

    def _flush_poe2_draft_names(self) -> bool:
        """未確定のドラフト仮名をすべてメモリへ反映し、変更があれば保存する。"""
        edits = getattr(self, "poe2_draft_name_edits", None)
        if not edits:
            return False
        changed = False
        for slot_id, name_edit in edits.items():
            if upsert_poe2_draft_entry(
                self.guide_data, slot_id, name_edit.text()
            ):
                changed = True
        if changed:
            self._save_edited_guide_data()
        return changed

    def _preview_draft_guide(self, slot_id: str, name_edit: QLineEdit):
        """ドラフトガイドを本体へ一時表示する。"""
        self._flush_poe2_draft_names()
        callback = self.guide_preview_callback
        if not callable(callback):
            return
        label = name_edit.text().strip() or poe2_draft_slot_label(slot_id)
        self.reject()
        callback(slot_id, f"{label}（下書きプレビュー）")

    def _preview_act5_unknown_guide(self):
        """開発用の暫定ガイドを、本体へ進行非保存で一時表示する。"""
        callback = self.guide_preview_callback
        if not callable(callback):
            return
        self.reject()
        callback(
            POE2_ACT5_UNKNOWN_START_GUIDE_ID,
            "Act 5開始（プレビュー）",
        )

    def _open_area_note_editor(self, zone_id: str, zone_name: str):
        """設定画面から任意エリアのエリアメモを編集して即時保存する。"""
        if not zone_id:
            return
        dialog = AreaNoteDialog(self, zone_name or zone_id, get_area_note(self.poe_version, zone_id))
        if dialog.exec():
            set_area_note(self.poe_version, zone_id, dialog.content())

    def _on_poe_version_changed(self, poe_version: str, checked: bool):
        if not checked or self.poe_version == poe_version:
            return
        self._flush_poe2_draft_names()
        self._save_current_zone_ui_to_memory()
        self.poe_version = poe_version
        self.zone_data = self.zone_data_by_version.get(poe_version, self._default_zone_data_for_version(poe_version))
        self.guide_data = load_guide_data(self.poe_version)
        self.town_zones_edit.setPlainText("\n".join(self.town_zones_by_version.get(self.poe_version, get_town_zones(self.poe_version))))
        self.voicevox_group.setVisible(self.poe_version == POE2)
        self._rebuild_zone_tab()
        self._refresh_version_specific_tabs()
        self._refresh_app_mode_availability()
        self._refresh_version_specific_controls()

    def _refresh_version_specific_controls(self):
        """選択中のゲーム版で利用できる設定だけを表示する。"""
        poe1_selected = self.poe_version == POE1
        self.poetore_capture_chat_row.setVisible(
            is_feature_supported(POETORE_CAPTURE_CHAT, self.poe_version)
        )
        self.poetore_close_chat_row.setVisible(
            is_feature_supported(POETORE_CLOSE_CHAT, self.poe_version)
        )
        self.monastery_row.setVisible(poe1_selected)
        self.map_check_row.setVisible(poe1_selected)
        self.gem_shop_search_settings.setVisible(poe1_selected)
        self.poe1_route_act3_row_widget.setVisible(poe1_selected)
        self.poe1_route_act8_row_widget.setVisible(poe1_selected)

    def _refresh_app_mode_availability(self):
        supported = is_feature_supported(POETORE, self.poe_version)
        poetore_radio = self.app_mode_radios[POETORE_MODE]
        poetore_radio.setEnabled(supported)
        poetore_radio.setToolTip("" if supported else "PoE2版は現在テスト中です")
        if not supported:
            if poetore_radio.isChecked():
                self.app_mode_radios[POENAVI_MODE].setChecked(True)

    def accept(self):
        if (
            self.poe_version == POE1
            and not self.gem_shop_search_term_review.validate_term_overrides()
        ):
            return
        self._flush_poe2_draft_names()
        hotkeys = {
            "start_stop": self.start_stop_btn.key_text,
            "reset": self.reset_btn.key_text,
            "lap": self.lap_btn.key_text,
            "undo_lap": self.undo_lap_btn.key_text,
            "click_through": self.click_through_btn.key_text,
            "logout": self.logout_btn.key_text,
            "exit": self.exit_btn.key_text,
            "monastery": self.monastery_btn.key_text,
            "search_string_test": self.search_string_test_btn.key_text,
            "poetore_capture": self.poetore_capture_btn.key_text,
            "poetore_auto_hide": self.poetore_auto_hide_btn.key_text,
            "poetore_close": self.poetore_close_btn.key_text,
            "map_check": self.map_check_btn.key_text,
            "gem_shop_search": self.gem_shop_search_btn.key_text,
            "cheat_sheets_toggle": self.cheat_sheets_toggle_btn.key_text,
        }
        if self.poe_version == POE2:
            hotkeys.pop("monastery")
            hotkeys.pop("map_check")
            hotkeys.pop("gem_shop_search")
        if is_feature_supported(POETORE_CAPTURE_CHAT, self.poe_version):
            hotkeys[POETORE_CAPTURE_CHAT] = self.poetore_capture_chat_btn.key_text
        if is_feature_supported(POETORE_CLOSE_CHAT, self.poe_version):
            hotkeys[POETORE_CLOSE_CHAT] = self.poetore_close_chat_btn.key_text
        hotkey_widgets = {
            "start_stop": self.start_stop_btn,
            "reset": self.reset_btn,
            "lap": self.lap_btn,
            "undo_lap": self.undo_lap_btn,
            "click_through": self.click_through_btn,
            "logout": self.logout_btn,
            "exit": self.exit_btn,
            "monastery": self.monastery_btn,
            "search_string_test": self.search_string_test_btn,
            "poetore_capture": self.poetore_capture_btn,
            POETORE_CAPTURE_CHAT: self.poetore_capture_chat_btn,
            "poetore_auto_hide": self.poetore_auto_hide_btn,
            "poetore_close": self.poetore_close_btn,
            POETORE_CLOSE_CHAT: self.poetore_close_chat_btn,
            "map_check": self.map_check_btn,
            "gem_shop_search": self.gem_shop_search_btn,
            "cheat_sheets_toggle": self.cheat_sheets_toggle_btn,
        }
        labels = {
            "start_stop": "開始/停止",
            "reset": "リセット",
            "lap": "ラップ（次のAct）",
            "undo_lap": "ラップ取消",
            "click_through": "クリックスルー",
            "logout": "ログアウト",
            "exit": "キャラクター選択へ戻る",
            "monastery": "修道院へ移動",
            "search_string_test": "検索文字列の貼り付け",
            "poetore_capture": "ぽえとれ検索（操作モード）",
            POETORE_CAPTURE_CHAT: POETORE_CAPTURE_CHAT_LABEL,
            "poetore_auto_hide": "ぽえとれ検索（AUTO-HIDE）",
            "poetore_close": "ぽえとれを閉じる",
            POETORE_CLOSE_CHAT: POETORE_CLOSE_CHAT_LABEL,
            "map_check": "Map Modチェック",
            "gem_shop_search": "ジェムショップ検索",
            "cheat_sheets_toggle": "Cheat sheets表示",
        }
        labels.update(self.custom_commands_widget.hotkey_labels())
        hotkey_widgets.update(self.custom_commands_widget.hotkey_widgets())
        clear_hotkey_conflict_highlights(hotkey_widgets)
        if not self.custom_commands_widget.validate(
            hotkeys,
            lambda duplicates: show_hotkey_duplicate_dialog(
                self, duplicates, labels, hotkey_widgets
            ),
        ):
            return
        super().accept()

    def _mark_mini_navi_position_for_reset(self):
        self._reset_mini_navi_position = True
        self.mini_navi_position_reset_note.setText("保存時にリセットします")
        self.reset_mini_navi_position_button.setEnabled(False)

    def get_settings(self):
        self._flush_poe2_draft_names()
        self._save_current_zone_ui_to_memory()
        self.town_zones_by_version[self.poe_version] = [z.strip() for z in self.town_zones_edit.toPlainText().split("\n") if z.strip()]

        # エリア一覧は実際に編集された時だけ保存する。
        self.zone_data_changed = (
            self.zone_data_by_version != self._initial_zone_data_by_version
            or self.town_zones_by_version != self._initial_town_zones_by_version
        )
        if self.zone_data_changed:
            save_zone_master_data(
                self.zone_data_by_version,
                self.town_zones_by_version,
            )
        
        def normalize_log_path(text: str) -> str:
            # Explorerの「パスのコピー」は前後に引用符を付けるため、保存時に外側だけ除去する
            return text.strip().strip('"').strip("'").strip()
        
        mini_navi_overlay_config = dict(self.current_config.get("mini_guide_overlay", {}))
        mini_navi_overlay_config["display_mode"] = self.mini_navi_display_mode_combo.currentData()
        mini_navi_overlay_config["font_size"] = self.mini_navi_font_size_combo.currentData()
        mini_navi_overlay_config["window_opacity"] = self.mini_navi_window_opacity_slider.value()
        mini_navi_overlay_config["text_opacity"] = self.mini_navi_text_opacity_slider.value()
        mini_navi_overlay_config["topmost_mode"] = self.mini_navi_topmost_mode_combo.currentData()
        mini_navi_overlay_config.pop("always_on_top", None)
        mini_navi_overlay_config["fade_enabled"] = self.mini_navi_fade_enabled_cb.isChecked()
        if self._reset_mini_navi_position:
            mini_navi_overlay_config.pop("position", None)
            mini_navi_overlay_config.pop("compact_geometry", None)
        startup_config = self.current_config.get("startup")
        startup_config = dict(startup_config) if isinstance(startup_config, dict) else {}
        selected_app_mode = next(
            (
                mode for mode, radio in self.app_mode_radios.items()
                if radio.isChecked()
            ),
            POENAVI_MODE,
        )
        if not is_feature_supported(POETORE, self.poe_version):
            selected_app_mode = POENAVI_MODE
        skip_selector = self.skip_startup_selector_checkbox.isChecked()
        startup_config["show_mode_selector"] = not skip_selector
        startup_config["preferred_mode"] = normalize_app_mode(selected_app_mode)
        startup_config.setdefault("windows_autostart_poetore", False)
        poetore_config = dict(self.current_config.get("poetore", {}))
        voicevox_config = self.current_config.get("voicevox", {})
        voicevox_config = dict(voicevox_config) if isinstance(voicevox_config, dict) else {}
        if self.poe_version == POE2:
            voicevox_config.update({
                "enabled": self.voicevox_enabled_cb.isChecked(),
                "speaker_id": int(voicevox_config.get("speaker_id", 3)),
                "speed_scale": self.voicevox_speed_spin.value(),
                "pause_length_scale": self.voicevox_pause_length_spin.value(),
                "post_phoneme_length": self.voicevox_post_phoneme_spin.value(),
                "volume_scale": self.voicevox_volume_spin.value(),
            })

        return {
            "startup": startup_config,
            "hotkeys": {
                "start_stop": self.start_stop_btn.key_text,
                "reset": self.reset_btn.key_text,
                "lap": self.lap_btn.key_text,
                "undo_lap": self.undo_lap_btn.key_text,
                "click_through": self.click_through_btn.key_text,
                "logout": self.logout_btn.key_text,
                "exit": self.exit_btn.key_text,
                "monastery": self.monastery_btn.key_text,
                "search_string_test": self.search_string_test_btn.key_text,
                "poetore_capture": self.poetore_capture_btn.key_text,
                POETORE_CAPTURE_CHAT: self.poetore_capture_chat_btn.key_text,
                "poetore_auto_hide": self.poetore_auto_hide_btn.key_text,
                "poetore_close": self.poetore_close_btn.key_text,
                POETORE_CLOSE_CHAT: self.poetore_close_chat_btn.key_text,
                "map_check": self.map_check_btn.key_text,
                "gem_shop_search": self.gem_shop_search_btn.key_text,
                "cheat_sheets_toggle": self.cheat_sheets_toggle_btn.key_text,
            },
            "custom_commands": self.custom_commands_widget.commands(),
            "poetore": poetore_config,
            "voicevox": voicevox_config,
            "logout_enabled": self.logout_enabled_cb.isChecked(),
            "stash_tab_scroll_enabled": self.stash_tab_scroll_enabled_cb.isChecked(),
            "gem_shop_search_include_reward_purchases": self.gem_shop_search_include_reward_purchases_cb.isChecked(),
            "gem_shop_search_hold_seconds": self.gem_shop_search_hold_seconds_spin.value(),
            "gem_shop_search_term_overrides": self.gem_shop_search_term_review.get_term_overrides(),
            "client_log_paths": {
                POE1: normalize_log_path(self.log_path_edits[POE1].text()),
                POE2: normalize_log_path(self.log_path_edits[POE2].text()),
            },
            "poe_version": self.poe_version,
            "poe_version_mode": self.poe_version if skip_selector else "ask",
            "guide_font_size": self.guide_font_spin.value(),
            "timer_size": self.timer_size_combo.currentData(),
            "confirm_reset": self.confirm_reset_cb.isChecked(),
            "window_opacity": self.opacity_slider.value(),
            "text_opacity": self.text_opacity_slider.value(),
            "window_locked": self.window_lock_check.isChecked(),
            "topmost_mode": self.topmost_mode_combo.currentData(),
            "display_monitor": self.monitor_combo.currentData(),
            "snap_to_right_edge": self.snap_right_edge_cb.isChecked(),
            "reset_window_position_on_startup": (
                self.reset_window_position_on_startup_cb.isChecked()
            ),
            "auto_open_map": self.auto_open_map_check.isChecked(),
            "auto_position_map": self.auto_position_map_check.isChecked(),
            "poe1_route_act3": self.poe1_route_act3_combo.currentData(),
            "poe1_route_act8": self.poe1_route_act8_combo.currentData(),
            "mini_guide_overlay": mini_navi_overlay_config,
        }
