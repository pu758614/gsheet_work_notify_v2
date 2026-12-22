"""讓使用者自行登記「服事表名稱」"""
import re

from example.sheet_lib import googleSheet, split_names

COMMAND = '我的服事表名稱是'
ASK_MSG = ("請問您在服事表上的名稱是什麼呢？請直接回覆我名稱就可以了。\n"
           "如果有時寫全名、有時寫短名，請一起告訴我，例如：王小明、小明")
CHANGE_HINT = f"若要修改服事表名稱，請傳送「{COMMAND} 王小明、小明」。"

MAX_NAMES = 10


def parse_command(msg):
    """取出「我的服事表名稱是 XXX」中的 XXX，不是此指令則回傳 None"""
    match = re.match(
        rf'\s*(?:小天使\s*[,，、]?\s*)?{COMMAND}\s*[:：]?(.*)', msg, re.S)
    return match.group(1) if match else None


def _is_valid_name(name):
    # 只接受文字開頭，避免「=」「+」等被 Google Sheet 當成公式
    return re.fullmatch(r'\w[\w ·‧\-]{0,19}', name) is not None


def _find_similar(names, service_names):
    """找出可能是同一人的其他寫法，例如 王小明 <-> 小明"""
    return sorted(
        other for other in service_names
        if other not in names and len(other) >= 2 and any(
            len(name) >= 2 and (name.endswith(other) or other.endswith(name))
            for name in names))


def register(user_id, text, force=False):
    """
    登記服事表名稱並回傳要回覆的訊息
    force=False 時，至少要有一個名稱出現在服事表上才會登記，避免把閒聊存成名稱
    """
    names = list(dict.fromkeys(split_names(text)))
    if not names:
        return ASK_MSG
    if len(names) > MAX_NAMES or not all(_is_valid_name(n) for n in names):
        return f"這看起來不像服事表上的名稱呦！\n\n{ASK_MSG}"

    service_names = googleSheet('user').getAllServiceNames()
    missing = [name for name in names if name not in service_names]
    similar = _find_similar(names, service_names)

    if len(missing) == len(names) and not force:
        msg = f"我在服事表上找不到「{'、'.join(names)}」，所以還沒有登記。\n"
        if similar:
            msg += f"您是不是要找：{'、'.join(similar)}？\n"
        msg += (f"\n請再回覆一次您在服事表上的名稱。\n若確定沒有寫錯 (例如還沒排到服事)，"
                f"請傳送「{COMMAND} {'、'.join(names)}」，我就會直接登記。")
        return msg

    googleSheet('user').set_user_work_names(user_id, names)
    msg = f"收到！已將您的服事表名稱登記為：{'、'.join(names)}"
    if missing:
        msg += f"\n(目前服事表上還沒有出現「{'、'.join(missing)}」)"
    if similar:
        msg += (f"\n\n服事表上還有相近的名稱：{'、'.join(similar)}\n如果也是您，請傳送"
                f"「{COMMAND} {'、'.join(names + similar)}」，才不會漏掉提醒呦！")
    else:
        msg += f"\n\n{CHANGE_HINT}"
    return msg
