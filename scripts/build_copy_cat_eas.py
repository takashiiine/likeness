#!/usr/bin/env python3
"""Generate copy_cat (こぴーねこ) branded copy bridge EAs from latest nyanko sources."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "EA_copy_cat"
KING = ROOT / "真の王者"

pairs = [
    ("真の王者/こぴとれにゃんこver.10_MT4送信EA_v1_01.mq4", "copy_cat_MT4送信EA_v1_00.mq4"),
    ("真の王者/こぴとれにゃんこver.10_MT4受信EA_v1_01.mq4", "copy_cat_MT4受信EA_v1_00.mq4"),
    ("真の王者/こぴとれにゃんこver.10_MT5送信EA_v1_01.mq5", "copy_cat_MT5送信EA_v1_00.mq5"),
    ("真の王者/こぴとれにゃんこver.10_MT5受信EA_コア.mq5", "copy_cat_MT5受信EA_v1_00.mq5"),
]

replacements = [
    ('#property copyright "Custom"', '#property copyright "copy_cat / こぴーねこ"'),
    ('#property version   "1.01"', '#property version   "1.00"'),
    ("nyanko_xm_xs_01", "copy_cat_xm_xs_01"),
    ('g_comment_prefix = "LK4|";', 'g_comment_prefix = "CC4|";'),
    ('g_comment_prefix = "LK5|";', 'g_comment_prefix = "CC5|";'),
    ("LK4_PAUSE_", "CC4_PAUSE_"),
    ("LK5_PAUSE_", "CC5_PAUSE_"),
    ("LK4_TIMECUT_WAIT", "CC4_TIMECUT_WAIT"),
    ("LK5_TIMECUT_WAIT", "CC5_TIMECUT_WAIT"),
    ("nyanko_btn_sell", "copy_cat_btn_sell"),
    ("nyanko_btn_buy", "copy_cat_btn_buy"),
    ("nyanko_btn_all", "copy_cat_btn_all"),
    ("Original_Likeness_MT4 initialized", "copy_cat MT4 sender (こぴーねこ) initialized"),
    ("Copy_Likeness_MT4_v1_01 initialized", "copy_cat MT4 receiver (こぴーねこ) initialized"),
    ("Copy sender MT5 initialized", "copy_cat MT5 sender (こぴーねこ) initialized"),
    ("Copy_Likeness_MT5 initialized", "copy_cat MT5 receiver (こぴーねこ) initialized"),
]

header = (
    "// copy_cat (こぴーねこ) - latest copy bridge EA\n"
    "// Handoff: 1min loss-cut, CD=0, skip source lot > 0.03\n\n"
)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    KING.mkdir(exist_ok=True)

    for src_rel, dst_name in pairs:
        text = (ROOT / src_rel).read_text(encoding="utf-8")
        for old, new in replacements:
            text = text.replace(old, new)
        if not text.startswith("// copy_cat"):
            text = header + text
        for folder in (OUT, KING):
            (folder / dst_name).write_text(text, encoding="utf-8")
        print(f"Wrote {dst_name} -> EA_copy_cat/ and 真の王者/")


if __name__ == "__main__":
    main()
