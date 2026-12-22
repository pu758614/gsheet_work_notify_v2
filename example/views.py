# example/views.py
from datetime import datetime, time as dt_time
from django.http import HttpResponse
from rest_framework.decorators import api_view
from django.conf import settings
from django.http import HttpResponse, HttpResponseBadRequest, HttpResponseForbidden

from linebot import LineBotApi, WebhookParser
from linebot.exceptions import InvalidSignatureError, LineBotApiError
from linebot.models import MessageEvent, TextSendMessage
from example.line_lib import lineLib
from example.sheet_lib import googleSheet
from example.gpt_lib import GptLib
from example import daily_notify_lib
from example import work_name_lib
from icalendar import Calendar, Event
from django.utils import timezone
import time


def format_work_date(work_date):
    """今年的日期顯示 m/d，其他年份加上年份避免混淆"""
    text = f"{work_date.month}/{work_date.day}"
    if work_date.year != datetime.now().year:
        text = f"{work_date.year}/{text}"
    return text


@api_view(["GET"])
def trigger_notify(request):
    daily_notify_lib.daily_notify()
    return HttpResponse('123456')


@api_view(["POST"])
def lineCallback(request):
    line_lib = lineLib()
    data = line_lib.parseRequest(request)
    if (len(data) == 0):
        return HttpResponse()
    google_sheet_lib = googleSheet('user')
    check_result = google_sheet_lib.check_user(data['user_id'])
    send_msg_list = []
    if (check_result == False):
        google_sheet_lib.add_user(data['user_id'], data['user_name'])
        send_msg_list.append(
            f"{data['user_name']} ~ 平安！ 我是您的服事提醒小天使，我會每週提醒您當週的服事！\n但請注意，有時候我的資訊會錯誤或是睡過頭忘記了{line_lib.emoji('100095')}，\n所以還是請您以教會週報、群組服事表為主呦！\n\n{work_name_lib.ASK_MSG}")
        line_lib.replySendMessage(data['reply_token'], send_msg_list)
        return HttpResponse()

    user_info = google_sheet_lib.get_user_info(data['user_id'])

    msg = data['message']

    set_conf = {
        '小天使, 請禮拜一提醒我': 1,
        '小天使, 請禮拜二提醒我': 2,
        '小天使, 請禮拜三提醒我': 3,
        '小天使, 請禮拜四提醒我': 4,
        '小天使, 請禮拜五提醒我': 5,
        '小天使, 請禮拜六提醒我': 6,
        '小天使, 請禮拜日提醒我': 7,
        '小天使, 請先不用提醒我': 0,
    }

    day_conf = {
        1: '一',
        2: '二',
        3: '三',
        4: '四',
        5: '五',
        6: '六',
        7: '日',
    }
    send_msg = ''
    log_type = 'echo'
    # 還沒登記服事表名稱的使用者，除了「小天使」開頭的選單指令外，回覆都當作名稱
    is_waiting_name = not user_info['work_names']
    name_text = work_name_lib.parse_command(msg)
    is_name_command = name_text is not None
    if (not is_name_command and is_waiting_name and not msg.startswith('小天使')):
        name_text = msg

    if (name_text is not None):
        log_type = 'set_work_name'
        send_msg = work_name_lib.register(
            data['user_id'], name_text, force=is_name_command)
        is_waiting_name = False  # 回覆中已包含登記結果，不用再附加提醒
    elif (msg in set_conf):
        notify_day = set_conf[msg]
        google_sheet_lib.set_user_notify_day(data['user_id'], notify_day)
        if (notify_day != 0):
            send_msg = f"收到！會在每週{day_conf[notify_day]}提醒您的！"
        else:
            send_msg = f"收到！已取消提醒！"
        # line_lib.replySendMessage(data['reply_token'],[send_msg])
    elif (msg == '小天使, 請問我接下來服事有哪些?'):

        user_work_name_list = googleSheet('user').getWorkNames(data['user_id'])

        work_list = googleSheet('user').getUpcomingWorks(user_work_name_list)
        if (work_list):
            send_msg = '您接下來的服事有：\n'
            for work_date, work_name_list in work_list:
                work_name_str = '、'.join(work_name_list)
                send_msg += f"{format_work_date(work_date)} {work_name_str}\n"
            send_msg += "\n請您預備心服事呦。"+line_lib.emoji("10008D")
        else:
            send_msg = f'您接下來暫時沒有其他服事呦！'+line_lib.emoji("10008E")
    elif (msg == '小天使, 我要把接下來的服事加入行事曆！'):
        # 檢查是否有接下來的服事
        user_work_name_list = googleSheet('user').getWorkNames(data['user_id'])
        work_list = googleSheet('user').getUpcomingWorks(user_work_name_list)

        if not work_list or len(work_list) == 0:
            send_msg = f'您接下來暫時沒有其他服事呦！'+line_lib.emoji("10008E")
        else:
            send_msg = "以下連結可以下載您的服事行事曆檔案，打開後可以幫你把服事匯進您的行事曆喔！\n(若line內建瀏覽器無法下載 可使用其他瀏覽器開啟連結)\n\n請點擊連結下載：\n http://gsheet-work-notify-v2.vercel.app/api/export_ics?user_id=" + \
                data['user_id']
    elif (msg == '小天使, 請問這怎麼用?'):
        notify_user_name = data['user_name']
        send_msg = f"嗨 {notify_user_name} ~ 您可以點選下方選單日~六設定通知日，若不想接收通知請點選「關閉提醒」。\n\n"
        if (user_info['notify_day'] == 0):
            send_msg += f"目前您已經關閉提醒囉！"
        else:
            send_msg += f"目前您的通知日是星期{day_conf[user_info['notify_day']]}喔！"
        send_msg += f"\n\n{work_name_lib.CHANGE_HINT}"
    # 處理自然語言查詢 - 如果訊息以「小天使」開頭但不是上述預設命令，則視為 GPT 查詢
    else:
        # 創建 GPT 庫實例
        gpt_lib = GptLib()

        # 獲取 GPT 回應
        gpt_response = gpt_lib.query_gpt(
            msg,
            user_id=data['user_id'],
            user_name=data['user_name']
        )

        send_msg = gpt_response
        # AI警語
        send_msg += "\n\n提醒：以上內容由AI回覆，僅供參考，請自行判斷其正確性。"
        log_type = 'echo_gpt'

    if (is_waiting_name):
        send_msg += f"\n\n您還沒有登記服事表名稱，所以我還查不到您的服事。\n{work_name_lib.ASK_MSG}"

    if (send_msg != ''):
        send_msg_list.append(send_msg)
    if (len(send_msg_list) > 0):
        line_lib.replySendMessage(data['reply_token'], send_msg_list)
    googleSheet('record').write_record(
        data['user_name'], log_type, msg, send_msg)
    return HttpResponse()


@api_view(["GET"])
def export_ics(request):
    """
    匯出使用者的服事行事曆 .ics 檔案
    參數: user_id (從 query parameter 取得)
    """
    user_id = request.GET.get('user_id', None)

    if not user_id:
        return HttpResponseBadRequest('缺少 user_id 參數')

    # 檢查使用者是否存在
    google_sheet_lib = googleSheet('user')
    if not google_sheet_lib.check_user(user_id):
        return HttpResponseBadRequest('找不到此使用者')

    # 取得使用者資訊
    user_info = google_sheet_lib.get_user_info(user_id)
    user_name = user_info.get('user_name', '使用者')

    # 取得使用者的服事名稱列表
    user_work_name_list = google_sheet_lib.getWorkNames(user_id)

    # 取得接下來的服事列表 (包含明年)
    work_list = googleSheet('user').getUpcomingWorks(user_work_name_list)

    # 檢查是否有服事
    if not work_list or len(work_list) == 0:
        return HttpResponse('沒有您接下來的服事喔', content_type='text/plain; charset=utf-8')

    # 建立 iCalendar
    cal = Calendar()
    cal.add('prodid', '-//教會服事提醒//mxm.dk//')
    cal.add('version', '2.0')
    cal.add('x-wr-calname', f'{user_name} 的服事行事曆')
    cal.add('x-wr-timezone', 'Asia/Taipei')

    # 為每個服事建立事件
    for work_date, work_names in work_list:
        work_date_str = format_work_date(work_date)

        # 設定時間為下午 5 點到 6 點
        start_time = datetime.combine(work_date, dt_time(17, 0))
        end_time = datetime.combine(work_date, dt_time(18, 0))

        # 將同一天的所有服事合併成一個事件
        work_names_str = '、'.join(work_names)
        event = Event()
        event.add('summary', f'服事：{work_names_str}')
        event.add('dtstart', start_time)
        event.add('dtend', end_time)
        event.add('dtstamp', datetime.now())
        event.add('description',
                  f'{user_name} 在 {work_date_str} 的服事項目：{work_names_str}')
        event.add('location', '三民聖教會')
        event.add('status', 'CONFIRMED')

        # 設定提醒 (前一天提醒)
        # alarm = Alarm()
        # alarm.add('action', 'DISPLAY')
        # alarm.add('trigger', timedelta(days=-1))
        # alarm.add('description', f'明天有服事：{work_names_str}')
        # event.add_component(alarm)

        cal.add_component(event)

    # 產生 .ics 檔案內容
    ics_content = cal.to_ical()

    # 設定 HTTP 回應
    response = HttpResponse(
        ics_content, content_type='text/calendar; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{user_name}_service_calendar.ics"'

    return response


@api_view(["GET"])
def index(request):
    now = datetime.now()
    msg = daily_notify_lib.daily_notify_test()
    html = f'''
    <html>
        <body>
            <h1>19191988888888Hello from Vercel!</h1>
            <p>The current time is { now }.</p>
        </body>
        {msg}
    </html>
    '''
    # time.sleep(15)

    return HttpResponse(html,)
    # return HttpResponse(html)
