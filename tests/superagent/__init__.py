import sys
from pathlib import Path

# 包源在 superagent/superagent/；discover 不装 editable 时把该根加入 path。
_src = Path(__file__).resolve().parents[2] / "superagent"
_entry = str(_src)
if _entry not in sys.path:
    sys.path.insert(0, _entry)
