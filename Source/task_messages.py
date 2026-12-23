"""Localized confirmations for background tool calls, without another API request."""

# Order: created, duplicate, once, repeat, waiting, empty, pending, last,
# stopped, none, storage error, invalid request. Titles are generated in the
# question language and retained verbatim with their actual task IDs.
MESSAGES = {
    "en": (
        "Task #{id} created: {title}.",
        "Task #{id} is already active: {title}.",
        "I will notify you once.",
        "I will notify you repeatedly.",
        "Waiting for data",
        "No active background tasks.",
        "Awaiting speech",
        "Last notification",
        "Stopped tasks {ids}.",
        "No matching active tasks.",
        "Could not save background tasks to disk.",
        "Could not execute the background task request.",
    ),
    "de": (
        "Aufgabe #{id} erstellt: {title}.",
        "Aufgabe #{id} ist bereits aktiv: {title}.",
        "Ich benachrichtige dich einmal.",
        "Ich benachrichtige dich wiederholt.",
        "Warte auf Daten",
        "Keine aktiven Hintergrundaufgaben.",
        "Wartet auf Sprachausgabe",
        "Letzte Benachrichtigung",
        "Aufgaben {ids} gestoppt.",
        "Keine passenden aktiven Aufgaben.",
        "Hintergrundaufgaben konnten nicht gespeichert werden.",
        "Die Hintergrundaufgabe konnte nicht ausgeführt werden.",
    ),
    "fr": (
        "Tâche #{id} créée : {title}.",
        "La tâche #{id} est déjà active : {title}.",
        "Je te préviendrai une fois.",
        "Je te préviendrai à chaque occurrence.",
        "En attente de données",
        "Aucune tâche de fond active.",
        "En attente de lecture",
        "Dernière notification",
        "Tâches {ids} arrêtées.",
        "Aucune tâche active correspondante.",
        "Impossible d'enregistrer les tâches de fond.",
        "Impossible d'exécuter la demande de tâche de fond.",
    ),
    "es": (
        "Tarea #{id} creada: {title}.",
        "La tarea #{id} ya está activa: {title}.",
        "Te avisaré una vez.",
        "Te avisaré cada vez.",
        "Esperando datos",
        "No hay tareas en segundo plano activas.",
        "Pendientes de voz",
        "Última notificación",
        "Tareas {ids} detenidas.",
        "No hay tareas activas que coincidan.",
        "No se pudieron guardar las tareas.",
        "No se pudo ejecutar la solicitud de tarea.",
    ),
    "it": (
        "Attività #{id} creata: {title}.",
        "L'attività #{id} è già attiva: {title}.",
        "Ti avviserò una volta.",
        "Ti avviserò ogni volta.",
        "In attesa di dati",
        "Nessuna attività in background attiva.",
        "In attesa di riproduzione",
        "Ultima notifica",
        "Attività {ids} interrotte.",
        "Nessuna attività attiva corrispondente.",
        "Impossibile salvare le attività.",
        "Impossibile eseguire la richiesta di attività.",
    ),
    "cs": (
        "Úloha #{id} vytvořena: {title}.",
        "Úloha #{id} je již aktivní: {title}.",
        "Upozorním tě jednou.",
        "Upozorním tě opakovaně.",
        "Čekám na data",
        "Žádné aktivní úlohy na pozadí.",
        "Čeká na hlasové oznámení",
        "Poslední oznámení",
        "Úlohy {ids} zastaveny.",
        "Žádné odpovídající aktivní úlohy.",
        "Úlohy se nepodařilo uložit.",
        "Požadavek na úlohu se nepodařilo provést.",
    ),
    "pl": (
        "Utworzono zadanie #{id}: {title}.",
        "Zadanie #{id} jest już aktywne: {title}.",
        "Powiadomię cię raz.",
        "Powiadomię cię za każdym razem.",
        "Oczekiwanie na dane",
        "Brak aktywnych zadań w tle.",
        "Oczekują na odczyt",
        "Ostatnie powiadomienie",
        "Zatrzymano zadania {ids}.",
        "Brak pasujących aktywnych zadań.",
        "Nie udało się zapisać zadań.",
        "Nie udało się wykonać polecenia zadania.",
    ),
    "pt": (
        "Tarefa #{id} criada: {title}.",
        "A tarefa #{id} já está ativa: {title}.",
        "Avisarei você uma vez.",
        "Avisarei você a cada ocorrência.",
        "Aguardando dados",
        "Nenhuma tarefa em segundo plano ativa.",
        "Aguardando leitura",
        "Última notificação",
        "Tarefas {ids} interrompidas.",
        "Nenhuma tarefa ativa correspondente.",
        "Não foi possível salvar as tarefas.",
        "Não foi possível executar a solicitação de tarefa.",
    ),
    "ja": (
        "タスク #{id} を作成しました：{title}。",
        "タスク #{id} は既に有効です：{title}。",
        "一度通知します。",
        "毎回通知します。",
        "データ待ち",
        "有効なバックグラウンドタスクはありません。",
        "音声通知待ち",
        "最後の通知",
        "タスク {ids} を停止しました。",
        "該当する有効なタスクはありません。",
        "タスクを保存できませんでした。",
        "タスクの要求を実行できませんでした。",
    ),
    "ko": (
        "작업 #{id} 생성: {title}.",
        "작업 #{id}은 이미 활성 상태입니다: {title}.",
        "한 번 알리겠습니다.",
        "매번 알리겠습니다.",
        "데이터 대기 중",
        "활성 백그라운드 작업이 없습니다.",
        "음성 알림 대기 중",
        "마지막 알림",
        "작업 {ids}을 중지했습니다.",
        "해당하는 활성 작업이 없습니다.",
        "작업을 저장할 수 없습니다.",
        "작업 요청을 실행할 수 없습니다.",
    ),
    "zh": (
        "已创建任务 #{id}：{title}。",
        "任务 #{id} 已启用：{title}。",
        "我会通知你一次。",
        "每次触发时都会通知你。",
        "等待数据",
        "没有活动的后台任务。",
        "等待语音播报",
        "最后一次通知",
        "已停止任务 {ids}。",
        "没有符合条件的活动任务。",
        "无法保存任务。",
        "无法执行后台任务请求。",
    ),
    "zh-tw": (
        "已建立任務 #{id}：{title}。",
        "任務 #{id} 已啟用：{title}。",
        "我會通知你一次。",
        "每次觸發時都會通知你。",
        "等待資料",
        "沒有作用中的背景任務。",
        "等待語音播報",
        "最後一次通知",
        "已停止任務 {ids}。",
        "沒有符合條件的作用中任務。",
        "無法儲存任務。",
        "無法執行背景任務請求。",
    ),
    "tr": (
        "#{id} numaralı görev oluşturuldu: {title}.",
        "#{id} numaralı görev zaten etkin: {title}.",
        "Bir kez bildireceğim.",
        "Her seferinde bildireceğim.",
        "Veri bekleniyor",
        "Etkin arka plan görevi yok.",
        "Sesli bildirim bekleniyor",
        "Son bildirim",
        "{ids} görevleri durduruldu.",
        "Eşleşen etkin görev yok.",
        "Görevler kaydedilemedi.",
        "Görev isteği gerçekleştirilemedi.",
    ),
    "bg": (
        "Задача #{id} е създадена: {title}.",
        "Задача #{id} вече е активна: {title}.",
        "Ще те уведомя веднъж.",
        "Ще те уведомявам при всяко изпълнение.",
        "Очаквам данни",
        "Няма активни фонови задачи.",
        "Очакват озвучаване",
        "Последно уведомление",
        "Спрени са задачи {ids}.",
        "Няма подходящи активни задачи.",
        "Задачите не можаха да бъдат запазени.",
        "Заявката за фонова задача не можа да бъде изпълнена.",
    ),
    "uk": (
        "Завдання #{id} створено: {title}.",
        "Завдання #{id} уже активне: {title}.",
        "Повідомлю один раз.",
        "Повідомлятиму щоразу.",
        "Очікую дані",
        "Немає активних фонових завдань.",
        "Очікують озвучення",
        "Останнє сповіщення",
        "Зупинено завдання {ids}.",
        "Немає відповідних активних завдань.",
        "Не вдалося зберегти завдання.",
        "Не вдалося виконати запит фонового завдання.",
    ),
}

KEYS = ("created", "duplicate", "once", "repeat", "waiting", "empty", "pending", "last", "stopped", "none", "storage", "error")


# Timer confirmations retain the actual duration and distinguish game time.
TIME_LABELS = {
    "en": ("real time", "game time"),
    "de": ("Echtzeit", "Spielzeit"),
    "fr": ("temps réel", "temps de jeu"),
    "es": ("tiempo real", "tiempo de juego"),
    "it": ("tempo reale", "tempo di gioco"),
    "cs": ("skutečný čas", "herní čas"),
    "pl": ("czas rzeczywisty", "czas gry"),
    "pt": ("tempo real", "tempo de jogo"),
    "ja": ("実時間", "ゲーム内時間"),
    "ko": ("실제 시간", "게임 시간"),
    "zh": ("现实时间", "游戏时间"),
    "zh-tw": ("現實時間", "遊戲時間"),
    "tr": ("gerçek zaman", "oyun zamanı"),
    "bg": ("реално време", "игрово време"),
    "uk": ("реальний час", "ігровий час"),
}


def task_messages(language):
    if not isinstance(language, str):
        return None
    language = language.lower().replace("_", "-")
    if language in ("zh-hk", "zh-hant", "zh-mo"):
        language = "zh-tw"
    primary = language.split("-")[0]
    if primary == "ru":
        return None
    locale = language if language in MESSAGES else primary if primary in MESSAGES else "en"
    messages = dict(zip(KEYS, MESSAGES[locale]))
    messages["real_time"], messages["game_time"] = TIME_LABELS[locale]
    return messages


def task_title(rule, messages):
    title = rule["title"].rstrip(".。")
    if rule["dataset"] in ("timer", "game_timer"):
        time_label = messages["real_time" if rule["dataset"] == "timer" else "game_time"]
        title += f" ({rule['value']:g} s, {time_label})"
    elif rule["dataset"] == "station_stock":
        requirements = ", ".join(f"{item['ware']} ≥ {item['minimum']}" for item in rule["requirements"])
        title += f" ({rule['station_code']}: {requirements})"
    return title
