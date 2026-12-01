"""Optional resource monitor (RAM, CPU, GPU, model, generation, cache)."""
from __future__ import annotations

import os

import psutil
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QFormLayout, QGroupBox, QLabel, QPushButton, QVBoxLayout, QWidget


class _Gpu:
    def __init__(self):
        self.ok = False
        try:
            import pynvml
            pynvml.nvmlInit()
            self._nv = pynvml
            self._h = pynvml.nvmlDeviceGetHandleByIndex(0)
            self.name = pynvml.nvmlDeviceGetName(self._h)
            if isinstance(self.name, bytes):
                self.name = self.name.decode()
            self.ok = True
        except Exception:
            self.name = "not available"

    def read(self) -> str:
        if not self.ok:
            return "not available (no NVIDIA GPU or driver)"
        try:
            u = self._nv.nvmlDeviceGetUtilizationRates(self._h)
            m = self._nv.nvmlDeviceGetMemoryInfo(self._h)
            return f"{self.name}: {u.gpu}% · {m.used / 2**20:.0f}/{m.total / 2**20:.0f} MB"
        except Exception:
            return "unavailable"


class PerformancePanel(QWidget):
    release_model_requested = Signal()

    def __init__(self, stats_provider, parent=None):
        super().__init__(parent)
        self._stats = stats_provider  # callable -> dict
        self._proc = psutil.Process(os.getpid())
        self._proc.cpu_percent(None)
        self._gpu = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        g = QGroupBox("Resources")
        f = QFormLayout(g)
        self.ram = QLabel()
        self.cpu = QLabel()
        self.sys = QLabel()
        self.gpu = QLabel()
        f.addRow("App memory (RAM)", self.ram)
        f.addRow("App CPU", self.cpu)
        f.addRow("System", self.sys)
        f.addRow("GPU", self.gpu)
        lay.addWidget(g)
        g = QGroupBox("Speech")
        f = QFormLayout(g)
        self.model = QLabel()
        self.model.setWordWrap(True)
        self.gen = QLabel()
        self.gen.setWordWrap(True)
        self.cache = QLabel()
        f.addRow("Speech model", self.model)
        f.addRow("Generation", self.gen)
        f.addRow("Audio cache", self.cache)
        lay.addWidget(g)
        rel = QPushButton("Release speech model from memory")
        rel.setToolTip("Frees the model's RAM; it is reloaded automatically when needed.")
        rel.clicked.connect(self.release_model_requested)
        lay.addWidget(rel)
        lay.addStretch(1)
        self.timer = QTimer(self)
        self.timer.setInterval(1500)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, e) -> None:
        if self._gpu is None:
            self._gpu = _Gpu()
        self.refresh()
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self.timer.stop()
        super().hideEvent(e)

    def refresh(self) -> None:
        mi = self._proc.memory_info()
        self.ram.setText(f"{mi.rss / 2**20:.0f} MB")
        self.cpu.setText(f"{self._proc.cpu_percent(None) / max(1, psutil.cpu_count()):.0f}% "
                         f"of {psutil.cpu_count()} logical cores")
        vm = psutil.virtual_memory()
        self.sys.setText(f"RAM {vm.used / 2**30:.1f}/{vm.total / 2**30:.1f} GB · "
                         f"CPU {psutil.cpu_percent(None):.0f}%")
        self.gpu.setText(self._gpu.read() if self._gpu else "")
        s = self._stats()
        self.model.setText(s.get("model", ""))
        self.gen.setText(s.get("generation", ""))
        self.cache.setText(s.get("cache", ""))
