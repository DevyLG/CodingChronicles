"""
StellaR - Advanced Game & Desktop Multi-Rule Automation Engine
Enhanced with modern CustomTkinter dark-tech UI, multi-monitor support,
magnifier loupe, robust OpenCV template matching, full workflow persistence,
live in-app activity console, per-rule cooldowns, and global hotkeys.
"""

import os
import sys
import time
import math
import json
import glob
import uuid
import threading
import traceback
import ctypes
import numpy as np
import cv2
import mss
from PIL import Image, ImageTk, ImageGrab
import customtkinter as ctk

# ---------------------------------------------------------------------------
# Windows DPI Awareness & Subsystem Setup
# ---------------------------------------------------------------------------
if sys.platform.startswith("win"):
    try:
        # Per-Monitor DPI aware (Windows 8.1+)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            # System DPI aware (Windows Vista+)
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

try:
    import keyboard
except ImportError:
    keyboard = None

try:
    import pydirectinput
    pydirectinput.PAUSE = 0.02
    pydirectinput.FAILSAFE = True
except ImportError:
    pydirectinput = None


# ---------------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------------
def safe_load_image(path):
    """Load grayscale image from path supporting non-ASCII Windows paths safely."""
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, "rb") as f:
            bytes_data = np.frombuffer(f.read(), dtype=np.uint8)
        img = cv2.imdecode(bytes_data, cv2.IMREAD_GRAYSCALE)
        return img
    except Exception as e:
        print(f"Error loading image {path}: {e}")
        return None


def parse_coords(val, default=(0, 0)):
    """Parse 'x, y' or '+x, -y' into tuple of ints."""
    if not val:
        return default
    try:
        parts = [int(float(p.strip())) for p in str(val).split(",")]
        if len(parts) >= 2:
            return (parts[0], parts[1])
    except Exception:
        pass
    return default


def parse_rgb(val, default=(255, 255, 255)):
    """Parse 'r, g, b' into tuple of 3 ints."""
    if not val:
        return default
    try:
        parts = [int(float(p.strip())) for p in str(val).split(",")]
        if len(parts) >= 3:
            return (parts[0], parts[1], parts[2])
    except Exception:
        pass
    return default


def color_diff_rgb(c1, c2):
    """Euclidean distance between two RGB tuples."""
    return math.sqrt((c1[0] - c2[0]) ** 2 + (c1[1] - c2[1]) ** 2 + (c1[2] - c2[2]) ** 2)


# ---------------------------------------------------------------------------
# Main Application Class
# ---------------------------------------------------------------------------
class PixelAutomationApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        # State Variables
        self.running = False
        self.bot_thread = None
        self.active_rules = []
        self.selected_rule_index = None
        self.rule_cooldowns = {}
        self.rule_stats = {}
        self.rule_badge_labels = {}
        self.cached_templates = {}

        # Settings
        self.scan_interval_ms = 100
        self.global_hotkeys_enabled = True
        self.target_monitor_index = 0  # 0 = All Screens (Virtual Desktop)

        # UI Color Palette (Dark-Tech / Cyberpunk Slate)
        self.COLOR_BG = "#0f1117"
        self.COLOR_CARD = "#171a23"
        self.COLOR_CARD_BORDER = "#272b38"
        self.COLOR_INPUT_BG = "#202432"
        self.COLOR_CYAN = "#00e5ff"
        self.COLOR_CYAN_HOVER = "#00b4db"
        self.COLOR_GREEN = "#10b981"
        self.COLOR_GREEN_HOVER = "#059669"
        self.COLOR_RED = "#f43f5e"
        self.COLOR_RED_HOVER = "#e11d48"
        self.COLOR_PURPLE = "#a855f7"
        self.COLOR_AMBER = "#f59e0b"
        self.COLOR_TEXT_PRIMARY = "#f8fafc"
        self.COLOR_TEXT_MUTED = "#94a3b8"

        # Window Setup
        self.title("StellaR - Advanced Game & Desktop Multi-Rule Automation Engine")
        self.geometry("980x880")
        self.minsize(920, 780)
        ctk.set_appearance_mode("Dark")
        self.configure(fg_color=self.COLOR_BG)

        # Protocol handlers
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        # Build Interface
        self.build_header()
        self.build_tabview()
        self.build_status_bar()

        # Register Global Hotkeys
        self.setup_hotkeys()

        # Load Existing Profiles & Auto-restore last session
        self.refresh_profiles()
        self.autorestore_last_workflow()

        self.log_message("StellaR Automation Engine initialized. Ready.", "SYSTEM")

    # =========================================================================
    # UI: HEADER & TITLE
    # =========================================================================
    def build_header(self):
        header_frame = ctk.CTkFrame(self, fg_color=self.COLOR_CARD, corner_radius=12, border_width=1, border_color=self.COLOR_CARD_BORDER)
        header_frame.pack(fill="x", padx=16, pady=(12, 6))

        # Brand / Title
        title_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        title_box.pack(side="left", padx=16, pady=10)

        title_label = ctk.CTkLabel(
            title_box,
            text="⚡ STELLAR ENGINE",
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=self.COLOR_CYAN
        )
        title_label.pack(anchor="w")

        sub_label = ctk.CTkLabel(
            title_box,
            text="Multi-Rule Visual & Pixel Automation Suite",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=self.COLOR_TEXT_MUTED
        )
        sub_label.pack(anchor="w")

        # Right Side: Status Badge & Master Controls
        controls_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        controls_box.pack(side="right", padx=16, pady=10)

        # Status Pill Badge
        self.status_badge = ctk.CTkLabel(
            controls_box,
            text="● IDLE",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=self.COLOR_TEXT_MUTED,
            fg_color=self.COLOR_INPUT_BG,
            corner_radius=8,
            width=100,
            height=34
        )
        self.status_badge.pack(side="left", padx=10)

        # Start Button
        self.header_start_btn = ctk.CTkButton(
            controls_box,
            text="▶ START [F6]",
            width=130,
            height=36,
            corner_radius=8,
            fg_color=self.COLOR_GREEN,
            hover_color=self.COLOR_GREEN_HOVER,
            text_color="#ffffff",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self.start_automation
        )
        self.header_start_btn.pack(side="left", padx=6)

        # Stop Button
        self.header_stop_btn = ctk.CTkButton(
            controls_box,
            text="⏹ STOP [F7]",
            width=130,
            height=36,
            corner_radius=8,
            fg_color=self.COLOR_RED,
            hover_color=self.COLOR_RED_HOVER,
            text_color="#ffffff",
            state="disabled",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self.stop_automation
        )
        self.header_stop_btn.pack(side="left", padx=6)

    # =========================================================================
    # UI: TABS SETUP
    # =========================================================================
    def build_tabview(self):
        self.tabview = ctk.CTkTabview(
            self,
            fg_color=self.COLOR_CARD,
            segmented_button_selected_color=self.COLOR_CYAN,
            segmented_button_selected_hover_color=self.COLOR_CYAN_HOVER,
            segmented_button_unselected_color=self.COLOR_INPUT_BG,
            text_color=self.COLOR_TEXT_PRIMARY
        )
        self.tabview.pack(fill="both", expand=True, padx=16, pady=(4, 6))

        self.tab_capture = self.tabview.add("1. 🎯 Capture Ingredients")
        self.tab_logic = self.tabview.add("2. ⚡ Build Logic Chain")
        self.tab_console = self.tabview.add("3. 📜 Live Console & Settings")

        self.setup_capture_tab()
        self.setup_logic_tab()
        self.setup_console_tab()

    # =========================================================================
    # TAB 1: CAPTURE INGREDIENTS (DETECTORS)
    # =========================================================================
    def setup_capture_tab(self):
        container = ctk.CTkFrame(self.tab_capture, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=12, pady=12)

        # 3 Cards Layout: Pixel Detector (Left), Image Detector (Middle), Library (Right)
        container.columnconfigure(0, weight=1)
        container.columnconfigure(1, weight=1)
        container.columnconfigure(2, weight=1)
        container.rowconfigure(0, weight=1)

        # --- CARD 1: PIXEL DETECTOR ---
        pixel_card = ctk.CTkFrame(container, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        pixel_card.grid(row=0, column=0, sticky="nsew", padx=6, pady=6)

        ctk.CTkLabel(
            pixel_card, text="🎯 Pixel Detector", font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"), text_color=self.COLOR_CYAN
        ).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            pixel_card, text="Sample an exact pixel and target color", font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=16, pady=(0, 10))

        # Pick Pixel Button
        ctk.CTkButton(
            pixel_card, text="🎯 Pick Pixel [With Loupe]", fg_color=self.COLOR_CYAN, hover_color=self.COLOR_CYAN_HOVER,
            text_color="#000000", font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"), height=36,
            command=lambda: self.start_overlay("pixel")
        ).pack(fill="x", padx=16, pady=(0, 12))

        # X and Y coordinate fields
        coords_frame = ctk.CTkFrame(pixel_card, fg_color="transparent")
        coords_frame.pack(fill="x", padx=16, pady=4)
        coords_frame.columnconfigure(0, weight=1)
        coords_frame.columnconfigure(1, weight=1)

        ctk.CTkLabel(coords_frame, text="X Coord:", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(coords_frame, text="Y Coord:", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).grid(row=0, column=1, sticky="w")

        self.entry_X = ctk.CTkEntry(coords_frame, placeholder_text="e.g. 816", fg_color=self.COLOR_CARD, border_color=self.COLOR_CARD_BORDER)
        self.entry_X.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=2)
        self.entry_Y = ctk.CTkEntry(coords_frame, placeholder_text="e.g. 765", fg_color=self.COLOR_CARD, border_color=self.COLOR_CARD_BORDER)
        self.entry_Y.grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=2)

        # RGB Input
        ctk.CTkLabel(pixel_card, text="Target RGB (R, G, B):", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).pack(anchor="w", padx=16, pady=(8, 2))
        self.entry_RGB = ctk.CTkEntry(pixel_card, placeholder_text="e.g. 75, 176, 223", fg_color=self.COLOR_CARD, border_color=self.COLOR_CARD_BORDER)
        self.entry_RGB.pack(fill="x", padx=16, pady=2)
        self.entry_RGB.bind("<KeyRelease>", lambda e: self.update_color_swatch_from_entry())

        # Live Color Swatch Box
        ctk.CTkLabel(pixel_card, text="Color Swatch Preview:", font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED).pack(anchor="w", padx=16, pady=(10, 2))
        self.pixel_swatch = ctk.CTkLabel(
            pixel_card, text="[No Color Picked]", fg_color="#333333", height=45, corner_radius=8,
            font=ctk.CTkFont(family="Consolas", size=12, weight="bold"), text_color="#ffffff"
        )
        self.pixel_swatch.pack(fill="x", padx=16, pady=4)

        # Tolerance Slider
        self.pixel_tol_label = ctk.CTkLabel(pixel_card, text="Tolerance Diff: 20", font=ctk.CTkFont(family="Segoe UI", size=12))
        self.pixel_tol_label.pack(anchor="w", padx=16, pady=(10, 2))
        self.slider_pixel_tol = ctk.CTkSlider(
            pixel_card, from_=0, to=100, number_of_steps=100, command=self.on_pixel_tol_slider
        )
        self.slider_pixel_tol.set(20)
        self.slider_pixel_tol.pack(fill="x", padx=16, pady=2)

        # --- CARD 2: IMAGE DETECTOR ---
        img_card = ctk.CTkFrame(container, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        img_card.grid(row=0, column=1, sticky="nsew", padx=6, pady=6)

        ctk.CTkLabel(
            img_card, text="📸 Image Detector", font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"), text_color=self.COLOR_PURPLE
        ).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            img_card, text="Crop a screen region or load a template", font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=16, pady=(0, 10))

        # Capture Region Button
        ctk.CTkButton(
            img_card, text="📸 Capture Screen Region", fg_color=self.COLOR_PURPLE, hover_color="#9333ea",
            text_color="#ffffff", font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"), height=36,
            command=lambda: self.start_overlay("image")
        ).pack(fill="x", padx=16, pady=(0, 8))

        # Browse Image Button
        ctk.CTkButton(
            img_card, text="📁 Browse Image File...", fg_color=self.COLOR_CARD, hover_color="#2b3040",
            border_width=1, border_color=self.COLOR_CARD_BORDER, text_color=self.COLOR_TEXT_PRIMARY,
            command=self.browse_image_file
        ).pack(fill="x", padx=16, pady=(0, 10))

        # Image Path Entry
        ctk.CTkLabel(img_card, text="Template File Path:", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).pack(anchor="w", padx=16, pady=(4, 2))
        self.entry_Image = ctk.CTkEntry(img_card, placeholder_text="images/template.png", fg_color=self.COLOR_CARD, border_color=self.COLOR_CARD_BORDER)
        self.entry_Image.pack(fill="x", padx=16, pady=2)
        self.entry_Image.bind("<KeyRelease>", lambda e: self.update_image_preview(self.entry_Image.get()))

        # Template Preview Thumbnail
        ctk.CTkLabel(img_card, text="Template Preview:", font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED).pack(anchor="w", padx=16, pady=(8, 2))
        self.img_preview_box = ctk.CTkLabel(
            img_card, text="[No Template Loaded]", fg_color=self.COLOR_CARD, height=80, corner_radius=8,
            font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED
        )
        self.img_preview_box.pack(fill="x", padx=16, pady=4)

        # Confidence Threshold Slider
        self.img_conf_label = ctk.CTkLabel(img_card, text="Match Confidence: 80%", font=ctk.CTkFont(family="Segoe UI", size=12))
        self.img_conf_label.pack(anchor="w", padx=16, pady=(8, 2))
        self.slider_img_conf = ctk.CTkSlider(
            img_card, from_=50, to=99, number_of_steps=49, command=self.on_img_conf_slider
        )
        self.slider_img_conf.set(80)
        self.slider_img_conf.pack(fill="x", padx=16, pady=2)

        # --- CARD 3: SAVE & LIBRARY ---
        lib_card = ctk.CTkFrame(container, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        lib_card.grid(row=0, column=2, sticky="nsew", padx=6, pady=6)

        ctk.CTkLabel(
            lib_card, text="💾 Detector Library", font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"), text_color=self.COLOR_GREEN
        ).pack(anchor="w", padx=16, pady=(14, 4))

        # Save Name Entry
        ctk.CTkLabel(lib_card, text="Detector Name:", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).pack(anchor="w", padx=16, pady=(6, 2))
        self.entry_Name = ctk.CTkEntry(lib_card, placeholder_text="e.g. start_btn", fg_color=self.COLOR_CARD, border_color=self.COLOR_CARD_BORDER)
        self.entry_Name.pack(fill="x", padx=16, pady=2)

        # Save Button
        self.save_btn = ctk.CTkButton(
            lib_card, text="💾 Save Detector Profile (.json)", fg_color=self.COLOR_GREEN, hover_color=self.COLOR_GREEN_HOVER,
            text_color="#ffffff", font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"), height=36,
            command=self.save_new_profile
        )
        self.save_btn.pack(fill="x", padx=16, pady=(10, 4))

        self.save_status = ctk.CTkLabel(lib_card, text="", font=ctk.CTkFont(family="Segoe UI", size=11))
        self.save_status.pack(padx=16, pady=(0, 6))

        # Existing Profiles List
        header_lib = ctk.CTkFrame(lib_card, fg_color="transparent")
        header_lib.pack(fill="x", padx=16, pady=(6, 2))
        ctk.CTkLabel(header_lib, text="Saved Detectors:", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).pack(side="left")
        ctk.CTkButton(header_lib, text="↻ Refresh", width=70, height=24, fg_color=self.COLOR_CARD, command=self.refresh_profiles).pack(side="right")

        self.library_scroll = ctk.CTkScrollableFrame(lib_card, fg_color=self.COLOR_CARD, corner_radius=8)
        self.library_scroll.pack(fill="both", expand=True, padx=16, pady=(4, 14))

    def on_pixel_tol_slider(self, value):
        self.pixel_tol_label.configure(text=f"Tolerance Diff: {int(value)}")

    def on_img_conf_slider(self, value):
        self.img_conf_label.configure(text=f"Match Confidence: {int(value)}%")

    def browse_image_file(self):
        from tkinter import filedialog
        filename = filedialog.askopenfilename(
            title="Select Template Image",
            filetypes=[("Image files", "*.png;*.jpg;*.jpeg;*.bmp;*.tiff")]
        )
        if filename:
            self.entry_Image.delete(0, "end")
            self.entry_Image.insert(0, filename)
            self.update_image_preview(filename)
            # Clear pixel inputs
            self.entry_X.delete(0, "end")
            self.entry_Y.delete(0, "end")
            self.entry_RGB.delete(0, "end")
            self.pixel_swatch.configure(text="[Image Mode Active]", fg_color="#222222")

    def update_color_swatch_from_entry(self):
        rgb_str = self.entry_RGB.get()
        rgb = parse_rgb(rgb_str, default=None)
        if rgb:
            r, g, b = rgb
            hex_color = f"#{r:02x}{g:02x}{b:02x}"
            brightness = (r * 299 + g * 587 + b * 114) / 1000
            text_color = "#000000" if brightness > 128 else "#ffffff"
            self.pixel_swatch.configure(text=f"{hex_color.upper()}\nRGB({r},{g},{b})", fg_color=hex_color, text_color=text_color)
        else:
            self.pixel_swatch.configure(text="[Invalid RGB]", fg_color="#333333", text_color="#ffffff")

    def update_image_preview(self, path):
        if not path or not os.path.exists(path):
            self.img_preview_box.configure(image=None, text="[No Template Loaded]")
            return
        try:
            pil_img = Image.open(path)
            orig_w, orig_h = pil_img.size
            # Max dimensions 200x80
            thumb = pil_img.copy()
            thumb.thumbnail((200, 75), Image.Resampling.LANCZOS)
            ctk_img = ctk.CTkImage(light_image=thumb, dark_image=thumb, size=thumb.size)
            self.img_preview_box.configure(image=ctk_img, text=f"{orig_w}x{orig_h} px", compound="top")
        except Exception as e:
            self.img_preview_box.configure(image=None, text=f"[Preview Error]")

    # =========================================================================
    # TAB 2: LOGIC CHAIN & WORKFLOW BUILDER
    # =========================================================================
    def setup_logic_tab(self):
        container = ctk.CTkFrame(self.tab_logic, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=8, pady=8)

        # Top Action Toolbar for Workflow
        toolbar = ctk.CTkFrame(container, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        toolbar.pack(fill="x", padx=4, pady=(0, 8))

        ctk.CTkLabel(toolbar, text="Detector:", font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold")).pack(side="left", padx=(12, 6), pady=8)
        self.profile_dropdown = ctk.CTkOptionMenu(toolbar, values=["No Profiles"], width=180, fg_color=self.COLOR_CARD)
        self.profile_dropdown.pack(side="left", padx=4, pady=8)

        ctk.CTkButton(
            toolbar, text="+ Add to Chain", fg_color=self.COLOR_GREEN, hover_color=self.COLOR_GREEN_HOVER,
            width=120, height=32, font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.add_rule_to_list
        ).pack(side="left", padx=6, pady=8)

        # Right side toolbar buttons
        ctk.CTkButton(
            toolbar, text="🗑 Clear Chain", fg_color=self.COLOR_CARD, hover_color=self.COLOR_RED,
            width=100, height=32, text_color=self.COLOR_TEXT_PRIMARY, command=self.clear_workflow
        ).pack(side="right", padx=10, pady=8)

        ctk.CTkButton(
            toolbar, text="💾 Save Workflow", fg_color=self.COLOR_CARD, hover_color="#2b3040",
            width=110, height=32, text_color=self.COLOR_TEXT_PRIMARY, command=self.save_workflow_dialog
        ).pack(side="right", padx=4, pady=8)

        ctk.CTkButton(
            toolbar, text="📁 Load Workflow", fg_color=self.COLOR_CARD, hover_color="#2b3040",
            width=110, height=32, text_color=self.COLOR_TEXT_PRIMARY, command=self.load_workflow_dialog
        ).pack(side="right", padx=4, pady=8)

        # Two-Column Workspace: Left = Rules Chain, Right = Selected Rule Action Sequence
        cols_frame = ctk.CTkFrame(container, fg_color="transparent")
        cols_frame.pack(fill="both", expand=True, padx=0, pady=0)
        cols_frame.columnconfigure(0, weight=4)  # Left column
        cols_frame.columnconfigure(1, weight=6)  # Right column
        cols_frame.rowconfigure(0, weight=1)

        # --- LEFT COLUMN: RULE SEQUENCE ---
        left_col = ctk.CTkFrame(cols_frame, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(4, 6), pady=4)

        left_header = ctk.CTkFrame(left_col, fg_color="transparent")
        left_header.pack(fill="x", padx=12, pady=(12, 6))

        self.rules_header_lbl = ctk.CTkLabel(
            left_header, text="Logic Rules (0):", font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"), text_color=self.COLOR_CYAN
        )
        self.rules_header_lbl.pack(side="left")

        ctk.CTkLabel(
            left_header, text="Evaluated Top to Bottom", font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED
        ).pack(side="right")

        self.rule_scroll = ctk.CTkScrollableFrame(left_col, fg_color=self.COLOR_CARD, corner_radius=8)
        self.rule_scroll.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # --- RIGHT COLUMN: SELECTED RULE ACTIONS ---
        right_col = ctk.CTkFrame(cols_frame, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        right_col.grid(row=0, column=1, sticky="nsew", padx=(6, 4), pady=4)

        # Editor Header
        self.editor_header = ctk.CTkFrame(right_col, fg_color="transparent")
        self.editor_header.pack(fill="x", padx=14, pady=(12, 6))

        self.editor_label = ctk.CTkLabel(
            self.editor_header, text="Select a Rule on the Left to Edit Actions",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"), text_color=self.COLOR_TEXT_MUTED
        )
        self.editor_label.pack(side="left")

        # Cooldown Settings for Selected Rule
        self.rule_config_frame = ctk.CTkFrame(right_col, fg_color=self.COLOR_CARD, corner_radius=8)
        self.rule_config_frame.pack(fill="x", padx=14, pady=4)

        ctk.CTkLabel(self.rule_config_frame, text="Trigger Cooldown (sec):", font=ctk.CTkFont(family="Segoe UI", size=12)).pack(side="left", padx=(10, 4), pady=6)
        self.entry_rule_cooldown = ctk.CTkEntry(self.rule_config_frame, width=70, fg_color=self.COLOR_INPUT_BG)
        self.entry_rule_cooldown.insert(0, "1.0")
        self.entry_rule_cooldown.pack(side="left", padx=4, pady=6)
        self.entry_rule_cooldown.bind("<FocusOut>", lambda e: self.update_selected_rule_cooldown())

        ctk.CTkLabel(
            self.rule_config_frame, text="(Min delay before re-triggering this rule)",
            font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED
        ).pack(side="left", padx=(6, 10), pady=6)

        # Action Builder Controls Strip
        action_builder = ctk.CTkFrame(right_col, fg_color=self.COLOR_CARD, corner_radius=8, border_width=1, border_color=self.COLOR_CARD_BORDER)
        action_builder.pack(fill="x", padx=14, pady=(8, 8))

        self.action_types_list = [
            "Left Click Found Spot",
            "Right Click Found Spot",
            "Double Click Found Spot",
            "Left Click Custom (X,Y)",
            "Right Click Custom (X,Y)",
            "Move Mouse (X,Y)",
            "Press Key",
            "Hotkey Combo",
            "Type Text",
            "Wait (ms)",
            "Mouse Scroll"
        ]

        ctk.CTkLabel(action_builder, text="Action:", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold")).pack(side="left", padx=(10, 4), pady=10)
        self.action_type_menu = ctk.CTkOptionMenu(
            action_builder, values=self.action_types_list, width=175, command=self.on_action_type_change
        )
        self.action_type_menu.pack(side="left", padx=4, pady=10)

        self.action_value_entry = ctk.CTkEntry(action_builder, placeholder_text="Offset: 0,0 (Optional)", width=170, fg_color=self.COLOR_INPUT_BG)
        self.action_value_entry.pack(side="left", fill="x", expand=True, padx=6, pady=10)

        ctk.CTkButton(
            action_builder, text="+ Add Action", width=95, height=32, fg_color=self.COLOR_CYAN, hover_color=self.COLOR_CYAN_HOVER,
            text_color="#000000", font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.add_action_to_rule
        ).pack(side="right", padx=10, pady=10)

        # Action List Frame
        self.action_scroll = ctk.CTkScrollableFrame(right_col, fg_color=self.COLOR_CARD, corner_radius=8)
        self.action_scroll.pack(fill="both", expand=True, padx=14, pady=(0, 12))

    def on_action_type_change(self, choice):
        """Update placeholder text based on chosen action type."""
        placeholders = {
            "Left Click Found Spot": "Offset: 0,0 (Optional)",
            "Right Click Found Spot": "Offset: 0,0 (Optional)",
            "Double Click Found Spot": "Offset: 0,0 (Optional)",
            "Left Click Custom (X,Y)": "Coordinates: e.g. 500, 300",
            "Right Click Custom (X,Y)": "Coordinates: e.g. 500, 300",
            "Move Mouse (X,Y)": "Coordinates: e.g. 500, 300",
            "Press Key": "Key: e.g. enter, space, f1, e",
            "Hotkey Combo": "Combo: e.g. ctrl+c, alt+tab",
            "Type Text": "Text string to write...",
            "Wait (ms)": "Milliseconds: e.g. 250",
            "Mouse Scroll": "Clicks: e.g. 5 (up) or -5 (down)"
        }
        self.action_value_entry.configure(placeholder_text=placeholders.get(choice, "Value"))

    # =========================================================================
    # TAB 3: LIVE ACTIVITY CONSOLE & ENGINE SETTINGS
    # =========================================================================
    def setup_console_tab(self):
        container = ctk.CTkFrame(self.tab_console, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=12, pady=12)

        # Top: Engine Settings Card
        settings_card = ctk.CTkFrame(container, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        settings_card.pack(fill="x", padx=4, pady=(0, 10))

        ctk.CTkLabel(
            settings_card, text="⚙️ Engine Parameters & Hotkeys", font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"), text_color=self.COLOR_CYAN
        ).pack(anchor="w", padx=16, pady=(10, 4))

        controls_row = ctk.CTkFrame(settings_card, fg_color="transparent")
        controls_row.pack(fill="x", padx=16, pady=(0, 12))

        # Scan Interval
        ctk.CTkLabel(controls_row, text="Scan Interval (ms):", font=ctk.CTkFont(family="Segoe UI", size=12)).pack(side="left", padx=(0, 4))
        self.scan_slider_lbl = ctk.CTkLabel(controls_row, text="100 ms", font=ctk.CTkFont(family="Consolas", size=12, weight="bold"), width=55)
        self.scan_slider_lbl.pack(side="left", padx=(0, 6))

        self.scan_slider = ctk.CTkSlider(
            controls_row, from_=20, to=500, number_of_steps=48, width=150,
            command=self.on_scan_slider_change
        )
        self.scan_slider.set(100)
        self.scan_slider.pack(side="left", padx=(0, 20))

        # Monitor Selector
        ctk.CTkLabel(controls_row, text="Screen Scope:", font=ctk.CTkFont(family="Segoe UI", size=12)).pack(side="left", padx=(0, 4))
        with mss.mss() as sct:
            mon_options = ["All Monitors (Virtual Desktop)"]
            for idx in range(1, len(sct.monitors)):
                m = sct.monitors[idx]
                mon_options.append(f"Monitor {idx} ({m['width']}x{m['height']})")

        self.monitor_menu = ctk.CTkOptionMenu(controls_row, values=mon_options, width=190, command=self.on_monitor_change)
        self.monitor_menu.pack(side="left", padx=(0, 20))

        # Hotkeys status indicator
        hotkey_str = "[F6] Start/Stop  |  [F7] Emergency Abort"
        ctk.CTkLabel(
            controls_row, text=f"Global Hotkeys: {hotkey_str}",
            font=ctk.CTkFont(family="Consolas", size=11), text_color=self.COLOR_TEXT_MUTED
        ).pack(side="right")

        # Bottom: Live Console Output Card
        console_card = ctk.CTkFrame(container, fg_color=self.COLOR_INPUT_BG, corner_radius=10, border_width=1, border_color=self.COLOR_CARD_BORDER)
        console_card.pack(fill="both", expand=True, padx=4, pady=0)

        con_header = ctk.CTkFrame(console_card, fg_color="transparent")
        con_header.pack(fill="x", padx=16, pady=(10, 4))

        ctk.CTkLabel(con_header, text="📜 Live Activity & Trigger Log", font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold")).pack(side="left")

        ctk.CTkButton(
            con_header, text="Clear Console", width=90, height=26, fg_color=self.COLOR_CARD,
            hover_color=self.COLOR_RED, command=self.clear_console
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            con_header, text="Export Log...", width=90, height=26, fg_color=self.COLOR_CARD,
            hover_color="#2b3040", command=self.export_console_log
        ).pack(side="right", padx=6)

        # Log Text Box
        self.log_textbox = ctk.CTkTextbox(
            console_card, fg_color=self.COLOR_CARD, font=ctk.CTkFont(family="Consolas", size=12),
            wrap="word", activate_scrollbars=True
        )
        self.log_textbox.pack(fill="both", expand=True, padx=16, pady=(4, 14))

    def on_scan_slider_change(self, val):
        self.scan_interval_ms = int(val)
        self.scan_slider_lbl.configure(text=f"{self.scan_interval_ms} ms")

    def on_monitor_change(self, val):
        if "All Monitors" in val:
            self.target_monitor_index = 0
        else:
            try:
                # e.g. "Monitor 1 (1920x1080)" -> 1
                self.target_monitor_index = int(val.split(" ")[1])
            except Exception:
                self.target_monitor_index = 0
        self.log_message(f"Screen scope changed to: {val}", "SYSTEM")

    def clear_console(self):
        self.log_textbox.delete("1.0", "end")

    def export_console_log(self):
        from tkinter import filedialog
        fn = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text files", "*.txt")])
        if fn:
            try:
                with open(fn, "w", encoding="utf-8") as f:
                    f.write(self.log_textbox.get("1.0", "end"))
                self.log_message(f"Console log exported to {fn}", "SYSTEM")
            except Exception as e:
                self.log_message(f"Failed to export log: {e}", "ERROR")

    # =========================================================================
    # UI: STATUS BAR (BOTTOM)
    # =========================================================================
    def build_status_bar(self):
        status_bar = ctk.CTkFrame(self, fg_color=self.COLOR_CARD, height=28, corner_radius=0)
        status_bar.pack(fill="x", side="bottom", padx=0, pady=0)

        self.status_left = ctk.CTkLabel(
            status_bar, text="Status: IDLE | Rules: 0 active",
            font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED
        )
        self.status_left.pack(side="left", padx=16)

        self.status_center = ctk.CTkLabel(
            status_bar, text="Last Trigger: None",
            font=ctk.CTkFont(family="Segoe UI", size=11), text_color=self.COLOR_TEXT_MUTED
        )
        self.status_center.pack(side="left", expand=True)

        self.status_right = ctk.CTkLabel(
            status_bar, text="Hotkeys: [F6] Run/Stop  [F7] Emergency Abort",
            font=ctk.CTkFont(family="Consolas", size=11), text_color=self.COLOR_CYAN
        )
        self.status_right.pack(side="right", padx=16)

    # =========================================================================
    # LOGGING DISPATCHER (THREAD-SAFE)
    # =========================================================================
    def log_message(self, message, category="INFO"):
        """Thread-safe log message dispatcher with timestamp and color tag."""
        timestamp = time.strftime("%H:%M:%S")
        line = f"[{timestamp}] [{category}] {message}\n"
        try:
            self.after(0, lambda: self._append_log_line(line, category))
        except Exception:
            pass

    def _append_log_line(self, line, category):
        self.log_textbox.insert("end", line)
        self.log_textbox.see("end")

        # Keep buffer bounded to 1000 lines
        lines_count = int(self.log_textbox.index("end-1c").split(".")[0])
        if lines_count > 1000:
            self.log_textbox.delete("1.0", "200.0")

    # =========================================================================
    # DETECTOR PROFILE MANAGEMENT (TAB 1)
    # =========================================================================
    def refresh_profiles(self):
        """Scans for detector JSON files in the workspace (excluding workflows)."""
        files = glob.glob("*.json")
        detector_files = []
        for f in files:
            if "workflow" in f.lower():
                continue
            try:
                with open(f, "r", encoding="utf-8") as jf:
                    data = json.load(jf)
                    if isinstance(data, dict) and "type" in data:
                        detector_files.append(f)
            except Exception:
                pass

        # Update Tab 2 dropdown
        if detector_files:
            self.profile_dropdown.configure(values=detector_files)
            self.profile_dropdown.set(detector_files[0])
        else:
            self.profile_dropdown.configure(values=["No Profiles"])
            self.profile_dropdown.set("No Profiles")

        # Render Tab 1 library list
        for widget in self.library_scroll.winfo_children():
            widget.destroy()

        if not detector_files:
            ctk.CTkLabel(self.library_scroll, text="No detector profiles found.\nCapture a pixel or image to save one.", text_color=self.COLOR_TEXT_MUTED).pack(pady=20)
            return

        for fname in detector_files:
            self.build_library_row(fname)

    def build_library_row(self, filename):
        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return

        row = ctk.CTkFrame(self.library_scroll, fg_color=self.COLOR_INPUT_BG, corner_radius=6)
        row.pack(fill="x", pady=2, padx=2)

        dtype = data.get("type", "pixel")
        badge_text = "PXL" if dtype == "pixel" else "IMG"
        badge_color = self.COLOR_CYAN if dtype == "pixel" else self.COLOR_PURPLE

        ctk.CTkLabel(
            row, text=badge_text, font=ctk.CTkFont(family="Consolas", size=10, weight="bold"),
            fg_color=badge_color, text_color="#000000", corner_radius=4, width=32, height=18
        ).pack(side="left", padx=(6, 6), pady=4)

        base_name = filename[:-5] if filename.endswith(".json") else filename
        ctk.CTkLabel(
            row, text=base_name, font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            anchor="w"
        ).pack(side="left", padx=2)

        # Quick Actions on right
        ctk.CTkButton(
            row, text="✕", width=24, height=22, fg_color=self.COLOR_CARD, hover_color=self.COLOR_RED,
            font=ctk.CTkFont(family="Segoe UI", size=11), command=lambda fn=filename: self.delete_detector_file(fn)
        ).pack(side="right", padx=(2, 6))

        ctk.CTkButton(
            row, text="+ Chain", width=55, height=22, fg_color=self.COLOR_CARD, hover_color=self.COLOR_GREEN,
            font=ctk.CTkFont(family="Segoe UI", size=11), command=lambda fn=filename: self.add_profile_by_name(fn)
        ).pack(side="right", padx=2)

        ctk.CTkButton(
            row, text="Load", width=42, height=22, fg_color=self.COLOR_CARD, hover_color="#2b3040",
            font=ctk.CTkFont(family="Segoe UI", size=11), command=lambda fn=filename: self.load_detector_into_form(fn)
        ).pack(side="right", padx=2)

    def load_detector_into_form(self, filename):
        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f)
            base_name = filename[:-5] if filename.endswith(".json") else filename
            self.entry_Name.delete(0, "end")
            self.entry_Name.insert(0, base_name)

            if data.get("type") == "image":
                path = data.get("image_path", "")
                self.entry_Image.delete(0, "end")
                self.entry_Image.insert(0, path)
                self.update_image_preview(path)
                conf = data.get("confidence", 0.8)
                self.slider_img_conf.set(int(conf * 100))
                self.on_img_conf_slider(int(conf * 100))
                self.entry_X.delete(0, "end")
                self.entry_Y.delete(0, "end")
                self.entry_RGB.delete(0, "end")
                self.pixel_swatch.configure(text="[Image Mode Active]", fg_color="#222222")
            else:
                x = data.get("x", "")
                y = data.get("y", "")
                rgb = data.get("rgb", "")
                self.entry_X.delete(0, "end"); self.entry_X.insert(0, str(x))
                self.entry_Y.delete(0, "end"); self.entry_Y.insert(0, str(y))
                self.entry_RGB.delete(0, "end"); self.entry_RGB.insert(0, str(rgb))
                self.update_color_swatch_from_entry()
                tol = data.get("tolerance", 20)
                self.slider_pixel_tol.set(int(tol))
                self.on_pixel_tol_slider(int(tol))
                self.entry_Image.delete(0, "end")
                self.update_image_preview("")

            self.save_status.configure(text=f"Loaded {filename}", text_color=self.COLOR_CYAN)
        except Exception as e:
            self.save_status.configure(text=f"Load error: {e}", text_color=self.COLOR_RED)

    def delete_detector_file(self, filename):
        if os.path.exists(filename):
            try:
                os.remove(filename)
                self.refresh_profiles()
                self.log_message(f"Deleted detector profile: {filename}", "SYSTEM")
            except Exception as e:
                self.log_message(f"Error deleting file {filename}: {e}", "ERROR")

    def save_new_profile(self):
        raw_name = self.entry_Name.get().strip()
        if not raw_name:
            self.save_status.configure(text="Please enter a detector name!", text_color=self.COLOR_RED)
            return

        clean_name = raw_name[:-5] if raw_name.endswith(".json") else raw_name
        image_path = self.entry_Image.get().strip()

        if image_path:
            if not os.path.exists(image_path):
                self.save_status.configure(text="Template image file does not exist!", text_color=self.COLOR_RED)
                return
            conf = self.slider_img_conf.get() / 100.0
            data = {
                "type": "image",
                "name": clean_name,
                "image_path": image_path,
                "confidence": conf,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S")
            }
        else:
            x_str = self.entry_X.get().strip()
            y_str = self.entry_Y.get().strip()
            rgb_str = self.entry_RGB.get().strip()
            if not x_str or not y_str or not rgb_str:
                self.save_status.configure(text="Missing X, Y or RGB values!", text_color=self.COLOR_RED)
                return
            try:
                int(x_str); int(y_str)
            except ValueError:
                self.save_status.configure(text="X and Y must be valid integers!", text_color=self.COLOR_RED)
                return
            tol = int(self.slider_pixel_tol.get())
            data = {
                "type": "pixel",
                "name": clean_name,
                "x": str(x_str),
                "y": str(y_str),
                "rgb": rgb_str,
                "tolerance": tol,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S")
            }

        filename = f"{clean_name}.json"
        try:
            with open(filename, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            self.save_status.configure(text=f"Saved {filename}!", text_color=self.COLOR_GREEN)
            self.refresh_profiles()
            self.log_message(f"Saved detector: {filename}", "SYSTEM")
        except Exception as e:
            self.save_status.configure(text=f"Save failed: {e}", text_color=self.COLOR_RED)

    # =========================================================================
    # FULLSCREEN CAPTURE OVERLAYS (PIXEL PICKER & REGION CAPTURE)
    # =========================================================================
    def start_overlay(self, mode):
        self.capture_mode = mode
        self.withdraw()
        # Allow 250ms for the window to disappear from screen buffer
        self.after(250, self.launch_overlay)

    def launch_overlay(self):
        try:
            with mss.mss() as sct:
                # Capture all monitors combined (Virtual Desktop)
                virt = sct.monitors[0]
                shot = sct.grab(virt)
                self.overlay_offset_x = virt["left"]
                self.overlay_offset_y = virt["top"]
                self.screenshot_img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

            self.overlay = ctk.CTkToplevel()
            self.overlay.overrideredirect(True)
            self.overlay.geometry(f"{shot.width}x{shot.height}+{self.overlay_offset_x}+{self.overlay_offset_y}")
            self.overlay.attributes("-topmost", True)

            self.tk_image = ImageTk.PhotoImage(self.screenshot_img)
            self.canvas = ctk.CTkCanvas(
                self.overlay, width=shot.width, height=shot.height,
                cursor="crosshair", highlightthickness=0, bg="black"
            )
            self.canvas.pack(fill="both", expand=True)
            self.canvas.create_image(0, 0, image=self.tk_image, anchor="nw")

            # Instruction Header Bar on Canvas
            inst_text = (
                "🎯 PIXEL PICKER: Hover to inspect with 8x Loupe | Left Click to select | ESC or Right Click to cancel"
                if self.capture_mode == "pixel" else
                "📸 REGION CAPTURE: Click & Drag to select template box | ESC or Right Click to cancel"
            )
            self.canvas.create_rectangle(0, 0, shot.width, 36, fill="#11151e", outline="")
            self.canvas.create_text(
                shot.width // 2, 18, text=inst_text, fill=self.COLOR_CYAN,
                font=("Segoe UI", 12, "bold")
            )

            # Common Escape & Cancel Binds
            self.overlay.lift()
            self.overlay.focus_force()
            self.canvas.focus_set()
            self.overlay.bind_all("<Escape>", lambda e: self.close_overlay_safely())
            self.canvas.bind("<Button-3>", lambda e: self.close_overlay_safely())

            if self.capture_mode == "pixel":
                # Loupe Magnifier items on canvas
                self.loupe_box_id = self.canvas.create_rectangle(0, 0, 0, 0, outline=self.COLOR_CYAN, width=2, fill="#111111")
                self.loupe_img_id = self.canvas.create_image(0, 0, anchor="nw")
                self.loupe_cross_h = self.canvas.create_line(0, 0, 0, 0, fill="#ff0044", width=1)
                self.loupe_cross_v = self.canvas.create_line(0, 0, 0, 0, fill="#ff0044", width=1)
                self.loupe_text_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#11151e", outline=self.COLOR_CYAN)
                self.loupe_text_id = self.canvas.create_text(0, 0, text="", fill="#ffffff", font=("Consolas", 10, "bold"), anchor="nw")

                self.canvas.bind("<Motion>", self.on_pixel_motion)
                self.canvas.bind("<Button-1>", self.on_pixel_click)

            else:
                self.start_x = 0
                self.start_y = 0
                self.rect_id = None
                self.rect_dim_bg = None
                self.rect_dim_id = None

                self.canvas.bind("<ButtonPress-1>", self.on_drag_start)
                self.canvas.bind("<B1-Motion>", self.on_drag_motion)
                self.canvas.bind("<ButtonRelease-1>", self.on_drag_release)

        except Exception as e:
            traceback.print_exc()
            self.close_overlay_safely()

    def close_overlay_safely(self):
        if hasattr(self, "overlay") and self.overlay:
            try:
                self.overlay.destroy()
            except Exception:
                pass
            self.overlay = None
        self.deiconify()
        self.focus_force()

    def on_pixel_motion(self, event):
        x, y = event.x, event.y
        img_w, img_h = self.screenshot_img.size

        # Clamp crop bounds
        crop_r = 7  # 15x15 patch
        x1 = max(0, x - crop_r)
        y1 = max(0, y - crop_r)
        x2 = min(img_w, x + crop_r + 1)
        y2 = min(img_h, y + crop_r + 1)

        try:
            patch = self.screenshot_img.crop((x1, y1, x2, y2))
            # 8x zoom to 120x120
            zoom = patch.resize((120, 120), Image.Resampling.NEAREST)
            self.loupe_photo = ImageTk.PhotoImage(zoom)

            # Determine placement of loupe (avoid cursor overlap and screen edges)
            loupe_x = x + 25 if x + 180 < img_w else x - 155
            loupe_y = y + 25 if y + 180 < img_h else y - 155

            # Position zoom image and border
            self.canvas.coords(self.loupe_box_id, loupe_x - 2, loupe_y - 2, loupe_x + 122, loupe_y + 122)
            self.canvas.coords(self.loupe_img_id, loupe_x, loupe_y)
            self.canvas.itemconfigure(self.loupe_img_id, image=self.loupe_photo)

            # Reticle in center of zoom box (60, 60)
            cx, cy = loupe_x + 60, loupe_y + 60
            self.canvas.coords(self.loupe_cross_h, cx - 12, cy, cx + 12, cy)
            self.canvas.coords(self.loupe_cross_v, cx, cy - 12, cx, cy + 12)

            # Read color at center
            rgb = self.screenshot_img.getpixel((x, y))[:3]
            hex_str = f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"
            info_str = f"X: {self.overlay_offset_x + x}, Y: {self.overlay_offset_y + y}\nRGB: {rgb[0]},{rgb[1]},{rgb[2]} [{hex_str}]"

            # Text badge below loupe
            text_y = loupe_y + 124
            self.canvas.coords(self.loupe_text_bg, loupe_x - 2, text_y, loupe_x + 122, text_y + 34)
            self.canvas.coords(self.loupe_text_id, loupe_x + 2, text_y + 2)
            self.canvas.itemconfigure(self.loupe_text_id, text=info_str)

        except Exception:
            pass

    def on_pixel_click(self, event):
        real_x = self.overlay_offset_x + event.x
        real_y = self.overlay_offset_y + event.y
        rgb = self.screenshot_img.getpixel((event.x, event.y))[:3]

        self.close_overlay_safely()

        # Update Form inputs
        self.entry_X.delete(0, "end"); self.entry_X.insert(0, str(real_x))
        self.entry_Y.delete(0, "end"); self.entry_Y.insert(0, str(real_y))
        self.entry_RGB.delete(0, "end"); self.entry_RGB.insert(0, f"{rgb[0]}, {rgb[1]}, {rgb[2]}")
        self.entry_Image.delete(0, "end")
        self.update_image_preview("")

        if not self.entry_Name.get().strip():
            self.entry_Name.insert(0, f"pixel_{real_x}_{real_y}")

        self.update_color_swatch_from_entry()
        self.save_status.configure(
            text=f"Sampled pixel at ({real_x}, {real_y}) RGB: {rgb}",
            text_color=self.COLOR_CYAN
        )

    def on_drag_start(self, event):
        self.start_x, self.start_y = event.x, event.y
        if hasattr(self, "rect_id") and self.rect_id:
            try: self.canvas.delete(self.rect_id)
            except Exception: pass
        if hasattr(self, "rect_dim_bg") and self.rect_dim_bg:
            try: self.canvas.delete(self.rect_dim_bg)
            except Exception: pass
        if hasattr(self, "rect_dim_id") and self.rect_dim_id:
            try: self.canvas.delete(self.rect_dim_id)
            except Exception: pass

        self.rect_id = self.canvas.create_rectangle(
            self.start_x, self.start_y, self.start_x, self.start_y,
            outline=self.COLOR_CYAN, width=2
        )
        self.rect_dim_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill="#11151e", outline=self.COLOR_CYAN)
        self.rect_dim_id = self.canvas.create_text(0, 0, text="", fill="#ffffff", font=("Consolas", 10, "bold"), anchor="nw")

    def on_drag_motion(self, event):
        if not self.rect_id:
            return
        x1, y1 = min(self.start_x, event.x), min(self.start_y, event.y)
        x2, y2 = max(self.start_x, event.x), max(self.start_y, event.y)
        self.canvas.coords(self.rect_id, x1, y1, x2, y2)

        w = x2 - x1
        h = y2 - y1
        dim_text = f" {w} x {h} px "
        self.canvas.coords(self.rect_dim_bg, x1, max(36, y1 - 22), x1 + len(dim_text) * 8, max(58, y1))
        self.canvas.coords(self.rect_dim_id, x1 + 2, max(38, y1 - 20))
        self.canvas.itemconfigure(self.rect_dim_id, text=dim_text)

    def on_drag_release(self, event):
        x1, y1 = min(self.start_x, event.x), min(self.start_y, event.y)
        x2, y2 = max(self.start_x, event.x), max(self.start_y, event.y)

        self.close_overlay_safely()

        img_w, img_h = self.screenshot_img.size
        x1, y1 = max(0, min(x1, img_w)), max(0, min(y1, img_h))
        x2, y2 = max(0, min(x2, img_w)), max(0, min(y2, img_h))

        if (x2 - x1) >= 4 and (y2 - y1) >= 4:
            crop = self.screenshot_img.crop((x1, y1, x2, y2))
            if not os.path.exists("images"):
                os.makedirs("images")
            filename = f"images/cap_{int(time.time())}.png"
            crop.save(filename)

            self.entry_Image.delete(0, "end")
            self.entry_Image.insert(0, filename)
            self.update_image_preview(filename)

            # Clear pixel fields
            self.entry_X.delete(0, "end")
            self.entry_Y.delete(0, "end")
            self.entry_RGB.delete(0, "end")
            self.pixel_swatch.configure(text="[Image Mode Active]", fg_color="#222222")

            if not self.entry_Name.get().strip():
                self.entry_Name.insert(0, f"img_{int(time.time()) % 10000}")

            self.save_status.configure(
                text=f"Captured {x2 - x1}x{y2 - y1} template to {filename}",
                text_color=self.COLOR_PURPLE
            )

    # =========================================================================
    # RULE CHAIN & WORKFLOW MANAGEMENT (TAB 2)
    # =========================================================================
    def add_profile_by_name(self, filename):
        """Add a detector file directly to active logic chain."""
        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f)
            new_rule = {
                "id": str(uuid.uuid4())[:8],
                "name": filename,
                "enabled": True,
                "data": data,
                "cooldown": 1.0,
                "actions": []
            }
            self.active_rules.append(new_rule)
            self.render_rule_list()
            self.select_rule(len(self.active_rules) - 1)
            self.autosave_current_workflow()
            self.tabview.set("2. ⚡ Build Logic Chain")
            self.log_message(f"Added rule '{filename}' to logic chain.", "SYSTEM")
        except Exception as e:
            self.log_message(f"Error loading rule {filename}: {e}", "ERROR")

    def add_rule_to_list(self):
        filename = self.profile_dropdown.get()
        if filename == "No Profiles" or not filename:
            return
        self.add_profile_by_name(filename)

    def render_rule_list(self):
        for widget in self.rule_scroll.winfo_children():
            widget.destroy()

        self.rules_header_lbl.configure(text=f"Logic Rules ({len(self.active_rules)}):")
        self.status_left.configure(text=f"Status: {'RUNNING' if self.running else 'IDLE'} | Rules: {len(self.active_rules)} active")

        if not self.active_rules:
            ctk.CTkLabel(
                self.rule_scroll, text="No rules in logic chain.\nChoose a detector above and click '+ Add to Chain'.",
                text_color=self.COLOR_TEXT_MUTED
            ).pack(pady=20)
            self.editor_label.configure(text="Select a Rule on the Left to Edit Actions", text_color=self.COLOR_TEXT_MUTED)
            return

        self.rule_badge_labels.clear()

        for index, rule in enumerate(self.active_rules):
            is_selected = (self.selected_rule_index == index)
            card_border = self.COLOR_CYAN if is_selected else self.COLOR_CARD_BORDER

            row = ctk.CTkFrame(
                self.rule_scroll, fg_color=self.COLOR_INPUT_BG, corner_radius=8,
                border_width=1, border_color=card_border
            )
            row.pack(fill="x", pady=3, padx=2)

            # Left controls: Checkbox & Type Badge
            dtype = rule["data"].get("type", "pixel")
            badge_text = "PXL" if dtype == "pixel" else "IMG"
            badge_color = self.COLOR_CYAN if dtype == "pixel" else self.COLOR_PURPLE

            # Enable/Disable switch/checkbox
            chk_var = ctk.BooleanVar(value=rule.get("enabled", True))
            chk = ctk.CTkCheckBox(
                row, text="", width=20, variable=chk_var,
                command=lambda i=index, v=chk_var: self.toggle_rule_enabled(i, v.get())
            )
            chk.pack(side="left", padx=(8, 4))

            # Type badge
            ctk.CTkLabel(
                row, text=badge_text, font=ctk.CTkFont(family="Consolas", size=9, weight="bold"),
                fg_color=badge_color, text_color="#000000", corner_radius=4, width=30, height=18
            ).pack(side="left", padx=(0, 6))

            # Rule Name Button (Click to Select)
            fired_count = self.rule_stats.get(rule["id"], 0)
            btn_title = f"{index + 1}. {rule['name']} ({len(rule['actions'])} acts)"
            rule_btn = ctk.CTkButton(
                row, text=btn_title, anchor="w", fg_color="transparent",
                hover_color=self.COLOR_CARD, font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold" if is_selected else "normal"),
                text_color=self.COLOR_TEXT_PRIMARY if rule.get("enabled", True) else self.COLOR_TEXT_MUTED,
                command=lambda i=index: self.select_rule(i)
            )
            rule_btn.pack(side="left", fill="x", expand=True, padx=2)

            # Fire badge if active
            badge_lbl = ctk.CTkLabel(
                row, text=f"⚡{fired_count}" if fired_count > 0 else "",
                font=ctk.CTkFont(family="Consolas", size=10),
                text_color=self.COLOR_GREEN, width=28
            )
            badge_lbl.pack(side="left", padx=2)
            self.rule_badge_labels[rule["id"]] = badge_lbl

            # Move Up
            if index > 0:
                ctk.CTkButton(
                    row, text="▲", width=24, height=22, fg_color=self.COLOR_CARD, hover_color="#2b3040",
                    command=lambda i=index: self.move_rule(i, -1)
                ).pack(side="left", padx=1)

            # Move Down
            if index < len(self.active_rules) - 1:
                ctk.CTkButton(
                    row, text="▼", width=24, height=22, fg_color=self.COLOR_CARD, hover_color="#2b3040",
                    command=lambda i=index: self.move_rule(i, 1)
                ).pack(side="left", padx=1)

            # Clone
            ctk.CTkButton(
                row, text="⧉", width=24, height=22, fg_color=self.COLOR_CARD, hover_color="#2b3040",
                command=lambda i=index: self.duplicate_rule(i)
            ).pack(side="left", padx=1)

            # Delete
            ctk.CTkButton(
                row, text="✕", width=24, height=22, fg_color=self.COLOR_CARD, hover_color=self.COLOR_RED,
                command=lambda i=index: self.delete_rule(i)
            ).pack(side="right", padx=(2, 6))

    def update_fire_badge(self, rule_id, count):
        if hasattr(self, "rule_badge_labels") and rule_id in self.rule_badge_labels:
            try:
                self.rule_badge_labels[rule_id].configure(text=f"⚡{count}")
            except Exception:
                pass

    def toggle_rule_enabled(self, index, is_enabled):
        if 0 <= index < len(self.active_rules):
            self.active_rules[index]["enabled"] = is_enabled
            self.render_rule_list()
            self.autosave_current_workflow()

    def move_rule(self, index, direction):
        target = index + direction
        if 0 <= target < len(self.active_rules):
            self.active_rules[index], self.active_rules[target] = self.active_rules[target], self.active_rules[index]
            if self.selected_rule_index == index:
                self.selected_rule_index = target
            elif self.selected_rule_index == target:
                self.selected_rule_index = index
            self.render_rule_list()
            self.autosave_current_workflow()

    def duplicate_rule(self, index):
        if 0 <= index < len(self.active_rules):
            import copy
            clone = copy.deepcopy(self.active_rules[index])
            clone["id"] = str(uuid.uuid4())[:8]
            clone["name"] = f"{clone['name']}_copy"
            self.active_rules.insert(index + 1, clone)
            self.render_rule_list()
            self.select_rule(index + 1)
            self.autosave_current_workflow()

    def delete_rule(self, index):
        if 0 <= index < len(self.active_rules):
            self.active_rules.pop(index)
            if self.selected_rule_index == index:
                self.selected_rule_index = None
                self.render_action_list()
            elif self.selected_rule_index is not None and self.selected_rule_index > index:
                self.selected_rule_index -= 1
            self.render_rule_list()
            self.autosave_current_workflow()

    def select_rule(self, index):
        if 0 <= index < len(self.active_rules):
            self.selected_rule_index = index
            rule = self.active_rules[index]
            self.editor_label.configure(
                text=f"Editing Rule: {rule['name']}",
                text_color=self.COLOR_CYAN
            )
            # Update cooldown field
            cooldown_val = rule.get("cooldown", 1.0)
            self.entry_rule_cooldown.delete(0, "end")
            self.entry_rule_cooldown.insert(0, str(cooldown_val))

            self.render_rule_list()
            self.render_action_list()

    def update_selected_rule_cooldown(self):
        if self.selected_rule_index is not None and 0 <= self.selected_rule_index < len(self.active_rules):
            try:
                val = float(self.entry_rule_cooldown.get().strip())
                self.active_rules[self.selected_rule_index]["cooldown"] = max(0.0, val)
                self.autosave_current_workflow()
            except ValueError:
                pass

    # =========================================================================
    # ACTIONS EDITOR (SELECTED RULE)
    # =========================================================================
    def add_action_to_rule(self):
        if self.selected_rule_index is None:
            return

        atype = self.action_type_menu.get()
        aval = self.action_value_entry.get().strip()

        # Validation
        if atype in ("Left Click Found Spot", "Right Click Found Spot", "Double Click Found Spot"):
            if not aval:
                aval = "0, 0"
        elif atype in ("Left Click Custom (X,Y)", "Right Click Custom (X,Y)", "Move Mouse (X,Y)"):
            if not aval:
                self.log_message(f"{atype} requires coordinates (e.g. 500, 300)!", "ERROR")
                return
        elif atype == "Press Key":
            if not aval:
                self.log_message("Press Key requires a key name (e.g. enter, space, f1)!", "ERROR")
                return
        elif atype == "Hotkey Combo":
            if not aval:
                self.log_message("Hotkey Combo requires a key combination (e.g. ctrl+c)!", "ERROR")
                return
        elif atype == "Type Text":
            if not aval:
                self.log_message("Type Text requires text to write!", "ERROR")
                return
        elif atype == "Wait (ms)":
            if not aval:
                aval = "200"
            try:
                float(aval)
            except ValueError:
                self.log_message("Wait action requires a valid number of milliseconds!", "ERROR")
                return

        new_action = {"type": atype, "value": aval}
        self.active_rules[self.selected_rule_index]["actions"].append(new_action)
        self.render_action_list()
        self.render_rule_list()
        self.action_value_entry.delete(0, "end")
        self.autosave_current_workflow()

    def render_action_list(self):
        for widget in self.action_scroll.winfo_children():
            widget.destroy()

        if self.selected_rule_index is None or self.selected_rule_index >= len(self.active_rules):
            ctk.CTkLabel(
                self.action_scroll, text="No rule selected.\nClick a rule in the left column to view/edit its actions.",
                text_color=self.COLOR_TEXT_MUTED
            ).pack(pady=40)
            return

        actions = self.active_rules[self.selected_rule_index]["actions"]
        if not actions:
            ctk.CTkLabel(
                self.action_scroll, text="No actions defined for this rule yet.\nSelect an action type above and click '+ Add Action'.",
                text_color=self.COLOR_TEXT_MUTED
            ).pack(pady=30)
            return

        # Icons for action types
        type_icons = {
            "Left Click Found Spot": "🖱",
            "Right Click Found Spot": "🖱",
            "Double Click Found Spot": "🖱",
            "Left Click Custom (X,Y)": "🎯",
            "Right Click Custom (X,Y)": "🎯",
            "Move Mouse (X,Y)": "↗",
            "Press Key": "⌨",
            "Hotkey Combo": "⚡",
            "Type Text": "📝",
            "Wait (ms)": "⏱",
            "Mouse Scroll": "📜"
        }

        for idx, act in enumerate(actions):
            row = ctk.CTkFrame(self.action_scroll, fg_color=self.COLOR_INPUT_BG, corner_radius=6)
            row.pack(fill="x", pady=2, padx=2)

            icon = type_icons.get(act["type"], "▶")
            val_display = f"[{act['value']}]" if act["value"] else ""

            ctk.CTkLabel(
                row, text=f"{idx + 1}. {icon} {act['type']} {val_display}",
                font=ctk.CTkFont(family="Segoe UI", size=12), anchor="w"
            ).pack(side="left", padx=10, fill="x", expand=True)

            # Move Up
            if idx > 0:
                ctk.CTkButton(
                    row, text="▲", width=24, height=22, fg_color=self.COLOR_CARD, hover_color="#2b3040",
                    command=lambda i=idx: self.move_action(i, -1)
                ).pack(side="left", padx=1)

            # Move Down
            if idx < len(actions) - 1:
                ctk.CTkButton(
                    row, text="▼", width=24, height=22, fg_color=self.COLOR_CARD, hover_color="#2b3040",
                    command=lambda i=idx: self.move_action(i, 1)
                ).pack(side="left", padx=1)

            # Delete
            ctk.CTkButton(
                row, text="✕", width=24, height=22, fg_color=self.COLOR_CARD, hover_color=self.COLOR_RED,
                command=lambda i=idx: self.delete_action(i)
            ).pack(side="right", padx=(2, 6))

    def move_action(self, index, direction):
        if self.selected_rule_index is not None:
            actions = self.active_rules[self.selected_rule_index]["actions"]
            target = index + direction
            if 0 <= target < len(actions):
                actions[index], actions[target] = actions[target], actions[index]
                self.render_action_list()
                self.autosave_current_workflow()

    def delete_action(self, action_index):
        if self.selected_rule_index is not None:
            actions = self.active_rules[self.selected_rule_index]["actions"]
            if 0 <= action_index < len(actions):
                actions.pop(action_index)
                self.render_action_list()
                self.render_rule_list()
                self.autosave_current_workflow()

    # =========================================================================
    # WORKFLOW PERSISTENCE (SAVE / LOAD / AUTOSAVE)
    # =========================================================================
    def save_workflow_dialog(self):
        from tkinter import filedialog
        fn = filedialog.asksaveasfilename(
            defaultextension=".workflow.json",
            filetypes=[("StellaR Workflow", "*.workflow.json;*.json")]
        )
        if fn:
            self.export_workflow(fn)

    def load_workflow_dialog(self):
        from tkinter import filedialog
        fn = filedialog.askopenfilename(
            filetypes=[("StellaR Workflow", "*.workflow.json;*.json")]
        )
        if fn:
            self.import_workflow(fn)

    def clear_workflow(self):
        if not self.active_rules:
            return
        self.active_rules.clear()
        self.selected_rule_index = None
        self.render_rule_list()
        self.render_action_list()
        self.autosave_current_workflow()
        self.log_message("Logic chain cleared.", "SYSTEM")

    def export_workflow(self, filepath):
        try:
            workflow_data = {
                "format": "StellaR-Workflow-v2",
                "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "scan_interval_ms": self.scan_interval_ms,
                "rules": self.active_rules
            }
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(workflow_data, f, indent=2)
            self.log_message(f"Workflow saved to {filepath}", "SYSTEM")
        except Exception as e:
            self.log_message(f"Failed to save workflow: {e}", "ERROR")

    def import_workflow(self, filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)

            if "rules" in data:
                self.active_rules = data["rules"]
                if "scan_interval_ms" in data:
                    self.scan_slider.set(data["scan_interval_ms"])
                    self.on_scan_slider_change(data["scan_interval_ms"])
            elif isinstance(data, list):
                self.active_rules = data

            # Ensure every rule has an ID
            for r in self.active_rules:
                if "id" not in r:
                    r["id"] = str(uuid.uuid4())[:8]

            self.selected_rule_index = 0 if self.active_rules else None
            self.render_rule_list()
            self.render_action_list()
            self.autosave_current_workflow()
            self.log_message(f"Loaded workflow from {filepath} ({len(self.active_rules)} rules)", "SYSTEM")
        except Exception as e:
            self.log_message(f"Failed to load workflow: {e}", "ERROR")

    def autosave_current_workflow(self):
        try:
            with open(".stellar_autosave.json", "w", encoding="utf-8") as f:
                json.dump({
                    "rules": self.active_rules,
                    "scan_interval_ms": self.scan_interval_ms
                }, f, indent=2)
        except Exception:
            pass

    def autorestore_last_workflow(self):
        if os.path.exists(".stellar_autosave.json"):
            try:
                with open(".stellar_autosave.json", "r", encoding="utf-8") as f:
                    data = json.load(f)
                if "rules" in data and data["rules"]:
                    self.active_rules = data["rules"]
                    if "scan_interval_ms" in data:
                        self.scan_slider.set(data["scan_interval_ms"])
                        self.on_scan_slider_change(data["scan_interval_ms"])
                    self.selected_rule_index = 0
                    self.render_rule_list()
                    self.render_action_list()
                    self.log_message(f"Restored last session workflow ({len(self.active_rules)} rules)", "SYSTEM")
            except Exception:
                pass

    # =========================================================================
    # GLOBAL HOTKEYS
    # =========================================================================
    def setup_hotkeys(self):
        if not keyboard:
            self.log_message("Warning: 'keyboard' library not found. Hotkeys disabled.", "ERROR")
            return
        try:
            keyboard.add_hotkey("f6", lambda: self.after(0, self.toggle_automation), suppress=False)
            keyboard.add_hotkey("f7", lambda: self.after(0, self.emergency_stop), suppress=False)
        except Exception as e:
            self.log_message(f"Failed to register global hotkeys: {e}", "ERROR")

    def toggle_automation(self):
        if self.running:
            self.stop_automation()
        else:
            self.start_automation()

    def emergency_stop(self):
        if self.running:
            self.log_message("EMERGENCY ABORT HOTKEY [F7] TRIGGERED!", "ERROR")
            self.stop_automation()

    # =========================================================================
    # THE AUTOMATION ENGINE
    # =========================================================================
    def start_automation(self):
        if threading.current_thread() is not threading.main_thread():
            self.after(0, self.start_automation)
            return

        if not self.active_rules:
            self.log_message("Cannot start: No rules in the logic chain!", "ERROR")
            return

        enabled_rules = [r for r in self.active_rules if r.get("enabled", True)]
        if not enabled_rules:
            self.log_message("Cannot start: All rules in the logic chain are disabled!", "ERROR")
            return

        self.running = True
        self.header_start_btn.configure(state="disabled")
        self.header_stop_btn.configure(state="normal")
        self.status_badge.configure(text="● RUNNING", text_color="#000000", fg_color=self.COLOR_GREEN)
        self.status_left.configure(text=f"Status: RUNNING | Rules: {len(enabled_rules)} enabled")

        self.log_message(f"Automation Engine STARTED with {len(enabled_rules)} active rules.", "SYSTEM")

        self.bot_thread = threading.Thread(target=self.automation_loop, daemon=True)
        self.bot_thread.start()

    def stop_automation(self):
        self.running = False
        if threading.current_thread() is not threading.main_thread():
            try:
                self.after(0, self._update_ui_stopped)
            except Exception:
                pass
            return
        self._update_ui_stopped()

    def _update_ui_stopped(self):
        try:
            self.header_start_btn.configure(state="normal")
            self.header_stop_btn.configure(state="disabled")
            self.status_badge.configure(text="● IDLE", text_color=self.COLOR_TEXT_MUTED, fg_color=self.COLOR_INPUT_BG)
            self.status_left.configure(text=f"Status: IDLE | Rules: {len(self.active_rules)} active")
        except Exception:
            pass
        self.log_message("Automation Engine STOPPED.", "SYSTEM")

    def automation_loop(self):
        # Pre-cache template images for enabled image rules
        self.cached_templates = {}
        for rule in self.active_rules:
            if not rule.get("enabled", True):
                continue
            if rule["data"].get("type") == "image":
                path = rule["data"].get("image_path", "")
                img = safe_load_image(path)
                if img is not None:
                    h, w = img.shape
                    self.cached_templates[rule["id"]] = {"template": img, "size": (w, h)}
                else:
                    self.log_message(f"Template image missing or unreadable: {path}", "ERROR")

        with mss.mss() as sct:
            while self.running:
                loop_start = time.time()

                # Get monitor bounding box for screen grab
                target_mon_idx = min(self.target_monitor_index, len(sct.monitors) - 1)
                monitor_spec = sct.monitors[target_mon_idx]
                mon_left = monitor_spec["left"]
                mon_top = monitor_spec["top"]

                # Cache full-screen grab for this cycle only if needed by image rules
                screen_gray = None

                for rule in list(self.active_rules):
                    if not self.running:
                        break
                    if not rule.get("enabled", True):
                        continue

                    rule_id = rule["id"]
                    cooldown = rule.get("cooldown", 1.0)
                    last_fired = self.rule_cooldowns.get(rule_id, 0.0)

                    # Check cooldown
                    if loop_start - last_fired < cooldown:
                        continue

                    found = False
                    found_x, found_y = 0, 0
                    data = rule["data"]

                    # ---------------------------------------------------------
                    # 1. PIXEL DETECTION CHECK
                    # ---------------------------------------------------------
                    if data.get("type") == "pixel":
                        try:
                            px_x = int(float(str(data.get("x", 0)).strip()))
                            px_y = int(float(str(data.get("y", 0)).strip()))
                            target_rgb = parse_rgb(data.get("rgb", "255, 0, 0"))
                            tolerance = float(data.get("tolerance", 20))

                            # Grab 1x1 pixel monitor crop
                            sample_box = {"top": px_y, "left": px_x, "width": 1, "height": 1}
                            grabbed = sct.grab(sample_box)
                            actual_rgb = grabbed.pixel(0, 0)[:3]

                            diff = color_diff_rgb(actual_rgb, target_rgb)
                            if diff <= tolerance:
                                found = True
                                found_x, found_y = px_x, px_y
                        except Exception:
                            pass

                    # ---------------------------------------------------------
                    # 2. IMAGE DETECTION CHECK
                    # ---------------------------------------------------------
                    elif data.get("type") == "image":
                        if rule_id not in self.cached_templates:
                            path = rule["data"].get("image_path", "")
                            img = safe_load_image(path)
                            if img is not None:
                                h, w = img.shape
                                self.cached_templates[rule_id] = {"template": img, "size": (w, h)}
                            else:
                                self.cached_templates[rule_id] = None

                        template_info = self.cached_templates.get(rule_id)
                        if template_info:
                            try:
                                if screen_gray is None:
                                    sct_shot = sct.grab(monitor_spec)
                                    sct_arr = np.array(sct_shot)
                                    screen_gray = cv2.cvtColor(sct_arr, cv2.COLOR_BGRA2GRAY)

                                template = template_info["template"]
                                w, h = template_info["size"]

                                if screen_gray.shape[0] >= h and screen_gray.shape[1] >= w:
                                    res = cv2.matchTemplate(screen_gray, template, cv2.TM_CCOEFF_NORMED)
                                    min_val, max_val, min_loc, max_loc = cv2.minMaxLoc(res)

                                    req_conf = float(data.get("confidence", 0.8))
                                    if max_val >= req_conf:
                                        found = True
                                        found_x = mon_left + max_loc[0] + w // 2
                                        found_y = mon_top + max_loc[1] + h // 2
                            except Exception:
                                pass

                    # ---------------------------------------------------------
                    # 3. EXECUTE ACTIONS IF MATCHED
                    # ---------------------------------------------------------
                    if found:
                        self.rule_cooldowns[rule_id] = time.time()
                        self.rule_stats[rule_id] = self.rule_stats.get(rule_id, 0) + 1

                        rule_name = rule["name"]
                        self.log_message(f"MATCH: '{rule_name}' at ({found_x}, {found_y})", "MATCH")
                        self.after(0, lambda rname=rule_name, fx=found_x, fy=found_y: self.status_center.configure(
                            text=f"Last Trigger: '{rname}' at ({fx}, {fy})"
                        ))
                        self.after(0, lambda rid=rule_id, cnt=self.rule_stats[rule_id]: self.update_fire_badge(rid, cnt))

                        # Execute action sequence
                        try:
                            self.execute_actions_sequence(rule["actions"], found_x, found_y)
                        except Exception as e:
                            self.log_message(f"Action execution error: {e}", "ERROR")

                # Regulate scan interval
                sleep_sec = max(0.01, (self.scan_interval_ms / 1000.0) - (time.time() - loop_start))
                time.sleep(sleep_sec)

    def mouse_click_direct(self, x, y, button="left"):
        """Move and click mouse using PyDirectInput with ctypes fallback on Windows."""
        tx, ty = int(x), int(y)
        if pydirectinput:
            pydirectinput.moveTo(tx, ty)
            if button == "left":
                pydirectinput.click()
            elif button == "right":
                pydirectinput.rightClick()
            elif button == "double":
                pydirectinput.doubleClick()
        elif sys.platform.startswith("win"):
            ctypes.windll.user32.SetCursorPos(tx, ty)
            time.sleep(0.01)
            if button == "left":
                ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
                time.sleep(0.02)
                ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
            elif button == "right":
                ctypes.windll.user32.mouse_event(0x0008, 0, 0, 0, 0)
                time.sleep(0.02)
                ctypes.windll.user32.mouse_event(0x0010, 0, 0, 0, 0)
            elif button == "double":
                for _ in range(2):
                    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
                    time.sleep(0.01)
                    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
                    time.sleep(0.04)

    def execute_actions_sequence(self, actions, found_x, found_y):
        """Execute a list of actions sequentially with responsive interrupts."""
        for act in actions:
            if not self.running:
                break

            atype = act["type"]
            aval = act["value"]

            try:
                # Left Click Found Spot (with optional offset)
                if atype in ("Left Click Found Spot", "Click Found Spot"):
                    ox, oy = parse_coords(aval, default=(0, 0))
                    tx, ty = found_x + ox, found_y + oy
                    self.mouse_click_direct(tx, ty, "left")
                    self.log_message(f"Action: Left Click at ({tx}, {ty})", "ACTION")

                # Right Click Found Spot
                elif atype == "Right Click Found Spot":
                    ox, oy = parse_coords(aval, default=(0, 0))
                    tx, ty = found_x + ox, found_y + oy
                    self.mouse_click_direct(tx, ty, "right")
                    self.log_message(f"Action: Right Click at ({tx}, {ty})", "ACTION")

                # Double Click Found Spot
                elif atype == "Double Click Found Spot":
                    ox, oy = parse_coords(aval, default=(0, 0))
                    tx, ty = found_x + ox, found_y + oy
                    self.mouse_click_direct(tx, ty, "double")
                    self.log_message(f"Action: Double Click at ({tx}, {ty})", "ACTION")

                # Left Click Custom (X, Y)
                elif atype in ("Left Click Custom (X,Y)", "Click Custom (X,Y)"):
                    cx, cy = parse_coords(aval, default=(found_x, found_y))
                    self.mouse_click_direct(cx, cy, "left")
                    self.log_message(f"Action: Click Custom ({cx}, {cy})", "ACTION")

                # Right Click Custom (X, Y)
                elif atype == "Right Click Custom (X,Y)":
                    cx, cy = parse_coords(aval, default=(found_x, found_y))
                    self.mouse_click_direct(cx, cy, "right")
                    self.log_message(f"Action: Right Click ({cx}, {cy})", "ACTION")

                # Move Mouse (X, Y)
                elif atype == "Move Mouse (X,Y)":
                    cx, cy = parse_coords(aval, default=(found_x, found_y))
                    if pydirectinput:
                        pydirectinput.moveTo(cx, cy)
                    elif sys.platform.startswith("win"):
                        ctypes.windll.user32.SetCursorPos(int(cx), int(cy))
                    self.log_message(f"Action: Move Mouse to ({cx}, {cy})", "ACTION")

                # Press Single Key
                elif atype == "Press Key":
                    key = str(aval).strip().lower()
                    if key:
                        try:
                            if pydirectinput:
                                pydirectinput.press(key)
                            elif keyboard:
                                keyboard.send(key)
                        except Exception:
                            if keyboard:
                                keyboard.send(key)
                        self.log_message(f"Action: Pressed Key '{key}'", "ACTION")

                # Hotkey Combination
                elif atype == "Hotkey Combo":
                    combo = str(aval).strip().lower()
                    if combo and keyboard:
                        keyboard.send(combo)
                        self.log_message(f"Action: Hotkey '{combo}'", "ACTION")

                # Type Text
                elif atype == "Type Text":
                    text_to_write = str(aval)
                    if keyboard:
                        keyboard.write(text_to_write, delay=0.02)
                    elif pydirectinput:
                        pydirectinput.typewrite(text_to_write)
                    self.log_message(f"Action: Typed '{text_to_write}'", "ACTION")

                # Responsive Sleep / Wait
                elif atype == "Wait (ms)":
                    wait_sec = max(0.0, float(aval) / 1000.0)
                    end_time = time.time() + wait_sec
                    while time.time() < end_time and self.running:
                        time.sleep(min(0.05, end_time - time.time()))

                # Mouse Scroll Wheel
                elif atype == "Mouse Scroll":
                    clicks = int(aval) if aval else 1
                    # Windows MOUSEEVENTF_WHEEL = 0x0800
                    ctypes.windll.user32.mouse_event(0x0800, 0, 0, clicks * 120, 0)
                    self.log_message(f"Action: Mouse Scroll {clicks}", "ACTION")

            except Exception as e:
                # Catch FailSafeException from PyDirectInput
                if hasattr(pydirectinput, "FailSafeException") and isinstance(e, pydirectinput.FailSafeException):
                    self.log_message("FAILSAFE TRIGGERED! Mouse slammed into screen corner. Stopping bot.", "ERROR")
                    self.after(0, self.stop_automation)
                    break
                else:
                    self.log_message(f"Error executing action {atype}: {e}", "ERROR")

    def on_close(self):
        """Clean shutdown when user closes window."""
        self.running = False
        if keyboard:
            try:
                keyboard.unhook_all()
            except Exception:
                pass
        self.destroy()


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app = PixelAutomationApp()
    app.mainloop()