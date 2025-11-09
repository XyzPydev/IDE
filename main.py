"""
MyBeautifulPythonIDE.py

Мінімально-красивий (але повнофункціональний) Python IDE на Tkinter:
- Файлова панель зліва (Treeview)
- Редактор з вкладками, лічильниками рядків
- Елементарна підсвітка синтаксису для Python
- Термінал / вивід внизу з реальним оновленням stdout/stderr
- Кнопки New/Open/Save/Save As/Run/Stop

Збирання в .exe: використовуй PyInstaller:
    pip install pyinstaller
    pyinstaller --onefile --noconsole MyBeautifulPythonIDE.py

(Якщо хочеш безконсольну версію -- додай --noconsole; без неї буде видно консоль під час запуску.)

Примітка: це не повноцінний IDE як PyCharm, але дає великий набір функцій і зручний інтерфейс.
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText
import os
import sys
import threading
import subprocess
import tempfile
import time
import keyword
import re

# -------------------------- Налаштування стилю --------------------------
FONT_FAMILY = "Consolas" if os.name == 'nt' else "DejaVu Sans Mono"
EDITOR_FONT = (FONT_FAMILY, 12)
LINE_NUM_FONT = (FONT_FAMILY, 10)
TERMINAL_FONT = (FONT_FAMILY, 11)

PY_KEYWORDS = set(keyword.kwlist)

# -------------------------- Утиліти --------------------------

def is_python_file(path):
    return os.path.isfile(path) and os.path.splitext(path)[1].lower() in ('.py', '.pyw')

# -------------------------- EditorTab --------------------------
class EditorTab:
    def __init__(self, notebook, title="Untitled", content="", filepath=None):
        self.filepath = filepath
        self.title = title

        self.frame = ttk.Frame(notebook)
        self.line_numbers = TextLineNumbers(self.frame)
        self.text = tk.Text(self.frame, wrap='none', undo=True, font=EDITOR_FONT)
        self.v_scroll = ttk.Scrollbar(self.frame, orient='vertical', command=self.on_vscroll)
        self.h_scroll = ttk.Scrollbar(self.frame, orient='horizontal', command=self.text.xview)
        self.text.configure(yscrollcommand=self.on_textscroll, xscrollcommand=self.h_scroll.set)

        # place widgets
        self.line_numbers.pack(side='left', fill='y')
        self.v_scroll.pack(side='right', fill='y')
        self.h_scroll.pack(side='bottom', fill='x')
        self.text.pack(side='right', fill='both', expand=True)

        # configure
        self.text.insert('1.0', content)
        self.text.bind('<<Modified>>', self.on_modified)
        self.text.bind('<KeyRelease>', self.on_key_release)
        self.text.bind('<Button-1>', lambda e: self.line_numbers.redraw())

        self._modified = False
        self._highlight_scheduled = False

        # initial highlight
        self.highlight_syntax()
        self.line_numbers.attach(self.text)

    def on_vscroll(self, *args):
        self.text.yview(*args)
        self.line_numbers.redraw()

    def on_textscroll(self, *args):
        self.v_scroll.set(*args)
        self.line_numbers.redraw()

    def on_modified(self, event=None):
        if self.text.edit_modified():
            self._modified = True
            self.text.edit_modified(False)
            self.line_numbers.redraw()
            # schedule syntax highlight (debounce)
            if not self._highlight_scheduled:
                self._highlight_scheduled = True
                self.text.after(200, self._do_highlight)

    def _do_highlight(self):
        try:
            self.highlight_syntax()
        finally:
            self._highlight_scheduled = False

    def on_key_release(self, event=None):
        # update line numbers on key events that change lines
        self.line_numbers.redraw()

    def get_content(self):
        return self.text.get('1.0', 'end-1c')

    def set_content(self, s: str):
        self.text.delete('1.0', 'end')
        self.text.insert('1.0', s)
        self._modified = False
        self.highlight_syntax()
        self.line_numbers.redraw()

    def save(self, path=None):
        if path:
            self.filepath = path
        if not self.filepath:
            return False
        content = self.get_content()
        with open(self.filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        self._modified = False
        return True

    def is_modified(self):
        return self._modified

    # ------------------ Простенька підсвітка синтаксису ------------------
    def highlight_syntax(self):
        # remove old tags
        self.text.tag_remove('kw', '1.0', 'end')
        self.text.tag_remove('comment', '1.0', 'end')
        self.text.tag_remove('string', '1.0', 'end')

        # define tags styles
        self.text.tag_configure('kw', foreground='#cc99ff')
        self.text.tag_configure('comment', foreground='#7f8c8d')
        self.text.tag_configure('string', foreground='#6ab04c')

        content = self.get_content()
        if not content:
            return

        # comments
        for m in re.finditer(r"#.*", content):
            start = f"1.0 + {m.start()} chars"
            end = f"1.0 + {m.end()} chars"
            try:
                self.text.tag_add('comment', start, end)
            except tk.TclError:
                pass

        # strings (simple)
        for m in re.finditer(r"('''.*?'''|\"\"\".*?\"\"\"|\".*?\"|'.*?')", content, re.DOTALL):
            start = f"1.0 + {m.start()} chars"
            end = f"1.0 + {m.end()} chars"
            try:
                self.text.tag_add('string', start, end)
            except tk.TclError:
                pass

        # keywords (word boundaries)
        for kw in PY_KEYWORDS:
            for m in re.finditer(rf"\b{re.escape(kw)}\b", content):
                start = f"1.0 + {m.start()} chars"
                end = f"1.0 + {m.end()} chars"
                try:
                    self.text.tag_add('kw', start, end)
                except tk.TclError:
                    pass

# -------------------------- Line Numbers --------------------------
class TextLineNumbers(tk.Canvas):
    def __init__(self, master, **kwargs):
        super().__init__(master, width=40, bg='#2f3640', highlightthickness=0)
        self.textwidget = None
        self.font = LINE_NUM_FONT

    def attach(self, text_widget):
        self.textwidget = text_widget
        self.textwidget.bind('<<Change>>', lambda e: self.redraw())
        self.textwidget.bind('<Configure>', lambda e: self.redraw())

    def redraw(self, *args):
        if not self.textwidget:
            return
        self.delete('all')
        i = self.textwidget.index('@0,0')
        while True:
            dline = self.textwidget.dlineinfo(i)
            if dline is None:
                break
            y = dline[1]
            linenum = str(i).split('.')[0]
            self.create_text(35, y, anchor='ne', text=linenum, font=self.font, fill='#dcdde1')
            i = self.textwidget.index(f"{i}+1line")

# -------------------------- File Explorer --------------------------
class FileBrowser(ttk.Frame):
    def __init__(self, parent, root_path, on_open_file):
        super().__init__(parent)
        self.on_open_file = on_open_file
        self.tree = ttk.Treeview(self)
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<Double-1>', self._on_double)

        # populate
        self.root_path = root_path
        self._build_tree()

    def _build_tree(self):
        self.tree.delete(*self.tree.get_children())
        root_id = self._insert_node('', self.root_path)
        self.tree.item(root_id, open=True)

    def _insert_node(self, parent, path):
        name = os.path.basename(path) or path
        node_id = self.tree.insert(parent, 'end', text=name, values=[path])
        if os.path.isdir(path):
            try:
                for entry in sorted(os.listdir(path)):
                    full = os.path.join(path, entry)
                    self._insert_node(node_id, full)
            except PermissionError:
                pass
        return node_id

    def _on_double(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        node = sel[0]
        path = self.tree.item(node, 'values')[0]
        if os.path.isfile(path):
            self.on_open_file(path)

# -------------------------- IDE Main --------------------------
class MyIDEApp:
    def __init__(self, root):
        self.root = root
        root.title('My Beautiful Python IDE')
        root.geometry('1100x720')

        # style
        style = ttk.Style()
        try:
            style.theme_use('clam')
        except Exception:
            pass

        # top toolbar
        toolbar = ttk.Frame(root)
        toolbar.pack(side='top', fill='x')

        btn_new = ttk.Button(toolbar, text='New', command=self.new_file)
        btn_open = ttk.Button(toolbar, text='Open', command=self.open_file_dialog)
        btn_save = ttk.Button(toolbar, text='Save', command=self.save_file)
        btn_saveas = ttk.Button(toolbar, text='Save As', command=self.save_file_as)
        btn_run = ttk.Button(toolbar, text='Run ▶', command=self.run_current)
        btn_stop = ttk.Button(toolbar, text='Stop ⏹', command=self.stop_current)

        for w in (btn_new, btn_open, btn_save, btn_saveas, btn_run, btn_stop):
            w.pack(side='left', padx=6, pady=6)

        # main paned window
        main_pane = ttk.Panedwindow(root, orient='horizontal')
        main_pane.pack(fill='both', expand=True)

        # left: file browser
        left_frame = ttk.Frame(main_pane, width=250)
        self.root_path = os.getcwd()
        self.browser = FileBrowser(left_frame, self.root_path, self.open_file)
        self.browser.pack(fill='both', expand=True)
        main_pane.add(left_frame, weight=1)

        # right: editor and terminal
        right_pane = ttk.Panedwindow(main_pane, orient='vertical')
        main_pane.add(right_pane, weight=4)

        # editor area (tabs)
        editor_frame = ttk.Frame(right_pane)
        self.notebook = ttk.Notebook(editor_frame)
        self.notebook.pack(fill='both', expand=True)
        editor_frame.pack(fill='both', expand=True)
        right_pane.add(editor_frame, weight=3)

        # terminal area
        term_frame = ttk.Frame(right_pane, height=200)
        term_label = ttk.Label(term_frame, text='Terminal / Output')
        term_label.pack(anchor='w')
        self.terminal = ScrolledText(term_frame, height=12, state='disabled', font=TERMINAL_FONT, bg='#1e1e1e', fg='#f5f6fa')
        self.terminal.pack(fill='both', expand=True)
        right_pane.add(term_frame, weight=1)

        # status bar
        self.status = ttk.Label(root, text='Ready')
        self.status.pack(side='bottom', fill='x')

        # tabs management
        self.tabs = []  # list of EditorTab
        self.open_temp_files = []
        self.current_process = None

        self.new_file()

        # keyboard shortcuts
        root.bind('<Control-s>', lambda e: self.save_file())
        root.bind('<Control-Shift-S>', lambda e: self.save_file_as())
        root.bind('<Control-n>', lambda e: self.new_file())
        root.bind('<Control-o>', lambda e: self.open_file_dialog())
        root.bind('<F5>', lambda e: self.run_current())

    # ------------------ Tabs ------------------
    def new_file(self, content=''):
        title = 'Untitled'
        tab = EditorTab(self.notebook, title=title, content=content, filepath=None)
        self.tabs.append(tab)
        self.notebook.add(tab.frame, text=title)
        self.notebook.select(tab.frame)

    def open_file(self, path=None):
        if path is None:
            return
        # read file
        try:
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read()
        except Exception as e:
            messagebox.showerror('Error', f'Cannot open file: {e}')
            return
        # check if already open
        for t in self.tabs:
            if t.filepath == path:
                self.notebook.select(t.frame)
                return
        title = os.path.basename(path)
        tab = EditorTab(self.notebook, title=title, content=content, filepath=path)
        self.tabs.append(tab)
        self.notebook.add(tab.frame, text=title)
        self.notebook.select(tab.frame)

    def open_file_dialog(self):
        path = filedialog.askopenfilename(initialdir=self.root_path, filetypes=[('Python Files', '*.py'), ('All Files', '*.*')])
        if path:
            self.open_file(path)

    def save_file(self):
        tab = self.get_current_tab()
        if not tab:
            return
        if tab.filepath:
            ok = tab.save(tab.filepath)
            if ok:
                self.set_tab_title(tab, os.path.basename(tab.filepath))
                self.set_status(f'Saved {tab.filepath}')
        else:
            self.save_file_as()

    def save_file_as(self):
        tab = self.get_current_tab()
        if not tab:
            return
        path = filedialog.asksaveasfilename(defaultextension='.py', filetypes=[('Python Files', '*.py')])
        if path:
            ok = tab.save(path)
            if ok:
                self.set_tab_title(tab, os.path.basename(path))
                self.set_status(f'Saved {path}')

    def set_tab_title(self, tab, title):
        idx = self.notebook.index(tab.frame)
        self.notebook.tab(idx, text=title)

    def get_current_tab(self):
        sel = self.notebook.select()
        for t in self.tabs:
            if str(t.frame) == sel:
                return t
        return None

    # ------------------ Run / Process ------------------
    def run_current(self):
        tab = self.get_current_tab()
        if not tab:
            return
        content = tab.get_content()

        # if file saved, run file; else write to temp file
        if tab.filepath:
            run_path = tab.filepath
            saved = True
            tab.save(tab.filepath)
        else:
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.py', mode='w', encoding='utf-8')
            tmp.write(content)
            tmp.close()
            run_path = tmp.name
            self.open_temp_files.append(run_path)
            saved = False

        # stop existing
        if self.current_process and self.current_process.poll() is None:
            self.stop_current()

        self.terminal.configure(state='normal')
        self.terminal.delete('1.0', 'end')
        self.terminal.configure(state='disabled')
        self.set_status(f'Running {run_path}')

        # start process
        python_exe = sys.executable or 'python'
        try:
            self.current_process = subprocess.Popen([python_exe, run_path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.PIPE, bufsize=1, text=True)
        except Exception as e:
            messagebox.showerror('Error', f'Failed to start process: {e}')
            return

        # thread to read output
        t = threading.Thread(target=self._reader_thread, args=(self.current_process, run_path), daemon=True)
        t.start()

    def _reader_thread(self, proc, run_path):
        try:
            for line in proc.stdout:
                self._append_terminal(line)
            proc.wait()
            exitcode = proc.returncode
            self._append_terminal(f"\n[Process exited with code {exitcode}]\n")
        except Exception as e:
            self._append_terminal(f"\n[Error reading process output: {e}]\n")
        finally:
            self.set_status('Ready')
            # cleanup temp files
            try:
                if run_path in self.open_temp_files and os.path.exists(run_path):
                    os.unlink(run_path)
                    self.open_temp_files.remove(run_path)
            except Exception:
                pass

    def _append_terminal(self, text):
        def _inner():
            self.terminal.configure(state='normal')
            self.terminal.insert('end', text)
            self.terminal.see('end')
            self.terminal.configure(state='disabled')
        self.root.after(0, _inner)

    def stop_current(self):
        if self.current_process and self.current_process.poll() is None:
            try:
                self.current_process.kill()
                self._append_terminal('\n[Process killed]\n')
                self.set_status('Process killed')
            except Exception as e:
                messagebox.showerror('Error', f'Failed to stop process: {e}')
        else:
            self.set_status('No running process')

    # ------------------ Utils ------------------
    def set_status(self, text):
        self.status.config(text=text)

# -------------------------- Main --------------------------

def main():
    root = tk.Tk()
    app = MyIDEApp(root)
    root.mainloop()

if __name__ == '__main__':
    main()
