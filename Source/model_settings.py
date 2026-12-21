"""Local selection of the OpenAI model used by Copilot."""

import os
from pathlib import Path
import tempfile


MODEL_SETTINGS = Path(__file__).resolve().parent.parent / "Config" / "model.txt"
DEFAULT_MODEL = "gpt-5.4-mini"
MODELS = (DEFAULT_MODEL, "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.3-astra")


def load_model(path=MODEL_SETTINGS):
    try:
        model = path.read_text(encoding="utf-8").strip()
        if model in MODELS:
            return model
        print("Неизвестная модель в настройках. Использую GPT-5.4 mini.", flush=True)
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError):
        print("Не удалось прочитать настройки модели. Использую GPT-5.4 mini.", flush=True)
    return DEFAULT_MODEL


def save_model(model, path=MODEL_SETTINGS):
    if model not in MODELS:
        raise ValueError(f"Неизвестная модель: {model}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(model + "\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def choose_model(path=MODEL_SETTINGS):
    current = load_model(path)
    print(f"\nX4 Ship AI Assistant — текущая сохранённая модель: {current}\n")
    for index, model in enumerate(MODELS, 1):
        print(f"{index}. {model}{' (выбрана)' if model == current else ''}")
    while True:
        choice = input("\nВыбери модель (1–4), Enter — отмена: ").strip()
        if not choice:
            return
        if choice in tuple(str(index) for index in range(1, len(MODELS) + 1)):
            model = MODELS[int(choice) - 1]
            save_model(model, path)
            print(f"\nВыбрана модель {model}. Она будет использована при следующем запуске Copilot.")
            if os.environ.get("X4COPILOT_MODEL"):
                print("Переменная X4COPILOT_MODEL имеет приоритет над сохранённым выбором.")
            return
        print("Введи номер модели из списка.")


if __name__ == "__main__":
    try:
        choose_model()
    except (EOFError, KeyboardInterrupt):
        pass
