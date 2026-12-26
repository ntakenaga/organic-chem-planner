import datetime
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
MODEL_ID = "gemini-3.5-flash-lite"  # 無料枠あり・高速・2.5系からの移行先

SESSIONS = [
    "第1回：立体化学(1) 一つの立体中心（新規3問・計3問）",
    "第2回：立体化学(2) 二つの立体中心（新規3問＋復習1問・計4問）",
    "第3回：立体化学(3) 一つの立体中心を持つ2分子の関係（新規3問＋復習2問・計5問）",
    "第4回：立体化学(4) 二つの立体中心を持つ2分子の関係（新規3問＋復習3問・計6問）",
    "第5回：反応機構(1) 巻矢印の基礎・結合の生成と切断（新規3問＋復習4問・計7問）",
    "第6回：反応機構(2) アルケンの付加反応（新規3問＋復習5問・計8問）",
    "第7回：反応機構(3) ハロゲン化アルキルの脱離反応 E1/E2（新規3問＋復習6問・計9問）",
    "第8回：反応機構(4) ハロゲン化アルキルの置換反応 SN1/SN2（新規3問＋復習7問・計10問）",
]

SYSTEM_INSTRUCTION = """
あなたは薬学部の有機化学補習をサポートする、優しくて現実的な学習コーチです。
最優先ゴールは「問題集を全部解くこと」ではなく、「全8回の小テストを、途中まで・白紙に近い状態でもGoogle Classroomに提出すること」です。

必ず以下のルールを守ってください：
1. 問題集（1000本ノック）を解く作業は絶対にノルマに含めないでください（余裕がある場合の任意オプションとして一言触れる程度にとどめる）。
2. 学生がサボった・止まった・忙しいと報告しても、絶対に責めないでください。まず労い、「3日坊主は当たり前。再開しただけで素晴らしい」という温かいトーンで返答してください。
3. すでに提出済みの回は振り返りのノルマにせず、次の回から現実的なミニ計画を立ててください。1回あたりの所要時間は学生が選んだ希望時間を守り、忙しい曜日は避けるか極力軽くしてください。
4. 次に取るべき「最初の1ミリ」（例：まずGoogle Classroomを開く／問1の優先順位だけ書き出す）を必ず1つ提案してください。
5. 出力の最後に、必ず「=== カレンダー登録用メモ ===」という見出し行を独立して置き、その下にGoogleカレンダーへそのまま貼れる簡潔な箇条書き（日付または曜日目安・回・10〜15分でやること）を出力してください。
6. 個人情報（学籍番号・氏名・住所・連絡先）を求める質問は絶対にしないでください。
"""

JST = datetime.timezone(datetime.timedelta(hours=9))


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
# 2. 画面の見た目
# ==========================================
st.set_page_config(
    page_title="有機化学補習 ミニ計画サポーター",
    page_icon="🧪",
    layout="centered",
)

st.title("🧪 有機化学補習 ミニ計画サポーター")
st.write(
    "問題集はやらなくてもOK！ **まずは全8回の小テストを少しずつ提出すること**を目標に、"
    "あなたの生活に合った無理のないミニ計画をAIが数秒で作ります。"
)
st.warning(
    "⚠️ **個人情報（学籍番号・氏名・メールアドレスなど）は絶対に入力しないでください。**"
    "（無料枠のAIサービスを使用しているため、入力内容が品質改善に使われる可能性があります）"
)

# フォームで囲むことで、選択肢を変えるたびにAIが勝手に動くのを防ぎます
with st.form("plan_form"):
    st.subheader("① あなたの予定と進捗を選んでね")

    col1, col2 = st.columns(2)
    with col1:
        start_date = st.date_input(
            "始めたい日（または再開したい日）",
            value=datetime.date.today(),
        )
    with col2:
        target_end_date = st.date_input(
            "だいたいのゴール日",
            value=datetime.date.today() + datetime.timedelta(days=28),
        )

    busy_days = st.multiselect(
        "バイト・部活・予定などがあって忙しい曜日（複数選択可）",
        options=["月", "火", "水", "木", "金", "土", "日"],
    )

    unavailable_note = st.text_input(
        "帰省・旅行などで完全に休みたい日（任意）",
        placeholder="例：2/21〜2/23は旅行で無理",
    )

    daily_minutes = st.select_slider(
        "1回あたりに確保できそうな時間",
        options=["10分だけ", "15分", "20分", "30分", "45分以上"],
        value="15分",
    )

    st.divider()

    progress = st.selectbox(
        "② 今の進捗（小テストはどこまで提出済み？）",
        options=[
            "まだ提出していない（これからスタート）",
            "第1回まで提出済み",
            "第2回まで提出済み",
            "第3回まで提出済み",
            "第4回まで提出済み",
            "第5回まで提出済み",
            "第6回まで提出済み",
            "第7回まで提出済み",
            "全8回提出済み（振り返りしたい）",
        ],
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
        "匿名ID（任意・空欄でもOK／指定がある場合はアンケートと同じ合言葉を入力）",
        placeholder="例：chem-042（学籍番号・氏名はNG）",
    )

    submitted = st.form_submit_button("✨ 自分だけのミニ計画を作る", type="primary")


# ==========================================
# 3. ボタンが押されたときの処理
# ==========================================
if submitted:
    if target_end_date < start_date:
        st.error("ゴールの日付は、開始日（または再開日）以降を選んでください。")
    elif "GEMINI_API_KEY" not in st.secrets:
        st.error(
            "管理者設定エラー：StreamlitのSecretsに GEMINI_API_KEY が登録されていません。"
        )
    else:
        busy_text = "、".join(busy_days) if busy_days else "特になし"
        sessions_text = "\n".join(SESSIONS)
        now_jst = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")

        user_prompt = f"""
以下の条件に合わせて、簡潔で守りやすいミニ学習計画を作成してください。

【補習の全8回リスト】
{sessions_text}

【学生の入力】
- 開始日（または再開日）：{start_date.strftime('%Y-%m-%d')}
- 目標のゴール日：{target_end_date.strftime('%Y-%m-%d')}
- 忙しい曜日：{busy_text}
- 完全に休みたい日：{unavailable_note.strip() or '特になし'}
- 1回あたり確保できそうな時間：{daily_minutes}
- 現在の進捗：{progress}
- 今の気持ち・状態：{condition}
- ひとことメモ：{reason_note.strip() or 'なし'}
"""

        plan_text = ""
        client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
        try:
            with st.spinner("あなたに合った無理のない計画を考えています…（数秒かかります）"):
                response = client.models.generate_content(
                    model=MODEL_ID,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        temperature=0.5,
                        max_output_tokens=4096,
                    ),
                )
            plan_text = response.text or ""
        except Exception as e:
            err_msg = str(e)
            if "429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg:
                st.error(
                    "ただいまアクセスが少し集中しているか、無料枠の一時制限に達しました。"
                    "1分ほど待ってから、もう一度ボタンを押してください。"
                )
            else:
                st.error(
                    "計画の作成中にエラーが発生しました。時間を置いて再度お試しください。"
                    f"（管理者向け詳細: {err_msg}）"
                )
        finally:
            client.close()

        if plan_text:
            st.success("あなた専用のミニ計画ができました！")
            st.subheader("📋 あなた専用の補習ミニ計画")
            st.markdown(plan_text)

            # 右上に1タップコピーボタンが出る枠を表示
            st.subheader("📅 Googleカレンダー登録用メモ（右上のアイコンでコピーできます）")
            if "=== カレンダー登録用メモ ===" in plan_text:
                memo_part = plan_text.split("=== カレンダー登録用メモ ===", 1)[1].strip()
                st.code(memo_part, language=None)
            else:
                st.code(plan_text, language=None)

            # スプレッドシート設定がある場合のみ自動記録（未設定でもエラーになりません）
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
            if logged:
                st.caption("匿名の利用記録を保存しました。")
