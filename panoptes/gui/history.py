"""The History window: earlier searches by what was searched for, and by combination."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QTabWidget, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from panoptes import history, storage

ENTRY, CASE = Qt.UserRole, Qt.UserRole + 1


class HistoryDialog(QDialog):
    """Two lists: each thing searched for, and each combination. An entry opens as one united report, and unfolds into
    the searches it is made of. After `exec`, `chosen` is an Entry or a case number, and `again` asks for a new search."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("History")
        self.resize(940, 600)
        self.chosen: history.Entry | int | None = None
        self.again = False
        lay = QVBoxLayout(self)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter: a name, phone, email, kind…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        lay.addWidget(self.filter)
        self.tabs = QTabWidget()
        self.single, self.groups = self._tree(), self._tree()
        self.tabs.addTab(self.single, "Individual")
        self.tabs.addTab(self.groups, "Combined")
        self.tabs.currentChanged.connect(lambda *_: self._selected())
        lay.addWidget(self.tabs, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setObjectName("muted")
        lay.addWidget(self.hint)
        row = QHBoxLayout()
        self.delete_btn = QPushButton("Delete this search")
        self.delete_btn.clicked.connect(self._delete)
        row.addWidget(self.delete_btn)
        self.changes_btn = QPushButton("What changed")
        self.changes_btn.setToolTip("What the newest search of this entry found that the one before it didn't, and the other way round")
        self.changes_btn.clicked.connect(self._changes)
        row.addWidget(self.changes_btn)
        self.links_btn = QPushButton("What links them")
        self.links_btn.setToolTip("Select two entries (Ctrl+click): an address, phone, company, account or relative they share")
        self.links_btn.clicked.connect(self._links)
        row.addWidget(self.links_btn)
        row.addStretch(1)
        self.again_btn = QPushButton("Search again")
        self.again_btn.clicked.connect(lambda: self._choose(again=True))
        row.addWidget(self.again_btn)
        self.open_btn = QPushButton("Open")
        self.open_btn.setObjectName("primary")
        self.open_btn.setDefault(True)
        self.open_btn.clicked.connect(lambda: self._choose())
        row.addWidget(self.open_btn)
        lay.addLayout(row)
        self._load()

    def _tree(self) -> QTreeWidget:
        t = QTreeWidget()
        t.setHeaderLabels(["Searched for", "Kind", "Searches", "Findings", "Last searched"])
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setUniformRowHeights(True)
        t.setAllColumnsShowFocus(True)
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)
        t.setAlternatingRowColors(False)
        t.header().setStretchLastSection(False)
        t.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for i in range(1, 5):
            t.header().setSectionResizeMode(i, QHeaderView.ResizeToContents)
        t.itemSelectionChanged.connect(self._selected)
        t.itemDoubleClicked.connect(lambda *_: self._choose())
        return t

    def _load(self):
        single, groups = history.entries()
        for tree, entries in ((self.single, single), (self.groups, groups)):
            tree.clear()
            for e in entries:
                n = len(e.cases)
                found = str(e.cases[0]["findings"]) if n == 1 else f"{min(c['findings'] for c in e.cases)} to {max(c['findings'] for c in e.cases)}"
                top = QTreeWidgetItem([e.label, e.kinds, str(n), found, history.when(e.last)])
                top.setToolTip(0, e.label)
                top.setData(0, ENTRY, e)
                for c in e.cases:
                    what = ", ".join(t.split(":", 1)[1] for t in c["targets"])
                    kid = QTreeWidgetItem([f"#{c['id']}  {what}" + (" (unfinished)" if c["open"] else ""), "", "", str(c["findings"]),
                                           history.when(c["created"])])
                    kid.setToolTip(0, c["name"] + (f"\n{c['notes']}" if c["notes"] else ""))
                    kid.setData(0, CASE, c["id"])
                    top.addChild(kid)
                tree.addTopLevelItem(top)
        self.tabs.setTabText(0, f"Individual ({len(single)})")
        self.tabs.setTabText(1, f"Combined ({len(groups)})")
        self._apply_filter(self.filter.text())

    def _apply_filter(self, text: str):
        for tree in (self.single, self.groups):
            first = None
            for i in range(tree.topLevelItemCount()):
                it = tree.topLevelItem(i)
                it.setHidden(not it.data(0, ENTRY).matches(text))
                if first is None and not it.isHidden():
                    first = it
            if first is not None and (tree.currentItem() is None or tree.currentItem().isHidden()):
                tree.setCurrentItem(first)
        self._selected()

    def _item(self) -> QTreeWidgetItem | None:
        it = self.tabs.currentWidget().currentItem()
        return None if it is None or it.isHidden() or not it.isSelected() else it

    def _entry(self) -> history.Entry | None:
        it = self._item()
        return (it.parent() or it).data(0, ENTRY) if it else None

    def _two(self) -> list[history.Entry]:
        """The entries selected, when they are two different ones."""
        picked = []
        for it in self.tabs.currentWidget().selectedItems():
            e = (it.parent() or it).data(0, ENTRY)
            if not it.isHidden() and all(e is not p for p in picked):
                picked.append(e)
        return picked if len(picked) == 2 else []

    def _links(self):
        two = self._two()
        if not two:
            return
        a, b = (history.united(e) for e in two)
        if a is None or b is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("What links them")
        dlg.resize(760, 520)
        lay = QVBoxLayout(dlg)
        view = QTextBrowser()
        view.setMarkdown(history.links_text(two[0], two[1], history.links(a, b)))
        lay.addWidget(view)
        dlg.exec()

    def _selected(self):
        it, e = self._item(), self._entry()
        self.links_btn.setEnabled(bool(self._two()))
        case = it.data(0, CASE) if it else None
        n = len(e.cases) if e else 0
        self.open_btn.setEnabled(e is not None)
        self.again_btn.setEnabled(e is not None)
        self.changes_btn.setEnabled(n > 1)
        self.delete_btn.setEnabled(case is not None or n == 1)
        self.open_btn.setText("Open this search" if case is not None or n == 1 else f"Open all {n} together" if n else "Open")
        if not e:
            self.hint.setText("Nothing has been searched yet." if not self.single.topLevelItemCount() else "")
        elif case is not None:
            self.hint.setText("One search, as it was saved.")
        elif e.group:
            self.hint.setText("Searches for exactly this combination. Each part is also under Individual.")
        else:
            mixed = sum(1 for c in e.cases if len(history._distinct(c["targets"])) > 1)
            self.hint.setText(f"Every search that included this, united" + (
                f". From the {mixed} that had other targets too, only what came from this one is taken." if mixed else "."))

    def _choose(self, again: bool = False):
        it, e = self._item(), self._entry()
        if e is None:
            return
        case = it.data(0, CASE)
        self.again = again
        self.chosen = e if again else case if case is not None else e.cases[0]["id"] if len(e.cases) == 1 and self._whole(e) else e
        self.accept()

    @staticmethod
    def _whole(e: history.Entry) -> bool:
        """Is the entry's only search about nothing else? Then the saved search itself is opened."""
        return e.group or len(history._distinct(e.cases[0]["targets"])) == 1

    def _changes(self):
        from panoptes.gui.app import show_comparison
        e = self._entry()
        if e and len(e.cases) > 1:
            show_comparison(self, e.cases[1]["id"], e.cases[0]["id"])

    def _delete(self):
        it, e = self._item(), self._entry()
        if e is None:
            return
        cid = it.data(0, CASE) or e.cases[0]["id"]
        if QMessageBox.question(self, "Delete search", f"Delete search #{cid}? It disappears from every entry it is part of, and "
                                                       "can't be brought back.") == QMessageBox.Yes:
            storage.delete_case(cid)
            self._load()
