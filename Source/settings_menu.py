"""One entry point for the Copilot's existing configuration tools."""

import subprocess

from local_voice import ROOT, VoiceSettings, preview_menu
from model_settings import choose_model, load_model
from voice_filters import COMM_FILTERS, VOICE_FILTERS


TOOLS = {
    "3": ("Сохранить или заменить ключ OpenAI", "SetOpenAIKey.bat"),
    "4": ("Удалить сохранённый ключ OpenAI", "ForgetOpenAIKey.bat"),
    "5": ("Проверить подключение к OpenAI", "DiagnoseOpenAI.bat"),
    "6": ("Установить локальные голосовые модели", "InstallLocalVoice.bat"),
    "7": ("Установить зависимости для облачной речи", "InstallVoice.bat"),
}


def settings_menu() -> None:
    while True:
        voice = VoiceSettings.load()
        print("\n=== Настройки X4 Ship AI Assistant ===")
        print(f"Модель: {load_model()}")
        print(f"Локальный голос: {voice.speaker} | Темп: {voice.rate}")
        print(f"Фильтр X4: {VOICE_FILTERS[voice.voice_filter]} | Радиосвязь: {COMM_FILTERS[voice.comm_filter]}")
        print(f"Распознавание: {voice.stt} | Озвучка: {voice.tts}\n")
        print("1. Выбор модели OpenAI")
        print("2. Голос, фильтры X4, темп, прослушивание и режимы речи")
        for number, (label, _) in TOOLS.items():
            print(f"{number}. {label}")
        print("0. Выход")
        choice = input("Выбери пункт: ").strip()
        if choice == "0":
            return
        if choice == "1":
            choose_model()
        elif choice == "2":
            preview_menu()
        elif choice in TOOLS:
            _, filename = TOOLS[choice]
            subprocess.run(["cmd.exe", "/d", "/c", "call", str(ROOT / filename)], cwd=ROOT)
        else:
            print("Введи номер пункта меню.")


if __name__ == "__main__":
    try:
        settings_menu()
    except (EOFError, KeyboardInterrupt):
        pass
