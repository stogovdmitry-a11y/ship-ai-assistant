# X4 Ship AI Assistant

[Русский README](README.md) | **English**

**Developer — 6AToH4uK**

X4 Ship AI Assistant is an onboard AI companion for X4: Foundations. It connects to the game, analyses the information available to the captain, answers questions directly inside the game interface, helps with the economy, missions and fleet management, and monitors selected events in the background.

**[Download the latest ready-to-install release](https://github.com/stogovdmitry-a11y/ship-ai-assistant/releases/latest)** — download the ZIP from Assets, extract it, and follow the installation instructions below.

![AI Assistant in-game — checking a mining ship's status](docs/images/ai-assistant-miner.png)

## Features at a glance

- Native **AI Assistant** window in X4 with text and voice questions, streaming responses and interactive links.
- Analysis of the current ship, balance, fleet, missions, market offers, shipyards, discovered resources and diplomatic situation.
- Assistance with trading, mining, ship selection, item searches, crafting recipes and planning.
- Natural-language background tasks for full cargo holds, damaged ships, station inventory, completed exploration, failed trades and timers.
- Local long-term campaign memory and persistent background tasks.
- Free, local multilingual Whisper speech recognition, Russian Silero text-to-speech and installed Windows speech voices for other languages. Optional cloud voice modes are available.
- X4 voice filters, including the default Betty voice effect, faction voices, station announcements and radio communication effects.
- A single settings menu for OpenAI models, voices and filters.

The assistant reads game data and suggests actions. Ship orders, purchases and decisions remain under the player's control.

**Language support:** The in-game chat controls, prompts and voice status indicators follow the game interface language across 16 supported X4 languages. AI replies follow the language of the latest question, including voice questions. The settings menu and built-in slash commands are still Russian; this guide includes those commands with translations.

## 1. Requirements

- Windows 10/11 and X4: Foundations (development targets X4 9.00).
- Python 3.11 or newer, available via the `python` command. For a fresh installation, 64-bit Python 3.12 is recommended. Current PyTorch releases must support your Python version.
- [SirNukes Mod Support APIs](https://www.nexusmods.com/x4foundations/mods/503), version 1.95 or a compatible version, Steam Workshop ID [2042901274](https://steamcommunity.com/sharedfiles/filedetails/?id=2042901274). The Named Pipes API is required.
- An internet connection and your own OpenAI API key for the AI mode. The test chat, local commands, telemetry processing and installed local voice models can operate without generative API requests.
- A microphone for voice input and an audio output device for speech playback. The local models require additional disk space and CPU resources.

## 2. Installation

1. Download `X4-Ship-AI-Assistant-*.zip` from Assets on the [latest release page](https://github.com/stogovdmitry-a11y/ship-ai-assistant/releases/latest) and extract it to a convenient folder outside the game directory. The archive contains the extension, installer, Python bridge, settings launcher and documentation. You can also clone this repository. Keep the existing file and directory names.
2. Install Python if necessary. Open a Windows terminal and run:

   ```powershell
   python --version
   python -m pip install pywin32
   ```

   PyWin32 provides Windows Named Pipes support and secure storage of the API key.

3. Install and enable SirNukes Mod Support APIs in X4.
4. Close the game and run `Deploy.bat` from the extracted project directory. The installer will locate X4 in your Steam libraries or ask for the folder containing `X4.exe`. If an earlier version of this assistant with extension ID `x4_copilot_probe` is already installed, it will be updated and backed up to `Backups`.

   For a custom installation path, run the following in PowerShell:

   ```powershell
   .\Deploy.bat -GamePath "D:\Games\X4 Foundations"
   ```

   To verify the selected folder without installing:

   ```powershell
   .\Deploy.bat -CheckOnly -GamePath "D:\Games\X4 Foundations"
   ```

   Manual installation is also possible. Copy the entire `Source/X4-Copilot-Telemetry-Probe` directory to `<X4 game directory>/extensions/`. Keep the Python bridge separately in the project directory. Avoid installing multiple copies with the same extension ID.

5. In Steam, open **X4: Foundations → Properties → General → Launch Options** and add:

   ```
   -logfile x4copilot.log -debug scripts
   ```

   You can keep your own game language settings. For example, `-language 7 -voicelanguage 44` configures the game's Russian interface with English game audio. These language options are optional.

6. The Named Pipes API requires X4's **Protected UI Mode** to be disabled, which allows mods to load external DLLs. Use trusted extensions and check the requirements of SirNukes Mod Support APIs.
7. Make sure **X4 Ship AI Assistant** is enabled in the game's extensions list.
8. Open `Settings.bat`. For voice features, select the local voice model installation option (item 6). It downloads PyTorch CPU, Silero v5.6, whisper.cpp and the Whisper small model from their official sources. The installer then performs a local recognition and synthesis check. Item 7 provides the dependencies for cloud voice operations. Local voice models are still required for locally spoken background alerts.

## 3. Getting and configuring an OpenAI API key

Full AI mode requires your own OpenAI API key. A ChatGPT subscription and OpenAI API usage are billed separately.

1. Sign in to the [OpenAI Platform](https://platform.openai.com/).
2. Create a project or select an existing one. Complete any required account verification.
3. Open [Billing](https://platform.openai.com/settings/organization/billing/overview) and add available API credits or a payment method. Use the [Usage dashboard](https://platform.openai.com/usage) to monitor spending.
4. Open [API keys](https://platform.openai.com/api-keys) in the selected project, select **Create new secret key**, and create the key. If you restrict its permissions, allow the Responses API and read access to the models list for diagnostics. Cloud speech also requires the appropriate audio and Realtime permissions.
5. Copy the key immediately after creation.
6. Open `Settings.bat` and choose item **3** (save or replace the OpenAI key). Paste the key in the private, masked input dialog. It is stored in **Windows Credential Manager**, under the entry `X4 Copilot/OpenAI API` for your Windows user.
7. Choose item **1** to select a model. The default is `gpt-5.4-mini`. Item **5** checks the connection and model availability with a model-list request, without generating a response.
8. Restart the Python bridge after replacing the key or changing the model.

Alternatively, set the `OPENAI_API_KEY` environment variable. It takes precedence over the stored credential. For a session-only key:

```powershell
.\StartCopilotLive.bat --session-key
```

Item 4 in `Settings.bat` removes the locally stored credential. To revoke the key completely, delete it from the OpenAI Platform. Remove the environment variable separately if you use one.

Keep your key out of repositories, chats and screenshots. You can track project spending using the OpenAI Usage dashboard. Budget notifications and project limits can be configured in the OpenAI Platform. A budget notification alone should not be treated as a guaranteed spending cutoff.

Official guides: [Developer quickstart](https://developers.openai.com/api/docs/quickstart), [API keys and service accounts](https://developers.openai.com/api/docs/guides/api-keys), [API pricing](https://developers.openai.com/api/docs/pricing).

## 4. Launch and controls

### Testing the installation without paid AI

Run `StartCopilot.bat`, start the game and load a save. Allow approximately 15 in-game seconds for the initial data to arrive. Enter a question in the assistant window. The test bridge returns a diagnostic response based on game data.

You can also test the bridge independently in a terminal:

```powershell
.\StartCopilot.bat --once "Где я?"
```

The example means "Where am I?".

### Normal launch

After configuring the API key, run `StartX4Copilot.bat`. It starts the Steam version of X4 and the AI bridge if they are not already running. For GOG or other launch methods, start the game manually and run `StartCopilotLive.bat`. Keep the bridge console open during play. The bridge exits when X4 is closed.

In the X4 control settings, assign **NumPad Enter** to **Controls → General Controls → Toggle Chat Window**. Load a save and wait for the assistant to initialize.

| Action | Control |
| --- | --- |
| Open the window, enter input mode or enable link interaction | NumPad Enter |
| Enter a text question | Text field, Enter or the Send button (Отправить) |
| Ask a voice question | Hold NumPad + or the Voice button (Голос), then release |
| Return to ship controls after entering a question | The response remains in the passive window and game controls resume |
| Hide the window completely | Ctrl + NumPad Enter or the Hide button (Скрыть) |
| Open the window using the fallback game chat command | /copilot |

Responses appear progressively. A voice question is transcribed, answered and spoken. Text questions receive text responses. When the window is hidden, a voice question can receive a voice-only response. With the chat hidden, the HUD shows microphone, speech recognition, answer processing, speech preparation and playback status. Some X4 menus, including the map, may intercept hotkeys.

## 5. Detailed functionality

The sample prompts below provide examples in Russian and English. Ask in your preferred language.

### 5.1. Captain's assistant and missions

The assistant can use the current sector and ship, balance, hull integrity, shields, active guidance, owned ships and their types, locations and condition, accepted and discovered mission offers, objectives, rewards, deadlines and progress provided by X4. It can help explain the next step, compare assignments or develop a plan based on available resources.

Example questions:

- What is my active mission and what should I do next? — «Какая моя активная миссия и что нужно сделать дальше?»
- How many ships do I have, and where is my fleet? — «Сколько у меня кораблей и где мой флот?»
- Are any of my ships damaged? — «Есть ли сейчас повреждённые корабли?»
- Which missions are available and what do they pay? — «Какие миссии сейчас доступны и за какую награду?»

When necessary information has not been received, the assistant uses the available data and identifies uncertainty. It does not complete missions automatically.

### 5.2. Market, trading and logistics

The assistant analyses known trade offers, demand, buy and sell prices, ware quantities and minimum trade volumes, unit cargo volume, available ship characteristics, and estimated cargo quantities based on budget and capacity. It suggests trade routes and estimates price differences. It can also help explain why suitable offers are unavailable for a ware or trade.

- Where can I buy Energy Cells cheaply and sell them profitably? — «Где выгодно купить энергетические элементы и куда их продать?»
- Which wares are in short supply? — «Какие товары сейчас в дефиците?»
- How can I make money with my current budget? — «На чём можно заработать с текущим бюджетом?»
- Can my ship carry ore? — «Подходит ли мой корабль для перевозки руды?»

Analysis uses known offers and discovered information. Prices, availability and reservations can change. Revenue estimates do not account for all possible costs. Cargo type (container, solid or liquid), distance and risks should also be considered.

### 5.3. Mining

The extension reads known sectors, discovered deposits, connected sectors, available resources and volumes, ownership, hostility, owned mining ships and actual cargo occupancy. The assistant compares suitable resources with ship capacities, cargo types, prices, buyers, distances and available routes.

- Where is the best place to mine ore? — «Где выгоднее добывать руду?»
- Where should I send my miner to gather silicon? — «Куда отправить шахтёра добывать кремний?»
- Which buyers are close to a known deposit? — «Какие покупатели находятся рядом с известным месторождением?»
- How full are my miners' cargo holds? — «Как заполнены трюмы моих шахтёров?»

These are estimates based on discovered information; future mining volumes and net profit per hour depend on actual conditions.

### 5.4. Shipyards and purchasing ships

The assistant analyses known shipyards and available hulls, including model, purpose, class, cargo capacity, hull price, licence requirements and availability. When the ship purchase menu is open, it also considers the selected ship configuration and its price if the game provides that information.

- Which mining ship can I afford? — «Какой шахтёр мне доступен за текущий бюджет?»
- Where can I buy a suitable trading ship? — «Где купить подходящий торговый корабль?»
- Which ship is best for container cargo? — «Какой корабль лучше для перевозки контейнерных грузов?»

The price of a hull and the price of a fully equipped ship are different. A known current configuration price takes precedence over a base hull price.

### 5.5. Inventory items and crafting

The extension reads the personal inventory item catalogue, known sources and crafting recipes. It also collects the player's personal inventory and NPC trader stocks observed on visited stations. The assistant can locate item vendors, check ingredients and calculate what is missing to craft an item.

- Where can I buy a rare mission item? — «Где купить редкий предмет для миссии?»
- How can I craft this item? — «Как изготовить этот предмет?»
- Do I have enough crafting ingredients? — «Хватает ли у меня ингредиентов на крафт?»
- What do the traders on this station have in stock? — «Что есть у торговцев на этой станции?»

Stocks observed on previous visits may be outdated. Simple queries about previously discovered stock are processed locally without OpenAI when sufficient information is available.

### 5.6. Universe news and diplomacy

The assistant analyses known factions, their relations, changes in sector ownership, contested areas, diplomatic operations and observed events. It can answer questions about the political situation and changes within the available observation period. Unknown relations and unavailable data are treated as unknown.

- What's new in the universe? — «Что нового во вселенной?»
- Which factions are currently hostile to each other? — «Какие фракции сейчас враждуют?»
- Which sectors recently changed hands? — «Какие сектора недавно перешли другой фракции?»
- What is known about current diplomatic operations? — «Что известно о текущих дипломатических операциях?»

Information availability depends on the save, exploration of the game universe and supported game APIs.

### 5.7. Interactive links and web search

Known station, sector, ship, trader and encyclopedia item names may become clickable links in responses. In interaction mode (NumPad Enter), selecting a link opens the relevant game screen, map or encyclopedia when the target can be identified unambiguously. The available screen depends on the current game state.

When game data is insufficient for a question about a mechanic, recipe or item, the model can use web search. Each answer allows a maximum of one search tool call. HTTP(S) links from search results appear in compact form and can open via the game browser when that capability is available.

### 5.8. Background tasks and notifications

You can create multiple independent tasks using natural-language requests. The AI interprets the request once and converts it into a verifiable condition. The local bridge then monitors the condition, including while the assistant window is hidden.

Tasks support one-off and recurring conditions, comparisons, value changes, new matching records, filtering, counts, sums, minimums, maximums and averages. A recurring threshold can trigger again after the condition becomes false and then true again. Aggregations require a complete data snapshot.

| Task | Example |
| --- | --- |
| Account balance | Notify me when my balance reaches five million credits — «Сообщи, когда на счёте будет 5 миллионов кредитов» |
| Hull integrity | Warn me whenever a ship's hull falls below 50% — «Предупреждай каждый раз, когда у корабля корпус ниже 50 процентов» |
| Mining cargo holds | Monitor miners and notify me at 90% cargo occupancy — «Следи за шахтёрами и предупреждай при заполнении на 90 процентов» |
| Normal station storage | Notify me when my station has fewer than 1,000 Energy Cells — «Сообщи, когда у моей станции запасы энергетических элементов станут меньше 1 000» |
| Construction storage | Notify me if construction storage has fewer than 500 Claytronics or 100 Hull Parts — «Уведоми, если в строительном хранилище станции будет меньше 500 единиц клейтроники или 100 единиц деталей корпуса» |
| Failed trade | Tell me when my trader fails to buy or sell a ware — «Сообщай, если моему торговцу не удастся купить или продать товар» |
| Completed exploration | Tell me when my scout finishes exploring a sector — «Сообщи, когда мой разведчик завершит исследование сектора» |
| Market offer | Notify me when a purchase offer appears at a price of up to 10 credits — «Предупреди, когда появится предложение покупки нужного товара по цене до 10 кредитов» |
| Real-time timer | Remind me in 20 minutes to check trading — «Напомни через 20 минут проверить торговлю» |
| In-game timer | Remind me in 10 in-game minutes to check the station — «Через 10 игровых минут сообщи, что пора проверить станцию» |

Use exact ship or station names or identifiers for conditions involving a specific object. The assistant reads actual inventories of owned stations' normal and construction storage. Repeated identical trade order failures are grouped to reduce duplicate alerts. Trade and exploration alerts use events observed in native game scripts.

View and cancel tasks with these built-in commands:

- `/задачи` — list active tasks and the latest notification.
- `/задачи стоп 2` — cancel task number 2.
- `/задачи стоп все` — cancel all tasks.
- `/баланс 5000000` — one-off notification when the balance reaches five million credits.
- `/наблюдение 90` — recurring miner cargo monitoring; `/наблюдение стоп` stops it.

Local commands, condition checks and locally spoken alerts do not require additional OpenAI requests. While a conversation is in progress, alerts wait for the voice channel to become available.

In normal live mode, active tasks, recurrence state, timers and pending notifications are saved in `Memory/copilot_memory.tasks.json`. Completed one-off tasks and cancelled tasks are not restored. Real-time timers account for computer time even while the game is closed. In-game timers continue according to game time after loading.

### 5.9. Campaign memory

Long-term memory is stored locally in `Memory/copilot_memory.json`. It includes recent dialogue and notes on goals, preferences, mission milestones, trade plans and fleet management. During an ordinary response, the model can update the relevant note within the same API response. No extra generation request is required for memory updates.

- `/запомни Хочу развивать добычу руды` — explicitly remember a goal (in this example, develop ore mining).
- `/память` — view stored notes.
- `/память очистить` — clear memory and dialogue history for the current profile. Active tasks are controlled separately.

To use a separate memory file and associated background task file for another campaign:

```powershell
.\StartCopilotLive.bat --memory-file "Memory\new_campaign.json"
```

To disable long-term memory:

```powershell
.\StartCopilotLive.bat --no-memory
```

Memory updates occur only after a completed response. The model receives a limited selection of prior messages and relevant context.

### 5.10. Voice and speech recognition modes

By default, multilingual Whisper detects the language of each recording locally. The Russian Silero voice reads Russian replies; other replies use an installed Windows voice matching the detected language. The chosen speech rate, voice gender preference and X4 filters also apply to Windows voices. Install the corresponding speech voice in Windows language settings if needed, or explicitly choose cloud TTS. Russian pronunciation rules handle numbers and English names. Names in text responses retain their original spelling. Recording is activated by holding the voice hotkey or button and is limited to 30 seconds.

Open `Settings.bat` → item 2 to select one of five local voices (`aidar`, `eugene`, `baya`, `kseniya`, `xenia`), adjust speaking speed and preview a sample.

Settings menu keys:

| Key | Setting |
| --- | --- |
| 1–5 | Select and preview a local voice |
| T | Speaking speed |
| R | Speech recognition mode |
| O | Speech synthesis mode |
| F | X4 voice filter |
| C | X4 radio communication filter |
| P | Replay the local sample |
| S | Save settings |
| Q | Discard unsaved changes |

In-game text or voice-related commands:

- `/голос`, `/голос xenia` — display or change the voice.
- `/темп`, `/темп slow` — display or change speaking speed.
- `/речь local` — enable fully local voice processing.
- `/речь cloud` — explicitly enable paid cloud voice processing.
- `/речь stt cloud`, `/речь tts local` — configure recognition and synthesis independently.

Cloud recognition uses `gpt-transcribe`; cloud text-to-speech uses `gpt-realtime-2.1-mini` with the `marin` voice. Menu previews use local Silero so changing filters incurs no additional API charges. Local voice failures do not automatically switch to paid processing.

### 5.11. X4 voice filters

Two independent groups of effects are available. Voice filtering is applied first, followed by the communication filter and normalization.

| Voice filter | Effect |
| --- | --- |
| **Betty (default)** | Ship computer effect, combining the original and pitch-shifted audio with equalization |
| No filter | The selected model's original voice |
| Argon, Split | The official race presets contain no voice processing commands |
| Boron | Higher pitch |
| Paranid | Lower pitch |
| Teladi | Short echo and flanger |
| Station announcement | Spatial reverb |

| Communication filter | Effect |
| --- | --- |
| No radio filter (default) | Clean playback of the selected voice |
| Direct communication with the player | Frequency band limiting |
| Public broadcast | Distortion and band limiting |
| NPC-to-NPC communication | Distortion and a narrower frequency response |

The original presets were published by [Egosoft](https://www.egosoft.com/download/x4/bonus_en.php) for Cool Edit Pro 2.0. The assistant implements local effects based on the preset parameters using Python and NumPy. These are approximations of the original editor's effects; bit-exact results and identical in-game voices are not guaranteed. No separate audio editor purchase is required.

## 6. OpenAI models, tokens and cost

The available models are listed under item 1 in `Settings.bat`. These are standard short-context text API prices in US dollars per one million tokens, as of December 21, 2026. Model availability and pricing may change and depend on your OpenAI project.

| Model | Input / 1M | Output / 1M | Cached input / 1M | Typical use |
| --- | ---: | ---: | ---: | --- |
| GPT-5.4 mini (default) | $0.75 | $4.50 | $0.075 | Economical everyday questions |
| GPT-6.1 Terra | $1.00 | $5.00 | $0.05 | Affordable general-purpose option |
| GPT-6.2 Sol | $2.00 | $10.00 | $0.10 | Complex analysis and planning |
| GPT-6.3 Astra | $8.00 | $40.00 | $0.40 | The most complex questions and reasoning |

Sources: [OpenAI API Pricing](https://developers.openai.com/api/docs/pricing?latest-pricing=standard&latest-pricing-expanded=true), [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini). Selecting a model affects the price and the response quality. Input data volumes are approximately comparable, while the amount of reasoning and output tokens can vary.

### How many API requests does the assistant make?

| Operation | Paid API requests |
| --- | --- |
| Ordinary text question or voice question with local speech | Usually 1 Responses API request |
| Voice question with cloud recognition | +1 transcription request |
| Answer with cloud speech synthesis | +1 short Realtime session |
| Web search within an answer | Up to 1 built-in search call in the same Responses request, billed separately |
| Creating a task in natural language | Usually 1 model request to interpret the condition |
| Checking background tasks, local notifications and timers | 0 |
| Local commands and some simple searches of known inventory | 0 |
| Memory updates included in ordinary answers | 0 additional |
| Replaying a local sample or choosing a voice filter | 0 |

A streamed response comes from one request. A connection interruption before any response data arrives can cause one network retry. An uncertain outcome caused by a connection failure does not guarantee that the request was free. Background monitoring does not submit periodic model requests.

### Estimated token consumption

A request includes the question, instructions, selected game information, tool definitions and a short dialogue history. Its size may increase as the number of known stations and ships grows. The bridge selects relevant sections and limits its JSON request to approximately 60 KB (bytes, not tokens). The maximum number of output tokens per request is 1,200, or 1,500 with memory, including possible reasoning and structured response tokens.

For budget planning, the following are illustrative ranges:

- Simple question: 4,000–8,000 input tokens and 200–500 output tokens.
- More complex market, fleet, diplomacy or dialogue analysis: 8,000–16,000 input tokens and 500–1,500 output tokens.
- These are estimated scenarios, not a fixed fee per question. Actual values appear in the console as `API usage: ... input / ... output tokens`. Some questions may fall outside these ranges, especially when using web search.

For example, assuming an average question consumes 8,000 input tokens and 500 output tokens, without caching, web search or paid speech, 100 questions use approximately 800,000 input tokens and 50,000 output tokens.

| Model | 1 question | 100 questions | 1,000 questions | Approx. questions for $5 |
| --- | ---: | ---: | ---: | ---: |
| GPT-5.4 mini | $0.00825 | $0.83 | $8.25 | 606 |
| GPT-6.1 Terra | $0.0105 | $1.05 | $10.50 | 476 |
| GPT-6.2 Sol | $0.021 | $2.10 | $21.00 | 238 |
| GPT-6.3 Astra | $0.084 | $8.40 | $84.00 | 59 |

Formula: cost = (input tokens × input price + output tokens × output price) / 1,000,000. Examples exclude taxes. Cached input can reduce costs, while additional reasoning tokens can increase them. Check your actual spending in OpenAI Usage.

### Additional costs

- Built-in web search — $0.01 per call plus retrieved search content tokens at the selected model's rates.
- `gpt-transcribe` — approximately $0.0045 per minute of audio (10 seconds costs around $0.00075).
- `gpt-realtime-2.1-mini` — $10 / 1M input and $20 / 1M output audio tokens, $0.60 / 1M input and $2.40 / 1M output text tokens. Actual consumption depends on the text, audio duration and Realtime session.
- Whisper, Silero, X4 filters and background monitoring run locally after installation, without voice API charges.

Sources: [tool and audio pricing](https://developers.openai.com/api/docs/pricing), [GPT-Transcribe](https://developers.openai.com/api/docs/models/gpt-transcribe), [Realtime billing](https://developers.openai.com/api/docs/guides/voice-latency-cost).

## 7. Privacy and project files

In Live mode, the bridge sends the question, selected game telemetry, relevant prior messages and memory notes to OpenAI. Responses API requests use `store: false`; processing by the service is governed by your API project's settings and applicable terms. Cloud recognition sends the recorded question. Cloud speech synthesis sends the answer text.

Local Whisper uses temporary files that are removed after processing. Silero and the voice filters run locally. Microphone recording is not continuous. The Windows-selected input and output devices are used.

Project files:

| File or directory | Purpose |
| --- | --- |
| `Settings.bat` | Combined model, speech, filter, key and diagnostics menu |
| `Deploy.bat` | Install or update the game extension |
| `StartX4Copilot.bat` | Launch Steam X4 and the Live bridge |
| `StartCopilotLive.bat` | Start the AI bridge |
| `StartCopilot.bat` | Diagnostic mode without generative API requests |
| `Source/` | Python bridge, X4 extension source and tests |
| `Config/` | Local model and voice settings |
| `Memory/` | Personal campaign notes and background tasks |
| `VoiceModels/` | Downloaded local models |
| `Backups/` | Extension backups before updates |

The API key is excluded from project source and configuration. User directories, models, logs and backups are ignored by Git.

## 8. Troubleshooting

- The window does not appear: check that both extensions are enabled, Named Pipes API is available, Protected UI Mode is set correctly, Toggle Chat Window is assigned, and the bridge console is running.
- No game data arrives: check the launch options `-logfile x4copilot.log -debug scripts`, load a save and wait for telemetry. The bridge locates the newest log in `Documents/Egosoft/X4` and profile subdirectories. For a custom Documents location, supply the log path explicitly:

  ```powershell
  .\StartCopilotLive.bat --log "C:\Path\To\x4copilot.log"
  ```

- API error: use the diagnostics option in `Settings.bat` to check the selected model, key, API balance and network connection.
- Voice does not work: install the local speech models or cloud voice dependencies, and check your microphone and Windows audio output device. Initial Silero playback can take longer while the model loads.
- Hotkeys do not work: make sure X4 is the active window, close open game menus and restart the bridge if necessary.
- Recheck extension compatibility after game updates. Telemetry depends on the game's Lua/MD APIs and native trading and exploration scripts.

Developer test suite (no API requests):

```powershell
python -B -m unittest discover -s Source -p "test_*.py"
```

Voice tests require NumPy. The project is under active development; some combinations of game versions and mods still require verification in an actual save.

## Credits

**6AToH4uK** — developer of X4 Ship AI Assistant.

X4: Foundations belongs to Egosoft. This project is an independent game extension using publicly available modding tools. SirNukes Mod Support APIs, Whisper, Silero, PyTorch, NumPy and the OpenAI API are provided separately by their respective developers. Third-party source archives, game assets and downloaded models are excluded from this repository.
