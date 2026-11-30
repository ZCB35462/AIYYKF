"""Desktop entry point; Docker subprocesses stay hidden."""
import ctypes
from pathlib import Path
import sys
import webbrowser

sys.path.insert(0, str(Path(__file__).resolve().parent / 'scripts'))
from serving_control import control, URL

action = sys.argv[1] if len(sys.argv) == 2 else 'status'
try:
    result = control(action)
    if action == 'start':
        webbrowser.open(URL)
    else:
        state = {'ready': '运行正常', 'stopped': '已停止', 'attention': '需要检查'}[result['state']]
        message = ('服务已停止，数据保留。' if action == 'stop' else
            f"状态：{state}\n入口：{URL}\n就绪检查：{result['ready_http']}\n\n不会发起模型请求。")
        ctypes.windll.user32.MessageBoxW(None, message, 'AIYYKF', 0x40)
except Exception as exc:
    ctypes.windll.user32.MessageBoxW(None, str(exc), 'AIYYKF', 0x10)
