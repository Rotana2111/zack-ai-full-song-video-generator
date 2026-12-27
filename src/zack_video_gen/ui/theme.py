"""Modern dark studio theme (QSS) for ZACK AI FULL SONG VIDEO GENERATOR."""

STUDIO_DARK_QSS = """
QMainWindow, QWidget {
    background-color: #0D111A;
    color: #E6EDF7;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QFrame#Sidebar {
    background-color: #111726;
    border-right: 1px solid #222D45;
}

QLabel#AppTitle {
    font-size: 16px;
    font-weight: 800;
    color: #00D4FF;
    letter-spacing: 0.6px;
}

QLabel#AppSubtitle {
    font-size: 11px;
    color: #8A9BB8;
}

QListWidget#NavList {
    background-color: transparent;
    border: none;
    outline: none;
    padding: 4px;
}

QListWidget#NavList::item {
    padding: 11px 14px;
    margin: 2px 4px;
    border-radius: 8px;
    color: #B4C2D9;
    font-weight: 500;
}

QListWidget#NavList::item:hover {
    background-color: #1A2338;
    color: #FFFFFF;
}

QListWidget#NavList::item:selected {
    background-color: #1A2F4F;
    color: #00D4FF;
    font-weight: 700;
    border-left: 3px solid #00D4FF;
}

QFrame#Card, QGroupBox {
    background-color: #141B2B;
    border: 1px solid #24304A;
    border-radius: 10px;
}

QGroupBox {
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 700;
    color: #DCE8FA;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: #00D4FF;
}

QLabel#SectionHeader {
    font-size: 20px;
    font-weight: 800;
    color: #F4F8FF;
}

QLabel#MutedText {
    color: #8C9DB8;
    font-size: 12px;
}

QLabel#DemoBanner {
    background-color: #2B2110;
    color: #FFCA57;
    border: 1px solid #8A651A;
    border-radius: 8px;
    padding: 8px 12px;
    font-weight: 600;
}

QLabel#MetricValue {
    font-size: 22px;
    font-weight: 800;
    color: #FFFFFF;
}

QLabel#MetricTitle {
    font-size: 11px;
    color: #8A9BB8;
    text-transform: uppercase;
    letter-spacing: 0.6px;
}

QPushButton {
    background-color: #1E2940;
    color: #E6EDF7;
    border: 1px solid #2F3F61;
    border-radius: 8px;
    padding: 8px 16px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #283757;
    border-color: #3E5482;
}

QPushButton:pressed {
    background-color: #172033;
}

QPushButton:disabled {
    background-color: #141A26;
    color: #55627A;
    border-color: #1D2536;
}

QPushButton#PrimaryHeroButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00A8E8, stop:1 #FF2A85);
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 14px 24px;
    font-size: 15px;
    font-weight: 800;
    letter-spacing: 0.5px;
}

QPushButton#PrimaryHeroButton:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #1AC0FF, stop:1 #FF4D9B);
}

QPushButton#PrimaryHeroButton:disabled {
    background: #24304A;
    color: #6B7B99;
}

QPushButton#DangerButton {
    background-color: #4A1C24;
    color: #FFB4BE;
    border: 1px solid #7D2D3A;
}

QPushButton#DangerButton:hover {
    background-color: #662430;
}

QPushButton#SuccessButton {
    background-color: #133B2E;
    color: #79F2C0;
    border: 1px solid #1E634D;
}

QPushButton#SuccessButton:hover {
    background-color: #1B5240;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #0E1422;
    color: #E6EDF7;
    border: 1px solid #2A3856;
    border-radius: 6px;
    padding: 6px 10px;
    selection-background-color: #00A8E8;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border: 1px solid #00D4FF;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #121A2B;
    color: #E6EDF7;
    border: 1px solid #2E3F61;
    selection-background-color: #1E3B63;
}

QProgressBar {
    background-color: #0F1524;
    border: 1px solid #263452;
    border-radius: 8px;
    text-align: center;
    color: #FFFFFF;
    font-weight: 700;
    min-height: 24px;
}

QProgressBar::chunk {
    border-radius: 7px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00C2FF, stop:1 #FF2A85);
}

QTableWidget, QListWidget {
    background-color: #0F1524;
    border: 1px solid #24304A;
    border-radius: 8px;
    gridline-color: #1D273D;
    alternate-background-color: #131B2D;
}

QHeaderView::section {
    background-color: #182238;
    color: #A6B8D6;
    padding: 7px 8px;
    border: none;
    border-bottom: 1px solid #2A3856;
    font-weight: 700;
}

QScrollBar:vertical, QScrollBar:horizontal {
    background: #0D111A;
    width: 10px;
    height: 10px;
    margin: 0;
}

QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #2A3856;
    border-radius: 5px;
    min-height: 24px;
    min-width: 24px;
}

QScrollBar::handle:hover {
    background: #3D527D;
}

QScrollBar::add-line, QScrollBar::sub-line {
    height: 0;
    width: 0;
}

QCheckBox {
    spacing: 8px;
    color: #D8E4F7;
}
"""
