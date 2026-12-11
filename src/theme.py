DARK_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #0e0e12;
    color: #efeff1;
    font-family: "Segoe UI", Inter, sans-serif;
    font-size: 13px;
}
#TopBar {
    background-color: #18181f;
    border-bottom: 1px solid #282834;
}
#ControlBar {
    background-color: #15151c;
    border-top: 1px solid #262632;
}
#Sidebar {
    background-color: #14141a;
    border-right: 1px solid #262632;
}
#BrandLabel {
    color: #a970ff;
    font-weight: 800;
    font-size: 15px;
    letter-spacing: 0.8px;
    padding: 0 6px;
}
#TelemetryBadge {
    background-color: #1f2924;
    color: #38e58c;
    border: 1px solid #2c4a3b;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11.5px;
    font-weight: 600;
}
QLineEdit, QComboBox {
    background-color: #22222c;
    border: 1px solid #323242;
    border-radius: 6px;
    padding: 5px 10px;
    color: #efeff1;
    selection-background-color: #9147ff;
}
QLineEdit:focus, QComboBox:focus {
    border: 1px solid #9147ff;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: #1f1f28;
    border: 1px solid #38384a;
    selection-background-color: #9147ff;
    color: #efeff1;
}
QPushButton {
    background-color: #262633;
    border: 1px solid #343446;
    border-radius: 6px;
    padding: 5px 11px;
    color: #efeff1;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #323244;
    border-color: #4a4a64;
}
QPushButton:pressed {
    background-color: #1e1e29;
}
QPushButton#PrimaryBtn {
    background-color: #9147ff;
    border: 1px solid #9147ff;
    color: #ffffff;
}
QPushButton#PrimaryBtn:hover {
    background-color: #772ce8;
    border-color: #772ce8;
}
QPushButton#AccentBtn {
    background-color: #271f3b;
    border: 1px solid #5a3b9c;
    color: #d4b8ff;
}
QPushButton#AccentBtn:hover {
    background-color: #352952;
}
QListWidget {
    background-color: transparent;
    border: none;
    outline: none;
    padding: 4px;
}
QListWidget::item {
    padding: 8px 10px;
    border-radius: 6px;
    margin-bottom: 2px;
}
QListWidget::item:hover {
    background-color: #20202a;
}
QListWidget::item:selected {
    background-color: #2b2140;
    color: #ffffff;
}
QGroupBox {
    border: 1px solid #2b2b38;
    border-radius: 8px;
    margin-top: 10px;
    padding: 12px 10px 10px 10px;
    font-weight: 700;
    color: #d8d8e2;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QSlider::groove:horizontal {
    height: 5px;
    background: #2d2d3a;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #9147ff;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #efeff1;
    width: 13px;
    height: 13px;
    margin: -4px 0;
    border-radius: 6px;
}
QSplitter::handle {
    background-color: #22222c;
    width: 2px;
}
QSplitter::handle:hover {
    background-color: #9147ff;
}
"""
