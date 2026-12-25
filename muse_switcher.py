from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import uuid
from datetime import datetime
from pathlib import Path
from tkinter import messagebox, simpledialog
from typing import Callable

MUSE_PACKAGE_FAMILY = "Facebook.Muse_8xx8rvfyw5nnt"
MUSE_AUMID = f"{MUSE_PACKAGE_FAMILY}!App"
MUSE_LNK = Path.home() / "Desktop" / "Muse.lnk"
MUSE_LOCAL_STATE = (
    Path(os.environ.get("LOCALAPPDATA", ""))
    / "Packages"
    / MUSE_PACKAGE_FAMILY
    / "LocalState"
)
PROFILES_DIR = Path(__file__).resolve().parent / "profiles"

ACCOUNT_ITEMS = (
    "auth",
    "AuthRollout",
    "HatchEmbedDurableCache",
    "WebView2",
    "WebView2Spaces",
    "embed-preferences.json",
)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _read_user_id_from(base_dir: Path) -> str | None:
    defaults_path = base_dir / "auth" / "defaults.json"
    if not defaults_path.is_file():
        return None
    try:
        data = json.loads(defaults_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    uid = data.get("muse_sign_in_user")
    return str(uid) if uid else None


class MuseProfileManager:
    def __init__(
        self,
        local_state_dir: Path,
        profiles_dir: Path,
        reset_acls: bool = True,
    ) -> None:
        self.local_state_dir = Path(local_state_dir)
        self.profiles_dir = Path(profiles_dir)
        self.reset_acls = reset_acls
        self.state_file = self.profiles_dir / "state.json"

    def load_state(self) -> dict:
        if not self.state_file.is_file():
            return {"active_id": None, "accounts": []}
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise RuntimeError(f"状态文件读取失败，请检查：{self.state_file}")
        if not isinstance(data, dict):
            raise RuntimeError(f"状态文件格式异常：{self.state_file}")
        data.setdefault("active_id", None)
        data.setdefault("accounts", [])
        return data

    def save_state(self, state: dict) -> None:
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_name(f".state.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def _find_slot(self, state: dict, slot_id: str | None) -> dict | None:
        if not slot_id:
            return None
        for acc in state["accounts"]:
            if acc["id"] == slot_id:
                return acc
        return None

    def read_live_user_id(self) -> str | None:
        return _read_user_id_from(self.local_state_dir)

    def has_live_account_data(self) -> bool:
        return any((self.local_state_dir / item).exists() for item in ACCOUNT_ITEMS)

    def sync_active_user_id(self) -> str | None:
        state = self.load_state()
        live_uid = self.read_live_user_id()
        slot = self._find_slot(state, state.get("active_id"))
        if slot and live_uid and not slot.get("muse_user_id"):
            slot["muse_user_id"] = live_uid
            slot["updated_at"] = _now_str()
            self.save_state(state)
        return live_uid

    def bind_current_account(self, name: str) -> dict:
        name = name.strip()
        if not name:
            raise ValueError("账号备注不能为空")
        state = self.load_state()
        if state.get("active_id") is not None:
            raise ValueError("当前已有绑定的账号，如需添加其他账号请点击“+ 添加新账号”")
        slot = {
            "id": uuid.uuid4().hex[:12],
            "name": name,
            "muse_user_id": self.read_live_user_id() or "",
            "updated_at": _now_str(),
        }
        state["accounts"].append(slot)
        state["active_id"] = slot["id"]
        self.save_state(state)
        return slot

    def _move_with_retry(self, src: Path, dst: Path) -> None:
        last_err: Exception | None = None
        for attempt in range(8):
            try:
                shutil.move(str(src), str(dst))
                return
            except (PermissionError, OSError) as exc:
                last_err = exc
                if attempt < 7:
                    time.sleep(0.4)
        raise OSError(f"移动文件失败：{src} -> {dst} ({last_err})") from last_err

    def _reset_item_acl(self, path: Path) -> None:
        if not self.reset_acls or os.name != "nt" or not path.exists():
            return
        # Restore inherited AppContainer package SID ACLs from LocalState.
        try:
            subprocess.run(
                ["icacls", str(path), "/reset", "/T", "/Q"],
                capture_output=True,
                creationflags=CREATE_NO_WINDOW,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    def archive_live_to_slot(self, slot_id: str) -> None:
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        staging = self.profiles_dir / f"{slot_id}.__incoming__"
        target = self.profiles_dir / slot_id
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True, exist_ok=True)

        moved: list[str] = []
        try:
            for item in ACCOUNT_ITEMS:
                src = self.local_state_dir / item
                if src.exists():
                    self._move_with_retry(src, staging / item)
                    moved.append(item)
        except Exception:
            for item in reversed(moved):
                src = staging / item
                dst = self.local_state_dir / item
                if src.exists() and not dst.exists():
                    try:
                        self._move_with_retry(src, dst)
                    except OSError:
                        pass
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise

        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)

        state = self.load_state()
        slot = self._find_slot(state, slot_id)
        if slot is not None:
            detected_uid = _read_user_id_from(target)
            if detected_uid:
                slot["muse_user_id"] = detected_uid
            slot["updated_at"] = _now_str()
            self.save_state(state)

    def restore_slot_to_live(self, slot_id: str) -> None:
        slot_dir = self.profiles_dir / slot_id
        if not slot_dir.is_dir():
            return
        self.local_state_dir.mkdir(parents=True, exist_ok=True)

        moved: list[str] = []
        try:
            for item in ACCOUNT_ITEMS:
                src = slot_dir / item
                dst = self.local_state_dir / item
                if src.exists():
                    if dst.exists():
                        raise FileExistsError(f"目标位置已存在同名项：{dst}")
                    self._move_with_retry(src, dst)
                    moved.append(item)
        except Exception:
            for item in reversed(moved):
                src = self.local_state_dir / item
                dst = slot_dir / item
                if src.exists() and not dst.exists():
                    try:
                        self._move_with_retry(src, dst)
                    except OSError:
                        pass
            raise

        for item in moved:
            self._reset_item_acl(self.local_state_dir / item)

    def create_new_account(self, name: str) -> dict:
        name = name.strip()
        if not name:
            raise ValueError("账号备注不能为空")
        state = self.load_state()
        active_id = state.get("active_id")
        if active_id is not None:
            self.archive_live_to_slot(active_id)
            state = self.load_state()
            state["active_id"] = None
            self.save_state(state)
        elif self.has_live_account_data():
            raise ValueError("检测到当前有未保存的登录数据，请先点击“保存当前账号”")

        slot = {
            "id": uuid.uuid4().hex[:12],
            "name": name,
            "muse_user_id": "",
            "updated_at": _now_str(),
        }
        state["accounts"].append(slot)
        state["active_id"] = slot["id"]
        self.save_state(state)
        return slot

    def switch_to_account(self, target_id: str) -> dict:
        state = self.load_state()
        target = self._find_slot(state, target_id)
        if target is None:
            raise ValueError("目标账号不存在")

        prev_id = state.get("active_id")
        if prev_id == target_id:
            self.sync_active_user_id()
            return self._find_slot(self.load_state(), target_id) or target

        if prev_id is None and self.has_live_account_data():
            raise ValueError("检测到当前有未保存的登录数据，请先点击“保存当前账号”")

        if prev_id is not None:
            self.archive_live_to_slot(prev_id)
            state = self.load_state()
            state["active_id"] = None
            self.save_state(state)

        try:
            self.restore_slot_to_live(target_id)
        except Exception:
            if prev_id is not None:
                try:
                    self.restore_slot_to_live(prev_id)
                    rb_state = self.load_state()
                    rb_state["active_id"] = prev_id
                    self.save_state(rb_state)
                except Exception:
                    pass
            raise

        state = self.load_state()
        state["active_id"] = target_id
        updated = self._find_slot(state, target_id)
        if updated is not None:
            live_uid = self.read_live_user_id()
            if live_uid and not updated.get("muse_user_id"):
                updated["muse_user_id"] = live_uid
            updated["updated_at"] = _now_str()
        self.save_state(state)
        return updated or target

    def rename_account(self, slot_id: str, new_name: str) -> None:
        new_name = new_name.strip()
        if not new_name:
            raise ValueError("账号备注不能为空")
        state = self.load_state()
        slot = self._find_slot(state, slot_id)
        if slot is None:
            raise ValueError("账号不存在")
        slot["name"] = new_name
        slot["updated_at"] = _now_str()
        self.save_state(state)

    def delete_account(self, slot_id: str) -> None:
        state = self.load_state()
        slot = self._find_slot(state, slot_id)
        if slot is None:
            raise ValueError("账号不存在")
        is_active = state.get("active_id") == slot_id
        if not is_active:
            slot_dir = self.profiles_dir / slot_id
            if slot_dir.exists():
                shutil.rmtree(slot_dir)
        else:
            state["active_id"] = None
        state["accounts"] = [a for a in state["accounts"] if a["id"] != slot_id]
        self.save_state(state)


def find_muse_pids() -> tuple[list[int], list[int]]:
    ps_script = (
        f"$p = Get-CimInstance Win32_Process | Where-Object {{ "
        f"$_.Name -in @('Muse.Root.exe','Muse.ChromeHost.exe') -or "
        f"($_.Name -eq 'msedgewebview2.exe' -and $_.CommandLine -like '*{MUSE_PACKAGE_FAMILY}*') }}; "
        f"$root = @($p | Where-Object {{ $_.Name -eq 'Muse.Root.exe' }} | ForEach-Object {{ [int]$_.ProcessId }}); "
        f"$all = @($p | ForEach-Object {{ [int]$_.ProcessId }}); "
        f"@{{ root = $root; all = $all }} | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=CREATE_NO_WINDOW,
        timeout=15,
        check=False,
    )
    raw = proc.stdout.strip()
    if not raw:
        return [], []
    data = json.loads(raw)
    root_pids = data.get("root") or []
    all_pids = data.get("all") or []
    if isinstance(root_pids, int):
        root_pids = [root_pids]
    if isinstance(all_pids, int):
        all_pids = [all_pids]
    return [int(x) for x in root_pids], [int(x) for x in all_pids]


def stop_muse(status_cb: Callable[[str], None] | None = None) -> None:
    root_pids, all_pids = find_muse_pids()
    if not all_pids:
        return

    if status_cb:
        status_cb("正在正常关闭 Muse...")
    for pid in root_pids:
        subprocess.run(
            ["taskkill", "/PID", str(pid)],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=10,
            check=False,
        )

    deadline = time.monotonic() + 3.5
    while time.monotonic() < deadline:
        _, all_pids = find_muse_pids()
        if not all_pids:
            return
        time.sleep(0.3)

    if status_cb:
        status_cb("正在强制结束残留进程...")
    for pid in all_pids:
        subprocess.run(
            ["taskkill", "/F", "/PID", str(pid)],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=10,
            check=False,
        )

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        _, all_pids = find_muse_pids()
        if not all_pids:
            return
        time.sleep(0.3)

    raise RuntimeError(f"无法完全关闭 Muse 相关进程（PID：{all_pids}），已取消文件操作以保护数据。")


def launch_muse() -> None:
    try:
        subprocess.Popen(
            ["explorer.exe", f"shell:AppsFolder\\{MUSE_AUMID}"],
            creationflags=CREATE_NO_WINDOW,
        )
    except OSError:
        if MUSE_LNK.exists():
            os.startfile(str(MUSE_LNK))
        else:
            raise


AVATAR_DIR = Path(__file__).resolve().parent / "avatars"
ACCENT_PALETTE = (
    "#f59e0b",
    "#e11d48",
    "#3b82f6",
    "#d97706",
    "#6366f1",
    "#10b981",
    "#8b5cf6",
    "#ec4899",
)
AVATAR_EXTS = (".png", ".jpg", ".jpeg", ".webp")
UI_FONT = "Microsoft YaHei UI"
BG = "#f4f6fb"
CARD_W, CARD_H, AVATAR = 268, 112, 76


def _round_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw) -> int:
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def _load_avatar(name: str, size: int, accent: str):
    path = next((AVATAR_DIR / f"{name}{ext}" for ext in AVATAR_EXTS if (AVATAR_DIR / f"{name}{ext}").is_file()), None)
    if path is None:
        return None
    from PIL import Image, ImageDraw, ImageTk

    ss = 4  # supersample for smooth circle edges
    big = size * ss
    ring = 3 * ss
    src = Image.open(path).convert("RGBA")
    w, h = src.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    img = src.crop((left, top, left + side, top + side)).resize(
        (big - 2 * ring, big - 2 * ring), Image.LANCZOS
    )
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, *img.size), fill=255)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(out).ellipse((0, 0, big, big), fill=accent)
    out.paste(img, (ring, ring), mask)
    return ImageTk.PhotoImage(out.resize((size, size), Image.LANCZOS))


class MuseSwitcherApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Muse 号池 · 快捷切号")
        self.root.configure(bg=BG)
        self.root.geometry("640x480")
        self.root.minsize(600, 460)
        ico = AVATAR_DIR / "app.ico"
        if ico.is_file():
            try:
                self.root.iconbitmap(str(ico))
            except Exception:
                pass

        self.manager = MuseProfileManager(MUSE_LOCAL_STATE, PROFILES_DIR, reset_acls=True)
        self._busy = False
        self._buttons: list[tk.Button] = []
        self._selected: str | None = None
        self._avatars: dict[str, object] = {}

        self._build_ui()
        self.refresh_ui()

    # ---------- layout ----------
    def _build_ui(self) -> None:
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill=tk.X, padx=22, pady=(18, 6))
        left = tk.Frame(header, bg=BG)
        left.pack(side=tk.LEFT)
        tk.Label(left, text="Muse 号池", bg=BG, fg="#111827",
                 font=(UI_FONT, 18, "bold")).pack(anchor=tk.W)
        self.subtitle_var = tk.StringVar(value="")
        tk.Label(left, textvariable=self.subtitle_var, bg=BG, fg="#6b7280",
                 font=(UI_FONT, 9)).pack(anchor=tk.W, pady=(2, 0))

        self.status_canvas = tk.Canvas(header, width=124, height=30, bg=BG, highlightthickness=0)
        self.status_canvas.pack(side=tk.RIGHT, pady=(4, 0))

        self.cards = tk.Frame(self.root, bg=BG)
        self.cards.pack(fill=tk.BOTH, expand=True, padx=16, pady=(6, 0))
        self.cards.columnconfigure((0, 1), weight=1)

        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill=tk.X, padx=22, pady=(4, 6))
        self._make_button(bar, "▶  切换并启动", self.on_switch, primary=True).pack(side=tk.LEFT)
        for text, cmd in [("保存当前", self.on_bind_current), ("+ 新账号", self.on_add_new),
                          ("重命名", self.on_rename), ("删除", self.on_delete)]:
            self._make_button(bar, text, cmd).pack(side=tk.LEFT, padx=(8, 0))
        self._make_button(bar, "⟳", self.refresh_ui).pack(side=tk.RIGHT)

        foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill=tk.X, padx=22, pady=(2, 14))
        self.footer_var = tk.StringVar(value="双击头像卡片即可切换并启动")
        tk.Label(foot, textvariable=self.footer_var, bg=BG, fg="#4b5563",
                 font=(UI_FONT, 9)).pack(anchor=tk.W)
        tk.Label(foot, text="⚠ 切号请在本工具操作，不要在 Muse 内点“退出登录”（令牌会失效）",
                 bg=BG, fg="#b45309", font=(UI_FONT, 8)).pack(anchor=tk.W, pady=(2, 0))

    def _make_button(self, parent, text, cmd, primary: bool = False) -> tk.Button:
        if primary:
            colors = dict(bg="#6366f1", fg="white", activebackground="#4f46e5",
                          activeforeground="white", disabledforeground="#c7d2fe")
        else:
            colors = dict(bg="white", fg="#374151", activebackground="#eef2ff",
                          activeforeground="#4338ca", disabledforeground="#9ca3af")
        btn = tk.Button(parent, text=text, command=cmd, relief=tk.FLAT, bd=0, cursor="hand2",
                        font=(UI_FONT, 10, "bold" if primary else "normal"),
                        padx=16 if primary else 12, pady=7,
                        highlightthickness=0 if primary else 1,
                        highlightbackground="#e5e7eb", **colors)
        self._buttons.append(btn)
        return btn

    def _draw_status(self, running: bool | None) -> None:
        c = self.status_canvas
        c.delete("all")
        text, fg, bg, dot = {
            True: ("运行中", "#047857", "#d1fae5", "#10b981"),
            False: ("未运行", "#4b5563", "#e5e7eb", "#9ca3af"),
            None: ("未知", "#92400e", "#fef3c7", "#f59e0b"),
        }[running]
        _round_rect(c, 4, 2, 122, 28, 13, fill=bg, outline="")
        c.create_oval(16, 11, 24, 19, fill=dot, outline="")
        c.create_text(32, 15, text=f"Muse {text}", anchor=tk.W, fill=fg, font=(UI_FONT, 9, "bold"))

    def _accent(self, idx: int) -> str:
        return ACCENT_PALETTE[idx % len(ACCENT_PALETTE)]

    def _avatar(self, name: str, accent: str):
        key = (name, accent)
        if key not in self._avatars:
            try:
                self._avatars[key] = _load_avatar(name, AVATAR, accent)
            except Exception:
                self._avatars[key] = None
        return self._avatars[key]

    def _draw_card(self, acc: dict, is_cur: bool, idx: int) -> tk.Canvas:
        name = acc["name"]
        accent = self._accent(idx)
        selected = acc["id"] == self._selected
        c = tk.Canvas(self.cards, width=CARD_W + 8, height=CARD_H + 8, bg=BG,
                      highlightthickness=0, cursor="hand2")

        _round_rect(c, 6, 7, CARD_W + 6, CARD_H + 7, 18, fill="#e6e9f2", outline="")  # shadow
        outline = accent if (is_cur or selected) else "#e5e7eb"
        body = _round_rect(c, 3, 3, CARD_W + 3, CARD_H + 3, 18, fill="white",
                           outline=outline, width=3 if is_cur else (2 if selected else 1))

        ax, ay = 18, (CARD_H + 6 - AVATAR) // 2
        img = self._avatar(name, accent)
        if img is not None:
            c.create_image(ax, ay, image=img, anchor=tk.NW)
        else:
            c.create_oval(ax, ay, ax + AVATAR, ay + AVATAR, fill=accent, outline="")
            c.create_text(ax + AVATAR / 2, ay + AVATAR / 2, text=name[:1], fill="white",
                          font=(UI_FONT, 24, "bold"))

        tx = ax + AVATAR + 16
        c.create_text(tx, 34, text=name, anchor=tk.W, fill="#111827", font=(UI_FONT, 14, "bold"))
        c.create_text(tx, 62, text=f"ID  {acc.get('muse_user_id') or '待登录获取'}",
                      anchor=tk.W, fill="#6b7280", font=(UI_FONT, 9))
        c.create_text(tx, 84, text=acc.get("updated_at") or "", anchor=tk.W,
                      fill="#9ca3af", font=(UI_FONT, 8))
        if is_cur:
            _round_rect(c, CARD_W - 58, 12, CARD_W - 8, 34, 11, fill=accent, outline="")
            c.create_text(CARD_W - 33, 23, text="使用中", fill="white", font=(UI_FONT, 8, "bold"))

        c.bind("<Enter>", lambda _e: c.itemconfigure(body, fill="#fafbff"))
        c.bind("<Leave>", lambda _e: c.itemconfigure(body, fill="white"))
        c.bind("<Button-1>", lambda _e, i=acc["id"]: self._select(i))
        c.bind("<Double-1>", lambda _e, i=acc["id"]: (self._select(i), self.on_switch()))
        return c

    def _select(self, slot_id: str) -> None:
        if self._busy or slot_id == self._selected:
            return
        self._selected = slot_id
        self.refresh_ui(check_process=False)

    # ---------- state ----------
    def _set_busy(self, busy: bool, message: str | None = None) -> None:
        self._busy = busy
        for btn in self._buttons:
            btn.configure(state=tk.DISABLED if busy else tk.NORMAL)
        self.root.configure(cursor="watch" if busy else "")
        if message is not None:
            self.footer_var.set(message)

    def _selected_id(self) -> str | None:
        return self._selected

    def _run_bg(self, work: Callable[[Callable[[str], None]], str]) -> None:
        if self._busy:
            return
        self._set_busy(True, "处理中...")

        def status_cb(msg: str) -> None:
            self.root.after(0, lambda m=msg: self.footer_var.set(m))

        def runner() -> None:
            try:
                done_msg = work(status_cb)
            except Exception as exc:
                err_msg = str(exc)
                self.root.after(0, lambda m=err_msg: (
                    self._set_busy(False, f"失败：{m}"),
                    self.refresh_ui(),
                    messagebox.showerror("操作失败", m, parent=self.root),
                ))
            else:
                self.root.after(0, lambda m=done_msg: (self._set_busy(False, m), self.refresh_ui()))

        threading.Thread(target=runner, daemon=True).start()

    def refresh_ui(self, check_process: bool = True) -> None:
        try:
            self.manager.sync_active_user_id()
            state = self.manager.load_state()
            live_uid = self.manager.read_live_user_id()
        except Exception as exc:
            messagebox.showerror("读取状态失败", str(exc), parent=self.root)
            return

        active_id = state.get("active_id")
        ids = {a["id"] for a in state["accounts"]}
        if self._selected not in ids:
            self._selected = active_id

        accounts = state["accounts"]

        for w in self.cards.winfo_children():
            w.destroy()
        active_name = "未绑定"
        for idx, acc in enumerate(accounts):
            is_cur = acc["id"] == active_id
            if is_cur:
                active_name = acc["name"]
            self._draw_card(acc, is_cur, idx).grid(row=idx // 2, column=idx % 2, padx=6, pady=6)
        if not accounts:
            tk.Label(self.cards, text="还没有账号，先点击“保存当前”录入正在登录的账号",
                     bg=BG, fg="#6b7280", font=(UI_FONT, 10)).grid(row=0, column=0, pady=40)

        self.subtitle_var.set(f"当前账号：{active_name}    实时 ID：{live_uid or '未登录'}")
        if check_process:
            try:
                _, all_pids = find_muse_pids()
                self._draw_status(bool(all_pids))
            except Exception:
                self._draw_status(None)

    def _confirm_mismatch_if_needed(self) -> bool:
        state = self.manager.load_state()
        active_id = state.get("active_id")
        if not active_id:
            return True
        slot = next((a for a in state["accounts"] if a["id"] == active_id), None)
        live_uid = self.manager.read_live_user_id()
        saved_uid = slot.get("muse_user_id") if slot else ""
        if slot and live_uid and saved_uid and live_uid != saved_uid:
            return messagebox.askyesno(
                "账号 ID 发生变化",
                f"当前槽位“{slot['name']}”记录的 Muse ID 为 {saved_uid}，\n"
                f"但本地实际登录的 Muse ID 为 {live_uid}。\n\n"
                "继续切换会用本地新 ID 更新该槽位，是否继续？",
                parent=self.root,
            )
        return True

    def _ensure_no_unsaved_live(self) -> bool:
        state = self.manager.load_state()
        if state.get("active_id") is None and self.manager.has_live_account_data():
            messagebox.showwarning(
                "请先保存当前账号",
                "检测到 Muse 当前存在未绑定的本地账号数据。\n"
                "为防止数据丢失，请先点击“保存当前账号”为其命名后再操作。",
                parent=self.root,
            )
            return False
        return True

    def on_bind_current(self) -> None:
        if self._busy:
            return
        state = self.manager.load_state()
        if state.get("active_id") is not None:
            messagebox.showinfo(
                "已绑定",
                "当前登录账号已经绑定到槽位。\n如需录入下一个账号，请点击“+ 添加新账号”。",
                parent=self.root,
            )
            return
        name = simpledialog.askstring(
            "保存当前账号",
            "请输入当前 Muse 账号的备注名（如：账号1 / 主号）：",
            parent=self.root,
        )
        if not name or not name.strip():
            return
        try:
            slot = self.manager.bind_current_account(name)
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            return
        self.footer_var.set(f"已保存当前账号：{slot['name']}")
        self.refresh_ui()

    def on_add_new(self) -> None:
        if self._busy:
            return
        if not self._ensure_no_unsaved_live() or not self._confirm_mismatch_if_needed():
            return
        name = simpledialog.askstring(
            "添加新账号",
            "请输入新账号的备注名（如：账号2）：\n确认后将归档当前账号并打开空白登录界面。",
            parent=self.root,
        )
        if not name or not name.strip():
            return
        clean_name = name.strip()

        def work(status_cb: Callable[[str], None]) -> str:
            stop_muse(status_cb)
            status_cb("正在归档当前账号并准备新槽位...")
            slot = self.manager.create_new_account(clean_name)
            status_cb("正在启动 Muse（请在新窗口中登录该账号）...")
            launch_muse()
            return f"已切换到新账号槽位：{slot['name']}，请在 Muse 中登录"

        self._run_bg(work)

    def on_switch(self) -> None:
        if self._busy:
            return
        target_id = self._selected_id()
        if not target_id:
            messagebox.showinfo("提示", "请先在列表中选择要切换的账号。", parent=self.root)
            return
        if not self._ensure_no_unsaved_live() or not self._confirm_mismatch_if_needed():
            return

        def work(status_cb: Callable[[str], None]) -> str:
            stop_muse(status_cb)
            status_cb("正在切换账号数据...")
            slot = self.manager.switch_to_account(target_id)
            status_cb("正在启动 Muse...")
            launch_muse()
            return f"已切换并启动：{slot['name']}"

        self._run_bg(work)

    def on_rename(self) -> None:
        if self._busy:
            return
        target_id = self._selected_id()
        if not target_id:
            messagebox.showinfo("提示", "请先选择要重命名的账号。", parent=self.root)
            return
        state = self.manager.load_state()
        slot = next((a for a in state["accounts"] if a["id"] == target_id), None)
        if slot is None:
            return
        new_name = simpledialog.askstring(
            "重命名",
            "请输入新的账号备注：",
            initialvalue=slot["name"],
            parent=self.root,
        )
        if not new_name or not new_name.strip():
            return
        try:
            self.manager.rename_account(target_id, new_name)
        except Exception as exc:
            messagebox.showerror("重命名失败", str(exc), parent=self.root)
            return
        self.footer_var.set(f"已重命名为：{new_name.strip()}")
        self.refresh_ui()

    def on_delete(self) -> None:
        if self._busy:
            return
        target_id = self._selected_id()
        if not target_id:
            messagebox.showinfo("提示", "请先选择要删除的账号。", parent=self.root)
            return
        state = self.manager.load_state()
        slot = next((a for a in state["accounts"] if a["id"] == target_id), None)
        if slot is None:
            return
        is_active = state.get("active_id") == target_id
        msg = (
            f"确定移除当前账号槽位“{slot['name']}”吗？\n\n"
            "注意：不会删除 Muse 当前本地登录文件，仅解除该槽位绑定。"
            if is_active
            else f"确定删除账号“{slot['name']}”及其已归档的本地登录数据吗？\n\n此操作不可恢复。"
        )
        if not messagebox.askyesno("确认删除", msg, parent=self.root):
            return
        try:
            self.manager.delete_account(target_id)
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc), parent=self.root)
            return
        self.footer_var.set(f"已删除账号：{slot['name']}")
        self.refresh_ui()


def _write_fake_account(base: Path, uid: str, tag: str) -> None:
    (base / "auth" / "muse.auth.tokens").mkdir(parents=True, exist_ok=True)
    (base / "auth" / "defaults.json").write_text(
        json.dumps({"muse_sign_in_user": uid}), encoding="utf-8"
    )
    (base / "auth" / "muse.auth.tokens" / "token.bin").write_text(f"tok-{tag}", encoding="utf-8")
    (base / "AuthRollout").mkdir(parents=True, exist_ok=True)
    (base / "AuthRollout" / "device-v1.json").write_text(f"roll-{tag}", encoding="utf-8")
    (base / "HatchEmbedDurableCache").mkdir(parents=True, exist_ok=True)
    (base / "HatchEmbedDurableCache" / "avatar.bin").write_bytes(f"av-{tag}".encode())
    (base / "WebView2" / "EBWebView").mkdir(parents=True, exist_ok=True)
    (base / "WebView2" / "EBWebView" / "Cookies").write_text(f"ck-{tag}", encoding="utf-8")
    (base / "WebView2Spaces" / "EBWebView").mkdir(parents=True, exist_ok=True)
    (base / "WebView2Spaces" / "EBWebView" / "Local State").write_text(
        f"sp-{tag}", encoding="utf-8"
    )
    (base / "embed-preferences.json").write_text(f'{{"tag":"{tag}"}}', encoding="utf-8")


def run_self_test() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        live = root / "LocalState"
        profiles = root / "profiles"
        live.mkdir()
        (live / "ChromeBridge").mkdir()
        (live / "ChromeBridge" / "config.json").write_text("shared-bridge", encoding="utf-8")
        (live / "install-id.txt").write_text("shared-install-id", encoding="utf-8")

        _write_fake_account(live, "111", "acc1")
        mgr = MuseProfileManager(live, profiles, reset_acls=False)

        # 1. Bind live Account 1
        acc1 = mgr.bind_current_account("账号1")
        assert acc1["muse_user_id"] == "111"
        assert mgr.load_state()["active_id"] == acc1["id"]

        # 2. Create Account 2 -> archives Account 1, keeps shared files untouched
        acc2 = mgr.create_new_account("账号2")
        assert not mgr.has_live_account_data()
        assert (live / "ChromeBridge" / "config.json").read_text(encoding="utf-8") == "shared-bridge"
        assert (live / "install-id.txt").read_text(encoding="utf-8") == "shared-install-id"
        assert (profiles / acc1["id"] / "WebView2" / "EBWebView" / "Cookies").read_text(
            encoding="utf-8"
        ) == "ck-acc1"

        # 3. Simulate Account 2 login & switch back to Account 1
        _write_fake_account(live, "222", "acc2")
        mgr.switch_to_account(acc1["id"])
        assert mgr.read_live_user_id() == "111"
        assert (live / "auth" / "muse.auth.tokens" / "token.bin").read_text(
            encoding="utf-8"
        ) == "tok-acc1"
        assert (live / "HatchEmbedDurableCache" / "avatar.bin").read_bytes() == b"av-acc1"
        acc2_saved = next(a for a in mgr.load_state()["accounts"] if a["id"] == acc2["id"])
        assert acc2_saved["muse_user_id"] == "222"

        # 4. Switch back to Account 2
        mgr.switch_to_account(acc2["id"])
        assert mgr.read_live_user_id() == "222"
        assert (live / "embed-preferences.json").read_text(encoding="utf-8") == '{"tag":"acc2"}'

        # 5. Guard against unsaved live data when active_id is None
        mgr.delete_account(acc2["id"])
        assert mgr.load_state()["active_id"] is None
        assert mgr.read_live_user_id() == "222"  # deleting active slot keeps live LocalState
        try:
            mgr.create_new_account("should-fail")
            raise AssertionError("Expected ValueError for unsaved live data")
        except ValueError:
            pass
        try:
            mgr.switch_to_account(acc1["id"])
            raise AssertionError("Expected ValueError for unsaved live data")
        except ValueError:
            pass

        # 6. Mid-move rollback during archive_live_to_slot
        orig_move = mgr._move_with_retry
        calls = 0

        def flaky_move(src: Path, dst: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated lock")
            orig_move(src, dst)

        mgr._move_with_retry = flaky_move  # type: ignore[method-assign]
        try:
            mgr.archive_live_to_slot("rollback-test")
            raise AssertionError("Expected OSError from flaky_move")
        except OSError:
            pass
        mgr._move_with_retry = orig_move  # type: ignore[method-assign]
        assert (live / "auth" / "defaults.json").exists(), "First moved item must roll back"
        assert mgr.read_live_user_id() == "222"
        assert not (profiles / "rollback-test.__incoming__").exists()

        # 7. Deleting inactive slot removes its profile folder
        mgr.delete_account(acc1["id"])
        assert not (profiles / acc1["id"]).exists()
        assert mgr.load_state()["accounts"] == []

    print("SELF_TEST_OK")


def main() -> None:
    if "--self-test" in sys.argv:
        run_self_test()
        return

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = tk.Tk()
    MuseSwitcherApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
