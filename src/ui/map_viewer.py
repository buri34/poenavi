"""
マップ画像サムネイル一覧 + クリック拡大表示
maps/PoE1/<ゾーン名>/ または maps/PoE2/<ゾーン名>/ フォルダ内の画像を自動読み込み
"""

import os
import sys
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QDialog, QScrollArea, QSizePolicy
)
from PySide6.QtCore import Qt, QSize, Signal, QPoint, QRect
from PySide6.QtGui import QPixmap, QCursor, QPainter


# サポートする画像拡張子
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

# サムネイルサイズ


def geometry_inside_available_screens(
    geometry: QRect, available_geometries: list[QRect],
) -> QRect:
    """Place the whole map viewer inside the nearest monitor work area."""
    if not available_geometries:
        return QRect(geometry)
    center = geometry.center()
    intersecting = [
        available for available in available_geometries
        if available.intersects(geometry)
    ]
    candidates = intersecting or available_geometries
    target = min(
        candidates,
        key=lambda available: (
            available.center().x() - center.x()
        ) ** 2 + (
            available.center().y() - center.y()
        ) ** 2,
    )
    width = min(geometry.width(), target.width())
    height = min(geometry.height(), target.height())
    max_x = target.right() - width + 1
    max_y = target.bottom() - height + 1
    x = min(max(geometry.x(), target.left()), max_x)
    y = min(max(geometry.y(), target.top()), max_y)
    return QRect(x, y, width, height)


def get_maps_dir():
    """mapsフォルダのパス（exeフォルダ優先 → _MEIPASS）"""
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        if os.path.isdir(os.path.join(exe_dir, "maps")):
            return os.path.join(exe_dir, "maps")
        return os.path.join(getattr(sys, '_MEIPASS', exe_dir), "maps")
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "maps"
    )


def load_zone_maps(zone_name: str, part2: bool = False, route: str = "", poe_version: str = "PoE1") -> list[str]:
    """
    ゾーン名に対応するマップ画像パスのリストを返す
    検索優先順位:
      1. ゾーン名~ルート#2 (Part2 + ルート指定)
      2. ゾーン名~ルート    (ルート指定)
      3. ゾーン名#2         (Part2)
      4. ゾーン名            (デフォルト)
    """
    maps_dir = os.path.join(get_maps_dir(), poe_version)
    
    if route and part2:
        rd = os.path.join(maps_dir, f"{zone_name}~{route}#2")
        if os.path.isdir(rd):
            return _list_images(rd)
    
    if route:
        rd = os.path.join(maps_dir, f"{zone_name}~{route}")
        if os.path.isdir(rd):
            return _list_images(rd)
    
    if part2:
        p2_dir = os.path.join(maps_dir, f"{zone_name}#2")
        if os.path.isdir(p2_dir):
            return _list_images(p2_dir)
    
    zone_dir = os.path.join(maps_dir, zone_name)
    if os.path.isdir(zone_dir):
        return _list_images(zone_dir)
    
    return []


def _list_images(directory: str) -> list[str]:
    """ディレクトリ内の画像ファイルをソートして返す"""
    files = []
    for f in sorted(os.listdir(directory)):
        if f.lower().endswith(IMAGE_EXTENSIONS):
            files.append(os.path.join(directory, f))
    return files


class ClickableThumb(QLabel):
    """クリック可能なサムネイルラベル"""
    clicked = Signal(str)  # ファイルパスを送出
    
    def __init__(self, image_path: str, parent=None):
        super().__init__(parent)
        self.image_path = image_path
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(f"マップを拡大：{os.path.basename(image_path)}")
        self.setToolTip("マップを拡大（Enter / Space）")
        self.setStyleSheet("""
            QLabel {
                border: 1px solid rgba(176, 255, 123, 0.3);
                border-radius: 4px;
                background: rgba(0, 0, 0, 100);
            }
            QLabel:hover {
                border: 1px solid rgba(176, 255, 123, 0.7);
            }
            QLabel:focus { border: 2px solid #d9f8c3; }
        """)
        self.setAlignment(Qt.AlignCenter)
        
        self._source = QPixmap(image_path)

    def fit_preview(self, max_width):
        if self._source.isNull():
            self.setText("画像を読み込めません")
            self.setWordWrap(True)
            self.setFixedSize(max_width, 64)
            return
        scaled = self._source.scaled(max_width - 8, 250, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(scaled)
        self.setFixedSize(scaled.width() + 8, scaled.height() + 8)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if not event.isAutoRepeat():
                self.clicked.emit(self.image_path)
            event.accept()
        else:
            super().keyPressEvent(event)
    
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.image_path)


class MapImageDialog(QDialog):
    """拡大画像表示ダイアログ（リサイズ可能、サイズ保持）"""
    
    def __init__(self, image_path: str, all_paths: list[str] = None, poe_version: str = "PoE1", parent=None):
        super().__init__(parent)
        # 本体が最小化・非表示でも、画像ビューアを閉じただけでアプリを終了させない。
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.image_path = image_path
        self.poe_version = poe_version
        self.all_paths = all_paths or [image_path]
        self.current_index = self.all_paths.index(image_path) if image_path in self.all_paths else 0
        self._pixmaps = {}  # キャッシュ
        self._target_pos = None

        self.setWindowTitle(os.path.basename(image_path))
        from src.utils.config_manager import ConfigManager
        flags = Qt.Dialog
        if ConfigManager.load_config().get("always_on_top", True):
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setStyleSheet("background: #111122;")
        self.setMinimumSize(200, 150)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        
        self.notice_label = QLabel(
            "リーグ毎でPoE2はマップ構造自体が大きく変わり、掲載画像が現行リーグと異なる場合があるため、参考情報としてご利用ください。"
        )
        self.notice_label.setWordWrap(True)
        self.notice_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.notice_label.setStyleSheet("color: #ffc832; font-size: 13px; padding: 4px 6px;")
        layout.addWidget(self.notice_label)
        self.notice_label.setVisible(self.poe_version == "PoE2")

        # 画像ラベル
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setStyleSheet("background: transparent; color: #d9e5d5;")
        layout.addWidget(self.image_label, stretch=1)
        
        # ファイル名 + ナビ表示
        self.info_label = QLabel()
        self.info_label.setAlignment(Qt.AlignCenter)
        self.info_label.setStyleSheet("color: #888888; font-size: 13px; margin-top: 5px;")
        layout.addWidget(self.info_label)
        
        # 保存されたサイズを復元
        from src.utils.config_manager import ConfigManager
        config = ConfigManager.load_config()
        saved_w = config.get("map_viewer_width", 0)
        saved_h = config.get("map_viewer_height", 0)
        
        if saved_w > 0 and saved_h > 0:
            self.resize(saved_w, saved_h)
            self._show_image()
        else:
            self._show_image(initial=True)
    
    def _get_pixmap(self, path: str) -> QPixmap:
        if path not in self._pixmaps:
            self._pixmaps[path] = QPixmap(path)
        return self._pixmaps[path]
    
    def _show_image(self, initial=False):
        path = self.all_paths[self.current_index]
        self.image_path = path
        pix = self._get_pixmap(path)
        if not pix.isNull():
            if initial:
                # 初回はモニター60%に合わせる
                from PySide6.QtWidgets import QApplication
                screen = QApplication.primaryScreen()
                if screen:
                    screen_size = screen.availableSize()
                    max_w = int(screen_size.width() * 0.6)
                    max_h = int(screen_size.height() * 0.6)
                else:
                    max_w, max_h = 600, 450
                scaled = pix.scaled(max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.resize(scaled.width() + 20, scaled.height() + 50)
            
            # ダイアログの現在サイズに合わせて画像をフィット
            avail_w = self.width() - 20
            avail_h = self.height() - 50
            scaled = pix.scaled(avail_w, avail_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.image_label.setPixmap(scaled)
        else:
            self.image_label.setText("画像を読み込めません")

        fname = os.path.basename(path)
        total = len(self.all_paths)
        idx = self.current_index + 1
        nav_hint = "画像の左右いずれかを左クリック、または←→キーで切替 / ESCで閉じる" if total > 1 else "ESCで閉じる"
        self.info_label.setText(f"{fname}  ({idx}/{total})   {nav_hint}")
        self.setWindowTitle(f"{fname} ({idx}/{total})")
    
    def _apply_position(self, pos):
        from PySide6.QtWidgets import QApplication
        geometry = QRect(pos, self.size())
        corrected = geometry_inside_available_screens(
            geometry,
            [screen.availableGeometry() for screen in QApplication.screens()],
        )
        if corrected.size() != self.size():
            self.resize(corrected.size())
        self.move(corrected.topLeft())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # リサイズ時に画像を再フィット
        if self.all_paths:
            self._show_image()
    
    def closeEvent(self, event):
        # サイズを保存
        from src.utils.config_manager import ConfigManager
        config = ConfigManager.load_config()
        config["map_viewer_width"] = self.width()
        config["map_viewer_height"] = self.height()
        ConfigManager.save_config(config)
        super().closeEvent(event)
    
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and len(self.all_paths) > 1:
            # ダイアログの左半分クリック → 前へ、右半分 → 次へ
            if event.position().x() >= self.width() / 2:
                if self.current_index < len(self.all_paths) - 1:
                    self.current_index += 1
                    self._show_image()
            else:
                if self.current_index > 0:
                    self.current_index -= 1
                    self._show_image()
        else:
            super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()
        elif event.key() in (Qt.Key_Right, Qt.Key_Space):
            if self.current_index < len(self.all_paths) - 1:
                self.current_index += 1
                self._show_image()
        elif event.key() == Qt.Key_Left:
            if self.current_index > 0:
                self.current_index -= 1
                self._show_image()


class MapThumbnailWidget(QWidget):
    """表示エリアのマップを横スクロールで閲覧するプレビュー。"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_paths = []
        self._thumbs = []
        self._open_dialog = None
        self._return_focus = None
        self.auto_open = False
        self.auto_position = True
        self._poe_version = "PoE1"
        
        self.setStyleSheet("background: transparent;")
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 6, 0, 0)
        main_layout.setSpacing(6)
        main_layout.setAlignment(Qt.AlignTop)
        
        # ヘッダ
        self.header_label = QLabel("表示エリア：未検知")
        self.header_label.setTextFormat(Qt.PlainText)
        self.header_label.setWordWrap(True)
        self.header_label.setStyleSheet("color: #d9e5d5; font-size: 15px; font-weight: bold;")
        heading = QHBoxLayout()
        heading.addWidget(self.header_label, 1)
        self.preview_hint = QLabel("画像を選んで拡大")
        self.preview_hint.setStyleSheet("color: #b5c0b3; font-size: 11px;")
        heading.addWidget(self.preview_hint)
        main_layout.addLayout(heading)
        
        # サムネイルコンテナ（横幅でメインウィンドウを拘束しないようスクロール内に置く）
        self.thumb_scroll = QScrollArea()
        self.thumb_scroll.setWidgetResizable(False)
        self.thumb_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.thumb_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.thumb_scroll.setFrameShape(QScrollArea.NoFrame)
        self.thumb_scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.thumb_scroll.setMinimumWidth(0)
        self.thumb_scroll.setStyleSheet("""
            QScrollArea { border: none; background: transparent; }
            QScrollBar:horizontal {
                height: 16px;
                background: rgba(176,255,123,0.08);
                border-radius: 7px;
                margin: 2px 0;
            }
            QScrollBar::handle:horizontal {
                min-width: 36px;
                background: rgba(176,255,123,0.55);
                border-radius: 7px;
            }
            QScrollBar::handle:horizontal:hover { background: rgba(176,255,123,0.85); }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; height: 0; }
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
        """)

        self.thumb_container = QWidget()
        self.thumb_container.setStyleSheet("background: transparent;")
        self.thumb_container.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.thumb_container_layout = QVBoxLayout(self.thumb_container)
        self.thumb_container_layout.setContentsMargins(0, 2, 0, 2)
        self.thumb_container_layout.setSpacing(4)

        self.thumb_scroll.setWidget(self.thumb_container)
        main_layout.addWidget(self.thumb_scroll)
    
    def load_maps(self, zone_name: str, part2: bool = False, zone_changed: bool = False, route: str = "", poe_version: str = "PoE1"):
        """ゾーンのマップ画像を読み込んで表示"""
        paths = load_zone_maps(zone_name, part2=part2, route=route, poe_version=poe_version)
        paths_changed = paths != self.current_paths or poe_version != self._poe_version

        # 開いているマップダイアログは、実際に別マップへ切り替わる時だけ閉じる。
        # レベルアップ等の同一エリア再評価では、表示中の拡大画像を維持する。
        if self._open_dialog is not None and paths_changed:
            self._return_focus = None
            self._open_dialog.close()
            self._open_dialog = None

        self._poe_version = poe_version
        self.current_paths = paths
        self.header_label.setText(f"表示エリア：{zone_name}" if zone_name else "表示エリア：未検知")
        if not paths:
            self._clear_thumbs()
            self.setVisible(False)
            return

        self.setVisible(True)
        count = f"（{len(paths)}枚）" if len(paths) > 1 else ""
        self.preview_hint.setText(f"画像を選んで拡大{count}")
        if not paths_changed and self._thumbs:
            if self.auto_open and zone_changed:
                self.open_first_map()
            return
        self._clear_thumbs()
        
        row_layout = QHBoxLayout()
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        row_layout.setAlignment(Qt.AlignLeft)
        self.thumb_container_layout.addLayout(row_layout)

        for p in paths:
            thumb = ClickableThumb(p, self.thumb_container)
            thumb.clicked.connect(lambda path, source=thumb: self._on_thumb_clicked(path, source=source))
            self._thumbs.append(thumb)
            row_layout.addWidget(thumb)

        self._fit_previews()

        # auto_open が有効 かつ エリア移動時のみ自動的にダイアログを開く
        if self.auto_open and zone_changed and paths:
            self.open_first_map()


    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit_previews()

    def _fit_previews(self):
        if not self._thumbs:
            return
        width_cap = 460 if len(self._thumbs) == 1 else 300
        preview_width = min(width_cap, max(44, self.width()))
        for thumb in self._thumbs:
            thumb.fit_preview(preview_width)
        total_width = sum(thumb.width() for thumb in self._thumbs) + (len(self._thumbs) - 1) * 6
        height = max(thumb.height() for thumb in self._thumbs) + 4
        self.thumb_container.setFixedSize(total_width, height)
        bar_height = self.thumb_scroll.horizontalScrollBar().sizeHint().height()
        self.thumb_scroll.setFixedHeight(height + (bar_height if total_width > self.width() else 0))

    def wheelEvent(self, event):
        """マップ上でホイールした時は横スクロールとして扱う。"""
        if self.current_paths and hasattr(self, "thumb_scroll"):
            bar = self.thumb_scroll.horizontalScrollBar()
            if bar.maximum() > 0:
                delta = event.angleDelta().y() or event.angleDelta().x()
                if delta:
                    bar.setValue(bar.value() - delta)
                    event.accept()
                    return
        super().wheelEvent(event)

    def open_first_map(self):
        """現在読み込んでいるマップの先頭画像を開く"""
        if self.current_paths and self._open_dialog is None:
            self._on_thumb_clicked(self.current_paths[0])

    def _on_thumb_clicked(self, image_path: str, *, source=None):
        """サムネイル選択 → 拡大表示（メインウィンドウと同じモニターに配置）"""
        if source is not None:
            self._return_focus = source
        if self._open_dialog is not None:
            dialog = self._open_dialog
            if image_path in dialog.all_paths:
                dialog.current_index = dialog.all_paths.index(image_path)
                dialog._show_image()
            self._open_dialog.raise_()
            self._open_dialog.activateWindow()
            return
        # 親なしで作成（exec()による親基準の中央配置を防ぐ）
        dialog = MapImageDialog(image_path, all_paths=self.current_paths, poe_version=getattr(self, '_poe_version', 'PoE1'), parent=None)

        # メインウィンドウがいるモニター基準で隣に配置
        if self.auto_position:
            main_win = self.window()
            if main_win:
                from PySide6.QtWidgets import QApplication
                main_geo = main_win.frameGeometry()
                dialog_w = dialog.width()
                dialog_h = dialog.height()

                # メインウィンドウがいるモニターを特定
                main_center = main_geo.center()
                screen = QApplication.screenAt(main_center)
                if not screen:
                    screen = QApplication.primaryScreen()
                if screen:
                    sg = screen.availableGeometry()

                    # 左側にぴったりくっつけて配置（同じモニター内に収める）
                    left_x = main_geo.left() - dialog_w
                    right_x = main_geo.right() + 1

                    if left_x >= sg.left():
                        x = left_x
                    elif right_x + dialog_w <= sg.left() + sg.width():
                        x = right_x
                    else:
                        x = sg.left()

                    # 縦位置はメインウィンドウの上端に合わせる（画面内に収める）
                    y = main_geo.top()
                    if y + dialog_h > sg.top() + sg.height():
                        y = max(sg.top(), sg.top() + sg.height() - dialog_h)

                    dialog._target_pos = QPoint(x, y)

        # auto_positionがOFFの場合、サムネイルのすぐ上・中央揃えで表示
        if dialog._target_pos is None:
            main_win = self.window()
            if main_win:
                main_geo = main_win.frameGeometry()
                dialog_w = dialog.width()
                dialog_h = dialog.height()
                # X: メインウィンドウの中央にダイアログの中央を合わせる
                x = main_geo.left() + (main_geo.width() - dialog_w) // 2
                # Y: サムネイル領域の画面上端のすぐ上にダイアログ下端を合わせる
                thumb_global_y = self.mapToGlobal(QPoint(0, 0)).y()
                y = thumb_global_y - dialog_h - 5
                if y < 0:
                    y = 0
                dialog._target_pos = QPoint(x, y)

        if dialog._target_pos is not None:
            dialog._apply_position(dialog._target_pos)
        self._open_dialog = dialog
        dialog.finished.connect(self._on_dialog_closed)
        dialog.open()
    
    def _on_dialog_closed(self):
        """ダイアログが閉じられた時の後片付け"""
        self._open_dialog = None
        source, self._return_focus = self._return_focus, None
        if source is not None and source in self._thumbs and source.isVisible():
            # This was a manual preview; Qt stores its child focus even if the
            # platform activates the originating window after finished().
            source.setFocus(Qt.OtherFocusReason)

    def _clear_thumbs(self):
        """サムネイルを全削除"""
        for thumb in self._thumbs:
            thumb.deleteLater()
        self._thumbs = []
        # 行レイアウトも削除
        while self.thumb_container_layout.count():
            item = self.thumb_container_layout.takeAt(0)
            layout = item.layout()
            if layout:
                while layout.count():
                    layout.takeAt(0)
                # QLayoutはdeleteLater不要、親から外せばGCされる
    
    def clear(self):
        """表示をクリア"""
        if self._open_dialog is not None:
            self._return_focus = None
            self._open_dialog.close()
            self._open_dialog = None
        self._clear_thumbs()
        self.thumb_container.setFixedSize(0, 0)
        self.current_paths = []
        self.setVisible(False)
