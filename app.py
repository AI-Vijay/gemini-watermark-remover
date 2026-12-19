#!/usr/bin/python3
"""Desktop interface for removing a visible Gemini sparkle."""
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QUrl, QTimer
from PySide6.QtGui import QIcon, QPixmap, QDesktopServices, QShortcut, QKeySequence
from PySide6.QtWidgets import (QApplication, QWidget, QFrame, QHBoxLayout, QVBoxLayout,
                               QStackedWidget, QFileDialog, QMessageBox,
                               QProgressBar, QSizePolicy)

import media
from repair import detect
from widgets import (ROOT, Canvas, Detail, DropArea, Timeline, button, icon, label, pixmap,
                     MINT, CENTER)

NAME = "Gemini Watermark Remover"
APP_ID = "local.gemini.WatermarkRemover"
ICON = ROOT / "icon.svg"


def row(parent=None, margin=(0, 0, 0, 0), gap=8):
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(*margin)
    layout.setSpacing(gap)
    return layout


def stack(parent=None, margin=(0, 0, 0, 0), gap=10):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(*margin)
    layout.setSpacing(gap)
    return layout


def panel(name="panel"):
    frame = QFrame()
    frame.setObjectName(name)
    return frame


def segment(*buttons):
    holder = panel("segment")
    bar = row(holder, (3, 3, 3, 3), 2)
    for btn in buttons:
        btn.setCheckable(True)
        btn.setAutoExclusive(True)
        bar.addWidget(btn, 1)
    return holder


def timecode(seconds):
    tenths = int(round(seconds * 10))
    return f"{tenths//600:02d}:{tenths//10%60:02d}.{tenths%10}"


class Job(QThread):
    progress = Signal(int)

    def __init__(self, owner, work):
        super().__init__(owner)
        self.work = work
        self.error = self.result = None

    def run(self):
        try:
            self.result = self.work(self)
        except Exception as exc:
            self.error = exc


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("window")
        self.setWindowTitle(NAME)
        self.setAcceptDrops(True)
        self.source = self.area = self.job = self.output = None
        self.folder = ROOT.parent
        self.closing = self.saving = False
        bounds = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1080, bounds.width()-60), min(710, bounds.height()-70))
        main = stack(self, gap=0)
        header = panel("top")
        bar = row(header, (24, 13, 24, 13), 12)
        logo = label()
        logo.setPixmap(QIcon(str(ICON)).pixmap(38, 38))
        bar.addWidget(logo)
        bar.addWidget(label(NAME, "brand"))
        bar.addStretch()
        self.shield = label()
        self.shield.setPixmap(icon("shield", MINT).pixmap(17, 17))
        bar.addWidget(self.shield)
        self.activity = label("Runs locally", "muted")
        bar.addWidget(self.activity)
        self.open_btn = button(" Open file", self.choose, symbol="folder")
        self.open_btn.setToolTip("Open another photo or video  ·  Ctrl+O")
        bar.addWidget(self.open_btn)
        self.open_btn.hide()
        main.addWidget(header)
        self.pages = QStackedWidget()
        main.addWidget(self.pages, 1)
        self.pages.addWidget(self.landing())
        self.pages.addWidget(self.editor())
        for key, slot in (("Ctrl+O", self.choose), ("Ctrl+S", self.save), ("Ctrl+0", self.canvas.reset)):
            QShortcut(QKeySequence(key), self, activated=slot)

    def landing(self):
        page = QWidget()
        layout = stack(page, (28, 26, 28, 18), 15)
        self.drop = DropArea()
        section = stack(self.drop, (20, 24, 20, 28), 10)
        section.addStretch(3)
        art = label(centered=True)
        art.setPixmap(QPixmap(str(ROOT/"welcome.svg")).scaledToWidth(
            250, Qt.TransformationMode.SmoothTransformation))
        section.addWidget(art)
        section.addSpacing(6)
        section.addWidget(label("Drop a photo or video here", "headline", True))
        section.addWidget(label("Remove the visible Gemini sparkle and save a clean copy.", "subhead", True))
        section.addSpacing(16)
        self.choose_btn = button(" Choose file", self.choose, symbol="folder", primary=True)
        self.choose_btn.setFixedSize(178, 48)
        section.addWidget(self.choose_btn, 0, CENTER)
        section.addSpacing(8)
        section.addWidget(label("PNG, JPG, WebP, BMP, TIFF    ·    MP4, MOV, WebM, MKV, AVI, M4V", "small", True))
        section.addStretch(4)
        layout.addWidget(self.drop, 1)
        layout.addWidget(label("Your original stays unchanged. No uploads or sign-in.", "small", True))
        return page

    def editor(self):
        page = QWidget()
        columns = row(page, (20, 20, 20, 20), 16)
        stage = panel()
        columns.addWidget(stage, 1)
        layout = stack(stage, (1, 1, 1, 1), 0)
        bar = row(margin=(16, 12, 12, 12))
        names = stack(gap=3)
        self.filename, self.metadata = label("", "strong"), label("", "small")
        self.filename.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        names.addWidget(self.filename)
        names.addWidget(self.metadata)
        bar.addLayout(names, 1)
        self.original = button("Original", lambda: self.compare(False), "tab")
        self.preview = button("Preview", lambda: self.compare(True), "tab")
        bar.addWidget(segment(self.original, self.preview))
        layout.addLayout(bar)
        self.canvas = Canvas()
        self.canvas.selected.connect(self.select)
        layout.addWidget(self.canvas, 1)
        self.timeline = QWidget()
        scrub = row(self.timeline, (14, 8, 14, 2), 12)
        self.slider = Timeline(Qt.Orientation.Horizontal)
        self.current, self.total = label("", "small"), label("", "small")
        scrub.addWidget(self.current)
        scrub.addWidget(self.slider, 1)
        scrub.addWidget(self.total)
        self.slider.valueChanged.connect(self.scrub)
        self.seek_timer = QTimer(self)
        self.seek_timer.setSingleShot(True)
        self.seek_timer.timeout.connect(self.seek)
        self.slider.sliderReleased.connect(lambda: self.seek_timer.start(0))
        layout.addWidget(self.timeline)
        tools = row(margin=(12, 8, 12, 8), gap=4)
        self.hint = label("Drag to select an area", "small")
        tools.addWidget(self.hint)
        tools.addStretch()
        zoom_out = button("", lambda: self.canvas.scale_by(.8), "quiet", "minus")
        zoom_in = button("", lambda: self.canvas.scale_by(1.25), "quiet", "plus")
        zoom_out.setToolTip("Zoom out")
        zoom_in.setToolTip("Zoom in")
        self.zoom = button("Fit", self.canvas.reset, "quiet")
        self.zoom.setToolTip("Reset zoom  ·  Ctrl+0")
        self.canvas.zoomChanged.connect(lambda z: self.zoom.setText("Fit" if z == 1 else f"{z:.1f}×"))
        tools.addWidget(zoom_out)
        tools.addWidget(self.zoom)
        tools.addWidget(zoom_in)
        layout.addLayout(tools)
        columns.addWidget(self.options())
        return page

    def options(self):
        pane = panel()
        pane.setFixedWidth(296)
        layout = stack(pane, (18, 18, 18, 18), 12)
        self.controls = QWidget()
        fields = stack(self.controls, gap=11)
        fields.addWidget(label("Watermark", "heading"))
        self.auto = button(" Auto", self.find, "tab", "magic")
        self.draw = button(" Draw box", lambda: self.select(None), "tab", "box")
        fields.addWidget(segment(self.auto, self.draw))
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        fields.addWidget(self.status)
        self.detail = Detail()
        fields.addWidget(self.detail, 2)
        fields.addStretch(1)
        line = panel("line")
        line.setFixedHeight(1)
        fields.addWidget(line)
        save_line = row()
        save_line.addWidget(label("Save copy to", "strong"))
        save_line.addStretch()
        self.format = label("", "type")
        save_line.addWidget(self.format)
        fields.addLayout(save_line)
        self.destination = button("", self.pick_folder, "folder", "folder")
        self.destination.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        fields.addWidget(self.destination)
        layout.addWidget(self.controls, 1)
        self.action = button(" Remove watermark", self.save, symbol="erase", primary=True)
        self.action.setToolTip("Save a clean copy  ·  Ctrl+S")
        layout.addWidget(self.action)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.cancel = button("Cancel export", self.cancel_export)
        layout.addWidget(self.progress)
        layout.addWidget(self.cancel)
        self.progress.hide()
        self.cancel.hide()
        self.done = QWidget()
        result = stack(self.done, gap=6)
        self.saved = label("", "ok")
        self.saved.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        result.addWidget(self.saved)
        actions = row(gap=6)
        actions.addWidget(button("Open copy", lambda: self.reveal(self.output)))
        actions.addWidget(button("Open folder", lambda: self.reveal(self.folder)))
        result.addLayout(actions)
        layout.addWidget(self.done)
        self.done.hide()
        return pane

    def choose(self):
        if self.job:
            return
        def patterns(exts):
            return " ".join(f"*.{x} *.{x.upper()}" for x in sorted(exts))
        images, videos = patterns(media.PHOTOS), patterns(media.VIDEOS)
        filters = f"Photos and videos ({images} {videos});;Photos ({images});;Videos ({videos})"
        start = self.source.path.parent if self.source else ROOT.parent
        path, _ = QFileDialog.getOpenFileName(self, "Choose a photo or video", str(start), filters)
        if path:
            self.open_path(path)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if not self.job and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
            self.drop.highlighted = True
            self.drop.update()

    def dragLeaveEvent(self, event):
        self.drop.highlighted = False
        self.drop.update()

    def dropEvent(self, event):
        self.dragLeaveEvent(event)
        if not self.job:
            event.acceptProposedAction()
            self.open_path(event.mimeData().urls()[0].toLocalFile())

    def open_path(self, path):
        self.run_job("Looking for a sparkle…", lambda job: media.load(path), self.loaded)

    def loaded(self, result):
        self.source, area = result
        source = self.source
        self.pages.setCurrentIndex(1)
        self.setWindowTitle(f"{source.path.name} — {NAME}")
        self.show_filename()
        h, w = source.frame.shape[:2]
        details = f"{w} × {h}"
        self.timeline.setVisible(bool(source.video and source.video.duration))
        if source.video:
            v = source.video
            details += f"   ·   {float(v.fps):.2f} fps"
            self.slider.blockSignals(True)
            self.slider.setRange(0, max(0, int((v.duration - 1/float(v.fps))*1000)))
            self.slider.setValue(round(source.time*1000))
            self.slider.setSingleStep(max(1, round(1000/float(v.fps))))
            self.slider.blockSignals(False)
            self.current.setText(timecode(source.time))
            self.total.setText(timecode(v.duration))
        self.metadata.setText(details)
        self.format.setText("MP4" if source.video else "PNG")
        self.set_folder(source.path.parent)
        self.canvas.reset()
        self.before = pixmap(source.frame)
        self.select(area, automatic=True)

    def show_filename(self):
        name = self.source.path.name
        width = max(75, self.filename.width())
        self.filename.setText(self.filename.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, width))
        self.filename.setToolTip(str(self.source.path))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.source:
            QTimer.singleShot(0, self.show_filename)

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Save the clean copy in", str(self.folder))
        if folder:
            self.set_folder(Path(folder))
            self.reset_result()

    def set_folder(self, folder):
        self.folder = folder
        title = "Same folder as original" if folder == self.source.path.parent else folder.name or "/"
        self.destination.setText(" " + self.destination.fontMetrics().elidedText(
            title, Qt.TextElideMode.ElideMiddle, 190))
        self.destination.setToolTip(f"{folder}\nClick to change the save folder.")

    def reveal(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(self, "Saved copy", f"Your file is here\n{self.output}")

    def find(self):
        self.run_job("Detecting…", lambda job: detect(self.source.frame),
                     lambda area: self.select(area, automatic=True))

    def reset_result(self):
        self.output = None
        self.action.show()
        self.done.hide()

    def select(self, area, automatic=False):
        self.reset_result()
        self.area = area
        self.after = None
        if area:
            self.after = pixmap(media.preview(self.source.frame, area))
            text = "Sparkle detected." if area.sparkle else "Box selected."
            if self.source.video:
                text += " The same area will be repaired in every frame."
            else:
                text += " Check the preview or draw a new box to adjust the area."
        else:
            text = "No sparkle detected. " if automatic else ""
            text += "Drag a box around the watermark on the original."
        self.status.setText(text)
        self.detail.set_pair(area, self.before, self.after)
        self.preview.setEnabled(bool(area))
        self.action.setEnabled(bool(area))
        self.auto.setChecked(bool(area and area.sparkle))
        self.draw.setChecked(not (area and area.sparkle))
        self.compare(False)

    def compare(self, cleaned):
        if cleaned and self.after is not None:
            self.preview.setChecked(True)
            self.canvas.show_frame(self.after, editable=False)
            self.hint.setText("Preview of the repair")
        else:
            self.original.setChecked(True)
            self.canvas.show_frame(self.before, self.area)
            self.hint.setText("Drag to select an area")

    def scrub(self, position):
        self.current.setText(timecode(position / 1000))
        if not self.slider.isSliderDown():
            self.seek_timer.start(180)

    def seek(self):
        if self.job or not self.source or not self.source.video:
            return
        position = self.slider.value() / 1000
        def update(frame):
            self.source.time = position
            self.source.frame = frame
            self.before = pixmap(frame)
            if self.area:
                self.after = pixmap(media.preview(frame, self.area))
                self.detail.set_pair(self.area, self.before, self.after)
            self.compare(self.preview.isChecked())
        self.run_job("Reading frame…", lambda job: media.read_frame(self.source.path, position), update)

    def save(self):
        if self.job or not self.area or self.output:
            return
        self.run_job("Saving copy…", lambda job: media.export(
            self.source, self.area, self.folder, job.progress.emit, job.isInterruptionRequested),
            self.saved_copy, saving=True)

    def saved_copy(self, path):
        self.output = path
        self.action.hide()
        self.done.show()
        self.saved.setText(self.saved.fontMetrics().elidedText(
            f"Saved  ·  {path.name}", Qt.TextElideMode.ElideMiddle, 252))
        self.saved.setToolTip(str(path))
        self.compare(True)

    def cancel_export(self):
        if self.job and self.saving:
            self.job.requestInterruption()
            self.cancel.setEnabled(False)
            self.activity.setText("Cancelling…")

    def on_progress(self, percent):
        self.progress.setValue(percent)
        if self.job and not self.job.isInterruptionRequested():
            self.activity.setText(f"Saving copy  ·  {percent}%")

    def run_job(self, message, work, callback, saving=False):
        if self.job:
            return
        self.seek_timer.stop()
        self.saving = saving
        self.job = Job(self, work)
        self.callback = callback
        self.job.finished.connect(self.finished)
        self.job.progress.connect(self.on_progress)
        self.activity.setText(message)
        self.shield.hide()
        self.open_btn.setEnabled(False)
        self.choose_btn.setEnabled(False)
        self.controls.setEnabled(False)
        self.canvas.setEnabled(False)
        self.timeline.setEnabled(False)
        self.action.setEnabled(False)
        if saving:
            self.action.hide()
            self.progress.setValue(0)
            self.progress.show()
            self.cancel.setEnabled(True)
            self.cancel.show()
        self.job.start()

    def finished(self):
        job, callback = self.job, self.callback
        self.job = self.callback = None
        job.deleteLater()
        if self.closing:
            self.close()
            return
        if self.saving:
            self.cancel.hide()
            self.progress.hide()
            self.action.show()
        self.saving = False
        self.open_btn.setEnabled(True)
        self.choose_btn.setEnabled(True)
        self.controls.setEnabled(True)
        self.canvas.setEnabled(True)
        self.timeline.setEnabled(True)
        self.action.setEnabled(bool(self.area))
        if job.error is None:
            callback(job.result)
        elif not isinstance(job.error, media.Cancelled):
            if self.source and self.source.video:
                self.slider.blockSignals(True)
                self.slider.setValue(round(self.source.time*1000))
                self.slider.blockSignals(False)
                self.current.setText(timecode(self.source.time))
            QMessageBox.warning(self, "Could not complete the operation", str(job.error))
        self.shield.setVisible(not self.source)
        self.open_btn.setVisible(bool(self.source))
        self.activity.setText("" if self.source else "Runs locally")

    def closeEvent(self, event):
        if self.job:
            self.closing = True
            self.job.requestInterruption()
            self.activity.setText("Closing…")
            event.ignore()
        else:
            event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(NAME)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon(str(ICON)))
    app.setStyle("Fusion")
    app.setStyleSheet((ROOT / "style.qss").read_text())
    window = Window()
    window.show()
    if len(sys.argv) > 1:
        QTimer.singleShot(0, lambda: window.open_path(sys.argv[1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
