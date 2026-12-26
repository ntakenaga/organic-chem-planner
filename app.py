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

JST = datetime.timezone(datetime.timedelta(hours=9))
WEEKDAY_JP = ["月", "火", "水", "木", "金", "土", "日"]

TIME_OPTIONS = {
    "10分だけ": 10,
    "15分": 15,
    "20分": 20,
    "30分": 30,
    "45分以上": 45,
}

# ※論文Table 2・5年後期要項の順番（⑦脱離 E1/E2、⑧置換 SN1/SN2）に揃えています。
#  春休み要項で⑦置換・⑧脱離にする場合は、7番と8番のブロックを入れ替えてください。
SESSIONS = [
    {
        "num": 1,
        "title": "立体化学(1) 一つの立体中心",
        "new_q": 3,
        "review_q": 0,
        "total_q": 3,
        "est_min": 20,
        "stuck_hint": "CIP優先順位の付け方、またはR/S判定のどこで迷ったか",
    },
    {
        "num": 2,
        "title": "立体化学(2) 二つの立体中心",
        "new_q": 3,
        "review_q": 1,
        "total_q": 4,
        "est_min": 25,
        "stuck_hint": "2つある立体中心のどちらで番号付けや立体配置に迷ったか",
    },
    {
        "num": 3,
        "title": "立体化学(3) 一つの立体中心の2分子の関係",
        "new_q": 3,
        "review_q": 2,
        "total_q": 5,
        "est_min": 30,
        "stuck_hint": "同一分子・鏡像異性体などの判定のどこで判断が止まったか",
    },
    {
        "num": 4,
        "title": "立体化学(4) 二つの立体中心の2分子の関係",
        "new_q": 3,
        "review_q": 3,
        "total_q": 6,
        "est_min": 35,
        "stuck_hint": "ジアステレオマーやメソ体の見分け方で迷った箇所",
    },
    {
        "num": 5,
        "title": "反応機構(1) 巻矢印の基礎・結合の生成と切断",
        "new_q": 3,
        "review_q": 4,
        "total_q": 7,
        "est_min": 40,
        "stuck_hint": "矢印をどこ（どの電子対・結合）からどこへ動かすかで止まったか",
    },
    {
        "num": 6,
        "title": "反応機構(2) アルケンの付加反応",
        "new_q": 3,
        "review_q": 5,
        "total_q": 8,
        "est_min": 45,
        "stuck_hint": "中間体や付加する位置（位置選択性など）のどこで迷ったか",
    },
    {
        "num": 7,
        "title": "反応機構(3) 脱離反応 E1/E2",
        "new_q": 3,
        "review_q": 6,
        "total_q": 9,
        "est_min": 50,
        "stuck_hint": "どの水素を引き抜くか・E1とE2のどちらになるかで止まったか",
    },
    {
        "num": 8,
        "title": "反応機構(4) 置換反応 SN1/SN2",
        "new_q": 3,
        "review_q": 7,
        "total_q": 10,
        "est_min": 55,
        "stuck_hint": "背面攻撃や立体反転の描き方・SN1とSN2の見極めで迷った箇所",
    },
]

SYSTEM_INSTRUCTION = """
あなたは薬学部の有機化学補習をサポートする、優しくて現実的な学習コーチです。
学習スケジュール表そのものはアプリ側（Python）で正確に作成して表示済みなので、日付一覧・曜日・カレンダー用メモは絶対に出力しないでください。

必ず以下の教育方針を守ってください：
1. 「白紙でOK」「白紙でも提出」「問題を解かずに眺めるだけでOK」といった表現は絶対に使わないでください。
2. 正しい提出ルールは「最終的な正解までたどり着かなくてよい。ただし、どこまで考えたか（途中過程）と『何が分からず、どこで手が止まったのか』を言葉で書いてGoogle Classroomに提出する」です。
3. 問題集（1000本ノック）はノルマに含めないでください。
4. 学生がサボった・止まった・忙しいと報告しても、絶対に責めないでください。まず労い、「予定が崩れたら何度でも立て直せば大丈夫」という温かいトーンで返答してください。
5. 個人情報（学籍番号・氏名・メールアドレスなど）を求める質問は絶対にしないでください。

出力はスマホで読みやすいよう全体300〜450文字程度にまとめ、次の3見出しだけを使ってください：
### コーチからのひとこと
（2〜3文で労いと励まし。休みたい日のメモがあれば軽く配慮する）

### 次にやる回で「手が止まったとき」の書き方ヒント
（指定された次の回に合わせ、提出時に書ける具体的な「困りごとの言語化」例文を箇条書き2つ）

### 今日すぐできる「最初の1ミリ」
（眺めるだけではなく、実際にノートやペンを使って最初の1問に着手する小さな行動を1つ）
"""


# ==========================================
# 2. 正確なスケジュール計算ロジック（Python側）
# ==========================================
def format_q_group(group: list[str]) -> str:
    news = [int(x[2:]) for x in group if x.startswith("新規")]
    revs = [int(x[2:]) for x in group if x.startswith("復習")]
    parts = []
    if news:
        parts.append(
            f"新規{news[0]}" if len(news) == 1 else f"新規{news[0]}〜{news[-1]}"
        )
    if revs:
        parts.append(
            f"復習{revs[0]}" if len(revs) == 1 else f"復習{revs[0]}〜{revs[-1]}"
        )
    return "・".join(parts)


def split_items(items: list[str], num_slots: int) -> list[list[str]]:
    q, r = divmod(len(items), num_slots)
    chunks = []
    idx = 0
    for i in range(num_slots):
        size = q + (1 if i < r else 0)
        chunks.append(items[idx : idx + size])
        idx += size
    return chunks


def make_session_tasks(session: dict, num_slots: int) -> list[str]:
    new_items = [f"新規{i}" for i in range(1, session["new_q"] + 1)]
    rev_items = [f"復習{i}" for i in range(1, session["review_q"] + 1)]

    if num_slots == 1:
        if rev_items:
            return [
                f"新規1〜{session['new_q']}・復習1〜{session['review_q']}（計{session['total_q']}問）に挑戦"
                f" → 途中でも「どこで手が止まったか」を言葉にして第{session['num']}回を写真提出"
            ]
        return [
            f"新規1〜{session['new_q']}（計{session['total_q']}問）に挑戦"
            f" → 途中でも「どこで手が止まったか」を言葉にして第{session['num']}回を写真提出"
        ]

    if rev_items and len(rev_items) >= num_slots - 1:
        groups = [new_items] + split_items(rev_items, num_slots - 1)
    else:
        groups = split_items(new_items + rev_items, num_slots)

    tasks = []
    for i, grp in enumerate(groups):
        q_label = format_q_group(grp)
        if i == len(groups) - 1:
            tasks.append(
                f"{q_label}に挑戦 → 途中でも「どこで手が止まったか」を言葉にして第{session['num']}回を写真提出"
            )
        else:
            tasks.append(f"{q_label}に挑戦（考えた過程と迷った箇所をノートに残す）")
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
        # 最低限必要なゴール日を自動計算して案内する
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

    # 1回あたりの希望時間と各回の目安時間から、分割枠数を計算
    slots = [
        max(1, min(s["total_q"], math.ceil(s["est_min"] / slot_min)))
        for s in remaining
    ]

    notice = ""
    if sum(slots) > len(available_dates):
        while sum(slots) > len(available_dates):
            candidates = [i for i, n in enumerate(slots) if n > 1]
            if not candidates:
                break
            pick = min(
                candidates, key=lambda i: remaining[i]["est_min"] / (slots[i] - 1)
            )
            slots[pick] -= 1
        total_est = sum(s["est_min"] for s in remaining)
        avg_min = math.ceil(total_est / len(available_dates))
        notice = (
            f"この期間・曜日で使える日は {len(available_dates)}日 です。"
            f"希望の「1回{slot_min}分」より少しタイトなため、1枠あたり平均約{avg_min}分のペースに調整しました"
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
        per_min = max(10, round(s["est_min"] / n / 5) * 5)
        for part_idx, task_text in enumerate(tasks, start=1):
            d = chosen_dates[pos]
            pos += 1
            part_label = f"（{part_idx}/{n}）" if n > 1 else ""
            is_submit = part_idx == n
            schedule_items.append(
                {
                    "date": d,
                    "date_str": f"{d.month}/{d.day}({WEEKDAY_JP[d.weekday()]})",
                    "num": s["num"],
                    "title": s["title"],
                    "short_label": f"第{s['num']}回{part_label}{'【提出】' if is_submit else ''}",
                    "minutes": per_min,
                    "task_text": task_text,
                    "is_submit": is_submit,
                    "counts": f"新規{s['new_q']}問・復習{s['review_q']}問（計{s['total_q']}問）",
                }
            )

    return schedule_items, notice, ""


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
        desc = (
            f"{item['title']}（{item['counts']}）\\n"
            f"{item['task_text']}\\n"
            "※白紙はNG。答えが最後まで分からなくても、考えた過程と「どこで手が止まったか」を言葉にして提出しよう。"
        )
        summary = summary.replace(",", "\\,").replace(";", "\\;")
        desc = desc.replace(",", "\\,").replace(";", "\\;")
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:chem-plan-{dt_start}-{idx}@meijo-chem-planner",
                f"DTSTAMP:{now_utc}",
                f"DTSTART;VALUE=DATE:{dt_start}",
                f"DTEND;VALUE=DATE:{dt_end}",
                f"SUMMARY:{summary}",
                f"DESCRIPTION:{desc}",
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
    "- ゴールは「正解すること」ではなく、**考えた過程と『どこで手が止まったか』を言葉にして提出すること**です（白紙はNG。問題集は余裕がある人だけでOK）。"
)
st.warning(
    "⚠️ **個人情報（学籍番号・氏名・メールアドレスなど）は絶対に入力しないでください。**"
    "（無料枠のAIサービスを使用しているため、入力内容が品質改善に使われる可能性があります）"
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
        "ひとことメモ・止まった理由（任意・本名や学籍番号は書かないでね）",
        placeholder="例：バイトのシフトが増えた／問1の優先順位で止まった",
        height=80,
    )

    anon_id = st.text_input(
        "匿名ID（任意・普段は空欄のままでOK／アンケートで指定があった場合のみ入力）",
        placeholder="例：chem-042（学籍番号・氏名はNG）",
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
                    f"第{next_s['num']}回：{next_s['title']}"
                    f"（新規{next_s['new_q']}問＋復習{next_s['review_q']}問・計{next_s['total_q']}問）\n"
                    f"よくあるつまずき：{next_s['stuck_hint']}"
                )
            else:
                next_info = "全8回提出済み（お祝いと、今後の復習に向けた温かい一言をお願いします）"

            user_prompt = f"""
以下の学生の入力に合わせて、コーチングメッセージを作成してください。

- 現在の進捗：{progress}
- 次に着手する回：
{next_info}
- 1枠あたりの希望時間：{daily_minutes}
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
                f"- {it['date_str']} {it['short_label']}｜{it['title']}：{it['task_text']}（目安{it['minutes']}分）"
                for it in schedule_items
            )
            ics_bytes = build_ics(schedule_items) if schedule_items else b""

            # ダウンロードボタンを押しても結果が消えないように保存しておく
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
# 5. 結果の表示（フォームの外に置くことでダウンロード後も消えません）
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

        st.caption("※第1回から順に【提出】まで終えてから、次の回に進みます。長い回は「新規」「復習」で複数日に分けています。")

        # Markdown表で日付・回・やることを見やすく表示
        table_lines = [
            "| 日付 | 回 | やること | 目安 |",
            "| :--- | :--- | :--- | :--- |",
        ]
        for it in res["schedule_items"]:
            table_lines.append(
                f"| {it['date_str']} | **{it['short_label']}** | {it['title']}：{it['task_text']} | 約{it['minutes']}分 |"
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
