-- =============================================================================
-- TopSearchBar.lua
-- Native Simply Love Search Bar docked cleanly at the top of the MusicWheel.
-- Press [S] or [Tab] (or click the Search Bar) to live-filter by Song Title,
-- Artist, Pack Name, or [Difficulty] (e.g. "conflict", "camellia [12]").
-- =============================================================================

local MAX_VISIBLE_ROWS = 10
local ROW_HEIGHT = 33

local wheelLeft = _screen.cx + 2
local wheelRight = _screen.w - 4
local wheelW = wheelRight - wheelLeft
local wheelCx = wheelLeft + wheelW / 2

local HUB_W = IsUsingWideScreen() and 122 or 96
local BAR_GAP = 4
local barH = 30
local barY = 49 -- sits crisply right below the 32px Simply Love header, aligned with MusicWheel

local idleW = wheelW - HUB_W - BAR_GAP
local idleX = wheelLeft + idleW / 2
local activeW = wheelW
local activeX = wheelCx

local dropW = wheelW
local dropX = wheelCx
local dropTopY = barY + barH/2 + 2
local dropHeaderH = 22
local dropFooterH = 22
local dropH = dropHeaderH + (MAX_VISIBLE_ROWS * ROW_HEIGHT) + dropFooterH

local isOpen = false
local queryText = ""
local shiftHeld = false
local ctrlHeld = false

local songIndex = {}
local results = {}
local selectedIdx = 1
local scrollOffset = 0
local rootActor = nil
local favLookup = {}

local DIFF_ORDER = {
	"Difficulty_Beginner",
	"Difficulty_Easy",
	"Difficulty_Medium",
	"Difficulty_Hard",
	"Difficulty_Challenge",
}

local SHIFT_MAP = {
	["1"]="!", ["2"]="@", ["3"]="#", ["4"]="$", ["5"]="%",
	["6"]="^", ["7"]="&", ["8"]="*", ["9"]="(", ["0"]=")",
	["-"]="_", ["="]="+", ["["]="{", ["]"]="}", [";"]=":",
	["'"]="\"", [","]="<", ["."]=">", ["/"]="?",
}

local NAMED_KEYS = {
	["space"] = " ",
	["minus"] = "-",
	["period"] = ".",
	["comma"] = ",",
	["slash"] = "/",
	["apostrophe"] = "'",
	["semicolon"] = ";",
	["left bracket"] = "[",
	["right bracket"] = "]",
	["KP 0"] = "0", ["KP 1"] = "1", ["KP 2"] = "2", ["KP 3"] = "3", ["KP 4"] = "4",
	["KP 5"] = "5", ["KP 6"] = "6", ["KP 7"] = "7", ["KP 8"] = "8", ["KP 9"] = "9",
	["KP -"] = "-", ["KP ."] = ".", ["KP /"] = "/",
}

local function RefreshFavoritesLookup()
	favLookup = {}
	for pn in ivalues(GAMESTATE:GetEnabledPlayers()) do
		local shortPn = ToEnumShortString(pn)
		if SL[shortPn] and SL[shortPn].Favorites then
			for s in ivalues(SL[shortPn].Favorites) do
				if s then
					favLookup[s] = true
				end
			end
		end
	end
end

local function BuildSongIndex()
	songIndex = {}
	if GAMESTATE:IsCourseMode() then return end

	local style = GAMESTATE:GetCurrentStyle()
	local stepsType = style and style:GetStepsType() or "StepsType_Dance_Single"
	local allSongs = SONGMAN:GetAllSongs() or {}

	for song in ivalues(allSongs) do
		if song and song:HasStepsType(stepsType) then
			local mainTitle = song:GetDisplayMainTitle() or ""
			local fullTitle = song:GetDisplayFullTitle() or mainTitle
			local translitTitle = song:GetTranslitFullTitle() or fullTitle
			local artist = song:GetDisplayArtist() or ""
			local translitArtist = song:GetTranslitArtist() or artist
			local group = song:GetGroupName() or ""

			local meters = {}
			local meterParts = {}
			for diff in ivalues(DIFF_ORDER) do
				local st = song:GetOneSteps(stepsType, diff)
				if st then
					local m = st:GetMeter()
					meters[m] = true
					meterParts[#meterParts + 1] = tostring(m)
				end
			end

			songIndex[#songIndex + 1] = {
				song = song,
				title = fullTitle,
				artist = artist,
				group = group,
				meterStr = table.concat(meterParts, " "),
				meters = meters,
				titleLower = fullTitle:lower(),
				translitLower = translitTitle:lower(),
				artistLower = (artist .. " " .. translitArtist):lower(),
				groupLower = group:lower(),
				blob = (fullTitle .. " " .. translitTitle .. " " .. artist .. " " .. translitArtist .. " " .. group):lower(),
			}
		end
	end
end

local function RunLiveSearch()
	results = {}
	selectedIdx = 1
	scrollOffset = 0

	local raw = queryText:lower()
	local diffFilter = nil
	for m in raw:gmatch("%[(%d+)%]") do
		diffFilter = tonumber(m)
	end
	local cleaned = raw:gsub("%[%d+%]", ""):gsub("^%s+", ""):gsub("%s+$", "")

	local terms = {}
	for w in cleaned:gmatch("%S+") do
		terms[#terms + 1] = w
	end

	local scored = {}
	for i = 1, #songIndex do
		local entry = songIndex[i]
		local ok = true

		if diffFilter and not entry.meters[diffFilter] then
			ok = false
		end

		if ok and #terms > 0 then
			for t = 1, #terms do
				if not entry.blob:find(terms[t], 1, true) then
					ok = false
					break
				end
			end
		end

		if ok then
			local score = 100
			if #cleaned > 0 then
				if entry.titleLower == cleaned or entry.translitLower == cleaned then
					score = 0
				elseif entry.titleLower:sub(1, #cleaned) == cleaned or entry.translitLower:sub(1, #cleaned) == cleaned then
					score = 10
				elseif entry.titleLower:find(cleaned, 1, true) or entry.translitLower:find(cleaned, 1, true) then
					score = 25
				elseif entry.artistLower:find(cleaned, 1, true) then
					score = 45
				elseif entry.groupLower:find(cleaned, 1, true) then
					score = 65
				else
					score = 80
				end
			end
			scored[#scored + 1] = { entry = entry, score = score }
		end
	end

	if #cleaned > 0 then
		table.sort(scored, function(a, b)
			if a.score ~= b.score then return a.score < b.score end
			return a.entry.titleLower < b.entry.titleLower
		end)
	end

	local cap = 250
	for i = 1, math.min(#scored, cap) do
		results[i] = scored[i].entry
	end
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
		or SL.Global.RotationModalActive then
		return true
	end
	return false
end

local function CloseSearch()
	if not isOpen then return end
	isOpen = false
	shiftHeld = false
	ctrlHeld = false
	SL.Global.TopSearchActive = false
	for player in ivalues(PlayerNumber) do
		SCREENMAN:set_input_redirected(player, false)
	end
	if rootActor then
		rootActor:playcommand("UpdateSearchUI")
	end
	MESSAGEMAN:Broadcast("TopSearchToggled", { active = false })
end

local function OpenSearch()
	if GAMESTATE:IsCourseMode() then return end
	if isOpen or IsOtherOverlayOpen() then return end

	if #songIndex == 0 then
		BuildSongIndex()
	end
	RefreshFavoritesLookup()

	isOpen = true
	shiftHeld = false
	ctrlHeld = false
	SL.Global.TopSearchActive = true

	for player in ivalues(PlayerNumber) do
		SCREENMAN:set_input_redirected(player, true)
	end

	RunLiveSearch()
	if rootActor then
		rootActor:playcommand("UpdateSearchUI")
	end
	MESSAGEMAN:Broadcast("TopSearchToggled", { active = true })
end

local function JumpToSong(entry)
	if not entry or not entry.song then return end
	local song = entry.song
	CloseSearch()

	local top = SCREENMAN:GetTopScreen()
	if not top then return end

	local wheel = top.GetMusicWheel and top:GetMusicWheel()
	if wheel then
		local sortOrder = GAMESTATE:GetSortOrder()
		if sortOrder == "SortOrder_Preferred" then
			pcall(function() wheel:ChangeSort("SortOrder_Group") end)
		end

		local group = song:GetGroupName()
		if group and group ~= "" then
			pcall(function() wheel:SetOpenSection(group) end)
		end

		local ok, didSelect = pcall(function() return wheel:SelectSong(song) end)
		if ok and didSelect then
			pcall(function() wheel:Move(0) end)
			SOUND:PlayOnce(THEME:GetPathS("common", "start"))
			SCREENMAN:SystemMessage("Jumped to: " .. (entry.title or ""))
			return
		end
	end

	GAMESTATE:SetPreferredSong(song)
	top:SetNextScreenName("ScreenReloadSSM")
	top:StartTransitioningScreen("SM_GoToNextScreen")
end

local function MoveSelection(delta)
	if #results == 0 then return end
	selectedIdx = selectedIdx + delta
	if selectedIdx < 1 then
		selectedIdx = #results
	elseif selectedIdx > #results then
		selectedIdx = 1
	end

	if selectedIdx <= scrollOffset then
		scrollOffset = selectedIdx - 1
	elseif selectedIdx > scrollOffset + MAX_VISIBLE_ROWS then
		scrollOffset = selectedIdx - MAX_VISIBLE_ROWS
	end
	if scrollOffset < 0 then scrollOffset = 0 end

	if rootActor then
		rootActor:playcommand("UpdateSearchUI")
	end
end

local function PointInRect(px, py, cx, cy, w, h)
	return px >= (cx - w/2) and px <= (cx + w/2) and py >= (cy - h/2) and py <= (cy + h/2)
end

local function DecodeCharFromButton(btn)
	if not btn then return nil end
	local suffix = btn:match("^DeviceButton_(.+)$")
	if not suffix then return nil end

	if NAMED_KEYS[suffix] then
		local ch = NAMED_KEYS[suffix]
		if shiftHeld and SHIFT_MAP[ch] then return SHIFT_MAP[ch] end
		return ch
	end

	if #suffix == 1 then
		if suffix:match("^[a-z]$") then
			return shiftHeld and suffix:upper() or suffix
		elseif shiftHeld and SHIFT_MAP[suffix] then
			return SHIFT_MAP[suffix]
		elseif suffix:match("^[%w%-%[%]%'%,%.%/%=%;]$") then
			return suffix
		end
	end

	return nil
end

local SearchInputCallback = function(event)
	if not event or not event.DeviceInput then return false end
	local btn = event.DeviceInput.button

	if btn == "DeviceButton_left shift" or btn == "DeviceButton_right shift" then
		shiftHeld = (event.type ~= "InputEventType_Release")
		return isOpen
	elseif btn == "DeviceButton_left ctrl" or btn == "DeviceButton_right ctrl" then
		ctrlHeld = (event.type ~= "InputEventType_Release")
		return isOpen
	end

	-- When CLOSED: activate on S, Tab, or clicking the Search Bar
	if not isOpen then
		if event.type ~= "InputEventType_FirstPress" then return false end
		if IsOtherOverlayOpen() then return false end

		if btn == "DeviceButton_s" or btn == "DeviceButton_tab" then
			OpenSearch()
			return true
		elseif btn == "DeviceButton_left mouse button" then
			local mx, my = INPUTFILTER:GetMouseX(), INPUTFILTER:GetMouseY()
			if PointInRect(mx, my, idleX, barY, idleW, barH) then
				OpenSearch()
				return true
			end
		end
		return false
	end

	-- When OPEN
	if event.type == "InputEventType_Release" then
		return true
	end

	if btn == "DeviceButton_mousewheel up" then
		MoveSelection(-1)
		return true
	elseif btn == "DeviceButton_mousewheel down" then
		MoveSelection(1)
		return true
	end

	if btn == "DeviceButton_left mouse button" and event.type == "InputEventType_FirstPress" then
		local mx, my = INPUTFILTER:GetMouseX(), INPUTFILTER:GetMouseY()
		if PointInRect(mx, my, activeX, barY, activeW, barH) then
			return true
		end
		local rowsStartY = dropTopY + dropHeaderH
		for i = 1, MAX_VISIBLE_ROWS do
			local rowCy = rowsStartY + (i - 0.5) * ROW_HEIGHT
			if PointInRect(mx, my, dropX, rowCy, dropW - 8, ROW_HEIGHT - 2) then
				local idx = scrollOffset + i
				if results[idx] then
					JumpToSong(results[idx])
				end
				return true
			end
		end
		CloseSearch()
		return true
	end

	if btn == "DeviceButton_escape" then
		CloseSearch()
		return true
	end

	if btn == "DeviceButton_enter" or btn == "DeviceButton_KP enter" then
		if results[selectedIdx] then
			JumpToSong(results[selectedIdx])
		else
			CloseSearch()
		end
		return true
	end

	if btn == "DeviceButton_up" then
		MoveSelection(-1)
		return true
	elseif btn == "DeviceButton_down" then
		MoveSelection(1)
		return true
	elseif btn == "DeviceButton_pgup" then
		MoveSelection(-5)
		return true
	elseif btn == "DeviceButton_pgdn" then
		MoveSelection(5)
		return true
	end

	if btn == "DeviceButton_backspace" then
		if ctrlHeld then
			queryText = ""
		elseif #queryText > 0 then
			queryText = queryText:sub(1, #queryText - 1)
		end
		RunLiveSearch()
		if rootActor then rootActor:playcommand("UpdateSearchUI") end
		return true
	elseif btn == "DeviceButton_delete" then
		queryText = ""
		RunLiveSearch()
		if rootActor then rootActor:playcommand("UpdateSearchUI") end
		return true
	end

	local ch = DecodeCharFromButton(btn)
	if ch and #queryText < 38 then
		queryText = queryText .. ch
		RunLiveSearch()
		if rootActor then rootActor:playcommand("UpdateSearchUI") end
		return true
	end

	return true
end

-- =============================================================================
-- Visual Actor Tree (Styled natively to match Simply Love's panels)
-- =============================================================================
local af = Def.ActorFrame{
	Name="TopSearchBar",
	InitCommand=function(self)
		rootActor = self
		SL.Global.TopSearchActive = false
		self:draworder(108)
	end,
	OnCommand=function(self)
		if GAMESTATE:IsCourseMode() then
			self:visible(false)
			return
		end
		BuildSongIndex()
		RefreshFavoritesLookup()
		local screen = SCREENMAN:GetTopScreen()
		if screen then
			screen:AddInputCallback(SearchInputCallback)
		end
		self:playcommand("UpdateSearchUI")
	end,
	OffCommand=function(self)
		if isOpen then
			CloseSearch()
		end
		local screen = SCREENMAN:GetTopScreen()
		if screen then
			pcall(function() screen:RemoveInputCallback(SearchInputCallback) end)
		end
	end,
	OpenTopSearchMessageCommand=function(self)
		OpenSearch()
	end,
	CloseTopSearchMessageCommand=function(self)
		CloseSearch()
	end,
	ClearTopSearchCacheMessageCommand=function(self)
		CloseSearch()
		songIndex = {}
		results = {}
		favLookup = {}
	end,
}

-- ---------------------------------------------------------------------------
-- 1. Prominent Simply Love-Styled Search Bar at Top of MusicWheel
-- ---------------------------------------------------------------------------
local searchBar = Def.ActorFrame{
	Name="SearchBarBox",
	InitCommand=function(self)
		self:xy(idleX, barY)
	end,
	UpdateSearchUICommand=function(self)
		self:x(isOpen and activeX or idleX)
	end,

	-- Outer Accent Border
	Def.Quad{
		Name="Border",
		InitCommand=function(self)
			self:zoomto(idleW + 2, barH + 2):diffuse(GetCurrentColor()):diffusealpha(0.85)
		end,
		UpdateSearchUICommand=function(self)
			local w = isOpen and activeW or idleW
			self:zoomto(w + 2, barH + 2)
			if isOpen then
				self:diffuse(color("#10b981")):diffusealpha(1)
			else
				self:diffuse(GetCurrentColor()):diffusealpha(0.85)
			end
		end,
	},

	-- Simply Love Slate Card Fill (#1e282f)
	Def.Quad{
		Name="Fill",
		InitCommand=function(self)
			self:zoomto(idleW, barH):diffuse(color("#1e282f")):diffusealpha(0.96)
		end,
		UpdateSearchUICommand=function(self)
			local w = isOpen and activeW or idleW
			self:zoomto(w, barH)
			if isOpen then
				self:diffuse(color("#0f1c1d")):diffusealpha(0.99)
			else
				self:diffuse(color("#1e282f")):diffusealpha(0.96)
			end
		end,
	},

	-- Bold Left Theme Accent Strip
	Def.Quad{
		Name="LeftAccent",
		InitCommand=function(self)
			self:horizalign(left):xy(-idleW/2, 0):zoomto(5, barH):diffuse(GetCurrentColor())
		end,
		UpdateSearchUICommand=function(self)
			local w = isOpen and activeW or idleW
			self:x(-w/2):diffuse(isOpen and color("#10b981") or GetCurrentColor())
		end,
	},

	-- Search Query / Prompt Text (large, crisp, immediately readable)
	LoadFont("Common Normal")..{
		Name="QueryDisplay",
		InitCommand=function(self)
			self:horizalign(left):xy(-idleW/2 + 12, 0):zoom(0.92):maxwidth((idleW - 62) / 0.92)
		end,
		UpdateSearchUICommand=function(self)
			local w = isOpen and activeW or idleW
			self:x(-w/2 + 12):maxwidth((w - 74) / 0.92)
			if isOpen then
				if #queryText > 0 then
					self:settext(queryText .. "|"):diffuse(Color.White)
				else
					self:settext("Type title, artist, pack, or [level]... |"):diffuse(color("#6ee7b7"))
				end
			else
				if #queryText > 0 then
					self:settext("SEARCH: " .. queryText):diffuse(Color.White)
				else
					self:settext("SEARCH SONGS, ARTISTS, PACKS..."):diffuse(color("#e2e8f0"))
				end
			end
		end,
	},

	-- Right Keycap Badge Background
	Def.Quad{
		Name="BadgeBG",
		InitCommand=function(self)
			self:horizalign(right):xy(idleW/2 - 6, 0):zoomto(36, 20):diffuse(GetCurrentColor()):diffusealpha(0.28)
		end,
		UpdateSearchUICommand=function(self)
			local w = isOpen and activeW or idleW
			self:x(w/2 - 6)
			if isOpen then
				self:zoomto(58, 20):diffuse(color("#10b981")):diffusealpha(0.32)
			else
				self:zoomto(36, 20):diffuse(GetCurrentColor()):diffusealpha(0.28)
			end
		end,
	},

	-- Right Keycap / Hit Count Label
	LoadFont("Common Bold")..{
		Name="Badge",
		InitCommand=function(self)
			self:horizalign(center):xy(idleW/2 - 24, 0):zoom(0.34):diffuse(Color.White)
		end,
		UpdateSearchUICommand=function(self)
			local w = isOpen and activeW or idleW
			if isOpen then
				self:x(w/2 - 35):settext(#results .. " HITS"):diffuse(color("#6ee7b7"))
			else
				self:x(w/2 - 24):settext("[S]"):diffuse(Color.White)
			end
		end,
	},
}
af[#af+1] = searchBar

-- ---------------------------------------------------------------------------
-- 2. Live Results Dropdown Panel (cleanly covers MusicWheel while searching)
-- ---------------------------------------------------------------------------
local dropdown = Def.ActorFrame{
	Name="Dropdown",
	InitCommand=function(self)
		self:visible(false)
	end,
	UpdateSearchUICommand=function(self)
		self:visible(isOpen)
	end,

	-- Dropdown Outer Border
	Def.Quad{
		InitCommand=function(self)
			self:xy(dropX, dropTopY + dropH/2):zoomto(dropW + 2, dropH + 2)
				:diffuse(color("#10b981")):diffusealpha(0.95)
		end,
	},

	-- Dropdown Main Background (matches Simply Love dark slate)
	Def.Quad{
		InitCommand=function(self)
			self:xy(dropX, dropTopY + dropH/2):zoomto(dropW, dropH)
				:diffuse(color("#111921")):diffusealpha(0.98)
		end,
	},

	-- Dropdown Header Strip
	Def.Quad{
		InitCommand=function(self)
			self:xy(dropX, dropTopY + dropHeaderH/2):zoomto(dropW, dropHeaderH)
				:diffuse(color("#1e282f"))
		end,
	},

	LoadFont("Common Normal")..{
		Name="DropHeaderLeft",
		InitCommand=function(self)
			self:horizalign(left):xy(dropX - dropW/2 + 10, dropTopY + dropHeaderH/2):zoom(0.72):diffuse(color("#38bdf8"))
		end,
		UpdateSearchUICommand=function(self)
			if #queryText == 0 then
				self:settext("ALL SONGS (" .. #songIndex .. ") - Type to filter")
			else
				self:settext("MATCHES FOR \"" .. queryText .. "\"")
			end
			self:maxwidth((dropW - 105) / 0.72)
		end,
	},

	LoadFont("Common Normal")..{
		Name="DropHeaderRight",
		InitCommand=function(self)
			self:horizalign(right):xy(dropX + dropW/2 - 10, dropTopY + dropHeaderH/2):zoom(0.72):diffuse(color("#cbd5e1"))
		end,
		UpdateSearchUICommand=function(self)
			if #results == 0 then
				self:settext("0 results")
			else
				local first = scrollOffset + 1
				local last = math.min(#results, scrollOffset + MAX_VISIBLE_ROWS)
				self:settext(string.format("%d-%d of %d", first, last, #results))
			end
		end,
	},

	-- Empty state message
	LoadFont("Common Normal")..{
		Name="NoResults",
		Text="No matching songs found. Press [DEL] to clear.",
		InitCommand=function(self)
			self:xy(dropX, dropTopY + dropHeaderH + 54):zoom(0.85):diffuse(color("#f59e0b")):visible(false)
		end,
		UpdateSearchUICommand=function(self)
			self:visible(isOpen and #results == 0)
		end,
	},

	-- Dropdown Footer Strip
	Def.Quad{
		InitCommand=function(self)
			self:xy(dropX, dropTopY + dropH - dropFooterH/2):zoomto(dropW, dropFooterH)
				:diffuse(color("#1e282f"))
		end,
	},

	LoadFont("Common Normal")..{
		Text="[UP/DOWN] Select   [ENTER] Jump   [DEL] Clear   [ESC] Close",
		InitCommand=function(self)
			self:xy(dropX, dropTopY + dropH - dropFooterH/2):zoom(0.68):diffuse(color("#cbd5e1"))
		end,
	},
}

-- Build 10 crisp result rows
for i = 1, MAX_VISIBLE_ROWS do
	local rowCy = dropTopY + dropHeaderH + (i - 0.5) * ROW_HEIGHT
	local row = Def.ActorFrame{
		Name="Row" .. i,
		InitCommand=function(self)
			self:xy(dropX, rowCy):visible(false)
		end,
		UpdateSearchUICommand=function(self)
			local idx = scrollOffset + i
			local entry = results[idx]
			if not isOpen or not entry then
				self:visible(false)
				return
			end
			self:visible(true)
			local isSel = (idx == selectedIdx)

			local bg = self:GetChild("RowBG")
			if isSel then
				bg:diffuse(color("#10b981")):diffusealpha(0.32)
			else
				bg:diffuse(color("#ffffff")):diffusealpha((i % 2 == 0) and 0.04 or 0.0)
			end

			self:GetChild("SelBar"):visible(isSel)

			local titlePrefix = favLookup[entry.song] and "[FAV] " or ""
			local tActor = self:GetChild("Title")
			tActor:settext(titlePrefix .. entry.title)
			if isSel then
				tActor:diffuse(color("#ecfdf5"))
			elseif favLookup[entry.song] then
				tActor:diffuse(color("#fde047"))
			else
				tActor:diffuse(Color.White)
			end

			self:GetChild("Sub"):settext(entry.artist .. "  |  " .. entry.group)
			self:GetChild("Meters"):settext(entry.meterStr)
		end,

		Def.Quad{
			Name="RowBG",
			InitCommand=function(self)
				self:zoomto(dropW - 6, ROW_HEIGHT - 2)
			end,
		},
		Def.Quad{
			Name="SelBar",
			InitCommand=function(self)
				self:horizalign(left):xy(-dropW/2 + 3, 0):zoomto(4, ROW_HEIGHT - 4):diffuse(color("#10b981")):visible(false)
			end,
		},
		LoadFont("Common Normal")..{
			Name="Title",
			InitCommand=function(self)
				self:horizalign(left):xy(-dropW/2 + 12, -7):zoom(0.84):maxwidth((dropW - 102) / 0.84)
			end,
		},
		LoadFont("Common Normal")..{
			Name="Sub",
			InitCommand=function(self)
				self:horizalign(left):xy(-dropW/2 + 12, 8):zoom(0.66):diffuse(color("#94a3b8")):maxwidth((dropW - 102) / 0.66)
			end,
		},
		LoadFont("Common Normal")..{
			Name="Meters",
			InitCommand=function(self)
				self:horizalign(right):xy(dropW/2 - 10, 0):zoom(0.74):diffuse(color("#38bdf8")):maxwidth(84 / 0.74)
			end,
		},
	}
	dropdown[#dropdown+1] = row
end

af[#af+1] = dropdown

return af
