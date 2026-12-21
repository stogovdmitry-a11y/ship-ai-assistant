-- Personal inventory acquisition sources and the stock of instantiated NPC traders.
local ffi
local catalogTick
local wareLinkTick

local function hex(value)
    local text = tostring(value == nil and "" or value)
    return (text:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end

local function emit(kind, tick, fields)
    local parts = { "X4COPILOT", "v2", kind, tostring(tick) }
    for _, field in ipairs(fields or {}) do parts[#parts + 1] = tostring(field) end
    AddUITriggeredEvent("X4Copilot", "telemetry", table.concat(parts, "|"))
end

local function api()
    if not ffi then
        local binding = require("ffi")
        if not pcall(binding.typeof, "WareSource") then
            binding.cdef[[
                typedef struct {
                    const char* sourcetype;
                    const char* sourcelocation;
                } WareSource;
            ]]
        end
        binding.cdef[[
            uint32_t GetNumWares(const char* tags, bool research, const char* licenceownerid, const char* exclusiontags);
            uint32_t GetWares(const char** result, uint32_t resultlen, const char* tags, bool research, const char* licenceownerid, const char* exclusiontags);
            uint32_t GetNumWareSources(const char* wareid);
            uint32_t GetWareSources(WareSource* result, uint32_t resultlen, const char* wareid);
            uint64_t GetPlayerID(void);
            uint64_t GetContextByClass(uint64_t componentid, const char* classname, bool includeself);
        ]]
        ffi = binding
    end
    return ffi.C
end

local function getSources(C, ware)
    local sources = {}
    local count = C.GetNumWareSources(ware)
    if count > 0 then
        local entries = ffi.new("WareSource[?]", count)
        local returned = C.GetWareSources(entries, count, ware)
        if returned > count then error("Ware source list changed during collection") end
        for i = 0, returned - 1 do
            local source = entries[i]
            local kind = source.sourcetype ~= nil and ffi.string(source.sourcetype) or ""
            local location = source.sourcelocation ~= nil and ffi.string(source.sourcelocation) or ""
            if kind ~= "" then
                sources[#sources + 1] = location ~= "" and (kind .. ": " .. location) or kind
            end
        end
    end
    return table.concat(sources, "\n")
end

local function collectCatalog(tick)
    local C = api()
    -- Include the inventory-tagged wares from the loaded game, including DLC/mods.
    local count = C.GetNumWares("inventory", false, nil, "")
    local entries, seen, products, wareList = {}, {}, {}, {}
    local function addWare(ware)
        if not ware or seen[ware] then return end
        seen[ware] = true
        wareList[#wareList + 1] = ware
    end
    if count > 0 then
        local wares = ffi.new("const char*[?]", count)
        local returned = C.GetWares(wares, count, "inventory", false, nil, "")
        if returned > count then error("Inventory ware list changed during collection") end
        for i = 0, returned - 1 do
            local ware = ffi.string(wares[i])
            addWare(ware)
        end
    end
    -- Mirror the inventory section of the encyclopedia for any additional entries.
    local libraryOK, encyclopedia = pcall(GetLibrary, "inventory_wares")
    local libraryEntries = libraryOK and type(encyclopedia) == "table" and encyclopedia or {}
    for _, entry in ipairs(libraryEntries) do
        local ware = entry.id
        addWare(ware)
    end
    -- Mirror the native crafting menu: producible inventory wares and the
    -- products exposed by ingredient wares, irrespective of recipe visibility.
    for i = 1, #wareList do
        local ware = wareList[i]
        for _, product in ipairs(GetWareData(ware, "products") or {}) do
            products[product] = true
            addWare(product)
        end
    end
    for _, ware in ipairs(wareList) do
        local name, hasProduction, craftable, singleCraft, unbundle = GetWareData(
            ware, "name", "hasproductionmethod", "iscrafting", "issinglecraft", "isunbundleammo")
        local recipe = {}
        if (hasProduction and craftable) or products[ware] then
            for _, resource in ipairs(GetWareData(ware, "resources")) do
                recipe[#recipe + 1] = table.concat({hex(resource.ware), tostring(resource.amount),
                    hex(GetWareData(resource.ware, "name"))}, ",")
            end
        end
        entries[#entries + 1] = {hex(ware), hex(name), hex(getSources(C, ware)),
            hex(table.concat(recipe, "\n")), hex(singleCraft and "1" or "0"), hex(unbundle and "1" or "0")}
    end
    emit("INVENTORY_CATALOG_BEGIN", tick, {#entries, #entries})
    for _, item in ipairs(entries) do emit("INVENTORY_CATALOG", tick, item) end
    emit("INVENTORY_CATALOG_END", tick)
end

local function collectWareLinks(tick)
    local entries = {}
    for _, entry in ipairs(GetLibrary("wares") or {}) do
        local name = entry.id and GetWareData(entry.id, "name")
        if name and name ~= "" then
            entries[#entries + 1] = {hex(entry.id), hex(name)}
        end
    end
    emit("WARE_LINK_CATALOG_BEGIN", tick, {#entries, #entries})
    for _, entry in ipairs(entries) do emit("WARE_LINK_CATALOG", tick, entry) end
    emit("WARE_LINK_CATALOG_END", tick)
end

local function collectPlayerInventory(tick)
    local inventory = GetPlayerInventory()
    if type(inventory) ~= "table" then error("Player inventory unavailable") end
    local entries = {}
    for ware, data in pairs(inventory) do
        local amount = tonumber(data.amount)
        if amount and amount > 0 then
            entries[#entries + 1] = {hex(ware), hex(amount)}
        end
    end
    emit("PLAYER_INVENTORY_BEGIN", tick, {#entries, #entries})
    for _, item in ipairs(entries) do emit("PLAYER_INVENTORY", tick, item) end
    emit("PLAYER_INVENTORY_END", tick)
end

local function collectStationStock(tick)
    local C = api()
    local player = C.GetPlayerID()
    local station64 = C.GetContextByClass(player, "station", false)
    local room64 = C.GetContextByClass(player, "room", false)
    if station64 == 0 and room64 ~= 0 then station64 = C.GetContextByClass(room64, "station", false) end
    -- FFI UniverseIDs must be converted to the game's Lua component identifiers
    -- before use with the Lua UI functions, as in the native map and transporter.
    local station = station64 ~= 0 and ConvertStringTo64Bit(tostring(station64)) or nil
    local room = room64 ~= 0 and ConvertStringTo64Bit(tostring(room64)) or nil
    local entries, candidates, npcLinks = {}, {}, {}
    local stationID, name, code, sector = "", "", "", ""
    local traderCount, failures = 0, 0

    local function addCandidates(ok, list)
        if not ok or type(list) ~= "table" then return false end
        for _, npc in ipairs(list) do
            local id = ConvertStringTo64Bit(tostring(ConvertIDTo64Bit(npc)))
            if id and id ~= 0 then candidates[tostring(id)] = id end
        end
        return true
    end

    if station and station ~= 0 then
        stationID = tostring(station)
        local manager, shipTrader
        name, code, sector, manager, shipTrader = GetComponentData(
            station, "name", "idcode", "sector", "tradenpc", "shiptrader")
        if not name or name == "" then error("Could not read the player's station data") end
        local managerID = manager and ConvertStringTo64Bit(tostring(ConvertIDTo64Bit(manager)))
        local shipTraderID = shipTrader and ConvertStringTo64Bit(tostring(ConvertIDTo64Bit(shipTrader)))
        local stationOK = addCandidates(pcall(GetNPCs, station))
        local platformOK = room and room ~= 0 and addCandidates(pcall(GetPrioritizedPlatformNPCs, room))
        if not stationOK and not platformOK then error("Could not enumerate NPCs at the player's station") end

        -- If the real inventory trade menu is open, its ware list also provides
        -- the buy price actually shown to the player, with current discounts.
        local tradeMenu = Helper and Helper.getMenu and Helper.getMenu("InventoryTraderMenu")
        local openTrader, prices
        if tradeMenu and tradeMenu.trader and tradeMenu.trader ~= 0 and not tradeMenu.islockbox
                and tradeMenu.tradewares then
            if C.GetContextByClass(tradeMenu.trader, "station", false) == station64 then
                local trader = ConvertStringTo64Bit(tostring(tradeMenu.trader))
                openTrader = tostring(trader)
                candidates[openTrader] = trader
                prices = {}
                local factor = tradeMenu.discounts and tradeMenu.discounts.totalfactor or 1
                for _, item in ipairs(tradeMenu.tradewares) do
                    if item.ware and type(item.price) == "number" then
                        prices[item.ware] = item.price * factor
                    end
                end
            end
        end

        for id, npc in pairs(candidates) do
            local ok, kind, post, npcName = pcall(GetComponentData, npc, "typestring", "poststring", "name")
            if ok and npcName and npcName ~= "" then
                npcLinks[#npcLinks + 1] = {hex(id), hex(npcName)}
            end
            if ok and (id == openTrader or ((kind == "trader" or kind == "itemtrader")
                    and post ~= "shiptrader" and npc ~= managerID and npc ~= shipTraderID)) then
                local inventoryOK, inventory = pcall(GetInventory, npc)
                if inventoryOK and type(inventory) == "table" then
                    traderCount = traderCount + 1
                    for ware, data in pairs(inventory) do
                        local amount = type(data) == "table" and tonumber(data.amount) or tonumber(data)
                        if amount and amount > 0 and (id ~= openTrader or prices[ware] ~= nil) then
                            local price = id == openTrader and prices and prices[ware] or nil
                            entries[#entries + 1] = {
                                hex(id), hex(npcName), hex(kind), hex(ware),
                                hex(GetWareData(ware, "name")), hex(amount), hex(price),
                            }
                        end
                    end
                else
                    failures = failures + 1
                end
            end
        end
    end

    emit("NPC_LINK_CATALOG_BEGIN", tick, {#npcLinks, #npcLinks, hex(stationID), hex(name), hex(code)})
    for _, npc in ipairs(npcLinks) do emit("NPC_LINK_CATALOG", tick, npc) end
    emit("NPC_LINK_CATALOG_END", tick)
    emit("NPC_STOCK_BEGIN", tick, {
        #entries, #entries, hex(stationID), hex(name), hex(code), hex(sector), traderCount, failures,
    })
    for _, item in ipairs(entries) do emit("NPC_STOCK", tick, item) end
    emit("NPC_STOCK_END", tick)
end

local function onRequest(_, tick)
    local now = tonumber(tick)
    if not wareLinkTick or (now and (now < wareLinkTick or now - wareLinkTick >= 300)) then
        local ok = pcall(collectWareLinks, tick)
        if ok then wareLinkTick = now end
    end
    if not catalogTick or (now and now < catalogTick) then
        local ok, err = pcall(collectCatalog, tick)
        if ok then catalogTick = now else emit("INVENTORY_CATALOG_ERROR", tick, {hex(err)}) end
    end
    local playerOK, playerError = pcall(collectPlayerInventory, tick)
    if not playerOK then emit("PLAYER_INVENTORY_ERROR", tick, {hex(playerError)}) end
    local ok, err = pcall(collectStationStock, tick)
    if not ok then emit("NPC_STOCK_ERROR", tick, {hex(err)}) end
end

RegisterEvent("X4Copilot.RequestMissions", onRequest)
