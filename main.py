import sys
import os
import json
import time
import hashlib
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap, QColor, QPen, QFont, QPainter
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QListWidget, QListWidgetItem,
                               QLineEdit, QSystemTrayIcon, QMenu,
                               QDialog, QTextEdit, QStyle)

# ---------- 全局缓存目录 ----------
CACHE_DIR = "./clip_cache"
HISTORY_FILE = "history.json"
MAX_HISTORY = 200

if not os.path.exists(CACHE_DIR):
    os.makedirs(CACHE_DIR)

# ---------- 数据模型 ----------
class ClipItem:
    def __init__(self, content_type, data, timestamp=None, pinned=False):
        self.content_type = content_type  # 'text' or 'image'
        self.data = data                  # 文本字符串 或 图片路径
        self.timestamp = timestamp or time.time()
        self.pinned = pinned

    def to_dict(self):
        return {
            "type": self.content_type,
            "data": self.data,
            "timestamp": self.timestamp,
            "pinned": self.pinned
        }

    @staticmethod
    def from_dict(d):
        return ClipItem(d["type"], d["data"], d["timestamp"], d["pinned"])

# ---------- 列表项卡片（附操作按钮，图片显示缩略图） ----------
class HistoryItemWidget(QWidget):
    def __init__(self, display_text, item_data, copy_callback, pin_callback, expand_callback, delete_callback):
        super().__init__()
        self.item_data = item_data
        self.copy_callback = copy_callback
        self.pin_callback = pin_callback
        self._long_text = item_data.content_type == 'text' and len(item_data.data) > 60

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)

        if item_data.content_type == 'image':
            pixmap = QPixmap(item_data.data)
            self.thumb_label = QLabel()
            if not pixmap.isNull():
                thumb = pixmap.scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.thumb_label.setPixmap(thumb)
                self.thumb_label.setFixedSize(36, 36)
            else:
                self.thumb_label.setText("[图片]")
                self.thumb_label.setStyleSheet("color: #888;")
            layout.addWidget(self.thumb_label)
            self.text_label = QLabel("[图片]")
            self.text_label.setStyleSheet("color: #e0e0e0;")
            layout.addWidget(self.text_label, 1)
        else:
            self.text_label = QLabel(display_text)
            self.text_label.setStyleSheet("color: #e0e0e0;")
            self.text_label.setWordWrap(False)
            layout.addWidget(self.text_label, 1)

        btn_base = """
            QPushButton {
                color: white; border: none; font-size: 11px; padding: 0 6px;
                border-radius: 5px;
            }
        """
        # 展开按钮
        self.expand_btn = QPushButton("展开")
        self.expand_btn.setFixedSize(38, 24)
        self.expand_btn.setStyleSheet(btn_base + "QPushButton { background-color: rgba(80,160,255,0.6); } QPushButton:hover { background-color: rgba(80,160,255,0.9); }")
        if self._long_text:
            self.expand_btn.clicked.connect(lambda: expand_callback(self.item_data))
        else:
            self.expand_btn.hide()
        layout.addWidget(self.expand_btn)

        # 固定按钮
        pin_text = "已固定" if item_data.pinned else "固定"
        pin_color = "rgba(255,170,40,0.85)" if item_data.pinned else "rgba(255,180,40,0.55)"
        pin_hover = "rgba(255,170,40,1.0)" if item_data.pinned else "rgba(255,180,40,0.85)"
        self.pin_btn = QPushButton(pin_text)
        self.pin_btn.setFixedSize(42, 24)
        self.pin_btn.setStyleSheet(btn_base + f"QPushButton {{ background-color: {pin_color}; }} QPushButton:hover {{ background-color: {pin_hover}; }}")
        self.pin_btn.clicked.connect(lambda: pin_callback(self.item_data))
        layout.addWidget(self.pin_btn)

        # 复制按钮
        self.copy_btn = QPushButton("复制")
        self.copy_btn.setFixedSize(38, 24)
        self.copy_btn.setStyleSheet(btn_base + "QPushButton { background-color: rgba(45,140,240,0.7); } QPushButton:hover { background-color: rgba(45,140,240,0.95); }")
        self.copy_btn.clicked.connect(lambda: self.copy_callback(self.item_data))
        layout.addWidget(self.copy_btn)

        # 删除按钮
        self.del_btn = QPushButton("删除")
        self.del_btn.setFixedSize(38, 24)
        self.del_btn.setStyleSheet(btn_base + "QPushButton { background-color: rgba(200,60,60,0.55); } QPushButton:hover { background-color: rgba(230,80,80,0.85); }")
        self.del_btn.clicked.connect(lambda: delete_callback(self.item_data))
        layout.addWidget(self.del_btn)

    def mouseDoubleClickEvent(self, event):
        self.copy_callback(self.item_data)
        super().mouseDoubleClickEvent(event)


# ---------- 悬浮球 ----------
class FloatingBall(QWidget):
    def __init__(self, parent_window):
        super().__init__()
        self.parent_window = parent_window
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_Hover, True)
        self.setFixedSize(56, 56)
        self._pressed_pos = None
        self._hovered = False

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(28, 28, 38, 230))
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.drawEllipse(self.rect().adjusted(1, 1, -1, -1))

        if self._hovered:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(45, 140, 240, 120), 2))
            painter.drawEllipse(self.rect().adjusted(2, 2, -2, -2))

        painter.setPen(QColor(45, 140, 240))
        font = QFont("Microsoft YaHei", 18)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignCenter, "C")

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed_pos = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and self._pressed_pos is not None:
            win = self.windowHandle()
            if win:
                win.startSystemMove()
            self._pressed_pos = None

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._pressed_pos is not None:
            if (event.globalPosition().toPoint() - self._pressed_pos).manhattanLength() < 15:
                self.parent_window.show_normal()
                self.hide()
        self._pressed_pos = None


# ---------- 主窗口 ----------
class GlassClip(QWidget):
    def __init__(self):
        super().__init__()
        self.history = []  # 存储 ClipItem 对象
        self.load_history()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(620, 480)
        self.drag_pos = None
        self.ignore_next_clipboard = False  # 防止自己复制时触发循环
        
        self.floating_ball = FloatingBall(self)
        self.init_ui()
        self.setup_tray()
        self.setup_clipboard_listener()
        self.populate_list()

    def init_ui(self):
        # 主容器
        self.central = QWidget(self)
        self.central.setObjectName("CentralWidget")
        self.central.setStyleSheet("""
            #CentralWidget {
                background-color: rgba(28, 28, 38, 0.82);
                border-radius: 20px;
                border: 1px solid rgba(255, 255, 255, 0.08);
            }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.central)

        inner = QVBoxLayout(self.central)
        inner.setSpacing(10)
        inner.setContentsMargins(18, 18, 18, 18)

        # 标题栏（拖拽区域+关闭按钮）
        title_layout = QHBoxLayout()
        title_label = QLabel("剪贴板助手")
        title_label.setStyleSheet("color: #e0e0e0; font-size: 16px; font-weight: bold;")
        title_layout.addWidget(title_label)
        title_layout.addStretch()

        # 最小化到悬浮球
        min_btn = QPushButton("─")
        min_btn.setFixedSize(30, 30)
        min_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #aaa;
                border-radius: 15px;
                border: none;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: rgba(255,255,255,0.12);
                color: white;
            }
        """)
        min_btn.clicked.connect(self.minimize_to_ball)
        title_layout.addWidget(min_btn)

        # 关闭按钮（隐藏到托盘）
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(36, 36)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #aaa;
                border-radius: 18px;
                border: none;
                font-size: 16px;
            }
            QPushButton:hover {
                background-color: rgba(255, 80, 80, 0.65);
                color: white;
            }
        """)
        close_btn.clicked.connect(self.hide)
        title_layout.addWidget(close_btn)
        inner.addLayout(title_layout)

        # 搜索框
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索历史...")
        self.search_input.textChanged.connect(self.filter_list)
        self.search_input.setStyleSheet("""
            QLineEdit {
                background-color: rgba(255,255,255,0.06);
                border-radius: 10px;
                border: 1px solid rgba(255,255,255,0.08);
                padding: 8px 14px;
                color: #f0f0f0;
                font-size: 13px;
            }
            QLineEdit:focus {
                border: 1px solid rgba(45, 140, 240, 0.6);
                background-color: rgba(255,255,255,0.10);
            }
        """)
        inner.addWidget(self.search_input)

        # 历史列表
        self.list_widget = QListWidget()
        self.list_widget.setStyleSheet("""
            QListWidget {
                background-color: transparent;
                border: none;
                outline: none;
                color: #e0e0e0;
                padding: 4px;
            }
            QListWidget::item {
                background-color: rgba(255,255,255,0.03);
                border-radius: 10px;
                margin-bottom: 4px;
                border: 1px solid transparent;
            }
            QListWidget::item:hover {
                background-color: rgba(255,255,255,0.08);
                border: 1px solid rgba(255,255,255,0.05);
            }
            QListWidget::item:selected {
                background-color: rgba(45, 140, 240, 0.25);
                border: 1px solid rgba(45, 140, 240, 0.3);
            }
        """)
        inner.addWidget(self.list_widget)

        # 底部操作栏
        bottom_layout = QHBoxLayout()
        self.count_label = QLabel("0 条记录")
        self.count_label.setStyleSheet("color: #888; font-size: 12px;")
        bottom_layout.addWidget(self.count_label)
        bottom_layout.addStretch()

        clear_btn = QPushButton("清空历史（保留固定）")
        clear_btn.clicked.connect(self.clear_history)
        clear_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(180,50,50,0.35);
                border-radius: 9px;
                padding: 7px 16px;
                color: rgba(220,180,180,0.9);
                border: 1px solid rgba(200,80,80,0.2);
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: rgba(200,60,60,0.6);
                color: #eee;
                border: 1px solid rgba(230,100,100,0.3);
            }
        """)
        bottom_layout.addWidget(clear_btn)
        inner.addLayout(bottom_layout)

    # ---------- 窗口拖拽 ----------
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and self.drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self.drag_pos)

    def mouseReleaseEvent(self, event):
        self.drag_pos = None

    # ---------- 剪贴板监听 ----------
    def setup_clipboard_listener(self):
        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(self.on_clipboard_change)
        self._pending_process = False

    def on_clipboard_change(self):
        if self._pending_process:
            return
        self._pending_process = True
        QTimer.singleShot(50, self._process_clipboard)

    def _process_clipboard(self):
        self._pending_process = False
        if self.ignore_next_clipboard:
            self.ignore_next_clipboard = False
            return

        new_item = None

        # 先检查文本（避免 hasImage 误触发导致崩溃）
        mime = self.clipboard.mimeData()
        if mime.hasText():
            text = self.clipboard.text()
            if text and text.strip():
                if self.history and self.history[0].content_type == 'text' and self.history[0].data == text:
                    return
                new_item = ClipItem('text', text)

        # 无文本但含图片时才记录图片
        if new_item is None and mime.hasImage():
            image = self.clipboard.image()
            if not image.isNull():
                raw = image.constBits().__int__() if hasattr(image.constBits(), '__int__') else id(image)
                digest = hashlib.md5(str(raw).encode()).hexdigest()[:12]
                filename = f"clip_{int(time.time())}_{digest}.png"
                filepath = os.path.join(CACHE_DIR, filename)
                image.save(filepath)
                new_item = ClipItem('image', filepath)

        if new_item:
            self.add_item(new_item)

    # ---------- 数据操作 ----------
    def add_item(self, item):
        # 插入到最前面（最新）
        self.history.insert(0, item)
        # 限制数量，删除非固定项
        non_pinned = [i for i in self.history if not i.pinned]
        while len(self.history) > MAX_HISTORY and non_pinned:
            to_remove = non_pinned[-1]
            self.history.remove(to_remove)
            if to_remove.content_type == 'image' and os.path.exists(to_remove.data):
                try: os.remove(to_remove.data)
                except: pass
            non_pinned.pop()
        self.save_history()
        self.populate_list()

    def populate_list(self, filter_text=""):
        self.list_widget.clear()
        count = 0
        for item in self.history:
            # 过滤
            if filter_text:
                if item.content_type == 'text':
                    if filter_text.lower() not in item.data.lower():
                        continue
                elif filter_text.lower() not in "[图片]":
                    continue

            display_text = self.get_display_text(item)

            list_item = QListWidgetItem()
            list_item.setData(Qt.UserRole, item)

            widget = HistoryItemWidget(
                display_text, item,
                self.copy_item_by_data,
                self.toggle_pin,
                self.show_expand_dialog,
                self.delete_item
            )
            list_item.setSizeHint(widget.sizeHint())
            self.list_widget.addItem(list_item)
            self.list_widget.setItemWidget(list_item, widget)
            count += 1
        self.count_label.setText(f"{count} 条记录")

    def get_display_text(self, item):
        if item.content_type == 'text':
            text = item.data.replace('\n', ' ').replace('\r', '')
            if len(text) > 60:
                return text[:60] + "..."
            return text
        return "[图片]"

    def filter_list(self):
        self.populate_list(self.search_input.text())

    def toggle_pin(self, item):
        item.pinned = not item.pinned
        self.history.sort(key=lambda x: (not x.pinned, -x.timestamp))
        self.save_history()
        self.populate_list(self.search_input.text())

    def show_expand_dialog(self, item):
        if item.content_type != 'text':
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("完整内容")
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground)
        dlg.setFixedSize(520, 380)

        outer = QWidget(dlg)
        outer.setObjectName("ExpandOuter")
        outer.setStyleSheet("""
            #ExpandOuter {
                background-color: rgb(20, 20, 20);
                border-radius: 20px;
            }
        """)
        outer_layout = QVBoxLayout(dlg)
        outer_layout.setContentsMargins(8, 8, 8, 8)
        outer_layout.addWidget(outer)

        inner = QVBoxLayout(outer)
        inner.setContentsMargins(18, 18, 18, 18)
        inner.setSpacing(10)

        title_bar = QHBoxLayout()
        title_label = QLabel("完整内容")
        title_label.setStyleSheet("color: #e0e0e0; font-size: 16px; font-weight: bold;")
        title_bar.addWidget(title_label)
        title_bar.addStretch()
        dlg_close = QPushButton("✕")
        dlg_close.setFixedSize(36, 36)
        dlg_close.setStyleSheet("""
            QPushButton { background: transparent; color: #aaa; border-radius: 18px; border: none; font-size: 16px; }
            QPushButton:hover { background-color: rgba(255,80,80,0.65); color: white; }
        """)
        dlg_close.clicked.connect(dlg.accept)
        title_bar.addWidget(dlg_close)
        inner.addLayout(title_bar)

        edit = QTextEdit()
        edit.setPlainText(item.data)
        edit.setReadOnly(True)
        edit.setStyleSheet("""
            QTextEdit {
                background-color: rgba(255,255,255,0.04);
                border-radius: 10px;
                color: #e0e0e0;
                padding: 10px;
                font-size: 13px;
            }
            QTextEdit QScrollBar:vertical {
                width: 5px; background: transparent; margin: 2px 0;
            }
            QTextEdit QScrollBar::handle:vertical {
                background: rgba(255,255,255,0.15); border-radius: 3px; min-height: 24px;
            }
            QTextEdit QScrollBar::handle:vertical:hover {
                background: rgba(255,255,255,0.28);
            }
            QTextEdit QScrollBar::add-line:vertical, QTextEdit QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)
        inner.addWidget(edit, 1)

        center = self.geometry().center()
        dlg.move(center - dlg.rect().center())
        dlg.exec()

    def delete_item(self, item):
        if item in self.history:
            if item.content_type == 'image' and os.path.exists(item.data):
                try: os.remove(item.data)
                except: pass
            self.history.remove(item)
            self.save_history()
            self.populate_list(self.search_input.text())

    def clear_history(self):
        if not self.history:
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("")
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground)
        dlg.setFixedSize(340, 170)

        outer = QWidget(dlg)
        outer.setStyleSheet("""
            QWidget {
                background-color: rgb(20, 20, 20);
                border-radius: 16px;
            }
        """)
        outer_layout = QVBoxLayout(dlg)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(outer)

        layout = QVBoxLayout(outer)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(12)

        icon_label = QLabel("清空历史记录？")
        icon_label.setStyleSheet("color: #e0e0e0; font-size: 15px; font-weight: bold;")
        layout.addWidget(icon_label)

        msg = QLabel("固定项将被保留，其余记录将被永久删除。")
        msg.setStyleSheet("color: #999; font-size: 12px;")
        msg.setWordWrap(True)
        layout.addWidget(msg)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("取消")
        cancel_btn.setFixedSize(80, 30)
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(255,255,255,0.06);
                border-radius: 8px;
                color: #bbb;
                border: 1px solid rgba(255,255,255,0.06);
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: rgba(255,255,255,0.12);
                color: #eee;
            }
        """)
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(cancel_btn)

        confirm_btn = QPushButton("确认清空")
        confirm_btn.setFixedSize(90, 30)
        confirm_btn.setStyleSheet("""
            QPushButton {
                background-color: rgba(200,60,60,0.45);
                border-radius: 8px;
                color: #f0d0d0;
                border: 1px solid rgba(200,80,80,0.15);
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: rgba(220,70,70,0.65);
                color: white;
            }
        """)
        confirm_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(confirm_btn)

        layout.addLayout(btn_row)

        center = self.geometry().center()
        dlg.move(center - dlg.rect().center())

        if dlg.exec() == QDialog.Accepted:
            to_keep = [item for item in self.history if item.pinned]
            for item in self.history:
                if not item.pinned and item.content_type == 'image':
                    if os.path.exists(item.data):
                        try: os.remove(item.data)
                        except: pass
            self.history = to_keep
            self.save_history()
            self.populate_list()

    # ---------- 持久化 ----------
    def save_history(self):
        data = [item.to_dict() for item in self.history]
        with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_history(self):
        if not os.path.exists(HISTORY_FILE):
            return
        try:
            with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                self.history = [ClipItem.from_dict(d) for d in data]
        except:
            self.history = []

    # ---------- 系统托盘 ----------
    def setup_tray(self):
        self.tray = QSystemTrayIcon(self)
        # 创建默认图标（使用内置图标）
        default_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.tray.setIcon(default_icon)
        self.tray.activated.connect(self.tray_click)

        tray_menu = QMenu()
        show_action = tray_menu.addAction("显示主窗口")
        show_action.triggered.connect(self.show_normal)
        clear_action = tray_menu.addAction("清空历史")
        clear_action.triggered.connect(self.clear_history)
        tray_menu.addSeparator()
        quit_action = tray_menu.addAction("退出")
        quit_action.triggered.connect(self.quit_app)

        self.tray.setContextMenu(tray_menu)
        self.tray.show()

    def show_normal(self):
        self.floating_ball.hide()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def minimize_to_ball(self):
        self.hide()
        screen = QApplication.primaryScreen().availableGeometry()
        ball_size = self.floating_ball.size()
        x = screen.right() - ball_size.width() - 20
        y = screen.bottom() - ball_size.height() - 20
        self.floating_ball.move(x, y)
        self.floating_ball.show()

    def copy_item_by_data(self, item):
        self.ignore_next_clipboard = True
        if item.content_type == 'text':
            self.clipboard.setText(item.data)
        elif item.content_type == 'image':
            pixmap = QPixmap(item.data)
            if not pixmap.isNull():
                self.clipboard.setPixmap(pixmap)
        self.central.setStyleSheet("""
            #CentralWidget {
                background-color: rgba(28, 28, 38, 0.82);
                border-radius: 20px;
                border: 1px solid rgba(45, 140, 240, 0.6);
            }
        """)
        QTimer.singleShot(300, lambda: self.central.setStyleSheet("""
            #CentralWidget {
                background-color: rgba(28, 28, 38, 0.82);
                border-radius: 20px;
                border: 1px solid rgba(255, 255, 255, 0.08);
            }
        """))

    def tray_click(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.show_normal()

    def quit_app(self):
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event):
        event.ignore()
        self.hide()
        self.tray.showMessage("剪贴板助手", "应用已最小化到系统托盘，全局热键 Ctrl+Shift+V 唤出。", 
                              QSystemTrayIcon.Information, 2000)

# ---------- 入口 ----------
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    # 全局样式设置
    app.setStyleSheet("""
        QWidget {
            font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
            font-size: 13px;
        }
        QToolTip {
            background-color: rgba(30,30,40,0.9);
            color: #eee;
            border: 1px solid #444;
            border-radius: 6px;
        }
        QScrollBar:vertical {
            width: 5px;
            background: transparent;
            margin: 2px 0;
        }
        QScrollBar::handle:vertical {
            background: rgba(255,255,255,0.15);
            border-radius: 3px;
            min-height: 24px;
        }
        QScrollBar::handle:vertical:hover {
            background: rgba(255,255,255,0.28);
        }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
            height: 0px;
        }
        QScrollBar:horizontal {
            height: 5px;
            background: transparent;
            margin: 0 2px;
        }
        QScrollBar::handle:horizontal {
            background: rgba(255,255,255,0.15);
            border-radius: 3px;
            min-width: 24px;
        }
        QScrollBar::handle:horizontal:hover {
            background: rgba(255,255,255,0.28);
        }
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
            width: 0px;
        }
    """)
    
    window = GlassClip()
    window.show()
    sys.exit(app.exec())
