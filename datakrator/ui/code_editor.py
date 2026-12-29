"""SQL code editor: line numbers, syntax highlighting, code completion, comment toggle, find."""
from __future__ import annotations

import re

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QKeySequence, QPainter, QShortcut,
                           QStandardItem, QStandardItemModel, QSyntaxHighlighter, QTextCharFormat,
                           QTextCursor, QTextFormat)
from PySide6.QtWidgets import QCompleter, QInputDialog, QPlainTextEdit, QTextEdit, QWidget

from .common import icon


def _fmt(color, bold=False, italic=False):
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Bold)
    if italic:
        f.setFontItalic(True)
    return f


class SqlHighlighter(QSyntaxHighlighter):
    def __init__(self, doc, keywords=(), functions=(), dark=False):
        super().__init__(doc)
        self.dark = dark
        self.set_words(keywords, functions)

    def set_words(self, keywords, functions):
        d = self.dark
        self.f_kw = _fmt("#569cd6" if d else "#0033b3", bold=True)
        self.f_fn = _fmt("#dcdcaa" if d else "#8a4b00")
        self.f_str = _fmt("#ce9178" if d else "#067d17")
        self.f_num = _fmt("#b5cea8" if d else "#1750eb")
        self.f_com = _fmt("#6a9955" if d else "#8c8c8c", italic=True)
        self.f_qid = _fmt("#9cdcfe" if d else "#871094")
        self.f_var = _fmt("#4ec9b0" if d else "#00627a")
        words = sorted({w for k in keywords for w in k.split() if re.fullmatch(r"[A-Za-z_]\w*", w)},
                       key=len, reverse=True)
        fns = sorted({f for f in functions if re.fullmatch(r"[A-Za-z_][\w$]*", f)}, key=len, reverse=True)
        self.re_kw = re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b", re.I) if words else None
        self.re_fn = re.compile(r"\b(" + "|".join(map(re.escape, fns)) + r")\s*(?=\()", re.I) if fns else None
        self.rehighlight()

    def highlightBlock(self, text):
        if self.re_kw:
            for m in self.re_kw.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), self.f_kw)
        if self.re_fn:
            for m in self.re_fn.finditer(text):
                self.setFormat(m.start(1), len(m.group(1)), self.f_fn)
        for m in re.finditer(r"\b\d+(\.\d+)?\b", text):
            self.setFormat(m.start(), m.end() - m.start(), self.f_num)
        for m in re.finditer(r"[:@][A-Za-z_]\w*", text):
            self.setFormat(m.start(), m.end() - m.start(), self.f_var)
        for m in re.finditer(r'"[^"]*"|`[^`]*`', text):
            self.setFormat(m.start(), m.end() - m.start(), self.f_qid)
        # strings, line comments and block comments (state 1 = inside /* */, 2 = inside '...')
        self.setCurrentBlockState(0)
        i = 0
        n = len(text)
        state = self.previousBlockState()
        if state == 1:
            end = text.find("*/")
            if end < 0:
                self.setFormat(0, n, self.f_com)
                self.setCurrentBlockState(1)
                return
            self.setFormat(0, end + 2, self.f_com)
            i = end + 2
        elif state == 2:
            end = self._string_end(text, 0)
            if end < 0:
                self.setFormat(0, n, self.f_str)
                self.setCurrentBlockState(2)
                return
            self.setFormat(0, end, self.f_str)
            i = end
        while i < n:
            ch = text[i]
            if text.startswith("--", i):
                self.setFormat(i, n - i, self.f_com)
                return
            if text.startswith("/*", i):
                end = text.find("*/", i + 2)
                if end < 0:
                    self.setFormat(i, n - i, self.f_com)
                    self.setCurrentBlockState(1)
                    return
                self.setFormat(i, end + 2 - i, self.f_com)
                i = end + 2
                continue
            if ch == "'":
                end = self._string_end(text, i + 1)
                if end < 0:
                    self.setFormat(i, n - i, self.f_str)
                    self.setCurrentBlockState(2)
                    return
                self.setFormat(i, end - i, self.f_str)
                i = end
                continue
            i += 1

    @staticmethod
    def _string_end(text, i):
        n = len(text)
        while i < n:
            if text[i] == "'":
                if i + 1 < n and text[i + 1] == "'":
                    i += 2
                    continue
                return i + 1
            i += 1
        return -1


class _LineNumbers(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    """Plain text editor tuned for SQL."""
    executeRequested = Signal()
    executeScriptRequested = Signal()

    def __init__(self, parent=None, dark=False):
        super().__init__(parent)
        self.dark = dark
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font.setPointSize(10)
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self._lines = _LineNumbers(self)
        self.blockCountChanged.connect(self._update_margin)
        self.updateRequest.connect(self._update_lines)
        self.cursorPositionChanged.connect(self._highlight_line)
        self._update_margin()
        self.highlighter = SqlHighlighter(self.document(), dark=dark)
        self._extra_range = None
        self._highlight_line()

        self.completion_provider = None   # callable(text, pos) -> (prefix, [(text, kind)])
        self.auto_complete = True
        self._model = QStandardItemModel(self)
        self.completer = QCompleter(self)
        self.completer.setWidget(self)
        self.completer.setModel(self._model)
        self.completer.setCompletionMode(QCompleter.PopupCompletion)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchStartsWith)
        self.completer.setMaxVisibleItems(14)
        self.completer.activated[str].connect(self.insert_completion)

        self._sc("Ctrl+/", self.toggle_comment)
        self._sc("Ctrl+F", self.find_text)
        self._sc("F3", self.find_next)
        self._sc("Ctrl+Shift+U", lambda: self._change_case(True))
        self._sc("Ctrl+U", lambda: self._change_case(False))
        self._find = ""

    def _sc(self, key, fn):
        sc = QShortcut(QKeySequence(key), self)
        sc.setContext(Qt.WidgetShortcut)
        sc.activated.connect(fn)
        return sc

    # ------------------------------------------------------------------ appearance
    def set_words(self, keywords, functions):
        self.highlighter.set_words(keywords, functions)

    def line_number_width(self):
        digits = max(3, len(str(self.blockCount())))
        return 10 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_margin(self, *_):
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

    def _update_lines(self, rect, dy):
        if dy:
            self._lines.scroll(0, dy)
        else:
            self._lines.update(0, rect.y(), self._lines.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_margin()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self._lines.setGeometry(QRect(cr.left(), cr.top(), self.line_number_width(), cr.height()))

    def paint_line_numbers(self, event):
        p = QPainter(self._lines)
        p.fillRect(event.rect(), QColor("#2b2b2b" if self.dark else "#f0f0f0"))
        block = self.firstVisibleBlock()
        num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        cur = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                p.setPen(QColor("#d0d0d0" if num == cur else "#808080"))
                p.drawText(0, top, self._lines.width() - 5, self.fontMetrics().height(),
                           Qt.AlignRight, str(num + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            num += 1

    def _highlight_line(self):
        sels = []
        if not self.isReadOnly():
            s = QTextEdit.ExtraSelection()
            s.format.setBackground(QColor("#2a2d2e" if self.dark else "#fffbdd"))
            s.format.setProperty(QTextFormat.FullWidthSelection, True)
            s.cursor = self.textCursor()
            s.cursor.clearSelection()
            sels.append(s)
        if self._extra_range:
            a, b, color = self._extra_range
            s = QTextEdit.ExtraSelection()
            s.format.setBackground(QColor(color))
            c = QTextCursor(self.document())
            c.setPosition(min(a, self.document().characterCount() - 1))
            c.setPosition(min(b, self.document().characterCount() - 1), QTextCursor.KeepAnchor)
            s.cursor = c
            sels.append(s)
        self.setExtraSelections(sels)
        self._lines.update()

    def mark_range(self, start, end, color=None):
        """Highlight a text range (e.g. executed statement or error)."""
        self._extra_range = (start, end, color or ("#264f78" if self.dark else "#dbe9ff")) if start is not None else None
        self._highlight_line()

    # ------------------------------------------------------------------ editing helpers
    def toggle_comment(self):
        c = self.textCursor()
        start, end = sorted((c.selectionStart(), c.selectionEnd()))
        doc = self.document()
        b0, b1 = doc.findBlock(start), doc.findBlock(end)
        if end > start and b1.position() == end and b1 != b0:
            b1 = b1.previous()
        blocks = []
        b = b0
        while b.isValid():
            blocks.append(b)
            if b == b1:
                break
            b = b.next()
        all_commented = all(bl.text().lstrip().startswith("--") or not bl.text().strip() for bl in blocks)
        c.beginEditBlock()
        for bl in blocks:
            t = bl.text()
            cc = QTextCursor(bl)
            if all_commented:
                i = t.find("--")
                if i >= 0:
                    cc.setPosition(bl.position() + i)
                    cc.setPosition(bl.position() + i + (3 if t[i + 2:i + 3] == " " else 2), QTextCursor.KeepAnchor)
                    cc.removeSelectedText()
            elif t.strip():
                cc.insertText("-- ")
        c.endEditBlock()

    def _change_case(self, upper):
        c = self.textCursor()
        if not c.hasSelection():
            c.select(QTextCursor.WordUnderCursor)
        t = c.selectedText()
        c.insertText(t.upper() if upper else t.lower())

    def find_text(self):
        sel = self.textCursor().selectedText()
        text, ok = QInputDialog.getText(self, "Iskanje", "Išči:", text=sel or self._find)
        if ok and text:
            self._find = text
            self.find_next()

    def find_next(self):
        if not self._find:
            return self.find_text()
        if not self.find(self._find):
            c = self.textCursor()
            c.movePosition(QTextCursor.Start)
            self.setTextCursor(c)
            self.find(self._find)

    def selected_or_all(self):
        c = self.textCursor()
        if c.hasSelection():
            return c.selectedText().replace(" ", "\n"), c.selectionStart()
        return self.toPlainText(), 0

    # ------------------------------------------------------------------ completion
    def _prefix_before_cursor(self):
        c = self.textCursor()
        block_text = c.block().text()[: c.positionInBlock()]
        m = re.search(r"[\w$#]*$", block_text)
        return m.group(0) if m else ""

    def insert_completion(self, text):
        if self.completer.widget() is not self:
            return
        c = self.textCursor()
        n = len(self.completer.completionPrefix())
        c.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, n)
        c.insertText(text)
        self.setTextCursor(c)

    def show_completions(self):
        if not self.completion_provider:
            return
        try:
            prefix, items = self.completion_provider(self.toPlainText(), self.textCursor().position())
        except Exception:
            return
        self._model.clear()
        for text, kind in items:
            it = QStandardItem(icon(kind), text)
            it.setToolTip(kind)
            self._model.appendRow(it)
        self.completer.setCompletionPrefix(prefix)
        if self.completer.completionCount() == 0:
            self.completer.popup().hide()
            return
        popup = self.completer.popup()
        popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        cr = self.cursorRect()
        cr.setWidth(max(260, popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 24))
        self.completer.complete(cr)

    def keyPressEvent(self, e):
        popup = self.completer.popup()
        if popup.isVisible() and e.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Escape, Qt.Key_Tab, Qt.Key_Backtab):
            e.ignore()
            return
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        if ctrl and e.key() in (Qt.Key_Return, Qt.Key_Enter):
            if e.modifiers() & Qt.ShiftModifier:
                self.executeScriptRequested.emit()
            else:
                self.executeRequested.emit()
            return
        is_shortcut = ctrl and e.key() == Qt.Key_Space
        if not is_shortcut:
            if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers():
                indent = re.match(r"[ \t]*", self.textCursor().block().text()).group(0)
                super().keyPressEvent(e)
                self.insertPlainText(indent)
                return
            if e.key() == Qt.Key_Tab and not self.textCursor().hasSelection():
                self.insertPlainText("    ")
                return
            super().keyPressEvent(e)
        text = e.text()
        prefix = self._prefix_before_cursor()
        if is_shortcut or text == ".":
            self.show_completions()
        elif popup.isVisible():
            if not prefix and text and not text.isspace():
                popup.hide()
            elif text and (text.isspace() or text in ",;()=<>+-*/'"):
                popup.hide()
            else:
                self.completer.setCompletionPrefix(prefix)
                if self.completer.completionCount() == 0:
                    popup.hide()
                else:
                    popup.setCurrentIndex(self.completer.completionModel().index(0, 0))
        elif self.auto_complete and len(prefix) >= 3 and text and re.match(r"[\w$#]", text[-1]):
            self.show_completions()

