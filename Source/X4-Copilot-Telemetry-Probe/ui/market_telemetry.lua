-- Read the trade offers available in the player's trading interface.
local ffi
local lastTick
local refreshSeconds = 60

local function hex(value)
    local text = tostring(value == nil and "" or value)
    return (text:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end

local function emit(kind, tick, fields)
    local parts = { "X4COPILOT", "v2", kind, tostring(tick) }
    for _, field in ipairs(fields or {}) do parts[#parts + 1] = tostring(field) end
    AddUITriggeredEvent("X4Copilot", "telemetry", table.concat(parts, "|"))
end

local function flag(value)
    if value == nil then return "" end
    return value and "1" or "0"
end

local function collectMarket(tick)
    if not ffi then
        local api = require("ffi")
        api.cdef[[
            bool IsKnownToPlayer(uint64_t componentid);
            uint64_t GetPlayerOccupiedShipID(void);
        ]]
        ffi = api
    end
    local C = ffi.C
    local ship, shipName, shipCode, shipSector
    local occupied = C.GetPlayerOccupiedShipID()
    if occupied ~= 0 and GetComponentData(occupied, "isplayerowned") then
        ship = ConvertStringToLuaID(tostring(occupied))
        shipName, shipCode, shipSector = GetComponentData(ship, "name", "idcode", "sector")
    end

    local wares, seenStations, seenOffers, offers, stations = {}, {}, {}, {}, {}
    local stationCount = 0

    local function getWare(ware)
        if not wares[ware] then
            local name, transport, volume, average = GetWareData(ware, "name", "transport", "volume", "avgprice")
            local free, compatible
            if ship then
                local ok, suitable = pcall(CheckSuitableTransportType, occupied, ware)
                if ok then compatible = suitable end
                if compatible then
                    local cargoOK, units = pcall(GetFreeCargoAfterTradeOrders, ship, ware)
                    if cargoOK then free = tonumber(units) end
                elseif compatible == false then
                    free = 0
                end
            end
            wares[ware] = {
                name = name, transport = transport, volume = volume, average = average,
                free = free, compatible = compatible,
            }
        end
        return wares[ware]
    end

    local function readOffers(container, stationName, stationCode, sector, containerType, subscription)
        local id = ConvertStringToLuaID(tostring(container))
        -- The normal GetTradeList is used in the map's trade dialog. Its
        -- third argument 'false' also returns wares with stale/unknown offers.
        local trades = GetTradeList(id)
        for _, trade in pairs(trades) do
            local price, amount = tonumber(trade.price), tonumber(trade.amount)
            local side = trade.isbuyoffer and "station_buy" or (trade.isselloffer and "station_sell" or nil)
            if trade.id and trade.ware and side and not trade.ismissionoffer and not trade.stale and
                price and price > 0 and amount and amount > 0 then
                local offerID = tostring(trade.id)
                if not seenOffers[offerID] then
                    seenOffers[offerID] = true
                    local ware = getWare(trade.ware)
                    offers[#offers + 1] = {
                        hex(offerID), hex(tostring(container)), hex(stationName), hex(stationCode),
                        hex(sector), hex(containerType), hex(side), hex(trade.ware), hex(ware.name),
                        hex(price), hex(amount), hex(trade.minamount), hex(ware.transport),
                        hex(ware.volume), hex(ware.average), hex(ware.free), hex(flag(ware.compatible)),
                        hex(flag(subscription)), hex(flag(trade.isshady)),
                    }
                end
            end
        end
    end

    -- Same known-cluster and contained-station functions used by the map
    -- and encyclopedia. Check visibility again before reading a station.
    for _, cluster in ipairs(GetClusters(true)) do
        for _, station in ipairs(GetContainedStations(cluster, true)) do
            local station64 = ConvertStringTo64Bit(tostring(station))
            local stationID = tostring(station64)
            if not seenStations[stationID] and C.IsKnownToPlayer(station64) and
                IsInfoUnlockedForPlayer(station64, "name") then
                seenStations[stationID] = true
                local name, code, sector, owned, subscription, buildStorage =
                    GetComponentData(station64, "name", "idcode", "sector", "isplayerowned",
                        "tradesubscription", "buildstorage")
                if name and code and name ~= "" and code ~= "" then
                    stations[#stations + 1] = {hex(stationID), hex(name), hex(code)}
                end
                -- Own stations transfer goods internally; the trade UI does not
                -- charge the displayed market price for these transfers.
                if not owned then
                    stationCount = stationCount + 1
                    readOffers(station64, name, code, sector, "station", subscription)
                    if buildStorage then
                        local storage64 = ConvertIDTo64Bit(buildStorage)
                        if storage64 and storage64 ~= 0 and C.IsKnownToPlayer(storage64) then
                            readOffers(storage64, name, code, sector, "build_storage", subscription)
                        end
                    end
                end
            end
        end
    end
    emit("STATION_LINK_CATALOG_BEGIN", tick, {#stations, #stations})
    for _, station in ipairs(stations) do emit("STATION_LINK_CATALOG", tick, station) end
    emit("STATION_LINK_CATALOG_END", tick)
    emit("MARKET_BEGIN", tick, {#offers, #offers, stationCount, hex(shipName), hex(shipCode), hex(shipSector)})
    for _, offer in ipairs(offers) do emit("MARKET_OFFER", tick, offer) end
    emit("MARKET_END", tick)
end

local function onRequest(_, tick)
    local now = tonumber(tick)
    if now and lastTick and now >= lastTick and now - lastTick < refreshSeconds then return end
    local ok, err = pcall(collectMarket, tick)
    if ok then
        lastTick = now
    else
        emit("MARKET_ERROR", tick, {hex(err)})
    end
end

-- First snapshot after 15 game seconds, then at most once per minute.
RegisterEvent("X4Copilot.RequestMissions", onRequest)
