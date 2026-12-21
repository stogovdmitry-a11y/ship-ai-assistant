-- Actual cargo in player-owned stations and their separate build storage.
local ffi = require("ffi")
ffi.cdef[[
    bool IsHQ(uint64_t componentid);
]]
local C = ffi.C

local function hex(value)
    local text = tostring(value == nil and "" or value)
    return (text:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end

local function emit(kind, tick, fields)
    local parts = {"X4COPILOT", "v2", kind, tostring(tick)}
    for _, field in ipairs(fields or {}) do parts[#parts + 1] = tostring(field) end
    AddUITriggeredEvent("X4Copilot", "telemetry", table.concat(parts, "|"))
end

local function cargoRows(rows, station, storage, cargo)
    assert(type(cargo) == "table", "Station cargo unavailable")
    rows[#rows + 1] = {kind = "STATION_STOCK_CONTAINER", fields = {
        hex(station.id), hex(station.name), hex(station.code), hex(station.sector), hex(station.hq), hex(storage)}}
    for ware, amount in pairs(cargo) do
        amount = tonumber(amount)
        assert(type(ware) == "string" and amount and amount >= 0 and amount % 1 == 0, "Invalid station cargo")
        rows[#rows + 1] = {kind = "STATION_STOCK_WARE", fields = {
            hex(station.id), hex(storage), hex(ware), hex(GetWareData(ware, "name")), hex(amount)}}
    end
end

local function collect(tick)
    local rows = {}
    for _, object in ipairs(GetContainedObjectsByOwner("player")) do
        if IsComponentClass(object, "station") then
            local id = ConvertIDTo64Bit(object)
            local name, code, sector, cargo, resources, products, tradewares, buildStorage = GetComponentData(object,
                "name", "idcode", "sector", "cargo", "allresources", "products", "tradewares", "buildstorage")
            local station = {id = tostring(id), name = name, code = code, sector = sector, hq = C.IsHQ(id)}
            assert(name and code and code ~= "", "Station identity unavailable")
            assert(type(cargo) == "table", "Station cargo unavailable")
            for _, list in ipairs({resources or {}, products or {}, tradewares or {}}) do
                for _, ware in ipairs(list) do cargo[ware] = cargo[ware] or 0 end
            end
            cargoRows(rows, station, "station", cargo)
            if buildStorage then
                local storageID = ConvertIDTo64Bit(buildStorage)
                if storageID and storageID ~= 0 then
                    local buildCargo = {}
                    for _, resource in ipairs(GetComponentData(storageID, "allresources") or {}) do
                        buildCargo[resource] = 0
                    end
                    local modules = GetStorageData(storageID)
                    assert(type(modules) == "table", "Build storage unavailable")
                    for _, module in ipairs(modules) do
                        for _, ware in ipairs(module) do
                            buildCargo[ware.ware] = (buildCargo[ware.ware] or 0) + ware.amount
                        end
                    end
                    cargoRows(rows, station, "build_storage", buildCargo)
                end
            end
        end
    end
    emit("STATION_STOCK_BEGIN", tick, {#rows, #rows})
    for _, row in ipairs(rows) do emit(row.kind, tick, row.fields) end
    emit("STATION_STOCK_END", tick)
end

local function onRequest(_, tick)
    local ok, err = pcall(collect, tick)
    if not ok then emit("STATION_STOCK_ERROR", tick, {hex(err)}) end
end

RegisterEvent("X4Copilot.RequestMissions", onRequest)
