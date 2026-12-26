import datetime
import math
import streamlit as st
from google import genai
from google.genai import types

# スプレッドシート連携用（Secretsに設定を入れたときだけ自動で作動します）
try:
    import gspread
except ImportError:
    gspread = None

# ==========================================
# 1. 設定エリア（ここだけ書き換えれば使い回せます）
# ==========================================
MODEL_ID = "gemini-3.5-flash-lite"  # 無料枠あり・高速

# 1問あたりに区切る目安時間（分）。3分や4分にしたい場合はこの数字だけ変えればOKです。
MIN_PER_Q = 5

JST = datetime.timezone(datetime.timedelta(hours=9))
WEEKDAY_JP = ["月", "火", "水", "木", "金", "土", "日"]

TIME_OPTIONS = {
    "10分だけ": 10,
    "15分": 15,
    "20分": 20,
    "30分": 30,
    "45分以上": 45,
}

# ※表やカレンダーには単元名は出さず「第◯回 問x」だけを表示します。
#  stuck_hint はAIコーチング時のヒント作成にのみ内部で使用します（第7・8回を逆にする場合は入れ替えてください）。
SESSIONS = [
    {
        "num": 1,
        "total_q": 3,
        "stuck_hint": "置換基の優先順位の付け方や、R/S判定のどこで迷ったか",
    },
    {
        "num": 2,
        "total_q": 4,
        "stuck_hint": "置換基の優先順位や、2つある立体中心のどちらで判定に迷ったか",
    },
    {
        "num": 3,
        "total_q": 5,
        "stuck_hint": "2つの分子の関係を見分ける手順のどこで止まったか",
    },
    {
        "num": 4,
        "total_q": 6,
        "stuck_hint": "立体中心が複数ある分子どうしの関係や、置換基の優先順位で迷った箇所",
    },
    {
        "num": 5,
        "total_q": 7,
        "stuck_hint": "矢印をどこからどこへ書くか、または立体化学の優先順位・判定で迷った箇所",
    },
    {
        "num": 6,
        "total_q": 8,
        "stuck_hint": "反応の途中の形・矢印の向きや、これまでの立体化学の判定で迷った箇所",
    },
    {
        "num": 7,
        "total_q": 9,
        "stuck_hint": "どの水素や官能基に着目すればよいか、またはこれまでの立体化学・反応の考え方で止まった箇所",
    },
    {
        "num": 8,
        "total_q": 10,
        "stuck_hint": "反応後の立体構造の描き方・反応の進み方、またはこれまでの立体化学で迷った箇所",
    },
]

SYSTEM_INSTRUCTION = """
あなたは薬学部の有機化学補習をサポートする、優しくて現実的な学習コーチです。
学習スケジュール表そのものはアプリ側（Python）で正確に作成して表示済みなので、日付一覧・曜日・カレンダー用メモは絶対に出力しないでください。

必ず以下の教育方針を守ってください：
1. 強すぎる否定表現（「白紙はNG」「ダメ」など）や、逆に考えずに提出させる表現（「白紙でOK」「眺めるだけでOK」）はどちらも使わないでください。
2. 提出ルールは「完璧を目指さず時間で区切って取り組む。答えが最後まで分からなくても、考えた過程と『どこで手が止まったか』を言葉にしてGoogle Classroomに提出する」という前向きな表現で伝えてください。
3. 問題集（1000本ノック）はノルマに含めないでください。
4. 「新規問題・復習問題」という分類や、「立体化学(2) 二つの立体中心」のような細かい単元見出し、「CIP優先順位」「CIP順位則」といった学生に分かりにくい専門略語は使わないでください。優先順位に触れる場合は「置換基の優先順位」や「立体化学の優先順位」と言い換えてください。
5. 各回は前の回の内容も混ざる出題になっているため、1つのテーマだけに限定せず、問題番号（第◯回の問1〜）でシンプルに触れてください。
6. 多くの学生はiPadに書き込んで提出しますが、印刷した紙に書く人やノートに書く人もいます。「ノートに構造式を書き写す」「写真で撮って送る」などと特定のやり方に限定せず、自分のやり方で書き始められる表現（例：iPad・印刷した紙・ノートで問題を開き、印や一言メモを書き込む）を使ってください。
7. 学生がサボった・止まった・忙しいと報告しても、絶対に責めないでください。まず労い、「予定が崩れたら何度でも立て直せば大丈夫」という温かいトーンで返答してください。
8. 個人情報（学籍番号・氏名・メールアドレスなど）を求める質問は絶対にしないでください。

出力はスマホで読みやすいよう全体300〜450文字程度にまとめ、次の3見出しだけを使ってください：
### コーチからのひとこと
（2〜3文で労いと励まし。休みたい日のメモがあれば軽く配慮する）

### 次にやる回で「手が止まったとき」の書き方ヒント
（指定された次の回に合わせ、提出時に書ける具体的な「困りごとの言語化」例文を箇条書き2つ。「置換基の優先順位」など平易な言葉だけを使うこと）

### 今日すぐできる「最初の1ミリ」
（タイマーを区切って、iPad・印刷した紙・ノートなど自分のやり方で第◯回の問1を開き、実際に手やペンを動かして印や一言メモを書き込む小さな行動を1つ。「ノートに書き写す」と限定しないこと）
"""


# ==========================================
# 2. 正確なスケジュール計算ロジック（Python側）
# ==========================================
def split_items(items: list[int], num_slots: int) -> list[list[int]]:
    q, r = divmod(len(items), num_slots)
    chunks = []
    idx = 0
    for i in range(num_slots):
        size = q + (1 if i < r else 0)
        chunks.append(items[idx : idx + size])
        idx += size
    return chunks


def make_session_tasks(session: dict, num_slots: int) -> list[tuple[str, str, int, bool]]:
    """(q_label, task_text, slot_mins, is_submit) のリストを返す。"""
    q_nums = list(range(1, session["total_q"] + 1))
    groups = split_items(q_nums, num_slots)

    tasks = []
    for i, grp in enumerate(groups):
        q_label = f"問{grp[0]}" if len(grp) == 1 else f"問{grp[0]}〜問{grp[-1]}"
        slot_mins = len(grp) * MIN_PER_Q
        is_submit = i == len(groups) - 1
        text = f"第{session['num']}回の{q_label}に取り組む"
        tasks.append((q_label, text, slot_mins, is_submit))
    return tasks


def build_schedule(
    remaining: list[dict],
    start_date: datetime.date,
    end_date: datetime.date,
    busy_days: list[str],
    slot_min: int,
) -> tuple[list[dict], str, str]:
    """(スケジュール配列, 注意メッセージ, エラーメッセージ) を返す。"""
    if len(busy_days) == 7:
        return [], "", "すべての曜日が「忙しい曜日」に選ばれています。最低1つは空いている曜日を残してください。"

    available_dates = []
    cur = start_date
    while cur <= end_date:
        if WEEKDAY_JP[cur.weekday()] not in busy_days:
            available_dates.append(cur)
        cur += datetime.timedelta(days=1)

    if len(available_dates) == 0:
        return [], "", "選択した期間に、忙しい曜日以外の日がありません。ゴール日を延ばすか曜日設定を見直してください。"

    if len(available_dates) < len(remaining):
        check = start_date
        found = 0
        while found < len(remaining):
            if WEEKDAY_JP[check.weekday()] not in busy_days:
                found += 1
                if found == len(remaining):
                    break
            check += datetime.timedelta(days=1)
        return (
            [],
            "",
            f"残り{len(remaining)}回に対して、選択期間で使える日が{len(available_dates)}日しかありません。"
            f"ゴール日を {check.strftime('%Y/%m/%d')}({WEEKDAY_JP[check.weekday()]}) 以降に延ばすか、忙しい曜日を見直してください。",
        )

    # 合計問題数 × 1問あたりの区切り時間 と、希望時間から分割枠数を計算
    slots = [
        max(1, min(s["total_q"], math.ceil((s["total_q"] * MIN_PER_Q) / slot_min)))
        for s in remaining
    ]

    notice = ""
    if sum(slots) > len(available_dates):
        while sum(slots) > len(available_dates):
            candidates = [i for i, n in enumerate(slots) if n > 1]
            if not candidates:
                break
            pick = min(
                candidates,
                key=lambda i: (remaining[i]["total_q"] * MIN_PER_Q) / (slots[i] - 1),
            )
            slots[pick] -= 1
        total_est = sum(s["total_q"] * MIN_PER_Q for s in remaining)
        avg_min = math.ceil(total_est / len(available_dates))
        notice = (
            f"この期間・曜日で使える日は {len(available_dates)}日 です。"
            f"希望の「1枠{slot_min}分」より少しタイトなため、1枠あたり平均約{avg_min}分のペースに調整しました"
            "（もっと短く分けたい場合は、ゴール日を延ばして作り直してください）。"
        )

    total_slots = sum(slots)
    if total_slots == 1:
        chosen_dates = [available_dates[0]]
    else:
        n_avail = len(available_dates)
        chosen_dates = [
            available_dates[round(i * (n_avail - 1) / (total_slots - 1))]
            for i in range(total_slots)
        ]

    schedule_items = []
    pos = 0
    for s, n in zip(remaining, slots):
        tasks = make_session_tasks(s, n)
        for q_label, task_text, slot_mins, is_submit in tasks:
            d = chosen_dates[pos]
            pos += 1
            submit_tag = "【提出】" if is_submit else ""
            schedule_items.append(
                {
                    "date": d,
                    "date_str": f"{d.month}/{d.day}({WEEKDAY_JP[d.weekday()]})",
                    "num": s["num"],
                    "q_label": q_label,
                    "short_label": f"第{s['num']}回 {q_label}{submit_tag}",
                    "minutes": slot_mins,
                    "task_text": task_text,
                    "is_submit": is_submit,
                }
            )

    return schedule_items, notice, ""


def escape_ics(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def build_ics(schedule_items: list[dict]) -> bytes:
    """Googleカレンダー・iPhoneカレンダーに取り込める .ics ファイルを生成する。"""
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Meijo Chem Planner//JP",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for idx, item in enumerate(schedule_items, start=1):
        dt_start = item["date"].strftime("%Y%m%d")
        dt_end = (item["date"] + datetime.timedelta(days=1)).strftime("%Y%m%d")
        summary = f"【有機化学補習】{item['short_label']}（目安{item['minutes']}分）"
        if item["is_submit"]:
            desc = (
                f"{item['task_text']} → 途中でも「どこで手が止まったか」を言葉にして提出する（目安{item['minutes']}分）。\n"
                "※iPad・印刷した紙・ノートのどれで取り組んでもOK。"
            )
        else:
            desc = (
                f"{item['task_text']}（目安{item['minutes']}分）。\n"
                "考えた過程や迷った箇所をそのまま残しておこう（iPad・印刷した紙・ノートのどれでもOK）。"
            )
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:chem-plan-{dt_start}-{idx}@meijo-chem-planner",
                f"DTSTAMP:{now_utc}",
                f"DTSTART;VALUE=DATE:{dt_start}",
                f"DTEND;VALUE=DATE:{dt_end}",
                f"SUMMARY:{escape_ics(summary)}",
                f"DESCRIPTION:{escape_ics(desc)}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def save_log_to_sheets(row_data: list) -> tuple[bool, str]:
    """SecretsにGoogleスプレッドシート設定がある場合のみ1行追記する。"""
    if gspread is None:
        return False, "gspread未インストールのためスキップ"
    if "gcp_service_account" not in st.secrets or "SPREADSHEET_ID" not in st.secrets:
        return False, "スプレッドシート未設定のためスキップ"

    try:
        creds_dict = dict(st.secrets["gcp_service_account"])
        gc = gspread.service_account_from_dict(creds_dict)
        sh = gc.open_by_key(st.secrets["SPREADSHEET_ID"])
        ws = sh.sheet1
        ws.append_row(row_data, value_input_option="USER_ENTERED")
        return True, "ログを保存しました"
    except Exception as e:
        return False, f"ログ保存エラー（計画表示には影響なし）: {e}"


# ==========================================
# 3. 画面の見た目
# ==========================================
st.set_page_config(
    page_title="有機化学補習 計画サポーター",
    page_icon="🧪",
    layout="centered",
)

st.title("🧪 有機化学補習 計画サポーター")
st.info(
    "**このアプリの使い方**\n"
    "- **基本はスタート時に1回だけ**使って、全8回分の予定をカレンダーに入れます（毎日開く必要はありません）。\n"
    "- **予定が崩れた・サボった・忙しくなったとき**だけ、もう一度開いて残りの回を作り直してください。\n"
    f"- 完璧は目指さず、**1問{MIN_PER_Q}分を目安に時間で区切ってOK**。答えが最後まで分からなくても、**考えた過程と『どこで手が止まったか』を言葉にして提出**すれば大丈夫です（iPad・印刷した紙・ノートどれでもOK。問題集は余裕がある人だけでOK）。"
)

today_jst = datetime.datetime.now(JST).date()

with st.form("plan_form"):
    st.subheader("① あなたの予定と進捗を選んでね")

    col1, col2 = st.columns(2)
    with col1:
        start_date = st.date_input(
            "始めたい日（または再開したい日）",
            value=today_jst,
        )
    with col2:
        target_end_date = st.date_input(
            "だいたいのゴール日",
            value=today_jst + datetime.timedelta(days=35),
        )

    busy_days = st.multiselect(
        "バイト・部活・予定などがあって忙しい曜日（複数選択可）",
        options=WEEKDAY_JP,
    )

    unavailable_note = st.text_input(
        "帰省・旅行などで休みたい日のメモ（任意・スケジュール上は該当日だけ手動でずらしてOK）",
        placeholder="例：2/21〜2/23は旅行で無理",
    )

    daily_minutes = st.select_slider(
        "1枠あたりに確保できそうな時間（長い回は自動で複数日に分けます）",
        options=list(TIME_OPTIONS.keys()),
        value="15分",
    )

    st.divider()

    progress_options = [
        "まだ提出していない（これからスタート）",
        "第1回まで提出済み",
        "第2回まで提出済み",
        "第3回まで提出済み",
        "第4回まで提出済み",
        "第5回まで提出済み",
        "第6回まで提出済み",
        "第7回まで提出済み",
        "全8回提出済み（振り返りしたい）",
    ]
    progress = st.selectbox(
        "② 今の進捗（小テストはどこまで提出済み？）",
        options=progress_options,
    )

    condition = st.radio(
        "今の気持ち・状態",
        options=[
            "これからやってみる！",
            "だいたい順調",
            "ちょっとサボってしまった（やり直したい）",
            "忙しくて止まっている",
            "やる気が出ない・気が重い",
        ],
    )

    reason_note = st.text_area(
        "ひとことメモ・止まった理由（任意）",
        placeholder="例：バイトのシフトが増えた／問1の優先順位で止まった",
        height=80,
    )
    st.caption(
        "※ひとことメモ（自由記述欄）には、氏名・学籍番号・メールアドレスなどの個人情報は入力しないでください。"
    )

    # ※この匿名ID（anon_id）はGemini APIには送信されず、スプレッドシート記録にのみ使われます。
    anon_id = st.text_input(
        "アンケートと共通の合言葉（匿名ID・任意）",
        placeholder="例：1024AB（事前・事後アンケートと同じ合言葉があれば入力）",
    )

    submitted = st.form_submit_button("✨ 自分だけの計画を作る", type="primary")


# ==========================================
# 4. ボタンが押されたときの処理
# ==========================================
if submitted:
    done_count = progress_options.index(progress)
    remaining = [s for s in SESSIONS if s["num"] > done_count]
    slot_min = TIME_OPTIONS[daily_minutes]

    if target_end_date < start_date:
        st.session_state.pop("last_result", None)
        st.error("ゴールの日付は、開始日（または再開日）以降を選んでください。")
    elif "GEMINI_API_KEY" not in st.secrets:
        st.session_state.pop("last_result", None)
        st.error(
            "管理者設定エラー：StreamlitのSecretsに GEMINI_API_KEY が登録されていません。"
        )
    else:
        schedule_items = []
        notice = ""
        err_schedule = ""
        if remaining:
            schedule_items, notice, err_schedule = build_schedule(
                remaining=remaining,
                start_date=start_date,
                end_date=target_end_date,
                busy_days=busy_days,
                slot_min=slot_min,
            )

        if err_schedule:
            st.session_state.pop("last_result", None)
            st.error(err_schedule)
        else:
            busy_text = "、".join(busy_days) if busy_days else "特になし"
            now_jst = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")

            if remaining:
                next_s = remaining[0]
                next_info = (
                    f"第{next_s['num']}回（全{next_s['total_q']}問）\n"
                    f"つまずきやすい点：{next_s['stuck_hint']}"
                )
            else:
                next_info = "全8回提出済み（お祝いと、今後の復習に向けた温かい一言をお願いします）"

            # ※匿名ID（anon_id）はここには含めず、Gemini APIには送りません
            user_prompt = f"""
以下の学生の入力に合わせて、コーチングメッセージを作成してください。

- 現在の進捗：{progress}
- 次に着手する回：
{next_info}
- 1枠あたりの希望時間：{daily_minutes}（1問{MIN_PER_Q}分を目安に区切る方針）
- 忙しい曜日：{busy_text}
- 休みたい日メモ：{unavailable_note.strip() or '特になし'}
- 今の気持ち・状態：{condition}
- ひとことメモ：{reason_note.strip() or 'なし'}
"""

            coach_text = ""
            client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
            try:
                with st.spinner("あなたへのアドバイスを準備しています…（数秒かかります）"):
                    response = client.models.generate_content(
                        model=MODEL_ID,
                        contents=user_prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_INSTRUCTION,
                            temperature=0.5,
                            max_output_tokens=2048,
                        ),
                    )
                coach_text = response.text or ""
            except Exception as e:
                err_msg = str(e)
                if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                    st.error(
                        "ただいまアクセスが少し集中しているか、無料枠の一時制限に達しました。"
                        "1分ほど待ってから、もう一度ボタンを押してください。"
                    )
                else:
                    st.error(
                        "アドバイスの作成中にエラーが発生しました。時間を置いて再度お試しください。"
                        f"（管理者向け詳細: {err_msg}）"
                    )
            finally:
                client.close()

            memo_text = "\n".join(
                f"- {it['date_str']} {it['short_label']}（目安{it['minutes']}分）"
                for it in schedule_items
            )
            ics_bytes = build_ics(schedule_items) if schedule_items else b""

            st.session_state["last_result"] = {
                "notice": notice,
                "schedule_items": schedule_items,
                "memo_text": memo_text,
                "ics_bytes": ics_bytes,
                "coach_text": coach_text,
                "done_count": done_count,
            }

            row_data = [
                now_jst,
                anon_id.strip() or "no_id",
                start_date.strftime("%Y-%m-%d"),
                target_end_date.strftime("%Y-%m-%d"),
                busy_text,
                daily_minutes,
                progress,
                condition,
                reason_note.strip(),
                MODEL_ID,
            ]
            logged, log_msg = save_log_to_sheets(row_data)
            print(f"[LOG] {log_msg}", flush=True)
            st.session_state["last_result"]["logged"] = logged


# ==========================================
# 5. 結果の表示
# ==========================================
if "last_result" in st.session_state:
    res = st.session_state["last_result"]
    st.success("あなた専用の計画ができました！（スクショして残しておくのもおすすめです）")

    if res["coach_text"]:
        st.subheader("💬 あなたへのコーチング")
        st.markdown(res["coach_text"])

    if res["schedule_items"]:
        st.subheader("🗓 あなた専用のミニ計画表")
        if res["notice"]:
            st.info(res["notice"])

        st.caption(
            f"※第1回から順に「提出」まで終えてから次の回に進みます（1問{MIN_PER_Q}分を目安に区切ってOK）。"
        )

        table_lines = [
            "| 日付 | やること | 提出 | 目安 |",
            "| :--- | :--- | :--- | :--- |",
        ]
        for it in res["schedule_items"]:
            submit_cell = "**提出**" if it["is_submit"] else "－"
            table_lines.append(
                f"| {it['date_str']} | {it['task_text']} | {submit_cell} | 約{it['minutes']}分 |"
            )
        st.markdown("\n".join(table_lines))

        st.subheader("📅 カレンダーへの入れ方（どちらかやりやすい方でOK）")
        st.write("**方法A：カレンダーファイルで一括登録する**")
        st.download_button(
            label="📥 カレンダー用ファイル（.ics）をダウンロード",
            data=res["ics_bytes"],
            file_name="chem_remediation_plan.ics",
            mime="text/calendar",
        )
        st.caption(
            "・iPhone / Mac：ダウンロードしたファイルを開くと「カレンダーに追加」で全予定を一括登録できます。\n"
            "・Googleカレンダー（PC）：右上の歯車「設定」→「インポートとエクスポート」→ ファイルを選択して「インポート」。"
        )

        st.write("**方法B：メモ帳やスマホのリマインダーに貼る（右上のアイコンでコピー）**")
        st.code(res["memo_text"], language=None)
    elif res["done_count"] == 8:
        st.balloons()
        st.write("全8回の提出完了、本当にお疲れさまでした！気になる回があればいつでも見返してください。")

    if res.get("logged"):
        st.caption("匿名の利用記録を保存しました。")
