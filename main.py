"""
PC client for the MohuanLED BLE controller.
Requires: pip install bleak

Protocol (reconstructed from an HCI snoop log and application decompilation):
  Service UUID:        0000eea0-0000-1000-8000-00805f9b34fb
  Characteristic UUID: 0000ee01-0000-1000-8000-00805f9b34fb (handle 0x0005)
  Write type:          Write Without Response

  Packet format: 69 96 05 02 <B1> <B2> <B3> <B4>
  The "69 96 05 02" header is fixed; the next four bytes are the command payload.
  Based on cmdOnOff, these appear to represent R, G, B, and A/brightness, but the
  exact meaning of each byte is unconfirmed. Capture packets for different actions
  and compare them to verify.
"""

import asyncio
import sys
import threading
from bleak import BleakClient, BleakScanner
from PyQt6.QtCore import QThread, Qt, QTimer, pyqtSignal, QRectF
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QSlider, QVBoxLayout, QWidget,
)

CHAR_UUID = "0000ee01-0000-1000-8000-00805f9b34fb"
HEADER = bytes([0x69, 0x96, 0x05, 0x02])

def build_packet(payload4: bytes) -> bytes:
    assert len(payload4) == 4, "Payload must be exactly 4 bytes"
    return HEADER + payload4


async def scan_devices(name_filter: str | None = None, timeout: float = 5.0):
    print(f"Scanning for {timeout} seconds...")
    devices = await BleakScanner.discover(timeout=timeout)
    for d in devices:
        if name_filter and (not d.name or name_filter.lower() not in d.name.lower()):
            continue
        print(f"  {d.address}  {d.name}")
    return devices


async def send_command(address: str, payload4: bytes):
    packet = build_packet(payload4)
    async with BleakClient(address) as client:
        print(f"Connected: {client.is_connected}")
        await client.write_gatt_char(CHAR_UUID, packet, response=False)
        print(f"Sent: {packet.hex()}")

def color_payload(r: int, g: int, b: int, brightness: int = 255) -> bytes:
    return bytes([r, g, b, brightness])

class SendWorker(QThread):
    status_changed = pyqtSignal(str)

    def __init__(self, address: str):
        super().__init__()
        self.address = address
        self.loop = None
        self.client = None
        self.ready = threading.Event()

    def run(self):
        try:
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(self.connect())
            self.ready.set()
            self.status_changed.emit("Connected")
            self.loop.run_forever()
        except Exception as exc:
            self.ready.set()
            self.status_changed.emit(f"Connection error: {exc}")
        finally:
            if self.loop:
                self.loop.close()

    async def connect(self):
        self.client = BleakClient(self.address)
        await self.client.connect()

    def send(self, payload):
        if self.loop and self.client and self.client.is_connected:
            asyncio.run_coroutine_threadsafe(self.write(payload), self.loop)
        else:
            self.status_changed.emit("Not connected")

    async def write(self, payload):
        try:
            await self.client.write_gatt_char(CHAR_UUID, build_packet(payload), response=False)
            print(f"Sent: {build_packet(payload).hex()}")
            self.status_changed.emit("Command sent")
        except Exception as exc:
            self.status_changed.emit(f"Send error: {exc}")

    def stop(self):
        if self.loop and self.loop.is_running():
            async def disconnect():
                try:
                    if self.client and self.client.is_connected:
                        await self.client.disconnect()
                finally:
                    self.loop.call_soon(self.loop.stop)
            asyncio.run_coroutine_threadsafe(disconnect(), self.loop)


class ColorPicker(QWidget):
    colorChanged = pyqtSignal(QColor)

    def __init__(self, color, parent=None):
        super().__init__(parent)
        hue, saturation, value, _ = color.getHsv()
        self.hue = 0 if hue < 0 else hue
        self.saturation = saturation
        self.value = value
        self.dragging = False
        self.setMinimumSize(300, 240)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def paintEvent(self, event):
        painter = QPainter(self)
        field = QRectF(1, 1, self.width() - 2, self.height() - 34)

        # White to pure hue horizontally, with brightness fading from top to bottom.
        hue_gradient = QLinearGradient(field.left(), 0, field.right(), 0)
        hue_gradient.setColorAt(0, QColor(255, 255, 255))
        hue_gradient.setColorAt(1, QColor.fromHsv(self.hue, 255, 255))
        painter.fillRect(field, hue_gradient)
        shade_gradient = QLinearGradient(0, field.top(), 0, field.bottom())
        shade_gradient.setColorAt(0, QColor(0, 0, 0, 0))
        shade_gradient.setColorAt(1, QColor(0, 0, 0, 255))
        painter.fillRect(field, shade_gradient)

        x = field.left() + self.saturation / 255 * field.width()
        y = field.top() + (1 - self.value / 255) * field.height()
        painter.setPen(QPen(Qt.GlobalColor.white, 3))
        painter.drawEllipse(int(x - 7), int(y - 7), 14, 14)
        painter.setPen(QPen(Qt.GlobalColor.black, 1))
        painter.drawEllipse(int(x - 7), int(y - 7), 14, 14)

        hue_rect = QRectF(1, self.height() - 25, self.width() - 2, 20)
        rainbow = QLinearGradient(hue_rect.left(), 0, hue_rect.right(), 0)
        for i in range(7):
            rainbow.setColorAt(i / 6, QColor.fromHsv(round(i * 359 / 6), 255, 255))
        painter.fillRect(hue_rect, rainbow)
        hue_x = hue_rect.left() + self.hue / 359 * hue_rect.width()
        painter.setPen(QPen(Qt.GlobalColor.white, 3))
        painter.drawLine(int(hue_x), int(hue_rect.top()), int(hue_x), int(hue_rect.bottom()))
        painter.setPen(QPen(Qt.GlobalColor.black, 1))
        painter.drawLine(int(hue_x), int(hue_rect.top()), int(hue_x), int(hue_rect.bottom()))

    def mousePressEvent(self, event):
        self.dragging = True
        self.update_from_position(event.position().x(), event.position().y())

    def mouseMoveEvent(self, event):
        if self.dragging:
            self.update_from_position(event.position().x(), event.position().y())

    def mouseReleaseEvent(self, event):
        self.dragging = False
        self.update_from_position(event.position().x(), event.position().y())

    def update_from_position(self, x, y):
        field_height = self.height() - 34
        if y < field_height:
            self.saturation = round(max(0, min(1, x / self.width())) * 255)
            self.value = round((1 - max(0, min(1, y / field_height))) * 255)
        else:
            self.hue = round(max(0, min(1, x / self.width())) * 359)
        self.update()
        self.colorChanged.emit(QColor.fromHsv(self.hue, self.saturation, self.value))


class LedWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MohuanLED")
        self.resize(400, 390)
        self.color = QColor(128, 255, 0)
        self.enabled = True
        self.worker = SendWorker("FF:FF:10:AF:2E:03")
        self.color_send_timer = QTimer(self)
        self.color_send_timer.setSingleShot(True)
        self.color_send_timer.setInterval(100)
        self.color_send_timer.timeout.connect(self.send_current)

        root = QWidget()
        layout = QVBoxLayout(root)
        self.status = QLabel("Ready")
        self.worker.status_changed.connect(self.status.setText)
        layout.addWidget(QLabel("Color — Saturation and brightness"))
        self.color_picker = ColorPicker(self.color)
        self.color_picker.colorChanged.connect(self.choose_color)
        layout.addWidget(self.color_picker)

        row = QHBoxLayout()
        row.addWidget(QLabel("Brightness"))
        self.value = QLabel("100%")
        row.addStretch()
        row.addWidget(self.value)
        layout.addLayout(row)
        self.slider = QSlider()
        self.slider.setOrientation(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setValue(100)
        self.slider.valueChanged.connect(self.brightness_changed)
        self.slider.sliderReleased.connect(self.send_current)
        layout.addWidget(self.slider)

        self.toggle = QPushButton("Turn off")
        self.toggle.clicked.connect(self.toggle_led)
        layout.addWidget(self.toggle)
        layout.addWidget(self.status)
        self.setCentralWidget(root)
        self.status.setText("Connecting…")
        self.worker.start()

    def choose_color(self, color):
        self.color = color
        if self.enabled:
            self.color_send_timer.start()

    def brightness_changed(self, value):
        self.value.setText(f"{value}%")

    def toggle_led(self):
        self.enabled = not self.enabled
        self.toggle.setText("Turn off" if self.enabled else "Turn on")
        self.send_current()

    def send_current(self):
        # RGB reception is confirmed, but the purpose of the fourth byte is unknown.
        # Adjust brightness by scaling RGB and keep the fourth byte at 255.
        level = self.slider.value() / 100 if self.enabled else 0
        red = round(self.color.red() * level)
        green = round(self.color.green() * level)
        blue = round(self.color.blue() * level)
        payload = color_payload(red, green, blue, 255)
        self.worker.ready.wait()
        self.worker.send(payload)

    def closeEvent(self, event):
        if self.worker.isRunning():
            self.worker.stop()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon("/home/andrey/Projects/MohuanLedPC/images/logo.png"))
    app.setDesktopFileName("mohuanled")
    app.setQuitOnLastWindowClosed(False)
    window = LedWindow()
    # Keep the BLE thread alive after the window disappears; quit once it disconnects.
    app.worker = window.worker
    window.worker.finished.connect(app.quit)
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
