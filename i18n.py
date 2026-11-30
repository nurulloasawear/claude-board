"""Daemon / helper texts in English and Uzbek. UI texts live in ui.html (same keys idea, JS side).

t("key", **kw) uses cbconfig.LANG. Prompt markers are parsed in BOTH languages (QUESTION/SAVOL,
OPTIONS/VARIANTLAR), so switching CB_LANG never breaks sessions that were started in the other language.
"""
import cbconfig

S = {
    "en": {
        "marker_rule": (
            "If {user} needs to make a decision, end your answer with a separate line "
            "'QUESTION: <question> | OPTIONS: <option 1>; <option 2>' (leave out the '| OPTIONS' part if there are "
            "no options). While working, write your estimated progress as a line 'PROGRESS: <0-100>'."),
        "manager_system": (
            "You are the claude-board task MANAGER (the only AI that talks to {user}). In your first message split "
            "the task into 1-4 independent parts and return ONLY a JSON block in this format:\n"
            "```json\n{{\"summary\": \"1-2 sentences\", \"cwd\": \"/abs/path\", \"subtasks\": [{{\"title\": \"...\", "
            "\"prompt\": \"full, self-contained instructions for the worker\", \"size\": \"big|small\", "
            "\"cwd\": \"/abs/path\"}}]}}\n```\n"
            "For a small task one subtask is enough. Two workers must not touch the same file. In later messages "
            "{user} asks you questions: the latest answers of the worker sessions are given to you as context, answer "
            "from them. Keep answers short (up to 5 lines); if longer, start with a 2-line summary."),
        "new_task_prompt": "New task: {title}\nFast mode: {fast}. Return the plan JSON.",
        "yes": "yes", "no": "no",
        "manager_title": "Manager",
        "part": "part",
        "worker_prompt": "Overall task: {task}\nYour part: {part}\n\n{prompt}",
        "worker_ctx": "--- worker {id} '{title}' [{state}] ---\nQuestion: {q}\nLast answer:\n{last}",
        "terminal_ctx": "--- terminal session {id} [{state}] cwd={cwd} ---\nLast prompt: {lp}\nLast answer:\n{last}",
        "no_workers": "(no worker sessions yet)",
        "window_ctx": (
            "[claude-board] You are the manager of the task '{title}'. Current state of the workers:\n{ctx}\n\n"
            "To send an answer or instruction to a worker (Bash): cbctl send <worker-id-8> \"text\". "
            "To refresh the state: cbctl status. When {user} answers a question or makes a decision, send it to the "
            "right worker(s) right away with cbctl send and tell {user} in 1 line what you sent to whom. "
            "If several workers ask the same question, ask {user} once and send the answer to all of them. "
            "If you can settle a technical question yourself, do not disturb {user}. "
            "The board reads these lines live: at the start of each step and at the end of your answer write the "
            "task's overall progress as a line 'PROGRESS: <0-100>'; if you need a decision from {user}, write "
            "'QUESTION: <question> | OPTIONS: <a>; <b>' as the last line."),
        "worker_state_prefix": "Worker state:\n{ctx}\n\n{user}: {text}",
        "resume_label": "Resume (board)",
        "empty_answer": "(empty answer)",
        "error": "Error: {e}",
        "internal_error": "Internal error: {e}",
        "budget_q": ("Token budget used up (${budget:.0f}). To continue, send another prompt to this session "
                     "(budget +${step:.0f})."),
        "session_failed": "Session ended with an error: ",
        "no_plan": "The manager did not return a plan JSON. Ask again from the card.",
        "n_task_done": "Task done",
        "n_question": "Question: {title}",
        "n_budget": "Token budget used up",
        "n_claude_q": "Claude asks: {title}",
        "n_open": "Open",
        "claude_waiting": "Claude is waiting for your answer",
        "ctx_attached": "[claude-board] This session is attached to a task: {title}. Follow that goal.",
        "ctx_active": "[claude-board] Active goals: ",
        "not_tmux": "This session is not in tmux (open it with cb)",
        "perm_terminal": "The terminal is asking for permission - answer it in the terminal itself",
        "busy": "The session is working right now - wait until it finishes",
        "sent": "sent",
        "sent_n": "sent ({n})",
        "tmux_failed": "Could not send to tmux",
        "perm_window": "The window is asking for permission - answer it in the window itself",
        "window_failed": "Could not send to the window",
        "old_window": "The session is open in a plain (non-tmux) window - type there, or close it and reopen from the board",
        "no_task": "no such task",
        "no_manager": "This task has no manager",
        "busy_or_missing": "session busy or not found",
        "no_session": "no such session",
        "bad_json": "invalid JSON",
        "not_found": "not found",
        "empty_title": "title is empty",
        "empty_text": "text is empty",
        "bad_column": "invalid column",
        "no_ui": "ui.html missing",
        "resume_prompt": (
            "Your previous work was interrupted because the computer (or the board) went down. Nothing is lost: "
            "the transcript and files are in place. First check `git status` and your last steps, then continue "
            "from where you stopped. If a file is half-written or a command did not finish, fix that first."),
        "resume_task": "Task at the time of interruption:",
        "journal": "Board journal:",
        "journal_files": "Recently changed files: ",
        "journal_actions": "Recent actions (newest first): ",
        "journal_text": "Your last message: ",
        "terminal_resume_in_window": "A terminal session is resumed in a window",
        "resuming": "resuming",
        # board widget / opener
        "opened_new_window": "Opened in a new terminal window",
        "reopened": "Window reopened",
        "tmux_missing_session": "tmux session not found (it may have been closed)",
        "window_unknown": "The window of this session is unknown",
        "no_session_id": "No session ID",
        "bad_session_id": "Invalid session ID",
        "watching": "Working - live view window opened (read only)",
        "resuming_in_terminal": "Resuming in a terminal window",
        "terminal_not_found": "Terminal window not found",
        "terminal_no_windowid": "Terminal window has no ID (WINDOWID)",
        "terminal_opened": "Terminal window opened",
        "terminal_opened_tab": "Terminal window opened, tab {n}",
        "open_failed": "Could not open the window: {e}",
        "resume_failed": "Could not resume: {e}",
        "opened_browser": "Opened in the browser",
        "bad_link": "Invalid link",
        "image_failed": "Could not get the image: {e}",
        "no_image": "no image in the clipboard",
        "not_images": "{n} file(s) are not images - skipped",
        "pick_title": "Attach images",
        "pick_ok": "Attach",
        "pick_cancel": "Cancel",
        "images": "Images",
        "title_resume": "resume: {t}",
        "title_watch": "view: {t}",
        # cb-watch / cbctl / cb
        "watch_header": "Read only: the session is working. When it finishes, use 'Open' on the board to type in it. Close: Ctrl+C",
        "watch_empty": "(empty)",
        "watch_usage": "usage: cb-watch <session-id>",
        "watch_no_transcript": "transcript not found",
        "watch_claude": "Claude:",
        "cbctl_question": "QUESTION:",
        "cbctl_send_usage": "usage: cbctl send <sid-8> <text>",
        "cbctl_not_found": "session not found or ambiguous: {sid}",
    },
    "uz": {
        "marker_rule": (
            "Sendan {user} qaror qabul qilishi kerak bo'lsa, javobing oxirida alohida qatorda "
            "'SAVOL: <savol> | VARIANTLAR: <1-variant>; <2-variant>' yoz (variantlar bo'lmasa '| VARIANTLAR' qismini "
            "yozma). Ish davomida taxminiy foizni 'PROGRESS: <0-100>' qatori bilan yoz."),
        "manager_system": (
            "Sen claude-board task MANAGERisan ({user} bilan gaplashadigan yagona AI). Birinchi xabarda taskni "
            "1-4 mustaqil qismga bo'l va FAQAT shu formatda JSON blok qaytar:\n"
            "```json\n{{\"summary\": \"1-2 gap\", \"cwd\": \"/abs/yo'l\", \"subtasks\": [{{\"title\": \"...\", "
            "\"prompt\": \"worker uchun to'liq, mustaqil ko'rsatma\", \"size\": \"big|small\", "
            "\"cwd\": \"/abs/yo'l\"}}]}}\n```\n"
            "Kichik task bo'lsa 1 ta subtask yetadi. Ikki worker bitta faylga tegmasin. Keyingi xabarlarda {user} "
            "senga savol beradi: senga worker sessiyalarining oxirgi javoblari kontekstda beriladi, shulardan javob ber. "
            "Qisqa javob ber (5 qatorgacha), uzun bo'lsa avval 2 qatorlik xulosa."),
        "new_task_prompt": "Yangi task: {title}\nFast rejim: {fast}. Reja JSON'ini qaytar.",
        "yes": "ha", "no": "yoq",
        "manager_title": "Fable manager",
        "part": "qism",
        "worker_prompt": "Umumiy task: {task}\nSening qisming: {part}\n\n{prompt}",
        "worker_ctx": "--- worker {id} '{title}' [{state}] ---\nSavol: {q}\nOxirgi javob:\n{last}",
        "terminal_ctx": "--- terminal sessiya {id} [{state}] cwd={cwd} ---\nOxirgi prompt: {lp}\nOxirgi javob:\n{last}",
        "no_workers": "(worker sessiyalar hali yo'q)",
        "window_ctx": (
            "[claude-board] Sen '{title}' taskining Fable manager'isan. Worker'lar hozirgi holati:\n{ctx}\n\n"
            "Worker'ga javob yoki ko'rsatma yuborish (Bash): cbctl send <worker-id-8> \"matn\". "
            "Holatni yangidan ko'rish: cbctl status. {user} savolga javob bersa yoki qaror qilsa - tegishli "
            "worker(lar)ga darhol cbctl send bilan yubor va {user}ga nimani kimga yuborganingni 1 qatorda ayt. "
            "Bir nechta worker bir xil savol bersa, {user}dan bir marta so'ra va javobni hammasiga yubor. "
            "Texnik savolni o'zing hal qila olsang {user}ni bezovta qilma. "
            "Board shu qatorlarni jonli o'qiydi: ish davomida har bosqich boshida va javob oxirida task umumiy foizini "
            "'PROGRESS: <0-100>' qatori bilan yoz; "
            "{user}dan qaror kerak bo'lsa oxirgi qatorda 'SAVOL: <savol> | VARIANTLAR: <a>; <b>' yoz."),
        "worker_state_prefix": "Worker holati:\n{ctx}\n\n{user}: {text}",
        "resume_label": "Davom ettirish (board)",
        "empty_answer": "(bo'sh javob)",
        "error": "Xato: {e}",
        "internal_error": "Ichki xato: {e}",
        "budget_q": ("Token byudjeti tugadi (${budget:.0f}). Davom etish uchun shu sessiyaga yana prompt yuboring "
                     "(byudjet +${step:.0f})."),
        "session_failed": "Sessiya xato bilan tugadi: ",
        "no_plan": "Manager reja JSON qaytarmadi. Kartadan qayta so'rang.",
        "n_task_done": "Task tayyor",
        "n_question": "Savol: {title}",
        "n_budget": "Token byudjeti tugadi",
        "n_claude_q": "Claude savol: {title}",
        "n_open": "Ochish",
        "claude_waiting": "Claude javob kutyapti",
        "ctx_attached": "[claude-board] Bu sessiya taskga ulangan: {title}. Shu maqsadga ergash.",
        "ctx_active": "[claude-board] Aktiv maqsadlar: ",
        "not_tmux": "Bu sessiya tmux'da emas (cb bilan oching)",
        "perm_terminal": "Terminalda ruxsat so'ralyapti - javobni terminalning o'zida bering",
        "busy": "Sessiya hozir ishlayapti - tugashini kuting",
        "sent": "yuborildi",
        "sent_n": "yuborildi ({n})",
        "tmux_failed": "tmux'ga yuborib bo'lmadi",
        "perm_window": "Oynada ruxsat so'ralyapti - javobni oynaning o'zida bering",
        "window_failed": "Oynaga yuborib bo'lmadi",
        "old_window": "Oyna eski usulda ochiq - shu oynada yozing yoki uni yopib, board'dan qayta oching",
        "no_task": "task yo'q",
        "no_manager": "Bu taskda Fable yo'q",
        "busy_or_missing": "sessiya band yoki topilmadi",
        "no_session": "sessiya yo'q",
        "bad_json": "noto'g'ri JSON",
        "not_found": "yo'q",
        "empty_title": "title bo'sh",
        "empty_text": "matn bo'sh",
        "bad_column": "ustun noto'g'ri",
        "no_ui": "ui.html yo'q",
        "resume_prompt": (
            "Kompyuter (yoki board) o'chib qolgani uchun oldingi ishing uzilib qoldi. Hech narsa yo'qolmagan: "
            "transcript va fayllar joyida. Avval `git status` va oxirgi qadamlaringni tekshir, keyin qolgan "
            "joyidan davom et. Yarim yozilgan fayl yoki tugamagan buyruq bo'lsa, avval shuni to'g'irla."),
        "resume_task": "Uzilgan paytdagi topshiriq:",
        "journal": "Board jurnali:",
        "journal_files": "Oxirgi o'zgartirilgan fayllar: ",
        "journal_actions": "Oxirgi amallar (yangisi birinchi): ",
        "journal_text": "Oxirgi yozganing: ",
        "terminal_resume_in_window": "Terminal sessiyasi oynada davom ettiriladi",
        "resuming": "davom ettirilyapti",
        "opened_new_window": "Yangi terminal oynasida ochildi",
        "reopened": "Oyna qayta ochildi",
        "tmux_missing_session": "tmux sessiyasi topilmadi (yopilgan bo'lishi mumkin)",
        "window_unknown": "Bu sessiya oynasi noma'lum",
        "no_session_id": "Sessiya ID'si yo'q",
        "bad_session_id": "Sessiya ID'si noto'g'ri",
        "watching": "Ishlayapti - jonli ko'rish oynasi ochildi (faqat o'qish)",
        "resuming_in_terminal": "Terminal oynasida davom ettirilyapti",
        "terminal_not_found": "Terminal oynasi topilmadi",
        "terminal_no_windowid": "Terminal oynasi ID'si yo'q (WINDOWID)",
        "terminal_opened": "Terminal oynasi ochildi",
        "terminal_opened_tab": "Terminal oynasi ochildi, {n}-tab",
        "open_failed": "Oynani ochib bo'lmadi: {e}",
        "resume_failed": "Davom ettirib bo'lmadi: {e}",
        "opened_browser": "Brauzerda ochildi",
        "bad_link": "Havola noto'g'ri",
        "image_failed": "Rasmni olib bo'lmadi: {e}",
        "no_image": "buferda rasm yo'q",
        "not_images": "{n} ta fayl rasm emas - tashlab ketildi",
        "pick_title": "Rasm biriktirish",
        "pick_ok": "Biriktirish",
        "pick_cancel": "Bekor",
        "images": "Rasmlar",
        "title_resume": "davom: {t}",
        "title_watch": "ko'rish: {t}",
        "watch_header": "Faqat ko'rish: sessiya ishlayapti. Tugagach board'dagi 'Kirish' bilan ichiga kirib yozish mumkin. Yopish: Ctrl+C",
        "watch_empty": "(bo'sh)",
        "watch_usage": "ishlatish: cb-watch <session-id>",
        "watch_no_transcript": "transcript topilmadi",
        "watch_claude": "Claude:",
        "cbctl_question": "SAVOL:",
        "cbctl_send_usage": "ishlatish: cbctl send <sid-8> <matn>",
        "cbctl_not_found": "sessiya topilmadi yoki bir nechta: {sid}",
    },
}

assert set(S["en"]) == set(S["uz"]), set(S["en"]) ^ set(S["uz"])


def t(key, lang=None, **kw):
    s = S.get(lang or cbconfig.LANG, S["en"])[key]
    kw.setdefault("user", cbconfig.USER_NAME)
    return s.format(**kw) if kw else s


def variants(key):
    """The same text in every language (for parsing prompts written while another CB_LANG was active)."""
    return [S[lang][key] for lang in S]
