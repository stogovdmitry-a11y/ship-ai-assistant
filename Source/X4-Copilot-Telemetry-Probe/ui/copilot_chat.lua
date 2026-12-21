-- Native Copilot panel, opened by the game's configured chat-window hotkey.
-- No game-state mutations: questions go through a dedicated named pipe.
local menu = { name = "X4CopilotChat", shown = false, interactive = false }
local state = { draft = "", question = "", answer = "Задай вопрос о своей игровой ситуации.", pending = nil, serial = 0, recording = false }
local layer = 3
-- The native widget rejects tables with more than 13 columns. Reserve one
-- column of headroom for the scrollbar in long replies.
local maxTranscriptColumns = 12
local installed = false
local redraw
local cancelRecording
local voicePressed, voiceReleased, finishVoiceOnUpdate

local voiceStatuses = {
    connecting = {text = "Подключаю микрофон...", color = {r = 156, g = 222, b = 255, a = 255}},
    recording = {text = "Запись голоса (до 30 с)", color = {r = 100, g = 255, b = 150, a = 255}},
    recognizing = {text = "Распознаю голос...", color = {r = 156, g = 222, b = 255, a = 255}},
    waiting = {text = "Ожидаю ответ...", color = {r = 156, g = 222, b = 255, a = 255}},
    preparing = {text = "Готовлю озвучку...", color = {r = 156, g = 222, b = 255, a = 255}},
    playing = {text = "Говорю...", color = {r = 100, g = 255, b = 150, a = 255}},
    error = {text = "Ошибка голосового запроса", color = {r = 255, g = 112, b = 112, a = 255}},
}

local function expireVoiceStatus()
    if not state.voiceStatusDeadline or GetCurRealTime() < state.voiceStatusDeadline then return end
    RemoveScript("onUpdate", expireVoiceStatus)
    state.voiceStatusDeadline, state.voiceStatus, state.voiceStatusId = nil, nil, nil
    if not menu.shown then redraw() end
end

local function setVoiceStatus(status, timeout)
    if state.voiceStatusDeadline then
        RemoveScript("onUpdate", expireVoiceStatus)
        state.voiceStatusDeadline = nil
    end
    state.voiceStatus = status
    if timeout then
        state.voiceStatusDeadline = GetCurRealTime() + timeout
        SetScript("onUpdate", expireVoiceStatus)
    end
    if not menu.shown then redraw() end
end

local function replyVoiceStatus(_, raw)
    local id, status = tostring(raw or ""):match("^VOICE_STATUS|(%d+)|(%w+)$")
    if not id or id ~= state.voiceStatusId then return end
    if status == "playing" then
        setVoiceStatus("playing", 180)
    elseif status == "done" or status == "error" then
        state.voiceStatusId = nil
        if status == "error" then setVoiceStatus("error", 5) else setVoiceStatus(nil) end
    end
end

local function hex(value)
    return (value:gsub(".", function(c) return string.format("%02x", c:byte()) end))
end

local function unhex(value)
    if #value % 2 ~= 0 or value:find("[^0-9a-fA-F]") then return nil end
    return (value:gsub("..", function(pair) return string.char(tonumber(pair, 16)) end))
end

local function focusInput()
    RemoveScript("onUpdate", focusInput)
    menu.focusScheduled = false
    if menu.shown and menu.interactive and menu.focusRequested and not state.pending and not state.recording
            and menu.inputBox and menu.inputBox.id then
        menu.focusRequested = false
        ActivateEditBox(menu.inputBox.id)
    end
end

local function removeVoiceScripts()
    if menu.voiceScriptButton then
        RemoveScript(menu.voiceScriptButton, "onButtonDown", voicePressed)
        RemoveScript(menu.voiceScriptButton, "onButtonUp", voiceReleased)
        menu.voiceScriptButton = nil
    end
end

local function resetVoiceGesture()
    if state.voiceFinishScheduled then
        RemoveScript("onUpdate", finishVoiceOnUpdate)
        state.voiceFinishScheduled = false
    end
    state.voiceHeld = false
    state.voiceSource = nil
    state.voiceStarting = false
    state.voiceReleaseRequested = false
    state.voiceCancelRequested = false
end

local function releaseInput()
    menu.interactive = false
    menu.focusRequested = false
    if menu.focusScheduled then
        RemoveScript("onUpdate", focusInput)
        menu.focusScheduled = false
    end
    menu.inputBox = nil
end

local function close()
    if menu.shown then
        if not state.voiceOnly then
            local cancelVoice = state.voiceStarting or state.recording or state.voiceCancelRequested
            resetVoiceGesture()
            state.voiceCancelRequested = cancelVoice
        end
        releaseInput()
        removeVoiceScripts()
        Helper.clearFrame(menu, layer)
        menu.shown = false
        menu.reportedMode = nil
        menu.transcript = nil
        menu.inputBox = nil
        menu.voiceButton = nil
        if not state.voiceOnly and state.recording and not state.pending then cancelRecording() end
        if state.voiceStatus then redraw() end
    end
end

local function passive()
    if not menu.shown or not menu.interactive then return end
    releaseInput()
    if state.voiceOnly then redraw(); return end
    local cancelVoice = state.voiceStarting or state.recording or state.voiceCancelRequested
    resetVoiceGesture()
    state.voiceCancelRequested = cancelVoice
    if state.recording and not state.pending then
        cancelRecording()
    else
        redraw()
    end
end

menu.onCloseElement = close
menu.cleanup = close
menu.viewCreated = function(createdLayer)
    if createdLayer == layer and menu.voiceButton and menu.voiceButton.id
            and menu.voiceScriptButton ~= menu.voiceButton.id then
        menu.voiceScriptButton = menu.voiceButton.id
        SetScript(menu.voiceScriptButton, "onButtonDown", voicePressed)
        SetScript(menu.voiceScriptButton, "onButtonUp", voiceReleased)
    end
    if createdLayer == layer and menu.interactive and menu.focusRequested and not menu.focusScheduled
            and not state.pending and not state.recording and menu.inputBox and menu.inputBox.id then
        -- Wait until the next UI update, after the frame is fully registered.
        menu.focusScheduled = true
        SetScript("onUpdate", focusInput)
    end
end
menu.onViewCreated = menu.viewCreated
menu.onRowChanged = function() end
menu.onSelectElement = function() end

local function redrawAfterButtonEvent()
    RemoveScript("onUpdate", redrawAfterButtonEvent)
    redraw()
end

local function protectedUI(deferRedraw)
    if type(GetUISafeModeOption) == "function" and GetUISafeModeOption() then
        state.answer = "Protected UI Mode включён. Для связи с локальным мостом Named Pipes требуется его отключение в настройках расширений."
        state.links, state.linkError = nil, nil
        if deferRedraw then
            SetScript("onUpdate", redrawAfterButtonEvent)
        else
            redraw()
        end
        return true
    end
    return false
end

local function request(kind, body, keepFrame)
    if (kind == "Q4" or kind == "V4") and X4CopilotCaptureShipSelection then
        X4CopilotCaptureShipSelection()
    end
    state.serial = state.serial + 1
    state.pending = tostring(state.serial)
    if kind == "V4" and state.voiceOnly then state.voiceStatusId = state.pending end
    state.parts = nil
    state.streaming = false
    if not state.voiceOnly then state.links, state.linkError = nil, nil end
    if not keepFrame then redraw() end
    AddUITriggeredEvent("X4CopilotChat", "ask", kind .. "|" .. state.pending .. "|" .. (body or ""))
end

local function send()
    if not menu.interactive or state.pending or state.recording or not state.draft:match("%S") or protectedUI() then return end
    state.question = state.draft
    state.draft = ""
    state.answer = "Ожидаю ответ..."
    releaseInput()
    request("Q4", hex(state.question))
end

local function updateVoiceButton(text)
    if menu.voiceButton and menu.voiceButton.id then
        SetButtonText(menu.voiceButton.id, text)
    end
end

finishVoiceOnUpdate = function()
    RemoveScript("onUpdate", finishVoiceOnUpdate)
    state.voiceFinishScheduled = false
    if not state.voiceReleaseRequested or state.pending or not state.recording then return end
    resetVoiceGesture()
    state.recording = false
    if not state.voiceOnly then
        state.answer = "Распознаю голос и готовлю ответ..."
        releaseInput()
    end
    request("V4")
end

local function finishVoice()
    if state.recording and not state.pending and not state.voiceFinishScheduled then
        state.voiceFinishScheduled = true
        -- Rebuild the window on the next update, after the button release handler.
        SetScript("onUpdate", finishVoiceOnUpdate)
    end
end

local function startVoice(source)
    if state.pending or state.recording or state.voiceHeld then return end
    if source == "hotkey" then
        if menu.shown then releaseInput() end
    elseif not menu.shown or not menu.interactive then
        return
    end
    if protectedUI(source == "button") then
        if not menu.shown then
            state.voiceStatusId = nil
            setVoiceStatus("error", 5)
        end
        return
    end
    state.voiceOnly = not menu.shown
    state.voiceStatusId = nil
    setVoiceStatus(state.voiceOnly and "connecting" or nil)
    state.voiceSource = source
    state.voiceHeld = true
    state.voiceStarting = true
    state.voiceReleaseRequested = false
    state.voiceCancelRequested = false
    if not state.voiceOnly then
        state.question = ""
        state.answer = "Подключаю микрофон..."
    end
    updateVoiceButton("Микрофон...")
    -- Keep the pressed widget alive until its release event.
    request("B", nil, source == "button")
end

local function releaseVoice(source)
    if not state.voiceHeld or state.voiceSource ~= source then return end
    state.voiceHeld = false
    state.voiceReleaseRequested = true
    if state.voiceOnly then setVoiceStatus("recognizing") end
    updateVoiceButton("Отправляю...")
    finishVoice()
end

voicePressed = function() startVoice("button") end
voiceReleased = function() releaseVoice("button") end

cancelRecording = function()
    if state.pending then return end
    resetVoiceGesture()
    state.recording = false
    if not state.voiceOnly then state.answer = "Запись отменена." end
    request("C")
end

local function addMessageLines(t, text, width, color, paddingTop)
    local font = Helper.standardFont
    local lines = GetTextLines(text, font, Helper.scaleFont(font, Helper.standardFontSize), width)
    if #lines == 0 then lines = { "" } end
    for i, line in ipairs(lines) do
        local row = t:addRow(menu.interactive, {
            borderBelow = false,
            paddingTop = i == 1 and paddingTop or 0,
        })
        row[1]:setColSpan(t.numcolumns):createText(line, { font = font, fontsize = Helper.standardFontSize, color = color })
    end
end

local function decodeLinks(answer, metadata)
    local links, last = {}, 0
    for line in metadata:gmatch("[^\n]+") do
        local first, finish, kind, idHex, checkHex = line:match("^(%d+),(%d+),(%a+),([%da-fA-F]+),([%da-fA-F]*)$")
        first, finish = tonumber(first), tonumber(finish)
        local id, check = idHex and unhex(idHex), checkHex and unhex(checkHex)
        if not (first and finish and first > last and finish >= first and finish <= #answer and id and check
            and (kind == "station" or kind == "sector" or kind == "inventory" or kind == "ware"
                or kind == "ownship" or kind == "shipmodel" or kind == "npc" or kind == "web")) then
            return nil
        end
        links[#links + 1] = {first = first, finish = finish, kind = kind, id = id, check = check}
        last = finish
    end
    return links
end

local function linkDestination(link)
    if link.kind == "ownship" then
        for _, object in ipairs(GetContainedObjectsByOwner("player")) do
            if IsComponentClass(object, "ship") and not IsComponentClass(object, "spacesuit")
                and GetComponentData(object, "idcode") == link.id then
                local component = ConvertIDTo64Bit(object)
                if IsValidComponent(component) and GetComponentData(object, "isplayerowned") then
                    return "MapMenu", {0, 0, true, ConvertStringToLuaID(tostring(component))}
                end
            end
        end
        return nil
    end
    if link.kind == "station" or link.kind == "sector" then
        local component = ConvertStringTo64Bit(link.id)
        if not component or not IsValidComponent(component) then return nil end
        local C = require("ffi").C
        if not C.IsKnownToPlayer(component) or not C.IsComponentClass(component, link.kind) then return nil end
        local id = ConvertStringToLuaID(link.id)
        local data = GetComponentData(id, link.kind == "station" and "idcode" or "name")
        if data ~= link.check then return nil end
        return "MapMenu", {0, 0, true, id}
    end
    if link.kind == "shipmodel" then
        local library = GetMacroData(link.id, "infolibrary")
        if type(library) ~= "string" or not library:match("^shiptypes_[a-z]+$")
            or not GetLibraryEntry(library, link.id) then return nil end
        return "EncyclopediaMenu", {0, 0, "Ships", library, link.id}
    end
    local library = link.kind == "inventory" and "inventory_wares" or "wares"
    if not GetLibraryEntry(library, link.id) then return nil end
    return "EncyclopediaMenu", {0, 0, "Wares", library, link.id}
end

local function guideToNPC(link)
    local stationId, stationCode, npcName = link.check:match("^(.-)\n(.-)\n(.+)$")
    if not stationId or not stationCode or not npcName then return false, "Данные о персонаже недоступны." end
    local ffi = require("ffi")
    local C = ffi.C
    local station = ConvertStringTo64Bit(stationId)
    if not station or not IsValidComponent(station) or not C.IsComponentClass(station, "station")
        or not C.IsKnownToPlayer(station) or GetComponentData(station, "idcode") ~= stationCode then
        return false, "Последняя известная станция NPC больше недоступна."
    end

    local function matchingNPC(id)
        return id and id ~= 0 and IsValidComponent(id) and C.IsComponentClass(id, "npc")
            and GetComponentData(id, "name") == npcName and C.GetContextByClass(id, "station", false) == station
    end

    local function setGuidance(target)
        -- Native guidance.xml uses objective.find for entity targets, which
        -- provides the standard navigation marker while walking or flying.
        C.SetGuidance(target, ffi.new("UIPosRot", 0))
    end

    local npc = ConvertStringTo64Bit(link.id)
    if matchingNPC(npc) then
        setGuidance(npc)
        return true, "Маршрут к " .. npcName .. " проложен."
    end

    local player = C.GetPlayerID()
    local currentStation = C.GetContextByClass(player, "station", false)
    local room = C.GetContextByClass(player, "room", false)
    if currentStation == 0 and room ~= 0 then currentStation = C.GetContextByClass(room, "station", false) end
    if currentStation == station then
        -- NPC IDs can change when a platform is instantiated again. Use an
        -- exact identity and station match, and reject duplicate names.
        local found, count = {}, 0
        local function collect(ok, objects)
            if not ok or type(objects) ~= "table" then return end
            for _, object in ipairs(objects) do
                local id = ConvertIDTo64Bit(object)
                local key = tostring(id)
                if not found[key] and matchingNPC(id) then
                    found[key] = id
                    count = count + 1
                end
            end
        end
        collect(pcall(GetNPCs, station))
        if room ~= 0 then collect(pcall(GetPrioritizedPlatformNPCs, room)) end
        if count == 1 then
            local _, id = next(found)
            setGuidance(id)
            return true, "Маршрут к " .. npcName .. " проложен."
        end
        if count > 1 then return false, "На станции несколько NPC с таким именем." end
        return false, "Сейчас " .. npcName .. " на этой станции не найден."
    end

    -- Historical observations can outlive a temporarily instantiated NPC.
    -- Guide the player to the last known station without claiming current stock.
    setGuidance(station)
    return true, "Маршрут к последней известной станции NPC. На месте нажми его имя ещё раз."
end

local function openWebLink(url)
    local authority = url:lower():match("^https?://([^/%?#]+)")
    if #url > 2048 or not authority or not authority:match("^[%w.%-]+:?%d*$")
        or url:find('[%c%s\\<>"]') then
        return false, "Некорректная веб-ссылка."
    end
    local ffi = require("ffi")
    ffi.cdef[[
        bool CanOpenWebBrowser(void);
        void OpenWebBrowser(const char* url);
    ]]
    if not ffi.C.CanOpenWebBrowser() then
        return false, "Открытие браузера сейчас недоступно."
    end
    ffi.C.OpenWebBrowser(url)
    return true
end

local function openLink(link)
    -- Let the native click event finish before tearing down the chat frame.
    local function onUpdate()
        RemoveScript("onUpdate", onUpdate)
        menu.linkScheduled = false
        if not menu.shown or not menu.interactive then return end
        if link.kind == "web" then
            local ok, opened, message = pcall(openWebLink, link.id)
            if ok and opened then
                if state.linkError then state.linkError = nil; redraw() end
            else
                state.linkError = ok and message or "Не удалось открыть веб-ссылку."
                redraw()
            end
            return
        end
        if link.kind == "npc" then
            local ok, routed, message = pcall(guideToNPC, link)
            state.linkError = ok and message or "Не удалось проложить маршрут к NPC."
            if ok and routed and menu.interactive then passive() else redraw() end
            return
        end
        local ok, target, param = pcall(linkDestination, link)
        if ok and target then
            close()
            local opened, failure = pcall(function()
                if target == "MapMenu" then
                    local map = Helper.getMenu("MapMenu")
                    -- The native showMenu callback ignores OpenMenu if the map
                    -- is already shown. Focus the existing holomap directly.
                    if map and map.shown then
                        if map.minimized then Helper.restoreMenu(map) end
                        local component = ConvertIDTo64Bit(param[4])
                        if map.holomap and map.holomap ~= 0 then
                            require("ffi").C.SetFocusMapComponent(map.holomap, component, true)
                            map.addSelectedComponent(component)
                        else
                            -- The map's first update will apply this focus.
                            map.focuscomponent = component
                            map.selectfocuscomponent = true
                            map.mapstate = nil
                        end
                        return
                    end
                end
                OpenMenu(target, param, nil)
            end)
            if not opened then
                if DebugError then DebugError("X4Copilot link opening failed: " .. tostring(failure)) end
                menu.shown = true
                state.linkError = "Не удалось открыть ссылку."
                redraw()
            end
        else
            if not ok and DebugError then DebugError("X4Copilot link validation failed: " .. tostring(target)) end
            state.linkError = "Эта ссылка больше недоступна. Задай вопрос ещё раз."
            redraw()
        end
    end
    menu.linkScheduled = true
    SetScript("onUpdate", onUpdate)
end

-- The native table has fixed columns. Lay out complete lines first, then use
-- their shared pixel boundaries as columns so text and clickable names can
-- occupy adjacent cells on the same line. Wrap at words, not at link edges.
local function buildLinkedLayout(text, links, availableWidth, measure, border, padding, gridStep)
    local step = gridStep or math.max(4, border + 1)
    local budget = math.floor((availableWidth - border - 1) / step) * step
    assert(budget > padding, "Chat is too narrow")
    local lines = {}

    local function makeLine(first, finish)
        local line = {segments = {}, width = 0}
        local function add(a, b, link)
            if a > b then return end
            local label = text:sub(a, b)
            local x = line.width
            local offset = x == 0 and padding or 0
            local advance = math.max(step, math.ceil((measure(label) + offset + border + 2) / step) * step)
            line.width = x + advance
            line.segments[#line.segments + 1] = {text = label, link = link, start = x, finish = line.width}
        end
        local cursor = first
        for _, link in ipairs(links) do
            if link.first > finish then break end
            if link.finish >= cursor then
                add(cursor, math.min(finish, link.first - 1))
                add(math.max(cursor, link.first), math.min(finish, link.finish), link)
                cursor = math.min(finish, link.finish) + 1
            end
        end
        add(cursor, finish)
        return line
    end

    local paragraph = 1
    while paragraph <= #text do
        local newline = text:find("\n", paragraph, true)
        local finish = (newline or #text + 1) - 1
        local lineStart, scan, line = paragraph, paragraph, nil
        local before = #lines
        while scan <= finish do
            local wordStart, wordEnd = text:find("%S+", scan)
            if not wordStart or wordStart > finish then break end
            local candidate = makeLine(lineStart, wordEnd)
            if candidate.width <= budget then
                line = candidate
                scan = wordEnd + 1
            elseif line then
                lines[#lines + 1] = line
                lineStart, line = wordStart, nil
                scan = wordStart
            else
                -- A long unbroken token (for example a URL) may need splitting.
                -- Advance only at UTF-8 character boundaries.
                lineStart = wordStart
                local position, bestEnd, best = wordStart, nil, nil
                while position <= wordEnd do
                    local nextPosition = position + 1
                    while nextPosition <= wordEnd do
                        local byte = text:byte(nextPosition)
                        if byte < 128 or byte >= 192 then break end
                        nextPosition = nextPosition + 1
                    end
                    local part = makeLine(lineStart, nextPosition - 1)
                    if part.width > budget then break end
                    best, bestEnd = part, nextPosition - 1
                    position = nextPosition
                end
                assert(best, "A character does not fit in the chat")
                lines[#lines + 1] = best
                lineStart, scan = bestEnd + 1, bestEnd + 1
            end
        end
        if line then lines[#lines + 1] = line end
        if #lines == before then lines[#lines + 1] = {segments = {}} end
        if not newline then break end
        paragraph = newline + 1
    end

    local boundaries = {[0] = true, [availableWidth] = true}
    for _, line in ipairs(lines) do
        for i, segment in ipairs(line.segments) do
            if i == #line.segments and not segment.link then
                segment.finish = availableWidth
            end
            boundaries[segment.start], boundaries[segment.finish] = true, true
        end
    end
    local points, indices = {}, {}
    for boundary in pairs(boundaries) do points[#points + 1] = boundary end
    table.sort(points)
    if #points - 1 > maxTranscriptColumns then
        -- Coarsen the shared pixel grid and rewrap the full answer. At the
        -- maximum step there are at most 12 logical columns in the table.
        local maximumStep = math.max(step, math.ceil(availableWidth / (maxTranscriptColumns - 1)))
        assert(step < maximumStep, "Could not fit links within the native table column limit")
        local nextStep = math.min(maximumStep, math.ceil(step * 1.5))
        return buildLinkedLayout(text, links, availableWidth, measure, border, padding, nextStep)
    end
    for index, boundary in ipairs(points) do indices[boundary] = index end
    return {lines = lines, points = points, indices = indices}
end

local function addAnswerLines(t, text, width, color, paddingTop, layout)
    if not layout then
        addMessageLines(t, text, width, color, paddingTop)
        return
    end
    local linkColor = { r = 92, g = 200, b = 255, a = color.a }
    local transparent = {r = 0, g = 0, b = 0, a = 0, glow = 0}
    for i, line in ipairs(layout.lines) do
        local row = t:addRow(menu.interactive, {borderBelow = false, paddingTop = i == 1 and paddingTop or 0})
        if #line.segments == 0 then
            row[1]:setColSpan(t.numcolumns):createText("", {font = Helper.standardFont, fontsize = Helper.standardFontSize, color = color})
        end
        for _, segment in ipairs(line.segments) do
            local column = layout.indices[segment.start]
            local cell = row[column]:setColSpan(layout.indices[segment.finish] - column)
            local offset = segment.start == 0 and Helper.standardTextOffsetx or 0
            if segment.link and menu.interactive then
                local selected = segment.link
                local tooltip = selected.kind == "web" and "Открыть в браузере"
                    or selected.kind == "npc" and "Проложить маршрут к NPC"
                    or ((selected.kind == "station" or selected.kind == "sector" or selected.kind == "ownship")
                    and "Показать на карте" or "Открыть в энциклопедии")
                cell:createButton({height = Helper.standardTextHeight, mouseOverText = tooltip,
                    bgColor = transparent, borderColor = transparent}):setText(segment.text,
                    {halign = "left", x = offset, y = Helper.standardTextOffsety, font = Helper.standardFont, fontsize = Helper.standardFontSize, color = linkColor})
                cell.handlers.onClick = function() openLink(selected) end
            else
                cell:createText(segment.text, {halign = "left", x = offset, font = Helper.standardFont, fontsize = Helper.standardFontSize,
                    color = segment.link and linkColor or color})
            end
        end
    end
end

local function bottomTopRow(t)
    -- Row 1 is the fixed title. Only the message rows use the scrollable space.
    local remaining = t:getMaxVisibleHeight() - t.rows[1]:getHeight() - Helper.borderSize
    local first = #t.rows
    for i = #t.rows, 2, -1 do
        local row = t.rows[i]
        local rowHeight = row:getHeight() + row.properties.paddingTop + row.properties.paddingBottom
        if i < #t.rows and row.properties.borderBelow then
            rowHeight = rowHeight + Helper.borderSize
        end
        if rowHeight > remaining then break end
        remaining = remaining - rowHeight
        first = i
    end
    return first
end

local function redrawVoiceStatus()
    local status = state.voiceStatus
    if menu.voiceIndicatorStatus == status then return end
    if menu.frames and menu.frames[layer] then Helper.clearFrame(menu, layer) end
    menu.voiceIndicatorStatus = status
    if not status then return end
    local margin = math.max(20, Helper.scaleX(24))
    local width = math.min(Helper.scaleX(300), math.floor(Helper.viewWidth / 2) - 2 * margin)
    local height = Helper.scaleY(32)
    local frame = Helper.createFrameHandle(menu, {
        layer = layer, x = Helper.viewWidth - width - margin, y = Helper.scaleY(100),
        width = width, height = height, standardButtons = {}, startAnimation = false,
        playerControls = true, enableDefaultInteractions = false,
        blurBackground = false, keepHUDVisible = true, keepCrosshairVisible = true,
        viewHelperType = "Chat",
    })
    frame:setBackground("solid", {color = {r = 0, g = 0, b = 0, a = 160}, width = width, height = height})
    local t = frame:addTable(1, {tabOrder = 0, x = 0, y = 0, width = width, borderEnabled = false,
        reserveScrollBar = false, highlightMode = "off"})
    local row = t:addRow(false, {borderBelow = false})
    local feedback = voiceStatuses[status]
    row[1]:createText("COPILOT | " .. feedback.text,
        {fontsize = Helper.standardFontSize, halign = "center", color = feedback.color, minRowHeight = Helper.standardButtonHeight})
    frame:display()
end

redraw = function()
    if not menu.shown then redrawVoiceStatus(); return end
    menu.voiceIndicatorStatus = nil
    -- Follow new answer lines only while the reader is at the bottom.
    -- Preserve their scroll position when they scroll back during streaming.
    local scrollRow
    local previous = menu.transcript
    if previous and previous.id and menu.transcriptSerial == state.serial and
        menu.transcriptQuestion == state.question and menu.frames and menu.frames[layer] then
        local ok, topRow = pcall(GetTopRow, previous.id)
        if ok and type(topRow) == "number" then
            topRow = math.max(2, topRow)
            if topRow < menu.transcriptBottomRow then scrollRow = topRow end
        end
    end
    menu.inputBox, menu.voiceButton = nil, nil
    if menu.frames and menu.frames[layer] then
        removeVoiceScripts()
        Helper.clearFrame(menu, layer)
    end
    local margin = math.max(20, Helper.scaleX(24))
    -- Keep the panel right of the crosshair, even on smaller displays.
    local width = math.floor(0.8 * math.min(Helper.scaleX(820), math.floor(Helper.viewWidth / 2) - 2 * margin))
    local height = math.min(Helper.scaleY(600), Helper.viewHeight - 40)
    local frame = Helper.createFrameHandle(menu, {
        layer = layer, x = Helper.viewWidth - width - margin,
        y = (Helper.viewHeight - height) / 2, width = width, height = height,
        standardButtons = {}, startAnimation = false, playerControls = not menu.interactive,
        enableDefaultInteractions = menu.interactive,
        blurBackground = false, keepHUDVisible = true, keepCrosshairVisible = true,
        viewHelperType = "Chat",
    })
    frame:setBackground("solid", { color = { r = 0, g = 0, b = 0, a = 75 }, width = width, height = height })
    local textWidth = math.max(1, width - Helper.scrollbarWidth - Helper.scaleX(2 * Helper.standardTextOffsetx))
    local layout
    if state.links and #state.links > 0 then
        local ok, result = pcall(function()
            local C = require("ffi").C
            local font = Helper.standardFont
            local fontsize = math.floor(Helper.scaleFont(font, Helper.standardFontSize))
            return buildLinkedLayout(state.answer, state.links, math.floor(width) - Helper.scrollbarWidth,
                function(text) return tonumber(C.GetTextWidth(text, font, fontsize)) end,
                Helper.borderSize, Helper.scaleX(Helper.standardTextOffsetx))
        end)
        if ok then
            layout = result
        elseif DebugError then
            DebugError("X4Copilot could not lay out inline links: " .. tostring(result))
        end
    end
    local columns = layout and #layout.points - 1 or 1
    local transcript = frame:addTable(columns, {
        tabOrder = menu.interactive and 2 or 0, x = 0, y = 0, width = width,
        highlightMode = "off", reserveScrollBar = true, borderEnabled = not layout,
    })
    if layout then
        for column = 1, columns - 1 do
            transcript:setColWidth(column, layout.points[column + 1] - layout.points[column] - Helper.borderSize, false)
        end
        transcript:setColWidthMin(columns, layout.points[columns + 1] - layout.points[columns], 1, false)
    end
    local title = transcript:addRow(false, { fixed = true })
    title[1]:setColSpan(columns):createText("AI Assistant",
        { fontsize = Helper.titleFontSize, height = 32 })
    if state.question ~= "" then
        addMessageLines(transcript, "Ты: " .. state.question, textWidth, Color["text_normal"], 0)
    end
    addAnswerLines(transcript, state.answer, textWidth,
        { r = 156, g = 222, b = 255, a = Color["text_normal"].a },
        state.question ~= "" and Helper.scaleY(8) or 0, layout)
    if state.linkError then
        addMessageLines(transcript, state.linkError, textWidth, Color["text_normal"], Helper.scaleY(4))
    end

    local controls = frame:addTable(menu.interactive and 3 or 1, {
        tabOrder = menu.interactive and 1 or 0, x = 0, width = width, reserveScrollBar = false,
    })
    if menu.interactive then
        local input = controls:addRow(true, {})
        input[1]:setColSpan(3):createEditBox({ height = Helper.standardButtonHeight, description = "Введи вопрос...", maxChars = 400, selectTextOnActivation = false, active = not state.pending and not state.recording }):setText(state.draft, {})
        menu.inputBox = input[1]
        input[1].handlers.onTextChanged = function(_, text)
            if menu.interactive and menu.inputBox == input[1] then state.draft = text or "" end
        end
        input[1].handlers.onEditBoxDeactivated = function(widget, text, changed, confirmed, tableClick)
            if not menu.interactive or menu.inputBox ~= input[1] then return end
            state.draft = text or ""
            if state.voiceSource then return end
            if confirmed then
                if state.draft:match("%S") then send() else passive() end
            elseif not tableClick then
                -- Native editbox deactivation can report false when clicking a
                -- different table in the same frame (including an inline link).
                local x, y = GetLocalMousePosition()
                if x and y then
                    x = x + Helper.viewWidth / 2
                    y = Helper.viewHeight / 2 - y
                    if x >= Helper.viewWidth - width - margin and x <= Helper.viewWidth - margin
                            and y >= (Helper.viewHeight - height) / 2 and y <= (Helper.viewHeight + height) / 2 then
                        return
                    end
                end
                -- Outside the chat, release focus after the native event has finished.
                local function returnToGame()
                    RemoveScript("onUpdate", returnToGame)
                    -- A voice-button click can also deactivate the editbox. Keep
                    -- the pressed button and its release handler alive.
                    if menu.shown and menu.interactive and menu.inputBox == input[1]
                            and not state.voiceSource and not menu.linkScheduled then passive() end
                end
                SetScript("onUpdate", returnToGame)
            end
        end
        local actions = controls:addRow(true, {})
        actions[1]:createButton({ height = Helper.standardButtonHeight, active = not state.pending and not state.recording }):setText("Отправить")
        actions[1].handlers.onClick = send
        actions[2]:createButton({ height = Helper.standardButtonHeight, active = not state.pending and not state.recording }):setText("Голос (держать)")
        menu.voiceButton = actions[2]
        actions[3]:createButton({ height = Helper.standardButtonHeight }):setText("Скрыть")
        actions[3].handlers.onClick = close
    else
        local row = controls:addRow(false, {borderBelow = false})
        row[1]:createText("NumPad Enter - ввод и ссылки | NumPad + - голос | Ctrl + NumPad Enter - скрыть",
            {fontsize = Helper.standardFontSize, color = Color["text_normal"]})
    end

    controls.properties.y = height - controls:getFullHeight()
    transcript.properties.maxVisibleHeight = math.max(1, controls.properties.y - Helper.borderSize)
    local bottom = bottomTopRow(transcript)
    local top = scrollRow and math.min(scrollRow, bottom) or bottom
    transcript:setTopRow(top)
    transcript:setSelectedRow(top)
    menu.transcript = transcript
    menu.transcriptSerial = state.serial
    menu.transcriptQuestion = state.question
    menu.transcriptBottomRow = bottom
    frame:display()
    local mode = menu.interactive and "interactive" or "passive"
    if menu.reportedMode ~= mode then
        menu.reportedMode = mode
        local controls = "unknown"
        if View and View.hasPlayerControls then
            local ok, allowed = pcall(View.hasPlayerControls)
            if ok then controls = tostring(allowed) end
        end
        local blockers = {}
        if mode == "passive" and controls == "false" and View and View.menus then
            for _, view in ipairs(View.menus) do
                if view.properties and not view.properties.playerControls and not view.minimized then
                    blockers[#blockers + 1] = tostring(view.name or view.id)
                end
            end
        end
        AddUITriggeredEvent("X4CopilotChat", "mode", mode .. "; playerControls=" .. controls
            .. (#blockers > 0 and "; blockers=" .. table.concat(blockers, ",") or ""))
    end
end

local function open()
    local wasShown = menu.shown
    menu.shown = true
    menu.interactive = true
    -- Entering interaction from a linked reply leaves the mouse free to
    -- select a link. The edit field can be clicked to enter a follow-up.
    menu.focusRequested = not wasShown or not state.links or #state.links == 0 or state.draft:match("%S") ~= nil
    redraw()
end

local function finishReply()
    if state.voiceOnly and state.voiceStatusId and state.voiceStatus ~= "playing" then
        setVoiceStatus("preparing", 180)
    end
    resetVoiceGesture()
    state.voiceOnly = false
    state.recording = false
    state.pending, state.parts, state.streaming = nil, nil, false
    redraw()
end

local function replyError(message, append)
    if state.voiceOnly then
        if DebugError then DebugError("X4Copilot voice: " .. message) end
        state.voiceStatusId = nil
        setVoiceStatus("error", 5)
    elseif append and state.streaming then
        state.answer = state.answer .. "\n\n[Ответ прерван] " .. message
    else
        state.answer = message
    end
    finishReply()
end

local function reply(_, raw)
    if not state.pending then return end
    raw = tostring(raw or "")
    -- SirNukes winpipe reads at most 2048 bytes. Pull additional cached chunks
    -- using the same request ID, without sending the question to the model again.
    local pid, seq, total, part = raw:match("^P|(%d+)|(%d+)|(%d+)|(.+)$")
    if pid then
        if pid ~= state.pending then return end
        seq, total = tonumber(seq), tonumber(total)
        if seq == 1 and total >= 2 and total <= 16 then state.parts = { total = total, data = {} } end
        local chunks = state.parts
        if not chunks or chunks.total ~= total or seq ~= #chunks.data + 1 or seq > total then
            replyError("Не удалось собрать полный ответ Copilot.")
            return
        end
        chunks.data[seq] = part
        if seq < total then
            AddUITriggeredEvent("X4CopilotChat", "ask", "F|" .. state.pending .. "|" .. tostring(seq + 1))
            return
        end
        raw = table.concat(chunks.data)
        state.parts = nil
    end
    -- Provisional answer snapshots and the voice transcript arrive before
    -- completion. Pull the next snapshot with the same ID; no new API call.
    local phase, sid, content = raw:match("^([ST])|(%d+)|([0-9a-fA-F]*)$")
    if phase then
        if sid ~= state.pending then return end
        local decoded = unhex(content)
        if not decoded then
            replyError("Некорректный поток ответа Copilot.")
            return
        end
        if not state.voiceOnly then
            if phase == "T" then
                state.question = decoded
                state.answer = "Ожидаю ответ..."
            else
                state.answer = decoded
                state.streaming = true
            end
            redraw()
        else
            setVoiceStatus("waiting")
        end
        AddUITriggeredEvent("X4CopilotChat", "ask", "N|" .. sid .. "|")
        return
    end
    local lid, lquestion, lanswer, lmetadata = raw:match("^L|(%d+)|([0-9a-fA-F]*)|([0-9a-fA-F]*)|([0-9a-fA-F]*)$")
    if lid then
        if lid ~= state.pending then return end
        if not state.voiceOnly then
            local answer, metadata = unhex(lanswer), unhex(lmetadata)
            if lquestion ~= "" then state.question = unhex(lquestion) or "Голосовой вопрос" end
            state.answer = answer or "Некорректный ответ моста."
            state.links = answer and metadata and decodeLinks(answer, metadata) or nil
        end
        finishReply()
        return
    end
    local vid, question, answer = raw:match("^V|(%d+)|([0-9a-fA-F]*)|([0-9a-fA-F]*)$")
    if vid then
        if vid ~= state.pending then return end
        if not state.voiceOnly then
            state.question = unhex(question) or "Голосовой вопрос"
            state.answer = unhex(answer) or "Некорректный ответ моста."
        end
        finishReply()
        return
    end
    local ack, aid = raw:match("^([RC])|(%d+)|$")
    if ack then
        if aid ~= state.pending then return end
        state.pending = nil
        state.recording = ack == "R"
        if state.recording then
            state.voiceStarting = false
            if (not menu.shown and not state.voiceOnly) or state.voiceCancelRequested then cancelRecording(); return end
            if state.voiceReleaseRequested then
                finishVoice()
            elseif state.voiceHeld and not state.voiceOnly then
                state.answer = "Микрофон включён. Говори, удерживая кнопку (до 30 секунд)."
                if state.voiceSource == "hotkey" then
                    redraw()
                else
                    updateVoiceButton("Говори...")
                end
            elseif state.voiceHeld then
                setVoiceStatus("recording")
            elseif not state.voiceHeld then
                cancelRecording()
            end
            return
        else
            if not state.voiceOnly then
                state.answer = "Запись отменена."
            else
                state.voiceStatusId = nil
                setVoiceStatus(nil)
            end
            finishReply()
        end
        return
    end
    local kind, id, body = raw:match("^([AE])|(%d+)|([0-9a-fA-F]*)$")
    if kind then
        if id ~= state.pending then return end
        local message = unhex(body) or "Некорректный ответ моста."
        if kind == "E" then replyError(message, true); return end
        if not state.voiceOnly then state.answer = message end
    else
        local message = "Соединение с мостом не удалось (" .. raw .. "). Запусти StartCopilot.bat и проверь Named Pipes API."
        replyError(message, true)
        return
    end
    finishReply()
end

-- Poll this dedicated pipe directly from the UI session. The shared pipe
-- poller can lose its frame callback during a save/UI reload.
local shortcutPipe = "x4_copilot_hide"
local shortcutPipes
local shortcutReady = false
local nextShortcutPoll = 0

local function onShortcutMessage(message)
    if message == "HIDE" or message == "VOICE_DOWN" or message == "VOICE_UP" then
        AddUITriggeredEvent("X4CopilotChat", "shortcut", message)
        if message == "HIDE" then close()
        elseif message == "VOICE_DOWN" then startVoice("hotkey")
        elseif message == "VOICE_UP" then releaseVoice("hotkey") end
    else
        replyVoiceStatus(nil, message)
    end
end

local function pollShortcut()
    local now = GetCurRealTime()
    if now < nextShortcutPoll then return end
    nextShortcutPoll = now + 0.05
    if not shortcutPipes then
        local ok, pipes = pcall(require, "extensions.sn_mod_support_apis.ui.named_pipes.Pipes")
        if not ok or type(pipes) ~= "table" or type(pipes.Read_Pipe) ~= "function" then
            nextShortcutPoll = now + 1
            return
        end
        pipes.Deschedule_Reads(shortcutPipe)
        shortcutPipes = pipes
    end

    -- Read_Pipe is nonblocking. Bound the work per UI update when messages queue up.
    for _ = 1, 16 do
        local ok, message = shortcutPipes.Read_Pipe(shortcutPipe)
        if not ok then
            shortcutReady = false
            nextShortcutPoll = now + 1
            return
        end
        if not message then return end
        if message == "READY" or message == "PING" then
            -- Let the bridge detect an abandoned UI handle even if Windows
            -- still reports that the old client is connected.
            local sent, written = shortcutPipes.Write_Pipe(shortcutPipe, "ACK")
            if not sent or not written then
                shortcutReady = false
                nextShortcutPoll = now + 1
                return
            end
            if not shortcutReady or message == "READY" then
                shortcutReady = true
                AddUITriggeredEvent("X4CopilotChat", "shortcut", "READY")
            end
        else
            onShortcutMessage(message)
        end
    end
end

local function install()
    if installed or not Helper or not Helper.getMenu then return end
    local chat = Helper.getMenu("ChatWindow")
    if not chat or not chat.editboxSendMessage or not chat.closeMenu then return end
    Menus = Menus or {}
    table.insert(Menus, menu)
    Helper.registerMenu(menu)
    local previous = chat.editboxSendMessage
    chat.editboxSendMessage = function(widget, text, changed, confirmed, tableclick)
        if text and text:match("^%s*/copilot%s*$") then
            -- This command is local only; it is never sent as an online chat message.
            if confirmed and not tableclick then chat.closeMenu(); open() end
            return
        end
        return previous(widget, text, changed, confirmed, tableclick)
    end
    -- The player already assigned INPUT_ACTION_SHOW_CHAT_WINDOW in Controls.
    -- Replace only the chat menu's own hotkey handler; all other bindings stay intact.
    -- This avoids opening the vanilla editbox before the Copilot window.
    local originalHotkey = chat.onHotkey
    if type(originalHotkey) == "function" and type(RemoveScript) == "function" and type(SetScript) == "function" then
        local function copilotHotkey(action, active)
            if action == "INPUT_ACTION_SHOW_CHAT_WINDOW" then
                if active == false then return end
                if menu.shown and menu.interactive then passive() else
                    if chat.shown then chat.closeMenu() end
                    open()
                end
            else
                return originalHotkey(action, active)
            end
        end
        RemoveScript("onHotkey", originalHotkey)
        SetScript("onHotkey", copilotHotkey)
    end
    installed = true
    local protected = type(GetUISafeModeOption) == "function" and tostring(GetUISafeModeOption()) or "unknown"
    AddUITriggeredEvent("X4CopilotChat", "ready", "native-chat-passive; protected=" .. protected)
    if protected ~= "true" then SetScript("onUpdate", pollShortcut) end
end

RegisterEvent("X4Copilot.RequestMissions", install)
RegisterEvent("X4Copilot.ChatReply", reply)
RegisterEvent("X4Copilot.HideChat", close)
RegisterEvent("X4Copilot.VoiceDown", function() install(); if installed then startVoice("hotkey") end end)
RegisterEvent("X4Copilot.VoiceUp", function() releaseVoice("hotkey") end)
RegisterEvent("X4Copilot.VoiceStatus", replyVoiceStatus)
RegisterEvent("X4Copilot.OpenChat", function() install(); if installed then open() end end)
