-- =============================================================================
-- RotationManagerOverlay.lua
-- Redesigned Simply Love In-Game Daily Rotation & Favorites Sync Hub.
-- Cleanly separates two independent fetch modes so sliders NEVER interfere with
-- targeted searches:
--   Mode 1: CATEGORY MIX         (5 per-category sliders + Search Pool + Presets)
--   Mode 2: TARGETED ARTIST/TAG  (Zero-typo Curated Picker + Songs to Fetch + History Fallback)
-- Also features live 0-100% progress bar, two-phase clean folder replacement,
-- and automatic safe reload on [F] favorites.
-- =============================================================================

local BRIDGE_STATUS_PATH = "/Save/RotationBridge/status.json"
local BRIDGE_CMD_PATH = "/Save/RotationBridge/command.json"

local isWide = IsUsingWideScreen()
local wheelRight = _screen.w - 4
local pillW = isWide and 122 or 96
local pillH = 30
local pillX = wheelRight - pillW / 2
local pillY = 49

local modalW = isWide and 610 or 560
local modalH = 432
local modalCx = _screen.cx
local modalCy = _screen.cy + 14

-- Curated Focus Picker Dropdown dimensions
local PICKER_ROWS = 9
local PICKER_ROW_H = 26
local pickerW = isWide and 460 or 420
local pickerH = 74 + (PICKER_ROWS * PICKER_ROW_H) + 24
local pickerCx = modalCx
local pickerCy = modalCy

local CATEGORIES = {
	{ key = "Rhythm Game",            label = "Rhythm Game & Hardcore" },
	{ key = "Electronic",             label = "Electronic & Dance" },
	{ key = "Subject & Anime Themes", label = "Subject & Anime Themes" },
	{ key = "Rock & Alternative",     label = "Rock & Alternative" },
	{ key = "Remixes",                label = "Remixes & VIP Edits" },
}

local PRESETS = {
	{ name = "Balanced (3 ea)", quotas = { ["Rhythm Game"]=3, ["Electronic"]=3, ["Subject & Anime Themes"]=3, ["Rock & Alternative"]=3, ["Remixes"]=3 } },
	{ name = "EDM / Rhythm",    quotas = { ["Rhythm Game"]=5, ["Electronic"]=5, ["Subject & Anime Themes"]=1, ["Rock & Alternative"]=1, ["Remixes"]=3 } },
	{ name = "Anime / Rock",    quotas = { ["Rhythm Game"]=1, ["Electronic"]=1, ["Subject & Anime Themes"]=6, ["Rock & Alternative"]=5, ["Remixes"]=2 } },
	{ name = "Remix Focus",     quotas = { ["Rhythm Game"]=2, ["Electronic"]=2, ["Subject & Anime Themes"]=2, ["Rock & Alternative"]=2, ["Remixes"]=7 } },
	{ name = "All 5 (25)",      quotas = { ["Rhythm Game"]=5, ["Electronic"]=5, ["Subject & Anime Themes"]=5, ["Rock & Alternative"]=5, ["Remixes"]=5 } },
	{ name = "Clear (0)",       quotas = { ["Rhythm Game"]=0, ["Electronic"]=0, ["Subject & Anime Themes"]=0, ["Rock & Alternative"]=0, ["Remixes"]=0 } },
}

-- Active Hub Mode: "category" | "targeted"
local hubMode = "category"

-- Row schemas per mode:
-- CATEGORY MIX (11 rows):
--   1: Mode Switcher
--   2..6: Category Sliders (1..5)
--   7: Search Candidate Pool
--   8: Quick Quota Preset
--   9: Trigger Fetch
--   10: Sync Favorites Now
--   11: Close
--
-- TARGETED ARTIST / TAG (8 rows):
--   1: Mode Switcher
--   2: Target Artist / Tag Picker
--   3: Songs to Fetch (3..25)
--   4: Search Candidate Pool (15..100)
--   5: Allow Earlier History Fallback (ON/OFF)
--   6: Trigger Targeted Fetch
--   7: Sync Favorites Now
--   8: Close

local function GetTotalRows()
	return (hubMode == "targeted") and 8 or 11
end

local isOpen = false
local focusRow = 9
local presetIdx = 1
local quotas = {
	["Rhythm Game"] = 3,
	["Electronic"] = 3,
	["Subject & Anime Themes"] = 3,
	["Rock & Alternative"] = 3,
	["Remixes"] = 3,
}
local searchPool = 50
local focusMode = "artist"   -- used only when hubMode == "targeted": "artist" | "tag"
local focusValue = ""
local focusTargetCount = 15
local allowHistoryFallback = true
local configLoadedFromBridge = false

-- Curated Picker State
local pickerOpen = false
local pickerTab = 1        -- 1=ALL, 2=ARTISTS, 3=TAGS
local pickerQuery = ""
local pickerSelected = 1
local pickerScroll = 0
local pickerFiltered = {}
local availableArtists = { "Ado", "Avicii", "Camellia", "DECO*27", "DragonForce", "Fall Out Boy", "kors k", "Laur", "Linkin Park", "LiSA", "Paramore", "Pendulum", "Porter Robinson", "Skrillex", "t+pazolite", "USAO", "Virtual Riot", "YOASOBI" }
local availableTags = { "Anime", "BEMANI", "Bootleg", "Chiptune", "Cytus", "DDR Official", "Deemo", "DnB Remix", "Drum & Bass", "Dubstep", "EDM / House", "Eurobeat", "Eurobeat Remix", "Extended / Club Mix", "Hardcore / J-Core", "Hardcore Remix", "Hardstyle", "J-Pop", "K-Pop", "Metal", "Nightcore", "Pop Punk", "Remix", "Rock", "Sound Voltex", "Speedcore", "Synthwave", "Touhou", "Trance", "Video Game", "VIP", "Vocaloid" }

local bridgeStatus = {
	service_alive = false,
	heartbeat = 0,
	state = "idle",
	action = "",
	progress_pct = 0,
	progress_stage = "Ready",
	progress_text = "Connecting to companion...",
	log_lines = {},
	needs_reload = false,
	reload_token = 0,
	reload_mode = "additions",
	swap_token = 0,
	reload_reason = "",
	favorites_dirty = false,
	rotation_count = 0,
	favorites_count = 0,
}

local lastHeartbeatVal = nil
local lastHeartbeatTime = 0
local companionOnline = false
local reloadScheduled = false
local lastSwapAckToken = 0
local rootActor = nil

-- ---------------------------------------------------------------------------
-- Bridge File IPC Helpers
-- ---------------------------------------------------------------------------
local function ReadBridgeStatus()
	if not FILEMAN:DoesFileExist(BRIDGE_STATUS_PATH) then
		return nil
	end
	local f = RageFileUtil.CreateRageFile()
	if not f then return nil end
	local raw = nil
	if f:Open(BRIDGE_STATUS_PATH, 1) then
		raw = f:Read()
		f:Close()
	end
	f:destroy()
	if not raw or #raw < 2 then return nil end
	local ok, decoded = pcall(JsonDecode, raw)
	if ok and type(decoded) == "table" then
		return decoded
	end
	return nil
end

local function WriteBridgeCommand(tbl)
	local f = RageFileUtil.CreateRageFile()
	if not f then return false end
	local ok = false
	if f:Open(BRIDGE_CMD_PATH, 2) then
		f:Write(JsonEncode(tbl))
		f:Close()
		ok = true
	end
	f:destroy()
	return ok
end

local function GetCategoryTotalSongs()
	local total = 0
	for i = 1, #CATEGORIES do
		total = total + (quotas[CATEGORIES[i].key] or 0)
	end
	return total
end

local function GetTargetDisplayLabel()
	if #focusValue > 0 then
		return (focusMode == "tag" and "TAG: " or "ARTIST: ") .. focusValue
	end
	return "Select an Artist or Tag...  [ENTER]"
end

local function PointInRect(px, py, cx, cy, w, h)
	return px >= (cx - w/2) and px <= (cx + w/2) and py >= (cy - h/2) and py <= (cy + h/2)
end

local function IsOtherOverlayOpen()
	local top = SCREENMAN:GetTopScreen()
	if not top or top:GetName() ~= "ScreenSelectMusic" then return true end
	local overlay = top:GetChild("Overlay")
	if not overlay then return false end
	local sortMenu = overlay:GetChild("SortMenu")
	local songSearch = overlay:GetChild("SongSearch")
	if (sortMenu and sortMenu:GetVisible())
		or (songSearch and songSearch:GetVisible())
		or SL.Global.TopSearchActive then
		return true
	end
	return false
end

local function SetHubMode(newMode)
	if hubMode == newMode then return end
	hubMode = newMode
	if focusRow > GetTotalRows() then
		focusRow = GetTotalRows()
	end
	SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

-- ---------------------------------------------------------------------------
-- Curated Artist / Tag Picker Helpers
-- ---------------------------------------------------------------------------
local function RebuildPickerList()
	pickerFiltered = {}
	local rawTrim = pickerQuery:gsub("^%s+", ""):gsub("%s+$", "")
	local q = rawTrim:lower()
	local hasExactArtist = false

	if pickerTab == 1 or pickerTab == 2 then
		for i = 1, #availableArtists do
			local a = availableArtists[i]
			local al = a:lower()
			if al == q then hasExactArtist = true end
			if #q == 0 or al:find(q, 1, true) then
				pickerFiltered[#pickerFiltered + 1] = {
					mode = "artist",
					value = a,
					kindLabel = "ARTIST",
					display = a,
				}
			end
		end
	end

	if pickerTab == 1 or pickerTab == 3 then
		for i = 1, #availableTags do
			local t = availableTags[i]
			if #q == 0 or t:lower():find(q, 1, true) then
				pickerFiltered[#pickerFiltered + 1] = {
					mode = "tag",
					value = t,
					kindLabel = "TAG",
					display = t,
				}
			end
		end
	end

	-- Allow searching ANY custom musical artist directly on Z-I-v (not limited to preset list!)
	if (pickerTab == 1 or pickerTab == 2) and #rawTrim >= 2 and not hasExactArtist then
		local customItem = {
			mode = "artist",
			value = rawTrim,
			kindLabel = "CUSTOM",
			display = 'Search Z-I-v Artist: "' .. rawTrim .. '"',
			isCustom = true,
		}
		if #pickerFiltered == 0 then
			pickerFiltered[1] = customItem
		else
			pickerFiltered[#pickerFiltered + 1] = customItem
		end
	end

	pickerSelected = 1
	pickerScroll = 0
end

local function OpenPicker()
	pickerOpen = true
	pickerQuery = ""
	pickerTab = (focusMode == "artist" and 2) or (focusMode == "tag" and 3) or 1
	RebuildPickerList()
	for i = 1, #pickerFiltered do
		if pickerFiltered[i].mode == focusMode and pickerFiltered[i].value == focusValue then
			pickerSelected = i
			if pickerSelected > PICKER_ROWS then
				pickerScroll = pickerSelected - PICKER_ROWS
			end
			break
		end
	end
	SOUND:PlayOnce(THEME:GetPathS("common", "start"))
	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

local function ClosePicker()
	pickerOpen = false
	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

local function MovePickerSelection(delta)
	if #pickerFiltered == 0 then return end
	pickerSelected = pickerSelected + delta
	if pickerSelected < 1 then
		pickerSelected = #pickerFiltered
	elseif pickerSelected > #pickerFiltered then
		pickerSelected = 1
	end
	if pickerSelected <= pickerScroll then
		pickerScroll = pickerSelected - 1
	elseif pickerSelected > pickerScroll + PICKER_ROWS then
		pickerScroll = pickerSelected - PICKER_ROWS
	end
	if pickerScroll < 0 then pickerScroll = 0 end
	SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

local function ConfirmPickerSelection(item)
	if not item then return end
	focusMode = item.mode
	focusValue = item.value
	hubMode = "targeted"
	pickerOpen = false
	focusRow = 6 -- jump cursor straight to Trigger Targeted Fetch!
	SOUND:PlayOnce(THEME:GetPathS("common", "start"))
	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

local function DecodePickerChar(btn)
	if not btn then return nil end
	local s = btn:match("^DeviceButton_(.+)$")
	if not s then return nil end
	local shift = false
	pcall(function()
		shift = INPUTFILTER:IsBeingPressed("left shift") or INPUTFILTER:IsBeingPressed("right shift")
	end)
	if s == "space" then return " " end
	if s == "minus" or s == "KP -" then return "-" end
	if s == "period" or s == "KP ." then return "." end
	if s == "apostrophe" or s == "quote" then return "'" end
	if s == "slash" or s == "KP /" then return "/" end
	if s == "KP +" then return "+" end
	if s == "KP *" then return "*" end
	if s == "equal" or s == "=" then return shift and "+" or "=" end
	if shift then
		if s == "7" then return "&" end
		if s == "8" then return "*" end
		if s == "1" then return "!" end
		if s == "2" then return "@" end
	end
	if #s == 1 and s:match("^[%w%-%+%*%&%.%'%/%!%@]$") then
		return s
	end
	return nil
end

-- ---------------------------------------------------------------------------
-- Modal & Reload Actions
-- ---------------------------------------------------------------------------
local function CloseModal()
	if not isOpen then return end
	pickerOpen = false
	isOpen = false
	SL.Global.RotationModalActive = false
	for player in ivalues(PlayerNumber) do
		SCREENMAN:set_input_redirected(player, false)
	end
	if companionOnline then
		WriteBridgeCommand({
			id = math.floor(GetTimeSinceStart() * 1000),
			action = "save_config",
			category_quotas = quotas,
			total_search_candidates = searchPool,
			focus_mode = (hubMode == "targeted") and focusMode or "none",
			focus_value = (hubMode == "targeted") and focusValue or "",
			focus_target_count = focusTargetCount,
			allow_history_fallback = allowHistoryFallback,
		})
	end
	if rootActor then
		rootActor:playcommand("RefreshRotationUI")
	end
end

local function ReleaseSongReferencesForSwap()
	pcall(function() SOUND:StopMusic() end)
	local top = SCREENMAN:GetTopScreen()
	if top and top.GetMusicWheel then
		local wheel = top:GetMusicWheel()
		if wheel then
			pcall(function() wheel:SetOpenSection("") end)
		end
	end
	if SL and SL.P1 then SL.P1.Favorites = {} end
	if SL and SL.P2 then SL.P2.Favorites = {} end
	MESSAGEMAN:Broadcast("ClearTopSearchCache")
	pcall(function() GAMESTATE:SetPreferredSong(nil) end)
end

local function TriggerSafeHotReload(reason, mode)
	if reloadScheduled then return end
	reloadScheduled = true

	pickerOpen = false
	if isOpen then
		isOpen = false
		SL.Global.RotationModalActive = false
	end
	for player in ivalues(PlayerNumber) do
		SCREENMAN:set_input_redirected(player, false)
	end

	local top = SCREENMAN:GetTopScreen()
	if not top then return end

	pcall(function() SOUND:StopMusic() end)

	local overlay = top:GetChild("Overlay")
	if overlay then
		local pm = overlay:GetChild("PaneDisplayMaster")
		local req = pm and pm:GetChild("GetScoresRequester")
		if req then
			pcall(function() req:playcommand("Cancel") end)
		end
	end

	if mode == "full" then
		ReleaseSongReferencesForSwap()
		pcall(function() GAMESTATE:SaveProfiles() end)
		pcall(function() PROFILEMAN:SaveMachineProfile() end)
		SCREENMAN:SystemMessage("Reloading fresh Daily Rotation cleanly...")
		SCREENMAN:SetNewScreen("ScreenReloadSongs")
		return
	end

	if reason == "favorite_added" then
		local curSong = GAMESTATE:GetCurrentSong()
		if curSong then
			pcall(function() GAMESTATE:SetPreferredSong(curSong) end)
		end
		SCREENMAN:SystemMessage("Favorite added to Favorites folder! Refreshing...")
	else
		SCREENMAN:SystemMessage("Loading newly added songs...")
	end

	SCREENMAN:SetNewScreen("ScreenReloadSongsSSM")
end

local function OpenModal()
	if isOpen or IsOtherOverlayOpen() then return end
	isOpen = true
	pickerOpen = false
	focusRow = (hubMode == "targeted") and 6 or 9
	SL.Global.RotationModalActive = true
	for player in ivalues(PlayerNumber) do
		SCREENMAN:set_input_redirected(player, true)
	end
	if rootActor then
		rootActor:playcommand("RefreshRotationUI")
	end
end

local function TriggerRotationAction()
	if not companionOnline then
		SCREENMAN:SystemMessage("Companion offline! Launch ITGmania via 'ITGmania (Daily Rotation)'.")
		SOUND:PlayOnce(THEME:GetPathS("", "Common invalid.ogg"))
		return
	end
	if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
		SCREENMAN:SystemMessage("A rotation or sync is already running...")
		return
	end

	local effectiveFocusMode = "none"
	local effectiveFocusValue = ""
	local plannedSongs = 0

	if hubMode == "targeted" then
		if #focusValue == 0 then
			OpenPicker()
			return
		end
		effectiveFocusMode = (focusMode == "tag") and "tag" or "artist"
		effectiveFocusValue = focusValue
		plannedSongs = focusTargetCount
	else
		plannedSongs = GetCategoryTotalSongs()
		if plannedSongs <= 0 then
			SCREENMAN:SystemMessage("Set at least 1 song in any category slider first!")
			SOUND:PlayOnce(THEME:GetPathS("", "Common invalid.ogg"))
			return
		end
	end

	local jobId = math.floor(GetTimeSinceStart() * 1000)
	WriteBridgeCommand({
		id = jobId,
		action = "rotate",
		category_quotas = quotas,
		total_search_candidates = searchPool,
		force = true, -- manual hub fetch ALWAYS forces a fresh fetch!
		focus_mode = effectiveFocusMode,
		focus_value = effectiveFocusValue,
		focus_target_count = focusTargetCount,
		allow_history_fallback = allowHistoryFallback,
	})
	bridgeStatus.state = "running"
	bridgeStatus.action = "rotate"
	bridgeStatus.progress_pct = 2
	local desc = (hubMode == "targeted") and GetTargetDisplayLabel() or "Category Mix"
	bridgeStatus.progress_stage = "Starting fetch (" .. plannedSongs .. " songs | " .. desc .. ")..."
	bridgeStatus.progress_text = bridgeStatus.progress_stage
	SOUND:PlayOnce(THEME:GetPathS("common", "start"))
	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

local function TriggerSyncFavoritesAction()
	if not companionOnline then
		SCREENMAN:SystemMessage("Companion offline! Launch ITGmania via 'ITGmania (Daily Rotation)'.")
		SOUND:PlayOnce(THEME:GetPathS("", "Common invalid.ogg"))
		return
	end
	if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
		SCREENMAN:SystemMessage("Please wait for the current task to finish.")
		return
	end

	local jobId = math.floor(GetTimeSinceStart() * 1000)
	WriteBridgeCommand({
		id = jobId,
		action = "sync_favorites",
	})
	bridgeStatus.state = "running"
	bridgeStatus.action = "sync_favorites"
	bridgeStatus.progress_pct = 20
	bridgeStatus.progress_stage = "Syncing favorites..."
	bridgeStatus.progress_text = "Syncing favorites..."
	SOUND:PlayOnce(THEME:GetPathS("common", "start"))
	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

local function ApplyPreset(idx)
	local p = PRESETS[idx]
	if not p then return end
	for k, v in pairs(p.quotas) do
		quotas[k] = v
	end
end

local function AdjustFocusedRow(delta)
	if focusRow == 1 then
		SetHubMode((hubMode == "category") and "targeted" or "category")
		return
	end

	if hubMode == "category" then
		if focusRow >= 2 and focusRow <= 6 then
			local key = CATEGORIES[focusRow - 1].key
			local v = (quotas[key] or 0) + delta
			if v < 0 then v = 0 elseif v > 10 then v = 10 end
			quotas[key] = v
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		elseif focusRow == 7 then
			local v = searchPool + (delta * 5)
			if v < 15 then v = 15 elseif v > 100 then v = 100 end
			searchPool = v
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		elseif focusRow == 8 then
			presetIdx = presetIdx + delta
			if presetIdx < 1 then presetIdx = #PRESETS elseif presetIdx > #PRESETS then presetIdx = 1 end
			ApplyPreset(presetIdx)
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		end
	else
		-- TARGETED MODE
		if focusRow == 2 then
			OpenPicker()
			return
		elseif focusRow == 3 then
			local v = focusTargetCount + delta
			if v < 3 then v = 3 elseif v > 25 then v = 25 end
			focusTargetCount = v
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		elseif focusRow == 4 then
			local v = searchPool + (delta * 5)
			if v < 15 then v = 15 elseif v > 100 then v = 100 end
			searchPool = v
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		elseif focusRow == 5 then
			allowHistoryFallback = not allowHistoryFallback
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		end
	end

	if rootActor then rootActor:playcommand("RefreshRotationUI") end
end

local function ActivateFocusedRow()
	if focusRow == 1 then
		SetHubMode((hubMode == "category") and "targeted" or "category")
		return
	end

	if hubMode == "category" then
		if focusRow == 8 then
			ApplyPreset(presetIdx)
			SOUND:PlayOnce(THEME:GetPathS("common", "start"))
			if rootActor then rootActor:playcommand("RefreshRotationUI") end
		elseif focusRow == 9 then
			TriggerRotationAction()
		elseif focusRow == 10 then
			TriggerSyncFavoritesAction()
		elseif focusRow == 11 then
			CloseModal()
		end
	else
		if focusRow == 2 then
			OpenPicker()
		elseif focusRow == 5 then
			allowHistoryFallback = not allowHistoryFallback
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
			if rootActor then rootActor:playcommand("RefreshRotationUI") end
		elseif focusRow == 6 then
			TriggerRotationAction()
		elseif focusRow == 7 then
			TriggerSyncFavoritesAction()
		elseif focusRow == 8 then
			CloseModal()
		end
	end
end

-- Clean Y layouts per mode
local modeTabY = modalCy - modalH/2 + 48
local catRowY = {
	[1]  = modeTabY,
	[2]  = modeTabY + 28,
	[3]  = modeTabY + 49,
	[4]  = modeTabY + 70,
	[5]  = modeTabY + 91,
	[6]  = modeTabY + 112,
	[7]  = modeTabY + 137,
	[8]  = modeTabY + 160,
	[9]  = modeTabY + 188,
	[10] = modeTabY + 212,
	[11] = modeTabY + 235,
}

local tgtRowY = {
	[1] = modeTabY,
	[2] = modeTabY + 34,
	[3] = modeTabY + 68,
	[4] = modeTabY + 96,
	[5] = modeTabY + 124,
	[6] = modeTabY + 168,
	[7] = modeTabY + 198,
	[8] = modeTabY + 226,
}

local function GetActiveRowY(r)
	return (hubMode == "targeted") and tgtRowY[r] or catRowY[r]
end

-- ---------------------------------------------------------------------------
-- Input Callback
-- ---------------------------------------------------------------------------
local RotationInputCallback = function(event)
	if not event or not event.DeviceInput then return false end
	local btn = event.DeviceInput.button

	if not isOpen then
		if event.type ~= "InputEventType_FirstPress" then return false end
		if IsOtherOverlayOpen() then return false end

		if btn == "DeviceButton_r" then
			OpenModal()
			return true
		elseif btn == "DeviceButton_left mouse button" then
			local mx, my = INPUTFILTER:GetMouseX(), INPUTFILTER:GetMouseY()
			if PointInRect(mx, my, pillX, pillY, pillW, pillH) then
				OpenModal()
				return true
			end
		end
		return false
	end

	if event.type == "InputEventType_Release" then
		return true
	end

	-- Curated Artist / Tag Picker Sub-Overlay
	if pickerOpen then
		if btn == "DeviceButton_escape" or event.GameButton == "Back" then
			ClosePicker()
			return true
		elseif btn == "DeviceButton_mousewheel up" or btn == "DeviceButton_up" or event.GameButton == "MenuUp" then
			MovePickerSelection(-1)
			return true
		elseif btn == "DeviceButton_mousewheel down" or btn == "DeviceButton_down" or event.GameButton == "MenuDown" then
			MovePickerSelection(1)
			return true
		elseif btn == "DeviceButton_pgup" then
			MovePickerSelection(-5)
			return true
		elseif btn == "DeviceButton_pgdn" then
			MovePickerSelection(5)
			return true
		elseif btn == "DeviceButton_left" or event.GameButton == "MenuLeft" then
			pickerTab = pickerTab - 1
			if pickerTab < 1 then pickerTab = 3 end
			RebuildPickerList()
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
			if rootActor then rootActor:playcommand("RefreshRotationUI") end
			return true
		elseif btn == "DeviceButton_right" or event.GameButton == "MenuRight" then
			pickerTab = pickerTab + 1
			if pickerTab > 3 then pickerTab = 1 end
			RebuildPickerList()
			SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
			if rootActor then rootActor:playcommand("RefreshRotationUI") end
			return true
		elseif btn == "DeviceButton_enter" or btn == "DeviceButton_KP enter" or event.GameButton == "Start" then
			if event.type == "InputEventType_FirstPress" then
				ConfirmPickerSelection(pickerFiltered[pickerSelected])
			end
			return true
		elseif btn == "DeviceButton_backspace" then
			if #pickerQuery > 0 then
				pickerQuery = pickerQuery:sub(1, #pickerQuery - 1)
				RebuildPickerList()
				if rootActor then rootActor:playcommand("RefreshRotationUI") end
			end
			return true
		elseif btn == "DeviceButton_delete" then
			pickerQuery = ""
			RebuildPickerList()
			if rootActor then rootActor:playcommand("RefreshRotationUI") end
			return true
		elseif btn == "DeviceButton_left mouse button" and event.type == "InputEventType_FirstPress" then
			local mx, my = INPUTFILTER:GetMouseX(), INPUTFILTER:GetMouseY()
			if not PointInRect(mx, my, pickerCx, pickerCy, pickerW, pickerH) then
				ClosePicker()
				return true
			end
			local tabY = pickerCy - pickerH/2 + 38
			local tabW = (pickerW - 24) / 3
			for t = 1, 3 do
				local tx = (pickerCx - pickerW/2 + 12) + (t - 0.5) * tabW
				if PointInRect(mx, my, tx, tabY, tabW - 4, 20) then
					pickerTab = t
					RebuildPickerList()
					SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
					if rootActor then rootActor:playcommand("RefreshRotationUI") end
					return true
				end
			end
			local rowsTop = pickerCy - pickerH/2 + 74
			for i = 1, PICKER_ROWS do
				local ry = rowsTop + (i - 0.5) * PICKER_ROW_H
				if PointInRect(mx, my, pickerCx, ry, pickerW - 12, PICKER_ROW_H - 2) then
					local idx = pickerScroll + i
					if pickerFiltered[idx] then
						ConfirmPickerSelection(pickerFiltered[idx])
					end
					return true
				end
			end
			return true
		else
			local ch = DecodePickerChar(btn)
			if ch and #pickerQuery < 28 then
				pickerQuery = pickerQuery .. ch
				RebuildPickerList()
				if rootActor then rootActor:playcommand("RefreshRotationUI") end
			end
			return true
		end
	end

	-- Main Hub Modal Mouse Input
	if btn == "DeviceButton_left mouse button" and event.type == "InputEventType_FirstPress" then
		local mx, my = INPUTFILTER:GetMouseX(), INPUTFILTER:GetMouseY()
		if not PointInRect(mx, my, modalCx, modalCy, modalW, modalH) then
			CloseModal()
			return true
		end

		-- Mode Switcher Tabs (Row 1)
		local halfW = (modalW - 28) / 2
		if PointInRect(mx, my, modalCx - halfW/2 - 2, modeTabY, halfW, 24) then
			focusRow = 1
			SetHubMode("category")
			return true
		elseif PointInRect(mx, my, modalCx + halfW/2 + 2, modeTabY, halfW, 24) then
			focusRow = 1
			SetHubMode("targeted")
			return true
		end

		local barLeft = modalCx - 20
		local barRight = modalCx + 170
		local totalR = GetTotalRows()

		for r = 2, totalR do
			local ry = GetActiveRowY(r)
			if PointInRect(mx, my, modalCx, ry, modalW - 24, 22) then
				focusRow = r
				if hubMode == "category" then
					if r >= 2 and r <= 6 then
						if mx >= barLeft - 10 and mx <= barRight + 10 then
							local frac = math.max(0, math.min(1, (mx - barLeft) / (barRight - barLeft)))
							quotas[CATEGORIES[r - 1].key] = math.floor(frac * 10 + 0.5)
							SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
						end
					elseif r == 7 then
						if mx >= barLeft - 10 and mx <= barRight + 10 then
							local frac = math.max(0, math.min(1, (mx - barLeft) / (barRight - barLeft)))
							searchPool = math.floor((15 + frac * 85) / 5 + 0.5) * 5
							SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
						end
					elseif r == 8 then
						AdjustFocusedRow(1)
						return true
					elseif r >= 9 then
						ActivateFocusedRow()
						return true
					end
				else
					-- TARGETED MODE
					if r == 2 then
						OpenPicker()
						return true
					elseif r == 3 then
						if mx >= barLeft - 10 and mx <= barRight + 10 then
							local frac = math.max(0, math.min(1, (mx - barLeft) / (barRight - barLeft)))
							focusTargetCount = math.floor(3 + frac * 22 + 0.5)
							SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
						end
					elseif r == 4 then
						if mx >= barLeft - 10 and mx <= barRight + 10 then
							local frac = math.max(0, math.min(1, (mx - barLeft) / (barRight - barLeft)))
							searchPool = math.floor((15 + frac * 85) / 5 + 0.5) * 5
							SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
						end
					elseif r >= 5 then
						ActivateFocusedRow()
						return true
					end
				end
				if rootActor then rootActor:playcommand("RefreshRotationUI") end
				return true
			end
		end
		return true
	end

	-- Main Hub Modal Keyboard / Pad Input
	if btn == "DeviceButton_escape" or event.GameButton == "Back" then
		CloseModal()
		return true
	elseif btn == "DeviceButton_up" or event.GameButton == "MenuUp" then
		focusRow = focusRow - 1
		if focusRow < 1 then focusRow = GetTotalRows() end
		SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		if rootActor then rootActor:playcommand("RefreshRotationUI") end
		return true
	elseif btn == "DeviceButton_down" or event.GameButton == "MenuDown" then
		focusRow = focusRow + 1
		if focusRow > GetTotalRows() then focusRow = 1 end
		SOUND:PlayOnce(THEME:GetPathS("ScreenSelectMaster", "change"))
		if rootActor then rootActor:playcommand("RefreshRotationUI") end
		return true
	elseif btn == "DeviceButton_left" or event.GameButton == "MenuLeft" then
		AdjustFocusedRow(-1)
		return true
	elseif btn == "DeviceButton_right" or event.GameButton == "MenuRight" then
		AdjustFocusedRow(1)
		return true
	elseif btn == "DeviceButton_enter" or btn == "DeviceButton_KP enter" or event.GameButton == "Start" then
		if event.type == "InputEventType_FirstPress" then
			ActivateFocusedRow()
		end
		return true
	end

	return true
end

-- ---------------------------------------------------------------------------
-- Bridge Poller
-- ---------------------------------------------------------------------------
local function PollBridge()
	local data = ReadBridgeStatus()
	local now = GetTimeSinceStart()

	if data then
		bridgeStatus = data
		local hb = tonumber(data.heartbeat) or 0
		if lastHeartbeatVal == nil then
			lastHeartbeatVal = hb
			lastHeartbeatTime = now
			companionOnline = (data.service_alive == true)
		elseif hb ~= lastHeartbeatVal then
			lastHeartbeatVal = hb
			lastHeartbeatTime = now
			companionOnline = (data.service_alive == true)
		elseif (now - lastHeartbeatTime) > 8.0 then
			companionOnline = false
		end

		if type(data.available_focus_artists) == "table" and #data.available_focus_artists > 0 then
			availableArtists = data.available_focus_artists
		end
		if type(data.available_focus_tags) == "table" and #data.available_focus_tags > 0 then
			availableTags = data.available_focus_tags
		end

		if not configLoadedFromBridge and type(data.category_quotas) == "table" then
			for i = 1, #CATEGORIES do
				local k = CATEGORIES[i].key
				if data.category_quotas[k] ~= nil then
					quotas[k] = math.max(0, math.min(10, tonumber(data.category_quotas[k]) or 3))
				end
			end
			if data.total_search_candidates then
				searchPool = math.max(15, math.min(100, tonumber(data.total_search_candidates) or 50))
			end
			if data.focus_target_count then
				focusTargetCount = math.max(3, math.min(25, tonumber(data.focus_target_count) or 15))
			end
			if data.allow_history_fallback ~= nil then
				allowHistoryFallback = (data.allow_history_fallback == true)
			end
			if (data.focus_mode == "artist" or data.focus_mode == "tag") and data.focus_value and #tostring(data.focus_value) > 0 then
				hubMode = "targeted"
				focusMode = data.focus_mode
				focusValue = tostring(data.focus_value)
			else
				hubMode = "category"
			end
			configLoadedFromBridge = true
		end

		if data.state == "ready_to_swap" and data.swap_token and data.swap_token ~= 0 and data.swap_token ~= lastSwapAckToken then
			local top = SCREENMAN:GetTopScreen()
			if top and top:GetName() == "ScreenSelectMusic" then
				lastSwapAckToken = data.swap_token
				ReleaseSongReferencesForSwap()
				WriteBridgeCommand({ id = math.floor(now * 1000), action = "commit_swap", swap_token = data.swap_token })
			end
		end

		if data.needs_reload and data.reload_token and data.reload_token ~= SL.Global.LastHandledReloadToken then
			local top = SCREENMAN:GetTopScreen()
			if top and top:GetName() == "ScreenSelectMusic" and not SL.Global.TopSearchActive then
				SL.Global.LastHandledReloadToken = data.reload_token
				WriteBridgeCommand({ id = math.floor(now * 1000), action = "ack_reload" })
				TriggerSafeHotReload(data.reload_reason or "rotation", data.reload_mode or "additions")
				return
			end
		end
	else
		companionOnline = false
	end

	if rootActor then
		rootActor:playcommand("RefreshRotationUI")
	end
end

-- =============================================================================
-- Visual Actor Tree
-- =============================================================================
local af = Def.ActorFrame{
	Name="RotationManagerOverlay",
	InitCommand=function(self)
		rootActor = self
		SL.Global.RotationModalActive = false
		self:draworder(109)
	end,
	OnCommand=function(self)
		local screen = SCREENMAN:GetTopScreen()
		if screen then
			screen:AddInputCallback(RotationInputCallback)
		end
		PollBridge()
		self:playcommand("PollLoop")
	end,
	PollLoopCommand=function(self)
		local interval = (bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap") and 0.25 or 0.5
		self:stoptweening():sleep(interval):queuecommand("DoPoll")
	end,
	DoPollCommand=function(self)
		PollBridge()
		if not reloadScheduled then
			self:queuecommand("PollLoop")
		end
	end,
	OffCommand=function(self)
		self:stoptweening()
		pickerOpen = false
		if isOpen then
			isOpen = false
			SL.Global.RotationModalActive = false
			for player in ivalues(PlayerNumber) do
				SCREENMAN:set_input_redirected(player, false)
			end
		end
		local screen = SCREENMAN:GetTopScreen()
		if screen then
			pcall(function() screen:RemoveInputCallback(RotationInputCallback) end)
		end
	end,
	OpenRotationManagerMessageCommand=function(self)
		OpenModal()
	end,
}

-- ---------------------------------------------------------------------------
-- 1. Simply Love-Styled Hub Button (sits right beside Search Bar over MusicWheel)
-- ---------------------------------------------------------------------------
local statusPill = Def.ActorFrame{
	Name="RotationPill",
	InitCommand=function(self) self:xy(pillX, pillY) end,
	TopSearchToggledMessageCommand=function(self, params) self:visible(not (params and params.active)) end,

	Def.Quad{
		Name="PillBorder",
		InitCommand=function(self) self:zoomto(pillW + 2, pillH + 2):diffuse(color("#10b981")):diffusealpha(0.8) end,
		RefreshRotationUICommand=function(self)
			if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
				self:diffuse(color("#38bdf8")):diffusealpha(1)
			elseif companionOnline then
				self:diffuse(color("#10b981")):diffusealpha(0.85)
			else
				self:diffuse(color("#ef4444")):diffusealpha(0.75)
			end
		end,
	},
	Def.Quad{ InitCommand=function(self) self:zoomto(pillW, pillH):diffuse(color("#1e282f")):diffusealpha(0.96) end },
	Def.Quad{
		Name="StatusDot",
		InitCommand=function(self) self:xy(-pillW/2 + 10, 0):zoomto(7, 7):diffuse(color("#71717a")) end,
		RefreshRotationUICommand=function(self)
			if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
				self:diffuse(color("#38bdf8"))
			elseif companionOnline then
				self:diffuse(color("#10b981"))
			else
				self:diffuse(color("#ef4444"))
			end
		end,
	},
	LoadFont("Common Bold")..{
		Name="PillText",
		InitCommand=function(self) self:horizalign(left):xy(-pillW/2 + 19, 0):zoom(0.36):maxwidth((pillW - 50) / 0.36) end,
		RefreshRotationUICommand=function(self)
			if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
				local pct = math.max(0, math.min(100, tonumber(bridgeStatus.progress_pct) or 0))
				self:settext(pct .. "%"):diffuse(color("#7dd3fc"))
			elseif companionOnline then
				self:settext("HUB"):diffuse(Color.White)
			else
				self:settext("OFFLINE"):diffuse(color("#fca5a5"))
			end
		end,
	},
	Def.Quad{
		Name="PillProgressFill",
		InitCommand=function(self)
			self:horizalign(left):vertalign(bottom):xy(-pillW/2, pillH/2):zoomto(0, 4):diffuse(color("#38bdf8")):visible(false)
		end,
		RefreshRotationUICommand=function(self)
			if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" or bridgeStatus.state == "done" then
				local pct = math.max(0, math.min(100, tonumber(bridgeStatus.progress_pct) or 0))
				self:visible(pct > 0)
				self:stoptweening():linear(0.2):zoomto((pct / 100) * pillW, 4)
				self:diffuse(bridgeStatus.state == "done" and color("#10b981") or color("#38bdf8"))
			else
				self:visible(false):zoomto(0, 4)
			end
		end,
	},
	Def.Quad{ InitCommand=function(self) self:horizalign(right):xy(pillW/2 - 5, 0):zoomto(32, 20):diffuse(color("#10b981")):diffusealpha(0.28) end },
	LoadFont("Common Bold")..{ Text="[R]", InitCommand=function(self) self:horizalign(center):xy(pillW/2 - 21, 0):zoom(0.34):diffuse(Color.White) end },
}
af[#af+1] = statusPill

-- ---------------------------------------------------------------------------
-- 2. Full In-Game Rotation Manager Modal Overlay
-- ---------------------------------------------------------------------------
local halfTabW = (modalW - 28) / 2

local modal = Def.ActorFrame{
	Name="RotationModal",
	InitCommand=function(self) self:visible(false) end,
	RefreshRotationUICommand=function(self) self:visible(isOpen) end,

	Def.Quad{ InitCommand=function(self) self:FullScreen():diffuse(Color.Black):diffusealpha(0.78) end },
	Def.Quad{
		InitCommand=function(self) self:xy(modalCx, modalCy):zoomto(modalW + 2, modalH + 2):diffuse(color("#10b981")):diffusealpha(0.9) end,
		RefreshRotationUICommand=function(self)
			self:diffuse(hubMode == "targeted" and color("#a855f7") or color("#10b981"))
		end,
	},
	Def.Quad{ InitCommand=function(self) self:xy(modalCx, modalCy):zoomto(modalW, modalH):diffuse(color("#11131a")):diffusealpha(0.98) end },
	Def.Quad{ InitCommand=function(self) self:xy(modalCx, modalCy - modalH/2 + 16):zoomto(modalW, 32):diffuse(color("#1e282f")) end },

	LoadFont("Common Bold")..{
		Text="DAILY ROTATION & FAVORITES HUB",
		InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 14, modalCy - modalH/2 + 16):zoom(0.42):diffuse(Color.White) end,
	},
	LoadFont("Common Normal")..{
		Name="HeaderStats",
		InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 14, modalCy - modalH/2 + 16):zoom(0.72) end,
		RefreshRotationUICommand=function(self)
			local stateTag = companionOnline and "ONLINE" or "OFFLINE"
			self:settext(string.format("Rot: %d  |  Fav: %d  |  %s", bridgeStatus.rotation_count or 0, bridgeStatus.favorites_count or 0, stateTag))
			self:diffuse(companionOnline and color("#34d399") or color("#f87171"))
		end,
	},

	-- Row 1: Two Clear Mode Tabs (CATEGORY MIX | TARGETED ARTIST / TAG)
	Def.ActorFrame{
		Name="ModeSwitcherTabs",
		RefreshRotationUICommand=function(self)
			local isFocus = (not pickerOpen) and (focusRow == 1)
			local catActive = (hubMode == "category")
			self:GetChild("CatBorder"):visible(isFocus and catActive)
			self:GetChild("TgtBorder"):visible(isFocus and not catActive)
			self:GetChild("CatBG"):diffuse(catActive and color("#059669") or color("#1e293b"))
			self:GetChild("CatTxt"):diffuse(catActive and Color.White or color("#94a3b8"))
			self:GetChild("TgtBG"):diffuse((not catActive) and color("#9333ea") or color("#1e293b"))
			self:GetChild("TgtTxt"):diffuse((not catActive) and Color.White or color("#94a3b8"))
		end,

		Def.Quad{ Name="CatBorder", InitCommand=function(self) self:xy(modalCx - halfTabW/2 - 2, modeTabY):zoomto(halfTabW + 2, 24):diffuse(Color.White):visible(false) end },
		Def.Quad{ Name="CatBG",     InitCommand=function(self) self:xy(modalCx - halfTabW/2 - 2, modeTabY):zoomto(halfTabW, 21) end },
		LoadFont("Common Bold")..{ Name="CatTxt", Text="CATEGORY MIX (SLIDERS)", InitCommand=function(self) self:xy(modalCx - halfTabW/2 - 2, modeTabY):zoom(0.35) end },

		Def.Quad{ Name="TgtBorder", InitCommand=function(self) self:xy(modalCx + halfTabW/2 + 2, modeTabY):zoomto(halfTabW + 2, 24):diffuse(Color.White):visible(false) end },
		Def.Quad{ Name="TgtBG",     InitCommand=function(self) self:xy(modalCx + halfTabW/2 + 2, modeTabY):zoomto(halfTabW, 21) end },
		LoadFont("Common Bold")..{ Name="TgtTxt", Text="TARGETED ARTIST / TAG", InitCommand=function(self) self:xy(modalCx + halfTabW/2 + 2, modeTabY):zoom(0.35) end },
	},

	-- Live Progress Bar Section
	LoadFont("Common Normal")..{
		Name="ProgressStageLabel",
		InitCommand=function(self)
			self:horizalign(left):xy(modalCx - modalW/2 + 14, modalCy + modalH/2 - 118):zoom(0.72):maxwidth((modalW - 92) / 0.72):diffuse(color("#cbd5e1"))
		end,
		RefreshRotationUICommand=function(self)
			local st = bridgeStatus.state
			if st == "running" or st == "ready_to_swap" then
				self:settext(bridgeStatus.progress_stage or bridgeStatus.progress_text or "Working..."):diffuse(color("#7dd3fc"))
			elseif st == "done" then
				self:settext(bridgeStatus.progress_stage or "Complete!"):diffuse(color("#34d399"))
			elseif st == "error" then
				self:settext(bridgeStatus.progress_stage or "No songs installed"):diffuse(color("#f87171"))
			else
				self:settext("Ready - Switch modes above with [LEFT/RIGHT] or click"):diffuse(color("#94a3b8"))
			end
		end,
	},
	LoadFont("Common Bold")..{
		Name="ProgressPctLabel",
		InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 14, modalCy + modalH/2 - 118):zoom(0.36):diffuse(color("#38bdf8")) end,
		RefreshRotationUICommand=function(self)
			local pct = math.max(0, math.min(100, tonumber(bridgeStatus.progress_pct) or 0))
			if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
				self:settext(pct .. "%"):diffuse(color("#38bdf8"))
			elseif bridgeStatus.state == "done" then
				self:settext("100%"):diffuse(color("#34d399"))
			elseif bridgeStatus.state == "error" then
				self:settext("0%"):diffuse(color("#f87171"))
			else
				self:settext("IDLE"):diffuse(color("#64748b"))
			end
		end,
	},
	Def.Quad{ Name="ProgressTrack", InitCommand=function(self) self:xy(modalCx, modalCy + modalH/2 - 102):zoomto(modalW - 24, 12):diffuse(color("#1e293b")) end },
	Def.Quad{
		Name="ProgressFill",
		InitCommand=function(self) self:horizalign(left):xy(modalCx - (modalW - 24)/2, modalCy + modalH/2 - 102):zoomto(0, 12):diffuse(color("#38bdf8")) end,
		RefreshRotationUICommand=function(self)
			local fullW = modalW - 24
			local pct = math.max(0, math.min(100, tonumber(bridgeStatus.progress_pct) or 0))
			if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
				self:stoptweening():linear(0.2):zoomto((pct / 100) * fullW, 12):diffuse(color("#38bdf8"))
			elseif bridgeStatus.state == "done" then
				self:stoptweening():linear(0.15):zoomto(fullW, 12):diffuse(color("#10b981"))
			elseif bridgeStatus.state == "error" then
				self:stoptweening():zoomto(0, 12)
			else
				self:stoptweening():zoomto(0, 12)
			end
		end,
	},

	-- Bottom Live Activity Log Box
	Def.Quad{ InitCommand=function(self) self:xy(modalCx, modalCy + modalH/2 - 52):zoomto(modalW - 24, 62):diffuse(color("#080a0f")) end },
	LoadFont("Common Normal")..{
		Name="LiveLogText",
		InitCommand=function(self)
			self:horizalign(left):vertalign(top):xy(modalCx - modalW/2 + 18, modalCy + modalH/2 - 80):zoom(0.62):maxwidth((modalW - 36) / 0.62):diffuse(color("#94a3b8"))
		end,
		RefreshRotationUICommand=function(self)
			local lines = bridgeStatus.log_lines or {}
			local out = {}
			local startIdx = math.max(1, #lines - 3)
			for i = startIdx, #lines do out[#out + 1] = tostring(lines[i]) end
			if #out == 0 then out[1] = bridgeStatus.progress_text or "Ready." end
			self:settext(table.concat(out, "\n"))
			if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
				self:diffuse(color("#7dd3fc"))
			elseif bridgeStatus.state == "error" then
				self:diffuse(color("#f87171"))
			elseif bridgeStatus.state == "done" then
				self:diffuse(color("#34d399"))
			else
				self:diffuse(color("#94a3b8"))
			end
		end,
	},
	LoadFont("Common Normal")..{
		Text="[UP/DOWN] Navigate   [LEFT/RIGHT] Switch Mode / Adjust   [ENTER] Confirm   [ESC] Close",
		InitCommand=function(self) self:xy(modalCx, modalCy + modalH/2 - 5):zoom(0.60):diffuse(color("#64748b")) end,
	},
}

-- ===========================================================================
-- PANEL A: CATEGORY MIX MODE (Rows 2..11)
-- ===========================================================================
local barLeft = modalCx - 20
local barW = 190
local barCenter = barLeft + barW / 2

local catPanel = Def.ActorFrame{
	Name="CategoryMixPanel",
	RefreshRotationUICommand=function(self) self:visible(hubMode == "category") end,
}

for i = 1, 5 do
	local rowIdx = i + 1
	local cat = CATEGORIES[i]
	local ry = catRowY[rowIdx]
	catPanel[#catPanel+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == "category") and (not pickerOpen) and (focusRow == rowIdx)
			local val = quotas[cat.key] or 0
			self:GetChild("RowBG"):diffusealpha(isFocus and 0.22 or 0.0)
			self:GetChild("FocusBar"):visible(isFocus)
			self:GetChild("Label"):diffuse(isFocus and Color.White or color("#cbd5e1"))
			self:GetChild("SliderFill"):zoomto(math.max(0, (val / 10) * barW), 8)
			if val > 0 then
				self:GetChild("SliderFill"):diffuse(isFocus and color("#34d399") or color("#10b981"))
				self:GetChild("ValText"):settext(val .. (val == 1 and " song" or " songs")):diffuse(color("#34d399"))
			else
				self:GetChild("ValText"):settext("0 (OFF)"):diffuse(color("#71717a"))
			end
		end,
		Def.Quad{ Name="RowBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 24, 19):diffuse(color("#10b981")):diffusealpha(0) end },
		Def.Quad{ Name="FocusBar", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 12, ry):zoomto(3, 17):diffuse(color("#10b981")):visible(false) end },
		LoadFont("Common Normal")..{ Name="Label", Text=cat.label, InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 22, ry):zoom(0.75) end },
		Def.Quad{ Name="SliderTrack", InitCommand=function(self) self:xy(barCenter, ry):zoomto(barW, 8):diffuse(color("#27272a")) end },
		Def.Quad{ Name="SliderFill", InitCommand=function(self) self:horizalign(left):xy(barLeft, ry):zoomto(barW * 0.3, 8):diffuse(color("#10b981")) end },
		LoadFont("Common Normal")..{ Name="ValText", InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 20, ry):zoom(0.75) end },
	}
end

-- Cat Row 7: Search Pool
do
	local ry = catRowY[7]
	catPanel[#catPanel+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == "category") and (not pickerOpen) and (focusRow == 7)
			self:GetChild("RowBG"):diffusealpha(isFocus and 0.22 or 0.0)
			self:GetChild("FocusBar"):visible(isFocus)
			self:GetChild("SliderFill"):zoomto(math.max(0, ((searchPool - 15) / 85) * barW), 8)
			self:GetChild("ValText"):settext(searchPool .. " candidates")
		end,
		Def.Quad{ Name="RowBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 24, 19):diffuse(color("#38bdf8")):diffusealpha(0) end },
		Def.Quad{ Name="FocusBar", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 12, ry):zoomto(3, 17):diffuse(color("#38bdf8")):visible(false) end },
		LoadFont("Common Normal")..{ Text="Search Candidate Pool", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 22, ry):zoom(0.75):diffuse(color("#bae6fd")) end },
		Def.Quad{ Name="SliderTrack", InitCommand=function(self) self:xy(barCenter, ry):zoomto(barW, 8):diffuse(color("#27272a")) end },
		Def.Quad{ Name="SliderFill", InitCommand=function(self) self:horizalign(left):xy(barLeft, ry):zoomto(barW * 0.4, 8):diffuse(color("#38bdf8")) end },
		LoadFont("Common Normal")..{ Name="ValText", InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 20, ry):zoom(0.75):diffuse(color("#38bdf8")) end },
	}
end

-- Cat Row 8: Quick Preset
do
	local ry = catRowY[8]
	catPanel[#catPanel+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == "category") and (not pickerOpen) and (focusRow == 8)
			self:GetChild("RowBG"):diffusealpha(isFocus and 0.22 or 0.0)
			self:GetChild("FocusBar"):visible(isFocus)
			self:GetChild("ValText"):settext("< " .. PRESETS[presetIdx].name .. " >"):diffuse(isFocus and color("#fde047") or color("#e4e4e7"))
		end,
		Def.Quad{ Name="RowBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 24, 19):diffuse(color("#eab308")):diffusealpha(0) end },
		Def.Quad{ Name="FocusBar", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 12, ry):zoomto(3, 17):diffuse(color("#eab308")):visible(false) end },
		LoadFont("Common Normal")..{ Text="Quick Quota Preset", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 22, ry):zoom(0.75):diffuse(color("#cbd5e1")) end },
		LoadFont("Common Normal")..{ Name="ValText", InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 20, ry):zoom(0.75) end },
	}
end

local function AddModeButton(parent, modeName, rowIdx, ry, baseColor, labelFn)
	parent[#parent+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == modeName) and (not pickerOpen) and (focusRow == rowIdx)
			self:GetChild("BtnBorder"):visible(isFocus)
			self:GetChild("BtnBG"):diffusealpha(isFocus and 0.95 or 0.35)
			self:GetChild("BtnLabel"):settext(labelFn()):diffuse(isFocus and Color.White or color("#e4e4e7"))
		end,
		Def.Quad{ Name="BtnBorder", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 22, 22):diffuse(Color.White):visible(false) end },
		Def.Quad{ Name="BtnBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 26, 19):diffuse(color(baseColor)):diffusealpha(0.4) end },
		LoadFont("Common Bold")..{ Name="BtnLabel", InitCommand=function(self) self:xy(modalCx, ry):zoom(0.35):maxwidth((modalW - 36) / 0.35) end },
	}
end

AddModeButton(catPanel, "category", 9, catRowY[9], "#059669", function()
	if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
		return "FETCHING IN PROGRESS... (" .. (tonumber(bridgeStatus.progress_pct) or 0) .. "%)"
	end
	return "FETCH CATEGORY MIX  (" .. GetCategoryTotalSongs() .. " SONGS | POOL: " .. searchPool .. ")"
end)
AddModeButton(catPanel, "category", 10, catRowY[10], "#db2777", function()
	return "SYNC FAVORITES NOW  (AUTO-SYNCS ON [F] KEY)"
end)
AddModeButton(catPanel, "category", 11, catRowY[11], "#3f3f46", function()
	return "CLOSE  [ESC]"
end)

modal[#modal+1] = catPanel

-- ===========================================================================
-- PANEL B: TARGETED ARTIST / TAG MODE (Rows 2..8 — Zero Slider Interference!)
-- ===========================================================================
local tgtPanel = Def.ActorFrame{
	Name="TargetedFetchPanel",
	RefreshRotationUICommand=function(self) self:visible(hubMode == "targeted") end,
}

-- Tgt Row 2: Target Artist / Tag Selector
do
	local ry = tgtRowY[2]
	tgtPanel[#tgtPanel+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == "targeted") and (not pickerOpen) and (focusRow == 2)
			self:GetChild("RowBG"):diffusealpha(isFocus and 0.34 or 0.14)
			self:GetChild("FocusBar"):visible(isFocus)
			self:GetChild("ValText"):settext(GetTargetDisplayLabel())
				:diffuse(#focusValue > 0 and color("#e9d5ff") or color("#fde047"))
		end,
		Def.Quad{ Name="RowBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 24, 26):diffuse(color("#9333ea")):diffusealpha(0.14) end },
		Def.Quad{ Name="FocusBar", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 12, ry):zoomto(4, 24):diffuse(color("#c084fc")):visible(false) end },
		LoadFont("Common Bold")..{ Text="TARGET ARTIST / TAG:", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 22, ry):zoom(0.36):diffuse(Color.White) end },
		LoadFont("Common Normal")..{ Name="ValText", InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 20, ry):zoom(0.84):maxwidth(350 / 0.84) end },
	}
end

-- Tgt Row 3: Songs to Fetch Slider (3..25)
do
	local ry = tgtRowY[3]
	tgtPanel[#tgtPanel+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == "targeted") and (not pickerOpen) and (focusRow == 3)
			self:GetChild("RowBG"):diffusealpha(isFocus and 0.24 or 0.0)
			self:GetChild("FocusBar"):visible(isFocus)
			local frac = (focusTargetCount - 3) / 22
			self:GetChild("SliderFill"):zoomto(math.max(0, frac * barW), 9)
			self:GetChild("ValText"):settext(focusTargetCount .. " songs")
		end,
		Def.Quad{ Name="RowBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 24, 22):diffuse(color("#a855f7")):diffusealpha(0) end },
		Def.Quad{ Name="FocusBar", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 12, ry):zoomto(3, 20):diffuse(color("#c084fc")):visible(false) end },
		LoadFont("Common Normal")..{ Text="Songs to Fetch", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 22, ry):zoom(0.80):diffuse(Color.White) end },
		Def.Quad{ Name="SliderTrack", InitCommand=function(self) self:xy(barCenter, ry):zoomto(barW, 9):diffuse(color("#27272a")) end },
		Def.Quad{ Name="SliderFill", InitCommand=function(self) self:horizalign(left):xy(barLeft, ry):zoomto(barW * 0.5, 9):diffuse(color("#c084fc")) end },
		LoadFont("Common Normal")..{ Name="ValText", InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 20, ry):zoom(0.80):diffuse(color("#e9d5ff")) end },
	}
end

-- Tgt Row 4: Search Candidate Pool (15..100)
do
	local ry = tgtRowY[4]
	tgtPanel[#tgtPanel+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == "targeted") and (not pickerOpen) and (focusRow == 4)
			self:GetChild("RowBG"):diffusealpha(isFocus and 0.22 or 0.0)
			self:GetChild("FocusBar"):visible(isFocus)
			self:GetChild("SliderFill"):zoomto(math.max(0, ((searchPool - 15) / 85) * barW), 9)
			self:GetChild("ValText"):settext(searchPool .. " candidates")
		end,
		Def.Quad{ Name="RowBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 24, 22):diffuse(color("#38bdf8")):diffusealpha(0) end },
		Def.Quad{ Name="FocusBar", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 12, ry):zoomto(3, 20):diffuse(color("#38bdf8")):visible(false) end },
		LoadFont("Common Normal")..{ Text="Search Candidate Pool", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 22, ry):zoom(0.80):diffuse(color("#bae6fd")) end },
		Def.Quad{ Name="SliderTrack", InitCommand=function(self) self:xy(barCenter, ry):zoomto(barW, 9):diffuse(color("#27272a")) end },
		Def.Quad{ Name="SliderFill", InitCommand=function(self) self:horizalign(left):xy(barLeft, ry):zoomto(barW * 0.4, 9):diffuse(color("#38bdf8")) end },
		LoadFont("Common Normal")..{ Name="ValText", InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 20, ry):zoom(0.80):diffuse(color("#38bdf8")) end },
	}
end

-- Tgt Row 5: Allow Earlier History Fallback Toggle
do
	local ry = tgtRowY[5]
	tgtPanel[#tgtPanel+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local isFocus = (hubMode == "targeted") and (not pickerOpen) and (focusRow == 5)
			self:GetChild("RowBG"):diffusealpha(isFocus and 0.22 or 0.0)
			self:GetChild("FocusBar"):visible(isFocus)
			if allowHistoryFallback then
				self:GetChild("ValText"):settext("[ ON - Include Earlier Rotation History ]"):diffuse(color("#34d399"))
			else
				self:GetChild("ValText"):settext("[ OFF - Brand-New Unseen Only ]"):diffuse(color("#f59e0b"))
			end
		end,
		Def.Quad{ Name="RowBG", InitCommand=function(self) self:xy(modalCx, ry):zoomto(modalW - 24, 22):diffuse(color("#10b981")):diffusealpha(0) end },
		Def.Quad{ Name="FocusBar", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 12, ry):zoomto(3, 20):diffuse(color("#10b981")):visible(false) end },
		LoadFont("Common Normal")..{ Text="Small-Catalog Fallback", InitCommand=function(self) self:horizalign(left):xy(modalCx - modalW/2 + 22, ry):zoom(0.80):diffuse(color("#cbd5e1")) end },
		LoadFont("Common Normal")..{ Name="ValText", InitCommand=function(self) self:horizalign(right):xy(modalCx + modalW/2 - 20, ry):zoom(0.76) end },
	}
end

AddModeButton(tgtPanel, "targeted", 6, tgtRowY[6], "#7c3aed", function()
	if bridgeStatus.state == "running" or bridgeStatus.state == "ready_to_swap" then
		return "FETCHING IN PROGRESS... (" .. (tonumber(bridgeStatus.progress_pct) or 0) .. "%)"
	end
	if #focusValue == 0 then
		return "PICK AN ARTIST OR TAG FIRST  [ENTER]"
	end
	return "FETCH " .. GetTargetDisplayLabel():upper() .. "  (" .. focusTargetCount .. " SONGS)"
end)
AddModeButton(tgtPanel, "targeted", 7, tgtRowY[7], "#db2777", function()
	return "SYNC FAVORITES NOW  (AUTO-SYNCS ON [F] KEY)"
end)
AddModeButton(tgtPanel, "targeted", 8, tgtRowY[8], "#3f3f46", function()
	return "CLOSE  [ESC]"
end)

modal[#modal+1] = tgtPanel

-- ---------------------------------------------------------------------------
-- 3. Curated Artist & Tag Dropdown Picker Sub-Overlay (Zero Typos!)
-- ---------------------------------------------------------------------------
local picker = Def.ActorFrame{
	Name="FocusPickerOverlay",
	InitCommand=function(self) self:visible(false) end,
	RefreshRotationUICommand=function(self) self:visible(isOpen and pickerOpen) end,

	Def.Quad{ InitCommand=function(self) self:xy(modalCx, modalCy):zoomto(modalW, modalH):diffuse(Color.Black):diffusealpha(0.65) end },
	Def.Quad{ InitCommand=function(self) self:xy(pickerCx, pickerCy):zoomto(pickerW + 2, pickerH + 2):diffuse(color("#c084fc")) end },
	Def.Quad{ InitCommand=function(self) self:xy(pickerCx, pickerCy):zoomto(pickerW, pickerH):diffuse(color("#10141f")):diffusealpha(0.99) end },
	Def.Quad{ InitCommand=function(self) self:xy(pickerCx, pickerCy - pickerH/2 + 13):zoomto(pickerW, 26):diffuse(color("#1e282f")) end },
	LoadFont("Common Bold")..{ Text="PICK CURATED ARTIST OR TAG", InitCommand=function(self) self:horizalign(left):xy(pickerCx - pickerW/2 + 12, pickerCy - pickerH/2 + 13):zoom(0.36):diffuse(Color.White) end },
	LoadFont("Common Normal")..{
		Name="PickerCount",
		InitCommand=function(self) self:horizalign(right):xy(pickerCx + pickerW/2 - 12, pickerCy - pickerH/2 + 13):zoom(0.68):diffuse(color("#c084fc")) end,
		RefreshRotationUICommand=function(self) self:settext(#pickerFiltered .. " options") end,
	},
	Def.Quad{ InitCommand=function(self) self:xy(pickerCx, pickerCy - pickerH/2 + 60):zoomto(pickerW - 20, 20):diffuse(color("#090d14")) end },
	LoadFont("Common Normal")..{
		Name="PickerQueryText",
		InitCommand=function(self) self:horizalign(left):xy(pickerCx - pickerW/2 + 16, pickerCy - pickerH/2 + 60):zoom(0.72):maxwidth((pickerW - 36) / 0.72) end,
		RefreshRotationUICommand=function(self)
			if #pickerQuery > 0 then
				self:settext("FILTER: " .. pickerQuery .. "|"):diffuse(Color.White)
			else
				self:settext("Type to filter OR search ANY artist on Z-I-v (e.g. myth & roid, aimer)..."):diffuse(color("#94a3b8"))
			end
		end,
	},
	Def.Quad{ InitCommand=function(self) self:xy(pickerCx, pickerCy + pickerH/2 - 12):zoomto(pickerW, 24):diffuse(color("#1e282f")) end },
	LoadFont("Common Normal")..{
		Text="[LEFT/RIGHT] Tabs   [UP/DOWN] Scroll   [TYPE] Filter   [ENTER] Select   [ESC] Back",
		InitCommand=function(self) self:xy(pickerCx, pickerCy + pickerH/2 - 12):zoom(0.58):diffuse(color("#cbd5e1")) end,
	},
}

local TAB_NAMES = { "ALL", "ARTISTS", "TAGS" }
local tabW = (pickerW - 24) / 3
local tabY = pickerCy - pickerH/2 + 38
for t = 1, 3 do
	local tx = (pickerCx - pickerW/2 + 12) + (t - 0.5) * tabW
	picker[#picker+1] = Def.ActorFrame{
		RefreshRotationUICommand=function(self)
			local active = (pickerTab == t)
			self:GetChild("TabBG"):diffuse(active and color("#9333ea") or color("#1e293b"))
			self:GetChild("TabTxt"):diffuse(active and Color.White or color("#94a3b8"))
		end,
		Def.Quad{ Name="TabBG", InitCommand=function(self) self:xy(tx, tabY):zoomto(tabW - 4, 18) end },
		LoadFont("Common Bold")..{ Name="TabTxt", Text=TAB_NAMES[t], InitCommand=function(self) self:xy(tx, tabY):zoom(0.32) end },
	}
end

local pickerRowsTop = pickerCy - pickerH/2 + 74
for i = 1, PICKER_ROWS do
	local ry = pickerRowsTop + (i - 0.5) * PICKER_ROW_H
	picker[#picker+1] = Def.ActorFrame{
		Name="PickerRow" .. i,
		InitCommand=function(self) self:xy(pickerCx, ry):visible(false) end,
		RefreshRotationUICommand=function(self)
			if not (isOpen and pickerOpen) then self:visible(false) return end
			local idx = pickerScroll + i
			local item = pickerFiltered[idx]
			if not item then self:visible(false) return end
			self:visible(true)
			local isSel = (idx == pickerSelected)
			self:GetChild("BG"):diffuse(isSel and color("#9333ea") or color("#ffffff")):diffusealpha(isSel and 0.45 or ((i % 2 == 0) and 0.03 or 0.0))
			self:GetChild("SelBar"):visible(isSel)
			local kindColor = item.isCustom and color("#fbbf24") or (item.mode == "artist" and color("#38bdf8") or color("#34d399"))
			self:GetChild("Kind"):settext("[" .. item.kindLabel .. "]"):diffuse(kindColor)
			self:GetChild("Name"):settext(item.display):diffuse(item.isCustom and color("#fde68a") or (isSel and Color.White or color("#e2e8f0")))
		end,
		Def.Quad{ Name="BG", InitCommand=function(self) self:zoomto(pickerW - 12, PICKER_ROW_H - 2) end },
		Def.Quad{ Name="SelBar", InitCommand=function(self) self:horizalign(left):xy(-pickerW/2 + 6, 0):zoomto(4, PICKER_ROW_H - 4):diffuse(color("#c084fc")):visible(false) end },
		LoadFont("Common Normal")..{ Name="Kind", InitCommand=function(self) self:horizalign(left):xy(-pickerW/2 + 16, 0):zoom(0.68) end },
		LoadFont("Common Normal")..{ Name="Name", InitCommand=function(self) self:horizalign(left):xy(-pickerW/2 + 76, 0):zoom(0.78):maxwidth((pickerW - 90) / 0.78) end },
	}
end

modal[#modal+1] = picker
af[#af+1] = modal

return af
