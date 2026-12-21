"""Output destinations. Only the native picker can supply a save path."""
import os
from pathlib import Path
import re
import tempfile
import time
import zipfile

import logger as log


def choose(filename):
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        try:
            root.withdraw()
            root.attributes("-topmost", True)
            ext = Path(filename).suffix
            name = filedialog.asksaveasfilename(
                parent=root, title="拾页 · 另存为", initialfile=filename,
                defaultextension=ext, confirmoverwrite=True,
                filetypes=[("Markdown" if ext == ".md" else "ZIP", "*" + ext)])
            return Path(name) if name else None
        finally:
            root.destroy()
    except (ImportError, RuntimeError, OSError) as exc:
        raise log.Conflict("无法打开另存为窗口，请检查 Python 的 Tk 支持。") from exc


def save(dest, folder, markdown, body, photos, assets, zipped):
    ext = ".zip" if zipped else ".md"
    if (not dest.is_absolute() or dest.suffix.lower() != ext or log.linked(dest)
            or dest.resolve().is_relative_to(folder.resolve())
            or (dest.exists() and (not dest.is_file() or dest.stat().st_nlink != 1))):
        raise log.Conflict(f"请在会话日志目录外另存为 {ext} 文件，避免覆盖原日志。")
    existed = dest.exists()
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            tmp = Path(f.name)
            if zipped:
                with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as archive:
                    archive.writestr(markdown, body)
                    for name, path in photos.items():
                        archive.write(path, assets + "/" + name, zipfile.ZIP_STORED)
            else:
                f.write(body)
        if existed:
            os.replace(tmp, dest)
        else:
            log.rename(tmp, dest)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def clipboard(paths=None):
    """Write CF_HDROP, or query current drop paths without reading other formats."""
    import ctypes as c
    from ctypes import wintypes as w
    if os.name != "nt":
        raise log.Conflict("复制图文文件目前仅支持 Windows，请改用 ZIP。")
    u, k = c.WinDLL("user32", use_last_error=True), c.WinDLL("kernel32", use_last_error=True)
    ptr, uint = c.c_void_p, w.UINT

    def api(lib, name, result, *args):
        func = getattr(lib, name)
        func.argtypes, func.restype = args, result
        return func

    create = api(u, "CreateWindowExW", ptr, uint, w.LPCWSTR, w.LPCWSTR, uint,
                 c.c_int, c.c_int, c.c_int, c.c_int, ptr, ptr, ptr, ptr)
    window = create(0, "STATIC", "Shiye", 0, 0, 0, 0, 0, -3, None, None, None)
    if not window:
        raise c.WinError(c.get_last_error())
    handles = {}
    opened = False
    try:
        if paths:
            import struct
            effect = api(u, "RegisterClipboardFormatW", uint, w.LPCWSTR)("Preferred DropEffect")
            if not effect:
                raise c.WinError(c.get_last_error())
            names = ("\0".join(map(str, paths)) + "\0\0").encode("utf-16-le")
            drop = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names
            for fmt, data in ((15, drop), (effect, struct.pack("<I", 1))):
                handle = api(k, "GlobalAlloc", ptr, uint, c.c_size_t)(0x42, len(data))
                if not handle:
                    raise MemoryError()
                handles[fmt] = handle
                target = api(k, "GlobalLock", ptr, ptr)(handle)
                if not target:
                    raise c.WinError(c.get_last_error())
                c.memmove(target, data, len(data))
                api(k, "GlobalUnlock", w.BOOL, ptr)(handle)
        for _ in range(8):
            opened = api(u, "OpenClipboard", w.BOOL, ptr)(window)
            if opened:
                break
            time.sleep(.04)
        if not opened:
            raise log.Conflict("剪贴板正忙，请稍后重试。")
        if not paths:
            if not u.IsClipboardFormatAvailable(15):
                return []
            drop = api(u, "GetClipboardData", ptr, uint)(15)
            if not drop:
                raise OSError()
            query = api(c.windll.shell32, "DragQueryFileW", uint, ptr, uint, w.LPWSTR, uint)
            result = []
            for index in range(query(drop, 0xffffffff, None, 0)):
                buf = c.create_unicode_buffer(query(drop, index, None, 0) + 1)
                if not query(drop, index, buf, len(buf)):
                    raise OSError()
                result.append(Path(buf.value))
            return result
        if not u.EmptyClipboard():
            raise c.WinError(c.get_last_error())
        for fmt in list(handles):
            if not api(u, "SetClipboardData", ptr, uint, ptr)(fmt, handles[fmt]):
                raise c.WinError(c.get_last_error())
            del handles[fmt]  # System now owns the memory.
    finally:
        if opened:
            u.CloseClipboard()
        for handle in handles.values():
            api(k, "GlobalFree", ptr, ptr)(handle)
        api(u, "DestroyWindow", w.BOOL, ptr)(window)


def cleanup(root):
    # Only remove known generated files. Never traverse user links or unrelated folders.
    for directory in root.glob("copy-*"):
        try:
            if (log.linked(directory) or not directory.is_dir() or
                    time.time() - directory.stat().st_mtime < 86400):
                continue
            if any(p.is_relative_to(directory) for p in clipboard()):
                continue
            for entry in directory.iterdir():
                if log.linked(entry):
                    continue
                if entry.suffix == ".md" and entry.is_file():
                    entry.unlink()
                elif entry.suffix == ".assets" and entry.is_dir():
                    for photo in entry.iterdir():
                        if not log.linked(photo) and re.fullmatch(r"[a-f0-9]{64}\.(png|jpg|gif|webp)", photo.name):
                            photo.unlink()
                    entry.rmdir()
            directory.rmdir()
        except (OSError, log.Conflict):
            continue


def copy_files(data, markdown, body, photos, assets):
    if os.name != "nt":
        raise log.Conflict("复制图文文件目前仅支持 Windows，请改用 ZIP。")
    root = data / "exports"
    if not data.is_absolute() or log.linked(root):
        raise log.Conflict("无法安全定位导出缓存。")
    root.mkdir(parents=True, exist_ok=True)
    cleanup(root)
    directory = Path(tempfile.mkdtemp(prefix="copy-", dir=root))
    paths = [directory / markdown]
    paths[0].write_bytes(body)
    if photos:
        paths.append(directory / assets)
        paths[1].mkdir()
        for name, path in photos.items():
            (paths[1] / name).write_bytes(path.read_bytes())
    clipboard(paths)
