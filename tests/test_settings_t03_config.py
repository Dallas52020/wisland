# -*- coding: utf-8 -*-
"""T03 配置预览层回归测试（自包含、隔离临时目录；无真实密钥/个人数据）。

运行：runtime/python.exe -B tests/test_settings_t03_config.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(tempfile.mkdtemp(prefix="wisland_t03_repo_test_"))
os.environ["WHISLAND_CONFIG_PATH"] = str(BASE / "_module" / "config.json")
os.environ["WHISLAND_DATA_DIR"] = str(BASE / "_module_data")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from wisland.core import config as cfgmod  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" | {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)


class Isolated:
    def __init__(self, name):
        self.tmp = Path(tempfile.mkdtemp(prefix=f"{name}_", dir=str(BASE)))
        self.cfg_path = self.tmp / "config.json"
        self.data_dir = self.tmp / "data"

    def __enter__(self):
        self.old = (cfgmod.CONFIG_PATH, cfgmod.DATA_DIR)
        cfgmod.CONFIG_PATH = self.cfg_path
        cfgmod.DATA_DIR = self.data_dir
        return self

    def __exit__(self, *a):
        cfgmod.CONFIG_PATH, cfgmod.DATA_DIR = self.old

    def write(self, obj):
        self.cfg_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    def disk(self):
        return json.loads(self.cfg_path.read_text(encoding="utf-8"))


def new_cfg(env):
    env.write({"onboarding": {"completed": True, "skipped": False, "version": "1.9.2",
                              "completed_at": "2026-12-27 00:00:00"}})
    c = cfgmod.Config()
    c.set("ui.card_scrim_top", 180.0)
    return c


try:
    with Isolated("preview_basic") as env:
        c = new_cfg(env)
        c.set_preview("ui.card_scrim_top", 50.0)
        c.set_preview("ui.card_glow_top", 12.0)
        check("preview_mem", float(c.get("ui.card_scrim_top")) == 50.0
              and float(c.get("ui.card_glow_top")) == 12.0 and c.has_previews())
        c.save()
        d = env.disk()
        check("preview_save_isolated", float(d["ui"]["card_scrim_top"]) == 180.0
              and float(d["ui"]["card_glow_top"]) == float(cfgmod.DEFAULTS["ui"]["card_glow_top"]),
              {"scrim": d["ui"]["card_scrim_top"], "glow": d["ui"]["card_glow_top"]})
        c.set("settings.remember_pos", not bool(c.get("settings.remember_pos")))
        d = env.disk()
        check("other_set_keeps_preview_out", float(d["ui"]["card_scrim_top"]) == 180.0
              and float(c.get("ui.card_scrim_top")) == 50.0)
        c.clear_preview("ui.card_scrim_top")
        check("clear_one", float(c.get("ui.card_scrim_top")) == 180.0
              and float(c.get("ui.card_glow_top")) == 12.0 and c.preview_keys() == ["ui.card_glow_top"])
        c.clear_preview()
        check("clear_all", float(c.get("ui.card_glow_top")) == float(cfgmod.DEFAULTS["ui"]["card_glow_top"])
              and not c.has_previews())

    with Isolated("preview_commit") as env:
        c = new_cfg(env)
        c.set_preview("ui.card_scrim_top", 75.0)
        c.set("ui.card_scrim_top", 75.0, save=True)
        d = env.disk()
        check("commit_preview_writes_and_clears", float(d["ui"]["card_scrim_top"]) == 75.0
              and float(c.get("ui.card_scrim_top")) == 75.0 and not c.has_previews())

    with Isolated("preview_save_fail") as env:
        c = new_cfg(env)
        orig_save = cfgmod.Config.save

        def fail(self):
            raise OSError("disk full")

        cfgmod.Config.save = fail
        try:
            c.set_preview("ui.card_scrim_top", 20.0)
            failed = False
            try:
                c.set("ui.card_scrim_top", 20.0, save=True)
            except OSError:
                failed = True
            check("set_fail_restores_section_and_preview", failed
                  and float(c.get("ui.card_scrim_top")) == 20.0
                  and "ui.card_scrim_top" in c.preview_keys())
            failed = False
            try:
                c.set("settings.remember_pos", False, save=True)
            except OSError:
                failed = True
            check("other_set_fail_keeps_preview", failed
                  and float(c.get("ui.card_scrim_top")) == 20.0)
            c.clear_preview()
            check("fail_then_clear_restores_persisted", float(c.get("ui.card_scrim_top")) == 180.0)
        finally:
            cfgmod.Config.save = orig_save

    with Isolated("preview_reload_reset") as env:
        c = new_cfg(env)
        c.set_preview("ui.card_scrim_top", 10.0)
        c.set_preview("island.expand_width", 900)
        c.load()
        check("load_clears_preview", float(c.get("ui.card_scrim_top")) == 180.0
              and not c.has_previews())
        c.set_preview("ui.card_scrim_top", 10.0)
        c.reset_defaults()
        check("reset_clears_preview", not c.has_previews()
              and float(c.get("ui.card_scrim_top")) == float(cfgmod.DEFAULTS["ui"]["card_scrim_top"]))
        c.set_preview("ui.card_scrim_top", 10.0)
        c.replace_data({"island": {"theme": "light"}}, backup=False)
        d = env.disk()
        check("replace_data_clears_preview", not c.has_previews()
              and float(d["ui"]["card_scrim_top"]) == float(cfgmod.DEFAULTS["ui"]["card_scrim_top"])
              and d["island"]["theme"] == "light")
        c.set_preview("island.expand_width", 900)
        c.save()
        check("nested_path_preview_isolated", int(env.disk()["island"]["expand_width"]) == 1060
              and int(c.get("island.expand_width")) == 900)
        c.clear_preview()
        check("nested_path_restored", int(c.get("island.expand_width")) == 1060)
finally:
    shutil.rmtree(BASE, ignore_errors=True)

print("ALL PASS" if not FAILS else "FAILED: " + ", ".join(FAILS))
sys.exit(0 if not FAILS else 1)
